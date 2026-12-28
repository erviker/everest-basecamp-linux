"""Remembers which icon is stored in which shared gallery slot on the keyboard."""

from __future__ import annotations

import logging
from collections.abc import Callable, Collection
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from ..protocol.constants import GALLERY_SIZE
from .state_files import read_state, write_state

log = logging.getLogger(__name__)

# Icons without a slot are kept only for their use count
MAX_REMEMBERED_ICONS = 200


@dataclass
class _Icon:
    slot: int | None = None  # gallery index 0..29
    uses: int = 0
    last_used: float = 0.0


def _parse_icons(raw: Any) -> dict[str, _Icon]:
    """Decode stored entries. Raises ValueError if a slot is invalid or used twice."""
    icons = {
        str(digest): _Icon(
            slot=None if entry["slot"] is None else int(entry["slot"]),
            uses=int(entry["uses"]),
            last_used=float(entry["last_used"]),
        )
        for digest, entry in dict(raw).items()
    }
    slots = [icon.slot for icon in icons.values() if icon.slot is not None]
    if len(set(slots)) != len(slots) or not all(0 <= slot < GALLERY_SIZE for slot in slots):
        raise ValueError("invalid slots")
    return icons


class GalleryCache:
    """Maps the content hash of an icon to its gallery slot. Used from one thread only."""

    def __init__(self, path: Path, now: Callable[[], float]) -> None:
        self._path = path
        self._now = now
        self._icons: dict[str, _Icon] = {}
        stored = read_state(path).get("icons", {})
        try:
            self._icons = _parse_icons(stored)
        except (KeyError, TypeError, ValueError) as exc:
            log.warning("Ignoring damaged gallery cache %s: %s", path, exc)

    def slot_of(self, digest: str) -> int | None:
        icon = self._icons.get(digest)
        return icon.slot if icon else None

    def uses(self, digest: str) -> int:
        icon = self._icons.get(digest)
        return icon.uses if icon else 0

    def note_use(self, digests: Collection[str]) -> None:
        """Count one use of each icon, whether or not it has a slot yet."""
        for digest in digests:
            icon = self._icons.setdefault(digest, _Icon())
            icon.uses += 1
            icon.last_used = self._now()
        self._prune()
        self._save_or_warn()

    def free_slot(self, protected: Collection[int]) -> int | None:
        """Return a slot that holds no known icon and is not protected."""
        used = {icon.slot for icon in self._icons.values()}
        candidates = (s for s in range(GALLERY_SIZE) if s not in used and s not in protected)
        return next(candidates, None)

    def claim_slot(self, protected: Collection[int]) -> int | None:
        """Return a slot to overwrite, forgetting the least used icon if none is free.

        The entry is gone from disk before this returns, so an interrupted upload
        can never leave an entry pointing at another picture. Raises OSError when
        that cannot be saved.
        """
        slot = self.free_slot(protected)
        if slot is not None:
            return slot
        evictable = [
            icon
            for icon in self._icons.values()
            if icon.slot is not None and icon.slot not in protected
        ]
        if not evictable:
            return None
        victim = min(evictable, key=lambda icon: (icon.uses, icon.last_used))
        slot, victim.slot = victim.slot, None
        self._save()
        return slot

    def record(self, digest: str, slot: int) -> None:
        """Remember an icon after its upload succeeded."""
        self._icons.setdefault(digest, _Icon()).slot = slot
        self._save_or_warn()

    def forget_all(self) -> None:
        self._icons = {}
        self._save_or_warn()

    def _prune(self) -> None:
        excess = len(self._icons) - MAX_REMEMBERED_ICONS
        if excess <= 0:
            return
        unslotted = [digest for digest, icon in self._icons.items() if icon.slot is None]
        unslotted.sort(key=lambda digest: self._icons[digest].last_used)
        for digest in unslotted[:excess]:
            del self._icons[digest]

    def _save(self) -> None:
        write_state(self._path, {"icons": {d: asdict(icon) for d, icon in self._icons.items()}})

    def _save_or_warn(self) -> None:
        try:
            self._save()
        except OSError as exc:
            log.warning("Could not save gallery cache: %s", exc)
