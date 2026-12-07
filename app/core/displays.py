"""Read-only view of the real KWin output layout, plus a layout command.

The dashboard's display canvas must draw the outputs where KWin actually put them,
not where Sunbeam asked. Two sources are used, in order:

* ``kscreen-doctor -j`` (structured, and the only one that carries ``pos``/``scale``
  without parsing localized labels);
* ``kscreen-doctor -o`` through the existing parser in :mod:`app.core.kscreen`, for
  older kscreen versions whose JSON output lacks fields.

Both are injected through ``runner`` so the module can be unit-tested without a
desktop session. The probe caches one result for a couple of seconds: the panel
polls the snapshot twice a second, and spawning kscreen-doctor on every poll would
be a real cost on the host.

Nothing here writes to the system except :func:`apply_layout`, which runs exactly
one ``kscreen-doctor`` argv built by :mod:`app.core.layout` — the same planner that
keeps every coordinate non-negative.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from app.core import kscreen as kscreen_mod
from app.core import layout as layout_mod

Runner = Callable[[Sequence[str]], Tuple[int, str]]
SIDES = layout_mod.SIDES
DEFAULT_TTL = 2.0


def _default_runner(argv: Sequence[str]) -> Tuple[int, str]:
    try:
        result = subprocess.run(list(argv), capture_output=True, text=True, timeout=5,
                                env=kscreen_mod.doctor_env())
        return result.returncode, (result.stdout or "") + (result.stderr or "")
    except (OSError, subprocess.SubprocessError) as error:
        return 127, str(error)


def _as_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def _number(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def output_kind(name: str) -> str:
    name = str(name or "")
    if kscreen_mod.VKMS_RE.match(name):
        return "virtual"  # a vkms device is still not the laptop panel
    if name.startswith("Virtual-"):
        return "virtual"
    if name.startswith(("eDP", "LVDS", "DSI")):
        return "panel"
    return "external"


@dataclass(frozen=True)
class OutputView:
    name: str
    index: int
    connected: bool
    enabled: bool
    x: int
    y: int
    width: int
    height: int  # logical, so it lines up with x/y and the drag planner
    scale: float
    mode_width: int
    mode_height: int
    refresh_hz: float
    mode_id: str = ""
    priority: int = 0
    rotation: int = 1

    @property
    def kind(self) -> str:
        return output_kind(self.name)

    @property
    def mode_label(self) -> str:
        if not (self.mode_width and self.mode_height):
            return "mode not reported"
        hz = f"{round(self.refresh_hz, 2):g}" if self.refresh_hz else "?"
        return f"{self.mode_width}×{self.mode_height}@{hz}"

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "index": self.index,
            "connected": self.connected,
            "enabled": self.enabled,
            "kind": self.kind,
            "x": self.x,
            "y": self.y,
            "width": self.width,
            "height": self.height,
            "scale": self.scale,
            "mode": self.mode_label,
            "mode_width": self.mode_width,
            "mode_height": self.mode_height,
            "refresh_hz": round(self.refresh_hz, 2) if self.refresh_hz else None,
            "mode_id": self.mode_id,
            "priority": self.priority,
            "rotation": self.rotation,
        }


def parse_json(text: str) -> List[OutputView]:
    """Parse ``kscreen-doctor -j``. Raises ``ValueError`` on anything unexpected."""
    data = json.loads(text)
    rows = data.get("outputs") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        raise ValueError("no outputs array")
    views: List[OutputView] = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict) or not row.get("name"):
            continue
        scale = _number(row.get("scale"), 1.0) or 1.0
        size = row.get("size") or {}
        mode_w = int(_number(size.get("width"))) if isinstance(size, dict) else 0
        mode_h = int(_number(size.get("height"))) if isinstance(size, dict) else 0
        mode_w = max(0, mode_w)
        mode_h = max(0, mode_h)
        mode_id = str(row.get("currentModeId") or "")
        refresh = 0.0
        for mode in row.get("modes") or []:
            if not isinstance(mode, dict):
                continue
            if mode_id and str(mode.get("id")) == mode_id:
                mode_size = mode.get("size") or {}
                if isinstance(mode_size, dict):
                    mode_w = int(_number(mode_size.get("width"), mode_w)) or mode_w
                    mode_h = int(_number(mode_size.get("height"), mode_h)) or mode_h
                refresh = _number(mode.get("refreshRate"), 0.0)
                break
        pos = row.get("pos") or {}
        x = int(_number(pos.get("x"))) if isinstance(pos, dict) else 0
        y = int(_number(pos.get("y"))) if isinstance(pos, dict) else 0
        width = int(round(mode_w / scale)) if mode_w else 0
        height = int(round(mode_h / scale)) if mode_h else 0
        # Some versions add a logical geometry directly; prefer it when present.
        geom = row.get("geometry") or row.get("logicalSize")
        if isinstance(geom, dict):
            width = int(_number(geom.get("width"), width)) or width
            height = int(_number(geom.get("height"), height)) or height
        views.append(OutputView(
            name=str(row["name"]),
            index=int(_number(row.get("id"), index + 1)),
            connected=_as_bool(row.get("connected", True)),
            enabled=_as_bool(row.get("enabled", row.get("connected", True))),
            x=x, y=y, width=max(0, width), height=max(0, height),
            scale=scale, mode_width=mode_w, mode_height=mode_h,
            refresh_hz=refresh, mode_id=mode_id,
            priority=int(_number(row.get("priority"))),
            rotation=int(_number(row.get("rotation"), 1)),
        ))
    if not views:
        raise ValueError("no outputs in JSON")
    return views


def parse_text(text: str) -> List[OutputView]:
    """Parse ``kscreen-doctor -o`` through the shared, locale-safe parser."""
    views: List[OutputView] = []
    for item in kscreen_mod.parse_kscreen_doctor_output(text):
        mode = item.current_mode
        views.append(OutputView(
            name=item.name,
            index=item.index,
            connected=item.connected,
            enabled=item.enabled,
            x=item.x, y=item.y,
            width=max(0, item.width), height=max(0, item.height),
            scale=item.scale or 1.0,
            mode_width=mode.width if mode else 0,
            mode_height=mode.height if mode else 0,
            refresh_hz=mode.refresh_rate if mode else 0.0,
            mode_id=str(mode.id) if mode else "",
            priority=item.priority,
        ))
    return views


def build_payload(outputs: Sequence[OutputView], *, source: str, reason: str = "") -> dict:
    rows = [output.to_dict() for output in outputs]
    panel = next((row for row in rows if row["kind"] == "panel"), None)
    enabled = [row for row in rows if row["enabled"] and row["width"] and row["height"]]
    if enabled:
        left = min(row["x"] for row in enabled)
        top = min(row["y"] for row in enabled)
        right = max(row["x"] + row["width"] for row in enabled)
        bottom = max(row["y"] + row["height"] for row in enabled)
    else:
        left = top = right = bottom = 0
    return {
        "available": bool(rows),
        "source": source,
        "reason": reason,
        "captured_at": int(time.time()),
        "panel": panel["name"] if panel else "",
        "panel_enabled": bool(panel and panel["enabled"]),
        "outputs": rows,
        "virtuals": [row["name"] for row in rows if row["kind"] == "virtual"],
        "enabled_virtuals": [row["name"] for row in rows
                             if row["kind"] == "virtual" and row["enabled"]],
        "layout": {"x": left, "y": top,
                   "width": max(0, right - left), "height": max(0, bottom - top)},
    }


def unavailable(reason: str) -> dict:
    return {
        "available": False,
        "source": "kscreen-doctor",
        "reason": reason,
        "captured_at": int(time.time()),
        "panel": "",
        "panel_enabled": False,
        "outputs": [],
        "virtuals": [],
        "enabled_virtuals": [],
        "layout": {"x": 0, "y": 0, "width": 0, "height": 0},
    }


def read_outputs(runner: Optional[Runner] = None) -> dict:
    """One reading: JSON first, text fallback, explicit reason when neither works."""
    run = runner or _default_runner
    rc, out = run(["kscreen-doctor", "-j"])
    if rc == 0 and out.strip():
        try:
            return build_payload(parse_json(out), source="kscreen-doctor -j")
        except (ValueError, TypeError, KeyError) as error:
            json_problem = str(error)
    else:
        json_problem = out.strip()[:200] or f"exit {rc}"
    rc, out = run(["kscreen-doctor", "-o"])
    if rc == 0 and out.strip():
        rows = parse_text(out)
        if rows:
            return build_payload(rows, source="kscreen-doctor -o")
    text_problem = out.strip()[:200] or f"exit {rc}"
    return unavailable(f"kscreen-doctor could not report the outputs "
                       f"(JSON: {json_problem}; text: {text_problem})")


class DisplayProbe:
    """Cached display reading with injected I/O, so the service stays cheap."""

    def __init__(self, runner: Optional[Runner] = None, ttl: float = DEFAULT_TTL,
                 clock: Optional[Callable[[], float]] = None) -> None:
        self._runner = runner
        self.ttl = float(ttl)
        self._clock = clock or time.monotonic
        self._cache: Optional[Tuple[float, dict]] = None

    def read(self, force: bool = False) -> dict:
        now = self._clock()
        if not force and self._cache and now - self._cache[0] < self.ttl:
            return self._cache[1]
        payload = read_outputs(self._runner)
        self._cache = (now, payload)
        return payload

    def invalidate(self) -> None:
        self._cache = None


def annotate_usage(payload: Mapping, *, instances: Optional[Sequence[Mapping]] = None,
                   stream: Optional[Mapping] = None,
                   preview: Optional[Mapping] = None) -> dict:
    """Attach who is using each output, from data the snapshot already carries.

    A slot instance names its output (``Sunbeam-3``), and KWin prefixes virtual
    outputs with ``Virtual-``. The main Sunshine instance does not name its
    output in the session, so it is only attributed when exactly one enabled
    virtual output is unclaimed: with two candidates the map must not guess.
    """
    result = json.loads(json.dumps(dict(payload)))  # plain, detached copy
    outputs = result.get("outputs") or []
    by_name = {row.get("name"): row for row in outputs}
    claimed = set()

    for row in instances or []:
        if not isinstance(row, Mapping):
            continue
        wanted = str(row.get("output") or "")
        target = by_name.get(wanted)
        if target is None:
            target = next((item for item in outputs
                           if item.get("kind") == "virtual"
                           and str(item.get("name", "")).endswith("-" + wanted)), None)
        if target is None or not target.get("enabled"):
            continue
        claimed.add(target.get("name"))
        target["usage"] = {
            "kind": "instance",
            "label": str(row.get("client") or f"Sunbeam {row.get('slot')}"),
            "slot": row.get("slot"),
            "active": bool(row.get("active")),
            "mode": str(row.get("mode") or ""),
            "position": str(row.get("position") or ""),
        }

    session = (stream or {}).get("session") if isinstance(stream, Mapping) else None
    if (stream or {}).get("active") and isinstance(session, Mapping):
        free = [row for row in outputs
                if row.get("kind") == "virtual" and row.get("enabled")
                and row.get("name") not in claimed]
        if len(free) == 1:
            target = free[0]
            claimed.add(target.get("name"))
            target["usage"] = {
                "kind": "stream",
                "label": str(session.get("client") or "Streaming client"),
                "slot": None,
                "active": True,
                "mode": "",
                "position": "",
                "session": {
                    "codec": session.get("codec"),
                    "width": session.get("width"),
                    "height": session.get("height"),
                    "fps": session.get("fps"),
                    "started_at": session.get("started_at"),
                },
            }
        elif len(free) > 1:
            result["stream_unassigned"] = True

    preview_output = str((preview or {}).get("output") or "")
    if preview_output and preview_output in by_name:
        by_name[preview_output]["preview"] = True
    result["preview_output"] = preview_output
    return result


def apply_layout(state: Mapping, positions: Mapping[str, str], *,
                 runner: Optional[Runner] = None, apply: bool = True,
                 verify: Optional[Callable[[], Mapping]] = None) -> dict:
    """Move virtual outputs to a side of the panel, with KWin's non-negative rule.

    ``positions`` maps a real connector name (``Virtual-Monitor``) to one of
    ``left``/``right``/``above``. Outputs not named keep the side their current
    geometry implies. The panel is moved when a left/above plan needs room at the
    origin, exactly like :func:`app.core.layout.plan_with_panel` decides.
    """
    outputs = list(state.get("outputs") or [])
    panel = next((row for row in outputs if row.get("kind") == "panel"), None)
    if not panel:
        return {"applied": False, "argv": [], "layout": [],
                "reason": "no laptop panel is reported, so there is nothing to place "
                          "the display beside"}
    if not panel.get("enabled"):
        return {"applied": False, "argv": [], "layout": [],
                "reason": "the laptop panel is off in this display mode, so there is "
                          "nothing to place the display beside; switch to Extended and "
                          "try again"}
    if not positions:
        return {"applied": False, "argv": [], "layout": [], "reason": "no positions given"}

    by_name = {row.get("name"): row for row in outputs}
    unknown = [name for name in positions if name not in by_name]
    if unknown:
        return {"applied": False, "argv": [], "layout": [],
                "reason": f"unknown output: {', '.join(sorted(unknown))}"}

    plan_rows = []
    for row in outputs:
        if row.get("kind") != "virtual":
            continue
        name = row.get("name")
        if not row.get("enabled"):
            if name in positions:
                return {"applied": False, "argv": [], "layout": [],
                        "reason": f"{name} is off; start the stream that creates it first"}
            continue
        side = positions.get(name)
        if side is None:
            side = _side_from_geometry(panel, row)
        if side not in SIDES:
            return {"applied": False, "argv": [], "layout": [],
                    "reason": f"position must be one of {', '.join(SIDES)}"}
        width = int(row.get("mode_width") or row.get("width") or 0)
        height = int(row.get("mode_height") or row.get("height") or 0)
        if not (width and height):
            return {"applied": False, "argv": [], "layout": [],
                    "reason": f"{name} does not report a mode size"}
        plan_rows.append({"name": name, "width": width, "height": height,
                          "scale": row.get("scale") or 1.0, "position": side})

    if not plan_rows:
        return {"applied": False, "argv": [], "layout": [],
                "reason": "there is no enabled virtual display to move"}

    try:
        panel_placement, placements = layout_mod.plan_with_panel(
            int(panel.get("width") or 0), int(panel.get("height") or 0),
            plan_rows, panel_name=str(panel.get("name") or "panel"))
    except ValueError as error:
        return {"applied": False, "argv": [], "layout": [],
                "reason": f"the layout planner refused: {error}"}

    translated = bool(panel_placement.x or panel_placement.y)
    argv = layout_mod.kscreen_args(placements, panel_placement if translated else None)
    if not apply:
        return {"applied": False, "argv": list(argv),
                "layout": [item.to_dict() for item in placements],
                "panel": panel_placement.to_dict(),
                "reason": "dry run: nothing was applied"}
    run = runner or _default_runner
    # KWin drops a reposition that would overlap anything at the moment it is applied,
    # and it drops it silently: the call still exits 0. Moving a display from the right
    # side to the left asks for exactly that (the panel and the display both want 0,0 in
    # the middle of the change), which is how a virtual display ended up disabled and the
    # client fell back to a mirror of the panel. Park the movers clear of everything
    # first, then apply the real layout once the space they want is empty.
    parked = [item for item in placements
              if _overlaps_anything(item, panel, outputs)]
    if parked:
        parking = _parking_args(parked, panel_placement, outputs)
        if parking:
            run(["kscreen-doctor", *parking])
    # KWin applies at most one reposition per output per call in practice: asking it to
    # move the panel and a virtual display together drops the panel move, so a "left"
    # request landed with both screens still to the right. Give each output its own call,
    # with a beat between them, and read the result back.
    steps = []
    if translated:
        steps.append(["kscreen-doctor", panel_placement.kscreen_arg()])
    steps.append(["kscreen-doctor", *[p.kscreen_arg() for p in placements]])
    rc, output = 0, ""
    for index, step in enumerate(steps):
        rc, output = run(step)
        if rc != 0:
            break
        if index + 1 < len(steps):
            time.sleep(0.35)
    if rc != 0:
        return {"applied": False, "argv": list(argv),
                "layout": [item.to_dict() for item in placements],
                "panel": panel_placement.to_dict(),
                "reason": "kscreen-doctor rejected the layout: " + (output.strip()[:200] or f"exit {rc}")}
    # Exit status is not evidence: KWin answers 0 and ignores a move it does not like.
    # When the plan needed the laptop screen out of the origin and the compositor would
    # not move it, the display and the panel now sit on the same coordinates — measured
    # by everything downstream as "mirroring". Put the display beside the panel instead
    # and say so, rather than reporting success for a layout that did not happen.
    if translated and verify is not None:
        time.sleep(0.4)
        after = verify() or {}
        rows = {row.get("name"): row for row in after.get("outputs") or []}
        moved_panel = rows.get(panel_placement.name) or {}
        if (int(moved_panel.get("x") or -1), int(moved_panel.get("y") or -1)) != \
                (panel_placement.x, panel_placement.y):
            fallback = {"name": placements[0].name, "width": placements[0].width,
                        "height": placements[0].height,
                        "scale": 1.0, "position": "right"}
            try:
                fallback_panel, fallback_items = layout_mod.plan_with_panel(
                    int(panel.get("width") or 0), int(panel.get("height") or 0),
                    [fallback], panel_name=str(panel.get("name") or "panel"))
            except ValueError:
                fallback_panel, fallback_items = None, []
            if fallback_panel is not None:
                run(["kscreen-doctor", *[p.kscreen_arg() for p in fallback_items]])
            return {"applied": False, "argv": list(argv),
                    "layout": [item.to_dict() for item in placements],
                    "panel": panel_placement.to_dict(),
                    "reason": "this desktop keeps the laptop screen at 0,0, so a display "
                              "cannot go to its left or above it; it was put back on the "
                              "right instead"}
    return {"applied": True, "argv": list(argv),
            "layout": [item.to_dict() for item in placements],
            "panel": panel_placement.to_dict(), "reason": ""}


def _overlaps_anything(item, panel, outputs) -> bool:
    """True when `item`'s target box sits on top of an output that is still there."""
    for row in outputs:
        if row.get("name") == item.name or not row.get("enabled"):
            continue
        x = int(row.get("x") or 0)
        y = int(row.get("y") or 0)
        w = int(row.get("width") or 0)
        h = int(row.get("height") or 0)
        if (item.x < x + w and x < item.x + item.width
                and item.y < y + h and y < item.y + item.height):
            return True
    return False


def _parking_args(items, panel_placement, outputs) -> list:
    """kscreen-doctor args that move `items` into free space on the right, one by one.

    Parking does not need to be tidy: the real layout follows immediately. It only has to
    be somewhere no other output occupies, so the final move cannot be dropped.
    """
    edge = 0
    for row in list(outputs):
        x = int(row.get("x") or 0)
        w = int(row.get("width") or 0)
        edge = max(edge, x + w)
    edge = max(edge, panel_placement.x + panel_placement.width)
    args = []
    for index, item in enumerate(items):
        name = item.name
        prefix = "" if name.startswith(("Virtual-", "eDP", "HDMI", "DP", "panel")) else "Virtual-"
        x = edge + index * (item.width + 16)
        args.append(f"output.{prefix}{name}.position.{x},0")
    return args


def _side_from_geometry(panel: Mapping, row: Mapping) -> str:
    px = int(panel.get("x") or 0)
    py = int(panel.get("y") or 0)
    pw = int(panel.get("width") or 0)
    ph = int(panel.get("height") or 0)
    x = int(row.get("x") or 0)
    y = int(row.get("y") or 0)
    width = int(row.get("width") or 0)
    height = int(row.get("height") or 0)
    if x >= px + pw:
        return "right"
    if x + width <= px:
        return "left"
    if y + height <= py:
        return "above"
    return "right"
