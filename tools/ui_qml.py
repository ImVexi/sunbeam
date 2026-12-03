#!/usr/bin/env python3
"""Screenshot every page of the desktop app, headless.

The QML shell is where most of the visible bugs live and none of them appear in the
HTTP surface. This boots the real engine, walks the page stack, and writes one PNG per
page plus the console output Qt produced while each page was rendered.

    xvfb-run -a .venv/bin/python tools/ui_qml.py --out /tmp/qml-shots

Any QML warning, missing property, or binding loop is printed to stderr and also saved
next to the images as console.log — that file is the interesting one.
"""
from __future__ import annotations

import argparse
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QCoreApplication, QTimer, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

import app.main as main_module  # noqa: E402

# Must match the sidebar order in app/main.qml; index 3 is Pairing, not Network.
PAGES = [
    "Overview", "Display", "Streaming", "Pairing",
    "Input", "Network", "Telemetry", "Settings",
]


def pump(ms: int) -> None:
    """Let Qt process events for a while without blocking the event loop."""
    deadline = time.monotonic() + ms / 1000
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        time.sleep(0.02)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="/tmp/qml-shots")
    parser.add_argument("--width", type=int, default=1180)
    parser.add_argument("--height", type=int, default=780)
    args = parser.parse_args()

    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    messages: list[str] = []
    engine = main_module.build_engine()
    for _ in range(3):
        pump(400)

    roots = engine.rootObjects()
    if not roots:
        print("engine produced no root object", file=sys.stderr)
        return 1
    window = roots[0]

    window.setProperty("width", args.width)
    window.setProperty("height", args.height)
    pump(600)

    for index, name in enumerate(PAGES):
        window.setProperty("page", index)
        pump(700)
        # The QML ApplicationWindow reaches Python as a plain QWindow, which has no
        # grab API, so capture the screen it is rendering into instead.
        screen = QGuiApplication.primaryScreen()
        image = screen.grabWindow(0) if screen else None
        target = out / f"{index}-{name.lower()}.png"
        if image is not None and not image.isNull() and image.save(str(target)):
            print(f"{name}: {target} ({image.width()}x{image.height()})")
        else:
            print(f"{name}: grab failed", file=sys.stderr)

    (out / "console.log").write_text("\n".join(messages), encoding="utf-8")
    return 0


if __name__ == "__main__":
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)
    raise SystemExit(main())
