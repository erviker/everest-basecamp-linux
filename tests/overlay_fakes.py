"""Fake clock and keyboard for overlay and plugin tests."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from everest_basecamp.daemon.overlay import (
    ARMING_SEC,
    DISPLAY_KEYS,
    SWITCH_DELAY_SEC,
    KeyAction,
    Overlay,
    OverlayKey,
    OverlayRequest,
)
from everest_basecamp.protocol.lighting import LightingSpec

YELLOW = (255, 200, 0)
RED = (255, 0, 0)
NORMAL = KeyAction("command", "normal")


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class FakeKeyboard:
    """Remembers pictures and lighting the way the firmware is documented to."""

    def __init__(self) -> None:
        self.slots = [0, 0, 0, 0]
        self.gallery: dict[int, bytes] = {}
        self.lighting: Any = "stored"
        self.calls: list[str] = []
        self.switches: list[tuple[int, int]] = []
        self.uploads: list[int] = []
        self.failures: dict[str, Exception] = {}
        self.on_upload: Callable[[], None] = lambda: None
        self.on_set_slots: Callable[[], None] = lambda: None

    def _called(self, name: str) -> None:
        self.calls.append(name)
        if name in self.failures:
            raise self.failures[name]

    def get_fw_info(self) -> SimpleNamespace:
        self._called("get_fw_info")
        return SimpleNamespace(effect_menu_index=4)

    def get_display_key_pic_slots(self) -> tuple[int, ...]:
        self._called("get_slots")
        return tuple(self.slots)

    def set_display_key_pic_slots(self, *slots: int) -> None:
        self._called("set_slots")
        self.on_set_slots()
        self.slots = list(slots)

    def upload_gallery_image(self, index: int, payload: bytes) -> None:
        self.gallery.pop(index, None)
        self._called("upload")
        self.on_upload()
        self.gallery[index] = payload
        self.uploads.append(index)

    def upload_display_key_image(self, *_args: Any, **_kwargs: Any) -> None:
        self._called("upload_profile_image")

    def apply_lighting(
        self, spec: LightingSpec, profile: int | None = None, save_flash: bool = False
    ) -> None:
        self._called("save_lighting" if save_flash else "lighting")
        if profile is not None:
            self.switch_profile(profile, spec.effect.slot)
        self.lighting = spec.color1

    def apply_custom_colors(
        self,
        colors: dict[int, Any],
        brightness: int = 100,
        profile: int | None = None,
        save_flash: bool = False,
    ) -> None:
        del brightness, profile, save_flash
        self._called("custom")
        self.lighting = colors

    def switch_profile(self, profile: int, slot: int = 0) -> None:
        self._called("switch_profile")
        self.switches.append((profile, slot))
        self.lighting = "stored"


def icon(name: str, action: KeyAction | None = None) -> OverlayKey:
    return OverlayKey(name.encode(), action or KeyAction("command", name))


def request(*names: str, color: tuple[int, int, int] = YELLOW) -> OverlayRequest:
    """Build a request with one icon per name on D1 and up."""
    return OverlayRequest("test", color, {i: icon(n) for i, n in enumerate(names, start=1)})


class Rig:
    """An overlay driven step by step, without a thread."""

    def __init__(self, state: Path, keyboard: FakeKeyboard | None = None) -> None:
        self.state = state
        self.keyboard = keyboard or FakeKeyboard()
        self.clock = FakeClock()
        self.profile = 1
        self.overlay = Overlay(
            lambda call: call(self.keyboard),  # type: ignore[arg-type]
            lambda: self.profile,
            state,
            clock=self.clock,
            sleep=lambda _sec: None,
        )
        self.keyboard.on_set_slots = self.assert_actions_match_pictures
        self.overlay.keyboard_connected()

    def settle(self) -> None:
        """Run until only periodic checks are left, but let no time pass."""
        for _ in range(100):
            delay = self.overlay.step()
            self.assert_actions_match_pictures()
            if delay is None or delay >= 1.0:
                return
        raise AssertionError("the overlay never settles")

    def finish(self) -> None:
        """Run until idle, including the wait before a profile switch."""
        self.settle()
        self.clock.now += SWITCH_DELAY_SEC
        self.settle()

    def arm(self) -> None:
        self.clock.now += ARMING_SEC

    def lighting(self, color: str, **extra: Any) -> dict[str, Any]:
        req = {"cmd": "apply_lighting", "effect": "static", "color1": color, **extra}
        return self.overlay.handle_lighting(self.keyboard, req)  # type: ignore[arg-type]

    def actions(self) -> list[str | None]:
        found = [self.overlay.action_for(k, NORMAL) for k in DISPLAY_KEYS]
        return [action.action_value if action else None for action in found]

    def pictures(self) -> list[str]:
        gallery = self.keyboard.gallery
        return [gallery[s - 1].decode() if s else "normal" for s in self.keyboard.slots]

    def assert_actions_match_pictures(self) -> None:
        for action, picture in zip(self.actions(), self.pictures()):
            assert action in (None, picture)
