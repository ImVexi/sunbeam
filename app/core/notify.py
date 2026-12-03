"""Desktop notifications through KDE's own notification service.

Using notify-send rather than a bespoke popup means notifications land in the system
tray, honour Do Not Disturb, and survive this app crashing. The sender is injectable so
tests never pop a real notification on someone's screen.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from typing import Callable, Optional

APP_NAME = "iPad Bridge"

# Only events a person can act on. Telemetry numbers do not belong here: alerting on
# values trains people to ignore alerts.
EVENT_LINK_UP = "link_up"
EVENT_LINK_DOWN = "link_down"
EVENT_UPLINK_CHANGED = "uplink_changed"
EVENT_PASSTHROUGH_FAILED = "passthrough_failed"

_TITLES = {
    EVENT_LINK_UP: "Client connected",
    EVENT_LINK_DOWN: "Client disconnected",
    EVENT_UPLINK_CHANGED: "Internet route changed",
    EVENT_PASSTHROUGH_FAILED: "A connected client has no internet",
}

_URGENCY = {
    EVENT_LINK_UP: "low",
    EVENT_LINK_DOWN: "normal",
    EVENT_UPLINK_CHANGED: "normal",
    EVENT_PASSTHROUGH_FAILED: "critical",
}


DND_REASON = (
    "Do Not Disturb is on in Plasma. Plasma engages it while the screen is shared or "
    "mirrored, and it replaces the banner with a history entry."
)


@dataclass(frozen=True)
class Delivery:
    """What the desktop actually did with a notification.

    The server answering is not the same as a popup appearing. Plasma accepts every
    notification and assigns an id even while Do Not Disturb is engaged, then files it
    into history without drawing anything. Calling that success is how a silent desktop
    goes unnoticed for a session.
    """

    delivered: bool
    accepted: bool
    reason: str = ""


@dataclass
class Notification:
    event: str
    body: str

    @property
    def title(self) -> str:
        return _TITLES.get(self.event, APP_NAME)

    @property
    def urgency(self) -> str:
        return _URGENCY.get(self.event, "normal")


def _inhibited() -> Optional[bool]:
    """Ask the notification server whether Do Not Disturb is engaged.

    Returns None when the answer cannot be read, which is not the same as False: an
    unknown state is reported as unknown rather than assumed to be clear.
    """
    if shutil.which("gdbus") is None:
        return None
    command = [
        "gdbus", "call", "--session",
        "--dest", "org.freedesktop.Notifications",
        "--object-path", "/org/freedesktop/Notifications",
        "--method", "org.freedesktop.DBus.Properties.Get",
        "org.freedesktop.Notifications", "Inhibited",
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    reply = result.stdout.lower()
    if "true" in reply:
        return True
    if "false" in reply:
        return False
    return None


def default_sender(args: list) -> bool:
    """Deliver through D-Bus first, then fall back to notify-send.

    notify-send reports success even when nothing is displayed, so the D-Bus call is
    used as the primary path: it returns the notification id the server assigned,
    which is proof the server took it rather than proof the process exited zero.
    """
    notification_id = _send_dbus(args)
    if notification_id is not None:
        return notification_id > 0
    return _send_cli(args)


def _split_args(args: list) -> tuple:
    title, body = args[-2], args[-1]
    urgency = "normal"
    if "--urgency" in args:
        urgency = args[args.index("--urgency") + 1]
    return title, body, urgency


def _send_dbus(args: list) -> Optional[int]:
    if shutil.which("gdbus") is None:
        return None
    title, body, urgency = _split_args(args)
    timeout = 15000 if urgency == "critical" else 8000
    command = [
        "gdbus", "call", "--session",
        "--dest", "org.freedesktop.Notifications",
        "--object-path", "/org/freedesktop/Notifications",
        "--method", "org.freedesktop.Notifications.Notify",
        APP_NAME, "0", "", title, body, "[]", "{}", str(timeout),
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    # gdbus prints "(uint32 38,)" - the id is proof of acceptance.
    digits = "".join(ch for ch in result.stdout if ch.isdigit())
    return int(digits) if digits else None


def _send_cli(args: list) -> bool:
    if shutil.which("notify-send") is None:
        return False
    try:
        subprocess.run(args, check=False, timeout=5, capture_output=True, text=True)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def build_args(notification: Notification) -> list:
    return ["notify-send", "--app-name", APP_NAME,
            "--urgency", notification.urgency,
            notification.title, notification.body]


def send(notification: Notification, sender: Optional[Callable[[list], bool]] = None) -> Delivery:
    """Deliver one notification and report what the desktop did with it."""
    inhibited = _inhibited() if sender is None else None
    accepted = (sender or default_sender)(build_args(notification))
    if not accepted:
        return Delivery(delivered=False, accepted=False,
                        reason="the notification service did not accept it")
    if inhibited:
        return Delivery(delivered=False, accepted=True, reason=DND_REASON)
    return Delivery(delivered=True, accepted=True)


def link_up(interface: str, link_type: str, detail: str,
            sender: Optional[Callable[[list], bool]] = None) -> Delivery:
    return send(Notification(
        EVENT_LINK_UP,
        f"{link_type} on {interface}. {detail}".strip(),
    ), sender)


def link_down(interface: str, sender: Optional[Callable[[list], bool]] = None) -> Delivery:
    return send(Notification(EVENT_LINK_DOWN, f"{interface} is no longer connected."), sender)


def uplink_changed(previous: str, current: str,
                   sender: Optional[Callable[[list], bool]] = None) -> Delivery:
    return send(Notification(
        EVENT_UPLINK_CHANGED,
        f"Internet now goes out through {current}"
        + (f" (was {previous})." if previous else "."),
    ), sender)


def passthrough_failed(interface: str, reason: str,
                       sender: Optional[Callable[[list], bool]] = None) -> Delivery:
    return send(Notification(
        EVENT_PASSTHROUGH_FAILED,
        f"{interface} is connected but traffic is not reaching the internet. {reason}".strip(),
    ), sender)
