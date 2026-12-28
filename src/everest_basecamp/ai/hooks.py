"""AI hook runner, action plan parser, and safe plan executor."""

from __future__ import annotations

import copy
import ipaddress
import json
import logging
import os
import re
import shlex
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from typing import Any, Callable

from ..config.store import (
    AiConfig,
    AppConfig,
    apply_config_patch,
    default_config_path,
    new_host_bindings,
    replace_config,
)
from ..data import load_functions, load_keymap
from ..protocol.display import BADGE_ICONS, BADGE_STYLES, render_badge_image
from ..protocol.keys import MACRO_MODE_ONCE, modifier_mask
from ..protocol.lighting import parse_hex_color
from .macro_dsl import (
    build_capability_schema,
    compile_macro_sequence,
    find_key_by_name,
    resolve_action_value,
    resolve_key_entry,
    text_to_macro_steps,
)

log = logging.getLogger(__name__)


@dataclass
class AiMacroPlan:
    """Validated macro plan ready for GUI preview or hardware upload."""

    target_key: str = ""
    target_dll_id: int | None = None
    mode: int = MACRO_MODE_ONCE
    repeats: int = 1
    steps: list[dict[str, Any]] = field(default_factory=list)
    description: str = ""


@dataclass
class AiRemapPlan:
    """Validated key remap or shortcut binding."""

    src_key: str
    src_dll_id: int
    action: str
    kind: str  # "key" or "target_key"
    value: int
    mods: int = 0


@dataclass
class AiDisplayKeyPlan:
    """Validated display key update for D1..D4."""

    key_index: int
    profile: int | None = None
    text: str | None = None
    badge_style: str | None = None
    icon: str | None = None
    bg_color: str | None = None
    fg_color: str | None = None
    accent_color: str | None = None
    action_type: str | None = None
    action_value: str | None = None
    upload: bool = True


@dataclass
class AiActionPlan:
    """Structured plan returned by an AI hook for preview and safe execution."""

    summary: str = ""
    config_patch: dict[str, Any] = field(default_factory=dict)
    macro: AiMacroPlan | None = None
    remaps: list[AiRemapPlan] = field(default_factory=list)
    display_keys: list[AiDisplayKeyPlan] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _strip_code_fences(text: str) -> str:
    stripped = text.strip()
    match = re.match(r"^```(?:json)?\s*(.*?)\s*```$", stripped, flags=re.DOTALL | re.IGNORECASE)
    return match.group(1).strip() if match else stripped


def _extract_json_object(raw: str | dict[str, Any]) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    cleaned = _strip_code_fences(raw)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("AI hook response did not contain a valid JSON object")
        parsed = json.loads(cleaned[start : end + 1])
    if not isinstance(parsed, dict):
        raise ValueError("AI hook JSON root must be an object")
    return parsed


def _parse_mods(raw_mods: Any) -> int:
    if isinstance(raw_mods, int):
        return raw_mods & 0x0F
    if isinstance(raw_mods, list):
        names = {str(m).strip().lower() for m in raw_mods}
        return modifier_mask(
            ctrl=bool({"ctrl", "control", "lctrl"} & names),
            shift=bool({"shift", "lshift"} & names),
            alt=bool({"alt", "lalt"} & names),
            win=bool({"win", "super", "meta", "lwin"} & names),
        )
    if isinstance(raw_mods, dict):
        return modifier_mask(
            ctrl=bool(raw_mods.get("ctrl")),
            shift=bool(raw_mods.get("shift")),
            alt=bool(raw_mods.get("alt")),
            win=bool(raw_mods.get("win")),
        )
    return 0


def parse_action_plan(raw: str | dict[str, Any], layout: str = "iso_no") -> AiActionPlan:
    """Parse and validate an AI hook JSON response into an ``AiActionPlan``."""
    data = _extract_json_object(raw)
    keymap = load_keymap(layout)
    funcs = load_functions()
    warnings: list[str] = (
        [str(w) for w in data.get("warnings", [])] if isinstance(data.get("warnings"), list) else []
    )

    summary = str(data.get("summary", "")).strip()
    config_patch = data.get("config_patch", {})
    if config_patch is None:
        config_patch = {}
    if not isinstance(config_patch, dict):
        raise ValueError("config_patch must be a JSON object")

    macro_plan: AiMacroPlan | None = None
    raw_macro = data.get("macro")
    if isinstance(raw_macro, dict):
        delay_ms = max(1, min(10000, int(raw_macro.get("delay_ms", 20))))
        mode = int(raw_macro.get("mode", MACRO_MODE_ONCE))
        if mode not in (1, 3, 4):
            mode = MACRO_MODE_ONCE
            warnings.append("Invalid macro mode replaced with 1 (once)")
        repeats = max(1, min(255, int(raw_macro.get("repeats", 1))))

        steps: list[dict[str, Any]] = []
        if isinstance(raw_macro.get("steps"), list) and raw_macro["steps"]:
            for raw_step in raw_macro["steps"]:
                if not isinstance(raw_step, dict):
                    continue
                key_ref = raw_step.get("key_byte", raw_step.get("key"))
                entry = resolve_key_entry(key_ref, keymap) if key_ref is not None else None
                if "key_byte" not in raw_step and len(str(key_ref)) == 1:
                    entry = find_key_by_name(str(key_ref), keymap)
                if entry is not None:
                    kb = int(entry["dll_id"])
                    kname = str(entry["full_name"])
                elif raw_step.get("key_byte") is not None:
                    kb = int(raw_step["key_byte"])
                    kname = str(raw_step.get("key_name", f"Key {kb}"))
                else:
                    raise ValueError(f"Invalid macro step: {raw_step!r}")
                act = 2 if str(raw_step.get("action", 1)).lower() in ("2", "up") else 1
                steps.append(
                    {
                        "key_byte": kb,
                        "key_name": kname,
                        "page": int(raw_step.get("page", 0)),
                        "action": act,
                        "delay_ms": max(1, min(10000, int(raw_step.get("delay_ms", delay_ms)))),
                    }
                )
        elif raw_macro.get("sequence"):
            steps = compile_macro_sequence(str(raw_macro["sequence"]), keymap, delay_ms)
        elif raw_macro.get("text"):
            steps = text_to_macro_steps(str(raw_macro["text"]), keymap, delay_ms)

        target_key = str(raw_macro.get("target_key", "")).strip()
        target_dll_id: int | None = None
        if target_key:
            t_entry = resolve_key_entry(target_key, keymap)
            if t_entry is None:
                raise ValueError(f"Unknown macro target key: {target_key!r}")
            target_dll_id = int(t_entry["dll_id"])
            target_key = str(t_entry["full_name"])

        if steps:
            macro_plan = AiMacroPlan(
                target_key=target_key,
                target_dll_id=target_dll_id,
                mode=mode,
                repeats=repeats,
                steps=steps,
                description=str(raw_macro.get("description", "")).strip(),
            )

    remaps: list[AiRemapPlan] = []
    raw_remaps = data.get("remaps", [])
    if isinstance(raw_remaps, list):
        for rm in raw_remaps:
            if not isinstance(rm, dict):
                continue
            src_ref = rm.get("src_key", rm.get("src_dll_id"))
            if src_ref is None:
                raise ValueError("remap entry missing src_key")
            s_entry = resolve_key_entry(src_ref, keymap)
            if s_entry is None:
                raise ValueError(f"Unknown remap source key: {src_ref!r}")
            action_ref = rm.get("action", rm.get("value"))
            if action_ref is None:
                raise ValueError(f"remap entry for {src_ref!r} missing action")
            kind, val = resolve_action_value(action_ref, keymap, funcs)
            mods = _parse_mods(rm.get("mods", []))
            remaps.append(
                AiRemapPlan(
                    src_key=str(s_entry["full_name"]),
                    src_dll_id=int(s_entry["dll_id"]),
                    action=str(action_ref),
                    kind=kind,
                    value=val,
                    mods=mods,
                )
            )

    display_keys: list[AiDisplayKeyPlan] = []
    raw_dks = data.get("display_keys", [])
    if isinstance(raw_dks, list):
        for dk in raw_dks:
            if not isinstance(dk, dict):
                continue
            k_idx = int(dk.get("key_index", 0))
            if not 1 <= k_idx <= 4:
                raise ValueError(f"display_keys key_index must be 1..4, got {k_idx}")
            style = str(dk["badge_style"]).strip() if dk.get("badge_style") is not None else None
            if style is not None and style not in BADGE_STYLES:
                warnings.append(f"Unknown badge_style {style!r} on D{k_idx}, using framed")
                style = "framed"
            icon = str(dk["icon"]).strip() if dk.get("icon") is not None else None
            if icon is not None and icon not in BADGE_ICONS:
                warnings.append(f"Unknown icon {icon!r} on D{k_idx}, ignoring")
                icon = ""
            display_keys.append(
                AiDisplayKeyPlan(
                    key_index=k_idx,
                    profile=int(dk["profile"]) if dk.get("profile") is not None else None,
                    text=str(dk["text"]) if dk.get("text") is not None else None,
                    badge_style=style,
                    icon=icon,
                    bg_color=str(dk["bg_color"]) if dk.get("bg_color") is not None else None,
                    fg_color=str(dk["fg_color"]) if dk.get("fg_color") is not None else None,
                    accent_color=(
                        str(dk["accent_color"]) if dk.get("accent_color") is not None else None
                    ),
                    action_type=(
                        str(dk["action_type"]) if dk.get("action_type") is not None else None
                    ),
                    action_value=(
                        str(dk["action_value"]) if dk.get("action_value") is not None else None
                    ),
                    upload=bool(dk.get("upload", True)),
                )
            )

    return AiActionPlan(
        summary=summary,
        config_patch=config_patch,
        macro=macro_plan,
        remaps=remaps,
        display_keys=display_keys,
        warnings=warnings,
    )


def build_system_prompt(layout: str = "iso_no") -> str:
    """Build concise system prompt instructing an LLM to emit valid JSON plans."""
    schema = build_capability_schema(layout)
    compact = {
        "lighting_effects": schema["lighting_effects"],
        "badge_styles": schema["badge_styles"],
        "badge_icons": schema["badge_icons"],
        "display_key_actions": schema["display_key_actions"],
        "dock_menu_apps": schema["dock_menu_apps"],
        "macro_dsl_examples": schema["macro_dsl"]["examples"],
    }
    return (
        "You are a configuration and macro compiler for the Mountain Everest Max keyboard "
        "(everest-basecamp-linux). Return ONLY a single valid JSON object matching this shape:\n"
        '{"summary": "...", "config_patch": {}, "macro": {"target_key": "F1", '
        '"sequence": "Ctrl+Shift+C, wait:50, Enter", "mode": 1, "repeats": 1, '
        '"description": "..."}, "remaps": [{"src_key": "Caps Lock", "action": "Escape", '
        '"mods": []}], "display_keys": [{"key_index": 1, "text": "MUTE", "badge_style": '
        '"framed", "icon": "mute", "bg_color": "#161619", "fg_color": "#ececef", '
        '"accent_color": "#d97724", "action_type": "volume", "action_value": "mute", '
        '"upload": true}], "warnings": []}\n'
        "Omit unused keys. Never emit firmware flashing, SaveFlash, or plaintext secrets.\n"
        f"Capabilities: {json.dumps(compact)}"
    )


def build_hook_payload(prompt: str, task: str, config: AppConfig) -> dict[str, Any]:
    """Assemble the JSON payload sent to local command hooks or OpenAI endpoints."""
    prof = config.get_profile(config.active_profile)
    return {
        "task": task,
        "prompt": prompt,
        "layout": config.layout,
        "active_profile": config.active_profile,
        "game_mode": config.game_mode,
        "current_profile": asdict(prof),
        "dock": asdict(config.dock),
        "schema": build_capability_schema(config.layout),
    }


def invoke_command_hook(
    command: str,
    payload: dict[str, Any],
    timeout_sec: float = 30.0,
) -> str:
    """Execute a local AI hook CLI without shell interpolation."""
    argv = shlex.split(command)
    if not argv:
        raise ValueError("AI hook_command is empty")
    proc = subprocess.run(
        argv,
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        timeout=max(1.0, float(timeout_sec)),
        shell=False,
        check=False,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout).strip()
        raise RuntimeError(f"AI hook command exited {proc.returncode}: {err}")
    return proc.stdout


def _may_send_token(url: str) -> bool:
    """Allow secrets only over https or to this machine."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme == "https":
        return True
    host = parts.hostname or ""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def invoke_openai_hook(ai_cfg: AiConfig, payload: dict[str, Any]) -> str:
    """Call an OpenAI-compatible ``/chat/completions`` endpoint using stdlib urllib."""
    if not ai_cfg.model.strip():
        raise ValueError("AI model name is not configured")
    endpoint = ai_cfg.endpoint.rstrip("/")
    url = endpoint if endpoint.endswith("/chat/completions") else f"{endpoint}/chat/completions"

    body = {
        "model": ai_cfg.model.strip(),
        "temperature": 0.1,
        "messages": [
            {
                "role": "system",
                "content": build_system_prompt(str(payload.get("layout", "iso_no"))),
            },
            {
                "role": "user",
                "content": (
                    f"Task: {payload.get('task', 'auto')}\n"
                    f"Active profile: {payload.get('active_profile', 1)}\n"
                    f"Request: {payload.get('prompt', '')}\n"
                    f"Current profile JSON: {json.dumps(payload.get('current_profile', {}))}"
                ),
            },
        ],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    env_name = ai_cfg.api_key_env.strip()
    token = os.environ.get(env_name, "").strip() if env_name else ""
    if token and _may_send_token(url):
        # Unredirected, so a redirect cannot carry the token to another host
        req.add_unredirected_header("Authorization", f"Bearer {token}")
    elif token:
        log.warning("AI endpoint is neither https nor loopback, sending no API key")
    try:
        with urllib.request.urlopen(req, timeout=max(1.0, float(ai_cfg.timeout_sec))) as resp:
            raw_resp = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"AI endpoint HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"AI endpoint unreachable: {exc.reason}") from exc

    choices = raw_resp.get("choices", [])
    if not choices:
        raise RuntimeError("AI endpoint returned no choices")
    message = choices[0].get("message", {})
    content = message.get("content", "")
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("AI endpoint returned empty message content")
    return content


def request_ai_plan(prompt: str, config: AppConfig, task: str = "auto") -> AiActionPlan:
    """Invoke the configured AI hook and return a parsed, validated ``AiActionPlan``."""
    payload = build_hook_payload(prompt, task, config)
    if config.ai.hook_command.strip():
        raw_out = invoke_command_hook(
            config.ai.hook_command.strip(), payload, timeout_sec=config.ai.timeout_sec
        )
    elif config.ai.model.strip():
        raw_out = invoke_openai_hook(config.ai, payload)
    else:
        raise ValueError(
            "Configure either ai.hook_command or ai.endpoint + ai.model before generating a plan"
        )
    return parse_action_plan(raw_out, layout=config.layout)


def _draft_plan_config(plan: AiActionPlan, config: AppConfig) -> tuple[AppConfig, list[str]]:
    """Apply the config part of a plan to a copy and return it with the change list."""
    if "ai" in plan.config_patch:
        raise ValueError("An AI plan cannot change the ai section")
    draft = copy.deepcopy(config)
    changes = apply_config_patch(draft, plan.config_patch, trusted=True)
    for dk_plan in plan.display_keys:
        prof_num = dk_plan.profile or draft.active_profile
        fields = {
            key: value
            for key, value in asdict(dk_plan).items()
            if key not in ("key_index", "profile", "upload") and value is not None
        }
        key_patch = {"display_keys": {str(dk_plan.key_index): fields}}
        apply_config_patch(draft, {"profiles": {str(prof_num): key_patch}}, trusted=True)
        changes.append(f"updated D{dk_plan.key_index} (profile {prof_num})")
    return draft, changes


def plan_host_bindings(plan: AiActionPlan, config: AppConfig) -> list[str]:
    """List the command and url bindings the plan would add or change."""
    draft, _changes = _draft_plan_config(plan, config)
    return new_host_bindings(config, draft)


def apply_action_plan(
    plan: AiActionPlan,
    config: AppConfig,
    send_request: Callable[[dict[str, Any]], dict[str, Any]],
    save_cfg: Callable[[], Any],
    apply_hardware: bool = True,
    allow_commands: bool = False,
) -> dict[str, Any]:
    """Safely apply a validated ``AiActionPlan`` to config and optionally hardware.

    Set ``allow_commands`` only after a human accepted the bindings listed by
    ``plan_host_bindings``. A rejected plan leaves ``config`` unchanged.
    """
    errors: list[str] = []
    draft, applied = _draft_plan_config(plan, config)
    blocked = [] if allow_commands else new_host_bindings(config, draft)
    if blocked:
        raise ValueError(
            "Command and URL bindings need user approval (CLI: --allow-commands): "
            + "; ".join(blocked)
        )
    replace_config(config, draft)

    for dk_plan in plan.display_keys:
        prof_num = dk_plan.profile or config.active_profile
        dk = config.get_profile(prof_num).display_keys[str(dk_plan.key_index)]
        if apply_hardware and dk_plan.upload:
            img = render_badge_image(
                dk.text or f"D{dk_plan.key_index}",
                bg_color=parse_hex_color(dk.bg_color),
                fg_color=parse_hex_color(dk.fg_color),
                accent_color=parse_hex_color(dk.accent_color),
                style=dk.badge_style,
                icon=dk.icon,
            )
            out_dir = default_config_path().parent / "generated"
            out_dir.mkdir(parents=True, exist_ok=True)
            out_path = out_dir / f"d{dk_plan.key_index}_p{prof_num}.png"
            img.save(out_path, "PNG")
            resp = send_request(
                {
                    "cmd": "upload_display_key",
                    "key_index": dk_plan.key_index,
                    "profile": prof_num,
                    "image_path": str(out_path),
                }
            )
            if resp.get("ok"):
                applied.append(f"uploaded D{dk_plan.key_index} badge")
            else:
                errors.append(f"upload D{dk_plan.key_index}: {resp.get('error')}")

    save_cfg()
    if apply_hardware:
        send_request({"cmd": "reload_config"})

        for rm in plan.remaps:
            if rm.kind == "target_key" and rm.mods > 0:
                resp = send_request(
                    {
                        "cmd": "set_shortcut",
                        "src_dll_id": rm.src_dll_id,
                        "target_dll_id": rm.value,
                        "mods": rm.mods,
                    }
                )
            else:
                resp = send_request(
                    {"cmd": "remap_key", "src_dll_id": rm.src_dll_id, "value": rm.value}
                )
            if resp.get("ok"):
                applied.append(f"remapped {rm.src_key} -> {rm.action}")
            else:
                errors.append(f"remap {rm.src_key}: {resp.get('error')}")

        if plan.macro is not None and plan.macro.target_dll_id is not None and plan.macro.steps:
            hw_steps = [
                {
                    "key_byte": int(s["key_byte"]),
                    "page": int(s.get("page", 0)),
                    "action": int(s.get("action", 1)),
                    "delay_ms": int(s.get("delay_ms", 20)),
                }
                for s in plan.macro.steps
            ]
            resp = send_request(
                {
                    "cmd": "set_macro",
                    "src_dll_id": plan.macro.target_dll_id,
                    "steps": hw_steps,
                    "mode": plan.macro.mode,
                    "repeats": plan.macro.repeats,
                }
            )
            if resp.get("ok"):
                applied.append(f"uploaded macro ({len(hw_steps)} steps) to {plan.macro.target_key}")
            else:
                errors.append(f"macro {plan.macro.target_key}: {resp.get('error')}")

    return {"ok": len(errors) == 0, "applied": applied, "errors": errors}
