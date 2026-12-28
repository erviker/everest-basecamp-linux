"""Unit tests for EverestDevice high-level facade and keymap integrity."""

from __future__ import annotations

import struct

import pytest

from everest_basecamp.data import load_functions, load_keymap
from everest_basecamp.protocol.device import DeviceCommandError, EverestDevice
from everest_basecamp.protocol.dock import ExtendInfo
from everest_basecamp.protocol.lighting import Effect, LightingSpec
from everest_basecamp.transport.base import MockTransport


def test_keymap_data_integrity() -> None:
    no_keys = load_keymap("iso_no")
    ansi_keys = load_keymap("ansi")
    assert len(no_keys) >= 126
    assert len(ansi_keys) >= 126

    # Ensure ISO Norwegian matrix IDs have zero collisions across physical keys
    phys_no = [k for k in no_keys if k["physical"] and k["matrix_id"] < 126]
    mats = [k["matrix_id"] for k in phys_no]
    assert len(mats) == len(set(mats))
    labels = {k["label"] for k in phys_no}
    assert {"Æ", "Ø", "Å", "<", "§", "D1", "D2", "D3", "D4"}.issubset(labels)

    funcs = load_functions()
    assert funcs["media"]["play_pause"] == 183
    assert funcs["modifiers"]["ctrl"] == 1

    # Verify Play/Pause matrix_id fix (183 -> 26) in both keymaps
    for km in (no_keys, ansi_keys):
        pp = [k for k in km if k["dll_id"] == 183]
        assert len(pp) == 1 and pp[0]["matrix_id"] == 26
        phys = [k for k in km if k["physical"] and k["matrix_id"] < 126]
        assert len([k["matrix_id"] for k in phys]) == len({k["matrix_id"] for k in phys})


def test_device_info_and_lighting_preview() -> None:
    fw_reply = bytearray(64)
    struct.pack_into("<HHBBBB", fw_reply, 4, 0x0041, 0, 6, 1, 1, 0)

    ext = ExtendInfo(dock_plug=1, numpad_plug=1, dock_menu_index=97, screensaver_time=60)
    ext_reply = b"\x11\x14\x00\x00" + ext.to_bytes()

    layout_reply = bytearray(64)
    layout_reply[4] = 1

    mock = MockTransport(command_replies=[bytes(fw_reply), ext_reply, bytes(layout_reply)])
    with mock:
        dev = EverestDevice(mock)
        info = dev.get_full_info()
        assert info["fw_version"] == "0x0041"
        assert info["profile_count"] == 5
        assert info["dock_connected"] is True
        assert info["dock_menu_name"] == "pc_info_cpu"
        assert info["dock_menus"]["clock"] is True
        assert info["numpad_connected"] is True

        dev.apply_lighting(LightingSpec(effect=Effect.STATIC, brightness=50), save_flash=False)
        # Ensure SaveFlash (13 55) was NOT sent
        assert not any(pkt[:2] == bytes([0x13, 0x55]) for pkt in mock.sent_commands)

        dev.reset_dock_screensaver(1)
        assert mock.sent_commands[-1][:5] == bytes([0x13, 0x41, 0x00, 0x00, 0x01])
        dev.set_eq_info([1, 2, 3])
        assert mock.sent_commands[-1][:7] == bytes([0x11, 0x82, 0x00, 0x00, 1, 2, 3])


def test_device_rejects_ff_aa() -> None:
    mock = MockTransport(command_replies=[bytes([0xFF, 0xAA])])
    with mock:
        dev = EverestDevice(mock)
        with pytest.raises(DeviceCommandError):
            dev.get_fw_info()
