"""Unit tests for Media Dock packets, apps, and FW_EXTEND_INFO serialization."""

from __future__ import annotations

from datetime import datetime

import pytest

from everest_basecamp.protocol.constants import PC_INFO_CPU, PC_INFO_KPM
from everest_basecamp.protocol.dock import (
    ExtendInfo,
    build_reset_dock_pic,
    build_set_clock_info,
    build_set_eq_info,
    build_set_pc_info,
    build_set_volume_info,
    decode_dock_menu_index,
)


def test_extend_info_round_trip() -> None:
    info = ExtendInfo(
        dock_plug=1,
        dock_show_menu=0xFF,
        dock_menu_index=97,
        menu_color=(10, 120, 240),
        screensaver_time=90,
        turn_off_time=600,
        show_profiles=[1, 2, 3, 4, 5],
        numpad_plug=1,
        pixel_shift_time=45,
        dock_double_click=50,
    )
    info.set_screensaver(True, "digital_clock", 120, turn_off_enabled=True, turn_off_sec=300)
    raw = info.to_bytes()
    assert len(raw) == 29

    decoded = ExtendInfo.from_bytes(raw)
    assert decoded.dock_connected is True
    assert decoded.dock_side == "right"
    assert decoded.numpad_connected is True
    assert decoded.menu_color == (10, 120, 240)
    assert decoded.menu_color_hex == "#0a78f0"
    assert decoded.screensaver_enabled is True
    assert decoded.turn_off_enabled is True
    assert decoded.screensaver_type == "digital_clock"
    assert decoded.screensaver_time == 120
    assert decoded.turn_off_time == 300


def test_dock_menus_color_brightness_and_decode() -> None:
    info = ExtendInfo()
    assert all(info.enabled_menus.values())
    info.set_enabled_menus({"apm": False, "custom_mode": False})
    assert info.enabled_menus["apm"] is False
    assert info.enabled_menus["custom_mode"] is False
    assert info.enabled_menus["clock"] is True
    assert info.dock_show_menu == 0x3F

    with pytest.raises(ValueError):
        info.set_enabled_menus({k: False for k in info.enabled_menus})

    info.set_menu_color_hex("#f3cc23")
    assert info.menu_color == (0xF3, 0xCC, 0x23)
    assert info.menu_color_hex == "#f3cc23"

    info.set_display_brightness(profile=1, sync_with_keyboard=False, brightness_pct=42)
    assert info.brightness_pairs[0] == (0x80 | 42, 0x80 | 42)
    assert info.get_display_brightness(1) == (False, 42)

    info.set_display_brightness(profile=1, sync_with_keyboard=True, brightness_pct=85)
    assert info.get_display_brightness(1) == (True, 85)

    assert decode_dock_menu_index(0) == "idle"
    assert decode_dock_menu_index(21) == "clock"
    assert decode_dock_menu_index(33) == "profile_1"
    assert decode_dock_menu_index(53) == "lighting_reactive"
    assert decode_dock_menu_index(65) == "volume"
    assert decode_dock_menu_index(81) == "brightness"
    assert decode_dock_menu_index(97) == "pc_info_cpu"
    assert decode_dock_menu_index(101) == "pc_info_ram"
    assert decode_dock_menu_index(113) == "apm"
    assert decode_dock_menu_index(130) == "custom_mode"


def test_pc_info_volume_clock_reset_and_eq_packets() -> None:
    cpu = build_set_pc_info(PC_INFO_CPU, 150)  # Clamped to 100
    assert cpu[:6] == bytes([0x11, 0x81, 0, 0, 100, 0])

    kpm = build_set_pc_info(PC_INFO_KPM, 320)
    assert kpm[:6] == bytes([0x11, 0x81, 5, 0, 320 & 0xFF, (320 >> 8) & 0xFF])

    vol = build_set_volume_info(68)
    assert vol[:5] == bytes([0x11, 0x83, 0, 0, 68])

    clk = build_set_clock_info(datetime(2026, 12, 27, 17, 45, 30), is_digital=True, is_12hr=False)
    assert clk[:13] == bytes([0x11, 0x84, 0, 1, 0, 0, 12, 27, 17, 45, 30, 1, 0])

    reset_pkt = build_reset_dock_pic(1)
    assert reset_pkt[:5] == bytes([0x13, 0x41, 0x00, 0x00, 0x01])

    eq_pkt = build_set_eq_info([10, 20, 300])
    assert eq_pkt[:7] == bytes([0x11, 0x82, 0x00, 0x00, 10, 20, 255])
    assert len(eq_pkt) == 64
