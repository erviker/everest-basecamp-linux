"""Temporary keyboard state on top of normal: one colour and up to four display keys.

Nothing here writes keyboard flash except icon uploads, and one SwitchProfile when an
overlay ends and the lighting before it is unknown.

Lock order is the daemon's device lock first, then ``_cond``. ``_cond`` is never held
during device calls or file access, so the HID reader thread can always take it.
"""

from __future__ import annotations

import hashlib
import logging
import math
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any

from ..protocol.device import EverestDevice
from ..protocol.lighting import RGB, Effect, LightingSpec
from ..transport.base import TransportError
from .actions import ActionBinding
from .gallery import GalleryCache
from .lighting import LightingMemory, lighting_call
from .state_files import read_state, write_state

log = logging.getLogger(__name__)

DISPLAY_KEYS = (1, 2, 3, 4)
ARMING_SEC = 0.7
UPLOAD_SETTLE_SEC = 0.35
# Pauses between uploads let waiting IPC requests reach the keyboard
UPLOAD_GAP_SEC = 0.05
PRELOAD_GAP_SEC = 1.0
VERIFY_SEC = 2.0
RETRY_SEC = 2.0
# SwitchProfile erases flash, so wait to see if a new overlay follows first
SWITCH_DELAY_SEC = 1.5
STOP_TIMEOUT_SEC = 10.0

DeviceRunner = Callable[[Callable[[EverestDevice], None]], None]


@dataclass(frozen=True)
class KeyAction:
    """What a display key does. ``plugin`` receives the action type "dismiss"."""

    action_type: str = "none"
    action_value: str = ""
    plugin: str = ""


@dataclass(frozen=True)
class OverlayKey:
    """A 72x72 RGB565 LE picture and the action that belongs to it."""

    payload: bytes = field(repr=False)
    action: KeyAction = KeyAction()

    @cached_property
    def digest(self) -> str:
        return hashlib.sha256(self.payload).hexdigest()


@dataclass(frozen=True)
class OverlayRequest:
    owner: str
    color: RGB
    keys: Mapping[int, OverlayKey]  # display key 1..4, missing keys stay normal


@dataclass(frozen=True)
class _KeyFace:
    """Picture slot shown on a key. ``override`` is None for the normal key."""

    slot: int
    override: OverlayKey | None = None


def _valid_slots(raw: Any) -> list[int]:
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return [0, 0, 0, 0]
    return [s if isinstance(s, int) and 0 <= s <= 30 else 0 for s in raw]


class Overlay:
    """Shows the newest request and brings the normal keyboard state back afterwards.

    ``engaged`` means the keyboard may differ from its normal state. It, the normal
    slots, and the pending saves only change while the device lock is held.
    """

    def __init__(
        self,
        run_on_device: DeviceRunner,
        active_profile: Callable[[], int],
        state_path: Path,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._run_on_device = run_on_device
        self._active_profile = active_profile
        self._state_file = state_path / "overlay.json"
        self._clock = clock
        self._sleep = sleep
        self._cache = GalleryCache(state_path / "gallery.json", now=time.time)
        self._lighting = LightingMemory(state_path / "lighting.json")
        self._cond = threading.Condition()
        self._thread: threading.Thread | None = None
        self._wake = False
        self._stopping = False

        self._request: OverlayRequest | None = None
        self._epoch = 0  # changes when the request or the keyboard state changes
        self._dirty = False
        self._count_uses = False
        self._forget_gallery = False
        self._preload: list[OverlayKey] = []
        self._failed: set[str] = set()
        self._seen_keyboard = False

        self._engaged = False
        self._normal_slots: list[int] | None = None  # None until the keys are touched
        self._effect_slot: int | None = None
        self._pending_saves: list[dict[str, Any]] = []
        self._lighting_replaced = False
        self._switch_after = 0.0
        self._color: RGB | None = None
        self._faces: dict[int, _KeyFace | None] = dict.fromkeys(DISPLAY_KEYS)
        self._armed_at: dict[int, float] = dict.fromkeys(DISPLAY_KEYS, 0.0)
        self._load_interrupted_state()

    # Requests from plugins. None of these wait for the keyboard.

    def show(self, request: OverlayRequest) -> None:
        with self._cond:
            if self._stopping or request == self._request:
                return
            self._request = request
            self._count_uses = True
            self._failed = set()
            self._mark_changed()

    def clear(self, owner: str) -> None:
        """End the overlay if ``owner`` is the one showing it."""
        with self._cond:
            if self._request is None or self._request.owner != owner:
                return
            self._request = None
            self._switch_after = self._clock() + SWITCH_DELAY_SEC
            self._mark_changed()

    def preload(self, keys: Sequence[OverlayKey]) -> None:
        """Upload these icons to unused gallery slots while nothing is showing."""
        with self._cond:
            self._preload = list(keys)
            self._failed = set()
            self._notify()

    def forget_gallery(self) -> None:
        """Forget what is in the gallery, so every icon is uploaded again when needed."""
        with self._cond:
            self._forget_gallery = True
            self._notify()

    # Called from the HID reader thread

    def action_for(self, key_index: int, normal: ActionBinding | None) -> ActionBinding | None:
        """Return the action matching the picture on a pressed key, if it is armed."""
        with self._cond:
            if self._clock() < self._armed_at[key_index]:
                return None
            face = self._faces[key_index] if self._engaged else None
        if face is None or face.override is None:
            return normal
        return face.override.action

    def lighting_changed_on_keyboard(self) -> None:
        self._lighting.forget()
        with self._cond:
            self._notify()

    def profile_changed(self, effect_slot: int | None = None) -> None:
        """React to a switch to another profile. An unknown ``effect_slot`` is read back."""
        self._lighting.forget()
        with self._cond:
            if self._engaged:
                self._effect_slot = effect_slot
            self._invalidate()
            self._notify()

    def profile_reloaded(self) -> None:
        """React to the keyboard loading the profile that was already active."""
        self._lighting.forget()
        with self._cond:
            self._invalidate()
            self._notify()

    # Called with the device lock held

    def keyboard_connected(self) -> None:
        """Run before events from the new connection are delivered."""
        if self._seen_keyboard:
            self._lighting.keyboard_reconnected()
        self._seen_keyboard = True
        with self._cond:
            self._failed = set()
            self._invalidate()

    def handle_lighting(self, dev: EverestDevice, req: dict[str, Any]) -> dict[str, Any]:
        """Carry out a lighting request, or keep it until the overlay has ended."""
        call = lighting_call(req)
        active = self._active_profile()
        profile = int(req.get("profile") or active)
        if not self._engaged:
            self._lighting.forget()
            call(dev)
            self._lighting.remember(req, profile)
            with self._cond:
                self._notify()
            return {"ok": True}
        if profile != active:
            raise ValueError(f"An alert is showing. Switch to profile {profile} first")
        if req.get("save_flash") and {**req, "profile": profile} not in self._pending_saves:
            self._pending_saves.append({**req, "profile": profile})
        self._lighting.remember(req, profile, pending=True)
        self._lighting_replaced = True
        self._save_state()
        with self._cond:
            self._notify()
        return {"ok": True, "deferred": True}

    def require_idle(self) -> None:
        if self._engaged:
            raise ValueError("An alert is showing, so display key slots are locked")

    def profile_image_uploaded(self, key_index: int) -> bool:
        """Make the profile image the normal picture. False if the caller should do it."""
        if not self._engaged or self._normal_slots is None:
            return False
        self._normal_slots[key_index - 1] = 0
        self._save_state()
        with self._cond:
            self._dirty = True
            self._notify()
        return True

    # Worker thread

    def start(self) -> None:
        self._thread = threading.Thread(target=self._work, name="overlay", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Bring the normal state back if the keyboard answers, then end the worker."""
        with self._cond:
            self._stopping = True
            self._request = None
            self._preload = []
            self._mark_changed()
        if self._thread is not None:
            self._thread.join(timeout=STOP_TIMEOUT_SEC)

    def _work(self) -> None:
        last_error = ""
        while True:
            with self._cond:
                self._wake = False
                stopping = self._stopping
            failed = False
            delay: float | None = RETRY_SEC
            try:
                delay = self.step()
            except TransportError as exc:
                failed = True
                log.debug("Overlay is waiting for the keyboard: %s", exc)
            except Exception as exc:
                failed = True
                expected = isinstance(exc, (RuntimeError, OSError))
                level = logging.DEBUG if str(exc) == last_error else logging.WARNING
                log.log(level, "Overlay update failed: %s", exc, exc_info=not expected)
                last_error = str(exc)
            if stopping and (failed or delay is None):
                return
            with self._cond:
                self._cond.wait_for(lambda: self._wake, timeout=delay)

    def step(self) -> float | None:
        """Do one piece of work. Return the pause before the next, or None when idle."""
        self._lighting.flush()
        with self._cond:
            epoch, request, dirty = self._epoch, self._request, self._dirty
            forget_gallery, self._forget_gallery = self._forget_gallery, False
            count_uses, self._count_uses = self._count_uses, False
        if forget_gallery:
            self._cache.forget_all()
        if count_uses and request is not None:
            self._cache.note_use({key.digest for key in request.keys.values()})
        if dirty and request is None:
            return self._restore(epoch)
        if dirty and request is not None:
            self._present(epoch, request)
            return 0.0
        if request is None:
            return self._preload_next(epoch)
        if self._upload_next(epoch, request):
            return UPLOAD_GAP_SEC
        self._verify(epoch)
        return VERIFY_SEC

    def _present(self, epoch: int, request: OverlayRequest) -> None:
        def run(dev: EverestDevice) -> None:
            if not self._is_current(epoch):
                return
            if self._effect_slot is None:
                self._effect_slot = self._read_effect_slot(dev)
            self._save_state()
            with self._cond:
                self._engaged = True
            self._show_color(dev, epoch, request.color)
            if self._normal_slots is None:
                self._capture_normal_keys(dev)
            faces = {k: self._ready_face(k, request.keys.get(k)) for k in DISPLAY_KEYS}
            self._show_faces(dev, epoch, faces)
            self._finish_update(epoch)

        self._run_on_device(run)

    def _show_color(self, dev: EverestDevice, epoch: int, color: RGB) -> None:
        if self._color == color:
            return
        self._lighting_replaced = True
        dev.apply_lighting(LightingSpec(effect=Effect.STATIC, brightness=100, color1=color))
        with self._cond:
            if epoch == self._epoch:
                self._color = color

    def _capture_normal_keys(self, dev: EverestDevice) -> None:
        slots = _valid_slots(dev.get_display_key_pic_slots())
        self._normal_slots = slots
        self._save_state()
        with self._cond:
            self._faces = {k: _KeyFace(slots[k - 1]) for k in DISPLAY_KEYS}

    def _normal_face(self, key_index: int) -> _KeyFace:
        return _KeyFace(self._normal_slots[key_index - 1] if self._normal_slots else 0)

    def _ready_face(self, key_index: int, key: OverlayKey | None) -> _KeyFace:
        """Return the overlay picture if it is in the gallery, else the normal key."""
        index = self._cache.slot_of(key.digest) if key is not None else None
        if index is None:
            return self._normal_face(key_index)
        return _KeyFace(index + 1, key)

    def _show_faces(self, dev: EverestDevice, epoch: int, faces: dict[int, _KeyFace]) -> None:
        """Switch pictures. Changed keys do nothing until the switch is known to be done."""
        with self._cond:
            if epoch != self._epoch:
                return
            changed = [k for k in DISPLAY_KEYS if self._faces[k] != faces[k]]
            for k in changed:
                self._faces[k] = None
                self._armed_at[k] = math.inf
        if not changed:
            return
        dev.set_display_key_pic_slots(*(faces[k].slot for k in DISPLAY_KEYS))
        with self._cond:
            if epoch != self._epoch:
                return
            for k in changed:
                self._faces[k] = faces[k]
                self._armed_at[k] = self._clock() + ARMING_SEC

    def _upload_next(self, epoch: int, request: OverlayRequest) -> bool:
        """Upload one missing icon. The next step shows it."""
        key = self._first_missing([request.keys[k] for k in sorted(request.keys)])
        if key is None:
            return False
        wanted = {self._cache.slot_of(k.digest) for k in request.keys.values()}

        def run(dev: EverestDevice) -> None:
            if not self._is_current(epoch):
                return
            protected = self._slots_in_use(dev) | {s for s in wanted if s is not None}
            slot = self._cache.claim_slot(protected)
            if slot is None:
                raise RuntimeError("no gallery slot can be replaced")
            self._store(dev, slot, key)

        if self._try_upload(run, key):
            with self._cond:
                self._dirty = True
        return True

    def _preload_next(self, epoch: int) -> float | None:
        with self._cond:
            preload = list(self._preload)
        preload.sort(key=lambda key: -self._cache.uses(key.digest))
        key = self._first_missing(preload)
        if key is None:
            return None

        def run(dev: EverestDevice) -> None:
            if not self._is_current(epoch):
                return
            slot = self._cache.free_slot(self._slots_in_use(dev))
            if slot is not None:
                self._store(dev, slot, key)
                return
            with self._cond:
                self._preload = []

        self._try_upload(run, key)
        return PRELOAD_GAP_SEC

    def _first_missing(self, keys: Sequence[OverlayKey]) -> OverlayKey | None:
        missing = (
            key
            for key in keys
            if self._cache.slot_of(key.digest) is None and key.digest not in self._failed
        )
        return next(missing, None)

    def _slots_in_use(self, dev: EverestDevice) -> set[int]:
        """Gallery indexes on the keys now, or on the normal keys behind the overlay."""
        slots = [*dev.get_display_key_pic_slots(), *(self._normal_slots or [])]
        return {slot - 1 for slot in slots if slot > 0}

    def _store(self, dev: EverestDevice, slot: int, key: OverlayKey) -> None:
        dev.upload_gallery_image(slot, key.payload)
        self._cache.record(key.digest, slot)
        self._sleep(UPLOAD_SETTLE_SEC)

    def _try_upload(self, run: Callable[[EverestDevice], None], key: OverlayKey) -> bool:
        try:
            self._run_on_device(run)
            return True
        except TransportError:
            raise
        except (RuntimeError, OSError, ValueError) as exc:
            log.warning("Icon upload failed, the key stays normal: %s", exc)
            self._failed.add(key.digest)
            return False

    def _verify(self, epoch: int) -> None:
        """Start over if the keyboard no longer shows the expected pictures."""

        def run(dev: EverestDevice) -> None:
            shown = list(dev.get_display_key_pic_slots())
            with self._cond:
                expected = [face.slot if face else None for face in self._faces.values()]
                if epoch != self._epoch or shown == expected:
                    return
                log.info("Display keys show slots %s instead of %s", shown, expected)
                self._invalidate()

        self._run_on_device(run)

    def _restore(self, epoch: int) -> float:
        """Return to normal. The result is how long to wait before trying to finish."""
        delay = 0.0

        def run(dev: EverestDevice) -> None:
            nonlocal delay
            if not self._is_current(epoch):
                return
            key_error: Exception | None = None
            try:
                if self._normal_slots is not None:
                    self._show_faces(dev, epoch, {k: self._normal_face(k) for k in DISPLAY_KEYS})
            except TransportError:
                raise
            except (RuntimeError, OSError) as exc:
                key_error = exc  # a detached numpad must not keep the lighting from returning
            delay = self._restore_lighting(dev, epoch)
            if key_error is not None:
                raise key_error
            if delay > 0 or not self._is_current(epoch):
                return
            with self._cond:
                self._engaged = False
            self._normal_slots = None
            self._effect_slot = None
            self._state_file.unlink(missing_ok=True)
            self._finish_update(epoch)

        if not self._engaged:
            self._finish_update(epoch)
            return delay
        self._run_on_device(run)
        return delay

    def _restore_lighting(self, dev: EverestDevice, epoch: int) -> float:
        profile = self._active_profile()
        self._run_pending_saves(dev, profile)
        if not self._lighting_replaced:
            return 0.0
        known = self._lighting.known_for(profile)
        if known is not None:
            self._color = None
            lighting_call(known)(dev)
            self._lighting.mark_applied()
            self._lighting_replaced = False
            return 0.0

        with self._cond:
            remaining = 0.0 if self._stopping else self._switch_after - self._clock()
            if remaining > 0 or epoch != self._epoch:
                return max(remaining, 0.0)
        log.info("Lighting before the alert is unknown, reloading profile %d", profile)
        self._color = None
        try:
            dev.switch_profile(profile, self._effect_slot or 0)
        except TransportError:
            raise
        except (RuntimeError, OSError) as exc:
            log.warning("Could not reload profile %d: %s", profile, exc)
        self._lighting_replaced = False
        return 0.0

    def _run_pending_saves(self, dev: EverestDevice, active: int) -> None:
        """Carry out lighting saves that were asked for while the overlay was showing."""
        while self._pending_saves:
            req = dict(self._pending_saves[0])
            if req["profile"] == active:
                del req["profile"]  # saving to the active profile needs no profile switch
            self._color = None
            self._lighting_replaced = True
            try:
                lighting_call(req)(dev)
            except TransportError:
                raise
            except Exception as exc:
                log.warning("Could not save lighting requested during an alert: %s", exc)
            self._pending_saves.pop(0)
            self._save_state()

    # Shared helpers

    def _is_current(self, epoch: int) -> bool:
        with self._cond:
            return epoch == self._epoch

    def _finish_update(self, epoch: int) -> None:
        with self._cond:
            if epoch == self._epoch:
                self._dirty = False

    def _notify(self) -> None:
        """Wake the worker. Call with ``_cond`` held."""
        self._wake = True
        self._cond.notify_all()

    def _mark_changed(self) -> None:
        """Make the worker drop what it is doing. Call with ``_cond`` held."""
        self._epoch += 1
        self._dirty = True
        self._notify()

    def _invalidate(self) -> None:
        """Treat everything shown as unknown. Call with ``_cond`` held."""
        if not self._engaged:
            return
        self._color = None
        for k in DISPLAY_KEYS if self._normal_slots is not None else ():
            self._faces[k] = None
            self._armed_at[k] = math.inf
        self._mark_changed()

    def _read_effect_slot(self, dev: EverestDevice) -> int:
        slot = dev.get_fw_info().effect_menu_index
        return slot if 0 <= slot <= 8 else 0

    def _save_state(self) -> None:
        state = {
            "slots": self._normal_slots,
            "effect_slot": self._effect_slot,
            "pending_saves": self._pending_saves,
        }
        try:
            write_state(self._state_file, state)
        except OSError as exc:
            log.warning("Could not save overlay state: %s", exc)

    def _load_interrupted_state(self) -> None:
        """Prepare to restore a keyboard left in an overlay by an earlier daemon."""
        if not self._state_file.exists():
            return
        state = read_state(self._state_file)
        effect_slot = state.get("effect_slot")
        self._effect_slot = effect_slot if effect_slot in range(9) else None
        saves = state.get("pending_saves")
        if isinstance(saves, list):
            self._pending_saves = [s for s in saves if isinstance(s, dict) and "profile" in s]
        if state.get("slots", ()) is not None:
            self._normal_slots = _valid_slots(state.get("slots"))
            self._armed_at = dict.fromkeys(DISPLAY_KEYS, math.inf)
        self._engaged = True
        self._lighting_replaced = True
        self._dirty = True
