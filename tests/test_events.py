"""Unit tests for async HID event parsing."""

from __future__ import annotations

from everest_basecamp.protocol.events import EventParser, is_async_event


def test_is_async_event() -> None:
    assert is_async_event(bytes([0x01]) + b"\x00" * 63) is True
    assert is_async_event(bytes([0x0A]) + b"\x00" * 63) is True
    assert is_async_event(bytes([0x11]) + b"\x00" * 63) is False


def test_display_key_press_and_release_edges() -> None:
    parser = EventParser()
    pkt = bytearray(64)
    pkt[0] = 0x01
    pkt[42] = (1 << 1) | (1 << 4)  # D1 and D4 pressed
    ev, edges = parser.parse(bytes(pkt))
    assert ev.display_keys[1] is True
    assert ev.display_keys[2] is False
    assert ev.display_keys[4] is True
    assert [(e.key_index, e.pressed) for e in edges] == [(1, True), (4, True)]

    pkt[42] = 1 << 4  # D1 released, D4 held
    _, edges2 = parser.parse(bytes(pkt))
    assert [(e.key_index, e.pressed) for e in edges2] == [(1, False)]


def test_dock_buttons_special_events_and_apm_count() -> None:
    parser = EventParser()
    pkt = bytearray(64)
    pkt[0] = 0x01
    # Regular key press (byte 1 bit 4), Play/Pause (byte 34 bit 3), Dial R (byte 34 bit 5)
    pkt[1] = 1 << 4
    pkt[34] = (1 << 3) | (1 << 5)
    # Notifications (must NOT count toward APM)
    pkt[37] = 1 << 6  # brightness_up
    pkt[39] = 1 << 3  # Profile 3
    pkt[40] = 1 << 7  # timer_end
    pkt[41] = 1 << 7  # menu_change

    ev, _ = parser.parse(bytes(pkt))
    assert {(e.name, e.pressed) for e in ev.dock_edges} == {
        ("play_pause", True),
        ("scroll_right", True),
    }
    assert set(ev.special_events) == {"brightness_up", "timer_end", "menu_change"}
    assert ev.profile_switched == 3
    # Only regular key + play_pause + scroll_right = 3 bits (notification bits excluded)
    assert ev.key_press_count == 3

    # Holding same bits produces zero new presses or rising-edge notifications
    ev2, _ = parser.parse(bytes(pkt))
    assert ev2.key_press_count == 0
    assert ev2.special_events == []
    assert ev2.profile_switched is None
    assert ev2.dock_edges == []
