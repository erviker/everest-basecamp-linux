"""Linux hidraw transport with auto-discovery and background reader thread."""

from __future__ import annotations

import errno
import fcntl
import os
import queue
import select
import threading
import time
from pathlib import Path
from typing import Optional

from ..protocol.constants import (
    HIDRAW_REPORT_SIZE,
    REPLY_ERROR_HEADER,
    REPORT_SIZE,
    TIMEOUT_DEFAULT,
    USB_PID,
    USB_VID,
)
from ..protocol.events import is_async_event
from .base import EventCallback, HidTransport, TransportError

# Vendor usage page 0xFF00 prefix in HID report descriptor: 06 00 ff
VENDOR_DESCRIPTOR_PREFIX = bytes((0x06, 0x00, 0xFF))
TARGET_HID_ID = f"HID_ID=0003:{USB_VID:08X}:{USB_PID:08X}"


def _ioc(direction: int, ioc_type: int, nr: int, size: int) -> int:
    return (direction << 30) | (size << 16) | (ioc_type << 8) | nr


HIDIOCSFEATURE_65 = _ioc(3, ord("H"), 0x06, HIDRAW_REPORT_SIZE)
HIDIOCGFEATURE_65 = _ioc(3, ord("H"), 0x07, HIDRAW_REPORT_SIZE)


def find_everest_hidraw(sysfs_root: Path = Path("/sys/class/hidraw")) -> Optional[Path]:
    """Locate the Mountain Everest Max vendor interface (usage page 0xFF00)."""
    if not sysfs_root.exists():
        return None
    for entry in sorted(sysfs_root.iterdir()):
        if not entry.name.startswith("hidraw"):
            continue
        uevent_path = entry / "device" / "uevent"
        desc_path = entry / "device" / "report_descriptor"
        try:
            uevent = uevent_path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if TARGET_HID_ID not in uevent.upper():
            continue
        try:
            desc = desc_path.read_bytes()
        except OSError:
            continue
        if desc.startswith(VENDOR_DESCRIPTOR_PREFIX):
            return Path("/dev") / entry.name
    return None


class HidrawTransport(HidTransport):
    """Direct Linux /dev/hidrawX transport using 65 byte report framing."""

    def __init__(self, device_path: Optional[Path] = None) -> None:
        self._requested_path = device_path
        self.device_path: Optional[Path] = None
        self._fd: Optional[int] = None
        self._io_lock = threading.Lock()
        self._cmd_lock = threading.Lock()
        self._replies: queue.Queue[bytes] = queue.Queue()
        self._stop_event = threading.Event()
        self._reader_thread: Optional[threading.Thread] = None
        self._event_cb: Optional[EventCallback] = None

    @property
    def is_open(self) -> bool:
        return self._fd is not None

    def set_event_callback(self, callback: Optional[EventCallback]) -> None:
        self._event_cb = callback

    def open(self) -> None:
        if self._fd is not None:
            return
        path = self._requested_path or find_everest_hidraw()
        if path is None:
            raise TransportError(
                "Mountain Everest Max (3282:0001, usage page 0xFF00) was not found in /sys/class/hidraw"
            )
        try:
            fd = os.open(str(path), os.O_RDWR | os.O_NONBLOCK)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EPERM):
                raise TransportError(
                    f"Permission denied opening {path}. Enable the NixOS udev rule for 3282:0001 "
                    '(SUBSYSTEM=="hidraw", ATTRS{idVendor}=="3282", ATTRS{idProduct}=="0001", '
                    'MODE="0660", GROUP="users", TAG+="uaccess").'
                ) from exc
            raise TransportError(f"Failed to open {path}: {exc}") from exc
        self._fd = fd
        self.device_path = path
        self._stop_event.clear()
        self._drain_replies()
        self._reader_thread = threading.Thread(target=self._reader_loop, daemon=True)
        self._reader_thread.start()

    def close(self) -> None:
        self._stop_event.set()
        if self._reader_thread is not None:
            self._reader_thread.join(timeout=1.0)
            self._reader_thread = None
        with self._io_lock:
            if self._fd is not None:
                try:
                    os.close(self._fd)
                except OSError:
                    pass
                self._fd = None

    def _drain_replies(self) -> None:
        while True:
            try:
                self._replies.get_nowait()
            except queue.Empty:
                break

    def _reader_loop(self) -> None:
        while not self._stop_event.is_set():
            fd = self._fd
            if fd is None:
                break
            try:
                readable, _, _ = select.select([fd], [], [], 0.1)
            except (OSError, ValueError):
                break
            if not readable:
                continue
            try:
                raw = os.read(fd, HIDRAW_REPORT_SIZE)
            except BlockingIOError:
                continue
            except OSError:
                break
            if not raw:
                continue
            payload = raw[1:] if len(raw) == HIDRAW_REPORT_SIZE and raw[0] == 0x00 else raw
            if len(payload) < REPORT_SIZE:
                payload = payload + b"\x00" * (REPORT_SIZE - len(payload))
            payload = payload[:REPORT_SIZE]
            if is_async_event(payload):
                cb = self._event_cb
                if cb is not None:
                    try:
                        cb(payload)
                    except Exception:
                        pass
            else:
                self._replies.put(payload)

    def send_command(self, packet: bytes, timeout: float = TIMEOUT_DEFAULT) -> bytes:
        if len(packet) != REPORT_SIZE:
            raise ValueError(f"Expected {REPORT_SIZE} byte packet, got {len(packet)}")
        with self._cmd_lock:
            self._drain_replies()
            with self._io_lock:
                fd = self._fd
                if fd is None:
                    raise TransportError("HID transport is not open")
                frame = b"\x00" + packet
                try:
                    written = os.write(fd, frame)
                except OSError as exc:
                    raise TransportError(f"HID write failed on {self.device_path}: {exc}") from exc
                if written != HIDRAW_REPORT_SIZE:
                    raise TransportError(f"Short HID write: {written}/{HIDRAW_REPORT_SIZE}")

            deadline = time.monotonic() + timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(
                        f"Timed out after {timeout:.2f}s waiting for reply to {packet[:2].hex(' ')}"
                    )
                try:
                    reply = self._replies.get(timeout=remaining)
                    # Firmware echoes the command. Drop late replies to earlier commands.
                    if reply[:2] == packet[:2] or reply.startswith(REPLY_ERROR_HEADER):
                        return reply
                except queue.Empty as exc:
                    raise TimeoutError(
                        f"Timed out after {timeout:.2f}s waiting for reply to {packet[:2].hex(' ')}"
                    ) from exc

    def set_feature(self, packet: bytes) -> None:
        if len(packet) != REPORT_SIZE:
            raise ValueError(f"Expected {REPORT_SIZE} byte feature packet, got {len(packet)}")
        with self._io_lock:
            fd = self._fd
            if fd is None:
                raise TransportError("HID transport is not open")
            buf = bytearray(b"\x00" + packet)
            try:
                fcntl.ioctl(fd, HIDIOCSFEATURE_65, buf, True)
            except OSError as exc:
                raise TransportError(f"HIDIOCSFEATURE failed: {exc}") from exc

    def get_feature(self) -> bytes:
        with self._io_lock:
            fd = self._fd
            if fd is None:
                raise TransportError("HID transport is not open")
            buf = bytearray(HIDRAW_REPORT_SIZE)
            try:
                fcntl.ioctl(fd, HIDIOCGFEATURE_65, buf, True)
            except OSError as exc:
                raise TransportError(f"HIDIOCGFEATURE failed: {exc}") from exc
            return bytes(buf[1:HIDRAW_REPORT_SIZE])
