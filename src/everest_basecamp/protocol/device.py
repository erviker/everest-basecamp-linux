"""High level EverestDevice facade over a HID transport."""

from __future__ import annotations

import logging
import struct
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Mapping, Sequence

from ..transport.base import HidTransport, TransportError
from .constants import (
    CMD_GET_FW_INFO,
    CMD_GET_FW_LAYOUT,
    CMD_SETTING,
    REPLY_ERROR_HEADER,
    SUBDEV_PID_DOCK,
    SUBDEV_PID_NUMPAD,
    SUBDEV_VID,
    TARGET_DOCK_INFO,
    TARGET_KEYBOARD,
    TARGET_NUMPAD_INFO,
    TIMEOUT_ABORT_PIC,
    TIMEOUT_DEFAULT,
    TIMEOUT_RESET_PIC,
    TIMEOUT_SAVE_FLASH,
    TIMEOUT_SET_EXTEND,
    TIMEOUT_SWITCH_PROFILE,
    pad64,
)
from .display import (
    build_exit_pic_mode,
    build_get_device_info_feature,
    build_get_display_key_pic,
    build_select_target,
    build_set_display_key_pic,
    upload_rgb565_image,
)
from .dock import (
    ExtendInfo,
    build_ap_enable,
    build_get_clock_info,
    build_get_extend_info,
    build_reset_dock_pic,
    build_set_clock_info,
    build_set_eq_info,
    build_set_extend_info,
    build_set_pc_info,
    build_set_volume_info,
    decode_dock_menu_index,
)
from .keys import MacroStep, build_change_key, build_change_shortcut, build_macro_packets
from .lighting import (
    RGB,
    Effect,
    LightingSpec,
    build_change_effect,
    build_customize_static_packets,
    build_save_flash,
    build_switch_profile,
    build_switch_to_custom,
)

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class FirmwareInfo:
    """Decoded GetFWInfo response."""

    fw_ver: int
    size_profile: int
    effect_mode_index: int
    current_profile: int
    effect_menu_index: int


@dataclass(frozen=True)
class SubDeviceInfo:
    """Decoded AA 55 80 device info response."""

    vid: int
    pid: int
    fw_ver: int
    bootloader_ver: int


class DeviceCommandError(RuntimeError):
    """Raised when the keyboard replies with FF AA or invalid response data."""


class EverestDevice:
    """Protocol client for the Mountain Everest Max keyboard."""

    def __init__(self, transport: HidTransport) -> None:
        self.transport = transport

    def _cmd(self, packet: bytes, timeout: float = TIMEOUT_DEFAULT) -> bytes:
        reply = self.transport.send_command(packet, timeout=timeout)
        if reply.startswith(REPLY_ERROR_HEADER):
            raise DeviceCommandError(f"Keyboard rejected command {packet[:4].hex(' ')}")
        return reply

    def _query_feature_info(self, target: int) -> SubDeviceInfo:
        self.transport.set_feature(build_select_target(target))
        self.transport.set_feature(build_get_device_info_feature())
        reply = self.transport.get_feature()
        # Feature payload may carry 8 bytes at offset 0..8 or after status prefix; handle both cleanly
        if len(reply) >= 8:
            vid, pid, fw, bl = struct.unpack_from("<HHHH", reply, 0)
            if vid in (0x3282, SUBDEV_VID):
                return SubDeviceInfo(vid=vid, pid=pid, fw_ver=fw, bootloader_ver=bl)
        if len(reply) >= 12:
            vid, pid, fw, bl = struct.unpack_from("<HHHH", reply, 4)
            return SubDeviceInfo(vid=vid, pid=pid, fw_ver=fw, bootloader_ver=bl)
        return SubDeviceInfo(vid=0, pid=0, fw_ver=0, bootloader_ver=0)

    def get_fw_info(self) -> FirmwareInfo:
        """Query firmware version, active profile, and active lighting slot."""
        reply = self._cmd(pad64(bytes(CMD_GET_FW_INFO)))
        fw_ver, _undef, size_prof, eff_mode, cur_prof, eff_menu = struct.unpack_from(
            "<HHBBBB", reply, 4
        )
        return FirmwareInfo(
            fw_ver=fw_ver,
            size_profile=max(0, size_prof - 1) if size_prof > 0 else 0,
            effect_mode_index=eff_mode,
            current_profile=cur_prof,
            effect_menu_index=eff_menu,
        )

    def get_fw_layout(self) -> int:
        """Query physical keyboard layout reported by firmware."""
        reply = self._cmd(pad64(bytes(CMD_GET_FW_LAYOUT)))
        return int(reply[4]) if len(reply) > 4 else 0

    def get_extend_info(self) -> ExtendInfo:
        """Read 29 byte FW_EXTEND_INFO (module detection, dock setup, brightness)."""
        reply = self._cmd(build_get_extend_info())
        return ExtendInfo.from_bytes(reply[4:])

    def set_extend_info(self, info: ExtendInfo) -> None:
        """Write 29 byte FW_EXTEND_INFO to the keyboard."""
        self._cmd(build_set_extend_info(info), timeout=TIMEOUT_SET_EXTEND)

    def get_subdevice_fw(self) -> dict[str, SubDeviceInfo | None]:
        """Probe Media Dock and Numpad firmware versions safely via feature reports."""
        results: dict[str, SubDeviceInfo | None] = {"dock": None, "numpad": None}
        try:
            dock = self._query_feature_info(TARGET_DOCK_INFO)
            if dock.vid == SUBDEV_VID and dock.pid == SUBDEV_PID_DOCK:
                results["dock"] = dock
            numpad = self._query_feature_info(TARGET_NUMPAD_INFO)
            if numpad.vid == SUBDEV_VID and numpad.pid == SUBDEV_PID_NUMPAD:
                results["numpad"] = numpad
        finally:
            self.transport.set_feature(build_select_target(TARGET_KEYBOARD))
        return results

    def get_full_info(self) -> dict[str, object]:
        """Collect read-only status summary."""
        fw = self.get_fw_info()
        ext = self.get_extend_info()
        layout = self.get_fw_layout()
        disp_sync, disp_brightness = ext.get_display_brightness(fw.current_profile or 1)
        return {
            "fw_version": f"{fw.fw_ver:#06x}",
            "fw_version_raw": fw.fw_ver,
            "layout_code": layout,
            "profile_count": fw.size_profile or 5,
            "current_profile": fw.current_profile,
            "effect_mode_index": fw.effect_mode_index,
            "effect_menu_index": fw.effect_menu_index,
            "dock_connected": ext.dock_connected,
            "dock_side": ext.dock_side,
            "dock_menu_index": ext.dock_menu_index,
            "dock_menu_name": decode_dock_menu_index(ext.dock_menu_index),
            "dock_menus": ext.enabled_menus,
            "dock_menu_color": ext.menu_color_hex,
            "dock_pixel_shift_time": ext.pixel_shift_time,
            "dock_display_sync": disp_sync,
            "dock_display_brightness": disp_brightness,
            "numpad_connected": ext.numpad_connected,
            "numpad_side": ext.numpad_side,
            "screensaver_enabled": ext.screensaver_enabled,
            "screensaver_type": ext.screensaver_type,
            "screensaver_time": ext.screensaver_time,
            "turn_off_enabled": ext.turn_off_enabled,
            "turn_off_time": ext.turn_off_time,
        }

    def ap_enable(self, enabled: bool) -> None:
        self._cmd(build_ap_enable(enabled))

    def switch_profile(self, profile: int, slot: int = 0) -> None:
        self._cmd(build_switch_profile(profile, slot), timeout=TIMEOUT_SWITCH_PROFILE)

    def apply_lighting(
        self,
        spec: LightingSpec,
        profile: int | None = None,
        save_flash: bool = False,
    ) -> None:
        """Apply a built-in lighting effect (optionally persisting with SaveFlash)."""
        if profile is not None:
            self.switch_profile(profile, spec.effect.slot)
        self._cmd(build_change_effect(spec))
        if save_flash:
            self._cmd(build_save_flash(spec.effect.slot), timeout=TIMEOUT_SAVE_FLASH)

    def apply_custom_colors(
        self,
        colors: Sequence[RGB] | Mapping[int, RGB],
        brightness: int = 100,
        profile: int | None = None,
        save_flash: bool = False,
    ) -> None:
        """Apply per-key RGB colors to the Custom slot."""
        if profile is not None:
            self.switch_profile(profile, Effect.CUSTOM.slot)
        self._cmd(build_switch_to_custom(brightness))
        for pkt in build_customize_static_packets(colors):
            self._cmd(pkt)
        if save_flash:
            self._cmd(build_save_flash(Effect.CUSTOM.slot), timeout=TIMEOUT_SAVE_FLASH)

    def remap_key(self, src_dll_id: int, value: int) -> None:
        self._cmd(build_change_key(src_dll_id, value))

    def set_shortcut(self, src_dll_id: int, target_dll_id: int, mods: int) -> None:
        self._cmd(build_change_shortcut(src_dll_id, target_dll_id, mods))

    def set_macro(
        self,
        src_dll_id: int,
        steps: Sequence[MacroStep],
        mode: int = 1,
        repeats: int = 1,
    ) -> None:
        for pkt in build_macro_packets(src_dll_id, steps, mode=mode, repeats=repeats):
            self._cmd(pkt)

    def set_game_mode(self, enabled: bool) -> None:
        self._cmd(pad64(bytes([CMD_SETTING, 0x06, 0x00, 0x01, 1 if enabled else 0])))

    def set_clock(
        self,
        dt: datetime | None = None,
        is_digital: bool = True,
        is_12hr: bool = False,
    ) -> None:
        self._cmd(
            build_set_clock_info(dt or datetime.now(), is_digital=is_digital, is_12hr=is_12hr)
        )

    def get_clock_style(self) -> tuple[bool, bool]:
        reply = self._cmd(build_get_clock_info())
        is_digital = bool(reply[11]) if len(reply) > 11 else True
        is_12hr = bool(reply[12]) if len(reply) > 12 else False
        return (is_digital, is_12hr)

    def set_volume_info(self, volume_pct: int) -> None:
        self._cmd(build_set_volume_info(volume_pct))

    def set_pc_info(self, metric: int, value: int) -> None:
        self._cmd(build_set_pc_info(metric, value))

    def set_display_key_pic_slots(self, d1: int, d2: int, d3: int, d4: int) -> None:
        """Set the picture mode shown on display keys D1..D4.

        Each value is 0 (active profile image) or 1..30 (shared gallery
        override for gallery slot value - 1, stored at SPI NOR
        0xA4000 + (value - 1) * 0x3000).
        """
        self._cmd(build_set_display_key_pic(d1, d2, d3, d4))

    def get_display_key_pic_slots(self) -> tuple[int, int, int, int]:
        """Read the picture mode of D1..D4 (0 = active profile, 1..30 = gallery)."""
        reply = self._cmd(build_get_display_key_pic())
        return (reply[4], reply[5], reply[6], reply[7])

    def abort_picture_transfer(self) -> None:
        """Leave picture transfer mode (1D 00) without touching the image data."""
        self._cmd(build_exit_pic_mode(), timeout=TIMEOUT_ABORT_PIC)

    def recover_interrupted_transfer(self) -> bool:
        """Abort a transfer left over from a killed process. Returns True if one was found."""
        try:
            self.get_fw_info()
            return False
        except DeviceCommandError:
            pass
        self.abort_picture_transfer()
        self.transport.set_feature(build_select_target(TARGET_KEYBOARD))
        self.get_fw_info()
        return True

    def _upload_picture(
        self,
        payload: bytes,
        target_dev: int,
        pic_slot: int,
        sub_item: int,
        gallery: bool = False,
    ) -> None:
        """Upload a picture, aborting and retrying once on failure like SDKDLL 0x1000cfc0."""
        for attempt in (1, 2):
            try:
                upload_rgb565_image(
                    set_feature=self.transport.set_feature,
                    get_feature=self.transport.get_feature,
                    payload=payload,
                    target_dev=target_dev,
                    pic_slot=pic_slot,
                    sub_item=sub_item,
                    sleep_fn=time.sleep,
                    abort=self.abort_picture_transfer,
                    gallery=gallery,
                )
                return
            except TransportError:
                raise
            except (RuntimeError, TimeoutError) as exc:
                if attempt == 2:
                    raise
                log.warning("Picture upload failed, retrying once: %s", exc)
                time.sleep(0.5)

    def upload_display_key_image(
        self,
        key_index: int,
        rgb565_payload: bytes,
        profile: int = 1,
    ) -> None:
        """Upload a 72x72 RGB565 LE image to display key D1..D4 (1-indexed)."""
        if not 1 <= key_index <= 4:
            raise ValueError(f"Display key index must be 1..4, got {key_index}")
        if not 1 <= profile <= 5:
            raise ValueError(f"Profile must be 1..5, got {profile}")
        self._upload_picture(
            payload=rgb565_payload,
            target_dev=1,
            pic_slot=profile,
            sub_item=key_index - 1,
        )

    def upload_gallery_image(self, index: int, rgb565_payload: bytes) -> None:
        """Upload a 72x72 RGB565 LE image to shared gallery index 0..29.

        Display it with ``set_display_key_pic_slots`` using ``index + 1``.
        """
        self._upload_picture(
            payload=rgb565_payload,
            target_dev=1,
            pic_slot=index,
            sub_item=0,
            gallery=True,
        )

    def upload_dock_screensaver(self, rgb565_payload: bytes) -> None:
        """Upload a 240x204 RGB565 LE screensaver image to the Media Dock."""
        self._upload_picture(
            payload=rgb565_payload,
            target_dev=0,
            pic_slot=1,
            sub_item=0,
        )

    def upload_dock_profile_banner(self, profile: int, rgb565_payload: bytes) -> None:
        """Upload a 128x32 RGB565 LE profile banner image to Media Dock slot 2..6."""
        if not 1 <= profile <= 5:
            raise ValueError(f"Profile must be 1..5, got {profile}")
        self._upload_picture(
            payload=rgb565_payload,
            target_dev=0,
            pic_slot=profile + 1,
            sub_item=0,
        )

    def reset_dock_screensaver(self, mask: int = 1) -> None:
        """Reset Media Dock stored image(s) back to default (mask=1 screensaver, 63 all)."""
        self._cmd(build_reset_dock_pic(mask), timeout=TIMEOUT_RESET_PIC)

    def set_eq_info(self, bands: Sequence[int]) -> None:
        """Send 21 byte EQ payload via SetEQInfo (11 82)."""
        self._cmd(build_set_eq_info(bands))
