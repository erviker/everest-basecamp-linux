"""Media Dock packet builders and FW_EXTEND_INFO codec."""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from datetime import datetime
from typing import Mapping, Sequence

from .constants import (
    CMD_AP_ENABLE,
    CMD_CLOCK_INFO,
    CMD_EXTEND_INFO,
    CMD_RESET_MMDOCK_PIC,
    CMD_SET_EQ_INFO,
    CMD_SET_PC_INFO,
    CMD_SET_VOLUME_INFO,
    DOCK_MENU_APP_NAMES,
    DOCK_MENU_EFFECTS,
    pad64,
)
from .lighting import parse_hex_color

SCREENSAVER_TYPES: dict[str, int] = {
    "image": 0,
    "analog_clock": 1,
    "digital_clock": 2,
    "stopwatch": 3,
    "timer": 4,
    "volume": 7,
    "brightness": 8,
    "cpu": 9,
    "gpu": 10,
    "disk": 11,
    "net": 12,
    "ram": 13,
    "apm": 14,
}
SCREENSAVER_NAMES: dict[int, str] = {v: k for k, v in SCREENSAVER_TYPES.items()}

EXTEND_INFO_SIZE = 29

CLOCK_SUBMENU_NAMES: dict[int, str] = {
    17: "clock_analog",
    18: "clock_digital",
    19: "stopwatch",
    20: "timer",
    21: "clock",
}
PC_INFO_SUBMENU_NAMES: dict[int, str] = {
    97: "pc_info_cpu",
    98: "pc_info_gpu",
    99: "pc_info_disk",
    100: "pc_info_net",
    101: "pc_info_ram",
}


def decode_dock_menu_index(index: int) -> str:
    """Decode FW_EXTEND_INFO.byMMDockMenuIndex into a readable app name."""
    if index == 0:
        return "idle"
    if index in CLOCK_SUBMENU_NAMES:
        return CLOCK_SUBMENU_NAMES[index]
    if 33 <= index <= 37:
        return f"profile_{index - 32}"
    if index in DOCK_MENU_EFFECTS:
        return f"lighting_{DOCK_MENU_EFFECTS[index]}"
    if index == 65:
        return "volume"
    if index == 81:
        return "brightness"
    if index in PC_INFO_SUBMENU_NAMES:
        return PC_INFO_SUBMENU_NAMES[index]
    if index == 113:
        return "apm"
    if index in (129, 130):
        return "custom_mode"
    return f"unknown_{index}"


@dataclass
class ExtendInfo:
    """Decoded 29 byte FW_EXTEND_INFO structure from SDKDLL.dll."""

    dock_plug: int = 0
    dock_show_menu: int = 0xFF
    dock_menu_index: int = 0
    menu_color: tuple[int, int, int] = (0, 170, 255)
    screen_setup: int = 0x01
    screensaver_time: int = 60
    turn_off_time: int = 300
    show_profiles: list[int] = field(default_factory=lambda: [1, 2, 3, 4, 5])
    numpad_plug: int = 0
    pixel_shift_time: int = 60
    dock_double_click: int = 50
    brightness_pairs: list[tuple[int, int]] = field(
        default_factory=lambda: [(0, 0), (0, 0), (0, 0), (0, 0), (0, 0)]
    )

    @property
    def dock_connected(self) -> bool:
        return bool(self.dock_plug & 0x03)

    @property
    def dock_side(self) -> str:
        if self.dock_plug & 0x01:
            return "right"
        if self.dock_plug & 0x02:
            return "left"
        return "disconnected"

    @property
    def numpad_connected(self) -> bool:
        return bool(self.numpad_plug & 0x03)

    @property
    def numpad_side(self) -> str:
        if self.numpad_plug & 0x01:
            return "right"
        if self.numpad_plug & 0x02:
            return "left"
        return "disconnected"

    @property
    def screensaver_enabled(self) -> bool:
        return bool(self.screen_setup & 0x01)

    @property
    def turn_off_enabled(self) -> bool:
        return bool(self.screen_setup & 0x02)

    @property
    def screensaver_type(self) -> str:
        code = (self.screen_setup >> 4) & 0x0F
        return SCREENSAVER_NAMES.get(code, f"unknown_{code}")

    @property
    def enabled_menus(self) -> dict[str, bool]:
        """Decode byMMDockShowMenu bitmask (bits 0..7) into app visibility flags."""
        return {
            name: bool(self.dock_show_menu & (1 << idx))
            for idx, name in enumerate(DOCK_MENU_APP_NAMES)
        }

    def set_enabled_menus(self, menus: Mapping[str, bool]) -> None:
        """Update byMMDockShowMenu while guaranteeing at least one app stays enabled."""
        merged = self.enabled_menus
        for name, enabled in menus.items():
            if name in merged:
                merged[name] = bool(enabled)
        mask = 0
        for idx, name in enumerate(DOCK_MENU_APP_NAMES):
            if merged[name]:
                mask |= 1 << idx
        if mask == 0:
            raise ValueError("At least one Media Dock menu must remain enabled")
        self.dock_show_menu = mask

    @property
    def menu_color_hex(self) -> str:
        r, g, b = self.menu_color
        return f"#{r & 0xFF:02x}{g & 0xFF:02x}{b & 0xFF:02x}"

    def set_menu_color_hex(self, hex_color: str) -> None:
        self.menu_color = parse_hex_color(hex_color)

    def _brightness_slot(self, profile: int) -> int:
        prof_idx = max(0, min(4, int(profile) - 1))
        if len(self.show_profiles) > prof_idx and 1 <= self.show_profiles[prof_idx] <= 5:
            return self.show_profiles[prof_idx] - 1
        return prof_idx

    def get_display_brightness(self, profile: int = 1) -> tuple[bool, int]:
        """Return ``(sync_with_keyboard, brightness_pct)`` for a profile (1..5)."""
        slot_idx = self._brightness_slot(profile)
        raw = self.brightness_pairs[slot_idx][0] if slot_idx < len(self.brightness_pairs) else 0
        sync = not bool(raw & 0x80)
        level = min(100, raw & 0x7F)
        return (sync, level)

    def set_display_brightness(
        self, profile: int, sync_with_keyboard: bool, brightness_pct: int
    ) -> None:
        """Encode display brightness sync bit (bit 7 = 0 sync, 1 independent) and 0..100 level."""
        while len(self.brightness_pairs) < 5:
            self.brightness_pairs.append((0, 0))
        slot_idx = self._brightness_slot(profile)
        level = max(0, min(100, int(brightness_pct)))
        encoded = level if sync_with_keyboard else (0x80 | level)
        self.brightness_pairs[slot_idx] = (encoded, encoded)

    def set_screensaver(
        self,
        enabled: bool,
        screensaver_type: str,
        delay_sec: int,
        turn_off_enabled: bool | None = None,
        turn_off_sec: int | None = None,
    ) -> None:
        code = SCREENSAVER_TYPES.get(screensaver_type.lower(), 0)
        to_en = self.turn_off_enabled if turn_off_enabled is None else turn_off_enabled
        bits = (code << 4) | (0x02 if to_en else 0) | (0x01 if enabled else 0)
        self.screen_setup = bits
        self.screensaver_time = max(0, min(1800, int(delay_sec)))
        if turn_off_sec is not None:
            self.turn_off_time = max(0, min(1800, int(turn_off_sec)))

    def to_bytes(self) -> bytes:
        profs = (self.show_profiles + [1, 2, 3, 4, 5])[:5]
        pairs = (self.brightness_pairs + [(0, 0)] * 5)[:5]
        flat_bright = bytearray()
        for dock_b, num_b in pairs:
            flat_bright.append(dock_b & 0xFF)
            flat_bright.append(num_b & 0xFF)
        header = struct.pack(
            "<BBBBBBBHH5BBB",
            self.dock_plug & 0xFF,
            self.dock_show_menu & 0xFF,
            self.dock_menu_index & 0xFF,
            self.menu_color[0] & 0xFF,
            self.menu_color[1] & 0xFF,
            self.menu_color[2] & 0xFF,
            self.screen_setup & 0xFF,
            max(0, min(1800, self.screensaver_time)),
            max(0, min(1800, self.turn_off_time)),
            *(p & 0xFF for p in profs),
            self.numpad_plug & 0xFF,
            max(0, min(200, self.pixel_shift_time)),
        )
        return header + bytes([self.dock_double_click & 0xFF]) + bytes(flat_bright)

    @classmethod
    def from_bytes(cls, data: bytes) -> "ExtendInfo":
        # Some firmwares echo the 4 byte command header; callers pass reply[4:33] or raw 29 bytes
        if len(data) < EXTEND_INFO_SIZE:
            raise ValueError(f"Expected at least {EXTEND_INFO_SIZE} bytes, got {len(data)}")
        raw = data[:EXTEND_INFO_SIZE]
        unpacked = struct.unpack("<BBBBBBBHH5BBBB10B", raw)
        return cls(
            dock_plug=unpacked[0],
            dock_show_menu=unpacked[1],
            dock_menu_index=unpacked[2],
            menu_color=(unpacked[3], unpacked[4], unpacked[5]),
            screen_setup=unpacked[6],
            screensaver_time=unpacked[7],
            turn_off_time=unpacked[8],
            show_profiles=list(unpacked[9:14]),
            numpad_plug=unpacked[14],
            pixel_shift_time=unpacked[15],
            dock_double_click=unpacked[16],
            brightness_pairs=[(raw[19 + i * 2], raw[20 + i * 2]) for i in range(5)],
        )


def build_ap_enable(enabled: bool) -> bytes:
    """Build APEnable packet: 11 80 00 00 <0|1>."""
    return pad64(bytes([CMD_AP_ENABLE[0], CMD_AP_ENABLE[1], 0x00, 0x00, 1 if enabled else 0]))


def build_get_extend_info() -> bytes:
    """Build GetExtendInfo query packet: 11 14 00 00."""
    return pad64(bytes([CMD_EXTEND_INFO[0], CMD_EXTEND_INFO[1], 0x00, 0x00]))


def build_set_extend_info(info: ExtendInfo) -> bytes:
    """Build SetExtendInfo packet: 11 14 00 01 <29 bytes>."""
    return pad64(bytes([CMD_EXTEND_INFO[0], CMD_EXTEND_INFO[1], 0x00, 0x01]) + info.to_bytes())


def build_set_pc_info(metric: int, value: int) -> bytes:
    """Build SetPCInfo packet verified from SDKDLL.dll 0x10009180."""
    if not 0 <= metric <= 5:
        raise ValueError(f"Metric index must be 0..5, got {metric}")
    cap = 999 if metric == 5 else 100
    clamped = max(0, min(cap, int(value)))
    return pad64(
        bytes(
            [
                CMD_SET_PC_INFO[0],
                CMD_SET_PC_INFO[1],
                metric & 0xFF,
                (metric >> 8) & 0xFF,
                clamped & 0xFF,
                (clamped >> 8) & 0xFF,
            ]
        )
    )


def build_set_volume_info(volume_pct: int) -> bytes:
    """Build SetVolumeInfo packet: 11 83 00 00 <0..100>."""
    vol = max(0, min(100, int(volume_pct)))
    return pad64(bytes([CMD_SET_VOLUME_INFO[0], CMD_SET_VOLUME_INFO[1], 0x00, 0x00, vol]))


def build_set_clock_info(
    dt: datetime,
    is_digital: bool = True,
    is_12hr: bool = False,
) -> bytes:
    """Build SetClockInfo packet: 11 84 00 01 00 00 <m> <d> <H> <M> <S> <digital> <12hr>."""
    return pad64(
        bytes(
            [
                CMD_CLOCK_INFO[0],
                CMD_CLOCK_INFO[1],
                0x00,
                0x01,
                0x00,
                0x00,
                dt.month & 0xFF,
                dt.day & 0xFF,
                dt.hour & 0xFF,
                dt.minute & 0xFF,
                dt.second & 0xFF,
                1 if is_digital else 0,
                1 if is_12hr else 0,
            ]
        )
    )


def build_get_clock_info() -> bytes:
    """Build GetClockInfo packet: 11 84 00 00."""
    return pad64(bytes([CMD_CLOCK_INFO[0], CMD_CLOCK_INFO[1], 0x00, 0x00]))


def build_reset_dock_pic(mask: int = 1) -> bytes:
    """Build ResetMMDockPic packet verified from SDKDLL.dll 0x10009f50: 13 41 00 00 <mask>."""
    return pad64(bytes([CMD_RESET_MMDOCK_PIC[0], CMD_RESET_MMDOCK_PIC[1], 0x00, 0x00, mask & 0xFF]))


def build_set_eq_info(bands: Sequence[int]) -> bytes:
    """Build SetEQInfo packet verified from SDKDLL.dll 0x10009230: 11 82 00 00 <21 bytes>."""
    data = [max(0, min(255, int(v))) for v in list(bands)[:21]]
    if len(data) < 21:
        data.extend([0] * (21 - len(data)))
    return pad64(bytes([CMD_SET_EQ_INFO[0], CMD_SET_EQ_INFO[1], 0x00, 0x00]) + bytes(data))
