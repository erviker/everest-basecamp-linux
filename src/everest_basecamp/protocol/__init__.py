"""Protocol builders and device facade for Mountain Everest Max."""

from .device import DeviceCommandError, EverestDevice, FirmwareInfo, SubDeviceInfo
from .dock import ExtendInfo
from .events import DisplayKeyEvent, EventParser, HardwareEvent
from .keys import MacroStep, modifier_mask
from .lighting import Effect, LightingSpec, parse_hex_color, ui_speed_to_fw

__all__ = [
    "DeviceCommandError",
    "DisplayKeyEvent",
    "Effect",
    "EventParser",
    "EverestDevice",
    "ExtendInfo",
    "FirmwareInfo",
    "HardwareEvent",
    "LightingSpec",
    "MacroStep",
    "SubDeviceInfo",
    "modifier_mask",
    "parse_hex_color",
    "ui_speed_to_fw",
]
