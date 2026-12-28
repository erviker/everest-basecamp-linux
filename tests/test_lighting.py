"""Unit tests for lighting packet builders and speed tables."""

from __future__ import annotations

import pytest

from everest_basecamp.protocol.lighting import (
    Effect,
    LightingSpec,
    build_change_effect,
    build_customize_static_packets,
    build_save_flash,
    build_switch_profile,
    build_switch_to_custom,
    parse_hex_color,
    ui_speed_to_fw,
)


def test_effect_ids_and_slots() -> None:
    assert (Effect.STATIC.effect_id, Effect.STATIC.slot) == (0, 0)
    assert (Effect.BREATHING.effect_id, Effect.BREATHING.slot) == (1, 3)
    assert (Effect.REACTIVE.effect_id, Effect.REACTIVE.slot) == (3, 4)
    assert (Effect.WAVE.effect_id, Effect.WAVE.slot) == (4, 1)
    assert (Effect.YETI.effect_id, Effect.YETI.slot) == (6, 7)
    assert (Effect.TORNADO.effect_id, Effect.TORNADO.slot) == (7, 2)
    assert (Effect.MATRIX.effect_id, Effect.MATRIX.slot) == (9, 5)
    assert (Effect.CUSTOM.effect_id, Effect.CUSTOM.slot) == (10, 6)
    assert (Effect.OFF.effect_id, Effect.OFF.slot) == (12, 8)


def test_speed_lookup_tables() -> None:
    for ui, expected in [(0, 10), (12, 10), (13, 9), (37, 9), (50, 8), (75, 7), (100, 6)]:
        assert ui_speed_to_fw(ui, Effect.WAVE.effect_id) == expected
        assert ui_speed_to_fw(ui, Effect.TORNADO.effect_id) == expected
    for ui, expected in [(0, 5), (25, 4), (50, 3), (75, 1), (100, 0)]:
        assert ui_speed_to_fw(ui, Effect.BREATHING.effect_id) == expected
        assert ui_speed_to_fw(ui, Effect.REACTIVE.effect_id) == expected
    for ui, expected in [(0, 20), (25, 15), (50, 10), (75, 5), (100, 0)]:
        assert ui_speed_to_fw(ui, Effect.MATRIX.effect_id) == expected
    for ui, expected in [(0, 10), (25, 7), (50, 5), (75, 3), (100, 0)]:
        assert ui_speed_to_fw(ui, Effect.YETI.effect_id) == expected


def test_switch_profile_and_save_flash() -> None:
    sw = build_switch_profile(2, 1)
    assert len(sw) == 64
    assert sw[:6] == bytes([0x14, 0x00, 0x00, 0x00, 2, 1])

    sf = build_save_flash(6)
    assert len(sf) == 64
    assert sf[:5] == bytes([0x13, 0x55, 0x00, 0x00, 6])

    with pytest.raises(ValueError):
        build_switch_profile(6, 0)
    with pytest.raises(ValueError):
        build_save_flash(9)


def test_change_effect_static_and_wave() -> None:
    static_pkt = build_change_effect(
        LightingSpec(effect=Effect.STATIC, brightness=80, color1=parse_hex_color("#112233"))
    )
    assert len(static_pkt) == 64
    assert static_pkt[:12] == bytes([0x14, 0x2C, 0, 0, 0xFF, 80, 0, 0xFF, 0xFF, 0x11, 0x22, 0x33])

    wave_pkt = build_change_effect(
        LightingSpec(
            effect=Effect.WAVE,
            brightness=100,
            speed=50,
            color_mode="dual",
            color1=(255, 0, 0),
            color2=(0, 0, 255),
            direction="left",
        )
    )
    assert wave_pkt[:10] == bytes([0x14, 0x2C, 4, 0, 8, 100, 16, 2, 2, 4])
    assert wave_pkt[10:26] == bytes([25, 255, 0, 0, 50, 0, 0, 255, 75, 255, 0, 0, 100, 0, 0, 255])

    custom_pkt = build_switch_to_custom(70)
    assert custom_pkt[:6] == bytes([0x14, 0x2C, 0x0A, 0x00, 0xFF, 70])
    assert custom_pkt[6:] == b"\xff" * 58


def test_customize_static_chunks_126_keys() -> None:
    colors = {0: (255, 1, 2), 125: (3, 4, 255)}
    pkts = build_customize_static_packets(colors)
    assert len(pkts) == 7
    for idx, pkt in enumerate(pkts):
        assert len(pkt) == 64
        assert pkt[:7] == bytes([0x14, 0x2C, 0x00, 0x01, idx, 0x4B, 0x00])
    # Key 0 starts at packet 0 offset 7
    assert pkts[0][7:10] == bytes([255, 1, 2])
    # Key 125 starts at byte 375 -> packet 6 (342..399), offset 7 + 33 = 40
    assert pkts[6][40:43] == bytes([3, 4, 255])
