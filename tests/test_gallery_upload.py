"""Header bytes and argument checks for shared gallery uploads."""

from __future__ import annotations

import pytest
from test_upload_recovery import _SimKeyboard

from everest_basecamp.protocol.device import EverestDevice

PAYLOAD = b"\x01" * (72 * 72 * 2)


class _RecordingKeyboard(_SimKeyboard):
    """Simulated keyboard that also keeps every StartPicUpdate header."""

    def __init__(self) -> None:
        super().__init__(stalls=0)
        self.headers: list[bytes] = []

    def set_feature(self, packet: bytes) -> None:
        if not self.length and packet[2] == 0x10:
            self.headers.append(packet)
        super().set_feature(packet)


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("everest_basecamp.protocol.device.time.sleep", lambda _sec: None)


@pytest.mark.parametrize("index", [0, 6, 29])
def test_gallery_upload_header(index: int) -> None:
    kbd = _RecordingKeyboard()
    EverestDevice(kbd).upload_gallery_image(index, PAYLOAD)
    length, checksum = (72 * 72 * 2).to_bytes(3, "little"), sum(PAYLOAD).to_bytes(2, "little")
    expected = b"\xaa\x55\x10" + length + checksum + bytes([0, 0, 3, index, 0])
    assert [header[:13] for header in kbd.headers] == [expected]
    assert kbd.target == 0


@pytest.mark.parametrize("index", [-1, 30])
def test_gallery_index_is_checked_before_anything_is_sent(index: int) -> None:
    kbd = _RecordingKeyboard()
    with pytest.raises(ValueError, match="0..29"):
        EverestDevice(kbd).upload_gallery_image(index, PAYLOAD)
    assert kbd.headers == []


def test_profile_upload_still_uses_profile_mode() -> None:
    kbd = _RecordingKeyboard()
    EverestDevice(kbd).upload_display_key_image(3, PAYLOAD, profile=2)
    assert kbd.headers[0][10:13] == bytes([2, 2, 2])
