"""Plugin host, config section, CLI, and how the daemon routes keys and requests."""

from __future__ import annotations

import importlib
import json
import threading
import time
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest
from overlay_fakes import RED, YELLOW, FakeKeyboard, Rig

from everest_basecamp.ai.mcp_server import handle_jsonrpc_message
from everest_basecamp.config.store import (
    AppConfig,
    apply_config_patch,
    default_config_path,
    load_config,
    save_config,
    set_plugin_enabled,
)
from everest_basecamp.daemon.overlay import KeyAction, OverlayKey
from everest_basecamp.daemon.service import EverestDaemon
from everest_basecamp.plugins import Plugin, PluginContext, host
from everest_basecamp.transport.base import pad64

cli_main = importlib.import_module("everest_basecamp.cli.main")
plugin_cli = importlib.import_module("everest_basecamp.plugins.cli")
ICON = b"\x01\x02" * (72 * 72)


class _Good(Plugin):
    instances: list[_Good] = []

    def start(self, ctx: PluginContext) -> None:
        self.ctx = ctx
        self.events: list[Any] = []
        _Good.instances.append(self)

    def stop(self) -> None:
        self.events.append("stop")

    def tick(self) -> None:
        self.events.append("tick")

    def handle(self, action: str, request: dict[str, Any]) -> dict[str, Any]:
        self.events.append((action, request.get("name")))
        if action == "show":
            self.ctx.show(YELLOW, {1: OverlayKey(ICON, KeyAction("dismiss", "x"))})
        if action == "crash":
            raise RuntimeError("boom")
        if action == "refuse":
            raise ValueError("no thanks")
        return {"ok": True}

    @classmethod
    def add_cli(cls, sub: Any) -> None:
        sub.add_parser("good").set_defaults(plugin_request=lambda _args: {"plugin": "good"})


class _BadStart(_Good):
    def start(self, ctx: PluginContext) -> None:
        ctx.show(YELLOW, {})
        raise RuntimeError("no start")


class _BadTick(_Good):
    def tick(self) -> None:
        self.ctx.show(YELLOW, {})
        raise RuntimeError("no tick")


def _broken_import() -> type[Plugin]:
    raise SystemExit("import exits")


@pytest.fixture(autouse=True)
def _plugins(monkeypatch: pytest.MonkeyPatch) -> None:
    _Good.instances = []
    loaders: dict[str, Callable[[], type[Plugin]]] = {
        "good": lambda: _Good,
        "bad-start": lambda: _BadStart,
        "bad-tick": lambda: _BadTick,
        "broken": _broken_import,
    }
    monkeypatch.setattr(host, "available_plugins", lambda: loaders)
    monkeypatch.setattr(plugin_cli, "available_plugins", lambda: loaders)


def _host(rig: Rig, *enabled: str) -> host.PluginHost:
    plugin_host = host.PluginHost(rig.overlay, lambda: list(enabled), rig.state)
    plugin_host.sync()
    return plugin_host


def test_nothing_is_enabled_by_default(tmp_path: Path) -> None:
    assert load_config().plugins.enabled == []
    assert EverestDaemon(tmp_path / "s").handle_request({"cmd": "plugin", "action": "status"}) == {
        "ok": True,
        "running": [],
        "errors": {},
    }


def test_broken_plugins_do_not_stop_the_good_one(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    plugin_host = _host(rig, "broken", "bad-start", "missing", "bad-tick", "good")
    assert sorted(plugin_host._running) == ["bad-tick", "good"]
    plugin_host.tick()
    status = plugin_host.handle({"action": "status"})
    assert status["running"] == ["good"]
    assert sorted(status["errors"]) == ["bad-start", "bad-tick", "broken", "missing"]
    rig.finish()
    assert rig.keyboard.lighting == "stored"


def test_handle_errors_are_answers(tmp_path: Path) -> None:
    plugin_host = _host(Rig(tmp_path), "good")
    assert "boom" in plugin_host.handle({"plugin": "good", "action": "crash"})["error"]
    assert plugin_host.handle({"plugin": "good", "action": "refuse"})["error"] == "no thanks"
    assert "not enabled" in plugin_host.handle({"plugin": "other"})["error"]
    assert plugin_host.handle({"plugin": "good", "action": "fine"}) == {"ok": True}


def test_plugin_enabled_while_running_gets_ticks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ticked = threading.Event()
    monkeypatch.setattr(host, "TICK_SEC", 0.01)
    monkeypatch.setattr(_Good, "tick", lambda _self: ticked.set())
    enabled: list[str] = []
    plugin_host = host.PluginHost(Rig(tmp_path).overlay, lambda: enabled, tmp_path)
    plugin_host.start()
    time.sleep(0.1)  # let the thread start waiting with nothing to run
    enabled.append("good")
    try:
        assert plugin_host.handle({"action": "reload"})["running"] == ["good"]
        assert ticked.wait(timeout=2.0)
    finally:
        plugin_host.stop()


def test_disabling_stops_the_plugin_and_clears_its_overlay(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    enabled = ["good"]
    plugin_host = host.PluginHost(rig.overlay, lambda: enabled, tmp_path)
    plugin_host.sync()
    plugin_host.handle({"plugin": "good", "action": "show"})
    rig.settle()
    assert rig.keyboard.lighting == YELLOW
    enabled.clear()
    plugin_host.sync()
    rig.finish()
    assert _Good.instances[0].events[-1] == "stop"
    assert rig.keyboard.lighting == "stored"


def test_context_checks_what_is_shown(tmp_path: Path) -> None:
    ctx = PluginContext("good", tmp_path, Rig(tmp_path).overlay)
    with pytest.raises(ValueError, match="1..4"):
        ctx.show(YELLOW, {5: OverlayKey(ICON)})
    with pytest.raises(ValueError, match="10368 bytes"):
        ctx.show(YELLOW, {1: OverlayKey(b"short")})


def test_no_config_patch_or_stale_save_can_enable_a_plugin() -> None:
    save_config(AppConfig())
    with pytest.raises(ValueError, match="plugins"):
        apply_config_patch(load_config(), {"plugins": {"enabled": ["good"]}})
    call = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "everest_patch_config",
            "arguments": {"patch": {"plugins": {"enabled": ["good"]}}},
        },
    }
    answer = handle_jsonrpc_message(call, lambda _req: {"ok": True})
    assert "Unknown top-level config key: 'plugins'" in json.dumps(answer)
    assert load_config().plugins.enabled == []

    stale = load_config()
    set_plugin_enabled("good", True)
    save_config(stale)
    assert load_config().plugins.enabled == ["good"]
    newer = load_config()
    set_plugin_enabled("good", False)
    save_config(newer)
    assert load_config().plugins.enabled == []


@pytest.mark.parametrize("section", ["x", {"enabled": "good"}, {"enabled": [1, None]}, None])
def test_damaged_plugins_section_enables_nothing(section: Any) -> None:
    path = default_config_path()
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({**asdict(AppConfig()), "plugins": section}), encoding="utf-8")
    assert load_config().plugins.enabled == []


@pytest.fixture
def _no_keyboard(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden() -> None:
        raise AssertionError("the keyboard was opened")

    monkeypatch.setattr(cli_main, "HidrawTransport", forbidden)


@pytest.mark.usefixtures("_no_keyboard")
def test_cli_enables_and_disables(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli_main.main(["plugin", "enable", "nope"]) == 1
    with pytest.raises(SystemExit):
        cli_main.main(["good"])
    assert cli_main.main(["plugin", "enable", "good"]) == 0
    assert load_config().plugins.enabled == ["good"]
    capsys.readouterr()
    assert cli_main.main(["good"]) == 1
    assert "daemon is not running" in capsys.readouterr().out
    assert cli_main.main(["plugin", "list"]) == 0
    listed = {p["name"]: p["enabled"] for p in json.loads(capsys.readouterr().out)["plugins"]}
    assert listed == {"good": True, "bad-start": False, "bad-tick": False, "broken": False}
    assert cli_main.main(["plugin", "disable", "good"]) == 0
    assert load_config().plugins.enabled == []


@pytest.mark.usefixtures("_no_keyboard")
def test_cli_works_when_an_enabled_plugin_cannot_load(capsys: pytest.CaptureFixture[str]) -> None:
    set_plugin_enabled("broken", True)
    assert cli_main.main(["plugin", "list"]) == 0
    assert "commands of plugin broken are missing" in capsys.readouterr().err


class _Daemon:
    """A daemon with a fake keyboard, driven step by step."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        set_plugin_enabled("good", True)
        self.daemon = EverestDaemon(tmp_path / "daemon.sock")
        self.keyboard = FakeKeyboard()
        self.now = 50.0
        self.ran: list[tuple[str, str]] = []
        monkeypatch.setattr(self.daemon, "_ensure_connected", lambda: self.keyboard)
        monkeypatch.setattr(self.daemon, "_dispatch_async", lambda a: self.ran.append(_as_tuple(a)))
        monkeypatch.setattr(self.daemon._overlay, "_clock", lambda: self.now)
        monkeypatch.setattr(self.daemon._overlay, "_sleep", lambda _sec: None)
        monkeypatch.setattr("time.sleep", lambda _sec: None)
        self.daemon._plugins.sync()

    def settle(self) -> None:
        while self.daemon._overlay.step() not in (None, 2.0):
            self.now += 0.5

    def press(self, key_index: int) -> None:
        for bits in (1 << key_index, 0):
            packet = bytearray(pad64(b"\x01"))
            packet[42] = bits
            self.daemon._on_raw_event(bytes(packet))

    def send(self, **req: Any) -> dict[str, Any]:
        return self.daemon.handle_request(req)


def _as_tuple(action: Any) -> tuple[str, str]:
    return (action.action_type, action.action_value)


@pytest.fixture
def running(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Daemon:
    return _Daemon(tmp_path, monkeypatch)


def test_dismiss_press_reaches_the_plugin_once_armed(
    running: _Daemon, monkeypatch: pytest.MonkeyPatch
) -> None:
    handled = threading.Event()
    original = running.daemon._plugins.handle

    def handle(req: dict[str, Any]) -> dict[str, Any]:
        resp = original(req)
        handled.set()
        return resp

    running.send(cmd="plugin", plugin="good", action="show")
    running.settle()
    monkeypatch.setattr(running.daemon._plugins, "handle", handle)
    running.press(1)
    running.press(2)
    assert running.ran == [("media", "next")]
    assert not handled.is_set()
    running.now += 1.0
    running.press(1)
    assert handled.wait(timeout=5)
    assert _Good.instances[0].events[-1] == ("dismiss", "x")
    assert running.ran == [("media", "next")]


def test_plugin_requests_need_no_keyboard(
    running: _Daemon, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(running.daemon, "_ensure_connected", lambda: None)
    assert running.send(cmd="plugin", plugin="good", action="hi") == {"ok": True}
    assert running.send(cmd="info")["ok"] is False


def test_daemon_commands_during_an_alert(running: _Daemon) -> None:
    lighting = {"cmd": "apply_lighting", "effect": "static", "color1": "#ff0000"}
    assert running.send(**lighting) == {"ok": True}
    running.send(cmd="plugin", plugin="good", action="show")
    running.settle()
    refused = running.send(cmd="set_display_key_slots", slots=[0, 0, 0, 0])
    assert "alert is showing" in refused["error"]
    assert running.send(**lighting) == {"ok": True, "deferred": True}
    assert running.send(cmd="set_profile", profile=2) == {"ok": True, "profile": 2}
    assert running.keyboard.lighting == "stored"
    running.settle()
    assert running.keyboard.lighting == YELLOW
    assert running.keyboard.switches == [(2, 0)]

    running.send(**lighting)
    running.daemon._plugins.stop()
    running.settle()
    assert running.keyboard.lighting == RED
    assert running.keyboard.switches == [(2, 0)]


def test_hardware_events_forget_the_known_lighting(running: _Daemon) -> None:
    memory = running.daemon._overlay._lighting
    for byte_index, bit in ((39, 1), (39, 3), (37, 3), (37, 6), (38, 1)):
        running.send(cmd="apply_lighting", effect="static")
        assert memory.known_for(running.daemon.config.active_profile)
        packet = bytearray(pad64(b"\x01"))
        packet[byte_index] = 1 << bit
        running.daemon._on_raw_event(bytes(packet))
        running.daemon._on_raw_event(pad64(b"\x01"))
        assert memory.known_for(running.daemon.config.active_profile) is None
