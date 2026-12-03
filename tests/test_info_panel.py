"""The info panel must load, refresh, and refuse focus — all checkable headless."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication

_app = QGuiApplication.instance() or QGuiApplication([])

from app.ui.info_panel import QML_FILE, create_info_panel, place_on_output


def test_qml_file_exists():
    assert QML_FILE.is_file()


def test_info_panel_loads_and_shows_provider_text():
    view = create_info_panel(lambda: "cpu 4% | ram 12%", show=False)
    try:
        assert view.rootObject().property("bodyText") == "cpu 4% | ram 12%"
    finally:
        view.close()


def test_info_panel_does_not_accept_focus():
    view = create_info_panel(show=False)
    try:
        assert bool(view.flags() & Qt.WindowDoesNotAcceptFocus)
        assert bool(view.flags() & Qt.WindowStaysOnTopHint)
    finally:
        view.close()


def test_broken_provider_reports_unavailable_instead_of_raising():
    def explode():
        raise RuntimeError("sensor gone")

    view = create_info_panel(explode, show=False)
    try:
        assert "unavailable" in view.rootObject().property("bodyText")
    finally:
        view.close()


def test_place_on_output_rejects_out_of_range():
    view = create_info_panel(show=False)
    try:
        assert place_on_output(view, 99) is False
        assert place_on_output(view, 0) is True
    finally:
        view.close()
