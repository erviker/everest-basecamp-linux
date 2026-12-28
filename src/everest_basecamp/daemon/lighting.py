"""Lighting requests, and which one the keyboard is known to show right now."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from ..protocol.device import EverestDevice
from ..protocol.lighting import Effect, LightingSpec, parse_hex_color
from .state_files import read_state, write_state

log = logging.getLogger(__name__)

LIGHTING_COMMANDS = frozenset({"apply_lighting", "apply_custom"})
BOOT_ID_PATH = Path("/proc/sys/kernel/random/boot_id")

LightingCall = Callable[[EverestDevice], None]


def lighting_call(req: dict[str, Any]) -> LightingCall:
    """Validate a lighting request and return the device call that carries it out."""
    profile = int(req["profile"]) if req.get("profile") else None
    save_flash = bool(req.get("save_flash", False))
    if req["cmd"] == "apply_custom":
        colors = {int(k): parse_hex_color(str(v)) for k, v in req.get("colors", {}).items()}
        brightness = int(req.get("brightness", 100))
        return lambda dev: dev.apply_custom_colors(
            colors, brightness=brightness, profile=profile, save_flash=save_flash
        )
    spec = LightingSpec(
        effect=Effect.from_name(str(req["effect"])),
        brightness=int(req.get("brightness", 80)),
        speed=int(req.get("speed", 50)),
        color_mode=str(req.get("color_mode", "single")),
        color1=parse_hex_color(str(req.get("color1", "#00aaff"))),
        color2=parse_hex_color(str(req.get("color2", "#ff4000"))),
        direction=str(req.get("direction", "right")),
    )
    return lambda dev: dev.apply_lighting(spec, profile=profile, save_flash=save_flash)


def read_boot_id() -> str:
    try:
        return BOOT_ID_PATH.read_text(encoding="ascii").strip()
    except OSError:
        return ""


@dataclass
class _KnownLighting:
    request: dict[str, Any]  # never holds profile or save_flash
    profile: int
    saved: bool  # also in keyboard flash
    pending: bool  # accepted, but not sent to the keyboard yet
    boot_id: str

    @property
    def survives_power_loss(self) -> bool:
        return self.saved or self.pending


class LightingMemory:
    """Last lighting request handled, for as long as nothing else can have changed it.

    Every method except ``flush`` only touches memory, so the HID reader thread
    may call them.
    """

    def __init__(self, path: Path, boot_id: str | None = None) -> None:
        self._path = path
        self._boot_id = read_boot_id() if boot_id is None else boot_id
        self._lock = threading.Lock()
        self._unsaved_change = False
        self._known = self._load()

    def _load(self) -> _KnownLighting | None:
        stored = read_state(self._path)
        if not stored:
            return None
        try:
            known = _KnownLighting(**stored)
            lighting_call(known.request)
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            log.warning("Ignoring damaged lighting state %s: %s", self._path, exc)
            return None
        # A reboot normally cuts power to the keyboard, which then loads its flash
        if known.boot_id != self._boot_id and not known.survives_power_loss:
            return None
        return known

    def remember(self, req: dict[str, Any], profile: int, pending: bool = False) -> None:
        request = {k: v for k, v in req.items() if k not in ("profile", "save_flash")}
        saved = bool(req.get("save_flash", False))
        self._set(_KnownLighting(request, profile, saved, pending, self._boot_id))

    def forget(self) -> None:
        if self._known is not None:
            self._set(None)

    def keyboard_reconnected(self) -> None:
        known = self._known
        if known is not None and not known.survives_power_loss:
            self._set(None)

    def mark_applied(self) -> None:
        with self._lock:
            if self._known is not None and self._known.pending:
                self._known.pending = False
                self._unsaved_change = True

    def known_for(self, profile: int) -> dict[str, Any] | None:
        known = self._known
        if known is None or known.profile != profile:
            return None
        return known.request

    def _set(self, known: _KnownLighting | None) -> None:
        with self._lock:
            self._known = known
            self._unsaved_change = True

    def flush(self) -> None:
        """Write a changed state to disk."""
        with self._lock:
            if not self._unsaved_change:
                return
            data = asdict(self._known) if self._known else None
            self._unsaved_change = False
        try:
            if data is None:
                self._path.unlink(missing_ok=True)
                return
            write_state(self._path, data)
        except OSError as exc:
            log.warning("Could not save lighting state: %s", exc)
