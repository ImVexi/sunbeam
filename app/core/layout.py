"""Pure layout planner for the laptop panel plus N virtual outputs.

Every output is placed by its device profile position:

* ``right``: to the right of the panel, then of earlier right outputs, top edges aligned.
* ``left``:  to the left, mirrored, top edges aligned.
* ``above``: above the panel, left edge aligned, stacking upwards.

KWin rejects a negative output position, so the whole layout is translated at the end so
that the minimum x/y is zero - for ``left`` and ``above`` that moves the panel rather than
placing the output at a negative coordinate.

Sizes are *logical* (mode / scale, rounded), which is what KWin positions with. Order of
the input list decides who sits closest to the panel. Nothing here touches the system.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List, Mapping, Optional, Sequence, Tuple

SIDES = ("right", "left", "above")


@dataclass(frozen=True)
class Placement:
    name: str
    x: int
    y: int
    width: int   # logical
    height: int  # logical

    def kscreen_arg(self) -> str:
        # krfb-virtualmonitor names its connector after --name, and KWin prefixes
        # every virtual output with "Virtual-"; kscreen-doctor only accepts the
        # real connector name.
        prefix = "" if self.name.startswith(("Virtual-", "eDP", "HDMI", "DP", "panel")) else "Virtual-"
        name = f"{prefix}{self.name}"
        return f"output.{name}.position.{self.x},{self.y}"

    def to_dict(self) -> dict:
        return {"name": self.name, "x": self.x, "y": self.y,
                "width": self.width, "height": self.height}


def logical_size(width: int, height: int, scale: float = 1.0) -> tuple:
    s = float(scale) if scale and float(scale) > 0 else 1.0
    return max(1, int(round(width / s))), max(1, int(round(height / s)))


def _overlap(a: Placement, b: Placement) -> bool:
    return (a.x < b.x + b.width and b.x < a.x + a.width
            and a.y < b.y + b.height and b.y < a.y + a.height)


def plan_with_panel(panel_w: int, panel_h: int, outputs: Sequence[Mapping],
                    panel_name: str = "panel") -> Tuple[Placement, List[Placement]]:
    """Positions for the panel and each output dict (name, width, height, scale, position).

    KWin refuses a negative output position, so a side is realised by moving the panel
    instead of placing an output at a negative coordinate: the whole layout is built
    around the panel, then translated so the minimum x/y is zero. The panel is therefore
    not always at 0,0, which is legal (a primary output may sit anywhere) and is the only
    way to get a display left of or above the laptop panel on this compositor.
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
    panel = Placement(str(panel_name), 0, 0, int(panel_w), int(panel_h))
    boxes = [panel] + placed
    dx = -min(b.x for b in boxes)
    dy = -min(b.y for b in boxes)
    if dx or dy:
        shifted = [Placement(b.name, b.x + dx, b.y + dy, b.width, b.height) for b in boxes]
        panel, placed = shifted[0], shifted[1:]
        boxes = shifted
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            if _overlap(a, b):
                raise ValueError(f"layout overlap: {a.name} / {b.name}")
    return panel, placed


def plan_layout(panel_w: int, panel_h: int, outputs: Sequence[Mapping]) -> List[Placement]:
    """Placements for the outputs only (see plan_with_panel for the panel itself)."""
    return plan_with_panel(panel_w, panel_h, outputs)[1]


def kscreen_args(placements: Iterable[Placement],
                 panel: Optional[Placement] = None) -> List[str]:
    """One kscreen-doctor argv: every position in a single call (KWin drops quick repeats).

    Pass the panel placement too when the layout translated it (left/above), otherwise the
    panel stays where it is and the outputs can overlap it.
    """
    items = ([panel] if panel is not None else []) + list(placements)
    return ["kscreen-doctor", *[p.kscreen_arg() for p in items]]
