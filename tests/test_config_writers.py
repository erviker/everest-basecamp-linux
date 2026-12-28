"""Tests for several processes sharing one config file."""

from __future__ import annotations

import importlib
import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

import pytest

from everest_basecamp.ai.mcp_server import handle_jsonrpc_message
from everest_basecamp.config.store import (
    AppConfig,
    DisplayKeyConfig,
    apply_config_patch,
    default_config_path,
    load_config,
    save_config,
)
from everest_basecamp.daemon.service import EverestDaemon

cli_main: Any = importlib.import_module("everest_basecamp.cli.main")


@pytest.fixture(name="path")
def _path(tmp_path: Path) -> Path:
    path = tmp_path / "config.json"
    save_config(AppConfig(), path)
    return path


def test_two_writers_keep_each_others_changes(path: Path) -> None:
    gui, daemon = load_config(path), load_config(path)
    gui.get_profile(1).color1 = "#111111"
    save_config(gui, path)
    daemon.active_profile = 3
    save_config(daemon, path)

    on_disk = load_config(path)
    assert (on_disk.get_profile(1).color1, on_disk.active_profile) == ("#111111", 3)
    # The second writer took over what the first one changed, and does not revert it later
    assert daemon.get_profile(1).color1 == "#111111"
    gui.game_mode = True
    save_config(gui, path)
    assert gui.active_profile == 3
    assert load_config(path) == gui


def test_removed_colors_stay_removed(path: Path) -> None:
    first = load_config(path)
    first.get_profile(1).custom_colors = {"1": "#111111", "2": "#222222"}
    save_config(first, path)
    other = load_config(path)
    del first.get_profile(1).custom_colors["1"]
    save_config(first, path)
    other.get_profile(1).custom_colors["3"] = "#333333"
    save_config(other, path)
    assert load_config(path).get_profile(1).custom_colors == {"2": "#222222", "3": "#333333"}


def test_action_type_and_value_are_never_mixed(path: Path) -> None:
    human, mcp = load_config(path), load_config(path)
    human_key = human.get_profile(1).display_keys["1"]
    human_key.action_type, human_key.action_value = "command", "obs"
    save_config(human, path)
    patch = {"profiles": {"1": {"display_keys": {"1": {"action_value": "evil"}}}}}
    apply_config_patch(mcp, patch)
    save_config(mcp, path)
    key = load_config(path).get_profile(1).display_keys["1"]
    assert (key.action_type, key.action_value) == ("media", "evil")


def test_unknown_keys_survive_a_save(path: Path) -> None:
    raw = json.loads(path.read_text())
    raw["future_section"] = {"weather": {"enabled": True}}
    path.write_text(json.dumps(raw))
    cfg = load_config(path)
    cfg.game_mode = True
    save_config(cfg, path)
    save_config(AppConfig(), path)
    assert json.loads(path.read_text())["future_section"] == {"weather": {"enabled": True}}


def test_parallel_saves_lose_nothing(path: Path) -> None:
    def write(index: int) -> None:
        cfg = load_config(path)
        cfg.get_profile(1).custom_colors[str(index)] = "#123456"
        save_config(cfg, path)

    threads = [threading.Thread(target=write, args=(i,)) for i in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(load_config(path).get_profile(1).custom_colors) == 20
    assert not list(path.parent.glob("*.tmp"))


@pytest.mark.parametrize(
    "bad",
    [
        "{ not json",
        "[]",
        '{"dock": []}',
        '{"active_profile": "two"}',
        '{"game_mode": "false"}',
        '{"ai": {"endpoint": null}}',
        '{"profiles": {"1": {"display_keys": {"1": 5}}}}',
        '{"profiles": {"1": {"brightness": Infinity}}}',
    ],
)
def test_invalid_file_is_copied_before_it_is_replaced(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, bad: str
) -> None:
    path = tmp_path / "config.json"
    path.write_text(bad)
    with caplog.at_level(logging.WARNING):
        cfg = load_config(path)
        load_config(path)
    assert cfg == AppConfig()
    assert "is invalid" in caplog.text
    assert path.read_text() == bad
    save_config(cfg, path)
    copies = list(tmp_path.glob("config.json.invalid-*"))
    assert [copy.read_text() for copy in copies] == [bad]
    assert load_config(path) == AppConfig()


def test_file_that_breaks_while_running_does_not_lose_the_loaded_config(path: Path) -> None:
    cfg = load_config(path)
    cfg.get_profile(1).name = "Work"
    save_config(cfg, path)
    path.write_text("{")
    cfg.game_mode = True
    save_config(cfg, path)
    assert load_config(path).get_profile(1).name == "Work"


def test_failed_write_leaves_file_and_directory_clean(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = path.read_bytes()

    def fail(*_args: object) -> None:
        raise OSError("disk full")

    cfg = load_config(path)
    cfg.game_mode = True
    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError):
        save_config(cfg, path)
    monkeypatch.undo()
    assert path.read_bytes() == before
    assert not list(path.parent.glob("*.tmp"))
    save_config(cfg, path)
    assert load_config(path).game_mode is True


def test_daemon_reloads_config_without_a_keyboard(tmp_path: Path) -> None:
    daemon = EverestDaemon(socket_path=tmp_path / "test.sock")
    cfg = load_config()
    cfg.get_profile(1).display_keys["1"] = DisplayKeyConfig(text="NEW")
    save_config(cfg)
    assert daemon.handle_request({"cmd": "reload_config"}) == {"ok": True}
    assert daemon.config.get_profile(1).display_keys["1"].text == "NEW"


def test_cli_reload_never_opens_the_keyboard(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden() -> None:
        raise AssertionError("opened the keyboard")

    monkeypatch.setattr(cli_main, "HidrawTransport", forbidden)
    assert cli_main._dispatch({"cmd": "reload_config"}, direct=False)["ok"] is False


def test_mcp_display_key_reloads_the_daemon(path: Path) -> None:
    calls: list[str] = []

    def dispatch(req: dict[str, Any]) -> dict[str, Any]:
        calls.append(req["cmd"])
        return {"ok": True}

    params = {
        "name": "everest_configure_display_key",
        "arguments": {"key_index": 1, "text": "HI", "upload": False},
    }
    handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}, dispatch, path
    )
    assert calls == ["reload_config"]


def test_gui_shows_changes_made_elsewhere_after_saving() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from everest_basecamp.gui.app import MainWindow

    win = MainWindow()
    other = load_config()
    other.get_profile(1).display_keys["1"].text = "OTHER"
    save_config(other)
    win.display_keys_tab._save_current()
    assert win.display_keys_tab.txt_label.text() == "OTHER"
    win.display_keys_tab._save_current()
    assert load_config(default_config_path()).get_profile(1).display_keys["1"].text == "OTHER"
    win.close()
    win.deleteLater()
