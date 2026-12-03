"""Display tests.

The fixture is captured from a real machine (`kscreen-doctor -o` during a live stream), not
hand-written: an earlier revision of this module parsed a format kscreen-doctor does not
emit, and a hand-made fixture let it pass.
"""

from pathlib import Path

import pytest

from app.core.display import (
    DisplayManager,
    DisplayMode,
    detect_touch_device,
    parse_input_devices,
)
from app.core.connectors import Connector
from app.core.kscreen import is_portal_output, panel_output, parse_kscreen_doctor_output

FIXTURE = Path(__file__).parent / "fixtures" / "kscreen-doctor-real.txt"


@pytest.fixture(scope="module")
def real_output():
    return parse_kscreen_doctor_output(FIXTURE.read_text())


def test_real_fixture_parses_three_outputs(real_output):
    assert len(real_output) == 3
    assert [o.name for o in real_output] == [
        "Virtual-virtual-xdp-kde-",
        "Virtual-1",
        "eDP-1",
    ]


def test_portal_output_is_detected_and_enabled(real_output):
    portal = [o for o in real_output if is_portal_output(o)]
    assert len(portal) == 1
    assert portal[0].enabled is True
    assert portal[0].priority == 1
    assert portal[0].geometry == "0,0 2360x1640"
    assert portal[0].scale == 1.0


def test_krfb_virtual_monitor_counts_as_the_stream_output():
    """krfb names its output `Virtual-Monitor`; the portal uses the long form."""
    text = "Output: 1 Virtual-Monitor abc\n\tenabled\n\tpriority 2\n\tGeometry: 1920,0 2360x1640\n"
    (output,) = parse_kscreen_doctor_output(text)
    assert is_portal_output(output)


def test_vkms_virtual_device_is_not_the_stream_output():
    text = "Output: 2 Virtual-1 b\n\tenabled\n\tpriority 2\n\tGeometry: 0,0 1024x768\n"
    (output,) = parse_kscreen_doctor_output(text)
    assert not is_portal_output(output)


def test_portal_output_without_enabled_line_counts_as_enabled(real_output):
    """kscreen-doctor prints no enabled/disabled line for portal outputs, only 'connected'."""
    portal = real_output[0]
    assert portal.connected is True
    assert portal.enabled is True


def test_panel_geometry_and_scale(real_output):
    panel = panel_output(real_output)
    assert panel is not None
    assert panel.name == "eDP-1"
    assert panel.enabled is False
    assert panel.priority == 2
    assert panel.scale == 1.25


def test_modes_are_parsed_with_current_flag(real_output):
    panel = panel_output(real_output)
    assert len(panel.modes) == 17
    current = panel.current_mode
    assert current is not None
    assert (current.width, current.height) == (1920, 1200)
    assert current.current is True


def test_garbage_and_empty_input_do_not_raise():
    assert parse_kscreen_doctor_output("") == []
    assert parse_kscreen_doctor_output("total nonsense\nmore nonsense\n") == []


def test_partial_output_block_keeps_what_it_has():
    text = "Output: 1 HDMI-1 abc\n\tenabled\n\tGeometry: 1920,0 2560x1440\n"
    (output,) = parse_kscreen_doctor_output(text)
    assert output.enabled is True
    assert output.geometry == "1920,0 2560x1440"
    assert output.scale == 1.0


# ---- planning --------------------------------------------------------------

def _manager(outputs, argv_seen=None, connectors=None):
    class Result:
        returncode = 0
        stdout = ""
        stderr = ""

    if connectors is None:
        connectors = [
            Connector("eDP-1", "/sys/class/drm/card0-eDP-1", "connected", "enabled"),
        ]
    manager = DisplayManager(
        command_runner=lambda *a, **k: Result(),
        connector_scanner=lambda: list(connectors),
    )
    manager.list_outputs = lambda: outputs  # type: ignore[assignment]
    return manager


def test_only_mode_takes_the_panel_off_the_bus(real_output):
    """Solo must not rely on kscreen: it reports success and changes nothing."""
    state = parse_kscreen_doctor_output(FIXTURE.read_text())
    for output in state:
        if output.name == "eDP-1":
            output.enabled = True
    manager = _manager(state)
    plan = manager.plan_mode(DisplayMode.ONLY, state)

    assert "output.eDP-1.disable" not in plan.argv, "kscreen cannot disable the last panel"
    assert plan.panel_ops[0][-2:] == ["eDP-1", "off"]
    assert plan.panel_ops[1][-1] == "4"


def test_only_mode_is_noop_when_already_correct(real_output):
    # Already solo: the panel is off the bus, so there is nothing to do at all.
    state = parse_kscreen_doctor_output(FIXTURE.read_text())
    for output in state:
        if output.name == "eDP-1":
            output.enabled = False
    connectors = [
        Connector("eDP-1", "/sys/class/drm/card0-eDP-1", "disconnected", "disabled"),
    ]
    manager = _manager(state, connectors=connectors)
    plan = manager.plan_mode(DisplayMode.ONLY, state)
    assert plan.argv == []
    assert plan.panel_ops == []


def test_extended_mode_puts_the_ipad_to_the_right_of_the_panel(real_output):
    """The panel is pinned at 0,0 by KWin; moving it is refused. The virtual moves."""
    manager = _manager(real_output)
    plan = manager.plan_mode(DisplayMode.EXTENDED, real_output)
    panel = next(o for o in real_output if o.name == "eDP-1")
    assert f"output.Virtual-virtual-xdp-kde-.position.{panel.width},0" in plan.argv
    assert "output.eDP-1.priority.1" in plan.argv
    assert not any("output.eDP-1.position" in a for a in plan.argv)
    assert "output.Virtual-virtual-xdp-kde-.priority.2" in plan.argv


def test_extended_mode_offset_follows_the_panel_width_not_a_constant(real_output):
    state = parse_kscreen_doctor_output(FIXTURE.read_text())
    for output in state:
        if output.name == "eDP-1":
            output.width = 2560
    manager = _manager(state)
    plan = manager.plan_mode(DisplayMode.EXTENDED, state)
    assert "output.Virtual-virtual-xdp-kde-.position.2560,0" in plan.argv


def test_scale_above_one_is_corrected(real_output):
    state = parse_kscreen_doctor_output(FIXTURE.read_text())
    state[0].scale = 2.0
    manager = _manager(state)
    plan = manager.plan_mode(DisplayMode.ONLY, state)
    assert "output.Virtual-virtual-xdp-kde-.scale.1.0" in plan.argv


def test_idle_mode_restores_panel(real_output):
    manager = _manager(real_output)
    plan = manager.plan_mode(DisplayMode.IDLE, real_output)
    assert "output.eDP-1.enable" in plan.argv
    assert "output.eDP-1.priority.1" in plan.argv


def test_idle_mode_moves_a_displaced_panel_back_to_origin():
    text = "Output: 1 eDP-1 x\n\tenabled\n\tpriority 2\n\tGeometry: 2360,0 1536x960\n"
    state = parse_kscreen_doctor_output(text)
    manager = _manager(state)
    plan = manager.plan_mode(DisplayMode.IDLE, state)
    assert "output.eDP-1.position.0,0" in plan.argv
    assert "output.eDP-1.priority.1" in plan.argv


def test_no_virtual_output_means_no_stream():
    state = parse_kscreen_doctor_output(FIXTURE.read_text())
    state = [o for o in state if not is_portal_output(o)]
    manager = _manager(state)
    assert manager.is_stream_live() is False
    assert manager.plan_mode(DisplayMode.ONLY, state).argv == []


def test_orphan_virtual_outputs_are_disabled():
    text = (
        "Output: 1 Virtual-virtual-xdp-kde- a\n\tenabled\n\tpriority 1\n\tGeometry: 0,0 2360x1640\n"
        "Output: 2 Virtual-1 b\n\tenabled\n\tpriority 2\n\tGeometry: 0,0 1024x768\n"
    )
    state = parse_kscreen_doctor_output(text)
    manager = _manager(state)
    plan = manager.plan_orphan_cleanup(state)
    assert plan.argv[1:] == ["output.Virtual-1.disable"]


# ---- input devices ---------------------------------------------------------

PROC_INPUT = '''
I: Bus=0018 Vendor=056a Product=53fe Version=0100
N: Name="Wacom HID 53FE Finger"
P: Phys=i2c-WCOM53FE:00
H: Handlers=event6 mouse4
B: PROP=2
B: EV=b
I: Bus=0003 Vendor=0000 Product=0000 Version=0000
N: Name="libvirtualhid Touchscreen"
H: Handlers=event21 mouse7
I: Bus=0011 Vendor=0002 Product=0007 Version=0000
N: Name="AT Translated Set 2 keyboard"
H: Handlers=sysrq kbd event3
'''


def test_parse_input_devices_pairs_names_and_handlers():
    devices = parse_input_devices(PROC_INPUT)
    names = [name for name, _ in devices]
    assert "Wacom HID 53FE Finger" in names
    assert "libvirtualhid Touchscreen" in names


def test_touch_device_detection_finds_both_devices():
    assert detect_touch_device(PROC_INPUT) is True


def test_keyboard_only_system_is_not_a_touchscreen():
    text = PROC_INPUT.replace("Wacom HID 53FE Finger", "ELAN Touchpad").replace(
        "libvirtualhid Touchscreen", "Generic Mouse"
    )
    assert detect_touch_device(text) is False


def test_ansi_colour_codes_are_stripped():
    """kscreen-doctor emits ANSI colours when it detects a terminal; the parser must cope."""
    text = "\x1b[1mOutput: 1 HDMI-1 abc\x1b[0m\n\tenabled\n\tGeometry: 0,0 1920x1080\n"
    (output,) = parse_kscreen_doctor_output(text)
    assert output.name == "HDMI-1"
    assert output.enabled is True
    assert output.geometry == "0,0 1920x1080"


def test_restore_after_solo_finds_the_panel_even_when_kscreen_dropped_it():
    """Solo removes eDP-1 from kscreen entirely; recovery must still know the name."""
    state = parse_kscreen_doctor_output(
        "Output: 1 Virtual-Monitor abc\n\tenabled\n\tpriority 1\n\tGeometry: 0,0 2360x1640\n"
    )
    connectors = [Connector("eDP-1", "/sys/class/drm/card0-eDP-1", "disconnected", "disabled")]
    manager = _manager(state, connectors=connectors)

    plan = manager.plan_mode(DisplayMode.IDLE, state)

    # The panel is off the bus, so KScreen cannot lay it out yet: the connector must
    # come back first, then a second planning pass sets position and priority.
    assert ["connector", "eDP-1", "on"] == plan.panel_ops[0][-3:]
    assert plan.argv == []
