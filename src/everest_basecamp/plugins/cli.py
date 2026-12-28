"""Command line for plugins. It only talks to the daemon, never to the keyboard."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from typing import Any

from ..config.store import load_config, set_plugin_enabled
from ..daemon.service import send_ipc_request
from .host import available_plugins

SubParsers = argparse._SubParsersAction


def add_plugin_commands(
    sub: SubParsers[argparse.ArgumentParser], enabled_plugins: Sequence[str]
) -> None:
    """Add ``plugin`` and the commands of enabled plugins."""
    p_plugin = sub.add_parser("plugin", help="List, enable, or disable optional plugins")
    p_plugin.set_defaults(plugin_request=None)
    p_plugin_sub = p_plugin.add_subparsers(dest="action", required=True)
    p_plugin_sub.add_parser("list", help="Show installed plugins and their state")
    for action in ("enable", "disable"):
        p_plugin_sub.add_parser(action, help=f"{action.capitalize()} a plugin").add_argument("name")

    installed = available_plugins() if enabled_plugins else {}
    for name in enabled_plugins:
        if name not in installed:
            continue
        try:
            installed[name]().add_cli(sub)
        except (Exception, SystemExit) as exc:
            print(f"Warning: commands of plugin {name} are missing: {exc}", file=sys.stderr)


def _ask_daemon(req: dict[str, Any]) -> dict[str, Any]:
    try:
        return send_ipc_request({"cmd": "plugin", **req})
    except (FileNotFoundError, ConnectionRefusedError):
        return {"ok": False, "error": "The daemon is not running"}
    except (OSError, ValueError) as exc:
        return {"ok": False, "error": f"No answer from the daemon: {exc}"}


def _list_plugins() -> dict[str, Any]:
    enabled = load_config().plugins.enabled
    status = _ask_daemon({"action": "status"})
    errors = status.get("errors", {})
    plugins = [
        {
            "name": name,
            "enabled": name in enabled,
            "running": name in status.get("running", []),
            **({"error": errors[name]} if name in errors else {}),
        }
        for name in sorted({*available_plugins(), *enabled})
    ]
    resp: dict[str, Any] = {"ok": True, "plugins": plugins}
    if not status["ok"]:
        resp["daemon"] = status["error"]
    return resp


def _set_enabled(name: str, enabled: bool) -> dict[str, Any]:
    if enabled and name not in available_plugins():
        return {"ok": False, "error": f"Plugin {name!r} is not installed"}
    set_plugin_enabled(name, enabled)
    status = _ask_daemon({"action": "reload"})
    resp = {"ok": True, "name": name, "enabled": enabled}
    if not status["ok"]:
        return {**resp, "daemon": status["error"]}
    if enabled and name in status["errors"]:
        return {**resp, "ok": False, "error": status["errors"][name]}
    return resp


def run_plugin_command(args: argparse.Namespace) -> int:
    if args.plugin_request is not None:
        resp = _ask_daemon(args.plugin_request(args))
    elif args.action == "list":
        resp = _list_plugins()
    else:
        resp = _set_enabled(args.name, args.action == "enable")
    print(json.dumps(resp, indent=2))
    return 0 if resp.get("ok") else 1
