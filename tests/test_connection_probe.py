"""Unit tests for connection_probe module."""

import pytest
from app.core.connection import ConnectionKind
from app.core.connection_probe import (
    CandidateConnection,
    detect_candidates_from_device_status,
    _parse_ip_addr_output,
    _parse_nmcli_devices,
    _is_usb_interface,
    _detect_usb_ncm,
    _detect_ethernet,
    _detect_wifi,
)


class TestCandidateConnection:
    """Tests for CandidateConnection dataclass."""
    
    def test_create_candidate(self):
        """Create a CandidateConnection."""
        cand = CandidateConnection(
            kind=ConnectionKind.USB_NCM,
            interface="enp0s20f0u1u1",
            address="192.168.42.1",
            score=100,
            reason="USB-C NCM with IPv4",
        )
        
        assert cand.kind == ConnectionKind.USB_NCM
        assert cand.interface == "enp0s20f0u1u1"
        assert cand.address == "192.168.42.1"
        assert cand.score == 100
        assert cand.reason == "USB-C NCM with IPv4"
    
    def test_candidate_defaults(self):
        """Test default values in CandidateConnection."""
        cand = CandidateConnection(
            kind=ConnectionKind.ETHERNET,
            interface="eth0",
        )
        
        assert cand.address is None
        assert cand.score == 0
        assert cand.reason == ""


class TestParseIpAddrOutput:
    """Tests for IP address parsing from 'ip addr' output."""
    
    def test_parse_single_interface_with_ipv4(self):
        """Parse single interface with IPv4."""
        output = """1: lo: <LOOPBACK,UP,LOWER_UP> mtu 65536
    link/loopback 00:00:00:00:00:00 brd 00:00:00:00:00:00
    inet 127.0.0.1/8 scope host lo
"""
        result = _parse_ip_addr_output(output)
        
        assert "lo" in result
        assert result["lo"] == "127.0.0.1"
    
    def test_parse_multiple_interfaces(self):
        """Parse multiple interfaces."""
        output = """1: lo: <LOOPBACK,UP,LOWER_UP> mtu 65536
    inet 127.0.0.1/8 scope host lo
2: eth0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500
    link/ether aa:bb:cc:dd:ee:ff brd ff:ff:ff:ff:ff:ff
    inet 192.168.1.100/24 brd 192.168.1.255 scope global eth0
3: wlan0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500
    inet 10.0.0.50/24 brd 10.0.0.255 scope global wlan0
"""
        result = _parse_ip_addr_output(output)
        
        assert result["lo"] == "127.0.0.1"
        assert result["eth0"] == "192.168.1.100"
        assert result["wlan0"] == "10.0.0.50"
    
    def test_parse_interface_without_ipv4(self):
        """Parse interface without IPv4 address."""
        output = """1: eth0: <BROADCAST,MULTICAST> mtu 1500
    link/ether aa:bb:cc:dd:ee:ff brd ff:ff:ff:ff:ff:ff
"""
        result = _parse_ip_addr_output(output)
        
        assert "eth0" in result
        assert result["eth0"] is None
    
    def test_parse_ignores_ipv6(self):
        """IPv6 addresses are ignored, only IPv4 extracted."""
        output = """1: eth0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500
    inet 192.168.1.100/24 scope global eth0
    inet6 fe80::1/64 scope link
"""
        result = _parse_ip_addr_output(output)
        
        assert result["eth0"] == "192.168.1.100"
    
    def test_parse_empty_output(self):
        """Parse empty output."""
        result = _parse_ip_addr_output("")
        
        assert len(result) == 0
    
    def test_parse_extracts_ip_without_mask(self):
        """Extract IP address without netmask."""
        output = """1: eth0: <UP,LOWER_UP> mtu 1500
    inet 10.0.0.1/24 brd 10.0.0.255 scope global eth0
"""
        result = _parse_ip_addr_output(output)
        
        assert result["eth0"] == "10.0.0.1"


class TestParseNmcliDevices:
    """Tests for nmcli device parsing."""
    
    def test_parse_single_device(self):
        """Parse single device."""
        output = """GENERAL.DEVICE:         eth0
GENERAL.TYPE:           ethernet
GENERAL.HWADDR:         00:11:22:33:44:55
"""
        result = _parse_nmcli_devices(output)
        
        assert "eth0" in result
        assert result["eth0"]["GENERAL.TYPE"] == "ethernet"
        assert result["eth0"]["GENERAL.HWADDR"] == "00:11:22:33:44:55"
    
    def test_parse_multiple_devices(self):
        """Parse multiple devices."""
        output = """GENERAL.DEVICE:         eth0
GENERAL.TYPE:           ethernet

GENERAL.DEVICE:         wlan0
GENERAL.TYPE:           wifi
"""
        result = _parse_nmcli_devices(output)
        
        assert len(result) == 2
        assert "eth0" in result
        assert "wlan0" in result
    
    def test_parse_device_with_ipv4(self):
        """Parse device with IPv4 info."""
        output = """GENERAL.DEVICE:         enp0s20f0u1u1
GENERAL.TYPE:           ethernet
IP4.ADDRESS[1]:         192.168.42.1/24
IP4.GATEWAY:            192.168.42.254
"""
        result = _parse_nmcli_devices(output)
        
        device = result["enp0s20f0u1u1"]
        assert device["IP4.ADDRESS[1]"] == "192.168.42.1/24"
        assert device["IP4.GATEWAY"] == "192.168.42.254"
    
    def test_parse_empty_output(self):
        """Parse empty output."""
        result = _parse_nmcli_devices("")
        
        assert len(result) == 0


class TestIsUsbInterface:
    """Tests for USB interface detection."""
    
    def test_detect_usb_by_name_pattern(self):
        """Detect USB by interface name pattern."""
        props = {"GENERAL.TYPE": "ethernet"}
        
        assert _is_usb_interface("enp0s20f0u1u1", props, "") is True
        assert _is_usb_interface("usb0", props, "") is True
        assert _is_usb_interface("USB0", props, "") is True
    
    def test_detect_non_usb_ethernet(self):
        """Distinguish regular ethernet from USB."""
        props = {"GENERAL.TYPE": "ethernet"}
        
        assert _is_usb_interface("eth0", props, "") is False
        assert _is_usb_interface("en0", props, "") is False
    
    def test_detect_usb_via_sysfs(self):
        """Detect USB via sysfs vendor info."""
        props = {"GENERAL.TYPE": "ethernet"}
        
        assert _is_usb_interface("eth0", props, "usb device info") is True
    
    def test_detect_usb_via_driver(self):
        """Detect USB via driver name."""
        props = {
            "GENERAL.TYPE": "ethernet",
            "GENERAL.DRIVER": "cdc_ncm"
        }
        
        assert _is_usb_interface("eth0", props, "") is True


class TestDetectUsbNcm:
    """Tests for USB-C NCM detection."""
    
    def test_detect_usb_ncm_with_ipv4(self):
        """Detect USB-C NCM with IPv4 address."""
        nmcli = """GENERAL.DEVICE:         enp0s20f0u1u1
GENERAL.TYPE:           ethernet
"""
        ip_map = {"enp0s20f0u1u1": "192.168.42.1"}
        
        result = _detect_usb_ncm(nmcli, ip_map, "usb device")
        
        assert len(result) == 1
        assert result[0].kind == ConnectionKind.USB_NCM
        assert result[0].interface == "enp0s20f0u1u1"
        assert result[0].address == "192.168.42.1"
        assert result[0].score == 100
    
    def test_detect_usb_ncm_without_ipv4(self):
        """Detect USB-C NCM without IP yet."""
        nmcli = """GENERAL.DEVICE:         enp0s20f0u1u1
GENERAL.TYPE:           ethernet
"""
        ip_map = {"enp0s20f0u1u1": None}
        
        result = _detect_usb_ncm(nmcli, ip_map, "usb device")
        
        assert len(result) == 1
        assert result[0].score == 80
        assert result[0].address is None
    
    def test_detect_multiple_usb_devices(self):
        """Detect multiple USB devices."""
        nmcli = """GENERAL.DEVICE:         usb0
GENERAL.TYPE:           ethernet

GENERAL.DEVICE:         enp0s20f0u1u1
GENERAL.TYPE:           ethernet
"""
        ip_map = {"usb0": "10.0.0.1", "enp0s20f0u1u1": None}
        
        result = _detect_usb_ncm(nmcli, ip_map, "usb device")
        
        assert len(result) == 2
        assert result[0].interface == "usb0"
        assert result[1].interface == "enp0s20f0u1u1"


class TestDetectEthernet:
    """Tests for Ethernet detection."""
    
    def test_detect_ethernet_with_ipv4(self):
        """Detect ethernet with IPv4."""
        nmcli = """GENERAL.DEVICE:         eth0
GENERAL.TYPE:           ethernet
WIRED-PROPERTIES.CARRIER: on
"""
        ip_map = {"eth0": "192.168.1.100"}
        
        result = _detect_ethernet(nmcli, ip_map)
        
        assert len(result) == 1
        assert result[0].kind == ConnectionKind.ETHERNET
        assert result[0].interface == "eth0"
        assert result[0].address == "192.168.1.100"
        assert result[0].score == 70
    
    def test_detect_ethernet_without_ipv4(self):
        """Detect ethernet without IP."""
        nmcli = """GENERAL.DEVICE:         eth0
GENERAL.TYPE:           ethernet
WIRED-PROPERTIES.CARRIER: on
"""
        ip_map = {"eth0": None}
        
        result = _detect_ethernet(nmcli, ip_map)
        
        assert len(result) == 1
        assert result[0].score == 50
    
    def test_skip_disconnected_ethernet(self):
        """Skip ethernet with no carrier."""
        nmcli = """GENERAL.DEVICE:         eth0
GENERAL.TYPE:           ethernet
WIRED-PROPERTIES.CARRIER: off
"""
        ip_map = {"eth0": None}
        
        result = _detect_ethernet(nmcli, ip_map)
        
        assert len(result) == 0
    
    def test_exclude_usb_from_ethernet(self):
        """Don't detect USB devices as regular ethernet."""
        nmcli = """GENERAL.DEVICE:         enp0s20f0u1u1
GENERAL.TYPE:           ethernet
"""
        ip_map = {"enp0s20f0u1u1": "192.168.42.1"}
        
        result = _detect_ethernet(nmcli, ip_map)
        
        assert len(result) == 0


class TestDetectWifi:
    """Tests for WiFi detection."""
    
    def test_detect_wifi_with_ipv4(self):
        """Detect WiFi with IPv4."""
        nmcli = """GENERAL.DEVICE:         wlan0
GENERAL.TYPE:           wifi
GENERAL.STATE:          connected
WIFI-PROPERTIES.SSID:   home-network
"""
        ip_map = {"wlan0": "10.0.0.50"}
        
        result = _detect_wifi(nmcli, "", ip_map)
        
        assert len(result) == 1
        assert result[0].kind == ConnectionKind.EXISTING_NETWORK
        assert result[0].interface == "wlan0"
        assert result[0].address == "10.0.0.50"
        assert result[0].score == 30
    
    def test_detect_wifi_without_ipv4(self):
        """Detect WiFi without IP."""
        nmcli = """GENERAL.DEVICE:         wlan0
GENERAL.TYPE:           wifi
GENERAL.STATE:          connected
"""
        ip_map = {"wlan0": None}
        
        result = _detect_wifi(nmcli, "", ip_map)
        
        assert len(result) == 1
        assert result[0].score == 10
    
    def test_skip_disconnected_wifi(self):
        """Skip disconnected WiFi."""
        nmcli = """GENERAL.DEVICE:         wlan0
GENERAL.TYPE:           wifi
GENERAL.STATE:          disconnected
"""
        ip_map = {"wlan0": None}
        
        result = _detect_wifi(nmcli, "", ip_map)
        
        assert len(result) == 0


class TestDetectCandidatesIntegration:
    """Integration tests for full detection pipeline."""
    
    def test_detect_all_candidates_scored(self):
        """Detect and score all candidates."""
        nmcli = """GENERAL.DEVICE:         enp0s20f0u1u1
GENERAL.TYPE:           ethernet

GENERAL.DEVICE:         eth0
GENERAL.TYPE:           ethernet
WIRED-PROPERTIES.CARRIER: on

GENERAL.DEVICE:         wlan0
GENERAL.TYPE:           wifi
GENERAL.STATE:          connected
"""
        ip_output = """1: enp0s20f0u1u1: <UP,LOWER_UP>
    inet 192.168.42.1/24 scope global
2: eth0: <UP,LOWER_UP>
    inet 192.168.1.100/24 scope global
3: wlan0: <UP,LOWER_UP>
    inet 10.0.0.50/24 scope global
"""
        
        result = detect_candidates_from_device_status(
            nmcli_output=nmcli,
            ip_output=ip_output,
            iw_output="",
            sysfs_vendor="",  # No global sysfs vendor
        )
        
        # Should have all three sorted by score
        assert len(result) == 3
        
        # USB-C first (score 100) - detected by interface name pattern
        assert result[0].kind == ConnectionKind.USB_NCM
        assert result[0].interface == "enp0s20f0u1u1"
        assert result[0].score == 100
        
        # Ethernet second (score 70)
        assert result[1].kind == ConnectionKind.ETHERNET
        assert result[1].interface == "eth0"
        assert result[1].score == 70
        
        # WiFi last (score 30)
        assert result[2].kind == ConnectionKind.EXISTING_NETWORK
        assert result[2].interface == "wlan0"
        assert result[2].score == 30
    
    def test_detect_prioritizes_ipv4(self):
        """IPv4 addresses get higher scores."""
        nmcli = """GENERAL.DEVICE:         eth0
GENERAL.TYPE:           ethernet
WIRED-PROPERTIES.CARRIER: on

GENERAL.DEVICE:         eth1
GENERAL.TYPE:           ethernet
WIRED-PROPERTIES.CARRIER: on
"""
        ip_output = """1: eth0: <UP,LOWER_UP>
    inet 192.168.1.100/24 scope global
2: eth1: <UP,LOWER_UP>
"""
        
        result = detect_candidates_from_device_status(
            nmcli_output=nmcli,
            ip_output=ip_output,
            iw_output="",
            sysfs_vendor="",
        )
        
        # eth0 with IP should rank higher
        assert result[0].interface == "eth0"
        assert result[0].score == 70
        assert result[1].interface == "eth1"
        assert result[1].score == 50
    
    def test_detect_empty_system_state(self):
        """Handle empty outputs gracefully."""
        result = detect_candidates_from_device_status(
            nmcli_output="",
            ip_output="",
            iw_output="",
            sysfs_vendor="",
        )
        
        assert len(result) == 0
    
    def test_detect_only_disconnected_interfaces(self):
        """Handle case where all interfaces are disconnected."""
        nmcli = """GENERAL.DEVICE:         eth0
GENERAL.TYPE:           ethernet
WIRED-PROPERTIES.CARRIER: off

GENERAL.DEVICE:         wlan0
GENERAL.TYPE:           wifi
GENERAL.STATE:          disconnected
"""
        ip_output = """1: eth0: <BROADCAST,MULTICAST>
2: wlan0: <BROADCAST,MULTICAST>
"""
        
        result = detect_candidates_from_device_status(
            nmcli_output=nmcli,
            ip_output=ip_output,
            iw_output="",
            sysfs_vendor="",
        )
        
        # Should find nothing
        assert len(result) == 0
