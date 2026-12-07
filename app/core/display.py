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

    # Panel power and layout are NOT planned here. `vdisplay mode X` (scripts/vdisplay,
    # apply_layout) is the only code that switches the panel and arranges outputs; see
    # docs/DISPLAY-MODES.md. This class only reads KScreen state.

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
