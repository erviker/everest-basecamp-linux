"""Alerts plugin: files, priority, time limits, and the command line."""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from typing import Any

import pytest
from overlay_fakes import Rig
from PIL import Image

from everest_basecamp.config.store import set_plugin_enabled
from everest_basecamp.plugins.alert_files import AlertError, load_alert, load_all_alerts
from everest_basecamp.plugins.alerts import AlertsPlugin
from everest_basecamp.plugins.base import PluginContext

cli_main = importlib.import_module("everest_basecamp.cli.main")
plugin_cli = importlib.import_module("everest_basecamp.plugins.cli")
EXAMPLE = Path(__file__).parent.parent / "docs" / "examples" / "example-alert.json"
KEY = {"text": "GO", "action_type": "command", "action_value": "true"}


def _write(directory: Path, stem: str, **extra: Any) -> None:
    directory.mkdir(exist_ok=True)
    alert = {"name": stem, "color": "#ffc800", **extra}
    (directory / f"{stem}.json").write_text(json.dumps(alert), encoding="utf-8")


class _Alerts:
    """The plugin on top of a real overlay and a fake keyboard."""

    def __init__(self, tmp_path: Path) -> None:
        self.files = tmp_path / "alerts"
        self.rig = Rig(tmp_path / "state")
        self.plugin = AlertsPlugin(clock=self.rig.clock)
        for name, color, priority in (("low", 1, 0), ("high", 2, 5), ("high2", 3, 5)):
            _write(self.files, name, color=f"#00000{color}", priority=priority, ttl_sec=60)
        self.plugin.start(PluginContext("alerts", self.files, self.rig.overlay))

    def do(self, action: str, name: str | None = None) -> dict[str, Any]:
        return self.plugin.handle(action, {"name": name})

    def showing(self) -> str:
        self.plugin.tick()
        self.rig.finish()
        lighting = self.rig.keyboard.lighting
        return {(0, 0, 1): "low", (0, 0, 2): "high", (0, 0, 3): "high2"}.get(lighting, "normal")


@pytest.fixture
def alerts(tmp_path: Path) -> _Alerts:
    return _Alerts(tmp_path)


def test_highest_priority_then_newest_then_next(alerts: _Alerts) -> None:
    alerts.do("raise", "high")
    assert alerts.do("raise", "low")["showing"] is False
    assert alerts.showing() == "high"
    alerts.do("raise", "high2")
    assert alerts.showing() == "high2"
    alerts.do("raise", "high")
    assert alerts.showing() == "high2"
    assert alerts.do("clear", "high2")["cleared"] == ["high2"]
    assert alerts.showing() == "high"
    alerts.do("dismiss", "high")
    assert alerts.showing() == "low"
    assert alerts.rig.keyboard.switches == []
    alerts.do("clear")
    assert alerts.showing() == "normal"
    assert len(alerts.rig.keyboard.switches) == 1


def test_time_limit_and_renewal(alerts: _Alerts) -> None:
    alerts.do("raise", "low")
    alerts.rig.clock.now += 50
    alerts.do("raise", "low")
    alerts.rig.clock.now += 50
    assert alerts.showing() == "low"
    assert alerts.do("list")["active"][0]["expires_in_sec"] < 10
    alerts.rig.clock.now += 10
    assert alerts.showing() == "normal"


def test_without_time_limit_it_lasts(alerts: _Alerts) -> None:
    _write(alerts.files, "low", color="#000001")
    alerts.do("raise", "low")
    alerts.rig.clock.now += 1e6
    assert alerts.showing() == "low"


def test_icons_are_preloaded_so_an_alert_needs_no_upload(tmp_path: Path) -> None:
    _write(tmp_path / "alerts", "door", keys={"2": KEY, "3": KEY})
    alerts = _Alerts(tmp_path)
    while alerts.rig.overlay.step() is not None:
        pass
    assert len(alerts.rig.keyboard.uploads) == 1
    alerts.do("raise", "door")
    while alerts.rig.overlay.step() == 0.0:
        pass
    alerts.rig.arm()
    assert len(alerts.rig.keyboard.uploads) == 1
    actions = [alerts.rig.overlay.action_for(k, None) for k in (1, 2, 3, 4)]
    assert [a.action_value if a else None for a in actions] == [None, "true", "true", None]


def test_dismiss_key_names_its_own_alert(tmp_path: Path) -> None:
    _write(tmp_path, "door", keys={"4": {"text": "OK", "action_type": "dismiss"}})
    action = load_alert(tmp_path, "door").keys[4].action
    assert (action.action_type, action.action_value) == ("dismiss", "door")


def test_shipped_example_is_valid() -> None:
    alert = load_alert(EXAMPLE.parent, EXAMPLE.stem)
    assert sorted(alert.keys) == [1, 4]


def test_image_path_is_relative_to_the_alert_file(tmp_path: Path) -> None:
    Image.new("RGB", (10, 10), (255, 0, 0)).save(tmp_path / "red.png")
    _write(tmp_path, "pic", keys={"1": {"image_path": "red.png"}})
    assert load_alert(tmp_path, "pic").keys[1].payload == b"\x00\xf8" * (72 * 72)


@pytest.mark.parametrize("name", ["../secret", "a/b", "", ".hidden", "a\n", None, 5, "x" * 65])
def test_unsafe_names_are_refused(tmp_path: Path, name: object) -> None:
    with pytest.raises(AlertError, match="Invalid alert name"):
        load_alert(tmp_path, name)


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ({"name": "other"}, "same as the file name"),
        ({"color": "yellow"}, "color must be #RRGGBB"),
        ({"color": "#+1+1+1"}, "color must be #RRGGBB"),
        ({"priority": "high"}, "priority must be a whole number"),
        ({"ttl_sec": 0}, "ttl_sec must be above 0"),
        ({"ttl_sec": float("nan")}, "ttl_sec must be above 0"),
        ({"colour": "#ffffff"}, "unknown field 'colour'"),
        ({"keys": {"5": KEY}}, "unknown key '5'"),
        ({"keys": {"1": {**KEY, "label": "x"}}}, "unknown key 1 field 'label'"),
        ({"keys": {"1": {"text": 5}}}, "every field must be text"),
        ({"keys": {"1": {}}}, "needs text, icon, or image_path"),
        ({"keys": {"1": {"image_path": "missing.png"}}}, "cannot use image_path"),
        ({"keys": {"1": {"image_path": "~nobody-here/a.png"}}}, "cannot use image_path"),
        ({"keys": {"1": {"text": "a", "icon": "door"}}}, "icon must be one of"),
        ({"keys": {"1": {"text": "a", "action_type": "shell"}}}, "action_type must be one of"),
        ({"keys": {"1": {**KEY, "action_value": '"'}}}, "must be a command line"),
        (
            {"keys": {"1": {"text": "a", "action_type": "url", "action_value": "file:///x"}}},
            "http or https",
        ),
    ],
)
def test_one_bad_file_is_explained_and_does_not_hide_others(
    tmp_path: Path, extra: dict[str, Any], message: str
) -> None:
    _write(tmp_path, "good")
    _write(tmp_path, "bad", **extra)
    (tmp_path / "junk.json").write_text("{", encoding="utf-8")
    loaded, errors = load_all_alerts(tmp_path)
    assert [alert.name for alert in loaded] == ["good"]
    assert sorted(errors) == ["bad.json", "junk.json"]
    assert message in errors["bad.json"]


def test_alert_commands_exist_only_when_enabled(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit):
        cli_main.main(["alert", "list"])
    set_plugin_enabled("alerts", True)
    sent: list[dict[str, Any]] = []

    def answer(req: dict[str, Any]) -> dict[str, Any]:
        sent.append(req)
        return {"ok": True}

    monkeypatch.setattr(plugin_cli, "send_ipc_request", answer)
    for args in (["raise", "door"], ["clear"], ["preload", "--forget"], ["list"]):
        assert cli_main.main(["alert", *args]) == 0
    base = {"cmd": "plugin", "plugin": "alerts"}
    assert sent == [
        {**base, "action": "raise", "name": "door"},
        {**base, "action": "clear"},
        {**base, "action": "preload", "forget": True},
        {**base, "action": "list"},
    ]
    capsys.readouterr()
