"""Unit tests for RGB565 image encoding and StartPicUpdate transfer sequence."""

from __future__ import annotations

from PIL import Image

from everest_basecamp.protocol.constants import (
    DISPLAY_KEY_SIZE,
    DOCK_BANNER_SIZE,
    DOCK_SCREENSAVER_SIZE,
)
from everest_basecamp.protocol.display import (
    BADGE_ICONS,
    BADGE_STYLES,
    build_start_pic_update,
    checksum16,
    image_to_rgb565_le,
    render_badge_image,
    render_banner_image,
    upload_rgb565_image,
)


def test_rgb565_primary_colors() -> None:
    red = Image.new("RGB", (2, 2), (255, 0, 0))
    data = image_to_rgb565_le(red, (2, 2))
    assert data == bytes([0x00, 0xF8]) * 4

    green = Image.new("RGB", (1, 1), (0, 255, 0))
    assert image_to_rgb565_le(green, (1, 1)) == bytes([0xE0, 0x07])

    blue = Image.new("RGB", (1, 1), (0, 0, 255))
    assert image_to_rgb565_le(blue, (1, 1)) == bytes([0x1F, 0x00])


def test_badge_image_and_start_header() -> None:
    img = render_badge_image("OBS")
    payload = image_to_rgb565_le(img, DISPLAY_KEY_SIZE)
    assert len(payload) == 72 * 72 * 2

    hdr = build_start_pic_update(len(payload), checksum16(payload), sub_item=2, pic_slot=1)
    assert len(hdr) == 64
    assert hdr[:3] == bytes([0xAA, 0x55, 0x10])
    assert int.from_bytes(hdr[3:6], "little") == 10368
    assert hdr[8:13] == bytes([0x00, 0x00, 0x02, 0x01, 0x02])


def _ack_cmd(cmd: int, status: int = 0xFA, extra: bytes = b"") -> bytes:
    raw = bytes([0xAA, 0x55, cmd, status]) + extra
    return raw + b"\x00" * (64 - len(raw))


def test_upload_retries_on_busy_and_resets_target() -> None:
    payload = bytes([0x1F, 0x00]) * (72 * 72)
    csum = checksum16(payload)
    sent: list[bytes] = []
    # Return OK for select(0x21), query(0x22 target=4), start(0x10), BUSY once on chunk 1,
    # short byte counter once on chunk 1, then FC for middle chunks and FA+csum+FA on final chunk.
    total_chunks = len(payload) // 64
    replies: list[bytes] = [
        _ack_cmd(0x21, 0xFA),
        _ack_cmd(0x22, 0xFA, bytes([4])),
        _ack_cmd(0x10, 0xFA),
        bytes([0xAA, 0x55, 0x10, 0xFB]) + b"\x00" * 60,
        bytes([0xAA, 0x55, 0x10, 0xFA, 0x00, 0x00, 0x00]) + b"\x00" * 57,
    ]
    for _idx in range(total_chunks - 1):
        replies.append(bytes([0xAA, 0x55, 0x10, 0xFC]) + b"\x00" * 60)
    replies.append(
        bytes([0xAA, 0x55, 0x10, 0xFA])
        + len(payload).to_bytes(3, "little")
        + csum.to_bytes(2, "little")
        + bytes([0xFA])
        + b"\x00" * 54
    )

    def set_f(pkt: bytes) -> None:
        sent.append(pkt)

    def get_f() -> bytes:
        return replies.pop(0)

    upload_rgb565_image(set_f, get_f, payload, target_dev=1, pic_slot=1, sub_item=0)
    # First packet selects Numpad pic flash (target 4)
    assert sent[0][:4] == bytes([0xAA, 0x55, 0x21, 4])
    # Second packet queries status (0x22)
    assert sent[1][:3] == bytes([0xAA, 0x55, 0x22])
    # Third packet is StartPicUpdate header matching 0x1000c2a0
    assert sent[2][:3] == bytes([0xAA, 0x55, 0x10])
    assert sent[2][8:13] == bytes([0x00, 0x00, 0x02, 0x01, 0x00])
    # Last packet restores keyboard target (0)
    assert sent[-1][:4] == bytes([0xAA, 0x55, 0x21, 0])
    # Expected chunks = 162, plus 2 retries (busy + short rx) = 164 chunk sends
    assert len(sent) == 3 + (total_chunks + 2) + 1

    # Dock screensaver size check
    ss = bytes([0x00, 0x00]) * (DOCK_SCREENSAVER_SIZE[0] * DOCK_SCREENSAVER_SIZE[1])
    assert len(ss) == 97920


def test_render_and_upload_dock_profile_banner() -> None:
    banner = render_banner_image("WORK")
    payload = image_to_rgb565_le(banner, DOCK_BANNER_SIZE)
    assert len(payload) == 128 * 32 * 2

    sent: list[bytes] = []
    replies: list[bytes] = [
        _ack_cmd(0x21, 0xFA),
        _ack_cmd(0x22, 0xFA, bytes([3])),
        _ack_cmd(0x10, 0xFA),
    ]

    def set_f(pkt: bytes) -> None:
        sent.append(pkt)

    def get_f() -> bytes:
        return replies.pop(0) if replies else bytes([0xAA, 0x55, 0x10, 0xFC]) + b"\x00" * 60

    upload_rgb565_image(set_f, get_f, payload, target_dev=0, pic_slot=2, sub_item=0)
    assert sent[0][:4] == bytes([0xAA, 0x55, 0x21, 3])  # Dock pic target
    assert sent[2][8:13] == bytes([0x00, 0x00, 0x02, 0x02, 0x00])  # Profile 1 banner slot
    assert sent[-1][:4] == bytes([0xAA, 0x55, 0x21, 0])


def test_badge_styles_icons_and_multiline() -> None:
    for style in BADGE_STYLES:
        img = render_badge_image(
            "LOCK\nPC",
            bg_color=(22, 22, 25),
            fg_color=(236, 236, 239),
            accent_color=(217, 119, 36),
            style=style,
            icon="lock",
        )
        assert img.size == DISPLAY_KEY_SIZE
        assert img.mode == "RGB"
        assert len(image_to_rgb565_le(img, DISPLAY_KEY_SIZE)) == 72 * 72 * 2

    for icon in BADGE_ICONS:
        img = render_badge_image("", style="framed", icon=icon)
        assert img.size == DISPLAY_KEY_SIZE
        assert len(image_to_rgb565_le(img, DISPLAY_KEY_SIZE)) == 72 * 72 * 2

    # Two-line pipe separator and unknown style fallback stay safe
    pipe_img = render_badge_image("MIC|MUTE", style="unknown_style", icon="mic")
    assert pipe_img.size == DISPLAY_KEY_SIZE
    assert len(image_to_rgb565_le(pipe_img, DISPLAY_KEY_SIZE)) == 72 * 72 * 2
