"""Detection and planning against mocked hardware, including the awkward machines."""

import pytest

from app.core import clientpath, netcaps


IW_LIST_24_ONLY = """
\tSupported interface modes:
\t\t * managed
\t\t * AP
\tBand 1:
\t\tFrequencies:
\t\t\t* 2412.0 MHz [1] (20.0 dBm)
\t\t\t* 2437.0 MHz [6] (20.0 dBm)
\t\t\t* 2462.0 MHz [11] (20.0 dBm)
\tvalid interface combinations:
\t\t * #{ managed } <= 1, #{ AP } <= 1, total <= 2, #channels <= 1
"""

IW_LIST_NO_AP = """
\tSupported interface modes:
\t\t * managed
\t\t * monitor
\tBand 2:
\t\tFrequencies:
\t\t\t* 5180.0 MHz [36] (23.0 dBm)
"""

IW_LIST_6E = """
\tSupported interface modes:
\t\t * managed
\t\t * AP
\tBand 1:
\t\tFrequencies:
\t\t\t* 2412.0 MHz [1] (20.0 dBm)
\tBand 2:
\t\tVHT Capabilities (0x339071f6):
\t\t\tEHT-MCS Map (BW = 160) (0x222222):
\t\tFrequencies:
\t\t\t* 5180.0 MHz [36] (23.0 dBm)
\t\t\t* 5320.0 MHz [64] (24.0 dBm)
\tBand 4:
\t\tEHT-MCS Map (BW = 320) (0x222222):
\t\tFrequencies:
\t\t\t* 5955.0 MHz [1] (23.0 dBm)
\t\t\t* 6115.0 MHz [37] (23.0 dBm)
\tvalid interface combinations:
\t\t * #{ managed } <= 1, #{ AP } <= 1, total <= 2, #channels <= 2
"""

IW_LIST_ONE_CHANNEL = """
\tSupported interface modes:
\t\t * managed
\t\t * AP
\tBand 2:
\t\tVHT Capabilities (0x339071f6):
\t\tFrequencies:
\t\t\t* 5180.0 MHz [36] (23.0 dBm)
\t\t\t* 5320.0 MHz [64] (24.0 dBm)
\tvalid interface combinations:
\t\t * #{ managed } <= 1, #{ AP } <= 1, total <= 2, #channels <= 1
"""


def test_channel_and_band_maths():
    assert netcaps.channel_for_freq(2412) == 1
    assert netcaps.channel_for_freq(2484) == 14
    assert netcaps.channel_for_freq(5320) == 64
    assert netcaps.channel_for_freq(5955) == 1
    assert netcaps.channel_for_freq(9999) is None
    assert netcaps.band_for_channel(64) == "5 GHz"
    assert netcaps.band_for_channel(6) == "2.4 GHz"


def test_two_point_four_only_card():
    parsed = netcaps.parse_iw_list(IW_LIST_24_ONLY)
    assert list(parsed["bands"]) == ["2.4 GHz"]
    assert parsed["bands"]["2.4 GHz"]["channels"] == [1, 6, 11]
    assert parsed["bands"]["2.4 GHz"]["widths"] == [20, 40]
    assert parsed["ap_mode"] is True
    assert parsed["concurrent_ap_sta"] is True
    assert parsed["supports_6ghz"] is False


def test_card_without_ap_mode():
    parsed = netcaps.parse_iw_list(IW_LIST_NO_AP)
    assert parsed["ap_mode"] is False
    assert parsed["concurrent_ap_sta"] is False
    assert parsed["concurrent_bands"] == 0


def test_six_ghz_and_two_channels():
    parsed = netcaps.parse_iw_list(IW_LIST_6E)
    assert "6 GHz" in parsed["bands"]
    assert parsed["concurrent_bands"] == 2
    assert 320 in parsed["bands"]["6 GHz"]["widths"]
    assert 160 in parsed["bands"]["5 GHz"]["widths"]


def test_old_kernel_frequency_format():
    """2412 MHz without a decimal point must still parse."""
    text = IW_LIST_24_ONLY.replace("2412.0 MHz", "2412 MHz")
    assert netcaps.parse_iw_list(text)["bands"]["2.4 GHz"]["channels"] == [1, 6, 11]


class FakeDetector(netcaps.Detector):
    def __init__(self, iw_text, devices, addresses="", reg="country US: DFS-FCC\n"):
        super().__init__(runner=self._runner, which=lambda name: name in ("iw", "nmcli"))
        self._iw = iw_text
        self._devices = devices
        self._addresses = addresses
        self._reg = reg

    def _runner(self, argv, timeout=5):
        joined = " ".join(argv)
        if "iw list" in joined:
            return 0, self._iw, ""
        if "reg get" in joined:
            return 0, self._reg, ""
        if "nmcli" in joined and "device" in joined:
            return 0, self._devices, ""
        if "ip -o -4 addr" in joined:
            return 0, self._addresses, ""
        if "ip -o link" in joined:
            return 0, "", ""
        return 0, "", ""


def test_detection_without_ethernet():
    devices = "wlan0:wifi:connected:Home\nlo:loopback:connected:lo"
    caps = FakeDetector(IW_LIST_ONE_CHANNEL, devices).detect().to_dict()
    kinds = [row["kind"] for row in caps["adapters"]]
    assert kinds == ["wifi", "loopback"]
    assert caps["wifi"]["interface"] == "wlan0"


def test_detection_with_multiple_adapters():
    devices = ("wlan0:wifi:connected:Home\nenp1s0:ethernet:connected:Wired\n"
               "enp2s0:ethernet:disconnected:\nenp0s20f0u3c5i2:ethernet:connected:usb")
    caps = FakeDetector(IW_LIST_ONE_CHANNEL, devices).detect().to_dict()
    ethernet = [row["interface"] for row in caps["adapters"] if row["kind"] == "ethernet"]
    assert ethernet == ["enp1s0", "enp2s0", "enp0s20f0u3c5i2"]
    assert caps["wifi"]["interface"] == "wlan0"


def test_missing_tools_never_raise():
    detector = netcaps.Detector(runner=lambda argv, timeout=5: (1, "", "missing"),
                                which=lambda name: False)
    caps = detector.detect().to_dict()
    assert caps["adapters"] == []
    assert caps["wifi"]["ap_mode"] is False
    assert any("NetworkManager is missing" in note for note in caps["notes"])


CAPS_ONE_CHANNEL = netcaps.parse_iw_list(IW_LIST_ONE_CHANNEL)
CAPS_ONE_CHANNEL.update({"wifi_client": True, "country": "US"})
CAPS_6E = netcaps.parse_iw_list(IW_LIST_6E)
CAPS_6E.update({"wifi_client": True, "country": "US"})
CAPS_NO_AP = netcaps.parse_iw_list(IW_LIST_NO_AP)
CAPS_NO_AP.update({"wifi_client": True, "country": "US"})



# ---- path selection -------------------------------------------------------

USB = {"interface": "usb0", "kind": "usb", "state": "connected", "address": "10.1.1.1/24"}
ETH = {"interface": "enp1s0", "kind": "ethernet", "state": "connected", "address": "10.0.0.5/24",
       "has_route": True}
WIFI = {"interface": "wlan0", "kind": "wifi", "state": "connected", "address": "10.0.0.9/24",
        "has_route": True}


def test_cable_beats_wired_beats_wifi():
    assert clientpath.choose([WIFI, ETH, USB])["interface"] == "usb0"
    assert clientpath.choose([WIFI, ETH])["interface"] == "enp1s0"
    assert clientpath.choose([WIFI])["interface"] == "wlan0"


def test_sticks_to_the_current_path_until_the_better_one_settles():
    first = clientpath.choose([WIFI, ETH], previous="wlan0", streak=0, threshold=2)
    assert first["interface"] == "wlan0"
    assert first["switched"] is False
    second = clientpath.choose([WIFI, ETH], previous="wlan0", streak=first["streak"], threshold=2)
    assert second["interface"] == "enp1s0"
    assert second["switched"] is True


def test_falls_back_immediately_when_unplugged():
    decision = clientpath.choose([WIFI], previous="usb0", streak=0)
    assert decision["interface"] == "wlan0"
    assert decision["switched"] is True
    assert "disappeared" in decision["reason"]


def test_no_links_reports_nothing_rather_than_guessing():
    decision = clientpath.choose([], previous="usb0")
    assert decision["interface"] == ""
    assert "No interface" in decision["reason"]


def test_unreachable_link_is_ignored():
    broken = dict(USB, reachable=False)
    assert clientpath.choose([broken, WIFI])["interface"] == "wlan0"


def test_internet_prefers_wired():
    source = clientpath.internet_source([WIFI, ETH])
    assert source["kind"] == "ethernet"
    assert clientpath.internet_source([WIFI])["kind"] == "wifi"
    assert clientpath.internet_source([])["kind"] == ""


def test_standby_wifi_counts_as_healthy():
    """An idle link is up, just not carrying traffic yet — it must stay selectable."""
    standby = dict(WIFI, state="idle")
    assert clientpath.is_healthy(standby) is True
    assert clientpath.choose([USB, standby], previous="", preferred="wifi")["interface"] == "wlan0"
    assert clientpath.choose([USB, standby], previous="", preferred="auto")["interface"] == "usb0"


def test_preference_only_applies_while_that_link_is_up():
    assert clientpath.choose([USB], previous="", preferred="wifi")["interface"] == "usb0"
    assert clientpath.choose([USB, WIFI], previous="", preferred="ethernet")["interface"] == "usb0"
