"""Gallery cache: eviction order, protection, and persistence."""

from __future__ import annotations

import itertools
from pathlib import Path

import pytest

from everest_basecamp.daemon.gallery import GalleryCache


def _cache(path: Path) -> GalleryCache:
    ticks = itertools.count(1)
    return GalleryCache(path, now=lambda: float(next(ticks)))


def _full_cache(path: Path) -> GalleryCache:
    cache = _cache(path)
    for slot in range(30):
        cache.note_use([f"icon{slot}"])
        cache.record(f"icon{slot}", slot)
    return cache


def test_free_slots_skip_used_and_protected(tmp_path: Path) -> None:
    cache = _cache(tmp_path / "gallery.json")
    cache.record("a", 0)
    assert cache.free_slot(protected={1}) == 2


def test_least_used_then_oldest_is_evicted(tmp_path: Path) -> None:
    cache = _full_cache(tmp_path / "gallery.json")
    cache.note_use(["icon0", "icon1"])
    assert cache.free_slot(protected=()) is None
    assert cache.claim_slot(protected={2}) == 3
    assert cache.slot_of("icon3") is None
    assert cache.slot_of("icon2") == 2


def test_nothing_is_evicted_when_all_slots_are_protected(tmp_path: Path) -> None:
    cache = _full_cache(tmp_path / "gallery.json")
    assert cache.claim_slot(protected=range(30)) is None
    assert cache.slot_of("icon0") == 0


def test_evicted_entry_is_dropped_on_disk_before_upload(tmp_path: Path) -> None:
    path = tmp_path / "gallery.json"
    assert _full_cache(path).claim_slot(protected=()) == 0
    reloaded = _cache(path)
    assert reloaded.slot_of("icon0") is None
    assert reloaded.uses("icon0") == 1
    assert reloaded.slot_of("icon29") == 29


def test_claim_fails_when_the_drop_cannot_be_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = _full_cache(tmp_path / "gallery.json")

    def fail(*_args: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("everest_basecamp.daemon.gallery.write_state", fail)
    with pytest.raises(OSError, match="disk full"):
        cache.claim_slot(protected=())


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        "[]",
        '{"icons": 5}',
        '{"icons": {"a": {"slot": 30, "uses": 1, "last_used": 1}}}',
        '{"icons": {"a": {"slot": 1, "uses": 1, "last_used": 1},'
        ' "b": {"slot": 1, "uses": 1, "last_used": 1}}}',
    ],
)
def test_damaged_file_gives_an_empty_cache(tmp_path: Path, content: str) -> None:
    path = tmp_path / "gallery.json"
    path.write_text(content, encoding="utf-8")
    cache = _cache(path)
    assert cache.slot_of("a") is None


def test_forget_all_is_persistent(tmp_path: Path) -> None:
    path = tmp_path / "gallery.json"
    _full_cache(path).forget_all()
    assert _cache(path).slot_of("icon4") is None
