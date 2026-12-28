"""USB HID protocol constants for the Mountain Everest Max (3282:0001)."""

from __future__ import annotations

USB_VID = 0x3282
USB_PID = 0x0001
VENDOR_USAGE_PAGE = 0xFF00
REPORT_SIZE = 64
HIDRAW_REPORT_SIZE = 65  # Leading 0x00 report ID byte + 64 byte payload

# Subdevice IDs reported by feature query AA 55 21 <target> -> AA 55 80
SUBDEV_VID = 0x060B
SUBDEV_PID_DOCK = 0x7A1F
SUBDEV_PID_NUMPAD = 0x7A20

TARGET_KEYBOARD = 0
TARGET_DOCK_INFO = 1
TARGET_NUMPAD_INFO = 2
TARGET_DOCK_PIC = 3
TARGET_NUMPAD_PIC = 4

# Feature report status codes
STATUS_OK_FA = 0xFA
STATUS_BUSY = 0xFB
STATUS_OK_FC = 0xFC
STATUS_ERROR = 0xFE

# Output command headers
CMD_GET_FW_INFO = (0x11, 0x00)
CMD_GET_MACRO = (0x11, 0x02)
CMD_GET_FW_LAYOUT = (0x11, 0x12)
CMD_EXTEND_INFO = (0x11, 0x14)
CMD_AP_ENABLE = (0x11, 0x80)
CMD_SET_PC_INFO = (0x11, 0x81)
CMD_SET_EQ_INFO = (0x11, 0x82)
CMD_SET_VOLUME_INFO = (0x11, 0x83)
CMD_CLOCK_INFO = (0x11, 0x84)
CMD_SETTING = 0x12
CMD_SAVE_FLASH = (0x13, 0x55)
CMD_RESET_MMDOCK_PIC = (0x13, 0x41)
CMD_RESET_NUMPAD_PIC = (0x13, 0x42)
CMD_SWITCH_PROFILE = (0x14, 0x00)
CMD_MACRO_HEADER = (0x14, 0x18)
CMD_CHANGE_KEY = (0x14, 0x20)
CMD_CHANGE_SHORTCUT = (0x14, 0x21)
CMD_CHANGE_EFFECT = (0x14, 0x2C)
CMD_CHANGE_BAR_EFFECT = (0x14, 0x2D)
CMD_SET_CUSTOM_TABLE = (0x14, 0xA0)
CMD_MACRO_DATA = 0x15
CMD_LAUNCH_CONTENT = 0x17
CMD_DISPLAY_KEY_PIC = 0x1C
CMD_EXIT_PIC_MODE = (0x1D, 0x00)

# Failure header returned by firmware
REPLY_ERROR_HEADER = bytes((0xFF, 0xAA))

# Per-command timeouts (seconds) recovered from SDKDLL.dll
TIMEOUT_DEFAULT = 0.6
TIMEOUT_SWITCH_PROFILE = 0.95
TIMEOUT_SYNC_EFFECT = 1.0
TIMEOUT_GET_MACRO = 1.0
TIMEOUT_SAVE_FLASH = 1.3
TIMEOUT_SET_EXTEND = 2.8
TIMEOUT_RESET_KEYS = 3.0
TIMEOUT_RESET_PIC = 5.0
TIMEOUT_ABORT_PIC = 2.0
TIMEOUT_PIC_QUERY = 1.0

# Async event report IDs (ignored while matching command replies)
ASYNC_REPORT_MIN = 0x01
ASYNC_REPORT_MAX = 0x0A

# Hardware capacity
NUM_PROFILES = 5
NUM_EFFECT_SLOTS = 9
NUM_CUSTOM_KEYS = 126
NUM_DISPLAY_KEYS = 4

# Image dimensions (RGB565 little endian)
DOCK_SCREENSAVER_SIZE = (240, 204)
DOCK_BANNER_SIZE = (128, 32)
DISPLAY_KEY_SIZE = (72, 72)
GALLERY_SIZE = 30  # shared 72x72 images, selected on D1..D4 as index + 1

# Media Dock menu indices reported in FW_EXTEND_INFO.byMMDockMenuIndex
# Follows nibble scheme: (menu_bit + 1) << 4 | sub_item
DOCK_MENU_APP_NAMES: tuple[str, ...] = (
    "clock",
    "profile",
    "lighting",
    "volume",
    "brightness",
    "pc_info",
    "apm",
    "custom_mode",
)
DOCK_MENU_VOLUME = 65
DOCK_MENU_BRIGHTNESS = 81
DOCK_MENU_CPU = 97
DOCK_MENU_GPU = 98
DOCK_MENU_DISK = 99
DOCK_MENU_NET = 100
DOCK_MENU_RAM = 101
DOCK_MENU_APM = 113
DOCK_MENU_CUSTOM = 130
DOCK_MENU_EFFECTS: dict[int, str] = {
    49: "static",
    50: "wave",
    51: "tornado",
    52: "breathing",
    53: "reactive",
    54: "matrix",
    55: "custom",
    56: "yeti",
    57: "off",
}
DOCK_BUTTON_NAMES: tuple[str, ...] = (
    "prev",
    "play_pause",
    "next",
    "mute",
    "scroll_left",
    "scroll_right",
)

# PC Info metric indices for CMD_SET_PC_INFO
PC_INFO_CPU = 0
PC_INFO_GPU = 1
PC_INFO_DISK = 2
PC_INFO_NET = 3
PC_INFO_RAM = 4
PC_INFO_KPM = 5


def pad64(data: bytes | bytearray) -> bytes:
    """Return a 64 byte packet padded with trailing zeroes."""
    if len(data) > REPORT_SIZE:
        raise ValueError(f"Packet length {len(data)} exceeds {REPORT_SIZE} bytes")
    return bytes(data) + b"\x00" * (REPORT_SIZE - len(data))
