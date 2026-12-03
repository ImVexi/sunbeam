"""Display-only information panel for the laptop screen during iPad Only mode.

What this does:
  - opens a fullscreen window with no focus
  - puts it on a chosen output (the laptop panel)
  - refuses keyboard focus so typing goes to the iPad session

What it cannot do, stated plainly: Wayland has no per-output input barrier and KWin has no
kiosk-output mode. The pointer can still cross onto this panel, and another application can
still open a window there. Those are compositor limits, documented in the README, not
oversights here.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

QML_FILE = Path(__file__).resolve().parent.parent / "qml" / "InfoPanel.qml"


def create_info_panel(text_provider=None, show: bool = True):
    """Create the panel window. Returns the view; the caller keeps the reference alive.

    Requires PySide6; imported lazily so core modules stay Qt-free.
    """
    from PySide6.QtCore import Qt, QTimer, QUrl
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQuick import QQuickView

    if QGuiApplication.instance() is None:
        raise RuntimeError("A QGuiApplication must exist before creating the info panel")

    view = QQuickView()
    view.setSource(QUrl.fromLocalFile(str(QML_FILE)))
    if view.status() != QQuickView.Ready or view.rootObject() is None:
        errors = "; ".join(e.toString() for e in view.errors())
        raise RuntimeError(f"Failed to load {QML_FILE}: {errors}")

    # Above everything, and never focused: the iPad session keeps the keyboard.
    view.setFlags(
        Qt.Window
        | Qt.WindowDoesNotAcceptFocus
        | Qt.WindowStaysOnTopHint
        | Qt.FramelessWindowHint
    )
    view.setColor("#0b0d10")

    if text_provider is not None:
        def refresh():
            try:
                view.rootObject().setProperty("bodyText", text_provider())
            except Exception as exc:  # a broken provider must not kill the panel
                view.rootObject().setProperty("bodyText", f"telemetry unavailable: {exc}")

        refresh()
        timer = QTimer(view)
        timer.setInterval(2000)
        timer.timeout.connect(refresh)
        timer.start()
        view._refresh_timer = timer

    if show:
        view.showFullScreen()
    return view


def place_on_output(view, output_index: int) -> bool:
    """Move the window to a screen by index. Returns False if that screen does not exist."""
    from PySide6.QtGui import QGuiApplication

    screens = QGuiApplication.screens()
    if not (0 <= output_index < len(screens)):
        return False
    view.setScreen(screens[output_index])
    return True


def panel_output_index(display_manager) -> Optional[int]:
    """Index of the laptop panel among Qt screens, matched by its logical size."""
    from PySide6.QtGui import QGuiApplication

    outputs = display_manager.list_outputs()
    panel = display_manager.find_panel(outputs)
    if panel is None:
        return None
    for index, screen in enumerate(QGuiApplication.screens()):
        size = screen.size()
        if size.width() == panel.width and size.height() == panel.height:
            return index
    return None
