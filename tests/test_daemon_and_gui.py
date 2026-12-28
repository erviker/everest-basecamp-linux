"""Unit tests for new daemon IPC commands, CLI parsing, and Qt 6 GUI shell."""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from everest_basecamp.cli.main import build_parser
from everest_basecamp.config.store import AppConfig, load_config, save_config
from everest_basecamp.daemon.service import EverestDaemon
from everest_basecamp.protocol.device import SubDeviceInfo


class _FakeDevice:
    def __init__(self) -> None:
        self.game_mode: bool | None = None
        self.slots: tuple[int, int, int, int] = (1, 2, 3, 4)

    def set_game_mode(self, enabled: bool) -> None:
        self.game_mode = enabled

    def get_display_key_pic_slots(self) -> tuple[int, int, int, int]:
        return self.slots

    def set_display_key_pic_slots(self, d1: int, d2: int, d3: int, d4: int) -> None:
        self.slots = (d1, d2, d3, d4)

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
    save_config(cfg, cfg_path)
    loaded = load_config(cfg_path)
    assert loaded.game_mode is True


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
        fake, "set_display_key_slots", {"slots": [2, 3, 4, 5]}  # type: ignore[arg-type]
    )
    assert res_set == {"ok": True, "slots": [2, 3, 4, 5]}
    assert fake.slots == (2, 3, 4, 5)

    with pytest.raises(ValueError):
        daemon._exec_device_cmd(
            fake, "set_display_key_slots", {"slots": [1, 2, 3, 6]}  # type: ignore[arg-type]
        )

    res_sub = daemon._exec_device_cmd(fake, "subdevices", {})  # type: ignore[arg-type]
    assert res_sub["ok"] is True
    assert res_sub["subdevices"]["dock"]["fw_version"] == "0x0024"
    assert res_sub["subdevices"]["numpad"]["fw_version"] == "0x0020"

    res_info = daemon._exec_device_cmd(fake, "info", {"subdevices": True})  # type: ignore[arg-type]
    assert res_info["info"]["game_mode"] is True
    assert res_info["info"]["subdevices"]["dock"]["pid"] == "0x7a1f"


def test_cli_new_subcommands() -> None:
    parser = build_parser()
    args_info = parser.parse_args(["info", "--subdevices"])
    assert args_info.subdevices is True

    args_gm = parser.parse_args(["game-mode", "on"])
    assert args_gm.state == "on"

    args_get = parser.parse_args(["display-key-slots", "--get"])
    assert args_get.get is True

    args_set = parser.parse_args(["display-key-slots", "--set", "1", "2", "3", "4"])
    assert args_set.set == [1, 2, 3, 4]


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
