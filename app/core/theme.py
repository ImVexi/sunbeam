"""Theme management for the Sunbeam desktop app.

Themes are plain JSON documents. A theme can be built in, or dropped into the user theme
directory by hand or through the app's import action. Every colour the interface uses comes
from here, so a custom theme changes the whole application rather than one panel.

A theme file looks like:

    {
      "name": "Nord",
      "base": "dark",
      "colors": {
        "bg": "#2e3440", "surface": "#3b4252", "surfaceAlt": "#434c5e",
        "border": "#4c566a", "text": "#eceff4", "textDim": "#9aa5b5",
        "accent": "#88c0d0", "accentText": "#2e3440",
        "good": "#a3be8c", "warn": "#ebcb8b", "bad": "#bf616a"
      },
      "radius": 12
    }

Unknown keys are ignored. Missing colours fall back to the theme named in ``base``, so a
theme can override three colours and inherit the rest.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Dict, List, Optional

THEME_VERSION = 1

# Every colour the UI is allowed to reference. A theme missing one of these inherits it from
# its base, so this list is the contract between the theme files and the QML.
REQUIRED_COLORS = (
    "bg",
    "surface",
    "surfaceAlt",
    "surfaceHover",
    "border",
    "borderStrong",
    "text",
    "textDim",
    "textFaint",
    "accent",
    "accentText",
    "good",
    "warn",
    "bad",
    "shadow",
)

DARK = {
    "bg": "#14161a",
    "surface": "#1b1e24",
    "surfaceAlt": "#22262e",
    "surfaceHover": "#282d36",
    "border": "#2c313a",
    "borderStrong": "#3a414d",
    "text": "#e8edf5",
    "textDim": "#98a1b0",
    "textFaint": "#858f9e",
    "accent": "#7aa2f7",
    "accentText": "#0f1115",
    "good": "#7ee2a8",
    "warn": "#e0af68",
    "bad": "#e08a9a",
    "shadow": "#0b0d10",
}

LIGHT = {
    "bg": "#f4f5f7",
    "surface": "#ffffff",
    "surfaceAlt": "#eceef2",
    "surfaceHover": "#e4e7ec",
    "border": "#d7dbe2",
    "borderStrong": "#bfc6d1",
    "text": "#1b1f27",
    "textDim": "#5b6472",
    "textFaint": "#646d7a",
    "accent": "#2f6feb",
    "accentText": "#ffffff",
    "good": "#1e7f4f",
    "warn": "#9a6b12",
    "bad": "#b3261e",
    "shadow": "#d8dce3",
}

BUILTIN = {
    "graphite": {"name": "Graphite", "base": "dark", "dark": True, "colors": DARK, "radius": 12},
    "paper": {"name": "Paper", "base": "light", "dark": False, "colors": LIGHT, "radius": 12},
    "glass": {
        "name": "Glass", "base": "dark", "dark": True, "radius": 22, "glass": True,
        # Surfaces carry alpha so whatever sits behind them shows through the blur. The
        # text and status colours stay opaque: a translucent label is unreadable on a
        # bright wallpaper, and this theme is meant for a wallpaper.
        "colors": {
            "bg": "#0e1322", "surface": "#ffffff1f", "surfaceAlt": "#ffffff2e",
            "surfaceHover": "#ffffff42", "border": "#ffffff42", "borderStrong": "#ffffff66",
            "text": "#f7f9fc", "textDim": "#d6dbe6", "textFaint": "#bcc3d1",
            "accent": "#8fb8ff", "accentText": "#0a0d13",
            "good": "#7ee2a8", "warn": "#f0be74", "bad": "#f293a3",
            "shadow": "#00000080",
        },
    },
}

_HEX = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
_NAME_OK = re.compile(r"^[A-Za-z0-9 _-]{1,40}$")


class ThemeError(ValueError):
    """Raised when a theme file cannot be used."""


@dataclass
class Theme:
    id: str
    name: str
    colors: Dict[str, str]
    radius: float = 12.0
    dark: bool = True
    builtin: bool = False
    glass: bool = False

    def to_map(self) -> Dict[str, object]:
        """Shape the QML consumes."""
        data: Dict[str, object] = {"id": self.id, "name": self.name, "radius": self.radius,
                                   "dark": self.dark, "builtin": self.builtin,
                                   "glass": self.glass}
        for key, value in self.colors.items():
            data[key] = value
        return data

    def to_qml_map(self) -> Dict[str, object]:
        """Same as to_map, with colours in Qt's order.

        Theme files use CSS order, #RRGGBBAA. Qt reads an 8-digit colour as #AARRGGBB,
        so a translucent white like #ffffff20 turns into opaque yellow (#ffff20) unless
        the alpha byte is moved to the front.
        """
        data = self.to_map()
        for key, value in self.colors.items():
            data[key] = qml_color(value)
        return data


def qml_color(value: str) -> str:
    """#RRGGBBAA (CSS) -> #AARRGGBB (Qt). Anything else passes through unchanged."""
    if isinstance(value, str) and len(value) == 9 and value.startswith("#"):
        return "#" + value[7:9] + value[1:7]
    return value


def _validate_color(value: str, key: str) -> str:
    if not isinstance(value, str) or not _HEX.match(value.strip()):
        raise ThemeError(f"colour '{key}' is not a hex value: {value!r}")
    return value.strip()


def _merge(base: Dict[str, str], override: Dict[str, str]) -> Dict[str, str]:
    merged = dict(base)
    for key, value in override.items():
        merged[key] = _validate_color(value, key)
    missing = [k for k in REQUIRED_COLORS if k not in merged]
    if missing:
        raise ThemeError("missing colours: " + ", ".join(missing))
    return {k: merged[k] for k in REQUIRED_COLORS}


class ThemeManager:
    """Loads built-in and user themes, and tracks which one is active."""

    def __init__(self, theme_dir: Optional[str] = None, state_path: Optional[str] = None,
                 preferred_scheme: str = "dark"):
        root = os.path.expanduser("~/.config/sunbeam")
        self.theme_dir = theme_dir or os.path.join(root, "themes")
        self.state_path = state_path or os.path.join(root, "theme.conf")
        self.preferred_scheme = preferred_scheme  # used when selection is 'system'
        self._selection = self._read_selection()
        self._custom: Dict[str, Theme] = {}
        self.reload()

    # -- state ---------------------------------------------------------------

    def _read_selection(self) -> str:
        try:
            with open(self.state_path, "r") as handle:
                value = handle.read().strip()
            return value or "system"
        except OSError:
            return "system"

    def _write_selection(self, value: str) -> None:
        os.makedirs(os.path.dirname(self.state_path), exist_ok=True)
        with open(self.state_path, "w") as handle:
            handle.write(value + "\n")

    # -- loading -------------------------------------------------------------

    def reload(self) -> None:
        """Re-read the user theme directory, keeping built-ins always available."""
        self._custom = {}
        try:
            names = sorted(os.listdir(self.theme_dir))
        except OSError:
            names = []
        for filename in names:
            if not filename.endswith(".json"):
                continue
            path = os.path.join(self.theme_dir, filename)
            try:
                theme = self.load_file(path)
            except (ThemeError, OSError, json.JSONDecodeError):
                continue
            theme.id = os.path.splitext(filename)[0]
            self._custom[theme.id] = theme

    def load_file(self, path: str) -> Theme:
        with open(path, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
        return self.parse(raw, source=os.path.basename(path))

    def parse(self, raw: dict, source: str = "theme") -> Theme:
        if not isinstance(raw, dict):
            raise ThemeError(f"{source}: expected a JSON object")
        name = raw.get("name") or os.path.splitext(source)[0]
        if not isinstance(name, str) or not _NAME_OK.match(name):
            raise ThemeError(f"{source}: invalid theme name {name!r}")
        base_id = raw.get("base", "dark")
        base = DARK if base_id == "dark" else LIGHT if base_id == "light" else None
        if base is None:
            raise ThemeError(f"{source}: base must be 'dark' or 'light', got {base_id!r}")
        override = raw.get("colors") or {}
        if not isinstance(override, dict):
            raise ThemeError(f"{source}: 'colors' must be an object")
        colors = _merge(base, override)
        radius = raw.get("radius", 12)
        try:
            radius = float(radius)
        except (TypeError, ValueError):
            raise ThemeError(f"{source}: radius must be a number") from None
        if not 0 <= radius <= 24:
            raise ThemeError(f"{source}: radius must be between 0 and 24")
        return Theme(id=raw.get("id") or name.lower().replace(" ", "-"), name=name,
                     colors=colors, radius=radius, dark=(base_id == "dark"), builtin=False,
                     glass=bool(raw.get("glass")))

    # -- selection -----------------------------------------------------------

    def available(self) -> List[Dict[str, object]]:
        """Everything selectable, built-ins first."""
        items = [{"id": key, "name": value["name"], "builtin": True, "dark": value["dark"],
                  "glass": bool(value.get("glass"))}
                 for key, value in BUILTIN.items()]
        items.append({"id": "system", "name": "Follow system", "builtin": True,
                      "dark": self.preferred_scheme == "dark"})
        items.extend({"id": theme.id, "name": theme.name, "builtin": False, "dark": theme.dark}
                     for theme in sorted(self._custom.values(), key=lambda t: t.name.lower()))
        return items

    @property
    def selection(self) -> str:
        return self._selection

    def resolve(self) -> Theme:
        """The theme that should be drawn right now."""
        wanted = self._selection
        if wanted == "system":
            wanted = "graphite" if self.preferred_scheme == "dark" else "paper"
        if wanted in BUILTIN:
            entry = BUILTIN[wanted]
            return Theme(id=wanted, name=entry["name"], colors=dict(entry["colors"]),
                         radius=float(entry["radius"]), dark=entry["dark"], builtin=True,
                         glass=bool(entry.get("glass")))
        if wanted in self._custom:
            return self._custom[wanted]
        return self.resolve_default()

    def resolve_default(self) -> Theme:
        entry = BUILTIN["graphite" if self.preferred_scheme == "dark" else "paper"]
        key = "graphite" if self.preferred_scheme == "dark" else "paper"
        return Theme(id=key, name=entry["name"], colors=dict(entry["colors"]),
                     radius=float(entry["radius"]), dark=entry["dark"], builtin=True)

    def select(self, theme_id: str) -> bool:
        known = {item["id"] for item in self.available()}
        if theme_id not in known:
            return False
        self._selection = theme_id
        self._write_selection(theme_id)
        return True

    def set_scheme(self, scheme: str) -> None:
        if scheme in ("dark", "light"):
            self.preferred_scheme = scheme

    # -- import / export -----------------------------------------------------

    def import_file(self, path: str) -> Dict[str, object]:
        """Validate a theme file, copy it in, and return the new theme's summary."""
        # Load first so an unreadable file raises before we write anything.
        self.load_file(path)
        stem = os.path.splitext(os.path.basename(path))[0]
        if stem in BUILTIN or stem == "system":
            stem = stem + "-custom"
        target = os.path.join(self.theme_dir, stem + ".json")
        os.makedirs(self.theme_dir, exist_ok=True)
        with open(path, "rb") as src, open(target, "wb") as dst:
            dst.write(src.read())
        self.reload()
        if stem not in self._custom:
            raise ThemeError("theme was copied but could not be re-read")
        return {"id": stem, "name": self._custom[stem].name}

    def delete(self, theme_id: str) -> bool:
        if theme_id in BUILTIN or theme_id == "system":
            return False
        path = os.path.join(self.theme_dir, theme_id + ".json")
        if not os.path.exists(path):
            return False
        os.remove(path)
        if self._selection == theme_id:
            self.select("system")
        self.reload()
        return True

    def export_example(self) -> str:
        return json.dumps({"name": "My theme", "base": "dark",
                           "colors": {k: DARK[k] for k in REQUIRED_COLORS},
                           "radius": 12}, indent=2)
