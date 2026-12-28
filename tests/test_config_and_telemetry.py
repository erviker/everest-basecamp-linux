"""Unit tests for config store and telemetry parsers."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from everest_basecamp.config.store import AppConfig, DockActionConfig, load_config, save_config
from everest_basecamp.daemon.service import EverestDaemon
from everest_basecamp.daemon.telemetry import (
    parse_nvidia_smi_output,
    parse_wpctl_volume,
    read_cpu_temp_c,
)
from everest_basecamp.protocol.constants import DOCK_MENU_CUSTOM


def test_config_round_trip(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    cfg = AppConfig(layout="iso_no", active_profile=2)
    cfg.get_profile(2).effect = "wave"
    cfg.get_profile(2).custom_colors["12"] = "#ff00aa"
    cfg.get_profile(2).dock_custom_actions["play_pause"] = DockActionConfig(
        action_type="media", action_value="play-pause"
    )
    cfg.dock.screensaver_delay_sec = 120
    cfg.dock.menus["apm"] = False
    cfg.dock.menu_color = "#112233"
    cfg.dock.display_brightness_sync = False
    cfg.dock.display_brightness = 55
    cfg.dock.pixel_shift_time = 90
    cfg.dock.notify_timer_end = False
    save_config(cfg, cfg_path)

    loaded = load_config(cfg_path)
    assert loaded.layout == "iso_no"
    assert loaded.active_profile == 2
    assert loaded.get_profile(2).effect == "wave"
    assert loaded.get_profile(2).custom_colors["12"] == "#ff00aa"
    assert loaded.get_profile(2).dock_custom_actions["play_pause"].action_value == "play-pause"
    assert loaded.dock.screensaver_delay_sec == 120
    assert loaded.dock.menus["apm"] is False
    assert loaded.dock.menu_color == "#112233"
    assert loaded.dock.display_brightness_sync is False
    assert loaded.dock.display_brightness == 55
    assert loaded.dock.pixel_shift_time == 90
    assert loaded.dock.notify_timer_end is False

    # Backwards compatibility with older config files missing new dock keys
    legacy_path = tmp_path / "legacy.json"
    legacy_path.write_text(json.dumps({"layout": "ansi", "active_profile": 1, "dock": {}}))
    legacy = load_config(legacy_path)
    assert all(legacy.dock.menus.values())
    assert legacy.dock.menu_color == "#f3cc23"
    assert legacy.dock.notify_timer_end is True
    assert "play_pause" in legacy.get_profile(1).dock_custom_actions


def test_daemon_apm_and_custom_mode_dispatch(tmp_path: Path) -> None:
    daemon = EverestDaemon(socket_path=tmp_path / "test.sock")
    daemon.config = AppConfig(active_profile=1)
    daemon.config.get_profile(1).dock_custom_actions["play_pause"] = DockActionConfig(
        action_type="command", action_value="true"
    )
    daemon._current_dock_menu = DOCK_MENU_CUSTOM  # pylint: disable=protected-access

    pkt = bytearray(64)
    pkt[0] = 0x01
    pkt[1] = 1 << 4  # Regular key
    pkt[34] = 1 << 3  # Play/Pause button

    with patch("everest_basecamp.daemon.service.dispatch_action") as mock_dispatch:
        daemon._on_raw_event(bytes(pkt))  # pylint: disable=protected-access
        assert daemon._current_kpm() == 2  # pylint: disable=protected-access
        # Give daemon worker thread a moment to run
        import time

        for _ in range(20):
            if mock_dispatch.called:
                break
            time.sleep(0.01)
        assert mock_dispatch.called
        called_binding = mock_dispatch.call_args.args[0]
        assert called_binding.action_type == "command"
        assert called_binding.action_value == "true"


def test_telemetry_parsers(tmp_path: Path) -> None:
    assert parse_nvidia_smi_output("99, 67\n") == (99, 67)
    assert parse_nvidia_smi_output("invalid") == (0, 0)
    assert parse_wpctl_volume("Volume: 0.68 [MUTED]") == (68, True)
    assert parse_wpctl_volume("Volume: 0.42") == (42, False)

    chip = tmp_path / "hwmon1"
    chip.mkdir()
    (chip / "name").write_text("k10temp\n", encoding="utf-8")
    (chip / "temp1_input").write_text("54250\n", encoding="utf-8")
    assert read_cpu_temp_c(tmp_path) == 54
