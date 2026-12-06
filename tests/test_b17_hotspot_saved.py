"""B17: a saved hotspot config must be consistent and must not silently be open."""

from app.core.hotspot_config import (
    SecurityMode,
    channel_in_band,
    normalise_security,
    parse_saved_band,
    reconcile_hotspot_security,
    sanitise_saved_hotspot,
)
from app.core.wifi_caps import Band


FIELD_FILE = {"band": "5 GHz", "channel": 1, "width": 20, "security": "open"}


def test_field_file_is_repaired():
    clean, warnings = sanitise_saved_hotspot(FIELD_FILE, network_security="wpa2")
    assert clean["band"] == "5 GHz"
    assert clean["channel"] == 36  # channel 1 only exists in 2.4 GHz
    assert clean["security"] == SecurityMode.SECURITY_WPA2.value
    assert any("channel 1" in warning for warning in warnings)
    assert any("open" in warning for warning in warnings)


def test_open_is_refused_by_default_even_without_network_config():
    clean, _ = sanitise_saved_hotspot({"band": "2.4 GHz", "channel": 6, "security": "open"})
    assert clean["security"] != SecurityMode.SECURITY_OPEN.value


def test_open_is_kept_when_explicitly_allowed():
    clean, _ = sanitise_saved_hotspot(
        {"band": "2.4 GHz", "channel": 6, "security": "open"}, allow_open=True
    )
    assert clean["security"] == SecurityMode.SECURITY_OPEN.value


def test_band_labels_and_short_forms_parse():
    for value, band in (("5 GHz", Band.BAND_5GHZ), ("5GHz", Band.BAND_5GHZ),
                        ("5", Band.BAND_5GHZ), ("2.4", Band.BAND_2GHZ)):
        assert parse_saved_band(value) == band
    assert parse_saved_band("nonsense") is None


def test_channel_ranges_per_band():
    assert channel_in_band(1, Band.BAND_2GHZ)
    assert not channel_in_band(1, Band.BAND_5GHZ)
    assert channel_in_band(36, Band.BAND_5GHZ)
    assert channel_in_band(6, Band.BAND_6GHZ)


def test_unknown_security_never_falls_through_to_open():
    assert normalise_security("wep") is SecurityMode.SECURITY_WPA3
    assert normalise_security("open") is SecurityMode.SECURITY_WPA3


def test_network_json_wins_on_security_and_ssid():
    merged = reconcile_hotspot_security(
        {"band": "5 GHz", "channel": 36, "security": "open"},
        {"security": "wpa2", "ssid": "Sunbeam"},
    )
    assert merged["security"] == "wpa2"
    assert merged["ssid"] == "Sunbeam"
    assert merged["channel"] == 36


def test_missing_values_get_safe_defaults():
    clean, _ = sanitise_saved_hotspot({})
    assert clean["band"] == "2.4 GHz"
    assert clean["channel"] == 6
    assert clean["security"] in ("WPA2", "WPA3")
