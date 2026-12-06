"""Per-device virtual-display profiles (ROADMAP F1/F6/F8).

A store in ``~/.config/sunbeam/devices.json`` keyed by the Moonlight client's
certificate uuid (``unique_id`` in fork events), falling back to the client name.
Each entry holds what Sunbeam *learned* from the last session launch (mode, fps) and
what the user *overrides* (scale, position, fixed mode). ``plan_output`` turns a
``session.launch`` event plus a profile into the exact output mode to create.

Precedence for every field: user override > session launch > learned > fallback.

Scale rule (no device is assumed; only pixels are known, never physical size):
the short edge of the mode picks a density class. This is the *UI* scale used for
desktop streaming; games always get a canvas scale of 1 (see scripts/vdisplay).

    short edge <  1200  -> 1.0   (1080p-class and below)
    short edge <  1500  -> 1.25  (1290..1440 class)
    short edge <  1900  -> 1.5   (1640 class)
    short edge >= 1900  -> 2.0   (2160 class and above)

``scripts/vdisplay`` mirrors this table (``default_scale``); a test keeps them equal.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from dataclasses import dataclass, asdict
from typing import Mapping, Optional

POSITIONS = ("right", "left", "above")
MIN_DIM, MAX_DIM = 320, 8192
DEFAULT_FPS = 60

# Last-resort geometry when nothing is known. Kept only so a bare `vdisplay start`
# with no launch data, profile or saved size still produces an output; it is the
# geometry the original install shipped with, not an assumption about the client.
FALLBACK_MODE = (2360, 1640, 60)

_SCALE_CLASSES = ((1200, 1.0), (1500, 1.25), (1900, 1.5))
_SCALE_TOP = 2.0


def default_scale(width: int, height: int) -> float:
    """Pixel-density class scale from the short edge. See module docstring."""
    short = min(int(width), int(height))
    for limit, scale in _SCALE_CLASSES:
        if short < limit:
            return scale
    return _SCALE_TOP


def default_path() -> str:
    return os.path.join(os.path.expanduser("~/.config/sunbeam"), "devices.json")


@dataclass(frozen=True)
class OutputMode:
    width: int
    height: int
    fps: int
    scale: float
    position: str
    portrait: bool
    source: str          # override | launch | learned | fallback
    key: str = ""

    @property
    def size(self) -> str:
        return f"{self.width}x{self.height}"

    def vdisplay_args(self) -> list:
        return ["--width", str(self.width), "--height", str(self.height),
                "--refresh", str(self.fps), "--scale", f"{self.scale:g}",
                "--position", self.position]

    def to_dict(self) -> dict:
        return asdict(self)


def device_key(unique_id: str = "", name: str = "") -> str:
    uid = (unique_id or "").strip()
    if uid:
        return f"uuid:{uid}"
    nm = (name or "").strip()
    return f"name:{nm}" if nm else ""


def _int(value, default: Optional[int] = None) -> Optional[int]:
    try:
        n = int(float(value))
    except (TypeError, ValueError):
        return default
    return n if n > 0 else default


def _even(n: int) -> int:
    """Encoders and KWin want even dimensions; round odd values up."""
    n = max(MIN_DIM, min(MAX_DIM, n))
    return n + (n % 2)


def _scale(value) -> Optional[float]:
    try:
        s = float(value)
    except (TypeError, ValueError):
        return None
    return round(s, 2) if 0.5 <= s <= 4.0 else None


class DeviceProfiles:
    """JSON store with atomic writes. Safe to share between threads."""

    def __init__(self, path: str = "") -> None:
        self.path = path or default_path()
        self._lock = threading.Lock()

    # ---- persistence -------------------------------------------------------
    def _read(self) -> dict:
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return {"version": 1, "devices": {}}
        if not isinstance(data, dict) or not isinstance(data.get("devices"), dict):
            return {"version": 1, "devices": {}}
        return data

    def _write(self, data: dict) -> None:
        directory = os.path.dirname(self.path) or "."
        os.makedirs(directory, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".devices.", suffix=".tmp", dir=directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2, sort_keys=True)
                fh.write("\n")
                fh.flush()
                os.fsync(fh.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    # ---- lookup ------------------------------------------------------------
    def get(self, unique_id: str = "", name: str = "") -> dict:
        """The stored entry, or {}. A uuid miss falls back to the client name."""
        devices = self._read()["devices"]
        for key in (device_key(unique_id), device_key("", name)):
            if key and isinstance(devices.get(key), dict):
                entry = dict(devices[key])
                entry["key"] = key
                return entry
        return {}

    def all(self) -> dict:
        return self._read()["devices"]

    # ---- updates -----------------------------------------------------------
    def learn(self, event: Mapping) -> str:
        """Record the mode of a session.launch event. Returns the key used ('' if none)."""
        uid = str(event.get("unique_id") or "")
        name = str(event.get("client_name") or event.get("client") or "")
        key = device_key(uid, name)
        w, h = _int(event.get("width")), _int(event.get("height"))
        if not key or not w or not h:
            return ""
        fps = _int(event.get("fps"), DEFAULT_FPS)
        with self._lock:
            data = self._read()
            entry = data["devices"].setdefault(key, {})
            entry["name"] = name or entry.get("name", "")
            entry["learned"] = {"width": w, "height": h, "fps": fps}
            self._write(data)
        return key

    def set_override(self, key: str, **fields) -> None:
        """Set/clear overrides: width, height, fps, scale, position. None clears a field."""
        if not key:
            raise ValueError("device key required")
        with self._lock:
            data = self._read()
            entry = data["devices"].setdefault(key, {})
            ov = entry.setdefault("overrides", {})
            for field, value in fields.items():
                if field not in ("width", "height", "fps", "scale", "position"):
                    raise ValueError(f"unknown override: {field}")
                if value is None:
                    ov.pop(field, None)
                    continue
                if field == "position" and value not in POSITIONS:
                    raise ValueError(f"position must be one of {POSITIONS}")
                if field == "scale" and _scale(value) is None:
                    raise ValueError("scale must be between 0.5 and 4")
                if field in ("width", "height", "fps") and not _int(value):
                    raise ValueError(f"{field} must be a positive integer")
                ov[field] = value
            if not ov:
                entry.pop("overrides", None)
            self._write(data)

    def forget(self, key: str) -> bool:
        with self._lock:
            data = self._read()
            removed = data["devices"].pop(key, None) is not None
            if removed:
                self._write(data)
            return removed


def plan_output(launch_event: Mapping, profile: Optional[Mapping] = None) -> OutputMode:
    """The exact output mode to create for a launch, before capture starts.

    ``launch_event`` is a fork ``session.launch`` event (width/height/fps/client_name/
    unique_id) or an env-derived dict with the same keys. ``profile`` is a
    ``DeviceProfiles.get()`` entry (or None). A fixed override size beats the
    client's request; the launch size beats a learned one. Dimensions are never
    swapped: a portrait request (h > w) stays portrait and is flagged.
    """
    profile = profile or {}
    ov = profile.get("overrides") or {}
    learned = profile.get("learned") or {}
    ev_w, ev_h = _int(launch_event.get("width")), _int(launch_event.get("height"))
    ev_fps = _int(launch_event.get("fps"))

    ow, oh = _int(ov.get("width")), _int(ov.get("height"))
    lw, lh = _int(learned.get("width")), _int(learned.get("height"))
    if ow and oh:
        w, h, source = ow, oh, "override"
    elif ev_w and ev_h:
        w, h, source = ev_w, ev_h, "launch"
    elif lw and lh:
        w, h, source = lw, lh, "learned"
    else:
        w, h, source = FALLBACK_MODE[0], FALLBACK_MODE[1], "fallback"
    w, h = _even(w), _even(h)

    fps = (_int(ov.get("fps")) or ev_fps or _int(learned.get("fps"))
           or (FALLBACK_MODE[2] if source == "fallback" else DEFAULT_FPS))

    scale = _scale(ov.get("scale")) or _scale(profile.get("scale")) or default_scale(w, h)
    position = ov.get("position") or profile.get("position")
    if position not in POSITIONS:
        position = "right"

    key = profile.get("key") or device_key(str(launch_event.get("unique_id") or ""),
                                           str(launch_event.get("client_name")
                                               or launch_event.get("client") or ""))
    return OutputMode(w, h, fps, scale, position, h > w, source, key)


def plan_from_env(env: Mapping[str, str], store: Optional[DeviceProfiles] = None) -> OutputMode:
    """Plan from a Sunshine prep-command environment (SUNSHINE_CLIENT_*)."""
    event = {
        "width": env.get("SUNSHINE_CLIENT_WIDTH"),
        "height": env.get("SUNSHINE_CLIENT_HEIGHT"),
        "fps": env.get("SUNSHINE_CLIENT_FPS"),
        "client_name": env.get("SUNSHINE_CLIENT_NAME", ""),
        "unique_id": env.get("SUNSHINE_CLIENT_UNIQUE_ID", ""),
    }
    profile = store.get(event["unique_id"], event["client_name"]) if store else {}
    return plan_output(event, profile)


def handle_launch(event: Mapping, store: Optional[DeviceProfiles] = None) -> OutputMode:
    """What Sunbeam calls on an events-socket session.launch: plan, then learn.

    Planning uses the profile as it was *before* this launch, so an override or a
    previous mode is never clobbered by the request that is being planned.
    """
    store = store or DeviceProfiles()
    profile = store.get(str(event.get("unique_id") or ""),
                        str(event.get("client_name") or event.get("client") or ""))
    mode = plan_output(event, profile)
    store.learn(event)
    return mode


def main(argv: Optional[list] = None) -> int:
    """`python -m app.core.device_profiles plan`: print the plan for the SUNSHINE_CLIENT_* env.

    Output is `key=value` lines (width, height, fps, scale, position, source) so a shell
    prep command can read it without parsing JSON.
    """
    import sys
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] != ["plan"]:
        print("usage: python -m app.core.device_profiles plan", file=sys.stderr)
        return 2
    mode = plan_from_env(os.environ, DeviceProfiles())
    for field in ("width", "height", "fps", "scale", "position", "source"):
        print(f"{field}={getattr(mode, field):g}" if field == "scale"
              else f"{field}={getattr(mode, field)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
