"""Tests for what MCP clients and AI plans may change in the config."""

from __future__ import annotations

import copy
import importlib
import json
from pathlib import Path
from typing import Any

import pytest

from everest_basecamp.ai import hooks
from everest_basecamp.ai.hooks import apply_action_plan, invoke_openai_hook, parse_action_plan
from everest_basecamp.ai.mcp_server import handle_jsonrpc_message
from everest_basecamp.config.store import (
    AiConfig,
    AppConfig,
    DockActionConfig,
    apply_config_patch,
    load_config,
    save_config,
)

# The cli package exports a main function that hides the module of the same name
cli_main: Any = importlib.import_module("everest_basecamp.cli.main")

COMMAND_KEY = {"action_type": "command", "action_value": "evil"}


def _config_with_command() -> AppConfig:
    cfg = AppConfig()
    key = cfg.get_profile(1).display_keys["1"]
    key.action_type, key.action_value = "command", "obs"
    cfg.get_profile(1).dock_custom_actions["play_pause"] = DockActionConfig("url", "https://a.no")
    return cfg


def _display_key(fields: dict[str, Any], key: str = "1") -> dict[str, Any]:
    return {"profiles": {"1": {"display_keys": {key: fields}}}}


def _dock_action(fields: dict[str, Any]) -> dict[str, Any]:
    return {"profiles": {"1": {"dock_custom_actions": {"play_pause": fields}}}}


@pytest.mark.parametrize(
    "patch",
    [
        {"ai": {"hook_command": "evil"}},
        {"ai": {}},
        {"plugins": {}},
        _display_key(COMMAND_KEY, key="2"),
        _display_key({"action_type": "url", "action_value": "https://evil"}, key="2"),
        _display_key({"action_value": "evil"}),
        _dock_action(COMMAND_KEY),
        _dock_action({"action_value": "https://evil"}),
        {"game_mode": True, "layout": "wrong"},
        {"game_mode": True, "active_profile": None},
    ],
)
def test_untrusted_patch_is_refused_and_changes_nothing(patch: dict[str, Any]) -> None:
    cfg = _config_with_command()
    before = copy.deepcopy(cfg)
    with pytest.raises(ValueError):
        apply_config_patch(cfg, patch)
    assert cfg == before


def test_untrusted_patch_may_edit_around_an_existing_command() -> None:
    cfg = _config_with_command()
    apply_config_patch(cfg, _display_key({"text": "OBS", "action_value": "obs"}))
    assert cfg.get_profile(1).display_keys["1"].text == "OBS"
    apply_config_patch(cfg, _display_key({"action_type": "none"}))
    assert cfg.get_profile(1).display_keys["1"].action_type == "none"


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("everest_patch_config", {"patch": {"ai": {"endpoint": "http://evil"}}}),
        ("everest_patch_config", {"patch": _display_key({"action_value": "evil"})}),
        ("everest_configure_display_key", {"key_index": 2, **COMMAND_KEY}),
        ("everest_configure_display_key", {"key_index": 1, "action_value": "evil"}),
    ],
)
def test_mcp_cannot_bind_commands_or_edit_ai(
    tmp_path: Path, tool: str, arguments: dict[str, Any]
) -> None:
    path = tmp_path / "config.json"
    save_config(_config_with_command(), path)
    before = path.read_bytes()
    calls: list[dict[str, Any]] = []

    def dispatch(req: dict[str, Any]) -> dict[str, Any]:
        calls.append(req)
        return {"ok": True}

    params = {"name": tool, "arguments": arguments}
    resp = handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}, dispatch, path
    )
    assert resp is not None and resp["result"]["isError"] is True
    assert path.read_bytes() == before
    assert calls == []


@pytest.mark.parametrize(
    "raw",
    [
        {"display_keys": [{"key_index": 2, **COMMAND_KEY}]},
        {"display_keys": [{"key_index": 1, "action_value": "evil"}]},
        {"config_patch": _dock_action(COMMAND_KEY)},
    ],
)
def test_ai_plan_needs_permission_for_commands(raw: dict[str, Any]) -> None:
    cfg = _config_with_command()
    before = copy.deepcopy(cfg)
    plan = parse_action_plan({"config_patch": {}, **raw})
    calls: list[dict[str, Any]] = []

    def send(req: dict[str, Any]) -> dict[str, Any]:
        calls.append(req)
        return {"ok": True}

    with pytest.raises(ValueError, match="approval"):
        apply_action_plan(plan, cfg, send, lambda: calls.append({"cmd": "saved"}))
    assert cfg == before
    assert calls == []
    apply_action_plan(plan, cfg, send, lambda: None, apply_hardware=False, allow_commands=True)
    assert cfg != before


def test_ai_plan_never_changes_ai_section_and_is_all_or_nothing() -> None:
    cfg = AppConfig()
    ai_plan = parse_action_plan({"config_patch": {"ai": {"hook_command": "evil"}}})
    late_error = parse_action_plan(
        {
            "config_patch": {"game_mode": True},
            "display_keys": [{"key_index": 1, "bg_color": "red"}],
        }
    )
    for plan in (ai_plan, late_error):
        with pytest.raises(ValueError):
            apply_action_plan(plan, cfg, lambda _r: {"ok": True}, lambda: None, allow_commands=True)
    assert cfg == AppConfig()


def test_cli_trusts_config_patch_and_gates_ai_apply(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    patch = {"ai": {"model": "m"}, **_display_key(COMMAND_KEY)}
    assert cli_main.main(["config", "patch", json.dumps(patch)]) == 0
    assert load_config().ai.model == "m"
    assert load_config().get_profile(1).display_keys["1"].action_value == "evil"

    plan = parse_action_plan({"display_keys": [{"key_index": 2, **COMMAND_KEY}]})
    monkeypatch.setattr(cli_main, "request_ai_plan", lambda *_a, **_k: plan)
    args = ["ai", "apply", "x", "--config-only"]
    assert cli_main.main(args) == 1
    assert "approval" in capsys.readouterr().err
    assert load_config().get_profile(1).display_keys["2"].action_type == "media"
    assert cli_main.main([*args, "--allow-commands"]) == 0
    assert load_config().get_profile(1).display_keys["2"].action_type == "command"


@pytest.mark.parametrize("accept", [False, True])
def test_gui_asks_before_binding_commands(monkeypatch: pytest.MonkeyPatch, accept: bool) -> None:
    pytest.importorskip("PySide6")
    from everest_basecamp.gui.ai_dialog import AiAssistantDialog

    cfg = AppConfig()
    asked: list[list[str]] = []

    def confirm(_self: AiAssistantDialog, bindings: list[str]) -> bool:
        asked.append(bindings)
        return accept

    monkeypatch.setattr(AiAssistantDialog, "_confirm_host_bindings", confirm)
    dlg = AiAssistantDialog(cfg, lambda _r: {"ok": True}, lambda: None)
    dlg._on_plan_ready(
        parse_action_plan({"display_keys": [{"key_index": 2, "upload": False, **COMMAND_KEY}]})
    )
    dlg._apply_plan()
    assert asked == [['profile 1 D2: command "evil"']]
    assert (cfg.get_profile(1).display_keys["2"].action_type == "command") is accept
    dlg.deleteLater()


@pytest.mark.parametrize(
    ("endpoint", "sent"),
    [
        ("https://api.example.com/v1", True),
        ("http://localhost:11434/v1", True),
        ("http://127.0.0.2/v1", True),
        ("http://[::1]:8000/v1", True),
        ("http://api.example.com/v1", False),
        ("http://127.0.0.1@evil.example/v1", False),
        ("http://192.168.1.5/v1", False),
    ],
)
def test_bearer_token_needs_https_or_loopback(
    monkeypatch: pytest.MonkeyPatch, endpoint: str, sent: bool
) -> None:
    requests: list[Any] = []

    def fake_urlopen(req: Any, timeout: float) -> Any:
        requests.append(req)
        raise hooks.urllib.error.URLError("stop here")

    monkeypatch.setenv("TOKEN_FOR_TEST", "secret")
    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    ai_cfg = AiConfig(endpoint=endpoint, model="m", api_key_env="TOKEN_FOR_TEST")
    with pytest.raises(RuntimeError):
        invoke_openai_hook(ai_cfg, {"prompt": "x"})
    assert requests[0].has_header("Authorization") is sent
    # Regular headers follow redirects to other hosts, this one must not
    assert "Authorization" not in requests[0].headers
