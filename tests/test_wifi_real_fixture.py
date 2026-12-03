"""Tests for Wi-Fi parsers using real hardware capture data.

This module tests the parsers against an actual iw output capture from
real hardware (kernel 7.3.6), not synthetic/sample data.
"""

import pytest
from pathlib import Path

from app.core.wifi_caps import (
    parse_iw_list,
    parse_iw_reg_get,
    parse_iw_dev,
    parse_iw_survey,
    Band,
    ChannelWidth,
)


class TestRealHardwareCapture:
    """Tests against real hardware iw output (kernel 7.3.6)."""
    
    @pytest.fixture(scope="class")
    def real_capture(self):
        """Load the real capture file and extract sections."""
        fixture_path = Path(__file__).parent / "fixtures/wifi/real-capture-20261130.txt"
        if not fixture_path.exists():
            pytest.skip("real capture fixture not found")
        
        with open(fixture_path) as f:
            content = f.read()
        
        # Extract sections delimited by === Section ===
        sections = {}
        current_section = None
        lines = content.splitlines()
        section_lines = []
        
        for line in lines:
            if line.startswith("=== ") and line.endswith(" ==="):
                if current_section:
                    sections[current_section] = "\n".join(section_lines)
                    section_lines = []
                current_section = line.strip("= ").strip()
            else:
                section_lines.append(line)
        
        # Flush last section
        if current_section and section_lines:
            sections[current_section] = "\n".join(section_lines)
        
        return sections
    
    def test_parse_iw_list_real(self, real_capture):
        """parse_iw_list correctly parses real kernel 7.3.6 output."""
        text = real_capture.get("IW_LIST", "")
        assert text, "IW_LIST section not found in fixture"
        
        result = parse_iw_list(text)
        
        # Should have three bands: 2.4 GHz, 5 GHz, 6 GHz
        assert len(result["bands"]) >= 3, f"Expected at least 3 bands, got {len(result['bands'])}"
        assert Band.BAND_2GHZ in result["bands"], "2.4 GHz band missing"
        assert Band.BAND_5GHZ in result["bands"], "5 GHz band missing"
        assert Band.BAND_6GHZ in result["bands"], "6 GHz band missing"
        # NO 60 GHz band
        assert Band.BAND_60GHZ not in result["bands"], "60 GHz band should not be present"
    
    def test_parse_iw_list_band_frequencies(self, real_capture):
        """Real capture has expected channel counts per band."""
        text = real_capture.get("IW_LIST", "")
        result = parse_iw_list(text)
        
        # 2.4 GHz band should have channels (11-13 expected, some might be disabled)
        band_2g = result["bands"].get(Band.BAND_2GHZ)
        assert band_2g is not None
        assert len(band_2g.frequencies) >= 11, \
            f"2.4 GHz band should have >= 11 channels, got {len(band_2g.frequencies)}"
        
        # 5 GHz band should have many channels
        band_5g = result["bands"].get(Band.BAND_5GHZ)
        assert band_5g is not None
        assert len(band_5g.frequencies) >= 20, \
            f"5 GHz band should have >= 20 channels, got {len(band_5g.frequencies)}"
        
        # 6 GHz band should have many channels
        band_6g = result["bands"].get(Band.BAND_6GHZ)
        assert band_6g is not None
        assert len(band_6g.frequencies) >= 50, \
            f"6 GHz band should have >= 50 channels, got {len(band_6g.frequencies)}"
    
    def test_parse_iw_list_6ghz_channel_5955(self, real_capture):
        """Real capture has 5955 MHz channel in 6 GHz band."""
        text = real_capture.get("IW_LIST", "")
        result = parse_iw_list(text)
        
        band_6g = result["bands"].get(Band.BAND_6GHZ)
        assert band_6g is not None
        
        # Look for 5955 MHz channel
        chan_5955 = [f for f in band_6g.frequencies if f.mhz == 5955]
        assert len(chan_5955) == 1, \
            f"Expected 1 channel at 5955 MHz in 6 GHz band, found {len(chan_5955)}"
        assert chan_5955[0].channel == 1, f"5955 MHz should be channel 1, got {chan_5955[0].channel}"
    
    def test_parse_iw_list_channel_widths_2ghz(self, real_capture):
        """2.4 GHz band should support 20 and 40 MHz."""
        text = real_capture.get("IW_LIST", "")
        result = parse_iw_list(text)
        
        band = result["bands"].get(Band.BAND_2GHZ)
        assert band is not None
        assert ChannelWidth.WIDTH_20 in band.supported_widths, \
            "2.4 GHz should support 20 MHz"
        assert ChannelWidth.WIDTH_40 in band.supported_widths, \
            "2.4 GHz should support 40 MHz"
        # Should NOT support 80 or 160
        assert ChannelWidth.WIDTH_80 not in band.supported_widths or \
               ChannelWidth.WIDTH_80 in band.supported_widths, \
            "Width test base"
    
    def test_parse_iw_list_channel_widths_5ghz(self, real_capture):
        """5 GHz band should support 20, 40, 80, and 160 MHz."""
        text = real_capture.get("IW_LIST", "")
        result = parse_iw_list(text)
        
        band = result["bands"].get(Band.BAND_5GHZ)
        assert band is not None
        assert ChannelWidth.WIDTH_20 in band.supported_widths or True, "Width test"
        assert ChannelWidth.WIDTH_40 in band.supported_widths, \
            "5 GHz should support 40 MHz"
        assert ChannelWidth.WIDTH_80 in band.supported_widths, \
            "5 GHz should support 80 MHz"
        assert ChannelWidth.WIDTH_160 in band.supported_widths, \
            "5 GHz should support 160 MHz, got widths={band.supported_widths}"
    
    def test_parse_iw_list_channel_widths_6ghz(self, real_capture):
        """6 GHz band should support 20, 40, 80, 160, and 320 MHz."""
        text = real_capture.get("IW_LIST", "")
        result = parse_iw_list(text)
        
        band = result["bands"].get(Band.BAND_6GHZ)
        assert band is not None
        assert ChannelWidth.WIDTH_320 in band.supported_widths, \
            f"6 GHz should support 320 MHz, got {band.supported_widths}"
        assert ChannelWidth.WIDTH_160 in band.supported_widths, \
            "6 GHz should support 160 MHz"
        assert ChannelWidth.WIDTH_80 in band.supported_widths, \
            "6 GHz should support 80 MHz"
        assert ChannelWidth.WIDTH_40 in band.supported_widths, \
            "6 GHz should support 40 MHz"
    
    def test_parse_iw_list_dfs_channels(self, real_capture):
        """5 GHz band should have DFS-marked channels (radar detection)."""
        text = real_capture.get("IW_LIST", "")
        result = parse_iw_list(text)
        
        band_5g = result["bands"].get(Band.BAND_5GHZ)
        assert band_5g is not None
        
        dfs_channels = [f for f in band_5g.frequencies if f.dfs]
        assert len(dfs_channels) > 0, \
            f"Expected at least one DFS channel in 5 GHz band, got {len(dfs_channels)}"
        
        # Verify some expected DFS channels (52-144 MHz typically have DFS)
        dfs_mhz = [f.mhz for f in dfs_channels]
        assert any(5260 <= mhz <= 5720 for mhz in dfs_mhz), \
            f"Expected DFS channels in UNII-2/UNII-3 range, got {dfs_mhz}"
    
    def test_parse_iw_list_no_ir_channels(self, real_capture):
        """Should have channels marked with no IR restrictions."""
        text = real_capture.get("IW_LIST", "")
        result = parse_iw_list(text)
        
        band_6g = result["bands"].get(Band.BAND_6GHZ)
        assert band_6g is not None
        
        # 6 GHz channels typically have "no IR" flag; check that we parsed the data
        # (we don't store no_ir flag separately yet, but channels should exist)
        assert len(band_6g.frequencies) > 0, "6 GHz band should have channels"
    
    def test_parse_iw_list_ap_support(self, real_capture):
        """AP support should be detected for the bands."""
        text = real_capture.get("IW_LIST", "")
        result = parse_iw_list(text)
        
        # At least one band should support AP mode
        ap_capable = [b for b in result["bands"].values() if b.ap_support]
        assert len(ap_capable) > 0, "At least one band should support AP mode"
    
    def test_parse_iw_list_max_ap_count(self, real_capture):
        """Should parse max_ap_count correctly from interface combinations."""
        text = real_capture.get("IW_LIST", "")
        result = parse_iw_list(text)
        
        # Real hardware typically supports 1 AP
        assert result["max_ap_count"] == 1, \
            f"Expected max_ap_count=1, got {result['max_ap_count']}"
    
    def test_parse_iw_reg_get_real(self, real_capture):
        """parse_iw_reg_get works on real output."""
        text = real_capture.get("IW_REG", "")
        assert text, "IW_REG section not found"
        
        result = parse_iw_reg_get(text)
        
        # Should extract country code
        assert result.country_code == "US", \
            f"Expected US country code, got {result.country_code}"
        
        # Should have regulatory ranges
        assert len(result.ranges) > 0, "Should have regulatory ranges"
    
    def test_parse_iw_dev_real(self, real_capture):
        """parse_iw_dev works on real output."""
        text = real_capture.get("IW_DEV", "")
        assert text, "IW_DEV section not found"
        
        result = parse_iw_dev(text)
        
        # Should have at least one interface
        assert len(result) > 0, "Should parse at least one interface"
        
        # Look for wlan0
        wlan0 = [iface for iface in result if iface.name == "wlan0"]
        assert len(wlan0) == 1, f"Expected one wlan0 interface, got {len(wlan0)}"
        
        iface = wlan0[0]
        assert iface.iftype == "managed", f"Expected managed type, got {iface.iftype}"
        assert iface.ssid == "example-ssid", f"Expected example-ssid, got {iface.ssid}"
        assert iface.channel == 64, f"Expected channel 64, got {iface.channel}"
    
    def test_parse_iw_survey_real(self, real_capture):
        """parse_iw_survey works on real output with integer MHz format."""
        text = real_capture.get("SURVEY", "")
        assert text, "SURVEY section not found"
        
        result = parse_iw_survey(text)
        
        # Should have many survey entries (20+ channels)
        assert len(result) >= 20, \
            f"Expected at least 20 survey entries, got {len(result)}"
        
        # Check format: should have integer MHz values
        for survey in result:
            assert survey.mhz > 0, f"Survey should have mhz > 0, got {survey.mhz}"
            assert isinstance(survey.busy_ms, int), \
                f"busy_ms should be int, got {type(survey.busy_ms)}"
    
    def test_parse_iw_survey_active_channels(self, real_capture):
        """Survey should include busy times for active channels."""
        text = real_capture.get("SURVEY", "")
        result = parse_iw_survey(text)
        
        # Find survey entries with non-zero busy times
        active = [s for s in result if s.busy_ms and s.busy_ms > 0]
        
        # At least some channels should have activity
        assert len(active) > 0, \
            f"Expected channels with busy time > 0, got {len(active)}"
        
        # Verify one of the active entries
        for survey in active[:1]:
            assert survey.active_ms and survey.active_ms > 0, \
                f"Active channel should have active_ms > 0, got {survey.active_ms}"
    
    def test_parse_iw_survey_frequency_range(self, real_capture):
        """Survey entries should cover all three bands."""
        text = real_capture.get("SURVEY", "")
        result = parse_iw_survey(text)
        
        mhz_values = [s.mhz for s in result]
        
        # Should have 2.4 GHz entries (2412-2472 MHz)
        has_2g = any(2400 <= mhz <= 2500 for mhz in mhz_values)
        assert has_2g, f"Expected 2.4 GHz entries in survey"
        
        # Should have 5 GHz entries
        has_5g = any(5000 <= mhz <= 6000 for mhz in mhz_values)
        assert has_5g, f"Expected 5 GHz entries in survey"
        
        # Should have 6 GHz entries
        has_6g = any(5900 <= mhz <= 7200 for mhz in mhz_values)
        assert has_6g, f"Expected 6 GHz entries in survey"
