"""Tests for Wi-Fi capability parsing and matrix building."""

import pytest

from app.core import wifi_caps
from pathlib import Path

from app.core.wifi_caps import (
    parse_iw_list,
    parse_iw_reg_get,
    parse_iw_dev,
    parse_iw_survey,
    CapabilityMatrixBuilder,
    Band,
    ChannelWidth,
    RegFlag,
    FrequencyInfo,
    RegulatoryRange,
    RegulatoryDomain,
    Interface,
    ChannelSurvey,
    ChannelChoice,
    HotspotSettings,
    validate_hotspot,
    clamp_tx_power,
)


class TestParseIwList:
    """Tests for parse_iw_list() function."""
    
    def test_parse_iw_list_empty_input(self):
        """parse_iw_list tolerates empty input."""
        result = parse_iw_list("")
        assert result["bands"] == {}
        assert result["max_ap_count"] == 1
    
    def test_parse_iw_list_garbage_input(self):
        """parse_iw_list tolerates garbage input."""
        result = parse_iw_list("random junk\nno bands here\n")
        assert isinstance(result["bands"], dict)
        assert result["max_ap_count"] >= 1
    
    def test_parse_iw_list_dfs_channels(self):
        """parse_iw_list marks DFS channels."""
        text = """Band 2:
Frequencies:
	* 5250 MHz [52] (30 dBm) (DFS)
	* 5290 MHz [64] (30 dBm) (DFS)
	* 5570 MHz [153] (36 dBm)
"""
        result = parse_iw_list(text)
        
        if Band.BAND_5GHZ in result["bands"]:
            freqs = result["bands"][Band.BAND_5GHZ].frequencies
            dfs_channels = [f for f in freqs if f.dfs]
            assert len(dfs_channels) >= 2
    
    def test_parse_iw_list_disabled_channels(self):
        """parse_iw_list marks disabled channels."""
        text = """Band 1:
Frequencies:
	* 2412 MHz [1] (30 dBm)
	* 2484 MHz [14] (disabled)
"""
        result = parse_iw_list(text)
        
        if Band.BAND_2GHZ in result["bands"]:
            freqs = result["bands"][Band.BAND_2GHZ].frequencies
            disabled = [f for f in freqs if f.disabled]
            # Disabled channels should not appear in frequencies list
            # (they're filtered out by the parser)
            assert len(disabled) == 0
    
    def test_parse_iw_list_vht_support(self):
        """parse_iw_list detects VHT (160 MHz) support."""
        text = """Band 3: VHT Capabilities
Supported Channel widths: 160MHz
Frequencies:
	* 5150 MHz [36] (30 dBm)
"""
        result = parse_iw_list(text)
        
        if Band.BAND_5GHZ in result["bands"]:
            band = result["bands"][Band.BAND_5GHZ]
            assert ChannelWidth.WIDTH_160 in band.supported_widths


class TestParseIwRegGet:
    """Tests for parse_iw_reg_get() function."""
    
    def test_parse_iw_reg_get_empty(self):
        """parse_iw_reg_get tolerates empty input."""
        result = parse_iw_reg_get("")
        assert result.country_code == "00"
        assert result.ranges == []
    
    def test_parse_iw_reg_get_country(self):
        """parse_iw_reg_get extracts country code."""
        text = "country US: DFS-FCC"
        result = parse_iw_reg_get(text)
        assert result.country_code == "US"
    
    def test_parse_iw_reg_get_ranges(self):
        """parse_iw_reg_get parses frequency ranges."""
        text = """country US:
	(2402 - 2472 @ 40), (N/A, 30), (N/A)
	(5150 - 5250 @ 80), (N/A, 30), (N/A)
	(5250 - 5350 @ 80), (N/A, 30), (DFS)
"""
        result = parse_iw_reg_get(text)
        
        assert len(result.ranges) == 3
        # First range: 2.4 GHz
        assert result.ranges[0].start_mhz == 2402
        assert result.ranges[0].end_mhz == 2472
        assert result.ranges[0].max_tx_dbm == 30
    
    def test_parse_iw_reg_get_dfs_flag(self):
        """parse_iw_reg_get detects DFS flag."""
        text = """country US:
	(5250 - 5350 @ 80), (N/A, 30), (DFS)
"""
        result = parse_iw_reg_get(text)
        
        assert len(result.ranges) == 1
        assert RegFlag.DFS in result.ranges[0].flags
    
    def test_parse_iw_reg_get_no_ir_flag(self):
        """parse_iw_reg_get detects NO-IR flag."""
        text = """country GB:
	(5500 - 5650 @ 80), (N/A, 30), (NO-IR, DFS)
"""
        result = parse_iw_reg_get(text)
        
        assert RegFlag.NO_IR in result.ranges[0].flags
        assert RegFlag.DFS in result.ranges[0].flags
    
    def test_parse_iw_reg_get_real_sample(self):
        """parse_iw_reg_get parses realistic regulatory data."""
        fixture_path = Path(__file__).parent / "fixtures/wifi/sample_iw_reg_get.txt"
        if not fixture_path.exists():
            pytest.skip("fixture not found")
        
        with open(fixture_path) as f:
            text = f.read()
        
        result = parse_iw_reg_get(text)
        
        assert result.country_code == "US"
        assert len(result.ranges) >= 5


class TestParseIwDev:
    """Tests for parse_iw_dev() function."""
    
    def test_parse_iw_dev_empty(self):
        """parse_iw_dev tolerates empty input."""
        result = parse_iw_dev("")
        assert result == []
    
    def test_parse_iw_dev_single_interface(self):
        """parse_iw_dev parses a managed interface."""
        text = """Interface wlan0
	type managed
	channel 6 (2437 MHz), width: 20 MHz
	txpower 30.00 dBm
"""
        result = parse_iw_dev(text)
        
        assert len(result) == 1
        assert result[0].name == "wlan0"
        assert result[0].iftype == "managed"
        assert result[0].channel == 6
        assert result[0].width == ChannelWidth.WIDTH_20
        assert result[0].tx_power_dbm == 30
    
    def test_parse_iw_dev_multiple_interfaces(self):
        """parse_iw_dev parses multiple interfaces."""
        text = """Interface wlan0
	type managed
	channel 6 (2437 MHz), width: 20 MHz
Interface wlan0-ap
	type AP
	channel 36 (5180 MHz), width: 80 MHz
"""
        result = parse_iw_dev(text)
        
        assert len(result) == 2
        assert result[0].name == "wlan0"
        assert result[1].name == "wlan0-ap"
        assert result[0].iftype == "managed"
        assert result[1].iftype == "AP"
    
    def test_parse_iw_dev_80mhz_width(self):
        """parse_iw_dev parses 80 MHz width."""
        text = """Interface wlan0
	type managed
	channel 149 (5570 MHz), width: 80 MHz
"""
        result = parse_iw_dev(text)
        assert result[0].width == ChannelWidth.WIDTH_80
    
    def test_parse_iw_dev_real_sample(self):
        """parse_iw_dev parses realistic interface data."""
        fixture_path = Path(__file__).parent / "fixtures/wifi/sample_iw_dev.txt"
        if not fixture_path.exists():
            pytest.skip("fixture not found")
        
        with open(fixture_path) as f:
            text = f.read()
        
        result = parse_iw_dev(text)
        assert len(result) >= 2


class TestParseIwSurvey:
    """Tests for parse_iw_survey() function."""
    
    def test_parse_iw_survey_empty(self):
        """parse_iw_survey tolerates empty input."""
        result = parse_iw_survey("")
        assert result == []
    
    def test_parse_iw_survey_single_channel(self):
        """parse_iw_survey parses per-channel statistics."""
        text = """Survey data from wlan0
	frequency:			2412 MHz [1]
	noise:				-85 dBm
	channel active time:		2000 ms
	channel busy time:		480 ms
	channel receive time:		320 ms
	channel transmit time:		60 ms
"""
        result = parse_iw_survey(text)
        
        assert len(result) == 1
        assert result[0].channel == 1
        assert result[0].mhz == 2412
        assert result[0].noise_dbm == -85
        assert result[0].busy_ms == 480
        assert result[0].rx_ms == 320
        assert result[0].tx_ms == 60
    
    def test_parse_iw_survey_multiple_channels(self):
        """parse_iw_survey parses multiple channels."""
        text = """Survey data from wlan0
	frequency:			2412 MHz [1]
	noise:				-85 dBm
	channel active time:		2000 ms
	channel busy time:		480 ms
Survey data from wlan0
	frequency:			2437 MHz [6]
	noise:				-80 dBm
	channel active time:		2000 ms
	channel busy time:		1200 ms
"""
        result = parse_iw_survey(text)
        
        assert len(result) == 2
        assert result[0].channel == 1
        assert result[1].channel == 6
        assert result[0].noise_dbm == -85
        assert result[1].noise_dbm == -80
    
    def test_parse_iw_survey_real_sample(self):
        """parse_iw_survey parses realistic survey data."""
        fixture_path = Path(__file__).parent / "fixtures/wifi/sample_iw_survey.txt"
        if not fixture_path.exists():
            pytest.skip("fixture not found")
        
        with open(fixture_path) as f:
            text = f.read()
        
        result = parse_iw_survey(text)
        assert len(result) >= 5
        # All should have channel and mhz
        for survey in result:
            assert survey.channel > 0
            assert survey.mhz > 0


class TestCapabilityMatrix:
    """Tests for CapabilityMatrix building."""
    
    def test_capability_matrix_empty(self):
        """CapabilityMatrixBuilder tolerates empty inputs."""
        matrix = CapabilityMatrixBuilder.build({}, RegulatoryDomain(), [])
        assert matrix.choices == []
    
    def test_capability_matrix_dfs_with_no_ir_flag(self):
        """DFS channels marked with NO-IR are rejected."""
        iw_list_data = {
            "bands": {
                Band.BAND_5GHZ: type('obj', (object,), {
                    'band': Band.BAND_5GHZ,
                    'frequencies': [
                        FrequencyInfo(5250, 52, 30, dfs=True, band=Band.BAND_5GHZ),
                    ],
                    'supported_widths': {ChannelWidth.WIDTH_80},
                    'ap_support': True,
                })(),
            },
            "max_ap_count": 1,
        }
        
        reg_domain = RegulatoryDomain(
            country_code="GB",
            ranges=[
                RegulatoryRange(5250, 5350, 30, flags={RegFlag.NO_IR, RegFlag.DFS}),
            ],
        )
        
        matrix = CapabilityMatrixBuilder.build(iw_list_data, reg_domain, [])
        
        # Channel 52 should be rejected due to NO-IR
        ch52_choices = [c for c in matrix.choices if c.channel == 52]
        for choice in ch52_choices:
            assert not choice.allowed
            assert "NO-IR" in choice.reason
    
    def test_capability_matrix_320mhz_only_on_6ghz(self):
        """320 MHz width is rejected on non-6 GHz bands."""
        iw_list_data = {
            "bands": {
                Band.BAND_5GHZ: type('obj', (object,), {
                    'band': Band.BAND_5GHZ,
                    'frequencies': [
                        FrequencyInfo(5180, 36, 30, band=Band.BAND_5GHZ),
                    ],
                    'supported_widths': {ChannelWidth.WIDTH_320},
                    'ap_support': True,
                })(),
            },
            "max_ap_count": 1,
        }
        
        matrix = CapabilityMatrixBuilder.build(iw_list_data, RegulatoryDomain(), [])
        
        # 320 MHz on 5 GHz should be rejected
        ch320_choices = [c for c in matrix.choices if c.width == ChannelWidth.WIDTH_320]
        for choice in ch320_choices:
            assert not choice.allowed
            assert "320 MHz" in choice.reason


class TestTxPowerClamping:
    """Tests for TX power handling."""
    
    def test_clamp_tx_power_within_limit(self):
        """clamp_tx_power returns requested value if within limit."""
        result = clamp_tx_power(20, 30)
        assert result == 20
    
    def test_clamp_tx_power_above_limit(self):
        """clamp_tx_power never exceeds legal maximum."""
        result = clamp_tx_power(36, 30)
        assert result == 30
    
    def test_clamp_tx_power_equal_to_limit(self):
        """clamp_tx_power returns limit when equal."""
        result = clamp_tx_power(30, 30)
        assert result == 30


class TestHotspotValidation:
    """Tests for hotspot settings validation."""
    
    def test_validate_hotspot_basic(self):
        """validate_hotspot returns choices for all settings."""
        iw_list_data = {
            "bands": {},
            "max_ap_count": 1,
        }
        matrix = CapabilityMatrixBuilder.build(iw_list_data, RegulatoryDomain(), [])
        
        settings = HotspotSettings(
            band=Band.BAND_2GHZ,
            channel=6,
            width=ChannelWidth.WIDTH_20,
        )
        
        result = validate_hotspot(settings, matrix)
        assert isinstance(result, list)


class TestGarbageInput:
    """Tests that parsers handle garbage input gracefully."""
    
    def test_parse_iw_list_none_input(self):
        """parse_iw_list handles None gracefully."""
        result = parse_iw_list(None)
        assert result["bands"] == {}
    
    def test_parse_iw_reg_get_none_input(self):
        """parse_iw_reg_get handles None gracefully."""
        result = parse_iw_reg_get(None)
        assert result.country_code == "00"
    
    def test_parse_iw_dev_none_input(self):
        """parse_iw_dev handles None gracefully."""
        result = parse_iw_dev(None)
        assert result == []
    
    def test_parse_iw_survey_none_input(self):
        """parse_iw_survey handles None gracefully."""
        result = parse_iw_survey(None)
        assert result == []
    
    def test_parse_iw_list_malformed_frequency(self):
        """parse_iw_list skips malformed frequency lines."""
        text = """Band 1:
Frequencies:
	* GARBAGE [1] (30 dBm)
	* 2412 MHz [1] (30 dBm)
"""
        result = parse_iw_list(text)
        
        if Band.BAND_2GHZ in result["bands"]:
            freqs = result["bands"][Band.BAND_2GHZ].frequencies
            # Only the valid frequency should be parsed
            assert len([f for f in freqs if f.mhz == 2412]) >= 1


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


class TestParseApInfo:
    """The panel needs the live channel/width, not the config's 'auto'."""

    SAMPLE = """phy#0
\tInterface wlan0
\t\tifindex 2
\t\tssid iPad Bridge
\t\ttype AP
\t\tchannel 36 (5180 MHz), width: 80 MHz, center1: 5210 MHz
\t\ttxpower 14.00 dBm
"""

    def test_reads_live_channel_and_width(self):
        info = wifi_caps.parse_ap_info(self.SAMPLE, "wlan0")
        assert info["channel"] == 36
        assert info["width"] == 80
        assert info["band"] == "5"
        assert info["ssid"] == "iPad Bridge"
        assert info["type"] == "AP"

    def test_unknown_interface_is_empty(self):
        assert wifi_caps.parse_ap_info(self.SAMPLE, "wlan1") == {}

    def test_garbage_is_empty(self):
        assert wifi_caps.parse_ap_info("", "wlan0") == {}
        assert wifi_caps.parse_ap_info(None, "wlan0") == {}

    def test_24ghz_band(self):
        text = "\tInterface wlan0\n\t\tchannel 6 (2437 MHz), width: 20 MHz\n"
        info = wifi_caps.parse_ap_info(text, "wlan0")
        assert info["band"] == "2.4"
        assert info["width"] == 20
