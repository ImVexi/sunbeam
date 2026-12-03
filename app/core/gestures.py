"""Gesture bindings that avoid the parts of the iPadOS surface that belong to iOS.

The iPad intercepts a fixed set of gestures no matter what the client asks for: the
bottom edge (home, app switcher, dock, expose), the top-right corner (Control Center),
the top edge (Notification Centre) and long-press anywhere. A binding placed in one of
those zones is not "unreliable" - it will simply never arrive, and the user reads that as
the app being broken.

So every binding is validated against the reserved zones before it can be saved, and a
refusal carries the reason. The zones are described as fractions of the surface rather
than in points, because the same profile has to work on a 2360x1640 iPad and on a phone.

Planning only: this module returns argv lists. Nothing here talks to the compositor.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

# Fractions of the streamed surface that iOS keeps for itself. Values are generous on
# purpose: a binding that is 5% too close to the edge still gets eaten, and the failure
# looks random to the user rather than geometric.
RESERVED_ZONES: Dict[str, Dict] = {
    "bottom": {
        "fraction": 0.06,
        "reason": "the bottom edge belongs to iPadOS (home, app switcher, dock)",
    },
    "top": {
        "fraction": 0.03,
        "reason": "the top edge opens Notification Centre on a downward swipe",
    },
    "top_right": {
        "fraction": 0.12,
        "reason": "the top-right corner opens Control Center",
    },
    "top_left": {
        "fraction": 0.06,
        "reason": "the top-left corner is the back-navigation hotspot",
    },
}

# Actions the Linux side can actually perform, mapped to what they run.
ACTIONS: Dict[str, Dict] = {
    "none": {"label": "Do nothing", "argv": []},
    "show_desktop": {
        "label": "Show desktop",
        "argv": ["qdbus6", "org.kde.KWin", "/KWin", "slotShowDesktop"],
    },
    "workspace_next": {
        "label": "Next workspace",
        "argv": ["qdbus6", "org.kde.KWin", "/KWin", "slotSwitchToNextDesktop"],
    },
    "workspace_prev": {
        "label": "Previous workspace",
        "argv": ["qdbus6", "org.kde.KWin", "/KWin", "slotSwitchToPreviousDesktop"],
    },
    "window_close": {
        "label": "Close window",
        "argv": ["qdbus6", "org.kde.KWin", "/KWin", "slotWindowClose"],
    },
    "app_switcher": {
        "label": "Application switcher",
        "argv": ["qdbus6", "org.kde.KWin", "/KWin", "slotWalkThroughWindows"],
    },
    "keyboard_toggle": {
        "label": "On-screen keyboard",
        "argv": ["qdbus6", "org.kde.kwin", "/VirtualKeyboard", "org.kde.kwin.VirtualKeyboard", "setEnabled"],
    },
}

# Zones a binding may legally use.
SAFE_ZONES: Tuple[str, ...] = ("center", "left", "right", "bottom_left", "bottom_right")


@dataclass
class GestureBinding:
    """One gesture: how many fingers, where, and what it does."""

    name: str
    zone: str
    fingers: int
    action: str = "none"

    def to_dict(self) -> Dict:
        return {"name": self.name, "zone": self.zone, "fingers": self.fingers, "action": self.action}


def validate(binding: GestureBinding) -> Tuple[bool, str]:
    """(ok, reason). A refusal always explains which iOS gesture takes the area."""
    if binding.fingers < 1 or binding.fingers > 5:
        return False, "a gesture needs between one and five fingers"

    if binding.action not in ACTIONS:
        return False, f"unknown action: {binding.action}"

    zone = binding.zone
    if zone not in SAFE_ZONES:
        reserved = RESERVED_ZONES.get(zone)
        if reserved:
            return False, f"'{zone}' is reserved: {reserved['reason']}"
        return False, f"unknown zone: {zone}"

    # A three-finger horizontal swipe is spoken for by iPadOS productivity gestures
    # (undo/redo) on any zone it can see, so duplicating it invites an edit war.
    if binding.fingers >= 3 and zone in ("left", "right"):
        return False, (
            "three-finger horizontal swipes are iPadOS undo/redo; pick a different "
            "finger count or a centre-zone binding"
        )

    return True, ""


def default_bindings() -> List[GestureBinding]:
    """Defaults placed only in zones iOS does not intercept."""
    return [
        GestureBinding("Desktop", "center", 4, "show_desktop"),
        GestureBinding("Next workspace", "bottom_right", 3, "workspace_next"),
        GestureBinding("Previous workspace", "bottom_left", 3, "workspace_prev"),
        GestureBinding("Keyboard", "center", 2, "keyboard_toggle"),
    ]


def to_argv(binding: GestureBinding) -> List[str]:
    """The command this binding runs. Empty for 'none'."""
    ok, reason = validate(binding)
    if not ok:
        raise ValueError(f"invalid binding '{binding.name}': {reason}")
    return list(ACTIONS[binding.action]["argv"])


# ---- persistence -----------------------------------------------------------

def _config_path() -> str:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "ipad-bridge", "gestures.json")


def load_bindings(path: Optional[str] = None) -> List[GestureBinding]:
    """Saved bindings, or the defaults when nothing valid is stored."""
    target = path or _config_path()
    try:
        with open(target, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError):
        return default_bindings()

    bindings: List[GestureBinding] = []
    for entry in raw.get("bindings", []):
        try:
            binding = GestureBinding(
                name=str(entry["name"]),
                zone=str(entry["zone"]),
                fingers=int(entry["fingers"]),
                action=str(entry.get("action", "none")),
            )
        except (KeyError, TypeError, ValueError):
            continue
        if validate(binding)[0]:
            bindings.append(binding)
    return bindings or default_bindings()


def save_bindings(bindings: List[GestureBinding], path: Optional[str] = None) -> Tuple[bool, str]:
    """Persist only valid bindings. Returns (ok, message)."""
    for binding in bindings:
        ok, reason = validate(binding)
        if not ok:
            return False, f"{binding.name}: {reason}"

    target = path or _config_path()
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding="utf-8") as handle:
            json.dump({"bindings": [b.to_dict() for b in bindings]}, handle, indent=2)
    except OSError as exc:
        return False, f"could not save gestures: {exc}"
    return True, "saved"


def reserved_zones_for_ui() -> List[Dict]:
    """What the editor greys out, with the reason to show beside each entry."""
    return [
        {"zone": zone, "reason": data["reason"], "fraction": data["fraction"]}
        for zone, data in RESERVED_ZONES.items()
    ]
