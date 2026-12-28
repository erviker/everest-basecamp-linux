"""Lighting packet builders and speed tables from SDKDLL.dll."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Mapping, Sequence

from .constants import (
    CMD_CHANGE_EFFECT,
    CMD_SAVE_FLASH,
    CMD_SWITCH_PROFILE,
    NUM_CUSTOM_KEYS,
    REPORT_SIZE,
    pad64,
)

RGB = tuple[int, int, int]


class Effect(Enum):
    """Hardware lighting effects with (effect_id, menu_slot)."""

    STATIC = (0, 0)
    BREATHING = (1, 3)
    REACTIVE = (3, 4)
    WAVE = (4, 1)
    YETI = (6, 7)
    TORNADO = (7, 2)
    MATRIX = (9, 5)
    CUSTOM = (10, 6)
    OFF = (12, 8)

    @property
    def effect_id(self) -> int:
        return self.value[0]

    @property
    def slot(self) -> int:
        return self.value[1]

    @classmethod
    def from_name(cls, name: str) -> "Effect":
        norm = name.strip().lower().replace("color wave", "wave").replace("yeti mode", "yeti")
        for eff in cls:
            if eff.name.lower() == norm:
                return eff
        valid = ", ".join(e.name.lower() for e in cls)
        raise ValueError(f"Unknown effect {name!r}. Valid options: {valid}")


WAVE_DIRECTIONS: dict[str, int] = {
    "right": 6,
    "left": 2,
    "down": 4,
    "up": 0,
}

TORNADO_DIRECTIONS: dict[str, int] = {
    "cw": 10,
    "clockwise": 10,
    "ccw": 9,
    "counterclockwise": 9,
}

COLOR_MODE_SINGLE = 0
COLOR_MODE_DUAL = 16
COLOR_MODE_RAINBOW = 2


@dataclass(frozen=True)
class LightingSpec:
    """High level lighting configuration."""

    effect: Effect
    brightness: int = 100
    speed: int = 50
    color_mode: str = "single"  # "single", "dual", "rainbow"
    color1: RGB = (0, 170, 255)
    color2: RGB = (255, 64, 0)
    background: RGB = (0, 0, 0)
    direction: str = "right"


def parse_hex_color(value: str) -> RGB:
    """Parse ``#RRGGBB`` or ``RRGGBB`` into an ``(r, g, b)`` tuple."""
    text = value.strip().lstrip("#")
    if len(text) != 6:
        raise ValueError(f"Invalid hex color: {value!r}")
    return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))


def ui_speed_to_fw(ui_speed: int, effect_id: int) -> int:
    """Convert UI speed (0..100) to firmware speed code per SDKDLL.dll 0x10005950."""
    s = max(0, min(100, int(ui_speed)))
    if effect_id in (4, 7):  # Wave, Tornado
        if s <= 12:
            return 10
        if s <= 37:
            return 9
        if s <= 62:
            return 8
        if s <= 87:
            return 7
        return 6
    if effect_id in (1, 3, 5, 11):  # Breathing, Reactive A/B/C
        if s <= 12:
            return 5
        if s <= 37:
            return 4
        if s <= 62:
            return 3
        if s <= 87:
            return 1
        return 0
    if effect_id == 9:  # Matrix
        if s <= 12:
            return 20
        if s <= 37:
            return 15
        if s <= 62:
            return 10
        if s <= 87:
            return 5
        return 0
    if effect_id == 6:  # Yeti
        if s <= 12:
            return 10
        if s <= 37:
            return 7
        if s <= 62:
            return 5
        if s <= 87:
            return 3
        return 0
    return 0xFF


def _clamp_u8(val: int) -> int:
    return max(0, min(255, int(val)))


def build_switch_profile(profile: int, slot: int) -> bytes:
    """Build SwitchProfile packet (profile 1..5, slot 0..8)."""
    if not 1 <= profile <= 5:
        raise ValueError(f"Profile must be 1..5, got {profile}")
    if not 0 <= slot <= 8:
        raise ValueError(f"Effect slot must be 0..8, got {slot}")
    return pad64(bytes([CMD_SWITCH_PROFILE[0], CMD_SWITCH_PROFILE[1], 0x00, 0x00, profile, slot]))


def build_save_flash(slot: int) -> bytes:
    """Build SaveFlash packet (slot 0..8)."""
    if not 0 <= slot <= 8:
        raise ValueError(f"Effect slot must be 0..8, got {slot}")
    return pad64(bytes([CMD_SAVE_FLASH[0], CMD_SAVE_FLASH[1], 0x00, 0x00, slot]))


def build_switch_to_custom(brightness: int = 100) -> bytes:
    """Build SwitchToCustomizeEffect packet (14 2C 0A 00 FF <brightness> FF...)."""
    buf = bytearray([0xFF] * REPORT_SIZE)
    buf[0] = CMD_CHANGE_EFFECT[0]
    buf[1] = CMD_CHANGE_EFFECT[1]
    buf[2] = Effect.CUSTOM.effect_id
    buf[3] = 0x00
    buf[5] = max(0, min(100, int(brightness)))
    return bytes(buf)


def build_change_effect(spec: LightingSpec, by_all: int = 0) -> bytes:
    """Build ChangeEffect or ChangeBlockEffect 64 byte packet."""
    eff = spec.effect
    if eff == Effect.CUSTOM:
        return build_switch_to_custom(spec.brightness)

    brightness = max(0, min(100, int(spec.brightness)))
    eff_id = eff.effect_id
    buf = bytearray(REPORT_SIZE)
    buf[0] = CMD_CHANGE_EFFECT[0]
    buf[1] = CMD_CHANGE_EFFECT[1]
    buf[2] = eff_id
    buf[3] = by_all & 0xFF

    if eff in (Effect.WAVE, Effect.TORNADO):
        buf[4] = ui_speed_to_fw(spec.speed, eff_id)
        buf[5] = brightness
        if eff == Effect.WAVE:
            buf[7] = WAVE_DIRECTIONS.get(spec.direction.lower(), 6)
        else:
            buf[7] = TORNADO_DIRECTIONS.get(spec.direction.lower(), 10)
        buf[8] = 2  # width
        if spec.color_mode == "rainbow":
            buf[6] = COLOR_MODE_RAINBOW
            buf[9] = 0
            buf[10] = 0xFF
        elif spec.color_mode == "dual":
            buf[6] = COLOR_MODE_DUAL
            buf[9] = 4
            c1 = tuple(_clamp_u8(c) for c in spec.color1)
            c2 = tuple(_clamp_u8(c) for c in spec.color2)
            # SDKDLL.dll 0x10006e5a..0x10006e82 expands two colors into 4 blocks
            blocks = [(25, c1), (50, c2), (75, c1), (100, c2)]
            offset = 10
            for level, rgb in blocks:
                buf[offset : offset + 4] = bytes([level, rgb[0], rgb[1], rgb[2]])
                offset += 4
        else:
            buf[6] = COLOR_MODE_SINGLE
            buf[9] = 1
            r, g, b = (_clamp_u8(c) for c in spec.color1)
            buf[10:14] = bytes([100, r, g, b])
        return bytes(buf)

    # Standard EffData layout (Static, Breathing, Reactive, Yeti, Matrix, Off)
    if eff == Effect.OFF:
        buf[4] = 0xFF
        buf[5] = brightness
        buf[6] = 0xFF
        buf[7] = 0xFF
        buf[8] = 0xFF
        return bytes(buf)

    buf[4] = 0xFF if eff == Effect.STATIC else ui_speed_to_fw(spec.speed, eff_id)
    buf[5] = brightness
    buf[7] = 0xFF
    buf[8] = 0xFF

    if spec.color_mode == "rainbow" and eff != Effect.YETI:
        buf[6] = COLOR_MODE_RAINBOW
    elif spec.color_mode == "dual" and eff != Effect.STATIC:
        c1 = tuple(_clamp_u8(c) for c in spec.color1)
        c2 = tuple(_clamp_u8(c) for c in spec.color2)
        if eff in (Effect.REACTIVE, Effect.MATRIX, Effect.YETI):
            buf[6] = COLOR_MODE_SINGLE
            buf[9:12] = bytes(c1)
            buf[18:21] = bytes(c2)
        else:
            buf[6] = COLOR_MODE_DUAL
            buf[9:12] = bytes(c1)
            buf[12:15] = bytes(c2)
    else:
        buf[6] = COLOR_MODE_SINGLE
        buf[9:12] = bytes(_clamp_u8(c) for c in spec.color1)
        if eff in (Effect.REACTIVE, Effect.MATRIX, Effect.YETI):
            buf[18:21] = bytes(_clamp_u8(c) for c in spec.background)
    return bytes(buf)


def build_customize_static_packets(colors: Sequence[RGB] | Mapping[int, RGB]) -> list[bytes]:
    """Build 7 ChangeCustomizeStatic packets covering 126 RGB matrix entries."""
    raw = bytearray(NUM_CUSTOM_KEYS * 3)
    if isinstance(colors, Mapping):
        for idx, rgb in colors.items():
            if 0 <= idx < NUM_CUSTOM_KEYS:
                base = idx * 3
                raw[base] = _clamp_u8(rgb[0])
                raw[base + 1] = _clamp_u8(rgb[1])
                raw[base + 2] = _clamp_u8(rgb[2])
    else:
        for idx in range(min(NUM_CUSTOM_KEYS, len(colors))):
            base = idx * 3
            rgb = colors[idx]
            raw[base] = _clamp_u8(rgb[0])
            raw[base + 1] = _clamp_u8(rgb[1])
            raw[base + 2] = _clamp_u8(rgb[2])

    packets: list[bytes] = []
    chunk_size = 57  # 0x39 bytes per packet, 7 packets = 399 >= 378 bytes
    for pkt_idx in range(7):
        start = pkt_idx * chunk_size
        chunk = raw[start : start + chunk_size]
        pkt = bytearray(REPORT_SIZE)
        pkt[0] = CMD_CHANGE_EFFECT[0]
        pkt[1] = CMD_CHANGE_EFFECT[1]
        pkt[2] = 0x00
        pkt[3] = 0x01
        pkt[4] = pkt_idx
        pkt[5] = 0x4B
        pkt[6] = 0x00
        pkt[7 : 7 + len(chunk)] = chunk
        packets.append(bytes(pkt))
    return packets
