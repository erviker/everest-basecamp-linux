"""Finds, starts, and calls plugins. A failing plugin never reaches the daemon."""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Callable
from importlib import import_module
from importlib.metadata import entry_points
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .base import Plugin, PluginContext

if TYPE_CHECKING:
    from ..daemon.overlay import Overlay

log = logging.getLogger(__name__)

ENTRY_POINT_GROUP = "everest_basecamp.plugins"
TICK_SEC = 1.0
# Registered here so they also work from a source checkout without package metadata
BUILTIN_PLUGINS = {"alerts": "everest_basecamp.plugins.alerts:AlertsPlugin"}
_SAFE_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")

PluginLoader = Callable[[], type[Plugin]]


def _builtin_loader(target: str) -> PluginLoader:
    module, _, attribute = target.partition(":")
    return lambda: getattr(import_module(module), attribute)


def available_plugins() -> dict[str, PluginLoader]:
    """Return every installed plugin by name, without importing any of them."""
    found: dict[str, PluginLoader] = {}
    for entry in entry_points(group=ENTRY_POINT_GROUP):
        if _SAFE_NAME.fullmatch(entry.name):
            found[entry.name] = entry.load
    found.update({name: _builtin_loader(target) for name, target in BUILTIN_PLUGINS.items()})
    return found


class _RunningPlugin:
    def __init__(self, plugin: Plugin, ctx: PluginContext) -> None:
        self.plugin = plugin
        self.ctx = ctx
        self.lock = threading.Lock()
        self.stopped = False


class PluginHost:
    """Runs the enabled plugins. ``enabled`` is asked again at every sync."""

    def __init__(
        self, overlay: Overlay, enabled: Callable[[], list[str]], config_dir: Path
    ) -> None:
        self._overlay = overlay
        self._enabled = enabled
        self._config_dir = config_dir
        self._sync_lock = threading.Lock()
        self._running: dict[str, _RunningPlugin] = {}
        self._errors: dict[str, str] = {}
        self._wake = threading.Event()
        self._sync_requested = False
        self._stopping = False
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._sync_requested = True
        self._wake.set()
        self._thread = threading.Thread(target=self._run, name="plugins", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stopping = True
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        for name in list(self._running):
            self._stop_plugin(name)

    def request_sync(self) -> None:
        """Start and stop plugins to match the config, soon and on another thread."""
        self._sync_requested = True
        self._wake.set()

    def _run(self) -> None:
        while not self._stopping:
            self._wake.wait(timeout=TICK_SEC if self._running else None)
            self._wake.clear()
            if self._stopping:
                return
            if self._sync_requested:
                self._sync_requested = False
                try:
                    self.sync()
                except Exception:
                    log.exception("Could not read which plugins are enabled")
            self.tick()

    def sync(self) -> None:
        with self._sync_lock:
            if self._stopping:
                return
            wanted = self._enabled()
            for name in [name for name in self._running if name not in wanted]:
                self._stop_plugin(name)
            self._errors = {n: e for n, e in self._errors.items() if n in wanted}
            for name in wanted:
                if name not in self._running:
                    self._start_plugin(name)

    def _start_plugin(self, name: str) -> None:
        loader = available_plugins().get(name)
        if loader is None:
            self._errors[name] = "not installed"
            log.warning("Plugin %s is enabled but not installed", name)
            return
        ctx = PluginContext(name, self._config_dir / name, self._overlay)
        try:
            plugin = loader()()
            plugin.start(ctx)
        except (Exception, SystemExit) as exc:
            self._errors[name] = f"failed to start: {exc}"
            log.exception("Plugin %s failed to start", name)
            ctx.clear()
            return
        self._errors.pop(name, None)
        self._running[name] = _RunningPlugin(plugin, ctx)
        self._wake.set()  # the tick thread sleeps without a timeout while nothing runs
        log.info("Plugin %s started", name)

    def _stop_plugin(self, name: str) -> None:
        running = self._running.pop(name, None)
        if running is None:
            return
        with running.lock:
            running.stopped = True
            try:
                running.plugin.stop()
            except (Exception, SystemExit):
                log.exception("Plugin %s failed to stop cleanly", name)
        running.ctx.clear()

    def tick(self) -> None:
        for name, running in list(self._running.items()):
            with running.lock:
                if running.stopped:
                    continue
                try:
                    running.plugin.tick()
                    continue
                except (Exception, SystemExit) as exc:
                    self._errors[name] = f"stopped after an error: {exc}"
                    log.exception("Plugin %s failed and is stopped", name)
            self._stop_plugin(name)

    def handle(self, req: dict[str, Any]) -> dict[str, Any]:
        """Answer ``{"cmd": "plugin"}``. Without a plugin name the host itself answers."""
        name, action = str(req.get("plugin", "")), str(req.get("action", ""))
        if not name:
            return self._handle_host_action(action)
        running = self._running.get(name)
        if running is None:
            reason = self._errors.get(name, "not enabled")
            return {"ok": False, "error": f"Plugin {name!r} is not running: {reason}"}
        with running.lock:
            if running.stopped:
                return {"ok": False, "error": f"Plugin {name!r} was just stopped"}
            try:
                return running.plugin.handle(action, req)
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}
            except (Exception, SystemExit) as exc:
                log.exception("Plugin %s failed to handle %s", name, action)
                return {"ok": False, "error": f"Plugin {name!r} failed: {exc}"}

    def _handle_host_action(self, action: str) -> dict[str, Any]:
        if action == "reload":
            self.sync()
        elif action != "status":
            return {"ok": False, "error": f"Unknown plugin action: {action!r}"}
        return {"ok": True, "running": sorted(self._running), "errors": dict(self._errors)}
