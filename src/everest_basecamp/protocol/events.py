"""Parser for asynchronous HID INPUT reports (0x01..0x0A)."""

from __future__ import annotations

from dataclasses import dataclass, field

from .constants import ASYNC_REPORT_MAX, ASYNC_REPORT_MIN

# Verified from SDKDLL.dll embedded button XML (byte = 1 + (code >> 3), bit = code & 7)
DOCK_BUTTON_BITS: tuple[tuple[str, int, int], ...] = (
    ("next", 34, 0),
    ("prev", 34, 1),
    ("play_pause", 34, 3),
    ("mute", 34, 4),
    ("scroll_right", 34, 5),
    ("scroll_left", 34, 6),
    ("menu", 41, 6),
)

SPECIAL_EVENT_BITS: tuple[tuple[str, int, int], ...] = (
    ("change_gamemode", 37, 1),
    ("change_effect", 37, 3),
    ("brightness_up", 37, 6),
    ("brightness_down", 38, 1),
    ("reset_default", 38, 7),
    ("timer_end", 40, 7),
    ("menu_change", 41, 7),
)

# Non-key notification bits excluded when counting typing key presses for APM
_NON_KEY_MASKS: dict[int, int] = {
    37: ~((1 << 1) | (1 << 3) | (1 << 6)) & 0xFF,
    38: ~((1 << 1) | (1 << 7)) & 0xFF,
    39: (~0x3E) & 0xFF,  # Profile 1..5 bits (1..5)
    40: ~(1 << 7) & 0xFF,  # Timer End
    41: ~(1 << 7) & 0xFF,  # MENU Change
}


@dataclass(frozen=True)
class DisplayKeyEvent:
    """Edge event for Numpad display keys D1..D4 (1-indexed)."""

    key_index: int  # 1..4
    pressed: bool


@dataclass(frozen=True)
class DockButtonEvent:
    """Edge event for Media Dock transport keys, dial rotation, or MENU button."""

    name: str
    pressed: bool


@dataclass(frozen=True)
class HardwareEvent:
    """Parsed asynchronous event report from interface 3."""

    report_id: int
    raw: bytes
    display_keys: dict[int, bool]
    dock_edges: list[DockButtonEvent] = field(default_factory=list)
    special_events: list[str] = field(default_factory=list)
    profile_switched: int | None = None
    key_press_count: int = 0


def is_async_event(packet: bytes) -> bool:
    """Return True if packet is an unsolicited event report (0x01..0x0A)."""
    return bool(packet) and ASYNC_REPORT_MIN <= packet[0] <= ASYNC_REPORT_MAX


class EventParser:
    """Stateful parser tracking D1..D4, Media Dock buttons, dial events, and APM presses."""

    def __init__(self) -> None:
        self._last_display: dict[int, bool] = {1: False, 2: False, 3: False, 4: False}
        self._last_report1 = bytearray(64)

    def parse(self, packet: bytes) -> tuple[HardwareEvent, list[DisplayKeyEvent]]:
        """Parse an async input report and return any newly changed D1..D4 edges."""
        if not packet:
            raise ValueError("Empty input report")
        report_id = packet[0]
        display_state = dict(self._last_display)
        edges: list[DisplayKeyEvent] = []
        dock_edges: list[DockButtonEvent] = []
        special_events: list[str] = []
        profile_switched: int | None = None
        key_press_count = 0

        if report_id == 0x01 and len(packet) > 42:
            # Display keys D1..D4 are bits 1..4 of byte 42
            byte42 = packet[42]
            for idx in (1, 2, 3, 4):
                pressed = bool(byte42 & (1 << idx))
                display_state[idx] = pressed
                if pressed != self._last_display[idx]:
                    edges.append(DisplayKeyEvent(key_index=idx, pressed=pressed))
            self._last_display = display_state

            # Media Dock buttons, dial rotation, and MENU button edges
            for name, byte_idx, bit in DOCK_BUTTON_BITS:
                mask = 1 << bit
                cur = bool(packet[byte_idx] & mask)
                prev = bool(self._last_report1[byte_idx] & mask)
                if cur != prev:
                    dock_edges.append(DockButtonEvent(name=name, pressed=cur))

            # Rising-edge hardware status notifications
            for name, byte_idx, bit in SPECIAL_EVENT_BITS:
                mask = 1 << bit
                if (packet[byte_idx] & mask) and not (self._last_report1[byte_idx] & mask):
                    special_events.append(name)

            # Profile 1..5 rising edges (byte 39 bits 1..5)
            for prof in range(1, 6):
                mask = 1 << prof
                if (packet[39] & mask) and not (self._last_report1[39] & mask):
                    profile_switched = prof

            # Count newly pressed key bits for rolling 60s APM counter
            for byte_idx in range(1, min(43, len(packet))):
                diff = packet[byte_idx] & ~self._last_report1[byte_idx]
                diff &= _NON_KEY_MASKS.get(byte_idx, 0xFF)
                if diff:
                    key_press_count += diff.bit_count()

            copy_len = min(len(packet), len(self._last_report1))
            self._last_report1[:copy_len] = packet[:copy_len]

        return (
            HardwareEvent(
                report_id=report_id,
                raw=bytes(packet),
                display_keys=display_state,
                dock_edges=dock_edges,
                special_events=special_events,
                profile_switched=profile_switched,
                key_press_count=key_press_count,
            ),
            edges,
        )
