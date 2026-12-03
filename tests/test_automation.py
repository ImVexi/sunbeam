"""Automation rules: pure decisions, no hardware touched."""

import time

from app.core.automation import AutomationStore, Rule, default_rules, evaluate, in_window


def rules(*items):
    return list(items)


def test_lan_lost_enables_hotspot_once_grace_expires():
    now = 1_700_000_000
    decision = evaluate(
        rules(Rule(id="a", kind="lan_lost", params={"grace_s": 30})),
        {"lan_carrier": False, "hotspot_active": False, "lan_down_since": now - 120, "now": now},
    )
    assert decision == [{"rule": "a", "action": "hotspot.enable", "reason": "wired link is down"}]


def test_lan_lost_waits_during_grace():
    now = time.time()
    decision = evaluate(
        rules(Rule(id="a", kind="lan_lost", params={"grace_s": 60})),
        {"lan_carrier": False, "hotspot_active": False, "lan_down_since": now - 5, "now": now},
    )
    assert decision == []


def test_lan_lost_does_nothing_when_wire_is_up():
    decision = evaluate(
        rules(Rule(id="a", kind="lan_lost")),
        {"lan_carrier": True, "hotspot_active": False, "now": time.time()},
    )
    assert decision == []


def test_lan_back_turns_hotspot_off():
    decision = evaluate(
        rules(Rule(id="b", kind="lan_back")),
        {"lan_carrier": True, "hotspot_active": True},
    )
    assert decision[0]["action"] == "hotspot.disable"
    assert decision[0]["reason"] == "wired link is back"


def test_schedule_enables_inside_window_and_disables_outside():
    inside = time.mktime((2026, 11, 30, 19, 0, 0, 0, 0, -1))
    outside = time.mktime((2026, 11, 30, 3, 0, 0, 0, 0, -1))
    rule = Rule(id="s", kind="schedule", params={"start": "18:00", "end": "23:00"})
    assert evaluate([rule], {"hotspot_active": False, "now": inside})[0]["action"] == "hotspot.enable"
    assert evaluate([rule], {"hotspot_active": True, "now": outside})[0]["action"] == "hotspot.disable"


def test_window_over_midnight():
    late = time.mktime((2026, 11, 30, 23, 30, 0, 0, 0, -1))
    early = time.mktime((2026, 11, 30, 2, 0, 0, 0, 0, -1))
    noon = time.mktime((2026, 11, 30, 12, 0, 0, 0, 0, -1))
    assert in_window(late, "22:00", "06:00") is True
    assert in_window(early, "22:00", "06:00") is True
    assert in_window(noon, "22:00", "06:00") is False


def test_while_streaming_keeps_hotspot_on():
    rule = Rule(id="x", kind="while_streaming", params={"also_disable": True})
    assert evaluate([rule], {"stream_live": True, "hotspot_active": False})[0]["action"] == "hotspot.enable"
    assert evaluate([rule], {"stream_live": False, "hotspot_active": True})[0]["action"] == "hotspot.disable"


def test_disabled_rules_are_ignored():
    decision = evaluate(
        rules(Rule(id="a", kind="lan_lost", enabled=False)),
        {"lan_carrier": False, "hotspot_active": False},
    )
    assert decision == []


def test_store_round_trips_and_upserts(tmp_path):
    store = AutomationStore(str(tmp_path / "automation.json"))
    assert [rule.id for rule in store.load()] == [rule.id for rule in default_rules()]
    store.upsert(Rule(id="wired-fallback", kind="lan_lost", enabled=True, params={"grace_s": 15}))
    stored = next(rule for rule in store.load() if rule.id == "wired-fallback")
    assert stored.enabled is True
    assert stored.params["grace_s"] == 15
    store.upsert(Rule(id="extra", kind="lan_back"))
    assert "extra" in [rule.id for rule in store.load()]
    store.remove("extra")
    assert "extra" not in [rule.id for rule in store.load()]
