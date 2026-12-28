"""Turns the keyboard one colour and swaps display keys while an alert is active."""

from __future__ import annotations

import argparse
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .alert_files import Alert, check_name, load_alert, load_all_alerts
from .base import Plugin, PluginContext


@dataclass
class _ActiveAlert:
    alert: Alert
    order: int  # rises with every alert raised
    expires_at: float | None


class AlertsPlugin(Plugin):
    """Shows the active alert with the highest priority, and the newest among equals."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._active: dict[str, _ActiveAlert] = {}
        self._raised = 0

    def start(self, ctx: PluginContext) -> None:
        self._ctx = ctx
        self._preload(forget=False)

    def tick(self) -> None:
        now = self._clock()
        expired = [
            name
            for name, active in self._active.items()
            if active.expires_at is not None and active.expires_at <= now
        ]
        self._end(expired)

    def handle(self, action: str, request: dict[str, Any]) -> dict[str, Any]:
        self.tick()
        if action == "list":
            return self._list()
        if action == "raise":
            return self._raise(request.get("name"))
        if action in ("clear", "dismiss"):
            return self._clear(request.get("name"))
        if action == "preload":
            return self._preload(forget=bool(request.get("forget")))
        return super().handle(action, request)

    def _top(self) -> _ActiveAlert | None:
        return max(self._active.values(), key=lambda a: (a.alert.priority, a.order), default=None)

    def _update_overlay(self) -> None:
        top = self._top()
        if top is None:
            self._ctx.clear()
            return
        self._ctx.show(top.alert.color, top.alert.keys)

    def _raise(self, name: object) -> dict[str, Any]:
        alert = load_alert(self._ctx.config_dir, name)
        current = self._active.get(alert.name)
        if current is None:
            self._raised += 1
        # A renewed alert keeps its place, so two busy sensors do not make the keys flip
        order = current.order if current else self._raised
        expires_at = None if alert.ttl_sec is None else self._clock() + alert.ttl_sec
        self._active[alert.name] = _ActiveAlert(alert, order, expires_at)
        self._update_overlay()
        top = self._top()
        showing = top is not None and top.alert.name == alert.name
        return {"ok": True, "name": alert.name, "showing": showing, "ttl_sec": alert.ttl_sec}

    def _clear(self, name: object) -> dict[str, Any]:
        """End one alert, or all of them without a name."""
        names = list(self._active) if name is None else [check_name(name)]
        cleared = [n for n in names if n in self._active]
        self._end(cleared)
        return {"ok": True, "cleared": cleared}

    def _end(self, names: list[str]) -> None:
        if not names:
            return
        for name in names:
            del self._active[name]
        self._update_overlay()

    def _list(self) -> dict[str, Any]:
        alerts, errors = load_all_alerts(self._ctx.config_dir)
        now, top = self._clock(), self._top()
        active = [
            {
                "name": name,
                "priority": entry.alert.priority,
                "showing": entry is top,
                "expires_in_sec": (
                    None if entry.expires_at is None else round(entry.expires_at - now, 1)
                ),
            }
            for name, entry in self._active.items()
        ]
        return {
            "ok": True,
            "directory": str(self._ctx.config_dir),
            "alerts": [{"name": a.name, "priority": a.priority} for a in alerts],
            "active": active,
            "errors": errors,
        }

    def _preload(self, forget: bool) -> dict[str, Any]:
        alerts, errors = load_all_alerts(self._ctx.config_dir)
        for error in errors.values():
            self._ctx.log.warning("Skipping alert file %s", error)
        if forget:
            self._ctx.forget_gallery()
        icons = {key.digest: key for alert in alerts for key in alert.keys.values()}
        self._ctx.preload(list(icons.values()))
        return {"ok": True, "icons": len(icons), "errors": errors}

    @classmethod
    def add_cli(cls, sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
        p_alert = sub.add_parser("alert", help="List, raise, and clear keyboard alerts")
        actions = p_alert.add_subparsers(dest="action", required=True)
        actions.add_parser("list", help="Show alert files, active alerts, and file errors")
        p_raise = actions.add_parser("raise", help="Show an alert, or renew its time limit")
        p_raise.add_argument("name")
        p_clear = actions.add_parser("clear", help="End one alert, or all without a name")
        p_clear.add_argument("name", nargs="?")
        p_preload = actions.add_parser("preload", help="Store alert icons on the keyboard")
        p_preload.add_argument(
            "--forget",
            action="store_true",
            help="First forget which icons are stored, use if a key shows the wrong picture",
        )
        p_alert.set_defaults(plugin_request=_cli_request)


def _cli_request(args: argparse.Namespace) -> dict[str, Any]:
    request = {"plugin": "alerts", "action": args.action}
    given = {k: v for k, v in vars(args).items() if k in ("name", "forget") and v is not None}
    return {**request, **given}
