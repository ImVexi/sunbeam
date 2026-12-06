"""Display management via KScreen.

Planning only: every method either parses output or returns an argv list. Execution is the
caller's job, through an injected runner, so the module stays testable without a compositor.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, List, Optional, Tuple

from .connectors import (
    disable_candidates,
    find as find_connector,
    plan_restore,
    plan_solo,
    scan_connectors,
)
from .kscreen import (
    KScreenOutput,
    is_portal_output,
    panel_output,
    parse_kscreen_doctor_output,
)

# Sunshine maps absolute pointer input in captured (physical) pixel space while KWin
# interprets it in logical space, so any output scale displaces the cursor by that factor.
# The virtual display therefore runs at scale 1.0 (DECISIONS.md D4).
VIRTUAL_SCALE = 1.0
VIRTUAL_ORIGIN = (0, 0)
# Fallback only, used when the panel's geometry cannot be read. The offset is the
# panel's own width, never a fixed number: the virtual output sits immediately to the
# right of whatever the panel currently reports.
PANEL_WIDTH_FALLBACK = 1920


class DisplayMode(Enum):
    IDLE = "idle"          # no stream: laptop panel normal
    EXTENDED = "extended"  # virtual primary, panel to the right
    ONLY = "only"          # virtual primary, panel off


@dataclass
class DisplayPlan:
    mode: DisplayMode
    argv: List[str]
    # Privileged connector work (sysfs) that must happen around the kscreen call.
    # Solo needs the panel off the bus *before* any layout is applied, because a
    # panel holding priority 1 blocks the virtual output from becoming primary.
    panel_ops: List[List[str]] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.argv or self.panel_ops)


class DisplayManager:
    def __init__(
        self,
        kscreen_doctor_bin: str = "kscreen-doctor",
        command_runner: Optional[Callable] = None,
        connector_scanner: Optional[Callable] = None,
    ) -> None:
        self.kscreen_doctor_bin = kscreen_doctor_bin
        self.command_runner = command_runner or subprocess.run
        self._scan = connector_scanner or scan_connectors

    # ---- reading -----------------------------------------------------------

    def list_outputs(self) -> List[KScreenOutput]:
        try:
            result = self.command_runner(
                [self.kscreen_doctor_bin, "-o"],
                capture_output=True,
                text=True,
                timeout=5,
            )
        except (OSError, subprocess.SubprocessError):
            return []
        if getattr(result, "returncode", 1) != 0:
            return []
        return parse_kscreen_doctor_output(getattr(result, "stdout", "") or "")

    def find_virtual_output(
        self, outputs: Optional[List[KScreenOutput]] = None
    ) -> Optional[KScreenOutput]:
        for output in outputs if outputs is not None else self.list_outputs():
            if is_portal_output(output):
                return output
        return None

    def find_panel(self, outputs: Optional[List[KScreenOutput]] = None) -> Optional[KScreenOutput]:
        return panel_output(outputs if outputs is not None else self.list_outputs())

    def is_stream_live(self) -> bool:
        """A stream is live exactly when the portal virtual output exists."""
        return self.find_virtual_output() is not None

    # ---- planning ----------------------------------------------------------

    def connectors(self):
        """Live connector list, or an empty list on a machine without DRM."""
        return list(self._scan())

    def disable_targets(self) -> List[dict]:
        """What the UI offers in its display picker: real outputs, panel first."""
        return [
            {
                "name": c.name,
                "label": f"{c.name} (internal)" if c.is_internal else c.name,
                "status": c.status,
                "internal": c.is_internal,
                "connected": c.connected,
            }
            for c in disable_candidates(self.connectors())
        ]

    def _resolve_panel_name(
        self,
        outputs: List[KScreenOutput],
        connectors,
        target: Optional[str],
    ) -> Optional[str]:
        """Which output this mode acts on: the user's pick, else the internal panel.

        The connector scan and the KScreen list must agree. A container or a VM can
        expose connector directories the compositor never lists (this host has a
        phantom `Unknown-1`), and planning against a name KScreen does not know
        produces an empty plan that looks like "nothing to do".
        """
        if target:
            return target
        known = {o.name for o in outputs}
        # An internal panel counts even when it is off the bus: solo mode removes it
        # from KScreen entirely, and that is exactly when the restore path needs to
        # know which connector to bring back.
        internal = [
            c.name
            for c in connectors
            if c.is_internal and (c.name in known or c.status == "disconnected")
        ]
        if internal:
            return internal[0]
        for candidate in disable_candidates(connectors):
            if candidate.name in known:
                return candidate.name
        found = self.find_panel(outputs)
        return found.name if found else None

    def plan_mode(
        self,
        mode: DisplayMode,
        outputs: Optional[List[KScreenOutput]] = None,
        target: Optional[str] = None,
    ) -> DisplayPlan:
        """Build the work needed to reach `mode`. Empty plan means already there.

        Two mechanisms, in a deliberate order:

        * `panel_ops` - privileged sysfs writes that take a connector on or off the bus.
          This is the only reliable way to switch the internal panel off; KScreen
          accepts `output.X.disable` and does nothing.
        * `argv` - kscreen-doctor for position, scale and priority, applied *after*
          the connector state is right, because priority changes are refused while a
          physical output still holds priority 1.
        """
        outputs = outputs if outputs is not None else self.list_outputs()
        connectors = self.connectors()
        virtual = self.find_virtual_output(outputs)

        panel_name = self._resolve_panel_name(outputs, connectors, target)
        panel_connector = find_connector(connectors, panel_name) if panel_name else None
        panel = None
        if panel_name:
            panel = next((o for o in outputs if o.name == panel_name), None)

        ops: List[List[str]] = []
        args: List[str] = []

        if mode is DisplayMode.IDLE:
            if panel_connector is not None and panel_connector.status == "disconnected":
                ops.extend(self._restore_ops(panel_name, connectors))
            if panel is not None:
                if not panel.enabled:
                    args.append(f"output.{panel.name}.enable")
                if (panel.x, panel.y) != (0, 0):
                    args.append(f"output.{panel.name}.position.0,0")
                if panel.priority != 1:
                    args.append(f"output.{panel.name}.priority.1")
            return DisplayPlan(mode, [self.kscreen_doctor_bin, *args] if args else [], ops)

        if virtual is None:
            return DisplayPlan(mode, [], [])

        if not virtual.enabled:
            args.append(f"output.{virtual.name}.enable")
        if abs(virtual.scale - VIRTUAL_SCALE) > 1e-6:
            args.append(f"output.{virtual.name}.scale.{VIRTUAL_SCALE}")

        if mode is DisplayMode.ONLY:
            # The origin is only free once the panel is off the bus, so the position is
            # asserted after the connector work rather than before it.
            if panel_connector is not None and panel_connector.status != "disconnected":
                ops.extend(plan_solo(panel_name, connectors))
            if (virtual.x, virtual.y) != VIRTUAL_ORIGIN:
                args.append(
                    f"output.{virtual.name}.position.{VIRTUAL_ORIGIN[0]},{VIRTUAL_ORIGIN[1]}"
                )
            if virtual.priority != 1:
                args.append(f"output.{virtual.name}.priority.1")
            return DisplayPlan(mode, [self.kscreen_doctor_bin, *args] if args else [], ops)

        # EXTENDED. The panel cannot move: KWin pins the internal screen to 0,0 and holds
        # priority 1 on it. Asking for anything else is refused and leaves both outputs
        # stacked at the origin, which reads as a broken layout. So the panel stays where
        # it is and the virtual output goes to its right, at the panel's own width.
        if panel_connector is not None and panel_connector.status == "disconnected":
            ops.extend(self._restore_ops(panel_name, connectors))
        panel_width = panel.width if panel is not None and panel.width > 0 else PANEL_WIDTH_FALLBACK
        if (virtual.x, virtual.y) != (panel_width, 0):
            args.append(f"output.{virtual.name}.position.{panel_width},0")
        if panel is not None:
            if not panel.enabled:
                args.append(f"output.{panel.name}.enable")
            if (panel.x, panel.y) != (0, 0):
                args.append(f"output.{panel.name}.position.0,0")
            if panel.priority != 1:
                args.append(f"output.{panel.name}.priority.1")
        if virtual.priority != 2:
            args.append(f"output.{virtual.name}.priority.2")

        return DisplayPlan(mode, [self.kscreen_doctor_bin, *args] if args else [], ops)

    def _restore_ops(self, panel_name: Optional[str], connectors) -> List[List[str]]:
        """Bring a connector back before any layout references it."""
        if panel_name is None:
            return []
        ops = plan_restore(panel_name, connectors)
        # plan_restore lights the backlight last, but the bus change comes first, so
        # the ordering inside the returned list is already correct.
        return ops

    def plan_orphan_cleanup(
        self, outputs: Optional[List[KScreenOutput]] = None
    ) -> DisplayPlan:
        """Disable leftover Virtual-* outputs from killed portal sessions."""
        outputs = outputs if outputs is not None else self.list_outputs()
        args = [
            f"output.{o.name}.disable"
            for o in outputs
            if o.name.startswith("Virtual-") and not is_portal_output(o) and o.enabled
        ]
        return DisplayPlan(DisplayMode.IDLE, [self.kscreen_doctor_bin, *args] if args else [])


# ---- shared panel-state record --------------------------------------------

PANEL_STATE_PATH = "~/.config/sunshine/vd-panel.state"


def panel_state_path() -> str:
    return os.path.expanduser(PANEL_STATE_PATH)


def write_panel_state(
    panel_ops: List[List[str]],
    connectors=None,
    path: Optional[str] = None,
    backlight_root: str = "/sys/class/backlight",
) -> bool:
    """Record what the app switched off, in the file `vdisplay` reads.

    The app and the prep script both switch the panel, but only the script wrote this
    record. When the app forced the panel off and Sunshine's undo ran `vdisplay`, the
    missing record made panel_on() return immediately and the panel stayed dark. One
    file format, written by both sides.

    Returns True when a connector-off op was found and the record was written.
    """
    connector = None
    state = None
    for op in panel_ops or []:
        if "connector" in op:
            index = op.index("connector")
            if index + 2 < len(op):
                connector, state = op[index + 1], op[index + 2]
                break
    if connector is None or state != "off":
        return False

    directory = None
    for candidate in connectors if connectors is not None else scan_connectors():
        if candidate.name == connector:
            directory = os.path.basename(candidate.sysfs.rstrip("/"))
            break
    if directory is None:
        return False

    lines = [f"drm={directory}"]
    try:
        backlight = sorted(os.listdir(backlight_root))[0]
    except (OSError, IndexError):
        backlight = ""
    if backlight:
        lines.append(f"bl={backlight}")

    target = path or panel_state_path()
    os.makedirs(os.path.dirname(target), exist_ok=True)
    tmp = target + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    os.replace(tmp, target)
    return True


# ---- touch devices ---------------------------------------------------------
def parse_input_devices(content: str) -> List[Tuple[str, str]]:
    """Return (name, handlers) for every device in /proc/bus/input/devices."""
    devices: List[Tuple[str, str]] = []
    name: Optional[str] = None
    for line in content.splitlines():
        if line.startswith("N: Name="):
            name = line.split("=", 1)[1].strip().strip('"')
        elif line.startswith("H: Handlers=") and name is not None:
            devices.append((name, line.split("=", 1)[1].strip()))
            name = None
    return devices


def detect_touch_device(devices_content: str) -> bool:
    """True if any device presents itself as a touchscreen.

    Sunshine's passthrough device is named 'libvirtualhid Touchscreen'; the built-in panel
    appears as a vendor touchscreen (e.g. 'Wacom HID 53FE Finger'). Both matter: a streamed
    swipe that selects text means touch arrived but was consumed as a mouse drag.
    """
    for device_name, handlers in parse_input_devices(devices_content):
        lowered = device_name.lower()
        if any(token in lowered for token in ("touchscreen", "touch screen", "finger", "digitizer")):
            return True
        # A touchpad is a pointer, not a touchscreen: it must never count here.
        if "touch" in lowered and "touchpad" not in lowered and handlers:
            return True
    return False
