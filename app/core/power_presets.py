"""Battery-aware stream presets.

A second display is usually a laptop feature, and a 1440p60 stream on battery is a
different product from the same stream on mains. This module reads the standard
``/sys/class/power_supply`` tree (no D-Bus, no UPower, no subprocess) and maps the
machine's power state to a small, explicit cap on bitrate and frame rate.

The decision is a pure function of a :class:`PowerState`; :func:`read_power_state`
is the only code that touches the filesystem, and its root is injectable so tests do
not need real hardware.

Presets are caps, never requirements: :func:`cap_settings` can only lower a value a
caller already chose, never raise it. "Unknown" (no battery, unreadable sysfs, a
desktop) is a first-class preset with desktop-quality defaults instead of a guess.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping, Optional

DEFAULT_ROOT = "/sys/class/power_supply"
LOW_BATTERY_PCT = 20

# name -> (max bitrate Mbps, max fps, human label)
PRESETS = {
    "ac": (40, 60, "Plugged in"),
    "battery": (20, 60, "On battery"),
    "battery_low": (10, 30, "Battery low"),
    "unknown": (30, 60, "Power state unknown"),
}


@dataclass(frozen=True)
class PowerState:
    """What the machine reports. ``percent`` is None when no battery is readable."""

    on_ac: bool
    percent: Optional[int] = None
    status: str = ""
    batteries: int = 0

    @property
    def on_battery(self) -> bool:
        return self.batteries > 0 and not self.on_ac

    def to_dict(self) -> dict:
        return {
            "on_ac": self.on_ac,
            "on_battery": self.on_battery,
            "percent": self.percent,
            "status": self.status,
            "batteries": self.batteries,
        }


@dataclass(frozen=True)
class Preset:
    name: str
    bitrate_mbps: int
    fps: int
    label: str
    reason: str

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "bitrate_mbps": self.bitrate_mbps,
            "fps": self.fps,
            "label": self.label,
            "reason": self.reason,
        }


def _read_text(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            return handle.read().strip()
    except OSError:
        return ""


def _read_int(path: str) -> Optional[int]:
    text = _read_text(path)
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return None


def read_power_state(root: str = DEFAULT_ROOT) -> PowerState:
    """Read the power-supply tree. Never raises; unreadable data means "unknown"."""
    try:
        entries = sorted(os.listdir(root))
    except OSError:
        return PowerState(on_ac=False, percent=None, status="", batteries=0)

    ac_online = None
    percents = []
    statuses = []
    battery_count = 0
    for entry in entries:
        base = os.path.join(root, entry)
        kind = _read_text(os.path.join(base, "type"))
        if kind in ("Mains", "AC", "USB", "USB_C", "USB_PD"):
            online = _read_int(os.path.join(base, "online"))
            if online is not None:
                ac_online = bool(online) or bool(ac_online)
        elif kind == "Battery":
            battery_count += 1
            capacity = _read_int(os.path.join(base, "capacity"))
            if capacity is not None:
                percents.append(max(0, min(100, capacity)))
            status = _read_text(os.path.join(base, "status"))
            if status:
                statuses.append(status)

    status = statuses[0] if statuses else ""
    if ac_online is None:
        # Some firmware omits the adapter; Charging/Full still means mains power.
        on_ac = status in ("Charging", "Full")
    else:
        on_ac = ac_online

    percent = min(percents) if percents else None
    return PowerState(on_ac=on_ac, percent=percent, status=status, batteries=battery_count)


def classify(state: PowerState) -> str:
    """Preset name for a state. Pure; used by :func:`choose_preset` and tests."""
    if not state.batteries:
        return "unknown"
    if state.on_ac:
        return "ac"
    if state.percent is not None and state.percent <= LOW_BATTERY_PCT:
        return "battery_low"
    return "battery"


def choose_preset(state: PowerState) -> Preset:
    """Caps for this power state, with a one-line reason for the UI."""
    name = classify(state)
    bitrate, fps, label = PRESETS[name]
    if name == "ac":
        reason = "Mains power: full quality is safe."
    elif name == "battery":
        pct = f"{state.percent}%" if state.percent is not None else "battery"
        reason = f"On battery at {pct}: caps bitrate, keeps 60 fps for desktop use."
    elif name == "battery_low":
        pct = f"{state.percent}%" if state.percent is not None else "low"
        reason = f"Battery at {pct}: 30 fps and 10 Mbps until power returns."
    else:
        reason = "No readable battery: desktop defaults, no cap implied by power."
    return Preset(name=name, bitrate_mbps=bitrate, fps=fps, label=label, reason=reason)


def cap_settings(preset: Preset, *, bitrate_mbps: Optional[float] = None,
                 fps: Optional[int] = None) -> dict:
    """Lower requested values to the preset's caps. Missing values take the cap.

    A caller's explicit lower choice is preserved: this function never raises quality.
    """
    def _positive(value):
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if number > 0 else None

    want_bitrate = _positive(bitrate_mbps)
    want_fps = _positive(fps)
    final_bitrate = preset.bitrate_mbps if want_bitrate is None else min(want_bitrate,
                                                                       preset.bitrate_mbps)
    final_fps = preset.fps if want_fps is None else min(int(want_fps), preset.fps)
    return {
        "bitrate_mbps": int(final_bitrate) if float(final_bitrate).is_integer() else round(final_bitrate, 1),
        "fps": int(final_fps),
        "preset": preset.name,
        "capped": (final_bitrate < (want_bitrate or final_bitrate)
                   or final_fps < (want_fps or final_fps)),
    }


def describe(state: PowerState, preset: Optional[Preset] = None) -> str:
    """One line for a status row or the diagnosis panel."""
    preset = preset or choose_preset(state)
    if state.batteries:
        power = f"AC {state.percent}%" if state.on_ac and state.percent is not None else (
            f"battery {state.percent}%" if state.percent is not None else "battery")
    else:
        power = "no battery"
    return f"{power} -> {preset.label}: <= {preset.bitrate_mbps} Mbps, <= {preset.fps} fps"
