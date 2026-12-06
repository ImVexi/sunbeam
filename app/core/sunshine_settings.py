"""Read and write Sunshine's own configuration from the app.

Sunshine keeps a flat ``key = value`` file with ``#`` comments. This module edits it in place:
values are rewritten on their existing line, new keys are appended under a generated header,
and comments, ordering and unknown keys survive untouched. Nothing is written that Sunshine
would reject, because every exposed key is validated against the table below.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Dict, List, Optional

DEFAULT_CONFIG = "~/.config/sunshine/sunshine.conf"
DEFAULT_LOG = "~/.config/sunshine/sunshine.log"


@dataclass(frozen=True)
class Field:
    """One exposed setting."""

    key: str
    label: str
    group: str
    kind: str                  # choice | number | toggle | text
    options: tuple = ()
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    help: str = ""
    restart: bool = True       # Sunshine applies most keys only after a restart


FIELDS: tuple = (
    Field("encoder", "Encoder", "encoder", "choice",
          ("vaapi", "nvenc", "software"), help="Hardware encoder Sunshine uses."),
    Field("adapter_name", "Render device", "encoder", "text",
          help="DRM render node, for example /dev/dri/renderD128."),
    Field("capture", "Capture backend", "encoder", "choice",
          ("kwin", "wlr", "x11", "nvfbc"), help="How the screen is grabbed."),
    Field("qp", "Quality (QP)", "encoder", "number", minimum=10, maximum=45,
          help="Lower is sharper and larger. 20-24 is a sensible range."),
    Field("minimum_fps_target", "Minimum FPS target", "encoder", "number", minimum=0, maximum=1000,
          help="Lower bound Sunshine keeps when it throttles; 0 uses half the client's rate. "
               "The frame rate itself comes from the client."),
    Field("hevc_mode", "HEVC", "encoder", "choice",
          ("0", "1", "2", "3"), help="0 disabled, 1 always, 2 client decides, 3 never advertise."),
    Field("av1_mode", "AV1", "encoder", "choice",
          ("0", "1", "2", "3"), help="0 disabled, 1 always, 2 client decides, 3 never advertise."),
    Field("gamepad", "Virtual gamepad", "input", "choice",
          ("auto", "x360", "ds4", "switch", "disabled"),
          help="Controller Sunshine presents to the desktop. 'auto' picks per client."),
    Field("native_pen_touch", "Pen and touch passthrough", "input", "toggle",
          help="Forward tablet and touch input from the client as native events."),
    Field("output_name", "Streamed output", "display", "text",
          help="KWin output Sunshine captures. The virtual monitor is called Virtual-Monitor."),
    Field("address_family", "Address family", "network", "choice",
          ("ipv4", "ipv6", "both"), help="Which addresses the server listens on."),
    Field("upnp", "UPnP", "network", "toggle",
          help="Ask the router to open the streaming port. LAN-only setups should leave it off."),
    Field("origin_web_ui_allowed", "Web UI access", "network", "choice",
          ("lan", "wan", "pc"), help="Who may open Sunshine's web interface."),
    Field("port", "Port", "network", "number", minimum=1024, maximum=65535,
          help="Streaming port. Clients must use the same value."),
)

BY_KEY: Dict[str, Field] = {f.key: f for f in FIELDS}
GROUPS: tuple = (
    ("encoder", "Encoder", "Codec, quality and capture backend."),
    ("input", "Input", "Controller emulation and pen/touch forwarding."),
    ("display", "Output", "Which display is captured."),
    ("network", "Network", "Listening address, port and discovery."),
)

_TEXT_RE = re.compile(r"[A-Za-z0-9._:/ -]{1,128}")
_FORBIDDEN_KEYS = ("global_prep_cmd", "global_undo_cmd")
_PIN_RE = re.compile(r"\b(?:pin|Pin|PIN)\D{0,8}(\d{4})\b")


class SunshineSettingsError(ValueError):
    """Raised when a value would be rejected by Sunshine."""


def _normalise_toggle(value: str) -> str:
    low = str(value).strip().lower()
    if low in ("true", "yes", "on", "1", "enabled"):
        return "true"
    if low in ("false", "no", "off", "0", "disabled"):
        return "false"
    raise SunshineSettingsError(f"expected a toggle, got {value!r}")


def validate(field: Field, value: str) -> str:
    """Return the value in the exact form Sunshine expects, or raise."""
    raw = str(value)
    if any(ch in raw for ch in "\r\n\x00") or any(ord(ch) < 32 for ch in raw.strip()):
        raise SunshineSettingsError(f"{field.label} contains forbidden control characters")
    text = raw.strip()
    if field.kind == "choice":
        if text.lower() not in field.options:
            raise SunshineSettingsError(
                f"{field.label} must be one of: {', '.join(field.options)}")
        return text.lower()
    if field.kind == "toggle":
        return _normalise_toggle(text)
    if field.kind == "number":
        try:
            number = float(text)
        except ValueError:
            raise SunshineSettingsError(f"{field.label} must be a number") from None
        if field.minimum is not None and number < field.minimum:
            raise SunshineSettingsError(f"{field.label} must be at least {field.minimum:g}")
        if field.maximum is not None and number > field.maximum:
            raise SunshineSettingsError(f"{field.label} must be at most {field.maximum:g}")
        return str(int(number)) if number == int(number) else str(number)
    if not text:
        raise SunshineSettingsError(f"{field.label} cannot be empty")
    if not _TEXT_RE.fullmatch(text):
        raise SunshineSettingsError(
            f"{field.label} may only contain letters, digits and . _ - / : space")
    return text


class SunshineSettings:
    """A view over the Sunshine config file that edits safely."""

    def __init__(self, config_path: str = DEFAULT_CONFIG, log_path: str = DEFAULT_LOG):
        self.config_path = os.path.expanduser(config_path)
        self.log_path = os.path.expanduser(log_path)

    # -- reading -------------------------------------------------------------

    def read_all(self) -> Dict[str, str]:
        values: Dict[str, str] = {}
        try:
            with open(self.config_path, "r", encoding="utf-8") as handle:
                for line in handle:
                    stripped = line.strip()
                    if not stripped or stripped.startswith("#") or "=" not in stripped:
                        continue
                    key, value = stripped.split("=", 1)
                    values[key.strip().lower()] = value.strip()
        except OSError:
            return {}
        return values

    def get(self, key: str) -> Optional[str]:
        return self.read_all().get(key.lower())

    def snapshot(self) -> List[Dict[str, object]]:
        """Everything the Streaming page needs, in display order."""
        current = self.read_all()
        rows = []
        for field in FIELDS:
            value = current.get(field.key, "")
            if field.kind == "toggle" and value:
                try:
                    value = "true" if _normalise_toggle(value) == "true" else "false"
                except SunshineSettingsError:
                    value = "false"
            rows.append({
                "key": field.key,
                "label": field.label,
                "group": field.group,
                "kind": field.kind,
                "options": list(field.options),
                "min": field.minimum,
                "max": field.maximum,
                "help": field.help,
                "value": value,
                "restart": field.restart,
                "present": field.key in current,
            })
        return rows

    def groups(self) -> List[Dict[str, object]]:
        return [{"id": gid, "label": label, "description": text} for gid, label, text in GROUPS]

    # -- writing -------------------------------------------------------------

    def set(self, key: str, value: str) -> str:
        """Validate and persist one key. Returns the normalised value."""
        lowered = str(key).strip().lower()
        if lowered in _FORBIDDEN_KEYS or lowered.endswith("_cmd") or "cmd" in lowered:
            raise SunshineSettingsError(f"{key} cannot be set from here")
        field = BY_KEY.get(lowered)
        if field is None:
            raise SunshineSettingsError(f"{key} is not an editable setting")
        clean = validate(field, value)
        try:
            with open(self.config_path, "r", encoding="utf-8") as handle:
                lines = handle.readlines()
        except OSError:
            lines = []
        replaced = False
        for index, line in enumerate(lines):
            stripped = line.strip()
            if stripped.startswith("#") or "=" not in stripped:
                continue
            existing, _ = stripped.split("=", 1)
            if existing.strip().lower() == field.key:
                lines[index] = f"{field.key} = {clean}\n"
                replaced = True
                break
        if not replaced:
            if lines and not lines[-1].endswith("\n"):
                lines[-1] += "\n"
            if lines and lines[-1].strip():
                lines.append("\n")
            if not any("added by Sunbeam" in line for line in lines):
                lines.append("# Added by Sunbeam\n")
            lines.append(f"{field.key} = {clean}\n")
        os.makedirs(os.path.dirname(self.config_path), exist_ok=True)
        from app.core.sunshine_pair import atomic_write
        atomic_write(self.config_path, "".join(lines))
        return clean

    def reset(self, key: str) -> bool:
        """Remove a key so Sunshine falls back to its default."""
        field = BY_KEY.get(key.lower())
        if field is None:
            return False
        try:
            with open(self.config_path, "r", encoding="utf-8") as handle:
                lines = handle.readlines()
        except OSError:
            return False
        kept = []
        removed = False
        for line in lines:
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                existing, _ = stripped.split("=", 1)
                if existing.strip().lower() == field.key:
                    removed = True
                    continue
            kept.append(line)
        if removed:
            from app.core.sunshine_pair import atomic_write
            atomic_write(self.config_path, "".join(kept))
        return removed

    # -- pairing -------------------------------------------------------------

    def _scan_log(self) -> bool:
        """Bring the cached log summary up to date, reading only the new bytes.

        Cache key is inode + size (+ mtime): same file and unchanged size means no read;
        a bigger file is read from the saved offset; a replaced or truncated file is
        rescanned from the start.
        """
        try:
            st = os.stat(self.log_path)
        except OSError:
            self._log_state = None
            return False
        state = getattr(self, "_log_state", None)
        key = (st.st_ino, st.st_size, st.st_mtime_ns)
        if state is not None and state["ino"] == st.st_ino and st.st_size >= state["offset"]:
            if state["key"] == key:
                return True
        else:
            state = {"ino": st.st_ino, "offset": 0, "tail": b"", "lines": 0,
                     "pin": None, "pin_line": -1, "names": []}
        try:
            with open(self.log_path, "rb") as handle:
                handle.seek(state["offset"])
                chunk = handle.read()
        except OSError:
            return False
        state["offset"] += len(chunk)
        data = state["tail"] + chunk
        *complete, state["tail"] = data.split(b"\n")
        for raw in complete:
            line = raw.decode("utf-8", errors="replace")
            state["lines"] += 1
            match = _PIN_RE.search(line)
            if match:
                state["pin"], state["pin_line"] = match.group(1), state["lines"]
            low = line.lower()
            if "client" in low and ("paired" in low or "added" in low or "connected" in low):
                found = re.search(r"client[s]?\s+[\"']?([\w .-]{2,32})[\"']?", line, re.I)
                if found:
                    name = found.group(1).strip()
                    if name not in state["names"] and name.lower() not in ("connected", "disconnected"):
                        state["names"].append(name)
        state["key"] = key
        self._log_state = state
        return True

    def pairing_pin(self, max_lines: int = 400) -> Optional[str]:
        """The most recent PIN Sunshine printed, if one is still current."""
        if not self._scan_log():
            return None
        state = self._log_state
        if state["pin"] is not None and state["lines"] - state["pin_line"] < max_lines:
            return state["pin"]
        return None

    def paired_clients(self) -> List[str]:
        """Client names Sunshine has accepted, best effort from the log."""
        if not self._scan_log():
            return []
        return list(self._log_state["names"][-12:])
