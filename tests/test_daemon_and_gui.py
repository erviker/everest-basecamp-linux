"""Unit tests for new daemon IPC commands, CLI parsing, and Qt 6 GUI shell."""

from __future__ import annotations

import os
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image

from everest_basecamp.cli.main import build_parser
from everest_basecamp.config.store import AppConfig, DisplayKeyConfig, load_config, save_config
from everest_basecamp.daemon.service import EverestDaemon
from everest_basecamp.protocol.device import SubDeviceInfo


class _FakeDevice:
    def __init__(self) -> None:
        self.game_mode: bool | None = None
        self.slots: tuple[int, int, int, int] = (1, 2, 3, 4)
        self.upload_calls: list[tuple[int, int]] = []
        self.slot_set_calls: list[tuple[int, int, int, int]] = []

    def set_game_mode(self, enabled: bool) -> None:
        self.game_mode = enabled

    def get_display_key_pic_slots(self) -> tuple[int, int, int, int]:
        return self.slots

    def set_display_key_pic_slots(self, d1: int, d2: int, d3: int, d4: int) -> None:
        self.slots = (d1, d2, d3, d4)
        self.slot_set_calls.append((d1, d2, d3, d4))

    def upload_display_key_image(self, key_index: int, payload: bytes, profile: int = 1) -> None:
        self.upload_calls.append((key_index, profile))

    def get_subdevice_fw(self) -> dict[str, SubDeviceInfo | None]:
        return {
            "dock": SubDeviceInfo(vid=0x060B, pid=0x7A1F, fw_ver=0x0024, bootloader_ver=0x0001),
            "numpad": SubDeviceInfo(vid=0x060B, pid=0x7A20, fw_ver=0x0020, bootloader_ver=0x0001),
        }

    def get_full_info(self) -> dict[str, Any]:
        return {"fw_version": "0x0057", "current_profile": 1}


def test_config_game_mode_roundtrip(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    cfg = AppConfig(game_mode=True)
    cfg.get_profile(1).display_keys["1"] = DisplayKeyConfig(
        text="MIC",
        bg_color="#181314",
        fg_color="#f3ecec",
        accent_color="#dc4c4c",
        badge_style="split",
        icon="mic",
        action_type="command",
        action_value="pw-cli",
    )
    save_config(cfg, cfg_path)
    loaded = load_config(cfg_path)
    assert loaded.game_mode is True
    dk = loaded.get_profile(1).display_keys["1"]
    assert dk.badge_style == "split"
    assert dk.icon == "mic"
    assert dk.bg_color == "#181314"


def test_daemon_new_ipc_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    daemon = EverestDaemon(socket_path=tmp_path / "test.sock")
    fake = _FakeDevice()
    daemon._transport = SimpleNamespace(device_path="/dev/null")  # type: ignore[assignment]

    res = daemon._exec_device_cmd(fake, "set_game_mode", {"enabled": True})  # type: ignore[arg-type]
    assert res == {"ok": True, "game_mode": True}
    assert fake.game_mode is True

    res_slots = daemon._exec_device_cmd(fake, "get_display_key_slots", {})  # type: ignore[arg-type]
    assert res_slots == {"ok": True, "slots": [1, 2, 3, 4]}

    res_set = daemon._exec_device_cmd(
        fake, "set_display_key_slots", {"slots": [0, 0, 0, 0]}  # type: ignore[arg-type]
    )
    assert res_set == {"ok": True, "slots": [0, 0, 0, 0]}
    assert fake.slots == (0, 0, 0, 0)

    res_set2 = daemon._exec_device_cmd(
        fake, "set_display_key_slots", {"slots": [0, 1, 15, 30]}  # type: ignore[arg-type]
    )
    assert res_set2 == {"ok": True, "slots": [0, 1, 15, 30]}
    assert fake.slots == (0, 1, 15, 30)

    with pytest.raises(ValueError):
        daemon._exec_device_cmd(
            fake, "set_display_key_slots", {"slots": [-1, 0, 0, 0]}  # type: ignore[arg-type]
        )
    with pytest.raises(ValueError):
        daemon._exec_device_cmd(
            fake, "set_display_key_slots", {"slots": [0, 0, 0, 31]}  # type: ignore[arg-type]
        )

    res_sub = daemon._exec_device_cmd(fake, "subdevices", {})  # type: ignore[arg-type]
    assert res_sub["ok"] is True
    assert res_sub["subdevices"]["dock"]["fw_version"] == "0x0024"
    assert res_sub["subdevices"]["numpad"]["fw_version"] == "0x0020"

    res_info = daemon._exec_device_cmd(fake, "info", {"subdevices": True})  # type: ignore[arg-type]
    assert res_info["info"]["game_mode"] is True
    assert res_info["info"]["subdevices"]["dock"]["pid"] == "0x7a1f"


def test_daemon_upload_display_key_clears_stale_gallery_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(time, "sleep", lambda *_args, **_kwargs: None)

    daemon = EverestDaemon(socket_path=tmp_path / "test.sock")
    img_path = tmp_path / "badge.png"
    Image.new("RGB", (72, 72), (200, 30, 30)).save(img_path, "PNG")

    # Stale shared-gallery override on D2 is reset to 0 so the new badge shows
    fake = _FakeDevice()
    fake.slots = (1, 1, 1, 1)
    req = {"key_index": 2, "profile": 1, "image_path": str(img_path)}
    res = daemon._exec_device_cmd(fake, "upload_display_key", req)  # type: ignore[arg-type]
    assert res == {"ok": True}
    assert fake.upload_calls == [(2, 1)]
    assert fake.slot_set_calls == [(1, 0, 1, 1)]
    assert fake.slots == (1, 0, 1, 1)

    # Slot already 0 (auto): no redundant SetDisplayKeyPic is sent
    fake_clean = _FakeDevice()
    fake_clean.slots = (0, 0, 0, 0)
    req2 = {"key_index": 1, "profile": 1, "image_path": str(img_path)}
    res2 = daemon._exec_device_cmd(fake_clean, "upload_display_key", req2)  # type: ignore[arg-type]
    assert res2 == {"ok": True}
    assert fake_clean.upload_calls == [(1, 1)]
    assert fake_clean.slot_set_calls == []
    assert fake_clean.slots == (0, 0, 0, 0)


def test_cli_new_subcommands() -> None:
    parser = build_parser()
    args_info = parser.parse_args(["info", "--subdevices"])
    assert args_info.subdevices is True

    args_gm = parser.parse_args(["game-mode", "on"])
    assert args_gm.state == "on"

    args_get = parser.parse_args(["display-key-slots", "--get"])
    assert args_get.get is True

    args_set = parser.parse_args(["display-key-slots", "--set", "0", "0", "0", "0"])
    assert args_set.set == [0, 0, 0, 0]

    args_set2 = parser.parse_args(["display-key-slots", "--set", "0", "1", "15", "30"])
    assert args_set2.set == [0, 1, 15, 30]


def test_gui_navigation_and_profile_reload(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))

    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from everest_basecamp.gui.app import MainWindow

    _app = QApplication.instance() or QApplication([])
    win = MainWindow()
    assert win.sidebar.count() == 5
    for idx in range(5):
        win.sidebar.setCurrentRow(idx)
        assert win.pages.currentIndex() == idx

    # Verify profile reload helpers run cleanly without errors
    win.lighting_tab.on_profile_changed(2)
    win.display_keys_tab.on_profile_changed(2)
    win.dock_tab.on_profile_changed(2)
    win.dashboard_tab.update_telemetry(
        {
            "cpu_pct": 42,
            "cpu_temp_c": 58,
            "gpu_pct": 25,
            "gpu_temp_c": 49,
            "ram_pct": 63,
            "disk_pct": 71,
            "volume_pct": 55,
            "muted": False,
            "kpm": 180,
        }
    )
    assert win.dashboard_tab.bar_cpu.value() == 42
    assert win.dashboard_tab.bar_apm.value() == 180
    win.close()
    win.deleteLater()
    _app.processEvents()


def test_display_keys_presets_and_hints(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))

    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from everest_basecamp.gui.display_keys_tab import DisplayKeysTab, format_action_summary

    _app = QApplication.instance() or QApplication([])
    cfg = AppConfig()
    tab = DisplayKeysTab(cfg, lambda _req: {"ok": True}, lambda: None)

    tab.apply_preset("#0d1117", "#e6edf3", "#38bdf8", "Obsidian")
    dk = cfg.get_profile(1).display_keys["1"]
    assert dk.bg_color == "#0d1117"
    assert dk.fg_color == "#e6edf3"
    assert dk.accent_color == "#38bdf8"

    lock_idx = tab.cmb_action_type.findData("lock")
    tab.cmb_action_type.setCurrentIndex(lock_idx)
    assert tab.txt_action_val.isEnabled() is False
    assert "no value" in tab.lbl_action_hint.text().lower()

    media_idx = tab.cmb_action_type.findData("media")
    tab.cmb_action_type.setCurrentIndex(media_idx)
    assert tab.txt_action_val.isEnabled() is True
    assert "playerctl" in tab.lbl_action_hint.text().lower()

    assert format_action_summary(DisplayKeyConfig(action_type="none")) == "unassigned"
    assert format_action_summary(DisplayKeyConfig(action_type="lock")) == "lock"
    assert (
        format_action_summary(DisplayKeyConfig(action_type="media", action_value="play-pause"))
        == "play-pause"
    )
    tab.close()


def test_keys_tab_filtering_and_macro_helpers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))

    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from everest_basecamp.data import load_keymap
    from everest_basecamp.gui.keys_tab import (
        ActionEntry,
        KeysTab,
        filter_actions,
        text_to_macro_steps,
    )

    _app = QApplication.instance() or QApplication([])
    keymap = load_keymap("iso_no")
    sample = [
        ActionEntry("media", "Media: Mute", "key", 184),
        ActionEntry("keys", "A", "target_key", 31),
        ActionEntry("profile", "Profile: Profile 2", "key", 161),
    ]
    assert [e.label for e in filter_actions(sample, "media", "")] == ["Media: Mute"]
    assert [e.label for e in filter_actions(sample, "all", "prof")] == ["Profile: Profile 2"]

    expanded = text_to_macro_steps("Ab", keymap, delay_ms=15)
    # Uppercase 'A' wraps with Left Shift down/up (4 steps) + 'b' down/up (2 steps)
    assert len(expanded) == 6
    assert expanded[0][2] == 1  # Shift down
    assert expanded[3][2] == 2  # Shift up
    assert all(step[3] == 15 for step in expanded)

    tab = KeysTab("iso_no", lambda _req: {"ok": True})
    tab.set_action_category("media")
    assert tab.lst_actions.count() > 0
    for chk in (tab.chk_ctrl, tab.chk_shift, tab.chk_alt, tab.chk_win):
        assert chk.isEnabled() is False

    tab._append_step(31, "A", 1, 20)
    tab._append_step(32, "B", 1, 40)
    tab.lst_steps.setCurrentRow(1)
    tab.move_step(-1)
    assert tab._macro_names == ["B", "A"]

    tab.spn_delay.setValue(55)
    tab.lst_steps.setCurrentRow(0)
    tab.apply_delay_to_steps()
    assert tab._macro_steps[0]["delay_ms"] == 55
    assert "2 steps" in tab.lbl_macro_stats.text()
    tab.close()
