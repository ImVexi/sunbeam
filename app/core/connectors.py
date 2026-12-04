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
import subprocess
from dataclasses import dataclass
from typing import Iterable, List, Optional, Sequence

# Installed by packaging/install.sh; the only path sudoers grants the user.
CONNECTOR_HELPER = "/usr/local/lib/sunbeam/display-priv"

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


# --- persisted undo record ---------------------------------------------------
#
# Switching a panel off without writing down how to put it back is how a crash leaves
# the laptop dark. The record is the same file scripts/vdisplay uses (vd-panel.state),
# so the guard timer, `vdisplay stop` and the app's own startup all share one source of
# truth. It is written BEFORE the first privileged write and removed only after the
# machine has been read back and shows the panel lit.

def undo_path() -> str:
    override = os.environ.get("SUNBEAM_PANEL_STATE")
    if override:
        return override
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "sunshine", "vd-panel.state")


def first_backlight(backlight_root: str = "/sys/class/backlight") -> str:
    try:
        for entry in sorted(os.listdir(backlight_root)):
            if os.path.isdir(os.path.join(backlight_root, entry)):
                return entry
    except OSError:
        pass
    return ""


def record_undo(
    name: str,
    connectors: Optional[Sequence[Connector]] = None,
    backlight_root: str = "/sys/class/backlight",
    path: Optional[str] = None,
) -> str:
    """Persist what has to be put back. Raises OSError if it cannot be written."""
    path = path or undo_path()
    connectors = list(connectors if connectors is not None else scan_connectors())
    target = find(connectors, name)
    drm = os.path.basename(target.sysfs) if target is not None else f"card0-{name}"
    lines = [f"drm={drm}"]
    bl = first_backlight(backlight_root) if (target is None or target.is_internal) else ""
    if bl:
        lines.append(f"bl={bl}")
    lines.append(f"pid={os.getpid()}")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)
    return path


def read_undo(path: Optional[str] = None) -> dict:
    record: dict = {}
    try:
        with open(path or undo_path(), "r", encoding="utf-8") as handle:
            for line in handle:
                key, sep, value = line.strip().partition("=")
                if sep:
                    record[key] = value
    except OSError:
        return {}
    return record


def clear_undo(path: Optional[str] = None) -> None:
    try:
        os.unlink(path or undo_path())
    except OSError:
        pass


def alt_argv(argv: Sequence[str]) -> Optional[List[str]]:
    """The other spelling of a helper call (legacy `connector`/`backlight N` versus
    `panel`/`backlight NAME VALUE`), so the app works with either helper generation."""
    argv = list(argv)
    for i, word in enumerate(argv):
        if word == "connector" and len(argv) == i + 3:
            return argv[:i] + ["panel", argv[i + 1], argv[i + 2]]
        if word == "panel" and len(argv) == i + 3:
            return argv[:i] + ["connector", argv[i + 1], argv[i + 2]]
    return None


def run_helper(argv: Sequence[str], runner=None, timeout: int = 15, alts=()) -> bool:
    """Run one privileged helper call, trying the alternate spelling on failure.

    Only the exit status of the *attempt* is reported here; callers still read the
    machine back, because an exit status alone proves nothing.
    """
    runner = runner or subprocess.run
    candidates = [list(argv)]
    alt = alt_argv(argv)
    if alt:
        candidates.append(alt)
    candidates.extend(list(a) for a in alts)
    for candidate in candidates:
        try:
            result = runner(candidate, capture_output=True, text=True, timeout=timeout, check=False)
        except (OSError, subprocess.SubprocessError):
            continue
        if getattr(result, "returncode", 1) == 0:
            return True
    return False


def restore_panel(
    runner=None,
    helper: str = CONNECTOR_HELPER,
    drm_root: str = "/sys/class/drm",
    backlight_root: str = "/sys/class/backlight",
    path: Optional[str] = None,
) -> tuple[bool, str]:
    """Undo a recorded panel-off. The record survives unless the panel is verifiably lit."""
    runner = runner or subprocess.run
    record = read_undo(path)
    if not record.get("drm"):
        return True, "nothing recorded"
    drm = record["drm"]
    name = drm.split("-", 1)[1] if "-" in drm else drm
    bl = record.get("bl", "")
    if not run_helper(argv_set_status(name, ON, helper), runner):
        pass  # fall through: the read-back below is the judge
    if bl:
        run_helper(
            ["sudo", "-n", helper, "backlight", bl, "0"],
            runner,
            alts=[["sudo", "-n", helper, "backlight", "0"]],
        )
    status = _read(os.path.join(drm_root, drm, "status"))
    power = _read(os.path.join(backlight_root, bl, "bl_power")) if bl else ""
    if status != "connected":
        return False, f"{drm} status={status or 'unreadable'} after restore; record kept"
    if bl and power not in ("", "0"):
        return False, f"{bl} bl_power={power} after restore; record kept"
    clear_undo(path)
    return True, f"{drm} restored"
