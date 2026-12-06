"""Pure layout planner for the laptop panel plus N virtual outputs.

The panel stays at (0, 0), as `vdisplay` requires (KWin pins it). Every other output is
placed by its device profile position:

* ``right``: to the right of the panel, then of earlier right outputs, top edges aligned
  with the panel's (y = 0).
* ``left``:  to the left, mirrored, top edges aligned (y = 0).
* ``above``: above the panel, left edge aligned with the panel's (x = 0), stacking upwards.

Sizes are *logical* (mode / scale, rounded), which is what KWin positions with. Order of
the input list decides who sits closest to the panel. Nothing here touches the system.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List, Mapping, Sequence

SIDES = ("right", "left", "above")


@dataclass(frozen=True)
class Placement:
    name: str
    x: int
    y: int
    width: int   # logical
    height: int  # logical

    def kscreen_arg(self) -> str:
        return f"output.{self.name}.position.{self.x},{self.y}"

    def to_dict(self) -> dict:
        return {"name": self.name, "x": self.x, "y": self.y,
                "width": self.width, "height": self.height}


def logical_size(width: int, height: int, scale: float = 1.0) -> tuple:
    s = float(scale) if scale and float(scale) > 0 else 1.0
    return max(1, int(round(width / s))), max(1, int(round(height / s)))


def _overlap(a: Placement, b: Placement) -> bool:
    return (a.x < b.x + b.width and b.x < a.x + a.width
            and a.y < b.y + b.height and b.y < a.y + a.height)


def plan_layout(panel_w: int, panel_h: int, outputs: Sequence[Mapping]) -> List[Placement]:
    """Positions for each output dict: name, width, height, scale (opt), position (opt).

    The panel size is already logical. Returns placements in input order; raises
    ValueError on duplicate names or if the result would overlap (it cannot, by
    construction; the check guards future edits).
    """
    names = [str(o["name"]) for o in outputs]
    if len(set(names)) != len(names):
        raise ValueError("duplicate output names")
    right_x, left_x, above_y = int(panel_w), 0, 0
    placed: List[Placement] = []
    for o in outputs:
        w, h = logical_size(int(o["width"]), int(o["height"]), o.get("scale") or 1.0)
        side = o.get("position") if o.get("position") in SIDES else "right"
        if side == "left":
            left_x -= w
            p = Placement(str(o["name"]), left_x, 0, w, h)
        elif side == "above":
            above_y -= h
            p = Placement(str(o["name"]), 0, above_y, w, h)
        else:
            p = Placement(str(o["name"]), right_x, 0, w, h)
            right_x += w
        placed.append(p)
    panel = Placement("panel", 0, 0, int(panel_w), int(panel_h))
    boxes = [panel] + placed
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            if _overlap(a, b):
                raise ValueError(f"layout overlap: {a.name} / {b.name}")
    return placed


def kscreen_args(placements: Iterable[Placement]) -> List[str]:
    """One kscreen-doctor argv: every position in a single call (KWin drops quick repeats)."""
    return ["kscreen-doctor", *[p.kscreen_arg() for p in placements]]
