"""Tests for the deterministic telemetry diagnosis rule table."""

from __future__ import annotations

import json

import pytest

from app.core.diagnosis import (
    LOSS_CRITICAL_PCT,
    SEVERITY_ORDER,
    TEMP_CRITICAL_C,
    TEMP_WARN_C,
    diagnose,
    summarize,
)


def codes(findings):
    return [finding["code"] for finding in findings]


def by_code(findings, code):
    return next(finding for finding in findings if finding["code"] == code)


# Fixtures -------------------------------------------------------------------

GOOD_SAMPLE = {
    "ts": 1000.0,
    "cpu_temp_c": 55.0,
    "thermal_throttled": False,
    "wifi_power_save": False,
    "encoder_frame_ms": 4.2,
    "fps": 60,
    "packet_loss_pct": 0.0,
    "link_speed_mbps": 866.0,
    "stream_bitrate_kbps": 20000,
    "usb_autosuspend": False,
    "cpu_governor": "schedutil",
}

THERMAL_SAMPLE = dict(GOOD_SAMPLE, cpu_temp_c=TEMP_WARN_C + 1)
HOT_SAMPLE = dict(GOOD_SAMPLE, cpu_temp_c=TEMP_CRITICAL_C + 2)
POWER_SAVE_SAMPLE = dict(GOOD_SAMPLE, wifi_power_save=True)
ENCODER_SAMPLE = dict(GOOD_SAMPLE, encoder_frame_ms=20.0)  # 60 fps -> 16.7 ms
LOSS_SAMPLE = dict(GOOD_SAMPLE, packet_loss_pct=1.5)
BAD_LOSS_SAMPLE = dict(GOOD_SAMPLE, packet_loss_pct=LOSS_CRITICAL_PCT + 1)
SLOW_LINK_SAMPLE = dict(GOOD_SAMPLE, link_speed_mbps=10.0,
                        stream_bitrate_kbps=20000)
SUSPEND_SAMPLE = dict(GOOD_SAMPLE, usb_autosuspend=True)
GOVERNOR_SAMPLE = dict(GOOD_SAMPLE, cpu_governor="powersave")


# Contract -------------------------------------------------------------------

def test_healthy_sample_produces_no_findings():
    assert diagnose([GOOD_SAMPLE], {"stream": {"active": True}}) == []


def test_missing_signals_never_produce_findings():
    assert diagnose([], {}) == []
    assert diagnose(None, None) == []
    assert diagnose([{}], {}) == []
    assert diagnose([{"cpu_temp_c": None, "packet_loss_pct": None}], {}) == []


def test_finding_shape_is_json_safe_and_complete():
    findings = diagnose([HOT_SAMPLE, POWER_SAVE_SAMPLE])
    assert findings
    for finding in findings:
        assert set(finding) == {"code", "severity", "message", "evidence",
                                "suggestion"}
        assert finding["code"]
        assert finding["severity"] in SEVERITY_ORDER
        assert finding["message"].strip()
        assert finding["suggestion"].strip()
        assert isinstance(finding["evidence"], dict)
    json.dumps(findings)  # evidence must be serialisable for the snapshot


def test_codes_are_unique_and_order_is_stable():
    sample = dict(
        GOOD_SAMPLE,
        cpu_temp_c=TEMP_CRITICAL_C + 1,
        wifi_power_save=True,
        encoder_frame_ms=30.0,
        packet_loss_pct=5.0,
        link_speed_mbps=5.0,
        usb_autosuspend=True,
        cpu_governor="powersave",
    )
    first = diagnose([sample])
    second = diagnose([sample])
    assert codes(first) == codes(second)
    assert codes(first) == [
        "thermal_throttling",
        "wifi_power_save",
        "encoder_over_budget",
        "packet_loss",
        "link_below_stream",
        "usb_autosuspend",
        "cpu_governor_powersave",
    ]
    assert len(codes(first)) == len(set(codes(first)))


def test_newest_sample_wins_and_empty_entries_are_skipped():
    assert "thermal_throttling" not in codes(diagnose([HOT_SAMPLE, GOOD_SAMPLE]))
    assert "thermal_throttling" in codes(diagnose([GOOD_SAMPLE, {}, HOT_SAMPLE]))
    assert "thermal_throttling" in codes(diagnose(HOT_SAMPLE))  # single mapping


# Thermal --------------------------------------------------------------------

def test_thermal_warning_and_critical_thresholds():
    warm = by_code(diagnose([THERMAL_SAMPLE]), "thermal_throttling")
    assert warm["severity"] == "warning"
    assert warm["evidence"]["cpu_temp_c"] == THERMAL_SAMPLE["cpu_temp_c"]

    hot = by_code(diagnose([HOT_SAMPLE]), "thermal_throttling")
    assert hot["severity"] == "critical"


def test_thermal_flag_without_temperature_is_critical():
    finding = by_code(diagnose([{"thermal_throttled": True}]), "thermal_throttling")
    assert finding["severity"] == "critical"
    assert finding["evidence"]["cpu_temp_c"] is None


def test_thermal_below_warning_is_silent():
    assert "thermal_throttling" not in codes(
        diagnose([dict(GOOD_SAMPLE, cpu_temp_c=TEMP_WARN_C - 1)]))


# Wi-Fi power save -----------------------------------------------------------

@pytest.mark.parametrize("value", [True, 1, "on", "enabled", "1"])
def test_wifi_power_save_truthy_spellings(value):
    finding = by_code(diagnose([dict(GOOD_SAMPLE, wifi_power_save=value)]),
                      "wifi_power_save")
    assert finding["severity"] == "warning"


@pytest.mark.parametrize("value", [False, 0, "off", "disabled", "no"])
def test_wifi_power_save_falsey_spellings(value):
    assert "wifi_power_save" not in codes(
        diagnose([dict(GOOD_SAMPLE, wifi_power_save=value)]))


# Encoder --------------------------------------------------------------------

def test_encoder_over_budget_uses_session_fps():
    finding = by_code(diagnose([dict(GOOD_SAMPLE, encoder_frame_ms=20.0, fps=None)],
                               {"stream": {"session": {"fps": 60}}}),
                      "encoder_over_budget")
    assert finding["severity"] == "warning"
    assert finding["evidence"]["frame_budget_ms"] == pytest.approx(1000 / 60, rel=1e-3)


def test_encoder_at_budget_is_silent():
    assert "encoder_over_budget" not in codes(
        diagnose([dict(GOOD_SAMPLE, encoder_frame_ms=1000 / 60)]))


def test_encoder_far_over_budget_is_critical():
    finding = by_code(diagnose([dict(GOOD_SAMPLE, encoder_frame_ms=40.0)]),
                      "encoder_over_budget")
    assert finding["severity"] == "critical"


def test_encoder_without_budget_or_fps_is_silent():
    sample = {"encoder_frame_ms": 50.0}
    assert diagnose([sample]) == []


# Packet loss ----------------------------------------------------------------

def test_packet_loss_warning_and_critical():
    assert by_code(diagnose([LOSS_SAMPLE]), "packet_loss")["severity"] == "warning"
    assert by_code(diagnose([BAD_LOSS_SAMPLE]), "packet_loss")["severity"] == "critical"


def test_zero_packet_loss_is_silent():
    assert "packet_loss" not in codes(diagnose([GOOD_SAMPLE]))


# Link speed -----------------------------------------------------------------

def test_link_speed_below_stream_bitrate():
    finding = by_code(diagnose([SLOW_LINK_SAMPLE]), "link_below_stream")
    assert finding["severity"] == "warning"
    assert finding["evidence"]["link_speed_mbps"] == 10.0
    assert finding["evidence"]["stream_bitrate_kbps"] == 20000


def test_link_speed_with_headroom_is_silent():
    # 20 Mb/s link vs 20 Mb/s stream is not enough once overhead is counted.
    assert "link_below_stream" in codes(
        diagnose([dict(GOOD_SAMPLE, link_speed_mbps=20.0,
                       stream_bitrate_kbps=20000)]))
    assert "link_below_stream" not in codes(
        diagnose([dict(GOOD_SAMPLE, link_speed_mbps=22.0,
                       stream_bitrate_kbps=20000)]))


def test_bitrate_can_come_from_the_stream_session():
    finding = by_code(
        diagnose([dict(GOOD_SAMPLE, stream_bitrate_kbps=None, link_speed_mbps=50.0)],
                 {"stream": {"session": {"bitrate_kbps": 100000}}}),
        "link_below_stream")
    assert finding["evidence"]["stream_bitrate_kbps"] == 100000


# USB autosuspend ------------------------------------------------------------

def test_usb_autosuspend_boolean_and_delay():
    assert "usb_autosuspend" in codes(diagnose([SUSPEND_SAMPLE]))
    assert "usb_autosuspend" in codes(
        diagnose([dict(GOOD_SAMPLE, usb_autosuspend=None, usb_autosuspend_ms=2000)]))
    assert "usb_autosuspend" not in codes(
        diagnose([dict(GOOD_SAMPLE, usb_autosuspend=None,
                       usb_autosuspend_ms=-1)]))


# Governor -------------------------------------------------------------------

def test_governor_powersave_case_insensitive():
    for value in ("powersave", "PowerSave", " powersave "):
        assert "cpu_governor_powersave" in codes(
            diagnose([dict(GOOD_SAMPLE, cpu_governor=value)]))
    assert "cpu_governor_powersave" not in codes(
        diagnose([dict(GOOD_SAMPLE, cpu_governor="performance")]))


# State fallback and summary -------------------------------------------------

def test_state_signals_are_used_when_sample_is_empty():
    findings = diagnose([{}], {"signals": {"cpu_temp_c": 97.0,
                                            "packet_loss_pct": 4.0}})
    assert set(codes(findings)) == {"thermal_throttling", "packet_loss"}


def test_summarize_counts_every_severity_key():
    findings = diagnose([dict(HOT_SAMPLE, wifi_power_save=True)])
    counts = summarize(findings)
    assert set(counts) == set(SEVERITY_ORDER)
    assert counts["critical"] == 1
    assert counts["warning"] == 1
    assert counts["info"] == 0
