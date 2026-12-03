"""Touch profile management for device-specific ergonomic options.

This module provides device profiles that define safe insets and toggleable
ergonomic features for different device types. Profiles are immutable and
persist to ~/.config/ipad-bridge/profiles.json.

No Qt, networking, display, or subprocess calls here — this is pure Python.
"""

import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Dict, Optional


@dataclass(frozen=True)
class SafeInsets:
    """Safe inset boundaries in logical pixels, excluding areas unsafe to touch.
    
    These insets establish forbidden edge zones based on device-specific ergonomics.
    Per Apple HIG, minimum target size is 44pt; insets should preserve this floor
    for accessible UI.
    
    Args:
        top: Inset from top edge (pixels).
        bottom: Inset from bottom edge (pixels).
        left: Inset from left edge (pixels).
        right: Inset from right edge (pixels).
        reason: Short human-readable reason (e.g., "iPad Air 11\" bezels").
    """
    top: int = 0
    bottom: int = 0
    left: int = 0
    right: int = 0
    reason: str = ""


@dataclass(frozen=True)
class TouchProfile:
    """Device-specific touch ergonomics profile.
    
    Each profile defines:
    - Screen dimensions to match (0 = wildcard any value).
    - Safe edge insets for the specific device.
    - Minimum target size in pixels (default 44 from Apple HIG).
    - Toggle switches for optional ergonomic features.
    
    Profiles are immutable and keyed by id.
    """
    id: str
    display_name: str
    match_width: int = 0  # 0 = wildcard
    match_height: int = 0  # 0 = wildcard
    safe_insets: SafeInsets = field(default_factory=SafeInsets)
    min_target_px: int = 44
    toggles: Dict[str, bool] = field(default_factory=lambda: {
        "safe_margins": False,
        "large_targets": False,
        "gesture_remap": False,
        "floating_button": False,
        "undo_close": False,
        "shaded_corners": False,
    })

    def to_dict(self) -> Dict:
        """Convert profile to dict for JSON serialization."""
        return {
            "id": self.id,
            "display_name": self.display_name,
            "match_width": self.match_width,
            "match_height": self.match_height,
            "safe_insets": {
                "top": self.safe_insets.top,
                "bottom": self.safe_insets.bottom,
                "left": self.safe_insets.left,
                "right": self.safe_insets.right,
                "reason": self.safe_insets.reason,
            },
            "min_target_px": self.min_target_px,
            "toggles": self.toggles,
        }

    @classmethod
    def from_dict(cls, data: Dict) -> "TouchProfile":
        """Create profile from dict (tolerant of missing keys)."""
        inset_data = data.get("safe_insets", {})
        safe_insets = SafeInsets(
            top=inset_data.get("top", 0),
            bottom=inset_data.get("bottom", 0),
            left=inset_data.get("left", 0),
            right=inset_data.get("right", 0),
            reason=inset_data.get("reason", ""),
        )
        
        # Start with defaults, then overlay provided toggles
        toggles = {
            "safe_margins": False,
            "large_targets": False,
            "gesture_remap": False,
            "floating_button": False,
            "undo_close": False,
            "shaded_corners": False,
        }
        provided = data.get("toggles", {})
        # Only accept known toggle keys
        for key in toggles.keys():
            if key in provided:
                toggles[key] = bool(provided[key])
        
        return cls(
            id=data.get("id", "unknown"),
            display_name=data.get("display_name", "Unknown"),
            match_width=data.get("match_width", 0),
            match_height=data.get("match_height", 0),
            safe_insets=safe_insets,
            min_target_px=data.get("min_target_px", 44),
            toggles=toggles,
        )


# Built-in profiles for common devices
# All dimensions are logical (not physical) pixels.
BUILTIN_PROFILES = {
    "ipad_air_11": TouchProfile(
        id="ipad_air_11",
        display_name="iPad Air 11\"",
        match_width=2360,
        match_height=1640,
        safe_insets=SafeInsets(
            top=60,
            bottom=50,
            left=50,
            right=50,
            reason="status bar plus home-indicator and edge gesture zones (HIG 44pt floor)",
        ),
        min_target_px=44,
        toggles={
            "safe_margins": True,
            "large_targets": False,
            "gesture_remap": True,
            "floating_button": False,
            "undo_close": False,
            "shaded_corners": True,
        },
    ),
    "ipad_pro_13": TouchProfile(
        id="ipad_pro_13",
        display_name="iPad Pro 13\"",
        match_width=2752,
        match_height=2064,
        safe_insets=SafeInsets(
            top=60,
            bottom=50,
            left=50,
            right=50,
            reason="Dynamic Island, home indicator and edge gesture zones (HIG 44pt floor)",
        ),
        min_target_px=44,
        toggles={
            "safe_margins": True,
            "large_targets": True,
            "gesture_remap": True,
            "floating_button": False,
            "undo_close": False,
            "shaded_corners": True,
        },
    ),
    "ipad_mini": TouchProfile(
        id="ipad_mini",
        display_name="iPad Mini",
        match_width=1488,
        match_height=2266,
        safe_insets=SafeInsets(
            top=60,
            bottom=50,
            left=50,
            right=50,
            reason="status bar, home indicator and edge gesture zones (HIG 44pt floor)",
        ),
        min_target_px=48,
        toggles={
            "safe_margins": True,
            "large_targets": True,
            "gesture_remap": False,
            "floating_button": True,
            "undo_close": True,
            "shaded_corners": False,
        },
    ),
    "android_10": TouchProfile(
        id="android_10",
        display_name="Android 10 Tablet",
        match_width=1920,
        match_height=1200,
        safe_insets=SafeInsets(
            top=0,
            bottom=0,
            left=0,
            right=0,
            reason="Android system controls are in OS",
        ),
        min_target_px=44,
        toggles={
            "safe_margins": False,
            "large_targets": False,
            "gesture_remap": False,
            "floating_button": False,
            "undo_close": False,
            "shaded_corners": False,
        },
    ),
    "generic": TouchProfile(
        id="generic",
        display_name="Generic Device",
        match_width=0,  # Wildcard — matches anything
        match_height=0,
        safe_insets=SafeInsets(
            top=0,
            bottom=0,
            left=0,
            right=0,
            reason="Unknown device — no ergonomic optimizations",
        ),
        min_target_px=44,
        toggles={
            "safe_margins": False,
            "large_targets": False,
            "gesture_remap": False,
            "floating_button": False,
            "undo_close": False,
            "shaded_corners": False,
        },
    ),
}


def resolve_profile(width: int, height: int) -> TouchProfile:
    """Find the best profile for a given screen resolution.
    
    Tries exact match, then swapped orientation, then returns generic.
    Never raises an exception — unknown devices get the generic profile.
    
    Args:
        width: Screen width in logical pixels.
        height: Screen height in logical pixels.
    
    Returns:
        TouchProfile matching the device, or generic if no match found.
    """
    # First pass: exact match
    for profile in BUILTIN_PROFILES.values():
        if profile.match_width == 0 or profile.match_height == 0:
            # Skip wildcard profiles in first pass
            continue
        if profile.match_width == width and profile.match_height == height:
            return profile
    
    # Second pass: swapped orientation (landscape <-> portrait)
    for profile in BUILTIN_PROFILES.values():
        if profile.match_width == 0 or profile.match_height == 0:
            continue
        if profile.match_width == height and profile.match_height == width:
            return profile
    
    # Fallback to generic
    return BUILTIN_PROFILES["generic"]


def set_toggle(profile: TouchProfile, toggle_name: str, enabled: bool) -> TouchProfile:
    """Create a new profile with a toggle changed.
    
    Args:
        profile: The original profile (unchanged).
        toggle_name: Name of the toggle to change.
        enabled: New state for the toggle.
    
    Returns:
        New immutable profile with the toggle changed.
    
    Raises:
        ValueError: If toggle_name is not recognized.
    """
    if toggle_name not in profile.toggles:
        raise ValueError(f"Unknown toggle: {toggle_name}")
    
    new_toggles = dict(profile.toggles)
    new_toggles[toggle_name] = enabled
    return replace(profile, toggles=new_toggles)


def load_profiles(path: Optional[Path] = None) -> Dict[str, TouchProfile]:
    """Load user profiles from disk, or return builtins on any error.
    
    Tolerant of missing or corrupt files — always returns at least the
    builtin profiles. Unknown keys in JSON are silently ignored.
    
    Args:
        path: Optional path to profiles JSON. Defaults to
              ~/.config/ipad-bridge/profiles.json.
    
    Returns:
        Dict mapping profile IDs to TouchProfile objects.
              Always includes builtins at minimum.
    """
    if path is None:
        path = Path.home() / ".config" / "ipad-bridge" / "profiles.json"
    
    profiles = dict(BUILTIN_PROFILES)
    
    try:
        if not path.exists():
            return profiles
        
        with open(path, "r") as f:
            data = json.load(f)
        
        if not isinstance(data, dict):
            return profiles
        
        for pid, pdata in data.items():
            if isinstance(pdata, dict):
                try:
                    profiles[pid] = TouchProfile.from_dict(pdata)
                except (KeyError, TypeError, ValueError):
                    # Skip malformed profiles
                    pass
    except (OSError, json.JSONDecodeError, ValueError):
        # On any file I/O or JSON error, fall back to builtins
        pass
    
    return profiles


def save_profiles(profiles: Dict[str, TouchProfile], path: Optional[Path] = None) -> bool:
    """Save user profiles to disk.
    
    Creates parent directories as needed. Silently ignores builtin profiles
    (only saves custom ones).
    
    Args:
        profiles: Dict mapping profile IDs to TouchProfile objects.
        path: Optional path for profiles JSON. Defaults to
              ~/.config/ipad-bridge/profiles.json.
    
    Returns:
        True if save succeeded, False on any I/O error.
    """
    if path is None:
        path = Path.home() / ".config" / "ipad-bridge" / "profiles.json"
    
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        
        # Only save custom (non-builtin) profiles
        custom = {}
        for pid, profile in profiles.items():
            if pid not in BUILTIN_PROFILES:
                custom[pid] = profile.to_dict()
        
        with open(path, "w") as f:
            json.dump(custom, f, indent=2)
        
        return True
    except (OSError, ValueError):
        return False
