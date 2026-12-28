"""Failure handling for picture uploads: recovery, IPC timeouts, and logging."""

from __future__ import annotations

import importlib
import logging
import os
import threading
from pathlib import Path
from typing import Any

import pytest

from everest_basecamp.daemon import service
from everest_basecamp.protocol.constants import DOCK_BANNER_SIZE
from everest_basecamp.protocol.device import EverestDevice
from everest_basecamp.transport.base import MockTransport
from everest_basecamp.transport.hidraw import HidrawTransport

# The package re-exports main(), which hides the module of the same name
cli_main = importlib.import_module("everest_basecamp.cli.main")
BANNER_LEN = DOCK_BANNER_SIZE[0] * DOCK_BANNER_SIZE[1] * 2


class _SimKeyboard(MockTransport):
    """TKL transfer gate: only 1D gets through, feature reports are image data."""

    def __init__(self, stalls: int) -> None:
        super().__init__()
        self.stalls = stalls
        self.length = 0
        self.received = 0
        self.csum = b""
        self.starts = 0
        self.aborts = 0
        self.target = 0
        self.reply = bytes(64)

    def _set_reply(self, *head: int) -> None:
        self.reply = bytes(head) + bytes(64 - len(head))

    def send_command(self, packet: bytes, timeout: float = 0.6) -> bytes:
        if packet[0] == 0x1D:
            self.aborts += 1
            self.length = 0
        elif self.length:
            return b"\xff\xaa" + bytes(62)
        return packet[:2] + bytes(62)

    def set_feature(self, packet: bytes) -> None:
        if self.length:
            if self.stalls and self.received == 64 * 20:
                self._set_reply(0xAA, 0x55, 0x10, 0xFB)
                return
            self.received += 64
            count = self.received.to_bytes(3, "little")
            tail = b""
            if self.received == self.length:
                self.length = 0
                tail = self.csum + b"\xfa"
            self._set_reply(0xAA, 0x55, 0x10, 0xFA, *count, *tail)
            return
        cmd = packet[2]
        assert cmd != 0x7F, "AA 55 7F reboots the keyboard"
        if cmd == 0x21:
            self.target = packet[3]
        if cmd == 0x10:
            self.starts += 1
            if self.starts > 1:
                self.stalls = max(0, self.stalls - 1)
            self.length = int.from_bytes(packet[3:6], "little")
            self.csum = packet[6:8]
            self.received = 0
        self._set_reply(0xAA, 0x55, cmd, 0xFA, self.target if cmd == 0x22 else 0)

    def get_feature(self) -> bytes:
        return self.reply


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("everest_basecamp.protocol.device.time.sleep", lambda _sec: None)


def test_failed_upload_is_aborted_and_retried_once() -> None:
    kbd = _SimKeyboard(stalls=1)
    EverestDevice(kbd).upload_dock_profile_banner(1, b"\x01" * BANNER_LEN)
    assert (kbd.starts, kbd.aborts, kbd.length, kbd.target) == (2, 1, 0, 0)


def test_second_failure_aborts_and_raises() -> None:
    kbd = _SimKeyboard(stalls=9)
    dev = EverestDevice(kbd)
    with pytest.raises(TimeoutError, match="chunk 21/128"):
        dev.upload_dock_profile_banner(1, b"\x01" * BANNER_LEN)
    assert (kbd.starts, kbd.aborts, kbd.length, kbd.target) == (2, 2, 0, 0)
    dev.get_fw_info()


def test_leftover_transfer_is_aborted_on_connect() -> None:
    kbd = _SimKeyboard(stalls=0)
    dev = EverestDevice(kbd)
    assert dev.recover_interrupted_transfer() is False
    assert kbd.aborts == 0
    kbd.length = BANNER_LEN
    assert dev.recover_interrupted_transfer() is True
    assert kbd.aborts == 1


def test_late_reply_to_earlier_command_is_dropped() -> None:
    read_fd, write_fd = os.pipe()
    transport = HidrawTransport()
    transport._fd = write_fd
    try:
        late, right = bytes([0x11, 0x84]) + bytes(62), bytes([0x11, 0x14]) + bytes(62)

        def reply_late() -> None:
            os.read(read_fd, 65)
            transport._replies.put(late)
            transport._replies.put(right)

        worker = threading.Thread(target=reply_late)
        worker.start()
        assert transport.send_command(right, timeout=2.0) == right
        worker.join()
    finally:
        transport._fd = None
        os.close(read_fd)
        os.close(write_fd)


def test_cli_does_not_open_keyboard_when_daemon_is_slow(monkeypatch: pytest.MonkeyPatch) -> None:
    def slow(_req: dict[str, Any]) -> dict[str, Any]:
        raise TimeoutError("timed out")

    def forbidden() -> None:
        raise AssertionError("keyboard opened while the daemon is running")

    monkeypatch.setattr(cli_main, "send_ipc_request", slow)
    monkeypatch.setattr(cli_main, "HidrawTransport", forbidden)
    with pytest.raises(TimeoutError, match="Daemon did not answer"):
        cli_main._dispatch({"cmd": "upload_screensaver"}, direct=False)


@pytest.mark.parametrize(("cmd", "expected"), [("upload_screensaver", 120.0), ("info", 8.0)])
def test_upload_requests_get_longer_timeout(
    cmd: str, expected: float, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[float] = []

    class _Sock:
        def __enter__(self) -> _Sock:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def settimeout(self, value: float) -> None:
            seen.append(value)

        def connect(self, _path: str) -> None:
            return None

        def sendall(self, _data: bytes) -> None:
            return None

        def recv(self, _size: int) -> bytes:
            return b'{"ok": true}\n'

    monkeypatch.setattr(service.socket, "socket", lambda *_args: _Sock())
    assert service.send_ipc_request({"cmd": cmd}, Path("/x"), timeout=8.0) == {"ok": True}
    assert seen == [expected]


def test_daemon_reports_and_logs_upload_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    daemon = service.EverestDaemon(socket_path=tmp_path / "test.sock")

    def fail(*_args: object) -> dict[str, Any]:
        raise RuntimeError("Image checksum mismatch")

    monkeypatch.setattr(daemon, "_ensure_connected", lambda: object())
    monkeypatch.setattr(daemon, "_exec_device_cmd", fail)
    with caplog.at_level(logging.WARNING):
        resp = daemon.handle_request({"cmd": "upload_screensaver"})
    assert resp == {"ok": False, "error": "Image checksum mismatch"}
    assert "upload_screensaver failed" in caplog.text
