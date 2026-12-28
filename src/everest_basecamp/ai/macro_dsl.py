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

# Keys to hold for each position in the "chars" field of a keymap entry
_LEVEL_MODIFIERS = (None, "Shift Left", "Alt Gr")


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
    return find_key_by_name(str(name_or_id), keymap)


def find_key_by_name(name: str, keymap: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Find a keymap entry by name, label or alias, never by ``dll_id``."""
    raw = name.strip()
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


def _keys_for_char(char: str, keymap: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return the keys to press in order to type ``char``, modifier first."""
    for entry in keymap:
        level = str(entry.get("chars", "")).find(char)
        if level < 0:
            continue
        modifier = _LEVEL_MODIFIERS[level]
        return [k for k in keymap if modifier and k["full_name"] == modifier] + [entry]
    raise ValueError(f"No direct key for the character {char!r} in this layout")


def _keys_for_token(name: str, keymap: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Resolve a macro key name, where a single character is never a ``dll_id``."""
    entry = find_key_by_name(name, keymap) if len(name) == 1 else resolve_key_entry(name, keymap)
    if entry is not None:
        return [entry]
    if len(name) == 1:
        return _keys_for_char(name, keymap)
    raise ValueError(f"Unknown key in macro sequence: {name!r}")


def _tap(entries: list[dict[str, Any]], delay_ms: int) -> list[dict[str, Any]]:
    """Press keys in order and release them in reverse."""
    return [_make_step(entry, 1, delay_ms) for entry in entries] + [
        _make_step(entry, 2, delay_ms) for entry in reversed(entries)
    ]


def text_to_macro_steps(
    text: str,
    keymap: list[dict[str, Any]],
    delay_ms: int = 20,
) -> list[dict[str, Any]]:
    """Expand plain text into macro steps, raising ``ValueError`` for untypable characters."""
    steps: list[dict[str, Any]] = []
    for char in text:
        steps.extend(_tap(_keys_for_char(char, keymap), delay_ms))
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
            taps = _tap(_keys_for_token(key_name.strip(), keymap), delay)
            wanted = {"down": (1,), "up": (2,)}.get(op.strip().lower(), (1, 2))
            steps.extend(step for step in taps if step["action"] in wanted)
            continue
        if "+" in tok and len(tok) > 1:
            # "Ctrl++" is a chord with the plus key itself
            names = [*tok[:-2].split("+"), "+"] if tok.endswith("++") else tok.split("+")
            chord: list[dict[str, Any]] = []
            for name in filter(None, map(str.strip, names)):
                chord.extend(k for k in _keys_for_token(name, keymap) if k not in chord)
            steps.extend(_tap(chord, delay))
            continue
        steps.extend(_tap(_keys_for_token(tok, keymap), delay))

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
