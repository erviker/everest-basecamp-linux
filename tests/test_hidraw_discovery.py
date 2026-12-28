"""Unit tests for Linux sysfs hidraw discovery."""

from __future__ import annotations

from pathlib import Path

from everest_basecamp.transport.hidraw import find_everest_hidraw


def test_find_everest_hidraw_selects_vendor_interface(tmp_path: Path) -> None:
    # Interface 0 (keyboard boot, wrong usage page)
    h3 = tmp_path / "hidraw3" / "device"
    h3.mkdir(parents=True)
    (h3 / "uevent").write_text("HID_ID=0003:00003282:00000001\n", encoding="utf-8")
    (h3 / "report_descriptor").write_bytes(bytes([0x05, 0x01, 0x09, 0x06]))

    # Interface 3 (vendor usage page 0xFF00)
    h6 = tmp_path / "hidraw6" / "device"
    h6.mkdir(parents=True)
    (h6 / "uevent").write_text("HID_ID=0003:00003282:00000001\n", encoding="utf-8")
    (h6 / "report_descriptor").write_bytes(bytes([0x06, 0x00, 0xFF, 0x09, 0x01]))

    found = find_everest_hidraw(tmp_path)
    assert found == Path("/dev/hidraw6")
