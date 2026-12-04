"""Parsing of `kscreen-doctor -o` output.

The format is block based, one block per output:

    Output: 1 Virtual-virtual-xdp-kde- 9d144f23-c22a-46c5-b766-b7bb7a339cc5
        disable unsupported
        connected
        priority 1
        Modes:  1:2360x1640@60.00*!
        Geometry: 0,0 2360x1640
        Scale: 1
        replication source:0

Field order and presence vary by output type: a portal virtual output has no
`enabled`/`disabled` line at all, only `connected`. Enabled state is therefore derived:
an explicit `disabled` line means off, an explicit `enabled` line means on, and anything
else falls back to `connected`.
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field
from typing import List, Mapping, Optional

OUTPUT_RE = re.compile(r"^Output:\s+(\d+)\s+(\S+)(?:\s+(\S+))?\s*$")
# kscreen-doctor translates every label. The header is still recognizable by its
# shape: an unindented label, an index, the connector name and an optional uuid.
# Connector names always contain a dash (eDP-1, HDMI-A-1, Virtual-Monitor), which
# keeps prose such as "Note: 5 apples" from opening a bogus output.
OUTPUT_SHAPE_RE = re.compile(r"^(?:[^\s:]+):\s+(\d+)\s+([A-Za-z][\w.]*-\S+)(?:\s+(\S+))?\s*$")
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
PRIORITY_RE = re.compile(r"^\s+priority\s+(\d+)\s*$")
GEOMETRY_RE = re.compile(r"^\s+Geometry:\s+(-?\d+),(-?\d+)\s+(\d+)x(\d+)\s*$")
# Localized geometry keeps the same numbers, only the label changes.
GEOMETRY_SHAPE_RE = re.compile(r"^\s+[^\s:]+:\s+(-?\d+),(-?\d+)\s+(\d+)x(\d+)\s*$")
SCALE_RE = re.compile(r"^\s+Scale:\s+([\d.]+)\s*$")
REPLICATION_RE = re.compile(r"^\s+replication source:\s*(\d+)\s*$")
MODE_RE = re.compile(r"(\d+):(\d+)x(\d+)@([\d.]+)(\*?)(!?)")
# An indented `<label>: <mode> <mode> ...` line made only of mode tokens. The label
# is localized, so it is matched by shape rather than by the word "Modes".
MODES_LINE_RE = re.compile(
    r"^\s+[^\s:]+:\s+(?:\d+:\d+x\d+@[\d.]+\*?!?\s*)+$"
)

# kscreen-doctor localizes its output. Every invocation must pin the C locale so
# field labels stay parseable; doctor_env() is the one place that decision lives.
DOCTOR_ENV_OVERRIDES = {"LC_ALL": "C", "LANG": "C"}


def doctor_env(base: Optional[Mapping[str, str]] = None) -> dict:
    """Environment for kscreen-doctor: the caller's, with a forced C locale."""
    env = dict(os.environ if base is None else base)
    env.update(DOCTOR_ENV_OVERRIDES)
    return env


def run_kscreen_doctor(binary: str = "kscreen-doctor", runner=None, timeout: int = 5):
    """Run `kscreen-doctor -o` under the C locale.

    kscreen.py itself has no other subprocess call; callers that shell out
    should pass doctor_env() (or use this helper) so a translated desktop
    cannot change the tokens the parser matches.
    """
    runner = runner or subprocess.run
    return runner([binary, "-o"], capture_output=True, text=True,
                  timeout=timeout, env=doctor_env())


@dataclass
class KScreenMode:
    id: int
    width: int
    height: int
    refresh_rate: float
    current: bool = False
    preferred: bool = False


@dataclass
class KScreenOutput:
    index: int
    name: str
    uuid: Optional[str] = None
    enabled: bool = False
    connected: bool = False
    priority: int = 0
    x: int = 0
    y: int = 0
    width: int = 0
    height: int = 0
    scale: float = 1.0
    replication_source: int = 0
    modes: List[KScreenMode] = field(default_factory=list)

    @property
    def geometry(self) -> str:
        return f"{self.x},{self.y} {self.width}x{self.height}"

    @property
    def primary(self) -> bool:
        """KScreen numbers priority from 1 = most preferred."""
        return self.enabled and self.priority == 1

    @property
    def current_mode(self) -> Optional[KScreenMode]:
        for mode in self.modes:
            if mode.current:
                return mode
        return None


def parse_kscreen_doctor_output(text: str) -> List[KScreenOutput]:
    """Parse `kscreen-doctor -o` output into outputs. Never raises on junk."""
    outputs: List[KScreenOutput] = []
    current: Optional[KScreenOutput] = None
    saw_enabled = saw_disabled = False

    def flush() -> None:
        if current is None:
            return
        if saw_enabled:
            current.enabled = True
        elif saw_disabled:
            current.enabled = False
        else:
            current.enabled = current.connected

    for raw_line in text.splitlines():
        line = ANSI_RE.sub("", raw_line).rstrip("\n")
        stripped = line.strip()

        match = OUTPUT_RE.match(line) or OUTPUT_SHAPE_RE.match(line)
        if match:
            flush()
            current = KScreenOutput(
                index=int(match.group(1)),
                name=match.group(2),
                uuid=match.group(3),
            )
            saw_enabled = saw_disabled = False
            outputs.append(current)
            continue

        if current is None:
            continue

        if stripped == "enabled":
            saw_enabled = True
            continue
        if stripped == "disabled":
            saw_disabled = True
            continue
        if stripped == "connected":
            current.connected = True
            continue
        if MODES_LINE_RE.match(line):
            for m in MODE_RE.finditer(stripped):
                current.modes.append(
                    KScreenMode(
                        id=int(m.group(1)),
                        width=int(m.group(2)),
                        height=int(m.group(3)),
                        refresh_rate=float(m.group(4)),
                        current=bool(m.group(5)),
                        preferred=bool(m.group(6)),
                    )
                )
            continue

        m = GEOMETRY_RE.match(line) or GEOMETRY_SHAPE_RE.match(line)
        if m:
            current.x, current.y = int(m.group(1)), int(m.group(2))
            current.width, current.height = int(m.group(3)), int(m.group(4))
            continue
        m = SCALE_RE.match(line)
        if m:
            current.scale = float(m.group(1))
            continue
        m = PRIORITY_RE.match(line)
        if m:
            current.priority = int(m.group(1))
            continue
        m = REPLICATION_RE.match(line)
        if m:
            current.replication_source = int(m.group(1))
            continue

    flush()
    return outputs


PORTAL_PREFIX = "Virtual-virtual-xdp-kde-"

# KWin names virtual outputs in two shapes depending on what created them:
# krfb's virtual monitor comes up as `Virtual-Monitor`, the portal's ScreenCast as
# `Virtual-virtual-xdp-kde-<hex>`. A vkms kernel device shows as `Virtual-1` and is
# never the stream target, so it must not match here.
VKMS_RE = re.compile(r"^Virtual-\d+$")


def is_portal_output(output: KScreenOutput) -> bool:
    """The virtual output the stream renders into, whichever route created it."""
    if VKMS_RE.match(output.name):
        return False
    return output.name.startswith("Virtual-")


def panel_output(outputs: List[KScreenOutput]) -> Optional[KScreenOutput]:
    """The laptop's own panel, if present."""
    for output in outputs:
        if re.match(r"^(eDP|LVDS|DSI)", output.name):
            return output
    return None
