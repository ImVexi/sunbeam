"""Portability tests for the Wi-Fi parsers that `sunbeam doctor` reuses.

Passing tests pin behaviour that already works across vendors.  Tests marked xfail
document a real defect in an existing module that this branch deliberately does not
edit (see SUPPORT-TABLE.md).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core import netcaps, wifi_caps

FIXTURES = Path(__file__).parent / "fixtures" / "portability"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text()


VENDOR_CARDS = [
    ("iw_phy_iwlwifi_ax210.txt", "iwlwifi", ["2.4 GHz", "5 GHz", "6 GHz"]),
    ("iw_phy_mt7921e.txt", "mt7921e", ["2.4 GHz", "5 GHz"]),
    ("iw_phy_rtw89.txt", "rtw89", ["2.4 GHz", "5 GHz"]),
    ("iw_phy_ath11k.txt", "ath11k", ["2.4 GHz", "5 GHz", "6 GHz"]),
]


@pytest.mark.parametrize("fixture_name,driver,bands", VENDOR_CARDS)
def test_every_vendor_card_reports_bands_and_ap(fixture_name, driver, bands):
    caps = netcaps.parse_iw_list(fixture(fixture_name))
    assert caps["ap_mode"] is True
    assert list(caps["bands"]) == bands


def test_six_ghz_is_band_four_not_five():
    for fixture_name, _driver, _bands in VENDOR_CARDS:
        caps = netcaps.parse_iw_list(fixture(fixture_name))
        has_six = "6 GHz" in caps["bands"]
        if fixture_name == "iw_phy_iwlwifi_ax210.txt":
            assert has_six and caps["supports_6ghz"] is True
            channels = caps["bands"]["6 GHz"]["channels"]
            assert 1 in channels and 233 in channels
        if fixture_name == "iw_phy_mt7921e.txt":
            assert not has_six


def test_card_without_ap_mode_is_reported_as_such():
    caps = netcaps.parse_iw_list(fixture("iw_phy_managed_only.txt"))
    assert caps["ap_mode"] is False
    assert caps["concurrent_ap_sta"] is False
    assert caps["concurrent_bands"] == 0


def test_dfs_channels_are_flagged_per_frequency():
    caps = wifi_caps.parse_iw_list(fixture("iw_phy_iwlwifi_ax210.txt"))
    five = caps["bands"][wifi_caps.Band.BAND_5GHZ]
    dfs = [freq.channel for freq in five.frequencies if freq.dfs]
    assert 52 in dfs and 100 in dfs and 144 in dfs
    assert 36 not in dfs


@pytest.mark.parametrize("fixture_name,country", [
    ("iw_reg_US.txt", "US"),
    ("iw_reg_DE.txt", "DE"),
    ("iw_reg_JP.txt", "JP"),
])
def test_regulatory_domains_parse(fixture_name, country):
    reg = netcaps.parse_reg(fixture(fixture_name))
    assert reg["country"] == country
    assert reg["ranges"]
    dfs = wifi_caps.parse_iw_reg_get(fixture(fixture_name))
    assert dfs.country_code == country
    assert any(wifi_caps.RegFlag.DFS in item.flags for item in dfs.ranges)


def test_world_regulatory_domain_is_parsed_by_wifi_caps():
    reg = wifi_caps.parse_iw_reg_get(fixture("iw_reg_00.txt"))
    assert reg.country_code == "00"


@pytest.mark.xfail(
    strict=True,
    reason="portability: netcaps.parse_reg matches [A-Z]{2} only, so country 00 (world) is parsed as no domain at all",
)
def test_world_regulatory_domain_is_parsed_by_netcaps():
    assert netcaps.parse_reg(fixture("iw_reg_00.txt"))["country"] == "00"


@pytest.mark.xfail(
    strict=True,
    reason="portability: an HE-only 6 GHz card (ath11k) is reported with 20/40 MHz widths only, although HE Iftypes imply at least 80 MHz",
)
def test_he_only_six_ghz_card_offers_eighty_mhz():
    caps = netcaps.parse_iw_list(fixture("iw_phy_ath11k.txt"))
    assert 80 in caps["bands"]["6 GHz"]["widths"]


@pytest.mark.xfail(
    strict=True,
    reason="portability: netcaps executes the literal /usr/sbin/iw even though it resolved iw through PATH",
)
def test_regulatory_probe_uses_the_resolved_iw_path():
    calls = []

    def runner(argv, timeout=5):
        calls.append(list(argv))
        return 0, "", ""

    detector = netcaps.Detector(runner=runner, which=lambda name: True)
    detector.wifi_caps(
        [{"interface": "wlp0s20f3", "kind": "wifi", "state": "connected"}],
        {"iw": True},
        [],
    )
    reg_calls = [argv for argv in calls if "reg" in argv]
    assert reg_calls
    assert reg_calls[0][0] == "iw"
