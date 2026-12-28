"""Key remapping, shortcuts, macros, and launch content packet builders."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from .constants import (
    CMD_CHANGE_KEY,
    CMD_CHANGE_SHORTCUT,
    CMD_GET_MACRO,
    CMD_LAUNCH_CONTENT,
    CMD_MACRO_DATA,
    CMD_MACRO_HEADER,
    REPORT_SIZE,
    pad64,
)

MOD_CTRL = 1
MOD_SHIFT = 2
MOD_ALT = 4
MOD_WIN = 8

MACRO_MODE_ONCE = 1
MACRO_MODE_TOGGLE = 3
MACRO_MODE_HOLD = 4


@dataclass(frozen=True)
class MacroStep:
    """Single hardware macro event encoded as 4 bytes."""

    key_byte: int
    page: int = 0
    action: int = 1  # 1=down, 2=up (typical HID macro convention)
    delay_ms: int = 10

    def to_bytes(self) -> bytes:
        action_page = ((self.page & 0x0F) << 4) | (self.action & 0x0F)
        delay = max(0, min(0xFFFF, int(self.delay_ms)))
        return bytes([self.key_byte & 0xFF, action_page, delay & 0xFF, (delay >> 8) & 0xFF])


def modifier_mask(
    ctrl: bool = False,
    shift: bool = False,
    alt: bool = False,
    win: bool = False,
) -> int:
    """Compute the Base Camp modifier bitmask."""
    mask = 0
    if ctrl:
        mask |= MOD_CTRL
    if shift:
        mask |= MOD_SHIFT
    if alt:
        mask |= MOD_ALT
    if win:
        mask |= MOD_WIN
    return mask


def build_change_key(src_dll_id: int, value: int) -> bytes:
    """Build ChangeKey packet: 14 20 <src> 00 <val_lo> <val_hi>."""
    if not 0 <= src_dll_id <= 0xFF:
        raise ValueError(f"src_dll_id out of range: {src_dll_id}")
    if not 0 <= value <= 0xFFFF:
        raise ValueError(f"target value out of range: {value}")
    return pad64(
        bytes(
            [
                CMD_CHANGE_KEY[0],
                CMD_CHANGE_KEY[1],
                src_dll_id & 0xFF,
                0x00,
                value & 0xFF,
                (value >> 8) & 0xFF,
            ]
        )
    )


def build_change_shortcut(src_dll_id: int, target_dll_id: int, mods: int) -> bytes:
    """Build ChangeShortcutKey packet: 14 21 <src> 00 <target> <mods>."""
    if not 0 <= src_dll_id <= 0xFF:
        raise ValueError(f"src_dll_id out of range: {src_dll_id}")
    if not 0 <= target_dll_id <= 0xFF:
        raise ValueError(f"target_dll_id out of range: {target_dll_id}")
    return pad64(
        bytes(
            [
                CMD_CHANGE_SHORTCUT[0],
                CMD_CHANGE_SHORTCUT[1],
                src_dll_id & 0xFF,
                0x00,
                target_dll_id & 0xFF,
                mods & 0x0F,
            ]
        )
    )


def build_macro_packets(
    src_dll_id: int,
    steps: Sequence[MacroStep],
    mode: int = MACRO_MODE_ONCE,
    repeats: int = 1,
) -> list[bytes]:
    """Build macro header (14 18) plus data packets (15 <src> <count> <more> ...)."""
    if not steps:
        raise ValueError("Macro must contain at least one step")
    if len(steps) > 1000:
        raise ValueError("Macro exceeds hardware limit of 1000 steps")
    header = pad64(
        bytes(
            [
                CMD_MACRO_HEADER[0],
                CMD_MACRO_HEADER[1],
                mode & 0xFF,
                0x00,
                max(1, min(255, int(repeats))),
            ]
        )
    )
    packets = [header]
    max_per_packet = 15
    for idx in range(0, len(steps), max_per_packet):
        chunk = steps[idx : idx + max_per_packet]
        more = 0 if idx == 0 else 1
        pkt = bytearray(REPORT_SIZE)
        pkt[0] = CMD_MACRO_DATA
        pkt[1] = src_dll_id & 0xFF
        pkt[2] = len(chunk) & 0xFF
        pkt[3] = more
        offset = 4
        for step in chunk:
            pkt[offset : offset + 4] = step.to_bytes()
            offset += 4
        packets.append(bytes(pkt))
    return packets


def build_launch_content_packets(src_dll_id: int, payload: bytes) -> list[bytes]:
    """Build SetLaunchContent packets (17 <src> <len> <step> <up to 60 bytes>)."""
    if not payload:
        raise ValueError("Launch content payload cannot be empty")
    total = len(payload)
    packets: list[bytes] = []
    chunk_size = 60
    for offset in range(0, total, chunk_size):
        chunk = payload[offset : offset + chunk_size]
        if total <= chunk_size:
            step = 0
        elif offset == 0:
            step = 1
        elif offset + chunk_size >= total:
            step = 3
        else:
            step = 2
        pkt = bytearray(REPORT_SIZE)
        pkt[0] = CMD_LAUNCH_CONTENT
        pkt[1] = src_dll_id & 0xFF
        pkt[2] = len(chunk) & 0xFF
        pkt[3] = step
        pkt[4 : 4 + len(chunk)] = chunk
        packets.append(bytes(pkt))
    return packets


def build_get_macro_content(profile: int, matrix_id: int, interval: int = 2) -> bytes:
    """Build GetMacroContent query packet: 11 02 00 01 <profile> <matrix_id> <interval>."""
    return pad64(
        bytes(
            [
                CMD_GET_MACRO[0],
                CMD_GET_MACRO[1],
                0x00,
                0x01,
                profile & 0xFF,
                matrix_id & 0xFF,
                interval & 0xFF,
            ]
        )
    )
