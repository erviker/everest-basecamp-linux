"""Pure, Qt-free key resolution, macro DSL compiler, and capability schema."""

from __future__ import annotations

from typing import Any

from ..data import load_functions, load_keymap
from ..protocol.constants import DOCK_BUTTON_NAMES, DOCK_MENU_APP_NAMES
from ..protocol.display import BADGE_ICONS, BADGE_STYLES
from ..protocol.lighting import Effect

_KEY_ALIASES: dict[str, tuple[str, ...]] = {
    "ctrl": ("Control Left", "LCtrl"),
    "lctrl": ("Control Left", "LCtrl"),
    "control": ("Control Left", "LCtrl"),
    "rctrl": ("Control Right", "RCtrl"),
    "shift": ("Shift Left", "LShift"),
    "lshift": ("Shift Left", "LShift"),
    "rshift": ("Shift Right", "RShift"),
    "alt": ("Alt Left", "Alt"),
    "lalt": ("Alt Left", "Alt"),
    "altgr": ("Alt Gr",),
    "ralt": ("Alt Gr",),
    "win": ("Win L",),
    "lwin": ("Win L",),
    "super": ("Win L",),
    "meta": ("Win L",),
    "rwin": ("Win R",),
    "enter": ("Enter",),
    "return": ("Enter",),
    "esc": ("Escape",),
    "escape": ("Escape",),
    "space": ("Space",),
    "spacebar": ("Space",),
    "tab": ("Tab",),
    "bksp": ("Backspace",),
    "backspace": ("Backspace",),
    "del": ("Delete",),
    "delete": ("Delete",),
    "ins": ("Insert",),
    "insert": ("Insert",),
    "pgup": ("Page Up",),
    "pageup": ("Page Up",),
    "pgdn": ("Page Down",),
    "pagedown": ("Page Down",),
    "up": ("Arrow Up",),
    "down": ("Arrow Down",),
    "left": ("Arrow Left",),
    "right": ("Arrow Right",),
    "capslock": ("Caps Lock",),
    "caps": ("Caps Lock",),
    "numlock": ("Num Lock",),
    "scrolllock": ("Scroll Lock",),
    "prtsc": ("Print Screen",),
    "printscreen": ("Print Screen",),
    "numenter": ("Numpad Enter",),
}

_SHIFTED_CHAR_MAP: dict[str, str] = {
    "!": "1",
    '"': "2",
    "#": "3",
    "$": "4",
    "%": "5",
    "&": "7",
    "/": "7",
    "(": "8",
    ")": "9",
    "=": "0",
    "?": "+",
}


def resolve_key_entry(
    name_or_id: str | int,
    keymap: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Find a keymap entry by numeric ``dll_id``, name, label, or common alias."""
    if isinstance(name_or_id, int) or (
        isinstance(name_or_id, str) and name_or_id.strip().isdigit()
    ):
        target_id = int(name_or_id)
        for entry in keymap:
            if int(entry["dll_id"]) == target_id:
                return entry
        return None

    raw = str(name_or_id).strip()
    if not raw:
        return None
    low = raw.lower()
    compact = low.replace(" ", "").replace("_", "").replace("-", "")

    by_full = {str(k.get("full_name", "")).lower(): k for k in keymap}
    by_label = {str(k.get("label", "")).lower(): k for k in keymap}

    if low in by_full:
        return by_full[low]
    if low in by_label:
        return by_label[low]

    if compact in _KEY_ALIASES:
        for cand in _KEY_ALIASES[compact]:
            clow = cand.lower()
            if clow in by_full:
                return by_full[clow]
            if clow in by_label:
                return by_label[clow]

    for key in keymap:
        full_compact = str(key.get("full_name", "")).lower().replace(" ", "").replace("_", "")
        if full_compact == compact:
            return key
    return None


def resolve_action_value(
    target: str | int,
    keymap: list[dict[str, Any]],
    functions: dict[str, dict[str, int]] | None = None,
) -> tuple[str, int]:
    """Resolve a target action into ``('target_key', dll_id)`` or ``('key', code)``."""
    funcs = functions if functions is not None else load_functions()
    if isinstance(target, int):
        return ("key", target)

    text = str(target).strip()
    low = text.lower()
    if low in ("default", "restore", "reset", "255"):
        return ("key", 255)
    if low in ("disable", "none", "off", "0"):
        return ("key", 0)
    if text.isdigit():
        return ("key", int(text))

    if ":" in text:
        cat, name = text.split(":", 1)
        cat_l = cat.strip().lower()
        name_l = name.strip().lower().replace(" ", "_").replace("-", "_")
        cat_map = funcs.get(cat_l, {})
        if name_l in cat_map:
            return ("key", int(cat_map[name_l]))
        if cat_l == "key":
            entry = resolve_key_entry(name.strip(), keymap)
            if entry is not None:
                return ("target_key", int(entry["dll_id"]))
            raise ValueError(f"Unknown target key: {name.strip()!r}")
        raise ValueError(f"Unknown function {text!r}")

    norm = low.replace(" ", "_").replace("-", "_")
    for cat in ("media", "mouse", "profile", "system", "special"):
        cat_map = funcs.get(cat, {})
        if norm in cat_map:
            return ("key", int(cat_map[norm]))

    entry = resolve_key_entry(text, keymap)
    if entry is not None:
        return ("target_key", int(entry["dll_id"]))
    raise ValueError(f"Cannot resolve action target: {target!r}")


def text_to_macro_steps(
    text: str,
    keymap: list[dict[str, Any]],
    delay_ms: int = 20,
) -> list[dict[str, Any]]:
    """Expand plain text into hardware macro step dicts with Left Shift wrapping."""
    steps: list[dict[str, Any]] = []
    delay = max(1, min(10000, int(delay_ms)))
    shift_entry = resolve_key_entry("Shift Left", keymap)
    shift_id = int(shift_entry["dll_id"]) if shift_entry else None
    shift_name = str(shift_entry["full_name"]) if shift_entry else "Shift Left"

    for ch in text:
        if ch == " ":
            entry = resolve_key_entry("Space", keymap)
            need_shift = False
        elif ch == "\n":
            entry = resolve_key_entry("Enter", keymap)
            need_shift = False
        elif ch == "\t":
            entry = resolve_key_entry("Tab", keymap)
            need_shift = False
        elif ch.isalpha():
            need_shift = ch.isupper()
            entry = resolve_key_entry(ch.upper(), keymap) or resolve_key_entry(ch.lower(), keymap)
        else:
            entry = resolve_key_entry(ch, keymap)
            need_shift = False
            if entry is None and ch in _SHIFTED_CHAR_MAP:
                entry = resolve_key_entry(_SHIFTED_CHAR_MAP[ch], keymap)
                need_shift = True
        if entry is None:
            continue
        dll_id = int(entry["dll_id"])
        name = str(entry["full_name"])
        if need_shift and shift_id is not None:
            steps.append(
                {
                    "key_byte": shift_id,
                    "key_name": shift_name,
                    "page": 0,
                    "action": 1,
                    "delay_ms": delay,
                }
            )
        steps.append(
            {"key_byte": dll_id, "key_name": name, "page": 0, "action": 1, "delay_ms": delay}
        )
        steps.append(
            {"key_byte": dll_id, "key_name": name, "page": 0, "action": 2, "delay_ms": delay}
        )
        if need_shift and shift_id is not None:
            steps.append(
                {
                    "key_byte": shift_id,
                    "key_name": shift_name,
                    "page": 0,
                    "action": 2,
                    "delay_ms": delay,
                }
            )
    return steps


def _make_step(entry: dict[str, Any], action: int, delay_ms: int) -> dict[str, Any]:
    return {
        "key_byte": int(entry["dll_id"]),
        "key_name": str(entry["full_name"]),
        "page": 0,
        "action": action,
        "delay_ms": max(1, min(10000, int(delay_ms))),
    }


def compile_macro_sequence(
    sequence: str,
    keymap: list[dict[str, Any]],
    default_delay_ms: int = 20,
) -> list[dict[str, Any]]:
    """Compile a concise human-readable macro DSL string into step dicts.

    Supported tokens separated by commas or newlines:
      - ``Ctrl+Shift+C`` / ``Alt+Tab`` (chord pressed in order, released reversed)
      - ``down:Shift Left`` / ``up:Shift Left`` / ``tap:Enter``
      - ``wait:250`` / ``delay:250`` (adds ms to the previous step delay)
      - ``text:git status`` (expands plain text via ``text_to_macro_steps``)
      - ``Enter`` / ``F5`` / ``Space`` (single tap)
    """
    steps: list[dict[str, Any]] = []
    delay = max(1, min(10000, int(default_delay_ms)))
    raw_tokens: list[str] = []
    for line in sequence.splitlines():
        for part in line.split(","):
            tok = part.strip()
            if tok:
                raw_tokens.append(tok)

    for tok in raw_tokens:
        low = tok.lower()
        if low.startswith("wait:") or low.startswith("delay:"):
            ms_str = tok.split(":", 1)[1].strip().rstrip("ms").strip()
            wait_ms = max(1, min(10000, int(ms_str)))
            if steps:
                steps[-1]["delay_ms"] = min(10000, int(steps[-1]["delay_ms"]) + wait_ms)
            else:
                delay = wait_ms
            continue
        if low.startswith("text:"):
            payload = tok.split(":", 1)[1]
            steps.extend(text_to_macro_steps(payload, keymap, delay_ms=delay))
            continue
        if low.startswith("down:") or low.startswith("up:") or low.startswith("tap:"):
            op, key_name = tok.split(":", 1)
            entry = resolve_key_entry(key_name.strip(), keymap)
            if entry is None:
                raise ValueError(f"Unknown key in macro token {tok!r}")
            op_l = op.strip().lower()
            if op_l == "down":
                steps.append(_make_step(entry, 1, delay))
            elif op_l == "up":
                steps.append(_make_step(entry, 2, delay))
            else:
                steps.append(_make_step(entry, 1, delay))
                steps.append(_make_step(entry, 2, delay))
            continue
        if "+" in tok and len(tok) > 1:
            parts = [p.strip() for p in tok.split("+") if p.strip()]
            resolved: list[dict[str, Any]] = []
            for p in parts:
                entry = resolve_key_entry(p, keymap)
                if entry is None:
                    raise ValueError(f"Unknown key {p!r} in chord {tok!r}")
                resolved.append(entry)
            for entry in resolved:
                steps.append(_make_step(entry, 1, delay))
            for entry in reversed(resolved):
                steps.append(_make_step(entry, 2, delay))
            continue
        entry = resolve_key_entry(tok, keymap)
        if entry is None:
            raise ValueError(f"Unknown key in macro sequence: {tok!r}")
        steps.append(_make_step(entry, 1, delay))
        steps.append(_make_step(entry, 2, delay))

    return steps


def build_capability_schema(layout: str = "iso_no") -> dict[str, Any]:
    """Return a machine-readable capability schema for AI hooks and MCP tools."""
    keymap = load_keymap(layout)
    funcs = load_functions()
    return {
        "device": "Mountain Everest Max (3282:0001)",
        "layout": layout,
        "safety_constraints": [
            "Firmware flashing, bootloader, sector erase/write, and SaveFlash reset commands are disabled.",
            "Only api_key_env (environment variable name) may be configured, never plaintext secrets.",
            "Actions of type command and url and the ai section need approval from the user.",
        ],
        "lighting_effects": [e.name.lower() for e in Effect],
        "badge_styles": list(BADGE_STYLES),
        "badge_icons": list(BADGE_ICONS),
        "display_key_actions": ["none", "command", "media", "volume", "profile", "lock", "url"],
        "dock_menu_apps": list(DOCK_MENU_APP_NAMES),
        "dock_buttons": list(DOCK_BUTTON_NAMES),
        "functions": funcs,
        "macro_dsl": {
            "examples": [
                "Ctrl+Shift+C, wait:50, Enter",
                "text:git status, Enter",
                "down:Shift Left, tap:A, up:Shift Left",
            ],
            "modes": {"1": "once", "3": "toggle", "4": "hold"},
            "max_steps": 1000,
        },
        "keys": [
            {"dll_id": int(k["dll_id"]), "full_name": str(k["full_name"]), "label": str(k["label"])}
            for k in keymap
            if k.get("physical")
        ],
    }
