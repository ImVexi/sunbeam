"""Generate the home-screen icons for the bridge web client.

iOS ignores SVG for `apple-touch-icon` and for manifest icons used on the home screen,
so the icon must exist as PNG at the sizes iOS and Android actually ask for. Drawn at
4x and downsampled so the strokes stay clean at 180 px.

Run:  python3 tools/make_icon.py
"""

from pathlib import Path

from PIL import Image, ImageDraw

BG = "#161a1f"
ACCENT = "#4da6ff"
SIZE = 1024
OUT = Path(__file__).resolve().parent.parent / "app" / "web" / "icons"


def draw(size: int = SIZE) -> Image.Image:
    image = Image.new("RGB", (size, size), BG)
    draw = ImageDraw.Draw(image)

    unit = size / 1024

    # Device outline: the same gesture as the app's icon, drawn to sit inside iOS' mask.
    left, top, right, bottom = 232 * unit, 190 * unit, 792 * unit, 834 * unit
    radius = 72 * unit
    stroke = 34 * unit
    draw.rounded_rectangle([left, top, right, bottom], radius=radius,
                           outline=ACCENT, width=int(stroke))

    # Three content lines, longest to shortest, as on the icon SVG.
    lines = [
        (300, 372, 724, 1.0),
        (300, 500, 646, 0.75),
        (300, 628, 560, 0.55),
    ]
    for x1, y1, x2, alpha in lines:
        colour = tuple(int(int(ACCENT[i:i + 2], 16) * alpha + int(BG[i:i + 2], 16) * (1 - alpha))
                       for i in (1, 3, 5))
        draw.line([x1 * unit, y1 * unit, x2 * unit, y1 * unit],
                  fill=colour, width=int(46 * unit))
        # Rounded caps, since ImageDraw draws square ends.
        for x in (x1, x2):
            draw.ellipse([x * unit - 23 * unit, y1 * unit - 23 * unit,
                          x * unit + 23 * unit, y1 * unit + 23 * unit], fill=colour)

    return image


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    master = draw()
    for size in (180, 192, 512, 1024):
        master.resize((size, size), Image.LANCZOS).save(OUT / f"icon-{size}.png",
                                                        "PNG", optimize=True)
        print(OUT / f"icon-{size}.png")


if __name__ == "__main__":
    main()
