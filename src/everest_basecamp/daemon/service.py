"""Background daemon managing HID connection, telemetry, D1..D4 actions, and IPC."""

from __future__ import annotations

import json
import logging
import os
import signal
import socket
import threading
import time
from collections import deque
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from ..config.store import (
    AppConfig,
    default_config_path,
    load_config,
    runtime_socket_path,
    save_config,
)
from ..plugins.host import PluginHost
from ..protocol.constants import (
    DISPLAY_KEY_SIZE,
    DOCK_BANNER_SIZE,
    DOCK_BUTTON_NAMES,
    DOCK_MENU_APM,
    DOCK_MENU_CPU,
    DOCK_MENU_CUSTOM,
    DOCK_MENU_DISK,
    DOCK_MENU_GPU,
    DOCK_MENU_NET,
    DOCK_MENU_RAM,
    DOCK_MENU_VOLUME,
    DOCK_SCREENSAVER_SIZE,
    PC_INFO_CPU,
    PC_INFO_DISK,
    PC_INFO_GPU,
    PC_INFO_KPM,
    PC_INFO_NET,
    PC_INFO_RAM,
)
from ..protocol.device import DeviceCommandError, EverestDevice
from ..protocol.display import image_to_rgb565_le, load_image_rgb565_le, render_banner_image
from ..protocol.dock import decode_dock_menu_index
from ..protocol.events import EventParser
from ..protocol.keys import MacroStep
from ..protocol.lighting import parse_hex_color
from ..transport.base import TransportError
from ..transport.hidraw import HidrawTransport
from .actions import ActionBinding, dispatch_action, send_desktop_notification
from .lighting import LIGHTING_COMMANDS
from .overlay import KeyAction, Overlay
from .state_files import state_dir
from .telemetry import TelemetryCollector, TelemetrySnapshot

log = logging.getLogger(__name__)

# A 240x204 screensaver takes about 30 s and is retried once on failure
UPLOAD_IPC_TIMEOUT = 120.0
UPLOAD_COMMANDS = frozenset({"upload_display_key", "upload_dock_banner", "upload_screensaver"})
# Effect or brightness changed with keys on the keyboard
LIGHTING_EVENTS = frozenset({"change_effect", "brightness_up", "brightness_down", "reset_default"})


def read_dock_settings(dev: EverestDevice) -> dict[str, Any]:
    """Read live Media Dock app configuration and clock style from hardware."""
    ext = dev.get_extend_info()
    fw = dev.get_fw_info()
    is_digital, is_12hr = dev.get_clock_style()
    profile = fw.current_profile or 1
    disp_sync, disp_brightness = ext.get_display_brightness(profile)
    return {
        "menus": ext.enabled_menus,
        "menu_color": ext.menu_color_hex,
        "menu_index": ext.dock_menu_index,
        "menu_name": decode_dock_menu_index(ext.dock_menu_index),
        "is_digital_clock": is_digital,
        "is_12hr": is_12hr,
        "screensaver_enabled": ext.screensaver_enabled,
        "screensaver_type": ext.screensaver_type,
        "screensaver_delay_sec": ext.screensaver_time,
        "turn_off_enabled": ext.turn_off_enabled,
        "turn_off_sec": ext.turn_off_time,
        "pixel_shift_time": ext.pixel_shift_time,
        "display_brightness_sync": disp_sync,
        "display_brightness": disp_brightness,
        "current_profile": profile,
        "dock_connected": ext.dock_connected,
        "dock_side": ext.dock_side,
        "numpad_connected": ext.numpad_connected,
        "numpad_side": ext.numpad_side,
    }


def apply_dock_settings(
    dev: EverestDevice,
    req: dict[str, Any],
    default_profile: int = 1,
) -> dict[str, Any]:
    """Read-modify-write Media Dock settings onto hardware."""
    ext = dev.get_extend_info()
    if isinstance(req.get("menus"), dict):
        ext.set_enabled_menus({str(k): bool(v) for k, v in req["menus"].items()})
    if "menu_color" in req and req["menu_color"] is not None:
        ext.set_menu_color_hex(str(req["menu_color"]))
    if any(
        k in req
        for k in (
            "screensaver_enabled",
            "screensaver_type",
            "screensaver_delay_sec",
            "turn_off_enabled",
            "turn_off_sec",
        )
    ):
        ext.set_screensaver(
            enabled=bool(req.get("screensaver_enabled", ext.screensaver_enabled)),
            screensaver_type=str(req.get("screensaver_type", ext.screensaver_type)),
            delay_sec=int(req.get("screensaver_delay_sec", ext.screensaver_time)),
            turn_off_enabled=(
                bool(req["turn_off_enabled"]) if "turn_off_enabled" in req else ext.turn_off_enabled
            ),
            turn_off_sec=int(req.get("turn_off_sec", ext.turn_off_time)),
        )
    if "pixel_shift_time" in req and req["pixel_shift_time"] is not None:
        ext.pixel_shift_time = max(0, min(200, int(req["pixel_shift_time"])))
    if "display_brightness_sync" in req or "display_brightness" in req:
        prof = int(req.get("profile") or default_profile)
        cur_sync, cur_b = ext.get_display_brightness(prof)
        sync = bool(req.get("display_brightness_sync", cur_sync))
        level = int(req.get("display_brightness", cur_b))
        ext.set_display_brightness(prof, sync, level)
    dev.set_extend_info(ext)

    if "is_digital_clock" in req or "is_12hr" in req:
        cur_dig, cur_12 = dev.get_clock_style()
        is_dig = bool(req.get("is_digital_clock", cur_dig))
        is_12 = bool(req.get("is_12hr", cur_12))
        dev.set_clock(datetime.now(), is_digital=is_dig, is_12hr=is_12)
    return read_dock_settings(dev)


def upload_dock_banner_request(
    dev: EverestDevice, req: dict[str, Any], default_profile: int = 1
) -> None:
    """Render or load a 128x32 profile banner and upload it to Media Dock."""
    profile = int(req.get("profile") or default_profile)
    if req.get("image_path"):
        payload = load_image_rgb565_le(str(req["image_path"]), DOCK_BANNER_SIZE)
    else:
        accent = parse_hex_color(str(req.get("accent", "#00aaff")))
        img = render_banner_image(str(req.get("text", f"Profile {profile}")), accent_color=accent)
        payload = image_to_rgb565_le(img, DOCK_BANNER_SIZE)
    dev.upload_dock_profile_banner(profile, payload)


class EverestDaemon:
    """Owns the Everest Max hidraw handle and serves JSON-lines Unix socket IPC."""

    def __init__(self, socket_path: Path | None = None) -> None:
        self.socket_path = socket_path or runtime_socket_path()
        self.config: AppConfig = load_config()
        self._stop = threading.Event()
        self._dev_lock = threading.Lock()
        self._transport: HidrawTransport | None = None
        self._device: EverestDevice | None = None
        self._event_parser = EventParser()
        self._collector = TelemetryCollector(net_max_mbps=self.config.dock.net_max_mbps)
        self._last_telemetry = self._collector.collect()
        self._last_clock_sync = 0.0
        self._current_dock_menu = 0
        self._apm_lock = threading.Lock()
        self._apm_times: deque[float] = deque()
        self._server_sock: socket.socket | None = None
        self._overlay = Overlay(
            self._run_on_device, lambda: self.config.active_profile, state_dir()
        )
        self._plugins = PluginHost(
            self._overlay, lambda: load_config().plugins.enabled, default_config_path().parent
        )

    def _run_on_device(self, call: Callable[[EverestDevice], None]) -> None:
        with self._dev_lock:
            dev = self._ensure_connected()
            if dev is None:
                raise TransportError("Mountain Everest Max is not connected")
            try:
                call(dev)
            except TransportError:
                self._disconnect()
                raise

    def _record_key_presses(self, count: int) -> None:
        if count <= 0:
            return
        now = time.monotonic()
        cutoff = now - 60.0
        with self._apm_lock:
            while self._apm_times and self._apm_times[0] < cutoff:
                self._apm_times.popleft()
            self._apm_times.extend([now] * count)

    def _current_kpm(self) -> int:
        cutoff = time.monotonic() - 60.0
        with self._apm_lock:
            while self._apm_times and self._apm_times[0] < cutoff:
                self._apm_times.popleft()
            return min(999, len(self._apm_times))

    def _dispatch_async(self, binding: ActionBinding) -> None:
        threading.Thread(
            target=dispatch_action,
            args=(binding,),
            kwargs={"switch_profile_cb": self._switch_profile_cb},
            daemon=True,
        ).start()

    def _dismiss_async(self, action: KeyAction) -> None:
        request = {"plugin": action.plugin, "action": "dismiss", "name": action.action_value}
        threading.Thread(target=self._plugins.handle, args=(request,), daemon=True).start()

    def _on_raw_event(self, packet: bytes) -> None:
        try:
            ev, edges = self._event_parser.parse(packet)
        except ValueError:
            return

        if ev.key_press_count > 0:
            self._record_key_presses(ev.key_press_count)

        prof = self.config.get_profile(self.config.active_profile)
        for edge in edges:
            if not edge.pressed:
                continue
            normal = prof.display_keys.get(str(edge.key_index))
            action = self._overlay.action_for(edge.key_index, normal)
            if isinstance(action, KeyAction) and action.action_type == "dismiss":
                self._dismiss_async(action)
            elif action is not None:
                self._dispatch_async(action)

        if ev.profile_switched is not None and ev.profile_switched != self.config.active_profile:
            self.config.active_profile = ev.profile_switched
            self._overlay.profile_changed()
            save_config(self.config)
            log.info("Hardware switched active profile to %d", ev.profile_switched)
        elif ev.profile_switched is not None:
            self._overlay.profile_reloaded()
        if LIGHTING_EVENTS.intersection(ev.special_events):
            self._overlay.lighting_changed_on_keyboard()

        if "timer_end" in ev.special_events and self.config.dock.notify_timer_end:
            threading.Thread(
                target=send_desktop_notification,
                args=("Media Dock Timer", "Countdown timer finished"),
                daemon=True,
            ).start()

        if self._current_dock_menu == DOCK_MENU_CUSTOM:
            for dock_edge in ev.dock_edges:
                if not dock_edge.pressed or dock_edge.name not in DOCK_BUTTON_NAMES:
                    continue
                action_cfg = prof.dock_custom_actions.get(dock_edge.name)
                if action_cfg is not None:
                    self._dispatch_async(action_cfg)

    def _switch_profile_cb(self, profile: int) -> None:
        self.handle_request({"cmd": "set_profile", "profile": profile})

    def _ensure_connected(self) -> EverestDevice | None:
        if self._device is not None and self._transport is not None and self._transport.is_open:
            return self._device
        transport = HidrawTransport()
        try:
            transport.open()
        except TransportError as exc:
            log.debug("Everest Max unavailable: %s", exc)
            return None
        self._overlay.keyboard_connected()
        transport.set_event_callback(self._on_raw_event)
        self._transport = transport
        self._device = EverestDevice(transport)
        log.info("Connected to Mountain Everest Max at %s", transport.device_path)
        try:
            if self._device.recover_interrupted_transfer():
                log.warning("Aborted a picture transfer left over from an earlier process")
        except (TransportError, TimeoutError, DeviceCommandError) as exc:
            log.warning("Keyboard is not answering commands, try replugging it: %s", exc)
            self._disconnect()
            return None
        if self.config.dock.sync_clock:
            try:
                self._device.ap_enable(True)
                self._device.set_clock(
                    datetime.now(),
                    is_digital=self.config.dock.is_digital_clock,
                    is_12hr=self.config.dock.is_12hr,
                )
                self._last_clock_sync = time.monotonic()
                log.info("Synced Media Dock clock on connect")
            except (TransportError, TimeoutError, DeviceCommandError) as exc:
                log.warning("Clock sync on connect failed: %s", exc)
        return self._device

    def _disconnect(self) -> None:
        if self._transport is not None:
            self._transport.close()
        self._transport = None
        self._device = None

    def _telemetry_loop(self) -> None:
        while not self._stop.is_set():
            snap = self._collector.collect(kpm=self._current_kpm())
            self._last_telemetry = snap
            with self._dev_lock:
                dev = self._ensure_connected()
                if dev is not None and self.config.dock.push_telemetry:
                    try:
                        self._push_telemetry(dev, snap)
                    except (TransportError, TimeoutError, DeviceCommandError) as exc:
                        log.warning("Telemetry push error, resetting connection: %s", exc)
                        self._disconnect()
            self._stop.wait(1.0)

    def _push_telemetry(self, dev: EverestDevice, snap: TelemetrySnapshot) -> None:
        ext = dev.get_extend_info()
        menu = ext.dock_menu_index
        self._current_dock_menu = menu
        if menu == DOCK_MENU_CPU:
            dev.set_pc_info(PC_INFO_CPU, snap.cpu_pct)
        elif menu == DOCK_MENU_GPU:
            dev.set_pc_info(PC_INFO_GPU, snap.gpu_pct)
        elif menu == DOCK_MENU_DISK:
            dev.set_pc_info(PC_INFO_DISK, snap.disk_pct)
        elif menu == DOCK_MENU_NET:
            dev.set_pc_info(PC_INFO_NET, snap.net_pct)
        elif menu == DOCK_MENU_RAM:
            dev.set_pc_info(PC_INFO_RAM, snap.ram_pct)
        elif menu == DOCK_MENU_APM:
            dev.set_pc_info(PC_INFO_KPM, snap.kpm)
        elif menu == DOCK_MENU_VOLUME:
            dev.set_volume_info(0 if snap.muted else snap.volume_pct)

        if self.config.dock.sync_clock and (time.monotonic() - self._last_clock_sync) >= 1800.0:
            dev.set_clock(
                datetime.now(),
                is_digital=self.config.dock.is_digital_clock,
                is_12hr=self.config.dock.is_12hr,
            )
            self._last_clock_sync = time.monotonic()

    def handle_request(self, req: dict[str, Any]) -> dict[str, Any]:
        cmd = str(req.get("cmd", ""))
        if cmd == "ping":
            return {"ok": True, "connected": self._device is not None}
        if cmd == "telemetry":
            return {
                "ok": True,
                "telemetry": asdict(self._last_telemetry),
                "dock_menu_index": self._current_dock_menu,
                "dock_menu_name": decode_dock_menu_index(self._current_dock_menu),
            }
        if cmd == "get_config":
            return {"ok": True, "config": asdict(self.config)}
        if cmd == "save_config":
            save_config(self.config)
            return {"ok": True}
        if cmd == "plugin":
            return self._plugins.handle(req)

        with self._dev_lock:
            if cmd == "reload_config":
                self.config = load_config()
                self._collector.net_max_mbps = max(1.0, self.config.dock.net_max_mbps)
                self._plugins.request_sync()
                return {"ok": True}
            dev = self._ensure_connected()
            if dev is None:
                return {"ok": False, "error": "Mountain Everest Max is not connected"}
            started = time.monotonic()
            try:
                resp = self._exec_device_cmd(dev, cmd, req)
                if cmd in UPLOAD_COMMANDS:
                    log.info("%s finished in %.1f s", cmd, time.monotonic() - started)
                return resp
            except (RuntimeError, ValueError, OSError) as exc:
                log.warning("%s failed after %.1f s: %s", cmd, time.monotonic() - started, exc)
                if isinstance(exc, TransportError):
                    self._disconnect()
                return {"ok": False, "error": str(exc)}

    def _exec_device_cmd(self, dev: EverestDevice, cmd: str, req: dict[str, Any]) -> dict[str, Any]:
        if cmd == "info":
            info = dev.get_full_info()
            info["device_path"] = str(self._transport.device_path) if self._transport else ""
            info["game_mode"] = self.config.game_mode
            info["telemetry"] = asdict(self._last_telemetry)
            if req.get("subdevices"):
                subs = dev.get_subdevice_fw()
                info["subdevices"] = {
                    name: (
                        None
                        if entry is None
                        else {
                            "vid": f"{entry.vid:#06x}",
                            "pid": f"{entry.pid:#06x}",
                            "fw_version": f"{entry.fw_ver:#06x}",
                            "bootloader_version": f"{entry.bootloader_ver:#06x}",
                        }
                    )
                    for name, entry in subs.items()
                }
            return {"ok": True, "info": info}
        if cmd == "subdevices":
            subs = dev.get_subdevice_fw()
            formatted: dict[str, dict[str, str] | None] = {}
            for name, entry in subs.items():
                if entry is None:
                    formatted[name] = None
                else:
                    formatted[name] = {
                        "vid": f"{entry.vid:#06x}",
                        "pid": f"{entry.pid:#06x}",
                        "fw_version": f"{entry.fw_ver:#06x}",
                        "bootloader_version": f"{entry.bootloader_ver:#06x}",
                    }
            return {"ok": True, "subdevices": formatted}
        if cmd == "set_game_mode":
            enabled = bool(req["enabled"])
            dev.set_game_mode(enabled)
            self.config.game_mode = enabled
            save_config(self.config)
            return {"ok": True, "game_mode": enabled}
        if cmd == "get_display_key_slots":
            slots = list(dev.get_display_key_pic_slots())
            return {"ok": True, "slots": slots}
        if cmd == "set_display_key_slots":
            self._overlay.require_idle()
            raw_slots = req["slots"]
            if not isinstance(raw_slots, list) or len(raw_slots) != 4:
                raise ValueError("slots must be a list of 4 integers (0..30)")
            vals = [int(v) for v in raw_slots]
            if not all(0 <= v <= 30 for v in vals):
                raise ValueError("Each display key slot must be between 0 and 30")
            dev.set_display_key_pic_slots(vals[0], vals[1], vals[2], vals[3])
            return {"ok": True, "slots": vals}
        if cmd == "set_profile":
            profile = int(req["profile"])
            slot = int(req.get("slot", 0))
            self._overlay.profile_changed(slot)
            dev.switch_profile(profile, slot)
            self.config.active_profile = profile
            save_config(self.config)
            return {"ok": True, "profile": profile}
        if cmd in LIGHTING_COMMANDS:
            return self._overlay.handle_lighting(dev, {**req, "cmd": cmd})
        if cmd == "remap_key":
            dev.remap_key(int(req["src_dll_id"]), int(req["value"]))
            return {"ok": True}
        if cmd == "set_shortcut":
            dev.set_shortcut(int(req["src_dll_id"]), int(req["target_dll_id"]), int(req["mods"]))
            return {"ok": True}
        if cmd == "set_macro":
            steps = [
                MacroStep(
                    key_byte=int(s["key_byte"]),
                    page=int(s.get("page", 0)),
                    action=int(s.get("action", 1)),
                    delay_ms=int(s.get("delay_ms", 10)),
                )
                for s in req["steps"]
            ]
            dev.set_macro(
                int(req["src_dll_id"]),
                steps,
                mode=int(req.get("mode", 1)),
                repeats=int(req.get("repeats", 1)),
            )
            return {"ok": True}
        if cmd == "sync_clock":
            dev.ap_enable(True)
            dev.set_clock(
                datetime.now(),
                is_digital=bool(req.get("is_digital", self.config.dock.is_digital_clock)),
                is_12hr=bool(req.get("is_12hr", self.config.dock.is_12hr)),
            )
            self._last_clock_sync = time.monotonic()
            return {"ok": True}
        if cmd == "set_dock_screensaver":
            ext = dev.get_extend_info()
            ext.set_screensaver(
                enabled=bool(req.get("enabled", True)),
                screensaver_type=str(req.get("screensaver_type", "digital_clock")),
                delay_sec=int(req.get("delay_sec", 60)),
                turn_off_enabled=req.get("turn_off_enabled"),
                turn_off_sec=req.get("turn_off_sec"),
            )
            dev.set_extend_info(ext)
            return {"ok": True}
        if cmd == "get_dock_settings":
            dock = read_dock_settings(dev)
            self._current_dock_menu = int(dock["menu_index"])
            dock["notify_timer_end"] = self.config.dock.notify_timer_end
            dock["push_telemetry"] = self.config.dock.push_telemetry
            return {"ok": True, "dock": dock}
        if cmd == "set_dock_settings":
            dock = apply_dock_settings(dev, req, default_profile=self.config.active_profile)
            self._current_dock_menu = int(dock["menu_index"])
            self.config.dock.menus = dict(dock["menus"])
            self.config.dock.menu_color = str(dock["menu_color"])
            self.config.dock.is_digital_clock = bool(dock["is_digital_clock"])
            self.config.dock.is_12hr = bool(dock["is_12hr"])
            self.config.dock.screensaver_enabled = bool(dock["screensaver_enabled"])
            self.config.dock.screensaver_type = str(dock["screensaver_type"])
            self.config.dock.screensaver_delay_sec = int(dock["screensaver_delay_sec"])
            self.config.dock.turn_off_enabled = bool(dock["turn_off_enabled"])
            self.config.dock.turn_off_sec = int(dock["turn_off_sec"])
            self.config.dock.pixel_shift_time = int(dock["pixel_shift_time"])
            self.config.dock.display_brightness_sync = bool(dock["display_brightness_sync"])
            self.config.dock.display_brightness = int(dock["display_brightness"])
            if "notify_timer_end" in req:
                self.config.dock.notify_timer_end = bool(req["notify_timer_end"])
            if "push_telemetry" in req:
                self.config.dock.push_telemetry = bool(req["push_telemetry"])
            save_config(self.config)
            if "is_digital_clock" in req or "is_12hr" in req:
                self._last_clock_sync = time.monotonic()
            dock["notify_timer_end"] = self.config.dock.notify_timer_end
            dock["push_telemetry"] = self.config.dock.push_telemetry
            return {"ok": True, "dock": dock}
        if cmd == "reset_dock_screensaver":
            dev.reset_dock_screensaver(int(req.get("mask", 1)))
            return {"ok": True}
        if cmd == "upload_dock_banner":
            upload_dock_banner_request(dev, req, default_profile=self.config.active_profile)
            return {"ok": True}
        if cmd == "upload_display_key":
            key_index = int(req["key_index"])
            profile = int(req.get("profile", self.config.active_profile))
            payload = load_image_rgb565_le(str(req["image_path"]), DISPLAY_KEY_SIZE)
            dev.upload_display_key_image(key_index, payload, profile=profile)
            # Allow Numpad flash commit to settle before querying/updating slots or next upload
            time.sleep(0.35)
            if self._overlay.profile_image_uploaded(key_index):
                return {"ok": True}
            try:
                slots = list(dev.get_display_key_pic_slots())
                if len(slots) == 4 and slots[key_index - 1] != 0:
                    next_slots = [s if 0 <= s <= 30 else 0 for s in slots]
                    next_slots[key_index - 1] = 0
                    dev.set_display_key_pic_slots(*next_slots)
            except (TransportError, TimeoutError, DeviceCommandError):
                pass
            return {"ok": True}
        if cmd == "upload_screensaver":
            payload = load_image_rgb565_le(str(req["image_path"]), DOCK_SCREENSAVER_SIZE)
            dev.upload_dock_screensaver(payload)
            return {"ok": True}
        return {"ok": False, "error": f"Unknown command: {cmd}"}

    def _serve_client(self, conn: socket.socket) -> None:
        with conn:
            buf = b""
            while True:
                chunk = conn.recv(4096)
                if not chunk:
                    break
                buf += chunk
                if b"\n" in buf:
                    line, _rest = buf.split(b"\n", 1)
                    try:
                        req = json.loads(line.decode("utf-8"))
                        resp = self.handle_request(req)
                    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                        resp = {"ok": False, "error": f"Bad request: {exc}"}
                    conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))
                    break

    def serve_forever(self) -> None:
        self.socket_path.parent.mkdir(parents=True, exist_ok=True)
        if self.socket_path.exists():
            self.socket_path.unlink()

        def _handle_sig(_signum: int, _frame: object) -> None:
            self._stop.set()

        signal.signal(signal.SIGTERM, _handle_sig)
        signal.signal(signal.SIGINT, _handle_sig)

        t = threading.Thread(target=self._telemetry_loop, daemon=True)
        t.start()
        self._overlay.start()
        self._plugins.start()

        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(str(self.socket_path))
        os.chmod(str(self.socket_path), 0o600)
        server.listen(8)
        server.settimeout(0.5)
        self._server_sock = server
        log.info("Listening on %s", self.socket_path)
        try:
            while not self._stop.is_set():
                try:
                    conn, _ = server.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                threading.Thread(target=self._serve_client, args=(conn,), daemon=True).start()
        finally:
            self._stop.set()
            server.close()
            if self.socket_path.exists():
                self.socket_path.unlink()
            self._plugins.stop()
            self._overlay.stop()
            self._disconnect()
            t.join(timeout=1.5)


def send_ipc_request(
    req: dict[str, Any], socket_path: Path | None = None, timeout: float = 10.0
) -> dict[str, Any]:
    """Send a single JSON-lines request to the running daemon.

    Image uploads always get at least ``UPLOAD_IPC_TIMEOUT``.
    """
    if req.get("cmd") in UPLOAD_COMMANDS:
        timeout = max(timeout, UPLOAD_IPC_TIMEOUT)
    path = socket_path or runtime_socket_path()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        sock.connect(str(path))
        sock.sendall((json.dumps(req) + "\n").encode("utf-8"))
        chunks: list[bytes] = []
        while True:
            data = sock.recv(65536)
            if not data:
                break
            chunks.append(data)
            if b"\n" in data:
                break
    raw = b"".join(chunks).split(b"\n", 1)[0]
    resp: dict[str, Any] = json.loads(raw.decode("utf-8"))
    return resp
