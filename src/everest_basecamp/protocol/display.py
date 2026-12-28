"""Image conversion and feature report upload protocol for D1-D4 and Media Dock."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from PIL import Image, ImageDraw, ImageFont

from .constants import (
    CMD_DISPLAY_KEY_PIC,
    DISPLAY_KEY_SIZE,
    DOCK_BANNER_SIZE,
    DOCK_SCREENSAVER_SIZE,
    REPORT_SIZE,
    STATUS_BUSY,
    STATUS_ERROR,
    STATUS_OK_FA,
    STATUS_OK_FC,
    TARGET_DOCK_PIC,
    TARGET_KEYBOARD,
    TARGET_NUMPAD_PIC,
    pad64,
)

# Feature report transfer interface signatures
SetFeatureFn = Callable[[bytes], None]
GetFeatureFn = Callable[[], bytes]


def image_to_rgb565_le(img: Image.Image, size: tuple[int, int]) -> bytes:
    """Resize an image to ``size`` and encode as RGB565 little endian bytes."""
    resized = img.convert("RGB").resize(size, Image.Resampling.LANCZOS)
    raw_rgb = resized.tobytes()
    out = bytearray(size[0] * size[1] * 2)
    dst = 0
    for i in range(0, len(raw_rgb), 3):
        r = raw_rgb[i] >> 3
        g = raw_rgb[i + 1] >> 2
        b = raw_rgb[i + 2] >> 3
        val = (r << 11) | (g << 5) | b
        out[dst] = val & 0xFF
        out[dst + 1] = (val >> 8) & 0xFF
        dst += 2
    return bytes(out)


def load_image_rgb565_le(path: str | Path, size: tuple[int, int]) -> bytes:
    """Open an image file and convert it to RGB565 little endian."""
    with Image.open(path) as img:
        return image_to_rgb565_le(img, size)


def render_badge_image(
    text: str,
    bg_color: tuple[int, int, int] = (20, 28, 42),
    fg_color: tuple[int, int, int] = (235, 245, 255),
    accent_color: tuple[int, int, int] = (0, 170, 255),
    size: tuple[int, int] = DISPLAY_KEY_SIZE,
) -> Image.Image:
    """Generate a clean original badge image with text for a display key."""
    img = Image.new("RGB", size, bg_color)
    draw = ImageDraw.Draw(img)
    w, h = size
    # Subtle rounded border accent
    draw.rounded_rectangle((2, 2, w - 3, h - 3), radius=10, outline=accent_color, width=2)
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 18)
    except OSError:
        font = ImageFont.load_default()
    label = text.strip()[:8] or "KEY"
    bbox = draw.textbbox((0, 0), label, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    draw.text(((w - tw) / 2, (h - th) / 2 - bbox[1]), label, fill=fg_color, font=font)
    return img


def render_banner_image(
    text: str,
    bg_color: tuple[int, int, int] = (15, 23, 42),
    fg_color: tuple[int, int, int] = (235, 245, 255),
    accent_color: tuple[int, int, int] = (0, 170, 255),
    size: tuple[int, int] = DOCK_BANNER_SIZE,
) -> Image.Image:
    """Generate a crisp 128x32 Media Dock profile banner image."""
    img = Image.new("RGB", size, bg_color)
    draw = ImageDraw.Draw(img)
    w, h = size
    draw.rectangle((0, 0, 3, h - 1), fill=accent_color)
    draw.rectangle((0, h - 2, w - 1, h - 1), fill=accent_color)
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 14)
    except OSError:
        font = ImageFont.load_default()
    label = text.strip()[:16] or "PROFILE"
    bbox = draw.textbbox((0, 0), label, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    draw.text(((w - tw) / 2 + 2, (h - th) / 2 - bbox[1] - 1), label, fill=fg_color, font=font)
    return img


def checksum16(payload: bytes) -> int:
    """Compute the 16 bit byte sum checksum used by StartPicUpdate."""
    return sum(payload) & 0xFFFF


def build_select_target(target: int) -> bytes:
    """Build AA 55 21 <target> feature report (64 bytes)."""
    return pad64(bytes([0xAA, 0x55, 0x21, target & 0xFF]))


def build_get_device_info_feature() -> bytes:
    """Build AA 55 80 feature report (64 bytes)."""
    return pad64(bytes([0xAA, 0x55, 0x80]))


def build_query_pic_status() -> bytes:
    """Build AA 55 22 feature report (64 bytes)."""
    return pad64(bytes([0xAA, 0x55, 0x22]))


def build_start_pic_update(
    payload_len: int,
    csum: int,
    sub_item: int,
    pic_slot: int,
) -> bytes:
    """Build AA 55 10 image transfer header feature report (64 bytes).

    Verified from SDKDLL.dll 0x1000c4b0:
      [0..2]   AA 55 10
      [3..5]   data length (24 bit LE)
      [6..7]   16 bit checksum (LE)
      [8..9]   target sub item (uint16 LE, 0..3 for D1..D4)
      [10]     00
      [11..13] target pic slot (24 bit LE, 1 for screensaver, 1..5 for profile)
    """
    return pad64(
        bytes(
            [
                0xAA,
                0x55,
                0x10,
                payload_len & 0xFF,
                (payload_len >> 8) & 0xFF,
                (payload_len >> 16) & 0xFF,
                csum & 0xFF,
                (csum >> 8) & 0xFF,
                sub_item & 0xFF,
                (sub_item >> 8) & 0xFF,
                0x00,
                pic_slot & 0xFF,
                (pic_slot >> 8) & 0xFF,
                (pic_slot >> 16) & 0xFF,
            ]
        )
    )


def build_set_display_key_pic(d1: int, d2: int, d3: int, d4: int) -> bytes:
    """Build SetDisplayKeyPic packet: 1C 00 00 00 <d1> <d2> <d3> <d4>."""
    return pad64(
        bytes([CMD_DISPLAY_KEY_PIC, 0x00, 0x00, 0x00, d1 & 0xFF, d2 & 0xFF, d3 & 0xFF, d4 & 0xFF])
    )


def build_get_display_key_pic() -> bytes:
    """Build GetDisplayKeyPic packet: 1C 00 00 01."""
    return pad64(bytes([CMD_DISPLAY_KEY_PIC, 0x00, 0x00, 0x01]))


def chunk_payload(payload: bytes, chunk_size: int = REPORT_SIZE) -> list[bytes]:
    """Split binary image data into 64 byte feature report packets."""
    chunks: list[bytes] = []
    for offset in range(0, len(payload), chunk_size):
        chunks.append(pad64(payload[offset : offset + chunk_size]))
    return chunks


def upload_rgb565_image(
    set_feature: SetFeatureFn,
    get_feature: GetFeatureFn,
    payload: bytes,
    target_dev: int,
    pic_slot: int,
    sub_item: int = 0,
    max_retries: int = 20,
    sleep_fn: Optional[Callable[[float], None]] = None,
) -> None:
    """Execute the full StartPicUpdate feature report transfer sequence.

    ``target_dev`` is 0 for Media Dock or 1 for Numpad display keys (D1..D4).
    ``pic_slot`` is 1 for dock screensaver (240x204), 2..6 for banner (128x32),
    or 1..5 for display key profile slot (72x72).
    """
    expected_len: int
    if target_dev == 0:
        expected_size = DOCK_SCREENSAVER_SIZE if pic_slot == 1 else DOCK_BANNER_SIZE
        select_target = TARGET_DOCK_PIC
    elif target_dev == 1:
        expected_size = DISPLAY_KEY_SIZE
        select_target = TARGET_NUMPAD_PIC
    else:
        raise ValueError(f"Unsupported target_dev: {target_dev}")

    expected_len = expected_size[0] * expected_size[1] * 2
    if len(payload) != expected_len:
        raise ValueError(f"Payload length {len(payload)} does not match expected {expected_len}")

    def _wait_status(expected_cmd: int | None = None) -> int:
        for _ in range(max_retries):
            reply = get_feature()
            status = reply[2] if len(reply) > 2 else 0
            if expected_cmd is not None and len(reply) > 1 and reply[1] != expected_cmd:
                status = STATUS_BUSY
            if status in (STATUS_OK_FA, STATUS_OK_FC):
                return status
            if status == STATUS_ERROR:
                raise RuntimeError(f"Device rejected image transfer (status 0x{status:02X})")
            if sleep_fn is not None:
                sleep_fn(0.02)
        raise TimeoutError("Timed out waiting for image transfer ACK from keyboard")

    csum = checksum16(payload)
    if csum == 0:
        mutable = bytearray(payload)
        mutable[0] = 1
        payload = bytes(mutable)
        csum = 1

    try:
        set_feature(build_select_target(select_target))
        _wait_status(0x21)
        set_feature(build_start_pic_update(len(payload), csum, sub_item, pic_slot))
        _wait_status(0x10)
        for chunk in chunk_payload(payload):
            for attempt in range(max_retries):
                set_feature(chunk)
                reply = get_feature()
                status = reply[2] if len(reply) > 2 else 0
                if status in (STATUS_OK_FA, STATUS_OK_FC):
                    break
                if status == STATUS_ERROR:
                    raise RuntimeError("Device reported 0xFE error during image chunk upload")
                if attempt == max_retries - 1:
                    raise TimeoutError("Device remained busy (0xFB) during image chunk upload")
                if sleep_fn is not None:
                    sleep_fn(0.02)
    finally:
        set_feature(build_select_target(TARGET_KEYBOARD))
