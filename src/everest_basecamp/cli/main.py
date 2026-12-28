"""Command line entry point for everest-basecamp."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime
from typing import Any

from ..daemon.service import (
    EverestDaemon,
    apply_dock_settings,
    read_dock_settings,
    send_ipc_request,
    upload_dock_banner_request,
)
from ..protocol.constants import DISPLAY_KEY_SIZE, DOCK_MENU_APP_NAMES, DOCK_SCREENSAVER_SIZE
from ..protocol.device import EverestDevice
from ..protocol.display import load_image_rgb565_le
from ..protocol.keys import MacroStep
from ..protocol.lighting import Effect, LightingSpec, parse_hex_color
from ..transport.hidraw import HidrawTransport


def _dispatch(req: dict[str, Any], direct: bool) -> dict[str, Any]:
    if not direct:
        try:
            return send_ipc_request(req)
        except OSError:
            pass
    # Direct fallback opens hidraw directly (safe when daemon is stopped)
    transport = HidrawTransport()
    with transport:
        dev = EverestDevice(transport)
        cmd = str(req["cmd"])
        if cmd == "info":
            info = dev.get_full_info()
            info["device_path"] = str(transport.device_path)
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
            return {
                "ok": True,
                "subdevices": {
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
                },
            }
        if cmd == "set_game_mode":
            enabled = bool(req["enabled"])
            dev.set_game_mode(enabled)
            return {"ok": True, "game_mode": enabled}
        if cmd == "get_display_key_slots":
            return {"ok": True, "slots": list(dev.get_display_key_pic_slots())}
        if cmd == "set_display_key_slots":
            vals = [int(v) for v in req["slots"]]
            if len(vals) != 4 or not all(1 <= v <= 5 for v in vals):
                raise ValueError("slots must contain 4 integers between 1 and 5")
            dev.set_display_key_pic_slots(vals[0], vals[1], vals[2], vals[3])
            return {"ok": True, "slots": vals}
        if cmd == "set_profile":
            dev.switch_profile(int(req["profile"]), int(req.get("slot", 0)))
            return {"ok": True, "profile": int(req["profile"])}
        if cmd == "apply_lighting":
            spec = LightingSpec(
                effect=Effect.from_name(str(req["effect"])),
                brightness=int(req.get("brightness", 80)),
                speed=int(req.get("speed", 50)),
                color_mode=str(req.get("color_mode", "single")),
                color1=parse_hex_color(str(req.get("color1", "#00aaff"))),
                color2=parse_hex_color(str(req.get("color2", "#ff4000"))),
                direction=str(req.get("direction", "right")),
            )
            dev.apply_lighting(
                spec,
                profile=int(req["profile"]) if req.get("profile") else None,
                save_flash=bool(req.get("save_flash", False)),
            )
            return {"ok": True}
        if cmd == "apply_custom":
            colors = {int(k): parse_hex_color(str(v)) for k, v in req["colors"].items()}
            dev.apply_custom_colors(
                colors,
                brightness=int(req.get("brightness", 100)),
                save_flash=bool(req.get("save_flash", False)),
            )
            return {"ok": True}
        if cmd == "remap_key":
            dev.remap_key(int(req["src_dll_id"]), int(req["value"]))
            return {"ok": True}
        if cmd == "set_shortcut":
            dev.set_shortcut(int(req["src_dll_id"]), int(req["target_dll_id"]), int(req["mods"]))
            return {"ok": True}
        if cmd == "set_macro":
            steps = [MacroStep(**s) for s in req["steps"]]
            dev.set_macro(
                int(req["src_dll_id"]), steps, int(req.get("mode", 1)), int(req.get("repeats", 1))
            )
            return {"ok": True}
        if cmd == "sync_clock":
            dev.ap_enable(True)
            dev.set_clock(
                datetime.now(),
                is_digital=bool(req.get("is_digital", True)),
                is_12hr=bool(req.get("is_12hr", False)),
            )
            return {"ok": True}
        if cmd == "upload_display_key":
            payload = load_image_rgb565_le(str(req["image_path"]), DISPLAY_KEY_SIZE)
            dev.upload_display_key_image(
                int(req["key_index"]), payload, profile=int(req.get("profile", 1))
            )
            return {"ok": True}
        if cmd == "upload_screensaver":
            payload = load_image_rgb565_le(str(req["image_path"]), DOCK_SCREENSAVER_SIZE)
            dev.upload_dock_screensaver(payload)
            return {"ok": True}
        if cmd == "get_dock_settings":
            return {"ok": True, "dock": read_dock_settings(dev)}
        if cmd == "set_dock_settings":
            return {"ok": True, "dock": apply_dock_settings(dev, req)}
        if cmd == "reset_dock_screensaver":
            dev.reset_dock_screensaver(int(req.get("mask", 1)))
            return {"ok": True}
        if cmd == "upload_dock_banner":
            upload_dock_banner_request(dev, req)
            return {"ok": True}
        return {"ok": False, "error": f"Unsupported direct command: {cmd}"}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="everest-basecamp", description="Mountain Everest Max Linux control suite"
    )
    parser.add_argument(
        "--direct", action="store_true", help="Bypass daemon IPC and open hidraw directly"
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable debug logging")

    sub = parser.add_subparsers(dest="subcommand", required=True)
    p_info = sub.add_parser(
        "info", help="Show keyboard firmware, active profile, and module status"
    )
    p_info.add_argument(
        "--subdevices",
        action="store_true",
        help="Also probe Media Dock and Numpad firmware versions (read only)",
    )

    p_gm = sub.add_parser("game-mode", help="Toggle hardware Game Mode")
    p_gm.add_argument("state", choices=["on", "off"])

    p_dks = sub.add_parser("display-key-slots", help="Read or set D1..D4 active picture slots")
    dks_grp = p_dks.add_mutually_exclusive_group(required=True)
    dks_grp.add_argument("--get", action="store_true", help="Read active picture slots for D1..D4")
    dks_grp.add_argument(
        "--set",
        nargs=4,
        type=int,
        metavar=("D1", "D2", "D3", "D4"),
        choices=[1, 2, 3, 4, 5],
        help="Set active picture slots (1..5) for D1..D4",
    )

    p_prof = sub.add_parser("profile", help="Manage hardware profiles")
    p_prof_sub = p_prof.add_subparsers(dest="action", required=True)
    p_prof_set = p_prof_sub.add_parser("set", help="Switch active profile (1..5)")
    p_prof_set.add_argument("number", type=int, choices=[1, 2, 3, 4, 5])
    p_prof_set.add_argument("--slot", type=int, default=0)

    p_light = sub.add_parser("lighting", help="Configure RGB lighting")
    p_light_sub = p_light.add_subparsers(dest="action", required=True)
    p_light_set = p_light_sub.add_parser("set", help="Apply lighting effect")
    p_light_set.add_argument("effect")
    p_light_set.add_argument("--color", default="#00aaff")
    p_light_set.add_argument("--color2", default="#ff4000")
    p_light_set.add_argument("--dual", action="store_true")
    p_light_set.add_argument("--rainbow", action="store_true")
    p_light_set.add_argument("--brightness", type=int, default=80)
    p_light_set.add_argument("--speed", type=int, default=50)
    p_light_set.add_argument("--direction", default="right")
    p_light_set.add_argument("--profile", type=int, choices=[1, 2, 3, 4, 5])
    p_light_set.add_argument("--save", action="store_true", help="Persist effect to keyboard flash")

    p_pk = sub.add_parser("per-key", help="Set custom per-key RGB color")
    p_pk.add_argument("--matrix", type=int, required=True, help="Matrix index (0..125)")
    p_pk.add_argument("--color", required=True)
    p_pk.add_argument("--brightness", type=int, default=100)
    p_pk.add_argument("--save", action="store_true")

    p_key = sub.add_parser("key", help="Remap a key by DLL key ID")
    p_key.add_argument("src_dll_id", type=int)
    p_key.add_argument("target_value", type=int)

    p_macro = sub.add_parser("macro", help="Upload a simple macro from JSON steps")
    p_macro.add_argument("src_dll_id", type=int)
    p_macro.add_argument("steps_json")
    p_macro.add_argument("--mode", type=int, default=1)
    p_macro.add_argument("--repeats", type=int, default=1)

    p_dk = sub.add_parser("display-key", help="Upload image to display key D1..D4")
    p_dk.add_argument("key_index", type=int, choices=[1, 2, 3, 4])
    p_dk.add_argument("image_path")
    p_dk.add_argument("--profile", type=int, default=1, choices=[1, 2, 3, 4, 5])

    p_dock = sub.add_parser("dock", help="Media Dock controls")
    p_dock_sub = p_dock.add_subparsers(dest="action", required=True)
    p_clk = p_dock_sub.add_parser("sync-clock", help="Sync Media Dock clock to local time")
    p_clk.add_argument("--analog", action="store_true")
    p_clk.add_argument("--12hr", dest="is_12hr", action="store_true")
    p_ss = p_dock_sub.add_parser("screensaver", help="Upload 240x204 screensaver image")
    p_ss.add_argument("image_path")
    p_dock_sub.add_parser("status", help="Read live Media Dock apps and display settings")
    p_menus = p_dock_sub.add_parser("menus", help="Enable or disable Media Dock menu apps")
    p_menus.add_argument("--enable", default="", help="Comma-separated app names to enable")
    p_menus.add_argument("--disable", default="", help="Comma-separated app names to disable")
    p_dcol = p_dock_sub.add_parser("color", help="Set Media Dock menu accent color (#RRGGBB)")
    p_dcol.add_argument("hex_color")
    p_dbright = p_dock_sub.add_parser("brightness", help="Configure Media Dock display brightness")
    b_group = p_dbright.add_mutually_exclusive_group(required=True)
    b_group.add_argument("--sync", action="store_true", help="Sync with keyboard LED brightness")
    b_group.add_argument("--level", type=int, help="Independent display brightness (0..100)")
    p_dbright.add_argument("--profile", type=int, choices=[1, 2, 3, 4, 5])
    p_sscfg = p_dock_sub.add_parser(
        "screensaver-config", help="Configure screensaver, turn-off timer, and pixel shift"
    )
    ss_en = p_sscfg.add_mutually_exclusive_group()
    ss_en.add_argument("--enable", action="store_true")
    ss_en.add_argument("--disable", action="store_true")
    p_sscfg.add_argument("--type", dest="ss_type")
    p_sscfg.add_argument("--delay", type=int)
    to_en = p_sscfg.add_mutually_exclusive_group()
    to_en.add_argument("--turn-off-enable", action="store_true")
    to_en.add_argument("--turn-off-disable", action="store_true")
    p_sscfg.add_argument("--turn-off-delay", type=int)
    p_sscfg.add_argument("--pixel-shift", type=int)
    p_dock_sub.add_parser("reset-screensaver", help="Reset Media Dock screensaver image to default")
    p_ban = p_dock_sub.add_parser("banner", help="Upload 128x32 profile banner image or text")
    p_ban.add_argument("profile", type=int, choices=[1, 2, 3, 4, 5])
    ban_src = p_ban.add_mutually_exclusive_group(required=True)
    ban_src.add_argument("--text", help="Render banner text")
    ban_src.add_argument("--image", dest="image_path", help="Path to banner image")
    p_ban.add_argument("--accent", default="#00aaff", help="Accent hex color for rendered text")

    sub.add_parser("daemon", help="Run background telemetry and IPC daemon")

    p_gui = sub.add_parser("gui", help="Launch Qt 6 desktop application")
    p_gui.add_argument("--smoke-test", action="store_true", help="Instantiate window and exit 0")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    if args.subcommand == "daemon":
        EverestDaemon().serve_forever()
        return 0
    if args.subcommand == "gui":
        from ..gui.app import run_gui

        return run_gui(smoke_test=bool(args.smoke_test))

    req: dict[str, Any]
    if args.subcommand == "info":
        req = {"cmd": "info", "subdevices": bool(args.subdevices)}
    elif args.subcommand == "game-mode":
        req = {"cmd": "set_game_mode", "enabled": args.state == "on"}
    elif args.subcommand == "display-key-slots":
        if args.get:
            req = {"cmd": "get_display_key_slots"}
        else:
            req = {"cmd": "set_display_key_slots", "slots": list(args.set)}
    elif args.subcommand == "profile" and args.action == "set":
        req = {"cmd": "set_profile", "profile": args.number, "slot": args.slot}
    elif args.subcommand == "lighting" and args.action == "set":
        mode = "rainbow" if args.rainbow else ("dual" if args.dual else "single")
        req = {
            "cmd": "apply_lighting",
            "effect": args.effect,
            "color1": args.color,
            "color2": args.color2,
            "color_mode": mode,
            "brightness": args.brightness,
            "speed": args.speed,
            "direction": args.direction,
            "profile": args.profile,
            "save_flash": args.save,
        }
    elif args.subcommand == "per-key":
        req = {
            "cmd": "apply_custom",
            "colors": {str(args.matrix): args.color},
            "brightness": args.brightness,
            "save_flash": args.save,
        }
    elif args.subcommand == "key":
        req = {"cmd": "remap_key", "src_dll_id": args.src_dll_id, "value": args.target_value}
    elif args.subcommand == "macro":
        req = {
            "cmd": "set_macro",
            "src_dll_id": args.src_dll_id,
            "steps": json.loads(args.steps_json),
            "mode": args.mode,
            "repeats": args.repeats,
        }
    elif args.subcommand == "display-key":
        req = {
            "cmd": "upload_display_key",
            "key_index": args.key_index,
            "image_path": args.image_path,
            "profile": args.profile,
        }
    elif args.subcommand == "dock" and args.action == "sync-clock":
        req = {"cmd": "sync_clock", "is_digital": not args.analog, "is_12hr": args.is_12hr}
    elif args.subcommand == "dock" and args.action == "screensaver":
        req = {"cmd": "upload_screensaver", "image_path": args.image_path}
    elif args.subcommand == "dock" and args.action == "status":
        req = {"cmd": "get_dock_settings"}
    elif args.subcommand == "dock" and args.action == "menus":
        menu_patch: dict[str, bool] = {}
        for item in args.enable.split(","):
            name = item.strip().lower()
            if name:
                if name not in DOCK_MENU_APP_NAMES:
                    parser.error(
                        f"Unknown dock app '{name}'. Valid: {', '.join(DOCK_MENU_APP_NAMES)}"
                    )
                menu_patch[name] = True
        for item in args.disable.split(","):
            name = item.strip().lower()
            if name:
                if name not in DOCK_MENU_APP_NAMES:
                    parser.error(
                        f"Unknown dock app '{name}'. Valid: {', '.join(DOCK_MENU_APP_NAMES)}"
                    )
                menu_patch[name] = False
        if not menu_patch:
            parser.error("Provide --enable and/or --disable app names")
        req = {"cmd": "set_dock_settings", "menus": menu_patch}
    elif args.subcommand == "dock" and args.action == "color":
        req = {"cmd": "set_dock_settings", "menu_color": args.hex_color}
    elif args.subcommand == "dock" and args.action == "brightness":
        req = {"cmd": "set_dock_settings", "display_brightness_sync": bool(args.sync)}
        if not args.sync:
            req["display_brightness"] = max(0, min(100, int(args.level)))
        if args.profile is not None:
            req["profile"] = args.profile
    elif args.subcommand == "dock" and args.action == "screensaver-config":
        req = {"cmd": "set_dock_settings"}
        if args.enable:
            req["screensaver_enabled"] = True
        elif args.disable:
            req["screensaver_enabled"] = False
        if args.ss_type is not None:
            req["screensaver_type"] = args.ss_type
        if args.delay is not None:
            req["screensaver_delay_sec"] = args.delay
        if args.turn_off_enable:
            req["turn_off_enabled"] = True
        elif args.turn_off_disable:
            req["turn_off_enabled"] = False
        if args.turn_off_delay is not None:
            req["turn_off_sec"] = args.turn_off_delay
        if args.pixel_shift is not None:
            req["pixel_shift_time"] = args.pixel_shift
    elif args.subcommand == "dock" and args.action == "reset-screensaver":
        req = {"cmd": "reset_dock_screensaver", "mask": 1}
    elif args.subcommand == "dock" and args.action == "banner":
        req = {"cmd": "upload_dock_banner", "profile": args.profile, "accent": args.accent}
        if args.image_path:
            req["image_path"] = args.image_path
        else:
            req["text"] = args.text
    else:
        parser.error("Unsupported command")
        return 2

    try:
        resp = _dispatch(req, direct=bool(args.direct))
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(resp, indent=2))
    return 0 if resp.get("ok") else 1
