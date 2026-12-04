"""Static checks on the hand-written QML controls.

The QML is not instantiated here: these controls bind to the ``controller`` context
object, so a headless instantiation would test a mock more than the layout. What can be
checked cheaply and meaningfully is the contract the audit cares about — every
interactive control exposes a 44 px target, is reachable with Tab, and carries an
accessible name/role. Editing one of those away should fail a test, not ship.
"""

import re

import pytest

from pathlib import Path

QML = Path(__file__).resolve().parents[1] / "app" / "qml" / "components"

TARGET_FILES = ["AppButton.qml", "Segmented.qml", "Sidebar.qml", "Toggle.qml"]


def source(name: str) -> str:
    return (QML / name).read_text(encoding="utf-8")


def implicit_heights(text: str) -> list[int]:
    return [int(value) for value in re.findall(r"implicitHeight:\s*(\d+)", text)]


@pytest.mark.parametrize("name", TARGET_FILES)
def test_interactive_control_is_at_least_44_px_tall(name):
    text = source(name)
    # Sidebar also sizes 8-10 px spacers; only controls are in scope.
    heights = [height for height in implicit_heights(text) if height >= 20]
    assert heights, f"{name} declares no control height"
    assert min(heights) >= 44, f"{name} has a {min(heights)} px target"
    for legacy in (24, 34, 36):
        assert f"implicitHeight: {legacy}" not in text, f"{name} still has a {legacy} px control"


def test_segmented_options_fill_the_48_px_container():
    text = source("Segmented.qml")
    assert "implicitHeight: 48" in text
    # 2 px insets on each side leave a 44 px option.
    assert "anchors.margins: 2" in text


def test_toggle_keeps_a_44_px_hit_area_around_its_smaller_track():
    text = source("Toggle.qml")
    assert "implicitHeight: 44" in text
    assert re.search(r"width:\s*44\s*\n\s*height:\s*24", text), "track should stay visually compact"


@pytest.mark.parametrize("name", ["Sidebar.qml", "Segmented.qml", "Toggle.qml"])
def test_keyboard_reachable(name):
    text = source(name)
    assert "activeFocusOnTab: true" in text
    assert "Keys.onReturnPressed" in text
    assert "Keys.onSpacePressed" in text


@pytest.mark.parametrize("name", TARGET_FILES)
def test_has_accessible_role_and_name(name):
    text = source(name)
    assert "Accessible.role:" in text
    assert "Accessible.name:" in text


def test_focus_is_visible():
    """A keyboard user must be able to see where focus is."""
    assert "button.activeFocus" in source("AppButton.qml")
    assert "activeFocus ? 2 : 0" in source("Segmented.qml")
    assert "activeFocus ? 2 : 1" in source("Sidebar.qml")
    assert "toggle.activeFocus" in source("Toggle.qml")


def test_sidebar_rows_are_tabs_with_a_selected_state():
    text = source("Sidebar.qml")
    assert "Accessible.PageTab" in text
    assert text.count("Accessible.selected:") == 2
