"""Persistent JSON configuration store at ~/.config/everest-basecamp/config.json."""

from __future__ import annotations

import copy
import fcntl
import hashlib
import json
import logging
import os
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..protocol.constants import DOCK_BUTTON_NAMES, DOCK_MENU_APP_NAMES

log = logging.getLogger(__name__)


def default_config_path() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "everest-basecamp" / "config.json"


def runtime_socket_path() -> Path:
    xdg = os.environ.get("XDG_RUNTIME_DIR")
    base = Path(xdg) if xdg else Path("/tmp") / f"everest-basecamp-{os.getuid()}"
    return base / "everest-basecamp.sock"


@dataclass
class DisplayKeyConfig:
    """Configuration for one D1..D4 display key."""

    text: str = ""
    image_path: str = ""
    bg_color: str = "#161619"
    fg_color: str = "#ececef"
    accent_color: str = "#d97724"
    badge_style: str = "framed"  # framed, solid_bar, minimal, split
    icon: str = (
        ""  # "", play, pause, next, prev, mute, vol_up, vol_down, lock, mic, terminal, web, camera, record
    )
    action_type: str = "none"  # none, command, media, volume, profile, lock, url
    action_value: str = ""


@dataclass
class DockActionConfig:
    """Custom Mode host PC action binding for a Media Dock button or dial step."""

    action_type: str = "none"  # none, command, media, volume, profile, lock, url
    action_value: str = ""


def default_dock_custom_actions() -> dict[str, DockActionConfig]:
    return {name: DockActionConfig() for name in DOCK_BUTTON_NAMES}


def default_dock_menus() -> dict[str, bool]:
    return {name: True for name in DOCK_MENU_APP_NAMES}


@dataclass
class ProfileConfig:
    """Saved settings for one hardware profile slot (1..5)."""

    name: str = "Profile"
    effect: str = "static"
    brightness: int = 80
    speed: int = 50
    color_mode: str = "single"
    color1: str = "#00aaff"
    color2: str = "#ff4000"
    direction: str = "right"
    custom_colors: dict[str, str] = field(default_factory=dict)  # str(matrix_id) -> "#RRGGBB"
    display_keys: dict[str, DisplayKeyConfig] = field(
        default_factory=lambda: {
            "1": DisplayKeyConfig(
                text="PLAY", icon="play", action_type="media", action_value="play-pause"
            ),
            "2": DisplayKeyConfig(
                text="NEXT", icon="next", action_type="media", action_value="next"
            ),
            "3": DisplayKeyConfig(
                text="MUTE", icon="mute", action_type="volume", action_value="mute"
            ),
            "4": DisplayKeyConfig(text="LOCK", icon="lock", action_type="lock", action_value=""),
        }
    )
    dock_custom_actions: dict[str, DockActionConfig] = field(
        default_factory=default_dock_custom_actions
    )


@dataclass
class DockConfig:
    """Media Dock preferences."""

    sync_clock: bool = True
    is_digital_clock: bool = True
    is_12hr: bool = False
    push_telemetry: bool = True
    net_max_mbps: float = 1000.0
    screensaver_enabled: bool = True
    screensaver_type: str = "digital_clock"
    screensaver_delay_sec: int = 60
    turn_off_enabled: bool = False
    turn_off_sec: int = 300
    screensaver_image: str = ""
    menus: dict[str, bool] = field(default_factory=default_dock_menus)
    menu_color: str = "#f3cc23"
    display_brightness_sync: bool = True
    display_brightness: int = 100
    pixel_shift_time: int = 60
    notify_timer_end: bool = True


@dataclass
class AiConfig:
    """AI hook configuration for macro authoring and config patching.

    Only the name of the environment variable holding an API key is stored here,
    never the secret value itself.
    """

    enabled: bool = False
    endpoint: str = "http://127.0.0.1:11434/v1"
    model: str = ""
    api_key_env: str = "EVEREST_AI_API_KEY"
    hook_command: str = ""
    timeout_sec: float = 30.0


@dataclass
class PluginsConfig:
    """Optional plugins. Changed only through ``set_plugin_enabled``."""

    enabled: list[str] = field(default_factory=list)


@dataclass
class AppConfig:
    """Root application configuration."""

    layout: str = "iso_no"
    active_profile: int = 1
    game_mode: bool = False
    dock: DockConfig = field(default_factory=DockConfig)
    ai: AiConfig = field(default_factory=AiConfig)
    plugins: PluginsConfig = field(default_factory=PluginsConfig)
    profiles: dict[str, ProfileConfig] = field(
        default_factory=lambda: {str(i): ProfileConfig(name=f"Profile {i}") for i in range(1, 6)}
    )

    def __post_init__(self) -> None:
        # What this process last saw on disk, or None for a config that was never loaded
        self._baseline: dict[str, Any] | None = None

    def get_profile(self, index: int) -> ProfileConfig:
        key = str(max(1, min(5, index)))
        if key not in self.profiles:
            self.profiles[key] = ProfileConfig(name=f"Profile {key}")
        return self.profiles[key]


def _dict_to_display_key(data: dict[str, Any]) -> DisplayKeyConfig:
    return DisplayKeyConfig(
        text=str(data.get("text", "")),
        image_path=str(data.get("image_path", "")),
        bg_color=str(data.get("bg_color", "#161619")),
        fg_color=str(data.get("fg_color", "#ececef")),
        accent_color=str(data.get("accent_color", "#d97724")),
        badge_style=str(data.get("badge_style", "framed")),
        icon=str(data.get("icon", "")),
        action_type=str(data.get("action_type", "none")),
        action_value=str(data.get("action_value", "")),
    )


def _dict_to_plugins(raw: Any) -> PluginsConfig:
    names = raw.get("enabled") if isinstance(raw, dict) else None
    if not isinstance(names, list):
        return PluginsConfig()
    return PluginsConfig(enabled=[name for name in names if isinstance(name, str)])


def load_config(path: Path | None = None) -> AppConfig:
    """Load configuration from disk, returning defaults if missing or invalid."""
    cfg_path = path or default_config_path()
    try:
        raw = _read_valid_json(cfg_path)
    except OSError as exc:
        log.warning("Cannot read %s, using defaults: %s", cfg_path, exc)
        raw = None
    cfg = _parse_config(raw or {})
    cfg._baseline = asdict(cfg)
    return cfg


def _read_valid_json(cfg_path: Path) -> dict[str, Any] | None:
    """Return the raw config, or None if it is missing or invalid. Invalid files are copied."""
    try:
        data = cfg_path.read_bytes()
    except FileNotFoundError:
        return None
    try:
        raw: dict[str, Any] = json.loads(data)
        _check_types(raw, asdict(AppConfig()), "config")
        _parse_config(raw)
    except (AttributeError, OverflowError, RecursionError, TypeError, ValueError) as exc:
        # Named by content, so loading the same bad file again adds no more copies
        digest = hashlib.sha256(data).hexdigest()[:8]
        kept = cfg_path.with_name(f"{cfg_path.name}.invalid-{digest}")
        if not kept.exists():
            kept.write_bytes(data)
        log.warning("%s is invalid (%s), kept a copy as %s", cfg_path, exc, kept.name)
        return None
    return raw


def _check_types(value: Any, default: Any, where: str) -> None:
    """Raise ``TypeError`` for values that would be misread instead of failing to parse."""
    if isinstance(default, dict):
        if not isinstance(value, dict):
            raise TypeError(f"{where} must be an object")
        for key in default.keys() & value.keys():
            _check_types(value[key], default[key], f"{where}.{key}")
    if isinstance(default, bool) and not isinstance(value, int):
        raise TypeError(f"{where} must be true or false")
    if isinstance(default, str) and (value is None or isinstance(value, (dict, list))):
        raise TypeError(f"{where} must be text")


def _parse_config(raw: dict[str, Any]) -> AppConfig:
    dock_raw = raw.get("dock", {})
    menus = default_dock_menus()
    raw_menus = dock_raw.get("menus", {})
    if isinstance(raw_menus, dict):
        for name in DOCK_MENU_APP_NAMES:
            if name in raw_menus:
                menus[name] = bool(raw_menus[name])
    if not any(menus.values()):
        menus = default_dock_menus()
    dock = DockConfig(
        sync_clock=bool(dock_raw.get("sync_clock", True)),
        is_digital_clock=bool(dock_raw.get("is_digital_clock", True)),
        is_12hr=bool(dock_raw.get("is_12hr", False)),
        push_telemetry=bool(dock_raw.get("push_telemetry", True)),
        net_max_mbps=float(dock_raw.get("net_max_mbps", 1000.0)),
        screensaver_enabled=bool(dock_raw.get("screensaver_enabled", True)),
        screensaver_type=str(dock_raw.get("screensaver_type", "digital_clock")),
        screensaver_delay_sec=int(dock_raw.get("screensaver_delay_sec", 60)),
        turn_off_enabled=bool(dock_raw.get("turn_off_enabled", False)),
        turn_off_sec=int(dock_raw.get("turn_off_sec", 300)),
        screensaver_image=str(dock_raw.get("screensaver_image", "")),
        menus=menus,
        menu_color=str(dock_raw.get("menu_color", "#f3cc23")),
        display_brightness_sync=bool(dock_raw.get("display_brightness_sync", True)),
        display_brightness=max(0, min(100, int(dock_raw.get("display_brightness", 100)))),
        pixel_shift_time=max(0, min(200, int(dock_raw.get("pixel_shift_time", 60)))),
        notify_timer_end=bool(dock_raw.get("notify_timer_end", True)),
    )

    profiles: dict[str, ProfileConfig] = {}
    profs_raw = raw.get("profiles", {})
    for i in range(1, 6):
        k = str(i)
        pr = profs_raw.get(k, {})
        dk_raw = pr.get("display_keys", {})
        if dk_raw:
            dkeys = {dk: _dict_to_display_key(dv) for dk, dv in dk_raw.items()}
        else:
            dkeys = ProfileConfig().display_keys
        custom_actions = default_dock_custom_actions()
        raw_actions = pr.get("dock_custom_actions", {})
        if isinstance(raw_actions, dict):
            for name in DOCK_BUTTON_NAMES:
                entry = raw_actions.get(name)
                if isinstance(entry, dict):
                    custom_actions[name] = DockActionConfig(
                        action_type=str(entry.get("action_type", "none")),
                        action_value=str(entry.get("action_value", "")),
                    )
        profiles[k] = ProfileConfig(
            name=str(pr.get("name", f"Profile {k}")),
            effect=str(pr.get("effect", "static")),
            brightness=int(pr.get("brightness", 80)),
            speed=int(pr.get("speed", 50)),
            color_mode=str(pr.get("color_mode", "single")),
            color1=str(pr.get("color1", "#00aaff")),
            color2=str(pr.get("color2", "#ff4000")),
            direction=str(pr.get("direction", "right")),
            custom_colors={str(ck): str(cv) for ck, cv in pr.get("custom_colors", {}).items()},
            display_keys=dkeys,
            dock_custom_actions=custom_actions,
        )

    ai_raw = raw.get("ai", {})
    if not isinstance(ai_raw, dict):
        ai_raw = {}
    ai = AiConfig(
        enabled=bool(ai_raw.get("enabled", False)),
        endpoint=str(ai_raw.get("endpoint", "http://127.0.0.1:11434/v1")),
        model=str(ai_raw.get("model", "")),
        api_key_env=str(ai_raw.get("api_key_env", "EVEREST_AI_API_KEY")),
        hook_command=str(ai_raw.get("hook_command", "")),
        timeout_sec=max(1.0, min(300.0, float(ai_raw.get("timeout_sec", 30.0)))),
    )

    return AppConfig(
        layout=str(raw.get("layout", "iso_no")),
        active_profile=max(1, min(5, int(raw.get("active_profile", 1)))),
        game_mode=bool(raw.get("game_mode", False)),
        dock=dock,
        ai=ai,
        plugins=_dict_to_plugins(raw.get("plugins")),
        profiles=profiles,
    )


_VALID_ACTION_TYPES = {"none", "command", "media", "volume", "profile", "lock", "url"}
_HOST_ACTION_TYPES = {"command", "url"}
_PATCHABLE_KEYS = {"layout", "active_profile", "game_mode", "dock", "ai", "profiles"}
_VALID_LAYOUTS = {"iso_no", "ansi"}
_VALID_COLOR_MODES = {"single", "dual", "rainbow"}
_VALID_DOCK_KEYS = {
    "sync_clock",
    "is_digital_clock",
    "is_12hr",
    "push_telemetry",
    "net_max_mbps",
    "screensaver_enabled",
    "screensaver_type",
    "screensaver_delay_sec",
    "turn_off_enabled",
    "turn_off_sec",
    "screensaver_image",
    "menus",
    "menu_color",
    "display_brightness_sync",
    "display_brightness",
    "pixel_shift_time",
    "notify_timer_end",
}
_VALID_AI_KEYS = {"enabled", "endpoint", "model", "api_key_env", "hook_command", "timeout_sec"}
_VALID_DK_KEYS = {
    "text",
    "image_path",
    "bg_color",
    "fg_color",
    "accent_color",
    "badge_style",
    "icon",
    "action_type",
    "action_value",
}


def _require_hex(value: Any, field_name: str) -> str:
    text = str(value).strip()
    if len(text) != 7 or not text.startswith("#"):
        raise ValueError(f"{field_name} must be a #RRGGBB hex color, got {text!r}")
    int(text[1:], 16)
    return text.lower()


def _require_int_range(value: Any, lo: int, hi: int, field_name: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be an integer between {lo} and {hi}")
    iv = int(value)
    if not (lo <= iv <= hi):
        raise ValueError(f"{field_name} must be between {lo} and {hi}, got {iv}")
    return iv


def _host_bindings(cfg: AppConfig) -> dict[str, tuple[str, str]]:
    """Return every binding that runs a command or opens a URL, keyed by where it sits."""
    found: dict[str, tuple[str, str]] = {}
    for pk, prof in cfg.profiles.items():
        bindings: dict[str, DisplayKeyConfig | DockActionConfig] = {
            **{f"D{k}": dk for k, dk in prof.display_keys.items()},
            **{f"dock {k}": action for k, action in prof.dock_custom_actions.items()},
        }
        for name, binding in bindings.items():
            kind = binding.action_type.strip().lower()
            if kind in _HOST_ACTION_TYPES:
                found[f"profile {pk} {name}"] = (kind, binding.action_value)
    return found


def new_host_bindings(before: AppConfig, after: AppConfig) -> list[str]:
    """Describe command and url bindings in ``after`` that ``before`` does not have."""
    known = _host_bindings(before)
    return [
        f"{place}: {kind} {json.dumps(value, ensure_ascii=False)}"
        for place, (kind, value) in _host_bindings(after).items()
        if known.get(place) != (kind, value)
    ]


def replace_config(target: AppConfig, source: AppConfig) -> None:
    """Take over the contents of ``source`` while keeping the shared ``target`` object."""
    target.__dict__.update(source.__dict__)


def apply_config_patch(cfg: AppConfig, patch: dict[str, Any], trusted: bool = False) -> list[str]:
    """Validate and deep-merge a partial configuration patch into ``cfg``.

    Returns a list of human-readable change descriptions. Raises ``ValueError``
    on unknown keys or invalid field values and leaves ``cfg`` unchanged.

    Pass ``trusted`` only for patches typed by a human. Other patches cannot touch
    the ``ai`` section or add or change a binding that runs a command or opens a URL.
    """
    if not isinstance(patch, dict):
        raise ValueError("Config patch must be a JSON object")

    for key in patch:
        if key not in _PATCHABLE_KEYS:
            raise ValueError(f"Unknown top-level config key: {key!r}")
    if not trusted and "ai" in patch:
        raise ValueError("The ai section can only be changed by the user")

    draft = copy.deepcopy(cfg)
    try:
        changes = _merge_patch(draft, patch)
    except (OverflowError, TypeError) as exc:
        raise ValueError(f"Invalid value in config patch: {exc}") from exc
    blocked = [] if trusted else new_host_bindings(cfg, draft)
    if blocked:
        raise ValueError("Command and URL bindings need user approval: " + "; ".join(blocked))
    replace_config(cfg, draft)
    return changes


def _merge_patch(cfg: AppConfig, patch: dict[str, Any]) -> list[str]:
    changes: list[str] = []

    if "layout" in patch:
        layout = str(patch["layout"]).strip().lower()
        if layout not in _VALID_LAYOUTS:
            raise ValueError(f"layout must be one of {sorted(_VALID_LAYOUTS)}")
        cfg.layout = layout
        changes.append(f"layout = {layout}")

    if "active_profile" in patch:
        prof_idx = _require_int_range(patch["active_profile"], 1, 5, "active_profile")
        cfg.active_profile = prof_idx
        changes.append(f"active_profile = {prof_idx}")

    if "game_mode" in patch:
        cfg.game_mode = bool(patch["game_mode"])
        changes.append(f"game_mode = {cfg.game_mode}")

    if "dock" in patch:
        dock_patch = patch["dock"]
        if not isinstance(dock_patch, dict):
            raise ValueError("dock patch must be an object")
        for key, val in dock_patch.items():
            if key not in _VALID_DOCK_KEYS:
                raise ValueError(f"Unknown dock config key: {key!r}")
            if key == "menus":
                if not isinstance(val, dict):
                    raise ValueError("dock.menus must be an object of app -> bool")
                for mname, mval in val.items():
                    if mname not in DOCK_MENU_APP_NAMES:
                        raise ValueError(f"Unknown dock menu app: {mname!r}")
                    cfg.dock.menus[mname] = bool(mval)
                    changes.append(f"dock.menus.{mname} = {bool(mval)}")
            elif key == "menu_color":
                cfg.dock.menu_color = _require_hex(val, "dock.menu_color")
                changes.append(f"dock.menu_color = {cfg.dock.menu_color}")
            elif key == "display_brightness":
                cfg.dock.display_brightness = _require_int_range(val, 0, 100, key)
                changes.append(f"dock.display_brightness = {cfg.dock.display_brightness}")
            elif key == "pixel_shift_time":
                cfg.dock.pixel_shift_time = _require_int_range(val, 0, 200, key)
                changes.append(f"dock.pixel_shift_time = {cfg.dock.pixel_shift_time}")
            elif key in ("screensaver_delay_sec", "turn_off_sec"):
                iv = _require_int_range(val, 0, 86400, f"dock.{key}")
                setattr(cfg.dock, key, iv)
                changes.append(f"dock.{key} = {iv}")
            elif key == "net_max_mbps":
                fv = float(val)
                if fv <= 0:
                    raise ValueError("dock.net_max_mbps must be positive")
                cfg.dock.net_max_mbps = fv
                changes.append(f"dock.net_max_mbps = {fv}")
            elif key in ("screensaver_type", "screensaver_image"):
                setattr(cfg.dock, key, str(val))
                changes.append(f"dock.{key} = {val}")
            else:
                setattr(cfg.dock, key, bool(val))
                changes.append(f"dock.{key} = {bool(val)}")

    if "ai" in patch:
        ai_patch = patch["ai"]
        if not isinstance(ai_patch, dict):
            raise ValueError("ai patch must be an object")
        for key, val in ai_patch.items():
            if key not in _VALID_AI_KEYS:
                raise ValueError(f"Unknown ai config key: {key!r}")
            if key == "enabled":
                cfg.ai.enabled = bool(val)
            elif key == "timeout_sec":
                fv = float(val)
                if not (1.0 <= fv <= 300.0):
                    raise ValueError("ai.timeout_sec must be between 1 and 300")
                cfg.ai.timeout_sec = fv
            else:
                setattr(cfg.ai, key, str(val).strip())
            changes.append(f"ai.{key} = {getattr(cfg.ai, key)}")

    if "profiles" in patch:
        profs_patch = patch["profiles"]
        if not isinstance(profs_patch, dict):
            raise ValueError("profiles patch must be an object keyed by '1'..'5'")
        for pk, pv in profs_patch.items():
            pidx = _require_int_range(pk, 1, 5, "profile index")
            if not isinstance(pv, dict):
                raise ValueError(f"profiles.{pidx} must be an object")
            prof = cfg.get_profile(pidx)
            for key, val in pv.items():
                if key == "name":
                    prof.name = str(val).strip() or prof.name
                    changes.append(f"profiles.{pidx}.name = {prof.name}")
                elif key == "effect":
                    prof.effect = str(val).strip().lower()
                    changes.append(f"profiles.{pidx}.effect = {prof.effect}")
                elif key == "brightness":
                    prof.brightness = _require_int_range(val, 0, 100, f"profiles.{pidx}.brightness")
                    changes.append(f"profiles.{pidx}.brightness = {prof.brightness}")
                elif key == "speed":
                    prof.speed = _require_int_range(val, 0, 100, f"profiles.{pidx}.speed")
                    changes.append(f"profiles.{pidx}.speed = {prof.speed}")
                elif key == "color_mode":
                    mode = str(val).strip().lower()
                    if mode not in _VALID_COLOR_MODES:
                        raise ValueError(f"color_mode must be one of {sorted(_VALID_COLOR_MODES)}")
                    prof.color_mode = mode
                    changes.append(f"profiles.{pidx}.color_mode = {mode}")
                elif key in ("color1", "color2"):
                    hx = _require_hex(val, f"profiles.{pidx}.{key}")
                    setattr(prof, key, hx)
                    changes.append(f"profiles.{pidx}.{key} = {hx}")
                elif key == "direction":
                    prof.direction = str(val).strip().lower()
                    changes.append(f"profiles.{pidx}.direction = {prof.direction}")
                elif key == "custom_colors":
                    if not isinstance(val, dict):
                        raise ValueError(f"profiles.{pidx}.custom_colors must be an object")
                    for ck, cv in val.items():
                        prof.custom_colors[str(int(ck))] = _require_hex(
                            cv, f"profiles.{pidx}.custom_colors.{ck}"
                        )
                    changes.append(f"profiles.{pidx}.custom_colors updated ({len(val)} keys)")
                elif key == "display_keys":
                    if not isinstance(val, dict):
                        raise ValueError(f"profiles.{pidx}.display_keys must be an object")
                    for dk_k, dk_v in val.items():
                        dk_idx = _require_int_range(dk_k, 1, 4, "display key index")
                        if not isinstance(dk_v, dict):
                            raise ValueError(f"display_keys.{dk_idx} must be an object")
                        dk = prof.display_keys.setdefault(str(dk_idx), DisplayKeyConfig())
                        for fk, fv in dk_v.items():
                            if fk not in _VALID_DK_KEYS:
                                raise ValueError(f"Unknown display_key field: {fk!r}")
                            if fk in ("bg_color", "fg_color", "accent_color"):
                                setattr(dk, fk, _require_hex(fv, f"D{dk_idx}.{fk}"))
                            elif fk == "action_type":
                                at = str(fv).strip().lower()
                                if at not in _VALID_ACTION_TYPES:
                                    raise ValueError(
                                        f"action_type must be one of {sorted(_VALID_ACTION_TYPES)}"
                                    )
                                dk.action_type = at
                            else:
                                setattr(dk, fk, str(fv))
                        changes.append(f"profiles.{pidx}.display_keys.{dk_idx} updated")
                elif key == "dock_custom_actions":
                    if not isinstance(val, dict):
                        raise ValueError(f"profiles.{pidx}.dock_custom_actions must be an object")
                    for btn, bcfg in val.items():
                        if btn not in DOCK_BUTTON_NAMES:
                            raise ValueError(f"Unknown dock button: {btn!r}")
                        if not isinstance(bcfg, dict):
                            raise ValueError(f"dock_custom_actions.{btn} must be an object")
                        cur = prof.dock_custom_actions.setdefault(btn, DockActionConfig())
                        if "action_type" in bcfg:
                            at = str(bcfg["action_type"]).strip().lower()
                            if at not in _VALID_ACTION_TYPES:
                                raise ValueError(
                                    f"action_type must be one of {sorted(_VALID_ACTION_TYPES)}"
                                )
                            cur.action_type = at
                        if "action_value" in bcfg:
                            cur.action_value = str(bcfg["action_value"])
                        changes.append(f"profiles.{pidx}.dock_custom_actions.{btn} updated")
                else:
                    raise ValueError(f"Unknown profile config key: {key!r}")

    return changes


_ACTION_FIELDS = {"action_type", "action_value"}


def _merge_changes(
    old: dict[str, Any], new: dict[str, Any], target: dict[str, Any]
) -> dict[str, Any]:
    """Return ``target`` with everything that differs between ``old`` and ``new`` applied."""
    missing = object()
    keys = list({**old, **new})
    changed = {key for key in keys if old.get(key, missing) != new.get(key, missing)}
    if changed & _ACTION_FIELDS:
        # Never pair the type from one writer with the value from another
        changed |= _ACTION_FIELDS
    result = dict(target)
    for key in keys:
        if key not in changed:
            continue
        if key not in new:
            result.pop(key, None)
        elif isinstance(new[key], dict) and isinstance(result.get(key), dict):
            result[key] = _merge_changes(old.get(key, {}), new[key], result[key])
        else:
            result[key] = new[key]
    return result


def _write_atomic(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f"{path.name}.", suffix=".tmp")
    try:
        with open(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def save_config(cfg: AppConfig, path: Path | None = None) -> Path:
    """Write what changed in ``cfg`` since it was loaded or last saved.

    Changes other processes made in the meantime are kept on disk and copied into ``cfg``.
    """
    cfg_path = path or default_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    with open(cfg_path.with_name(f"{cfg_path.name}.lock"), "a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        mine = asdict(cfg)
        merged = mine
        raw = _read_valid_json(cfg_path)
        if raw is not None:
            # Fill in defaults but keep keys this version does not know
            disk = _merge_changes({}, asdict(_parse_config(raw)), raw)
            known = cfg._baseline
            merged = {**disk, **mine} if known is None else _merge_changes(known, mine, disk)
        _write_atomic(cfg_path, json.dumps(merged, indent=2, ensure_ascii=False))
        # Another thread may have edited cfg since it was read above
        replace_config(cfg, _parse_config(_merge_changes(mine, merged, asdict(cfg))))
        cfg._baseline = asdict(_parse_config(merged))
    return cfg_path


def set_plugin_enabled(name: str, enabled: bool, path: Path | None = None) -> None:
    """Switch one plugin on or off on disk."""
    cfg = load_config(path)
    names = [n for n in cfg.plugins.enabled if n != name]
    cfg.plugins.enabled = [*names, name] if enabled else names
    save_config(cfg, path)
