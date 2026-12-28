"""Persistent JSON configuration store at ~/.config/everest-basecamp/config.json."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..protocol.constants import DOCK_BUTTON_NAMES, DOCK_MENU_APP_NAMES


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
    bg_color: str = "#141c2a"
    fg_color: str = "#ebf5ff"
    accent_color: str = "#00aaff"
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
            "1": DisplayKeyConfig(text="PLAY", action_type="media", action_value="play-pause"),
            "2": DisplayKeyConfig(text="NEXT", action_type="media", action_value="next"),
            "3": DisplayKeyConfig(text="MUTE", action_type="volume", action_value="mute"),
            "4": DisplayKeyConfig(text="LOCK", action_type="lock", action_value=""),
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
class AppConfig:
    """Root application configuration."""

    layout: str = "iso_no"
    active_profile: int = 1
    game_mode: bool = False
    dock: DockConfig = field(default_factory=DockConfig)
    profiles: dict[str, ProfileConfig] = field(
        default_factory=lambda: {str(i): ProfileConfig(name=f"Profile {i}") for i in range(1, 6)}
    )

    def get_profile(self, index: int) -> ProfileConfig:
        key = str(max(1, min(5, index)))
        if key not in self.profiles:
            self.profiles[key] = ProfileConfig(name=f"Profile {key}")
        return self.profiles[key]


def _dict_to_display_key(data: dict[str, Any]) -> DisplayKeyConfig:
    return DisplayKeyConfig(
        text=str(data.get("text", "")),
        image_path=str(data.get("image_path", "")),
        bg_color=str(data.get("bg_color", "#141c2a")),
        fg_color=str(data.get("fg_color", "#ebf5ff")),
        accent_color=str(data.get("accent_color", "#00aaff")),
        action_type=str(data.get("action_type", "none")),
        action_value=str(data.get("action_value", "")),
    )


def load_config(path: Path | None = None) -> AppConfig:
    """Load configuration from disk, returning defaults if missing or invalid."""
    cfg_path = path or default_config_path()
    if not cfg_path.exists():
        return AppConfig()
    try:
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return AppConfig()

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

    return AppConfig(
        layout=str(raw.get("layout", "iso_no")),
        active_profile=max(1, min(5, int(raw.get("active_profile", 1)))),
        game_mode=bool(raw.get("game_mode", False)),
        dock=dock,
        profiles=profiles,
    )


def save_config(cfg: AppConfig, path: Path | None = None) -> Path:
    """Persist configuration atomically to disk."""
    cfg_path = path or default_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = cfg_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(cfg), indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(cfg_path)
    return cfg_path
