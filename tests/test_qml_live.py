"""The desktop QML must be live and honest, not a page full of manual refreshes.

Two things are checked here:

* Statically, that the four (plus the Settings copy) Refresh buttons and the three
  inert profile toggles are gone, and that the Network page presents the active
  interface as status with a separate, labelled preference control.
* For real, offscreen, that ``main.qml`` loads against the real controller with no
  QML warnings about undefined properties, and that ``refresh()`` emits the signal
  the pairing card is bound to. That signal was the P6B "worst offender": a pending
  pairing request could never appear until an unrelated command ran.

PySide6 is optional in this repo, so the runtime test skips when it is missing.
"""

from __future__ import annotations

import os

from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
QML = ROOT / "app" / "qml"
PAGES = QML / "pages"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "name",
    ["OverviewPage.qml", "NetworkPage.qml", "TelemetryPage.qml", "PairingPage.qml"],
)
def test_page_has_no_refresh_button(name):
    text = read(PAGES / name)
    assert 'text: "Refresh"' not in text
    assert "controller.refresh()" not in text


def test_settings_has_no_refresh_button():
    text = read(PAGES / "SettingsPage.qml")
    assert 'text: "Refresh"' not in text
    assert "Refresh now" not in text


def test_input_page_has_no_inert_ergonomics_toggles():
    text = read(PAGES / "InputPage.qml")
    for key in ("large_targets", "shaded_corners", "floating_button"):
        assert key not in text, f"Input still offers the dead '{key}' switch"


def test_settings_page_has_no_inert_profile_toggles():
    text = read(PAGES / "SettingsPage.qml")
    for key in ("large_targets", "shaded_corners", "floating_button"):
        assert key not in text, f"Settings still offers the dead '{key}' switch"


def test_network_status_is_not_a_dropdown():
    text = read(PAGES / "NetworkPage.qml")
    # The link in force is a badge with the system's reason…
    assert "Active link" in text
    assert "StatusPill" in text
    # …and the only chooser says it is a preference.
    assert "Connection priority" in text
    assert "setConnectionPreference" in text


def test_sunfield_and_settings_rows_meet_the_touch_minimum():
    assert "implicitHeight: 44" in read(QML / "components" / "SunField.qml")
    settings = read(PAGES / "SettingsPage.qml")
    assert "implicitHeight: 44" in settings
    assert "implicitHeight: 34" not in settings


def test_pairing_uses_the_glossary_terms():
    text = read(PAGES / "PairingPage.qml")
    assert "PIN" not in text
    assert "pairing code" in text
    assert "Remote interface" not in text


@pytest.fixture(scope="module")
def loaded_engine():
    QtCore = pytest.importorskip("PySide6.QtCore")
    QtGui = pytest.importorskip("PySide6.QtGui")
    app = QtGui.QGuiApplication.instance() or QtGui.QGuiApplication([])

    from PySide6.QtQml import QQmlApplicationEngine  # noqa: F401

    import app.main as main_module

    messages: list[str] = []

    def handler(mode, context, message):
        messages.append(message)

    previous = QtCore.qInstallMessageHandler(handler)
    try:
        # No real machine probing: every shell command returns empty output.
        main_module._run_quiet = lambda *args, **kwargs: ""
        engine = main_module.build_engine(controller=main_module.Controller())
        app.processEvents()
    finally:
        QtCore.qInstallMessageHandler(previous)

    yield engine, messages

    engine.deleteLater()


def test_main_qml_loads_without_undefined_property_warnings(loaded_engine):
    engine, messages = loaded_engine
    assert engine.rootObjects(), "main.qml did not load"
    problems = [
        message for message in messages
        if any(marker in message for marker in (
            "is not defined", "ReferenceError", "Unable to assign",
            "Cannot assign", "Cannot read property", "TypeError",
            "Non-existent attached object", "is not a type",
        ))
    ]
    assert not problems, "QML referenced properties that do not exist:\n" + "\n".join(problems)


def test_refresh_notifies_the_pairing_bindings(loaded_engine):
    engine, _ = loaded_engine
    controller = engine.rootContext().contextProperty("controller")
    assert controller is not None

    fired = []
    controller.sunSettingsChanged.connect(lambda: fired.append(True))
    controller.refresh()

    assert fired, "refresh() did not emit sunSettingsChanged; the pairing card is stale"


def test_controller_exposes_the_network_state_snapshot(loaded_engine):
    engine, _ = loaded_engine
    controller = engine.rootContext().contextProperty("controller")
    state = controller.networkState
    assert isinstance(state, dict)
    assert "path" in state
    assert "preferred" in state
    assert "preference_options" in state
