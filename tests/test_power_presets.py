"""Battery-aware presets: sysfs reader and pure caps."""

import os

import pytest

from app.core import power_presets as pp


def make_supply(root, name, kind, **fields):
    path = root / name
    path.mkdir()
    (path / "type").write_text(kind)
    for key, value in fields.items():
        (path / key).write_text(str(value))
    return path


def test_ac_reads_adapter_and_battery(tmp_path):
    make_supply(tmp_path, "AC", "Mains", online=1)
    make_supply(tmp_path, "BAT0", "Battery", capacity=87, status="Charging")
    state = pp.read_power_state(str(tmp_path))
    assert state.on_ac and state.percent == 87 and state.batteries == 1
    assert pp.classify(state) == "ac"
    assert pp.choose_preset(state).bitrate_mbps == 40


def test_battery_mid_range_keeps_sixty_fps(tmp_path):
    make_supply(tmp_path, "AC", "Mains", online=0)
    make_supply(tmp_path, "BAT0", "Battery", capacity=64, status="Discharging")
    state = pp.read_power_state(str(tmp_path))
    assert not state.on_ac
    assert pp.classify(state) == "battery"
    preset = pp.choose_preset(state)
    assert (preset.name, preset.bitrate_mbps, preset.fps) == ("battery", 20, 60)


@pytest.mark.parametrize("pct", [0, 5, 20])
def test_low_battery_caps_fps(tmp_path, pct):
    make_supply(tmp_path, "BAT0", "Battery", capacity=pct, status="Discharging")
    state = pp.read_power_state(str(tmp_path))
    preset = pp.choose_preset(state)
    assert preset.name == "battery_low"
    assert (preset.bitrate_mbps, preset.fps) == (10, 30)


def test_low_threshold_is_not_triggered_above(tmp_path):
    make_supply(tmp_path, "BAT0", "Battery", capacity=21, status="Discharging")
    assert pp.choose_preset(pp.read_power_state(str(tmp_path))).name == "battery"


def test_multiple_batteries_take_the_weakest(tmp_path):
    make_supply(tmp_path, "BAT0", "Battery", capacity=80, status="Discharging")
    make_supply(tmp_path, "BAT1", "Battery", capacity=12, status="Discharging")
    state = pp.read_power_state(str(tmp_path))
    assert state.batteries == 2 and state.percent == 12
    assert pp.classify(state) == "battery_low"


def test_charging_status_implies_ac_without_adapter_entry(tmp_path):
    make_supply(tmp_path, "BAT0", "Battery", capacity=55, status="Charging")
    state = pp.read_power_state(str(tmp_path))
    assert state.on_ac and pp.choose_preset(state).name == "ac"


def test_full_status_implies_ac(tmp_path):
    make_supply(tmp_path, "BAT0", "Battery", capacity=100, status="Full")
    assert pp.read_power_state(str(tmp_path)).on_ac


def test_missing_tree_is_unknown_not_a_crash():
    state = pp.read_power_state("/nonexistent/power_supply")
    assert state == pp.PowerState(on_ac=False, percent=None, status="", batteries=0)
    preset = pp.choose_preset(state)
    assert preset.name == "unknown" and preset.bitrate_mbps == 30


def test_desktop_without_battery_is_unknown(tmp_path):
    make_supply(tmp_path, "AC", "Mains", online=1)
    state = pp.read_power_state(str(tmp_path))
    assert state.batteries == 0
    assert pp.choose_preset(state).name == "unknown"


def test_unreadable_capacity_still_reports_battery(tmp_path):
    make_supply(tmp_path, "BAT0", "Battery", status="Discharging")
    state = pp.read_power_state(str(tmp_path))
    assert state.batteries == 1 and state.percent is None
    assert pp.choose_preset(state).name == "battery"


def test_zero_capacity_is_clamped_and_low(tmp_path):
    make_supply(tmp_path, "BAT0", "Battery", capacity=-4, status="Discharging")
    state = pp.read_power_state(str(tmp_path))
    assert state.percent == 0 and pp.classify(state) == "battery_low"


def test_junk_values_do_not_raise(tmp_path):
    make_supply(tmp_path, "BAT0", "Battery", capacity="n/a", status="")
    state = pp.read_power_state(str(tmp_path))
    assert state.percent is None and state.batteries == 1


def test_unknown_power_supply_types_are_ignored(tmp_path):
    make_supply(tmp_path, "hidpp_battery_0", "Battery", capacity=50, status="Discharging")
    make_supply(tmp_path, "ucsi", "USB", online=1)
    state = pp.read_power_state(str(tmp_path))
    assert state.on_ac and state.percent == 50


def test_caps_lower_but_never_raise():
    preset = pp.choose_preset(pp.PowerState(on_ac=True, percent=100, batteries=1))
    assert pp.cap_settings(preset, bitrate_mbps=80, fps=120) == {
        "bitrate_mbps": 40, "fps": 60, "preset": "ac", "capped": True,
    }
    assert pp.cap_settings(preset, bitrate_mbps=12, fps=30)["bitrate_mbps"] == 12
    assert pp.cap_settings(preset, bitrate_mbps=12, fps=30)["fps"] == 30


def test_missing_request_takes_the_cap():
    preset = pp.choose_preset(pp.PowerState(on_ac=False, percent=50, batteries=1))
    got = pp.cap_settings(preset)
    assert (got["bitrate_mbps"], got["fps"], got["capped"]) == (20, 60, False)


def test_garbage_request_is_ignored():
    preset = pp.choose_preset(pp.PowerState(on_ac=False, percent=50, batteries=1))
    got = pp.cap_settings(preset, bitrate_mbps="fast", fps=-3)
    assert (got["bitrate_mbps"], got["fps"]) == (20, 60)


def test_fractional_bitrate_is_preserved_below_cap():
    preset = pp.choose_preset(pp.PowerState(on_ac=True, percent=100, batteries=1))
    assert pp.cap_settings(preset, bitrate_mbps=7.5)["bitrate_mbps"] == 7.5


def test_describe_mentions_state_and_caps(tmp_path):
    make_supply(tmp_path, "BAT0", "Battery", capacity=10, status="Discharging")
    state = pp.read_power_state(str(tmp_path))
    text = pp.describe(state)
    assert "battery 10%" in text and "10 Mbps" in text and "30 fps" in text


def test_preset_dict_is_json_safe():
    import json
    preset = pp.choose_preset(pp.PowerState(on_ac=True, percent=100, batteries=1))
    assert json.loads(json.dumps(preset.to_dict()))["name"] == "ac"


def test_reads_real_root_without_raising():
    # The CI host may or may not have batteries; the call must always be safe.
    state = pp.read_power_state(pp.DEFAULT_ROOT)
    assert isinstance(state.on_ac, bool)
    assert os.path.isdir(pp.DEFAULT_ROOT) or state.batteries == 0
