"""Gesture binding validation and persistence.

The interesting cases are all refusals: a binding in an iOS-reserved zone will never
arrive, so it must not be saveable, and the refusal has to say which iOS gesture owns
that area. These tests pin that, plus round-tripping and the argv planning.
"""

import json

import pytest

from app.core.gestures import (
    ACTIONS,
    RESERVED_ZONES,
    GestureBinding,
    default_bindings,
    load_bindings,
    reserved_zones_for_ui,
    save_bindings,
    to_argv,
    validate,
)


def test_defaults_are_valid():
    for binding in default_bindings():
        ok, reason = validate(binding)
        assert ok, f"{binding.name}: {reason}"


def test_defaults_avoid_every_reserved_zone():
    zones = {b.zone for b in default_bindings()}
    assert not zones & set(RESERVED_ZONES)


@pytest.mark.parametrize("zone", sorted(RESERVED_ZONES))
def test_reserved_zone_is_refused_with_its_reason(zone):
    ok, reason = validate(GestureBinding("x", zone, 2, "show_desktop"))
    assert not ok
    assert RESERVED_ZONES[zone]["reason"] in reason


def test_three_finger_horizontal_is_refused_as_undo_redo():
    ok, reason = validate(GestureBinding("x", "left", 3, "workspace_next"))
    assert not ok
    assert "undo/redo" in reason


def test_two_finger_horizontal_is_allowed():
    ok, _ = validate(GestureBinding("x", "left", 2, "workspace_next"))
    assert ok


def test_finger_count_is_bounded():
    assert not validate(GestureBinding("x", "center", 0, "none"))[0]
    assert not validate(GestureBinding("x", "center", 6, "none"))[0]


def test_unknown_action_is_refused():
    ok, reason = validate(GestureBinding("x", "center", 2, "launch_the_missiles"))
    assert not ok
    assert "unknown action" in reason


def test_unknown_zone_is_refused():
    ok, reason = validate(GestureBinding("x", "somewhere", 2, "none"))
    assert not ok
    assert "unknown zone" in reason


def test_to_argv_returns_the_action_command():
    argv = to_argv(GestureBinding("desk", "center", 4, "show_desktop"))
    assert argv[:3] == ["qdbus6", "org.kde.KWin", "/KWin"]


def test_to_argv_refuses_an_invalid_binding():
    with pytest.raises(ValueError):
        to_argv(GestureBinding("bad", "bottom", 2, "show_desktop"))


def test_none_action_plans_nothing():
    assert to_argv(GestureBinding("noop", "center", 2, "none")) == []


def test_every_action_declares_a_label():
    for name, spec in ACTIONS.items():
        assert spec["label"], f"{name} has no label"


def test_round_trip_preserves_valid_bindings(tmp_path):
    path = str(tmp_path / "gestures.json")
    bindings = [GestureBinding("Desktop", "center", 4, "show_desktop")]
    ok, _ = save_bindings(bindings, path)
    assert ok

    loaded = load_bindings(path)
    assert len(loaded) == 1
    assert loaded[0].to_dict() == bindings[0].to_dict()


def test_saving_an_invalid_binding_is_refused_and_writes_nothing(tmp_path):
    path = tmp_path / "gestures.json"
    ok, message = save_bindings([GestureBinding("bad", "bottom", 2, "none")], str(path))
    assert not ok
    assert "reserved" in message
    assert not path.exists()


def test_loading_a_file_with_a_bad_entry_keeps_the_good_ones(tmp_path):
    path = tmp_path / "gestures.json"
    path.write_text(json.dumps({"bindings": [
        {"name": "ok", "zone": "center", "fingers": 2, "action": "none"},
        {"name": "bad", "zone": "bottom", "fingers": 2, "action": "none"},
        {"name": "garbage"},
    ]}))
    loaded = load_bindings(str(path))
    assert [b.name for b in loaded] == ["ok"]


def test_loading_a_missing_file_returns_defaults(tmp_path):
    loaded = load_bindings(str(tmp_path / "nope.json"))
    assert [b.name for b in loaded] == [b.name for b in default_bindings()]


def test_loading_an_empty_list_returns_defaults(tmp_path):
    path = tmp_path / "gestures.json"
    path.write_text(json.dumps({"bindings": []}))
    assert len(load_bindings(str(path))) == len(default_bindings())


def test_ui_list_carries_a_reason_per_reserved_zone():
    entries = reserved_zones_for_ui()
    assert {e["zone"] for e in entries} == set(RESERVED_ZONES)
    assert all(e["reason"] for e in entries)
