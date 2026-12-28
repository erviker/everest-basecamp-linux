"""Safe Linux PC action dispatcher and desktop notifications."""

from __future__ import annotations

import logging
import shlex
import shutil
import subprocess
from typing import Callable, Protocol

log = logging.getLogger(__name__)


class ActionBinding(Protocol):
    """Any configuration binding describing a Linux PC action."""

    @property
    def action_type(self) -> str: ...

    @property
    def action_value(self) -> str: ...


def send_desktop_notification(title: str, summary: str) -> bool:
    """Send a desktop notification via notify-send or freedesktop dbus-send."""
    notify_send = shutil.which("notify-send")
    try:
        if notify_send:
            subprocess.Popen(
                [notify_send, "--app-name=Everest Base Camp", title, summary],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        dbus_send = shutil.which("dbus-send")
        if dbus_send:
            subprocess.Popen(
                [
                    dbus_send,
                    "--session",
                    "--dest=org.freedesktop.Notifications",
                    "--type=method_call",
                    "/org/freedesktop/Notifications",
                    "org.freedesktop.Notifications.Notify",
                    "string:Everest Base Camp",
                    "uint32:0",
                    "string:input-keyboard",
                    f"string:{title}",
                    f"string:{summary}",
                    "array:string:",
                    "dict:string:variant:",
                    "int32:5000",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
    except OSError as exc:
        log.warning("Failed to send desktop notification: %s", exc)
    return False


def dispatch_action(
    cfg: ActionBinding,
    switch_profile_cb: Callable[[int], None] | None = None,
) -> bool:
    """Execute the configured PC action safely without shell interpolation."""
    kind = cfg.action_type.strip().lower()
    value = cfg.action_value.strip()
    if kind in ("", "none"):
        return False

    try:
        if kind == "command" and value:
            args = shlex.split(value)
            if args:
                subprocess.Popen(
                    args,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                return True
        elif kind == "url" and value:
            if value.startswith(("http://", "https://")):
                xdg_open = shutil.which("xdg-open")
                if xdg_open:
                    subprocess.Popen(
                        [xdg_open, value],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True,
                    )
                    return True
        elif kind == "media":
            playerctl = shutil.which("playerctl")
            if playerctl and value in ("play-pause", "play", "pause", "next", "previous", "stop"):
                subprocess.Popen(
                    [playerctl, value], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )
                return True
        elif kind == "volume":
            wpctl = shutil.which("wpctl")
            if not wpctl:
                return False
            if value == "mute":
                subprocess.Popen([wpctl, "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"])
                return True
            if value == "up":
                subprocess.Popen([wpctl, "set-volume", "@DEFAULT_AUDIO_SINK@", "5%+"])
                return True
            if value == "down":
                subprocess.Popen([wpctl, "set-volume", "@DEFAULT_AUDIO_SINK@", "5%-"])
                return True
        elif kind == "profile" and switch_profile_cb is not None:
            prof = int(value)
            if 1 <= prof <= 5:
                switch_profile_cb(prof)
                return True
        elif kind == "lock":
            loginctl = shutil.which("loginctl")
            if loginctl:
                subprocess.Popen([loginctl, "lock-session"])
                return True
    except (OSError, ValueError) as exc:
        log.warning("Failed to run action %s(%s): %s", kind, value, exc)
    return False
