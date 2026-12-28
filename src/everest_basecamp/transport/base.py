"""Abstract HID transport interface and in-memory MockTransport for tests."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Callable, Optional

from ..protocol.constants import REPORT_SIZE, TIMEOUT_DEFAULT, pad64

EventCallback = Callable[[bytes], None]


class TransportError(OSError):
    """Raised on HID discovery, permission, or I/O failures."""


class HidTransport(ABC):
    """Abstract 64 byte report transport for the Mountain Everest Max."""

    @abstractmethod
    def open(self) -> None:
        """Open the underlying HID interface."""

    @abstractmethod
    def close(self) -> None:
        """Close the underlying HID interface."""

    @abstractmethod
    def send_command(self, packet: bytes, timeout: float = TIMEOUT_DEFAULT) -> bytes:
        """Write a 64 byte output report and wait for the 64 byte reply."""

    @abstractmethod
    def set_feature(self, packet: bytes) -> None:
        """Send a 64 byte feature report."""

    @abstractmethod
    def get_feature(self) -> bytes:
        """Receive a 64 byte feature report."""

    @abstractmethod
    def set_event_callback(self, callback: Optional[EventCallback]) -> None:
        """Register callback invoked for unsolicited async input reports."""

    @property
    @abstractmethod
    def is_open(self) -> bool:
        """Return True when the transport handle is currently open."""

    def __enter__(self) -> "HidTransport":
        self.open()
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()


class MockTransport(HidTransport):
    """In-memory mock transport that logs sent packets and replays scripted replies."""

    def __init__(
        self,
        command_replies: Optional[list[bytes]] = None,
        feature_replies: Optional[list[bytes]] = None,
    ) -> None:
        self._open = False
        self.sent_commands: list[bytes] = []
        self.sent_features: list[bytes] = []
        self.command_replies: list[bytes] = list(command_replies or [])
        self.feature_replies: list[bytes] = list(feature_replies or [])
        self._event_cb: Optional[EventCallback] = None

    def open(self) -> None:
        self._open = True

    def close(self) -> None:
        self._open = False

    @property
    def is_open(self) -> bool:
        return self._open

    def send_command(self, packet: bytes, timeout: float = TIMEOUT_DEFAULT) -> bytes:
        del timeout
        if len(packet) != REPORT_SIZE:
            raise ValueError(f"Expected {REPORT_SIZE} byte packet, got {len(packet)}")
        self.sent_commands.append(bytes(packet))
        if self.command_replies:
            return pad64(self.command_replies.pop(0))
        # Echo command header as generic ACK
        return pad64(packet[:4])

    def set_feature(self, packet: bytes) -> None:
        if len(packet) != REPORT_SIZE:
            raise ValueError(f"Expected {REPORT_SIZE} byte feature packet, got {len(packet)}")
        self.sent_features.append(bytes(packet))

    def get_feature(self) -> bytes:
        if self.feature_replies:
            return pad64(self.feature_replies.pop(0))
        return pad64(bytes([0xAA, 0x55, 0xFA]))

    def set_event_callback(self, callback: Optional[EventCallback]) -> None:
        self._event_cb = callback

    def inject_event(self, report: bytes) -> None:
        if self._event_cb is not None:
            self._event_cb(pad64(report))
