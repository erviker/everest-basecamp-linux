"""What a plugin implements, and the only parts of the daemon it may use."""

from __future__ import annotations

import argparse
import logging
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..protocol.constants import DISPLAY_KEY_SIZE
from ..protocol.lighting import RGB

if TYPE_CHECKING:
    from ..daemon.overlay import Overlay, OverlayKey

ICON_BYTES = DISPLAY_KEY_SIZE[0] * DISPLAY_KEY_SIZE[1] * 2


class PluginContext:
    """Given to a plugin when it starts. No call here waits for the keyboard."""

    def __init__(self, name: str, config_dir: Path, overlay: Overlay) -> None:
        self.name = name
        self.config_dir = config_dir  # may not exist yet
        self.log = logging.getLogger(f"everest_basecamp.plugins.{name}")
        self._overlay = overlay

    def show(self, color: RGB, keys: Mapping[int, OverlayKey]) -> None:
        """Show a colour and up to four display keys. The newest call of any plugin wins."""
        from ..daemon.overlay import DISPLAY_KEYS, OverlayRequest

        if not set(keys) <= set(DISPLAY_KEYS):
            raise ValueError("Display keys must be 1..4")
        if any(len(key.payload) != ICON_BYTES for key in keys.values()):
            raise ValueError(f"Icons must be {ICON_BYTES} bytes of RGB565")
        owned = {
            index: replace(key, action=replace(key.action, plugin=self.name))
            for index, key in keys.items()
        }
        self._overlay.show(OverlayRequest(self.name, color, owned))

    def clear(self) -> None:
        """Go back to normal if this plugin is the one showing."""
        self._overlay.clear(self.name)

    def preload(self, keys: Sequence[OverlayKey]) -> None:
        """Store icons on the keyboard ahead of time, most used first."""
        self._overlay.preload(keys)

    def forget_gallery(self) -> None:
        """Forget which icons are on the keyboard, so they are uploaded again."""
        self._overlay.forget_gallery()


class Plugin:
    """Base class for plugins. The host never calls two methods at the same time."""

    def start(self, ctx: PluginContext) -> None:
        """Called once after the plugin is enabled or the daemon starts."""

    def stop(self) -> None:
        """Called once before the plugin goes away. Its overlay is cleared afterwards."""

    def tick(self) -> None:
        """Called about once a second."""

    def handle(self, action: str, request: dict[str, Any]) -> dict[str, Any]:
        """Answer an IPC request, or "dismiss" when a key with that action is pressed."""
        del request
        raise ValueError(f"Unknown action: {action!r}")

    @classmethod
    def add_cli(cls, sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
        """Add commands that set ``plugin_request`` to a function from args to an IPC request."""
