"""Portability tests for displays: connector names, sysfs scan, kscreen parsing."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core import connectors, kscreen

FIXTURES = Path(__file__).parent / "fixtures" / "portability"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text()


PANELS = [
    ("eDP-1", "kscreen_edp1.txt", 2560, 1600),
    ("eDP-2", "kscreen_edp2.txt", 2880, 1800),
    ("LVDS-1", "kscreen_lvds1.txt", 1366, 768),
    ("DSI-1", "kscreen_dsi1.txt", 1920, 1200),
]


@pytest.mark.parametrize("name,fixture_name,width,height", PANELS)
def test_internal_panel_shapes(name, fixture_name, width, height):
    outputs = kscreen.parse_kscreen_doctor_output(fixture(fixture_name))
    panel = kscreen.panel_output(outputs)
    assert panel is not None and panel.name == name
    assert panel.enabled and panel.connected
    assert (panel.width, panel.height) == (width, height)


def test_desktop_without_internal_panel_has_no_panel_output():
    outputs = kscreen.parse_kscreen_doctor_output(fixture("kscreen_desktop_dp_hdmi.txt"))
    assert kscreen.panel_output(outputs) is None
    assert [item.name for item in outputs] == ["DP-1", "HDMI-A-1"]


def test_multiple_monitors_all_parse():
    outputs = kscreen.parse_kscreen_doctor_output(fixture("kscreen_multi_monitor.txt"))
    assert len(outputs) == 3
    assert outputs[2].name == "HDMI-A-1"
    assert outputs[2].enabled is False and outputs[2].connected is True


def test_sysfs_scan_handles_edp2_lvds_dsi(tmp_path):
    drm = tmp_path / "drm"
    names = ["card0-eDP-1", "card0-eDP-2", "card0-LVDS-1", "card0-DSI-1",
             "card0-DP-1", "card0-HDMI-A-1", "card0-Virtual-Monitor", "card0"]
    for entry in names:
        directory = drm / entry
        directory.mkdir(parents=True)
        (directory / "status").write_text("connected\n")
        (directory / "enabled").write_text("enabled\n")
    found = connectors.scan_connectors(str(drm))
    by_name = {connector.name: connector for connector in found}
    assert set(by_name) == {"eDP-1", "eDP-2", "LVDS-1", "DSI-1", "DP-1",
                            "HDMI-A-1", "Virtual-Monitor"}
    for internal in ("eDP-1", "eDP-2", "LVDS-1", "DSI-1"):
        assert by_name[internal].is_internal is True
    assert by_name["DP-1"].is_internal is False
    assert by_name["Virtual-Monitor"].is_virtual is True


def test_localized_kscreen_output_still_parses():
    localized = "\n".join([
        "Ausgabe: 1 eDP-1 0e2f4d8b-4f0e-4c5a-9b7d-2d4a1c6e8f01",
        "\taktiviert",
        "\tverbunden",
        "\tPriorität 1",
        "\tModi:  1:2560x1600@60.00*!",
        "\tGeometrie: 0,0 2560x1600",
        "\tSkalierung: 1",
    ])
    outputs = kscreen.parse_kscreen_doctor_output(localized)
    assert outputs and outputs[0].name == "eDP-1"
    assert (outputs[0].width, outputs[0].height) == (2560, 1600)
    assert outputs[0].current_mode is not None
    # The durable fix is to make kscreen-doctor speak C, whatever the desktop.
    assert kscreen.doctor_env({"LANG": "de_DE.UTF-8"})["LC_ALL"] == "C"


def test_kscreen_doctor_runs_with_the_c_locale():
    seen = {}

    def runner(argv, **kwargs):
        seen["argv"] = argv
        seen.update(kwargs)
        return type("Done", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    kscreen.run_kscreen_doctor(runner=runner)
    assert seen["argv"] == ["kscreen-doctor", "-o"]
    assert seen["env"]["LC_ALL"] == "C"
    assert seen["env"]["LANG"] == "C"
