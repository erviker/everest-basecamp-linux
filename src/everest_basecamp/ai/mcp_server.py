"""Built-in stdio JSON-RPC 2.0 MCP server for Everest Base Camp AI hooks."""

from __future__ import annotations

import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable

from ..config.store import (
    DisplayKeyConfig,
    apply_config_patch,
    default_config_path,
    load_config,
    save_config,
)
from ..data import load_functions, load_keymap
from ..protocol.display import render_badge_image
from ..protocol.lighting import parse_hex_color
from .macro_dsl import (
    build_capability_schema,
    compile_macro_sequence,
    resolve_action_value,
    resolve_key_entry,
    text_to_macro_steps,
)

MCP_PROTOCOL_VERSION = "2024-11-05"

DispatchFn = Callable[[dict[str, Any]], dict[str, Any]]

MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "everest_get_info",
        "description": "Read connected Mountain Everest Max firmware, active profile, and module status.",
        "inputSchema": {
            "type": "object",
            "properties": {"subdevices": {"type": "boolean", "default": False}},
        },
    },
    {
        "name": "everest_get_config",
        "description": "Read the full persistent everest-basecamp JSON configuration.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "everest_patch_config",
        "description": "Validate and apply a partial JSON config patch (profiles, display_keys, dock, game_mode). Bindings of type command or url and the ai section can only be changed by the user.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "patch": {"type": "object", "description": "Partial AppConfig patch object"},
                "reload_daemon": {"type": "boolean", "default": True},
            },
            "required": ["patch"],
        },
    },
    {
        "name": "everest_list_keys",
        "description": "Search key names, dll_ids, and special function codes for macro authoring and remapping.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "layout": {"type": "string", "enum": ["iso_no", "ansi"]},
                "query": {"type": "string", "default": ""},
            },
        },
    },
    {
        "name": "everest_remap_key",
        "description": "Remap a physical key or bind a modifier shortcut by key name or dll_id.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "src_key": {"type": "string", "description": "Source key name or dll_id"},
                "action": {
                    "type": "string",
                    "description": "Target key, media:mute, default, disable, etc.",
                },
                "mods": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional modifiers: ctrl, shift, alt, win",
                },
            },
            "required": ["src_key", "action"],
        },
    },
    {
        "name": "everest_build_macro",
        "description": "Dry-run compile a macro DSL sequence or plain text into hardware step dicts.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "sequence": {"type": "string", "description": "e.g. Ctrl+Shift+C, wait:50, Enter"},
                "text": {"type": "string", "description": "Plain text expanded to key taps"},
                "delay_ms": {"type": "integer", "default": 20},
                "layout": {"type": "string", "enum": ["iso_no", "ansi"]},
            },
        },
    },
    {
        "name": "everest_set_macro",
        "description": "Compile a macro DSL sequence/text/steps and upload it to a target key on hardware.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "target_key": {"type": "string", "description": "Target key name or dll_id"},
                "sequence": {"type": "string"},
                "text": {"type": "string"},
                "steps": {"type": "array", "items": {"type": "object"}},
                "delay_ms": {"type": "integer", "default": 20},
                "mode": {"type": "integer", "enum": [1, 3, 4], "default": 1},
                "repeats": {"type": "integer", "minimum": 1, "maximum": 255, "default": 1},
            },
            "required": ["target_key"],
        },
    },
    {
        "name": "everest_configure_display_key",
        "description": "Configure one Numpad OLED display key (D1..D4) badge style, icon, colors, action, and optionally upload. Actions of type command or url can only be set by the user.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "key_index": {"type": "integer", "minimum": 1, "maximum": 4},
                "profile": {"type": "integer", "minimum": 1, "maximum": 5},
                "text": {"type": "string"},
                "badge_style": {
                    "type": "string",
                    "enum": ["framed", "solid_bar", "minimal", "split"],
                },
                "icon": {"type": "string"},
                "bg_color": {"type": "string"},
                "fg_color": {"type": "string"},
                "accent_color": {"type": "string"},
                "action_type": {"type": "string"},
                "action_value": {"type": "string"},
                "upload": {"type": "boolean", "default": True},
            },
            "required": ["key_index"],
        },
    },
    {
        "name": "everest_set_lighting",
        "description": "Apply a hardware RGB lighting effect.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "effect": {"type": "string"},
                "color1": {"type": "string", "default": "#d97724"},
                "color2": {"type": "string", "default": "#161619"},
                "color_mode": {
                    "type": "string",
                    "enum": ["single", "dual", "rainbow"],
                    "default": "single",
                },
                "brightness": {"type": "integer", "minimum": 0, "maximum": 100, "default": 80},
                "speed": {"type": "integer", "minimum": 0, "maximum": 100, "default": 50},
                "direction": {"type": "string", "default": "right"},
                "profile": {"type": "integer", "minimum": 1, "maximum": 5},
            },
            "required": ["effect"],
        },
    },
    {
        "name": "everest_set_profile",
        "description": "Switch the active hardware profile slot (1..5).",
        "inputSchema": {
            "type": "object",
            "properties": {"profile": {"type": "integer", "minimum": 1, "maximum": 5}},
            "required": ["profile"],
        },
    },
    {
        "name": "everest_set_game_mode",
        "description": "Enable or disable hardware Game Mode.",
        "inputSchema": {
            "type": "object",
            "properties": {"enabled": {"type": "boolean"}},
            "required": ["enabled"],
        },
    },
]


def _text_result(payload: Any, is_error: bool = False) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps(payload, indent=2)}],
        "isError": is_error,
    }


def _reload_daemon(dispatch_fn: DispatchFn) -> bool:
    try:
        return bool(dispatch_fn({"cmd": "reload_config"}).get("ok"))
    except OSError:
        return False


def _call_tool(
    name: str,
    args: dict[str, Any],
    dispatch_fn: DispatchFn,
    config_path: Path | None,
) -> dict[str, Any]:
    cfg = load_config(config_path)
    layout = str(args.get("layout") or cfg.layout)
    keymap = load_keymap(layout)
    funcs = load_functions()

    if name == "everest_get_info":
        resp = dispatch_fn({"cmd": "info", "subdevices": bool(args.get("subdevices", False))})
        return _text_result(resp, is_error=not resp.get("ok"))

    if name == "everest_get_config":
        return _text_result(asdict(cfg))

    if name == "everest_patch_config":
        patch = args.get("patch")
        if not isinstance(patch, dict):
            raise ValueError("patch argument must be an object")
        changes = apply_config_patch(cfg, patch)
        save_config(cfg, config_path)
        reloaded = bool(args.get("reload_daemon", True)) and _reload_daemon(dispatch_fn)
        return _text_result({"ok": True, "changes": changes, "reloaded": reloaded})

    if name == "everest_list_keys":
        q = str(args.get("query", "")).strip().lower()
        keys = [
            {"dll_id": int(k["dll_id"]), "full_name": str(k["full_name"]), "label": str(k["label"])}
            for k in keymap
            if k.get("physical")
            and (
                not q
                or q in str(k.get("full_name", "")).lower()
                or q in str(k.get("label", "")).lower()
            )
        ]
        matched_funcs: dict[str, dict[str, int]] = {}
        for cat, items in funcs.items():
            hits = {
                fn: code
                for fn, code in items.items()
                if not q or q in fn.lower() or q in cat.lower()
            }
            if hits:
                matched_funcs[cat] = hits
        return _text_result({"layout": layout, "keys": keys, "functions": matched_funcs})

    if name == "everest_remap_key":
        src = resolve_key_entry(args["src_key"], keymap)
        if src is None:
            raise ValueError(f"Unknown source key: {args['src_key']!r}")
        kind, val = resolve_action_value(args["action"], keymap, funcs)
        raw_mods = args.get("mods", [])
        mod_bits = 0
        if isinstance(raw_mods, list):
            low_mods = {str(m).lower() for m in raw_mods}
            if "ctrl" in low_mods or "control" in low_mods:
                mod_bits |= 1
            if "shift" in low_mods:
                mod_bits |= 2
            if "alt" in low_mods:
                mod_bits |= 4
            if "win" in low_mods or "super" in low_mods or "meta" in low_mods:
                mod_bits |= 8
        if kind == "target_key" and mod_bits > 0:
            resp = dispatch_fn(
                {
                    "cmd": "set_shortcut",
                    "src_dll_id": int(src["dll_id"]),
                    "target_dll_id": val,
                    "mods": mod_bits,
                }
            )
        else:
            resp = dispatch_fn({"cmd": "remap_key", "src_dll_id": int(src["dll_id"]), "value": val})
        return _text_result(resp, is_error=not resp.get("ok"))

    if name == "everest_build_macro":
        delay_ms = int(args.get("delay_ms", 20))
        if args.get("sequence"):
            steps = compile_macro_sequence(str(args["sequence"]), keymap, delay_ms)
        elif args.get("text"):
            steps = text_to_macro_steps(str(args["text"]), keymap, delay_ms)
        else:
            raise ValueError("Provide either 'sequence' or 'text'")
        total_ms = sum(int(s["delay_ms"]) for s in steps)
        return _text_result({"step_count": len(steps), "total_ms": total_ms, "steps": steps})

    if name == "everest_set_macro":
        target = resolve_key_entry(args["target_key"], keymap)
        if target is None:
            raise ValueError(f"Unknown target key: {args['target_key']!r}")
        delay_ms = int(args.get("delay_ms", 20))
        if isinstance(args.get("steps"), list) and args["steps"]:
            steps = args["steps"]
        elif args.get("sequence"):
            steps = compile_macro_sequence(str(args["sequence"]), keymap, delay_ms)
        elif args.get("text"):
            steps = text_to_macro_steps(str(args["text"]), keymap, delay_ms)
        else:
            raise ValueError("Provide 'sequence', 'text', or 'steps'")
        hw_steps = [
            {
                "key_byte": int(s["key_byte"]),
                "page": int(s.get("page", 0)),
                "action": int(s.get("action", 1)),
                "delay_ms": int(s.get("delay_ms", delay_ms)),
            }
            for s in steps
        ]
        resp = dispatch_fn(
            {
                "cmd": "set_macro",
                "src_dll_id": int(target["dll_id"]),
                "steps": hw_steps,
                "mode": int(args.get("mode", 1)),
                "repeats": int(args.get("repeats", 1)),
            }
        )
        return _text_result(
            {"ok": bool(resp.get("ok")), "step_count": len(hw_steps), "response": resp},
            is_error=not resp.get("ok"),
        )

    if name == "everest_configure_display_key":
        key_index = int(args["key_index"])
        prof_num = int(args.get("profile") or cfg.active_profile)
        dk_patch = {
            k: args[k]
            for k in (
                "text",
                "badge_style",
                "icon",
                "bg_color",
                "fg_color",
                "accent_color",
                "action_type",
                "action_value",
            )
            if k in args and args[k] is not None
        }
        apply_config_patch(
            cfg, {"profiles": {str(prof_num): {"display_keys": {str(key_index): dk_patch}}}}
        )
        save_config(cfg, config_path)
        reloaded = _reload_daemon(dispatch_fn)
        upload_resp: dict[str, Any] | None = None
        if bool(args.get("upload", True)):
            dk = cfg.get_profile(prof_num).display_keys.setdefault(
                str(key_index), DisplayKeyConfig()
            )
            img = render_badge_image(
                dk.text or f"D{key_index}",
                bg_color=parse_hex_color(dk.bg_color),
                fg_color=parse_hex_color(dk.fg_color),
                accent_color=parse_hex_color(dk.accent_color),
                style=dk.badge_style,
                icon=dk.icon,
            )
            base_dir = (config_path or default_config_path()).parent / "generated"
            base_dir.mkdir(parents=True, exist_ok=True)
            out_path = base_dir / f"d{key_index}_p{prof_num}.png"
            img.save(out_path, "PNG")
            upload_resp = dispatch_fn(
                {
                    "cmd": "upload_display_key",
                    "key_index": key_index,
                    "profile": prof_num,
                    "image_path": str(out_path),
                }
            )
        return _text_result(
            {
                "ok": upload_resp is None or bool(upload_resp.get("ok")),
                "reloaded": reloaded,
                "upload": upload_resp,
            },
            is_error=upload_resp is not None and not upload_resp.get("ok"),
        )

    if name == "everest_set_lighting":
        resp = dispatch_fn(
            {
                "cmd": "apply_lighting",
                "effect": str(args["effect"]),
                "color1": str(args.get("color1", "#d97724")),
                "color2": str(args.get("color2", "#161619")),
                "color_mode": str(args.get("color_mode", "single")),
                "brightness": int(args.get("brightness", 80)),
                "speed": int(args.get("speed", 50)),
                "direction": str(args.get("direction", "right")),
                "profile": args.get("profile"),
                "save_flash": False,
            }
        )
        return _text_result(resp, is_error=not resp.get("ok"))

    if name == "everest_set_profile":
        resp = dispatch_fn({"cmd": "set_profile", "profile": int(args["profile"])})
        return _text_result(resp, is_error=not resp.get("ok"))

    if name == "everest_set_game_mode":
        resp = dispatch_fn({"cmd": "set_game_mode", "enabled": bool(args["enabled"])})
        return _text_result(resp, is_error=not resp.get("ok"))

    raise ValueError(f"Unknown MCP tool: {name!r}")


def handle_jsonrpc_message(
    msg: dict[str, Any],
    dispatch_fn: DispatchFn,
    config_path: Path | None = None,
) -> dict[str, Any] | None:
    """Handle one JSON-RPC 2.0 MCP message and return a response dict (or None for notifications)."""
    method = str(msg.get("method", ""))
    msg_id = msg.get("id")
    raw_params = msg.get("params")
    params: dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}

    if method.startswith("notifications/"):
        return None

    try:
        if method == "initialize":
            result: Any = {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {}, "resources": {}},
                "serverInfo": {"name": "everest-basecamp", "version": "0.2.0"},
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": MCP_TOOLS}
        elif method == "tools/call":
            tool_name = str(params.get("name", ""))
            raw_args = params.get("arguments")
            tool_args: dict[str, Any] = raw_args if isinstance(raw_args, dict) else {}
            try:
                result = _call_tool(tool_name, tool_args, dispatch_fn, config_path)
            except Exception as exc:
                result = _text_result({"ok": False, "error": str(exc)}, is_error=True)
        elif method == "resources/list":
            result = {
                "resources": [
                    {
                        "uri": "everest://config",
                        "name": "Everest Base Camp Config",
                        "mimeType": "application/json",
                    },
                    {
                        "uri": "everest://schema",
                        "name": "Everest Capability Schema",
                        "mimeType": "application/json",
                    },
                ]
            }
        elif method == "resources/read":
            uri = str(params.get("uri", ""))
            cfg = load_config(config_path)
            if uri == "everest://config":
                body = json.dumps(asdict(cfg), indent=2)
            elif uri == "everest://schema":
                body = json.dumps(build_capability_schema(cfg.layout), indent=2)
            else:
                raise ValueError(f"Unknown resource URI: {uri!r}")
            result = {"contents": [{"uri": uri, "mimeType": "application/json", "text": body}]}
        else:
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }
    except Exception as exc:
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": -32000, "message": str(exc)},
        }

    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def serve_mcp_stdio(dispatch_fn: DispatchFn | None = None) -> int:
    """Run line-delimited JSON-RPC 2.0 MCP server on stdin/stdout."""
    if dispatch_fn is None:
        from ..daemon.service import send_ipc_request

        def _default_dispatch(req: dict[str, Any]) -> dict[str, Any]:
            try:
                return send_ipc_request(req, timeout=8.0)
            except OSError as exc:
                return {"ok": False, "error": f"Daemon unreachable: {exc}"}

        dispatch_fn = _default_dispatch

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            err_resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            sys.stdout.write(json.dumps(err_resp) + "\n")
            sys.stdout.flush()
            continue
        resp = handle_jsonrpc_message(msg, dispatch_fn)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
    return 0
