"""Unit tests for macro DSL, AI hooks, config patching, MCP server, and AI GUI dialog."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

from everest_basecamp.ai.hooks import (
    apply_action_plan,
    invoke_command_hook,
    invoke_openai_hook,
    parse_action_plan,
)
from everest_basecamp.ai.macro_dsl import (
    build_capability_schema,
    compile_macro_sequence,
    resolve_action_value,
    resolve_key_entry,
    text_to_macro_steps,
)
from everest_basecamp.ai.mcp_server import handle_jsonrpc_message
from everest_basecamp.cli.main import build_parser
from everest_basecamp.config.store import (
    AiConfig,
    AppConfig,
    apply_config_patch,
    load_config,
    save_config,
)
from everest_basecamp.data import load_keymap


def test_macro_dsl_chords_wait_text_and_edges() -> None:
    keymap = load_keymap("iso_no")
    steps = compile_macro_sequence("Ctrl+Shift+C, wait:50, Enter", keymap, default_delay_ms=20)
    assert len(steps) == 8
    # First 3 steps press Ctrl, Shift, C down
    assert [s["action"] for s in steps[:3]] == [1, 1, 1]
    # Next 3 steps release C, Shift, Ctrl in reverse
    assert [s["action"] for s in steps[3:6]] == [2, 2, 2]
    # wait:50 added onto the last release step before Enter
    assert steps[5]["delay_ms"] == 70
    assert steps[6]["key_name"] == "Enter"
    assert steps[7]["action"] == 2

    txt_steps = compile_macro_sequence("text:Hi", keymap, default_delay_ms=15)
    # 'H' = Shift down, H down, H up, Shift up (4) + 'i' = i down, i up (2)
    assert len(txt_steps) == 6
    assert all(s["delay_ms"] == 15 for s in txt_steps)

    edge_steps = compile_macro_sequence("down:Alt Left, tap:Tab, up:Alt Left", keymap)
    assert [s["action"] for s in edge_steps] == [1, 1, 2, 2]

    assert resolve_key_entry("esc", keymap) is not None
    assert resolve_action_value("media:mute", keymap) == ("key", 184)
    assert resolve_action_value("default", keymap) == ("key", 255)
    assert len(text_to_macro_steps("ok", keymap, delay_ms=10)) == 4

    schema = build_capability_schema("iso_no")
    assert len(schema["keys"]) > 80
    assert "framed" in schema["badge_styles"]


def test_apply_config_patch_and_validation() -> None:
    cfg = AppConfig()
    changes = apply_config_patch(
        cfg,
        {
            "game_mode": True,
            "active_profile": 3,
            "dock": {"menu_color": "#D97724", "menus": {"apm": False}, "display_brightness": 75},
            "profiles": {
                "3": {
                    "effect": "static",
                    "color1": "#112233",
                    "display_keys": {
                        "2": {
                            "text": "OBS",
                            "badge_style": "split",
                            "icon": "record",
                            "action_type": "command",
                            "action_value": "obs",
                        }
                    },
                }
            },
            "ai": {"endpoint": "http://localhost:11434/v1", "model": "qwen2.5-coder:7b"},
        },
        trusted=True,
    )
    assert len(changes) >= 6
    assert cfg.game_mode is True
    assert cfg.active_profile == 3
    assert cfg.dock.menu_color == "#d97724"
    assert cfg.dock.menus["apm"] is False
    assert cfg.dock.display_brightness == 75
    dk2 = cfg.get_profile(3).display_keys["2"]
    assert dk2.text == "OBS"
    assert dk2.badge_style == "split"
    assert dk2.icon == "record"
    assert cfg.ai.model == "qwen2.5-coder:7b"

    with pytest.raises(ValueError):
        apply_config_patch(cfg, {"unknown_field": 1})
    with pytest.raises(ValueError):
        apply_config_patch(cfg, {"active_profile": 9})
    with pytest.raises(ValueError):
        apply_config_patch(cfg, {"dock": {"menu_color": "not-a-color"}})


def test_parse_and_apply_action_plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    raw = """```json
    {
      "summary": "Add quick commit macro and update D1",
      "config_patch": {"game_mode": false},
      "macro": {"target_key": "F1", "sequence": "Ctrl+Shift+C, Enter", "mode": 1, "repeats": 1},
      "remaps": [{"src_key": "Caps Lock", "action": "Escape", "mods": []}],
      "display_keys": [{
        "key_index": 1,
        "text": "REC",
        "badge_style": "minimal",
        "icon": "record",
        "bg_color": "#161619",
        "fg_color": "#ececef",
        "accent_color": "#dc4c4c",
        "action_type": "command",
        "action_value": "obs",
        "upload": true
      }]
    }
    ```"""
    plan = parse_action_plan(raw, layout="iso_no")
    assert plan.macro is not None
    assert plan.macro.target_key == "F1"
    assert len(plan.macro.steps) == 8
    assert len(plan.remaps) == 1
    assert len(plan.display_keys) == 1

    cfg = AppConfig()
    calls: list[dict[str, Any]] = []

    def fake_send(req: dict[str, Any]) -> dict[str, Any]:
        calls.append(req)
        return {"ok": True}

    res = apply_action_plan(plan, cfg, fake_send, lambda: save_config(cfg), allow_commands=True)
    assert res["ok"] is True
    cmds = [c["cmd"] for c in calls]
    assert "upload_display_key" in cmds
    assert "reload_config" in cmds
    assert "remap_key" in cmds
    assert "set_macro" in cmds
    assert cfg.get_profile(1).display_keys["1"].text == "REC"


def test_invoke_command_and_openai_hooks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    script = tmp_path / "mock_hook.py"
    script.write_text(
        "import json, sys\n"
        "p = json.load(sys.stdin)\n"
        "print(json.dumps({'summary': p['prompt'], 'config_patch': {'game_mode': True}}))\n",
        encoding="utf-8",
    )
    out = invoke_command_hook(
        f"{sys.executable} {script}",
        {"prompt": "enable game mode", "layout": "iso_no"},
        timeout_sec=10.0,
    )
    parsed = parse_action_plan(out, layout="iso_no")
    assert parsed.summary == "enable game mode"
    assert parsed.config_patch == {"game_mode": True}

    # Mock OpenAI-compatible HTTP response and check Bearer header from env var
    monkeypatch.setenv("TEST_EVEREST_KEY", "secret-token-for-test")
    captured_headers: dict[str, str] = {}

    class _FakeResp:
        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps(
                {
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "summary": "from openai",
                                        "config_patch": {"active_profile": 2},
                                    }
                                )
                            }
                        }
                    ]
                }
            ).encode("utf-8")

    def _fake_urlopen(req: Any, timeout: float = 10.0) -> _FakeResp:
        del timeout
        captured_headers.update(dict(req.header_items()))
        return _FakeResp()

    monkeypatch.setattr("urllib.request.urlopen", _fake_urlopen)
    ai_cfg = AiConfig(
        enabled=True,
        endpoint="http://127.0.0.1:11434/v1",
        model="test-model",
        api_key_env="TEST_EVEREST_KEY",
    )
    resp_text = invoke_openai_hook(ai_cfg, {"prompt": "switch to 2", "layout": "iso_no"})
    assert captured_headers.get("Authorization") == "Bearer secret-token-for-test"
    assert parse_action_plan(resp_text).config_patch == {"active_profile": 2}


def test_mcp_jsonrpc_handlers(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    calls: list[dict[str, Any]] = []

    def fake_dispatch(req: dict[str, Any]) -> dict[str, Any]:
        calls.append(req)
        return {"ok": True}

    # Initialize
    init_resp = handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize"}, fake_dispatch, cfg_path
    )
    assert init_resp is not None
    assert init_resp["result"]["serverInfo"]["name"] == "everest-basecamp"

    # Notification returns None
    assert (
        handle_jsonrpc_message(
            {"jsonrpc": "2.0", "method": "notifications/initialized"}, fake_dispatch, cfg_path
        )
        is None
    )

    # Tools list
    list_resp = handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, fake_dispatch, cfg_path
    )
    assert list_resp is not None
    tool_names = {t["name"] for t in list_resp["result"]["tools"]}
    assert "everest_build_macro" in tool_names
    assert "everest_patch_config" in tool_names

    # Build macro dry run
    bm = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "everest_build_macro", "arguments": {"sequence": "Ctrl+C, Enter"}},
        },
        fake_dispatch,
        cfg_path,
    )
    assert bm is not None
    bm_payload = json.loads(bm["result"]["content"][0]["text"])
    assert bm_payload["step_count"] == 6

    # Patch config persists to cfg_path
    pc = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "everest_patch_config",
                "arguments": {"patch": {"active_profile": 4}},
            },
        },
        fake_dispatch,
        cfg_path,
    )
    assert pc is not None
    assert load_config(cfg_path).active_profile == 4

    # List keys
    lk = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "everest_list_keys", "arguments": {"query": "mute"}},
        },
        fake_dispatch,
        cfg_path,
    )
    assert lk is not None
    lk_payload = json.loads(lk["result"]["content"][0]["text"])
    assert "media" in lk_payload["functions"]

    # Resource read
    rr = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "resources/read",
            "params": {"uri": "everest://schema"},
        },
        fake_dispatch,
        cfg_path,
    )
    assert rr is not None
    schema_obj = json.loads(rr["result"]["contents"][0]["text"])
    assert schema_obj["device"].startswith("Mountain Everest Max")


def test_cli_new_ai_and_config_parsers() -> None:
    parser = build_parser()
    assert parser.parse_args(["config", "get"]).subcommand == "config"
    assert parser.parse_args(["config", "schema", "--layout", "ansi"]).layout == "ansi"
    assert parser.parse_args(["keys", "list", "--query", "f1"]).query == "f1"
    m = parser.parse_args(["macro", "--key", "F1", "--sequence", "Ctrl+C", "--dry-run"])
    assert m.key == "F1"
    assert m.dry_run is True
    assert parser.parse_args(["ai", "plan", "mute key"]).action == "plan"
    assert parser.parse_args(["mcp"]).subcommand == "mcp"


def test_ai_dialog_loads_macro_into_keys_tab(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))

    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from everest_basecamp.gui.ai_dialog import AiAssistantDialog
    from everest_basecamp.gui.keys_tab import KeysTab

    _app = QApplication.instance() or QApplication([])
    cfg = AppConfig()
    keys_tab = KeysTab("iso_no", lambda _r: {"ok": True})
    dlg = AiAssistantDialog(
        cfg,
        lambda _r: {"ok": True},
        lambda: None,
        on_macro_loaded=keys_tab.load_macro_plan,
    )
    plan = parse_action_plan(
        {"summary": "test", "macro": {"target_key": "F1", "sequence": "Ctrl+C"}}
    )
    dlg._on_plan_ready(plan)
    assert dlg.btn_apply.isEnabled() is True
    assert dlg.btn_load_macro.isEnabled() is True
    dlg._load_macro_only()
    assert len(keys_tab._macro_steps) == 4
    assert keys_tab.lbl_selected.text() == "F1"
    dlg.close()
    keys_tab.close()
    dlg.deleteLater()
    keys_tab.deleteLater()
    _app.processEvents()
