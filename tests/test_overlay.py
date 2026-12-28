"""Overlay core: arming, ordering, icon uploads, and restoring the normal state."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest
from overlay_fakes import RED, YELLOW, FakeKeyboard, Rig, request

from everest_basecamp.daemon.overlay import ARMING_SEC, OverlayRequest
from everest_basecamp.transport.base import TransportError

RED_HEX = "#ff0000"


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path)


def test_keys_are_dead_until_armed_in_both_directions(rig: Rig) -> None:
    rig.overlay.show(request("camera", "garage"))
    rig.settle()
    assert rig.pictures() == ["camera", "garage", "normal", "normal"]
    assert rig.actions() == [None, None, "normal", "normal"]
    rig.clock.now += ARMING_SEC - 0.01
    assert rig.actions()[1] is None
    rig.clock.now += 0.02
    assert rig.actions() == ["camera", "garage", "normal", "normal"]

    rig.overlay.clear("test")
    rig.settle()
    assert rig.pictures() == ["normal"] * 4
    assert rig.actions() == [None, None, "normal", "normal"]
    rig.arm()
    assert rig.actions() == ["normal"] * 4


def test_keys_are_dead_while_the_switch_is_on_its_way(rig: Rig) -> None:
    seen: list[list[str | None]] = []
    rig.keyboard.on_set_slots = lambda: seen.append(rig.actions())
    rig.overlay.show(request("camera"))
    rig.settle()
    rig.arm()
    rig.overlay.clear("test")
    rig.settle()
    assert [actions[0] for actions in seen] == [None, None]


def test_color_comes_first_then_ready_icons_then_uploads(rig: Rig) -> None:
    rig.overlay.preload(list(request("ready").keys.values()))
    rig.settle()
    rig.keyboard.calls.clear()
    rig.overlay.show(request("ready", "missing"))
    rig.settle()
    calls = [c for c in rig.keyboard.calls if not c.startswith("get_")]
    assert calls == ["lighting", "set_slots", "upload", "set_slots"]


def test_same_icon_with_another_action_must_be_armed_again(rig: Rig) -> None:
    first = request("door")
    rig.overlay.show(first)
    rig.settle()
    rig.arm()
    other = OverlayRequest("other", YELLOW, {2: first.keys[1]})
    rig.overlay.show(other)
    rig.settle()
    assert rig.pictures()[:2] == ["normal", "door"]
    assert rig.actions()[:2] == [None, None]
    assert len(rig.keyboard.uploads) == 1


def test_latest_request_wins_during_an_upload(rig: Rig) -> None:
    def replace() -> None:
        rig.keyboard.on_upload = lambda: None
        rig.overlay.show(request("new", color=RED))

    rig.keyboard.on_upload = replace
    rig.overlay.show(request("old1", "old2"))
    rig.settle()
    assert rig.keyboard.lighting == RED
    assert rig.pictures() == ["new", "normal", "normal", "normal"]
    assert b"old2" not in rig.keyboard.gallery.values()


def test_clear_during_an_upload_returns_to_normal(rig: Rig) -> None:
    rig.lighting(RED_HEX)
    rig.keyboard.on_upload = lambda: rig.overlay.clear("test")
    rig.overlay.show(request("a", "b"))
    rig.settle()
    assert rig.pictures() == ["normal"] * 4
    assert rig.keyboard.lighting == RED


@pytest.mark.parametrize("error", [RuntimeError("status FE"), TimeoutError("busy")])
def test_failed_upload_leaves_the_key_normal(
    rig: Rig, error: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    rig.keyboard.failures["upload"] = error
    rig.overlay.show(request("a", "b"))
    rig.settle()
    assert rig.keyboard.lighting == YELLOW
    assert rig.pictures() == ["normal"] * 4
    assert rig.actions() == ["normal"] * 4
    assert rig.keyboard.calls.count("upload") == 2
    assert "Icon upload failed" in caplog.text
    del rig.keyboard.failures["upload"]
    rig.overlay.show(request("a"))
    rig.settle()
    assert rig.pictures()[0] == "a"


def test_failed_slot_switch_keeps_the_key_dead_until_repaired(rig: Rig) -> None:
    rig.keyboard.failures["set_slots"] = TimeoutError("no reply")
    rig.overlay.show(request("a"))
    with pytest.raises(TimeoutError):
        rig.settle()
    rig.arm()
    assert rig.actions() == [None, "normal", "normal", "normal"]
    del rig.keyboard.failures["set_slots"]
    rig.settle()
    rig.arm()
    assert rig.actions()[0] == "a"
    assert rig.keyboard.calls.count("lighting") == 1


def test_color_shows_without_a_numpad(rig: Rig) -> None:
    rig.lighting(RED_HEX)
    rig.keyboard.failures["get_slots"] = RuntimeError("rejected")
    rig.overlay.show(request("a"))
    with pytest.raises(RuntimeError):
        rig.settle()
    assert rig.keyboard.lighting == YELLOW
    rig.overlay.clear("test")
    rig.settle()
    assert rig.keyboard.lighting == RED
    assert rig.actions() == ["normal"] * 4


def test_nothing_is_sent_again_when_nothing_changed(rig: Rig) -> None:
    rig.overlay.show(request("a"))
    rig.settle()
    rig.keyboard.calls.clear()
    rig.overlay.show(request("a"))
    rig.settle()
    rig.overlay.show(OverlayRequest("test", YELLOW, request("a", "b").keys))
    rig.settle()
    assert "lighting" not in rig.keyboard.calls
    assert rig.keyboard.calls.count("set_slots") == 1


@pytest.mark.parametrize(("known", "switches"), [(True, 0), (False, 1)])
def test_profile_switches_over_a_full_cycle(rig: Rig, known: bool, switches: int) -> None:
    if known:
        rig.lighting(RED_HEX)
    rig.overlay.show(request("a"))  # raise
    rig.finish()
    rig.overlay.show(request("b", color=(1, 2, 3)))  # replace
    rig.finish()
    rig.overlay.show(request("b", color=(1, 2, 3)))  # renew
    rig.finish()
    rig.overlay.clear("test")  # clear and raise again at once
    rig.settle()
    rig.overlay.show(request("a"))
    rig.finish()
    assert rig.keyboard.switches == []
    rig.overlay.clear("test")
    rig.finish()
    assert len(rig.keyboard.switches) == switches
    assert rig.keyboard.lighting == (RED if known else "stored")
    rig.finish()
    assert len(rig.keyboard.switches) == switches


def test_unknown_lighting_reloads_active_profile_and_effect(rig: Rig) -> None:
    rig.profile = 3
    rig.overlay.show(request("a"))
    rig.settle()
    rig.overlay.clear("test")
    rig.finish()
    assert rig.keyboard.switches == [(3, 4)]


def test_failed_profile_switch_is_not_repeated(rig: Rig) -> None:
    rig.keyboard.failures["switch_profile"] = TimeoutError("no reply")
    rig.overlay.show(request("a"))
    rig.settle()
    rig.overlay.clear("test")
    rig.finish()
    rig.finish()
    assert rig.keyboard.calls.count("switch_profile") == 1


def test_lighting_is_forgotten_when_it_can_have_changed(rig: Rig) -> None:
    forgetters = (
        rig.overlay.lighting_changed_on_keyboard,
        rig.overlay.profile_changed,
        rig.overlay.profile_reloaded,
        rig.overlay.keyboard_connected,
    )
    for count, forget in enumerate(forgetters, start=1):
        rig.lighting(RED_HEX)
        forget()
        rig.overlay.show(request("a"))
        rig.settle()
        rig.overlay.clear("test")
        rig.finish()
        assert len(rig.keyboard.switches) == count


def test_saved_lighting_survives_a_reconnect(rig: Rig) -> None:
    rig.lighting(RED_HEX, save_flash=True)
    rig.overlay.keyboard_connected()
    rig.overlay.show(request("a"))
    rig.settle()
    rig.overlay.clear("test")
    rig.finish()
    assert rig.keyboard.switches == []
    assert rig.keyboard.lighting == RED
    assert rig.keyboard.calls.count("save_lighting") == 1


def test_lighting_during_an_alert_is_applied_on_clear(rig: Rig) -> None:
    rig.overlay.show(request("a"))
    rig.settle()
    assert rig.lighting("#00ff00", save_flash=True) == {"ok": True, "deferred": True}
    assert rig.lighting(RED_HEX)["deferred"] is True
    rig.settle()
    assert rig.keyboard.lighting == YELLOW
    rig.overlay.clear("test")
    rig.finish()
    assert rig.keyboard.lighting == RED
    assert rig.keyboard.calls.count("save_lighting") == 1
    assert rig.keyboard.switches == []


def test_bad_lighting_requests_are_refused_during_an_alert(rig: Rig) -> None:
    rig.overlay.show(request("a"))
    rig.settle()
    with pytest.raises(ValueError, match="Unknown effect"):
        rig.lighting(RED_HEX, effect="nope")
    with pytest.raises(ValueError, match="profile 2 first"):
        rig.lighting(RED_HEX, profile=2)


def test_lighting_after_the_alert_stays_and_is_not_deferred(rig: Rig) -> None:
    rig.overlay.show(request("a"))
    rig.settle()
    rig.overlay.clear("test")
    rig.finish()
    assert rig.lighting(RED_HEX) == {"ok": True}
    rig.finish()
    assert rig.keyboard.lighting == RED


@pytest.mark.parametrize("change", ["profile_changed", "profile_reloaded", "keyboard_connected"])
def test_overlay_is_asserted_again(rig: Rig, change: str) -> None:
    rig.overlay.show(request("a"))
    rig.settle()
    rig.arm()
    rig.keyboard.lighting, rig.keyboard.slots = "stored", [0, 0, 0, 0]
    getattr(rig.overlay, change)()
    assert rig.actions() == [None] * 4
    rig.settle()
    assert rig.keyboard.lighting == YELLOW
    assert rig.pictures()[0] == "a"
    assert rig.keyboard.switches == []


def test_pictures_that_vanish_silently_are_repaired(rig: Rig) -> None:
    rig.overlay.show(request("a"))
    rig.settle()
    rig.arm()
    rig.keyboard.on_set_slots = lambda: None
    rig.keyboard.slots = [0, 0, 0, 0]
    rig.overlay.step()
    assert rig.actions()[0] is None
    rig.settle()
    assert rig.pictures()[0] == "a"


def test_normal_gallery_pictures_are_kept_and_never_overwritten(rig: Rig) -> None:
    rig.keyboard.slots = [1, 0, 3, 0]
    rig.keyboard.gallery = {0: b"normal", 2: b"normal"}
    rig.overlay.preload([request(f"p{i}").keys[1] for i in range(40)])
    rig.settle()
    while rig.overlay.step() is not None:
        pass
    assert len(rig.keyboard.uploads) == 28
    rig.overlay.show(request("a", "b", "c", "d"))
    rig.settle()
    assert rig.pictures() == ["a", "b", "c", "d"]
    rig.overlay.clear("test")
    rig.finish()
    assert rig.keyboard.slots == [1, 0, 3, 0]
    assert rig.pictures() == ["normal"] * 4


def test_preload_takes_most_used_first_and_waits_while_showing(rig: Rig) -> None:
    rig.overlay.show(request("often"))
    rig.settle()
    rig.overlay.clear("test")
    rig.finish()
    rig.overlay.forget_gallery()
    rig.settle()
    rig.overlay.show(request("often"))
    rig.keyboard.failures["upload"] = RuntimeError("no")
    rig.settle()
    del rig.keyboard.failures["upload"]
    rig.overlay.preload([request("never").keys[1], request("often").keys[1]])
    rig.keyboard.uploads.clear()
    rig.overlay.clear("test")
    rig.finish()
    first = rig.keyboard.uploads[0]
    assert rig.keyboard.gallery[first] == b"often"


def test_uploading_a_profile_image_does_not_reset_the_shown_key(rig: Rig) -> None:
    rig.keyboard.slots = [5, 5, 0, 0]
    rig.keyboard.gallery = {4: b"normal"}
    assert rig.overlay.profile_image_uploaded(1) is False
    rig.overlay.show(request("a"))
    rig.settle()
    assert rig.overlay.profile_image_uploaded(1) is True
    assert rig.overlay.profile_image_uploaded(2) is True
    rig.settle()
    assert rig.keyboard.slots == [1, 0, 0, 0]
    rig.overlay.clear("test")
    rig.finish()
    assert rig.keyboard.slots == [0, 0, 0, 0]


def test_slots_are_locked_only_while_showing(rig: Rig) -> None:
    rig.overlay.require_idle()
    rig.overlay.show(request("a"))
    rig.settle()
    with pytest.raises(ValueError, match="alert is showing"):
        rig.overlay.require_idle()


def test_only_the_owner_can_clear(rig: Rig) -> None:
    rig.overlay.show(request("a"))
    rig.settle()
    rig.overlay.clear("someone else")
    rig.settle()
    assert rig.pictures()[0] == "a"


@pytest.mark.parametrize("known", [True, False])
def test_restart_during_an_alert_restores_the_keyboard(tmp_path: Path, known: bool) -> None:
    before = Rig(tmp_path)
    before.keyboard.slots = [0, 7, 0, 0]
    before.keyboard.gallery = {6: b"normal"}
    if known:
        before.lighting(RED_HEX)
    before.overlay.show(request("a", "b"))
    before.settle()

    after = Rig(tmp_path, before.keyboard)
    assert after.actions() == [None] * 4
    after.finish()
    after.arm()
    assert after.keyboard.slots == [0, 7, 0, 0]
    assert after.actions() == ["normal"] * 4
    assert after.keyboard.lighting == (RED if known else "stored")
    assert len(after.keyboard.switches) == (0 if known else 1)
    assert not (tmp_path / "overlay.json").exists()


def test_gallery_survives_a_restart(tmp_path: Path) -> None:
    before = Rig(tmp_path)
    before.overlay.show(request("a"))
    before.settle()
    after = Rig(tmp_path, before.keyboard)
    after.finish()
    after.overlay.show(request("a"))
    after.settle()
    assert after.pictures()[0] == "a"
    assert len(after.keyboard.uploads) == 1


def test_unsaved_lighting_is_forgotten_after_a_reboot(tmp_path: Path) -> None:
    before = Rig(tmp_path)
    before.lighting(RED_HEX)
    before.settle()
    path = tmp_path / "lighting.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "boot_id": "earlier"}))
    after = Rig(tmp_path, before.keyboard)
    after.overlay.show(request("a"))
    after.settle()
    after.overlay.clear("test")
    after.finish()
    assert len(after.keyboard.switches) == 1


@pytest.mark.parametrize("content", ["junk", "{}", '{"slots": 4, "pending_saves": [1, {}]}'])
def test_damaged_state_still_restores(tmp_path: Path, content: str) -> None:
    (tmp_path / "overlay.json").write_text(content, encoding="utf-8")
    rig = Rig(tmp_path)
    rig.keyboard.slots = [2, 0, 0, 0]
    rig.keyboard.gallery = {1: b"alert"}
    rig.finish()
    assert rig.keyboard.slots == [0, 0, 0, 0]
    assert len(rig.keyboard.switches) == 1


def test_worker_shows_and_restores_on_stop(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    shown = threading.Event()
    rig.keyboard.on_set_slots = shown.set
    rig.overlay.start()
    rig.overlay.show(request("a"))
    assert shown.wait(timeout=5)
    rig.overlay.stop()
    assert rig.keyboard.slots == [0, 0, 0, 0]
    assert rig.keyboard.lighting == "stored"


def test_worker_stops_without_a_keyboard(tmp_path: Path) -> None:
    rig = Rig(tmp_path, FakeKeyboard())
    rig.overlay.show(request("a"))
    rig.settle()

    def unplugged(_call: object) -> None:
        raise TransportError("not connected")

    rig.overlay._run_on_device = unplugged
    rig.overlay.start()
    rig.overlay.stop()
    assert rig.overlay._thread is not None
    assert not rig.overlay._thread.is_alive()
