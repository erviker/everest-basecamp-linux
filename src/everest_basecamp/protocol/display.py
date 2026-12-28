"""Image conversion and feature report upload protocol for D1-D4 and Media Dock."""

from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path
from typing import Callable, Optional

from PIL import Image, ImageDraw, ImageFont

log = logging.getLogger(__name__)

_CACHED_BOLD_FONT_PATH: Optional[str] = None
_FONT_SEARCHED = False


def _load_bold_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    global _CACHED_BOLD_FONT_PATH, _FONT_SEARCHED
    if not _FONT_SEARCHED:
        _FONT_SEARCHED = True
        for candidate in (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
        ):
            if Path(candidate).is_file():
                _CACHED_BOLD_FONT_PATH = candidate
                break
        if _CACHED_BOLD_FONT_PATH is None and shutil.which("fc-match"):
            try:
                out = subprocess.check_output(
                    ["fc-match", "-f", "%{file}", "DejaVu Sans:style=Bold"],
                    text=True,
                    timeout=1.5,
                ).strip()
                if out and Path(out).is_file():
                    _CACHED_BOLD_FONT_PATH = out
            except (OSError, subprocess.SubprocessError):
                pass
    if _CACHED_BOLD_FONT_PATH:
        try:
            return ImageFont.truetype(_CACHED_BOLD_FONT_PATH, size)
        except OSError:
            pass
    return ImageFont.load_default()


from .constants import (
    CMD_DISPLAY_KEY_PIC,
    CMD_EXIT_PIC_MODE,
    DISPLAY_KEY_SIZE,
    DOCK_BANNER_SIZE,
    DOCK_SCREENSAVER_SIZE,
    GALLERY_SIZE,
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


BADGE_STYLES: tuple[str, ...] = ("framed", "solid_bar", "minimal", "split")

BADGE_ICONS: tuple[str, ...] = (
    "",
    "play",
    "pause",
    "next",
    "prev",
    "mute",
    "vol_up",
    "vol_down",
    "lock",
    "mic",
    "terminal",
    "web",
    "camera",
    "record",
)


def _contrast_color(rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    lum = 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]
    return (18, 18, 20) if lum > 140 else (240, 240, 244)


def _draw_badge_icon(
    draw: ImageDraw.ImageDraw,
    icon: str,
    cx: float,
    cy: float,
    r: float,
    color: tuple[int, int, int],
    bg_color: tuple[int, int, int] = (22, 22, 25),
) -> None:
    """Draw crisp geometric vector glyph centered at (cx, cy) with radius r."""
    s = max(4.0, r)
    stroke = max(2, int(round(s * 0.22)))
    if icon == "play":
        draw.polygon(
            [(cx - s * 0.55, cy - s * 0.78), (cx - s * 0.55, cy + s * 0.78), (cx + s * 0.78, cy)],
            fill=color,
        )
    elif icon == "pause":
        bw = max(2.5, s * 0.36)
        gap = s * 0.22
        draw.rounded_rectangle(
            (cx - gap - bw, cy - s * 0.72, cx - gap, cy + s * 0.72), radius=1, fill=color
        )
        draw.rounded_rectangle(
            (cx + gap, cy - s * 0.72, cx + gap + bw, cy + s * 0.72), radius=1, fill=color
        )
    elif icon == "next":
        draw.polygon(
            [(cx - s * 0.75, cy - s * 0.68), (cx - s * 0.75, cy + s * 0.68), (cx + s * 0.28, cy)],
            fill=color,
        )
        draw.rectangle((cx + s * 0.36, cy - s * 0.68, cx + s * 0.68, cy + s * 0.68), fill=color)
    elif icon == "prev":
        draw.rectangle((cx - s * 0.68, cy - s * 0.68, cx - s * 0.36, cy + s * 0.68), fill=color)
        draw.polygon(
            [(cx + s * 0.75, cy - s * 0.68), (cx + s * 0.75, cy + s * 0.68), (cx - s * 0.28, cy)],
            fill=color,
        )
    elif icon in ("mute", "vol_up", "vol_down"):
        # Speaker body + cone
        draw.rectangle((cx - s * 0.85, cy - s * 0.32, cx - s * 0.42, cy + s * 0.32), fill=color)
        draw.polygon(
            [
                (cx - s * 0.45, cy - s * 0.32),
                (cx + s * 0.08, cy - s * 0.78),
                (cx + s * 0.08, cy + s * 0.78),
                (cx - s * 0.45, cy + s * 0.32),
            ],
            fill=color,
        )
        if icon == "mute":
            draw.line(
                (cx + s * 0.32, cy - s * 0.36, cx + s * 0.86, cy + s * 0.36),
                fill=color,
                width=stroke,
            )
            draw.line(
                (cx + s * 0.86, cy - s * 0.36, cx + s * 0.32, cy + s * 0.36),
                fill=color,
                width=stroke,
            )
        elif icon == "vol_up":
            draw.arc(
                (cx - s * 0.12, cy - s * 0.45, cx + s * 0.56, cy + s * 0.45),
                start=-55,
                end=55,
                fill=color,
                width=max(2, stroke - 1),
            )
            draw.arc(
                (cx - s * 0.18, cy - s * 0.78, cx + s * 0.90, cy + s * 0.78),
                start=-52,
                end=52,
                fill=color,
                width=max(2, stroke - 1),
            )
        else:
            draw.arc(
                (cx - s * 0.08, cy - s * 0.45, cx + s * 0.62, cy + s * 0.45),
                start=-55,
                end=55,
                fill=color,
                width=max(2, stroke - 1),
            )
    elif icon == "lock":
        draw.arc(
            (cx - s * 0.46, cy - s * 0.88, cx + s * 0.46, cy + s * 0.08),
            start=180,
            end=360,
            fill=color,
            width=stroke,
        )
        draw.rounded_rectangle(
            (cx - s * 0.62, cy - s * 0.25, cx + s * 0.62, cy + s * 0.78), radius=2, fill=color
        )
        draw.ellipse((cx - s * 0.16, cy + s * 0.10, cx + s * 0.16, cy + s * 0.42), fill=bg_color)
    elif icon == "mic":
        draw.rounded_rectangle(
            (cx - s * 0.32, cy - s * 0.82, cx + s * 0.32, cy + s * 0.18),
            radius=max(2, int(s * 0.32)),
            fill=color,
        )
        draw.arc(
            (cx - s * 0.62, cy - s * 0.28, cx + s * 0.62, cy + s * 0.56),
            start=0,
            end=180,
            fill=color,
            width=max(2, stroke - 1),
        )
        draw.line((cx, cy + s * 0.56, cx, cy + s * 0.84), fill=color, width=max(2, stroke - 1))
        draw.line(
            (cx - s * 0.36, cy + s * 0.84, cx + s * 0.36, cy + s * 0.84),
            fill=color,
            width=max(2, stroke - 1),
        )
    elif icon == "terminal":
        draw.rounded_rectangle(
            (cx - s * 0.88, cy - s * 0.64, cx + s * 0.88, cy + s * 0.64),
            radius=2,
            outline=color,
            width=max(2, stroke - 1),
        )
        draw.line(
            (cx - s * 0.52, cy - s * 0.24, cx - s * 0.16, cy),
            fill=color,
            width=max(2, stroke - 1),
        )
        draw.line(
            (cx - s * 0.16, cy, cx - s * 0.52, cy + s * 0.24),
            fill=color,
            width=max(2, stroke - 1),
        )
        draw.line(
            (cx + s * 0.04, cy + s * 0.26, cx + s * 0.50, cy + s * 0.26),
            fill=color,
            width=max(2, stroke - 1),
        )
    elif icon == "web":
        draw.ellipse(
            (cx - s * 0.78, cy - s * 0.78, cx + s * 0.78, cy + s * 0.78),
            outline=color,
            width=max(2, stroke - 1),
        )
        draw.ellipse(
            (cx - s * 0.34, cy - s * 0.78, cx + s * 0.34, cy + s * 0.78),
            outline=color,
            width=1,
        )
        draw.line((cx - s * 0.76, cy, cx + s * 0.76, cy), fill=color, width=1)
    elif icon == "camera":
        draw.rounded_rectangle(
            (cx - s * 0.88, cy - s * 0.42, cx + s * 0.88, cy + s * 0.68),
            radius=2,
            fill=color,
        )
        draw.rectangle((cx - s * 0.36, cy - s * 0.68, cx + s * 0.36, cy - s * 0.38), fill=color)
        draw.ellipse((cx - s * 0.36, cy - s * 0.18, cx + s * 0.36, cy + s * 0.52), fill=bg_color)
        draw.ellipse((cx - s * 0.18, cy, cx + s * 0.18, cy + s * 0.34), fill=color)
    elif icon == "record":
        draw.ellipse(
            (cx - s * 0.78, cy - s * 0.78, cx + s * 0.78, cy + s * 0.78),
            outline=color,
            width=max(2, stroke - 1),
        )
        draw.ellipse((cx - s * 0.42, cy - s * 0.42, cx + s * 0.42, cy + s * 0.42), fill=color)


def _split_badge_lines(text: str) -> list[str]:
    cleaned = text.strip().replace("|", "\n").replace("\\n", "\n")
    if not cleaned:
        return []
    raw_lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    if len(raw_lines) >= 2:
        return [raw_lines[0][:9], raw_lines[1][:9]]
    single = raw_lines[0]
    if len(single) > 7 and " " in single:
        left, right = single.split(" ", 1)
        return [left[:9], right.strip()[:9]]
    return [single[:9]]


def _fit_font(
    draw: ImageDraw.ImageDraw,
    lines: list[str],
    max_width: int,
    candidates: tuple[int, ...] = (18, 15, 13, 11),
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for size in candidates:
        font = _load_bold_font(size)
        widest = 0.0
        for line in lines:
            bbox = draw.textbbox((0, 0), line, font=font)
            widest = max(widest, bbox[2] - bbox[0])
        if widest <= max_width or size == candidates[-1]:
            return font
    return _load_bold_font(candidates[-1])


def _draw_centered_lines(
    draw: ImageDraw.ImageDraw,
    lines: list[str],
    center_x: float,
    box_top: float,
    box_bottom: float,
    max_width: int,
    fill: tuple[int, int, int],
    sizes: tuple[int, ...] = (18, 15, 13, 11),
) -> None:
    if not lines:
        return
    font = _fit_font(draw, lines, max_width, sizes)
    gap = 4 if len(lines) > 1 else 2
    metrics = [draw.textbbox((0, 0), line, font=font) for line in lines]
    heights = [b[3] - b[1] for b in metrics]
    total_h = sum(heights) + gap * (len(lines) - 1)
    y = box_top + (box_bottom - box_top - total_h) / 2
    for line, bbox, h in zip(lines, metrics, heights):
        tw = bbox[2] - bbox[0]
        draw.text((center_x - tw / 2, y - bbox[1]), line, fill=fill, font=font)
        y += h + gap


def render_badge_image(
    text: str,
    bg_color: tuple[int, int, int] = (22, 22, 25),
    fg_color: tuple[int, int, int] = (236, 236, 239),
    accent_color: tuple[int, int, int] = (217, 119, 36),
    size: tuple[int, int] = DISPLAY_KEY_SIZE,
    style: str = "framed",
    icon: str = "",
) -> Image.Image:
    """Generate a clean badge image with optional vector icon and 2-line text."""
    img = Image.new("RGB", size, bg_color)
    draw = ImageDraw.Draw(img)
    w, h = size
    style_key = style if style in BADGE_STYLES else "framed"
    icon_key = icon if icon in BADGE_ICONS else ""
    lines = _split_badge_lines(text)
    if not lines and not icon_key:
        lines = ["KEY"]

    if style_key == "framed":
        draw.rounded_rectangle((2, 2, w - 3, h - 3), radius=10, outline=accent_color, width=2)
        if icon_key and lines:
            _draw_badge_icon(
                draw, icon_key, w / 2, h * 0.34, min(w, h) * 0.16, accent_color, bg_color
            )
            _draw_centered_lines(
                draw, lines, w / 2, h * 0.54, h - 8, w - 14, fg_color, (13, 12, 10)
            )
        elif icon_key:
            _draw_badge_icon(draw, icon_key, w / 2, h / 2, min(w, h) * 0.27, accent_color, bg_color)
        else:
            _draw_centered_lines(draw, lines, w / 2, 8, h - 8, w - 14, fg_color)
    elif style_key == "solid_bar":
        draw.rectangle((0, 0, w - 1, 5), fill=accent_color)
        draw.rectangle((0, 5, w - 1, h - 1), outline=(48, 48, 56), width=1)
        if icon_key and lines:
            _draw_badge_icon(
                draw, icon_key, w / 2, h * 0.37, min(w, h) * 0.16, accent_color, bg_color
            )
            _draw_centered_lines(
                draw, lines, w / 2, h * 0.57, h - 6, w - 12, fg_color, (13, 12, 10)
            )
        elif icon_key:
            _draw_badge_icon(
                draw, icon_key, w / 2, h * 0.54, min(w, h) * 0.26, accent_color, bg_color
            )
        else:
            _draw_centered_lines(draw, lines, w / 2, 10, h - 6, w - 12, fg_color)
    elif style_key == "minimal":
        if icon_key and lines:
            _draw_badge_icon(draw, icon_key, w / 2, h * 0.31, min(w, h) * 0.16, fg_color, bg_color)
            _draw_centered_lines(
                draw, lines, w / 2, h * 0.52, h - 14, w - 10, fg_color, (13, 12, 10)
            )
        elif icon_key:
            _draw_badge_icon(draw, icon_key, w / 2, h * 0.45, min(w, h) * 0.26, fg_color, bg_color)
        else:
            _draw_centered_lines(draw, lines, w / 2, 8, h - 14, w - 10, fg_color)
        bar_w = max(18, w // 3)
        draw.rectangle(
            ((w - bar_w) // 2, h - 9, (w + bar_w) // 2, h - 7),
            fill=accent_color,
        )
    else:  # split header band
        band_h = max(20, int(h * 0.35))
        draw.rectangle((0, 0, w - 1, band_h - 1), fill=accent_color)
        band_fg = _contrast_color(accent_color)
        if icon_key:
            _draw_badge_icon(
                draw, icon_key, w / 2, band_h / 2, min(w, band_h) * 0.34, band_fg, accent_color
            )
            _draw_centered_lines(
                draw,
                lines or ["KEY"],
                w / 2,
                band_h + 4,
                h - 5,
                w - 10,
                fg_color,
                (16, 14, 12, 10),
            )
        elif len(lines) >= 2:
            _draw_centered_lines(
                draw, [lines[0]], w / 2, 2, band_h - 2, w - 10, band_fg, (13, 11, 10)
            )
            _draw_centered_lines(
                draw, [lines[1]], w / 2, band_h + 4, h - 5, w - 10, fg_color, (16, 14, 12, 10)
            )
        else:
            _draw_centered_lines(draw, ["KEY"], w / 2, 2, band_h - 2, w - 10, band_fg, (11, 10))
            _draw_centered_lines(
                draw, lines, w / 2, band_h + 4, h - 5, w - 10, fg_color, (16, 14, 12, 10)
            )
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
    font = _load_bold_font(14)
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


def build_exit_pic_mode() -> bytes:
    """Build 1D 00 output report that aborts a picture transfer (SDKDLL 0x1000a1c0).

    This is the only output command the TKL firmware accepts during a transfer.
    AA 55 7F is ResetDevice, not an abort, and must never be sent here.
    """
    return pad64(bytes(CMD_EXIT_PIC_MODE))


def build_start_pic_update(
    payload_len: int,
    csum: int,
    sub_item: int,
    pic_slot: int,
    pic_mode: int = 0x02,
) -> bytes:
    """Build AA 55 10 image transfer header feature report (64 bytes).

    Verified from SDKDLL.dll 0x1000c2a0 (picture upload, NOT IAP 0x1000c4b0):
      [0..2]   AA 55 10
      [3..5]   data length (24 bit LE)
      [6..7]   16 bit checksum (LE)
      [8..9]   00 00
      [10]     pic mode (0x02 for per-profile pictures, 0x03 for shared gallery)
      [11]     target pic slot (1 for screensaver, 2..6 for banner, 1..5 for D1..D4
                per-profile images stored at 0x50000 + profile * 0xC000 + key * 0x3000,
                0..29 for shared gallery images at 0xA4000 + slot * 0x3000)
      [12]     target sub item (0..3 for D1..D4, 0 for Media Dock)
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
                0x00,
                0x00,
                pic_mode & 0xFF,
                pic_slot & 0xFF,
                sub_item & 0xFF,
            ]
        )
    )


def build_set_display_key_pic(d1: int, d2: int, d3: int, d4: int) -> bytes:
    """Build SetDisplayKeyPic packet: 1C 00 00 00 <d1> <d2> <d3> <d4>.

    Each value selects the picture mode for that display key:
    0 = active profile image (per-profile custom image when the custom bit is
    set, else the factory default at 0x50000 + key * 0x3000),
    1..30 = shared gallery override for gallery slot (value - 1), stored at
    SPI NOR 0xA4000 + (value - 1) * 0x3000. Values above 30 are clamped to 0
    by the Numpad firmware.
    """
    return pad64(
        bytes([CMD_DISPLAY_KEY_PIC, 0x00, 0x00, 0x00, d1 & 0xFF, d2 & 0xFF, d3 & 0xFF, d4 & 0xFF])
    )


def build_get_display_key_pic() -> bytes:
    """Build GetDisplayKeyPic packet: 1C 00 00 01.

    Returns the per-key picture mode bytes: 0 = active profile image,
    1..30 = shared gallery override.
    """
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
    abort: Optional[Callable[[], None]] = None,
    gallery: bool = False,
) -> None:
    """Execute the full StartPicUpdate feature report transfer sequence.

    ``target_dev`` is 0 for Media Dock or 1 for Numpad display keys (D1..D4).
    ``pic_slot`` is 1 for dock screensaver (240x204), 2..6 for banner (128x32),
    or 1..5 for display key profile slot (72x72). With ``gallery`` set, ``pic_slot``
    is instead the shared gallery index 0..29 (72x72, numpad only).
    ``abort`` runs on failure, before the keyboard target is restored.
    """
    if target_dev == 0:
        expected_size = DOCK_SCREENSAVER_SIZE if pic_slot == 1 else DOCK_BANNER_SIZE
        select_target = TARGET_DOCK_PIC
        pic_mode = 0x02
    elif target_dev == 1:
        expected_size = DISPLAY_KEY_SIZE
        select_target = TARGET_NUMPAD_PIC
        pic_mode = 0x02
    else:
        raise ValueError(f"Unsupported target_dev: {target_dev}")
    if gallery:
        if target_dev != 1 or sub_item != 0 or not 0 <= pic_slot < GALLERY_SIZE:
            raise ValueError(f"Gallery index must be 0..{GALLERY_SIZE - 1} on the numpad")
        pic_mode = 0x03

    expected_len = expected_size[0] * expected_size[1] * 2
    if len(payload) != expected_len:
        raise ValueError(f"Payload length {len(payload)} does not match expected {expected_len}")

    def _sleep(sec: float) -> None:
        if sleep_fn is not None:
            sleep_fn(sec)

    def _send_and_wait_cmd(
        cmd_pkt: bytes,
        expected_cmd: int,
        retries: int,
        post_send_s: float,
        post_poll_s: float,
    ) -> bytes:
        for _ in range(retries):
            set_feature(cmd_pkt)
            _sleep(post_send_s)
            reply = get_feature()
            cmd_echo = reply[2] if len(reply) > 2 else 0
            status = reply[3] if len(reply) > 3 else 0
            if status == STATUS_ERROR:
                raise RuntimeError(
                    f"Device rejected feature cmd 0x{expected_cmd:02X} (status 0x{status:02X})"
                )
            if cmd_echo == expected_cmd and status == STATUS_OK_FA:
                _sleep(post_poll_s)
                return reply
            _sleep(post_poll_s)
        raise TimeoutError(f"Timed out waiting for ACK to feature cmd 0x{expected_cmd:02X}")

    csum = checksum16(payload)
    if csum == 0:
        mutable = bytearray(payload)
        mutable[0] = 1
        payload = bytes(mutable)
        csum = 1

    completed = False
    try:
        # Select target (3 = dock pic flash, 4 = numpad pic flash) and verify with 0x22
        selected = False
        for _attempt in range(2):
            _send_and_wait_cmd(build_select_target(select_target), 0x21, max_retries, 0.03, 0.03)
            q_reply = _send_and_wait_cmd(build_query_pic_status(), 0x22, max_retries, 0.03, 0.04)
            active_target = q_reply[4] if len(q_reply) > 4 else select_target
            if active_target == select_target:
                selected = True
                break
        if not selected:
            raise RuntimeError(f"Device did not switch to picture target {select_target}")

        # StartPicUpdate (0x10) triggers SPI NOR sector erase
        _send_and_wait_cmd(
            build_start_pic_update(len(payload), csum, sub_item, pic_slot, pic_mode=pic_mode),
            0x10,
            max(max_retries, 30),
            0.12,
            0.08,
        )

        chunks = chunk_payload(payload)
        total_chunks = len(chunks)
        for idx, chunk in enumerate(chunks):
            is_first = idx == 0
            is_last = idx == total_chunks - 1
            expected_bytes = min(len(payload), (idx + 1) * REPORT_SIZE)
            chunk_retries = max(max_retries, 80 if (is_first or is_last) else 40)
            busy_delay = 0.02 if (is_first or is_last) else 0.005
            err_retries = 0
            accepted = False
            for _attempt in range(chunk_retries):
                set_feature(chunk)
                _sleep(0.001)
                reply = get_feature()
                # Live hardware preserves the AA 55 10 prefix on chunk replies:
                # [0..2]=AA 55 10, [3]=status, [4..6]=rx_bytes (24 bit LE),
                # [7..8]=echo_csum (16 bit LE), [9]=commit status (on final chunk).
                status = reply[3] if len(reply) > 3 else 0
                if status == STATUS_OK_FC:
                    accepted = True
                    break
                if status == STATUS_OK_FA:
                    rx_bytes = (
                        reply[4] | (reply[5] << 8) | (reply[6] << 16) if len(reply) > 6 else 0
                    )
                    if rx_bytes == expected_bytes:
                        if is_last and len(reply) > 9:
                            echo_csum = reply[7] | (reply[8] << 8)
                            commit_status = reply[9]
                            if (reply[7] | reply[8] | reply[9]) != 0:
                                if echo_csum != csum:
                                    raise RuntimeError(
                                        f"Image checksum mismatch: sent 0x{csum:04X}, got 0x{echo_csum:04X}"
                                    )
                                if commit_status != STATUS_OK_FA:
                                    raise RuntimeError(
                                        f"Image flash commit failed (status 0x{commit_status:02X})"
                                    )
                        accepted = True
                        break
                    if rx_bytes > expected_bytes:
                        raise RuntimeError(
                            f"Device byte counter ahead of host ({rx_bytes} > {expected_bytes})"
                        )
                    _sleep(busy_delay)
                    continue
                if status == STATUS_ERROR:
                    if is_last and err_retries < 10:
                        err_retries += 1
                        _sleep(0.05)
                        continue
                    raise RuntimeError(
                        f"Device reported 0xFE error on chunk {idx + 1}/{total_chunks}"
                    )
                _sleep(busy_delay)
            if not accepted:
                raise TimeoutError(f"Device remained busy during chunk {idx + 1}/{total_chunks}")
        completed = True
    finally:
        if not completed and abort is not None:
            try:
                abort()
            except Exception as exc:
                log.error("Could not abort picture transfer: %s", exc)
        try:
            set_feature(build_select_target(TARGET_KEYBOARD))
            _sleep(0.03)
        except Exception as exc:
            log.error("Could not restore keyboard target: %s", exc)
