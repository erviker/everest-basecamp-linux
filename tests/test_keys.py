"""Unit tests for key remapping, shortcuts, macros, and launch payloads."""

from __future__ import annotations

import pytest

from everest_basecamp.protocol.keys import (
    MACRO_MODE_ONCE,
    MacroStep,
    build_change_key,
    build_change_shortcut,
    build_launch_content_packets,
    build_macro_packets,
    modifier_mask,
)


def test_change_key_and_shortcut() -> None:
    pkt = build_change_key(30, 304)  # Caps Lock -> Scroll up (0x0130)
    assert len(pkt) == 64
    assert pkt[:6] == bytes([0x14, 0x20, 30, 0, 0x30, 0x01])

    mods = modifier_mask(ctrl=True, shift=True)
    sc = build_change_shortcut(30, 48, mods)
    assert len(sc) == 64
    assert sc[:6] == bytes([0x14, 0x21, 30, 0, 48, 3])


def test_macro_chunking() -> None:
    steps = [MacroStep(key_byte=4 + (i % 20), page=0, action=1, delay_ms=25) for i in range(18)]
    pkts = build_macro_packets(170, steps, mode=MACRO_MODE_ONCE, repeats=2)
    assert len(pkts) == 3  # 1 header + 15 + 3
    assert pkts[0][:5] == bytes([0x14, 0x18, 1, 0, 2])
    assert pkts[1][:4] == bytes([0x15, 170, 15, 0])
    assert pkts[1][4:8] == bytes([4, 1, 25, 0])
    assert pkts[2][:4] == bytes([0x15, 170, 3, 1])

    with pytest.raises(ValueError):
        build_macro_packets(170, [])


def test_launch_content_chunking() -> None:
    small = build_launch_content_packets(170, b"\x01hello")
    assert len(small) == 1
    assert small[0][:4] == bytes([0x17, 170, 6, 0])
    assert small[0][4:10] == b"\x01hello"

    large = build_launch_content_packets(170, b"x" * 130)
    assert len(large) == 3
    assert large[0][2:4] == bytes([60, 1])
    assert large[1][2:4] == bytes([60, 2])
    assert large[2][2:4] == bytes([10, 3])
