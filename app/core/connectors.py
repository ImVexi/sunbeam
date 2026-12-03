"""Physical connector control through DRM sysfs.

Why this exists
---------------
KScreen will not take a physical output away when it is the last one left. It prints
``Disabling output 3``, exits 0, and ``kscreen-doctor -o`` still reports the panel
enabled at ``0,0`` holding priority 1. Two things follow: the internal screen stays
lit, and the virtual output can never become primary because priority 1 is occupied.
Asking KScreen again, in one batched call or with the config file rewritten, fails
the same way.

Writing ``off`` to the connector's ``status`` attribute removes the output below the
compositor. KWin re-reads the connector list, drops the output, and promotes whatever
remains - which is the virtual display. ``on`` puts it back at its native mode.
The backlight is separate: the panel can be off the bus and still burning
(``bl_power`` 0), so solo mode sets 4 and restore sets 0.

Everything here is planning and parsing. Writes go through the privileged helper so
the app itself never runs as root (see ``CONNECTOR_HELPER``).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Iterable, List, Optional, Sequence

# Installed by packaging/install.sh; the only path sudoers grants the user.
CONNECTOR_HELPER = "/usr/local/lib/ipad-bridge/display-priv"

INTERNAL_PREFIXES = ("eDP", "LVDS", "DSI")
VIRTUAL_MARKERS = ("Virtual", "virtual")

ON = "on"
OFF = "off"


@dataclass
class Connector:
    """One DRM connector as it appears under /sys/class/drm."""

    name: str            # "eDP-1", "DP-1", "Virtual-Monitor"
    sysfs: str           # "/sys/class/drm/card0-eDP-1"
    status: str          # "connected" | "disconnected" | "unknown"
    enabled: str         # "enabled" | "disabled"

    @property
    def connected(self) -> bool:
        return self.status == "connected"

    @property
    def is_internal(self) -> bool:
        """The laptop's own panel, by connector naming convention."""
        return self.name.startswith(INTERNAL_PREFIXES)

    @property
    def is_virtual(self) -> bool:
        return any(marker in self.name for marker in VIRTUAL_MARKERS)

    @property
    def status_path(self) -> str:
        return os.path.join(self.sysfs, "status")

    @property
    def can_be_disabled(self) -> bool:
        """Real, lit, physical outputs only - never the virtual one."""
        return self.connected and not self.is_virtual


def _read(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read().strip()
    except OSError:
        return ""


def scan_connectors(root: str = "/sys/class/drm") -> List[Connector]:
    """Enumerate card*-* connector directories, in a stable order."""
    try:
        entries = sorted(os.listdir(root))
    except OSError:
        return []

    found: List[Connector] = []
    for entry in entries:
        # card0-DP-1, card0-eDP-1, card0-Virtual-Monitor; skip card0 itself.
        if not entry.startswith("card") or "-" not in entry:
            continue
        sysfs = os.path.join(root, entry)
        status_path = os.path.join(sysfs, "status")
        if not os.path.exists(status_path):
            continue
        name = entry.split("-", 1)[1]
        found.append(
            Connector(
                name=name,
                sysfs=sysfs,
                status=_read(status_path),
                enabled=_read(os.path.join(sysfs, "enabled")),
            )
        )
    return found


def disable_candidates(connectors: Iterable[Connector]) -> List[Connector]:
    """What the user may choose to switch off, internal panel first."""
    candidates = [c for c in connectors if c.can_be_disabled]
    candidates.sort(key=lambda c: (not c.is_internal, c.name))
    return candidates


def default_target(connectors: Sequence[Connector]) -> Optional[str]:
    """Prefer the internal panel; fall back to the first connected output."""
    for connector in connectors:
        if connector.is_internal and connector.can_be_disabled:
            return connector.name
    candidates = disable_candidates(connectors)
    return candidates[0].name if candidates else None


def find(connectors: Iterable[Connector], name: str) -> Optional[Connector]:
    for connector in connectors:
        if connector.name == name:
            return connector
    return None


def argv_set_status(name: str, state: str, helper: str = CONNECTOR_HELPER) -> List[str]:
    """Privileged argv that takes a connector on or off the bus."""
    if state not in (ON, OFF):
        raise ValueError(f"invalid connector state: {state}")
    if not name or "/" in name:
        raise ValueError(f"invalid connector name: {name}")
    return ["sudo", "-n", helper, "connector", name, state]


def argv_set_backlight(power: int, helper: str = CONNECTOR_HELPER) -> List[str]:
    """bl_power 4 = backlight off, 0 = on. Anything else is refused."""
    if power not in (0, 4):
        raise ValueError(f"invalid backlight power: {power}")
    return ["sudo", "-n", helper, "backlight", str(power)]


def plan_solo(name: Optional[str], connectors: Optional[Sequence[Connector]] = None) -> List[List[str]]:
    """Argv list that leaves only the virtual output lit.

    Order is load-bearing: the connector goes off the bus first, so the layout step
    that follows is not competing with an output that owns priority 1.
    """
    connectors = list(connectors if connectors is not None else scan_connectors())
    target = name or default_target(connectors)
    if target is None:
        raise ValueError("no display can be switched off")
    return [argv_set_status(target, OFF), argv_set_backlight(4)]


def plan_restore(name: Optional[str], connectors: Optional[Sequence[Connector]] = None) -> List[List[str]]:
    """Put a connector back on the bus, lit, in that order."""
    connectors = list(connectors if connectors is not None else scan_connectors())
    target = name or default_target(connectors)
    if target is None:
        raise ValueError("no display to restore")
    return [argv_set_status(target, ON), argv_set_backlight(0)]


def verify_state(
    name: str,
    want: str,
    connectors: Optional[Sequence[Connector]] = None,
    backlight_root: str = "/sys/class/backlight",
) -> tuple[bool, str]:
    """Read the machine back and say whether the change actually landed.

    Exit codes are worthless here: the whole failure mode this module exists for is a
    command that reports success while nothing changed.
    """
    connectors = list(connectors if connectors is not None else scan_connectors())
    connector = find(connectors, name)
    if connector is None:
        return False, f"{name} is not present under /sys/class/drm"

    expected = "connected" if want == ON else "disconnected"
    if connector.status != expected:
        return False, f"{name} status={connector.status}, expected {expected}"

    if not connector.is_internal:
        return True, f"{name} {connector.status}"

    power = _read(os.path.join(backlight_root, "intel_backlight", "bl_power"))
    if power == "":
        return True, f"{name} {connector.status} (no backlight node)"
    wanted_power = "0" if want == ON else "4"
    if power != wanted_power:
        return False, f"{name} {connector.status} but bl_power={power}, expected {wanted_power}"
    return True, f"{name} {connector.status}, backlight bl_power={power}"
