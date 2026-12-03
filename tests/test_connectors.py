"""Connector control tests.

The mechanism these cover replaced a KScreen call that printed success and changed
nothing, so the assertions are about *which* output is targeted and *what order* the
writes happen in - the two places that failure hid.
"""

import textwrap
from pathlib import Path

import pytest

from app.core.connectors import (
    OFF,
    ON,
    Connector,
    argv_set_backlight,
    argv_set_status,
    default_target,
    disable_candidates,
    plan_restore,
    plan_solo,
    scan_connectors,
    verify_state,
)


def _tree(root: Path, layout: dict) -> Path:
    """Build a fake /sys/class/drm tree: {dir: (status, enabled)}."""
    for entry, (status, enabled) in layout.items():
        directory = root / entry
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "status").write_text(status + "\n")
        (directory / "enabled").write_text(enabled + "\n")
    return root


@pytest.fixture
def drm(tmp_path):
    return _tree(
        tmp_path,
        {
            "card0-eDP-1": ("connected", "enabled"),
            "card0-DP-1": ("disconnected", "disabled"),
            "card0-DP-2": ("disconnected", "disabled"),
            "card0-HDMI-A-1": ("disconnected", "disabled"),
        },
    )


def test_scan_names_connectors_by_the_part_after_card(tmp_path):
    root = _tree(tmp_path, {"card0-eDP-1": ("connected", "enabled")})
    (name,) = [c.name for c in scan_connectors(str(root))]
    assert name == "eDP-1"


def test_scan_skips_the_card_node_itself(tmp_path):
    root = _tree(tmp_path, {"card0": ("connected", "enabled")})
    (root / "card0" / "status").write_text("connected\n")
    assert scan_connectors(str(root)) == []


def test_only_connected_physical_outputs_are_candidates(drm):
    names = [c.name for c in disable_candidates(scan_connectors(str(drm)))]
    assert names == ["eDP-1"]


def test_internal_panel_sorts_first(drm):
    root = _tree(
        drm,
        {
            "card0-DP-1": ("connected", "enabled"),
            "card0-eDP-1": ("connected", "enabled"),
        },
    )
    names = [c.name for c in disable_candidates(scan_connectors(str(root)))]
    assert names[0] == "eDP-1"


def test_default_target_is_the_internal_panel(drm):
    assert default_target(scan_connectors(str(drm))) == "eDP-1"


def test_virtual_output_is_never_offered_for_disable(drm):
    root = _tree(drm, {"card0-Virtual-Monitor": ("connected", "enabled")})
    names = [c.name for c in disable_candidates(scan_connectors(str(root)))]
    assert "Virtual-Monitor" not in names


def test_virtual_connector_reports_itself_as_virtual():
    assert Connector("Virtual-1", "/x", "connected", "enabled").is_virtual


def test_status_argv_targets_the_named_connector():
    argv = argv_set_status("eDP-1", OFF, helper="/helper")
    assert argv == ["sudo", "-n", "/helper", "connector", "eDP-1", "off"]


def test_status_argv_refuses_a_path_as_a_name():
    with pytest.raises(ValueError):
        argv_set_status("../../etc/passwd", OFF)


def test_status_argv_refuses_an_unknown_state():
    with pytest.raises(ValueError):
        argv_set_status("eDP-1", "maybe")


def test_backlight_accepts_only_0_and_4():
    assert argv_set_backlight(4, helper="/helper")[-1] == "4"
    with pytest.raises(ValueError):
        argv_set_backlight(2)


def test_solo_turns_the_panel_off_before_the_backlight(drm):
    ops = plan_solo("eDP-1", scan_connectors(str(drm)))
    assert ["connector", "eDP-1", "off"] == ops[0][-3:]
    assert ops[1][-2] == "backlight"


def test_restore_turns_the_panel_on_before_lighting_it(drm):
    ops = plan_restore("eDP-1", scan_connectors(str(drm)))
    assert ["connector", "eDP-1", "on"] == ops[0][-3:]
    assert ops[1][-1] == "0"


def test_solo_without_a_target_raises_rather_than_guessing(tmp_path):
    root = _tree(tmp_path, {"card0-DP-1": ("disconnected", "disabled")})
    with pytest.raises(ValueError):
        plan_solo(None, scan_connectors(str(root)))


def test_verify_reports_the_truth_when_the_write_did_nothing():
    """The whole point: a 0 exit status is not evidence."""
    connectors = [Connector("eDP-1", "/x", "connected", "enabled")]
    ok, message = verify_state("eDP-1", OFF, connectors, backlight_root="/nonexistent")
    assert ok is False
    assert "expected disconnected" in message


def test_verify_checks_the_backlight_for_internal_panels(tmp_path):
    connectors = [Connector("eDP-1", "/x", "disconnected", "disabled")]
    backlight = tmp_path / "intel_backlight"
    backlight.mkdir()
    (backlight / "bl_power").write_text("0\n")

    ok, message = verify_state("eDP-1", OFF, connectors, backlight_root=str(tmp_path))
    assert ok is False
    assert "bl_power=0" in message


def test_verify_passes_when_status_and_backlight_agree(tmp_path):
    connectors = [Connector("eDP-1", "/x", "disconnected", "disabled")]
    backlight = tmp_path / "intel_backlight"
    backlight.mkdir()
    (backlight / "bl_power").write_text("4\n")

    ok, message = verify_state("eDP-1", OFF, connectors, backlight_root=str(tmp_path))
    assert ok is True
    assert "bl_power=4" in message


def test_verify_does_not_demand_a_backlight_for_external_outputs(tmp_path):
    connectors = [Connector("DP-1", "/x", "disconnected", "disabled")]
    ok, _ = verify_state("DP-1", OFF, connectors, backlight_root=str(tmp_path))
    assert ok is True


def test_verify_says_so_when_the_connector_is_absent():
    ok, message = verify_state("HDMI-A-1", ON, [Connector("eDP-1", "/x", "disconnected", "d")])
    assert ok is False
    assert "not present" in message
