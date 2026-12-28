"""Reads and validates alert files, one JSON file per alert."""

from __future__ import annotations

import json
import math
import re
import shlex
from collections.abc import Callable
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

from PIL import Image

from ..config.store import DisplayKeyConfig
from ..daemon.overlay import KeyAction, OverlayKey
from ..protocol.constants import DISPLAY_KEY_SIZE
from ..protocol.display import (
    BADGE_ICONS,
    BADGE_STYLES,
    image_to_rgb565_le,
    load_image_rgb565_le,
    render_badge_image,
)
from ..protocol.lighting import RGB, parse_hex_color

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_COLOR = re.compile(r"#[0-9A-Fa-f]{6}")
_ALERT_FIELDS = {"name", "color", "priority", "ttl_sec", "keys"}
_KEY_FIELDS = {f.name for f in fields(DisplayKeyConfig)}
_MEDIA_VALUES = ("play-pause", "play", "pause", "next", "previous", "stop")
_VOLUME_VALUES = ("mute", "up", "down")


class AlertError(ValueError):
    """An alert is missing or its file has a mistake the user can fix."""


@dataclass(frozen=True)
class Alert:
    name: str
    color: RGB
    priority: int
    ttl_sec: float | None  # None lasts until cleared
    keys: dict[int, OverlayKey]


def check_name(name: object) -> str:
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise AlertError(
            f"Invalid alert name {name!r}. Use letters, digits, dot, dash, and underscore"
        )
    return name


def load_alert(directory: Path, name: object) -> Alert:
    """Load one alert by name. Raises AlertError with the reason it cannot be used."""
    path = directory / f"{check_name(name)}.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise AlertError(f"Alert {name!r} not found, expected {path}") from None
    except (OSError, ValueError) as exc:
        raise AlertError(f"{path.name}: {exc}") from exc
    try:
        return _parse_alert(raw, path)
    except AlertError as exc:
        raise AlertError(f"{path.name}: {exc}") from exc


def load_all_alerts(directory: Path) -> tuple[list[Alert], dict[str, str]]:
    """Return usable alerts by falling priority, and the error for each bad file."""
    alerts: list[Alert] = []
    errors: dict[str, str] = {}
    for path in sorted(directory.glob("*.json")):
        try:
            alerts.append(load_alert(directory, path.stem))
        except AlertError as exc:
            errors[path.name] = str(exc)
    alerts.sort(key=lambda alert: -alert.priority)
    return alerts, errors


def _parse_alert(raw: Any, path: Path) -> Alert:
    if not isinstance(raw, dict):
        raise AlertError("the file must hold a JSON object")
    _refuse_unknown(raw, _ALERT_FIELDS, "field")
    if raw.get("name") != path.stem:
        raise AlertError(f"name must be {path.stem!r}, the same as the file name")
    priority = raw.get("priority", 0)
    if isinstance(priority, bool) or not isinstance(priority, int):
        raise AlertError("priority must be a whole number")
    keys = raw.get("keys", {})
    if not isinstance(keys, dict):
        raise AlertError('keys must be an object with "1" to "4"')
    _refuse_unknown(keys, {"1", "2", "3", "4"}, "key")
    return Alert(
        name=path.stem,
        color=_parse_color(raw.get("color"), "color"),
        priority=priority,
        ttl_sec=_parse_ttl(raw.get("ttl_sec")),
        keys={int(k): _parse_key(v, f"key {k}", path) for k, v in sorted(keys.items())},
    )


def _refuse_unknown(raw: dict[str, Any], allowed: set[str], what: str) -> None:
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise AlertError(f"unknown {what} {unknown[0]!r}, use {', '.join(sorted(allowed))}")


def _parse_color(value: object, where: str) -> RGB:
    if not isinstance(value, str) or not _COLOR.fullmatch(value):
        raise AlertError(f"{where} must be #RRGGBB, not {value!r}")
    return parse_hex_color(value)


def _parse_ttl(value: object) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AlertError("ttl_sec must be a number of seconds")
    if not math.isfinite(value) or value <= 0:
        raise AlertError("ttl_sec must be above 0")
    return float(value)


def _parse_key(raw: Any, where: str, path: Path) -> OverlayKey:
    if not isinstance(raw, dict):
        raise AlertError(f"{where} must be an object")
    _refuse_unknown(raw, _KEY_FIELDS, f"{where} field")
    if not all(isinstance(value, str) for value in raw.values()):
        raise AlertError(f"{where}: every field must be text")
    cfg = DisplayKeyConfig(**raw)
    return OverlayKey(_draw_key(cfg, where, path), _parse_action(cfg, where, path.stem))


def _draw_key(cfg: DisplayKeyConfig, where: str, path: Path) -> bytes:
    if cfg.image_path:
        try:
            image_path = path.parent / Path(cfg.image_path).expanduser()
            return load_image_rgb565_le(image_path, DISPLAY_KEY_SIZE)
        except (
            OSError,
            RuntimeError,
            ValueError,
            SyntaxError,
            Image.DecompressionBombError,
        ) as exc:
            raise AlertError(f"{where}: cannot use image_path: {exc}") from exc
    if cfg.badge_style not in BADGE_STYLES:
        raise AlertError(f"{where}: badge_style must be one of {', '.join(BADGE_STYLES)}")
    if cfg.icon not in BADGE_ICONS:
        raise AlertError(f"{where}: icon must be one of {', '.join(filter(None, BADGE_ICONS))}")
    if not cfg.text.strip() and not cfg.icon:
        raise AlertError(f"{where} needs text, icon, or image_path")
    image = render_badge_image(
        cfg.text,
        bg_color=_parse_color(cfg.bg_color, f"{where} bg_color"),
        fg_color=_parse_color(cfg.fg_color, f"{where} fg_color"),
        accent_color=_parse_color(cfg.accent_color, f"{where} accent_color"),
        style=cfg.badge_style,
        icon=cfg.icon,
    )
    return image_to_rgb565_le(image, DISPLAY_KEY_SIZE)


def _is_command(value: str) -> bool:
    try:
        return bool(shlex.split(value))
    except ValueError:
        return False


# Allowed action_value per action_type, and how to describe it
_ACTION_VALUES: dict[str, tuple[Callable[[str], bool], str]] = {
    "none": (lambda value: value == "", "empty"),
    "lock": (lambda value: value == "", "empty"),
    "dismiss": (lambda value: value == "", "empty"),
    "command": (_is_command, "a command line"),
    "url": (lambda value: value.startswith(("http://", "https://")), "an http or https address"),
    "media": (lambda value: value in _MEDIA_VALUES, f"one of {', '.join(_MEDIA_VALUES)}"),
    "volume": (lambda value: value in _VOLUME_VALUES, f"one of {', '.join(_VOLUME_VALUES)}"),
    "profile": (lambda value: value in ("1", "2", "3", "4", "5"), "1 to 5"),
}


def _parse_action(cfg: DisplayKeyConfig, where: str, alert_name: str) -> KeyAction:
    kind, value = cfg.action_type, cfg.action_value.strip()
    if kind not in _ACTION_VALUES:
        raise AlertError(f"{where}: action_type must be one of {', '.join(_ACTION_VALUES)}")
    is_valid, expected = _ACTION_VALUES[kind]
    if not is_valid(value):
        raise AlertError(f"{where}: action_value for {kind} must be {expected}")
    return KeyAction(kind, alert_name if kind == "dismiss" else value)
