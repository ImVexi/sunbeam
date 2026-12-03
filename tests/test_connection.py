"""Unit tests for connection module."""

import pytest
from app.core.connection import (
    Connection, 
    ConnectionKind, 
    detect_connection,
    parse_nmcli_device_list
)


class TestConnection:
    """Tests for Connection dataclass."""
    
    def test_create_connection(self):
        """Create a Connection."""
        conn = Connection(
            kind=ConnectionKind.USB_NCM,
            interface="enp0s20f0u1u1",
            ip="192.168.42.1",
            gateway="192.168.42.254",
            quality=95.0,
            mtu=1500
        )
        
        assert conn.kind == ConnectionKind.USB_NCM
        assert conn.interface == "enp0s20f0u1u1"
        assert conn.ip == "192.168.42.1"
        assert conn.gateway == "192.168.42.254"
        assert conn.quality == 95.0
        assert conn.mtu == 1500
    
    def test_connection_defaults(self):
        """Check default values in Connection."""
        conn = Connection(kind=ConnectionKind.UNKNOWN)
        
        assert conn.interface is None
        assert conn.ip is None
        assert conn.gateway is None
        assert conn.quality is None
        assert conn.mtu is None


class TestDetectConnection:
    """Tests for connection detection."""
    
    def test_detect_connection_returns_connection(self):
        """Detect connection returns a Connection object."""
        result = detect_connection()
        
        assert isinstance(result, Connection)
        assert isinstance(result.kind, ConnectionKind)


class TestParseNmcliDeviceList:
    """Tests for nmcli device list parsing."""
    
    def test_parse_single_device(self):
        """Parse a single device."""
        output = """GENERAL.DEVICE:         eth0
GENERAL.TYPE:           ethernet
GENERAL.HWADDR:         00:11:22:33:44:55
WIRED-PROPERTIES.CARRIER: on
"""
        result = parse_nmcli_device_list(output)
        
        assert "eth0" in result
        assert result["eth0"]["GENERAL.TYPE"] == "ethernet"
        assert result["eth0"]["WIRED-PROPERTIES.CARRIER"] == "on"
    
    def test_parse_multiple_devices(self):
        """Parse multiple devices."""
        output = """GENERAL.DEVICE:         eth0
GENERAL.TYPE:           ethernet

GENERAL.DEVICE:         wlan0
GENERAL.TYPE:           wifi
WIFI-PROPERTIES.SSID:   home-network
"""
        result = parse_nmcli_device_list(output)
        
        assert "eth0" in result
        assert "wlan0" in result
        assert result["eth0"]["GENERAL.TYPE"] == "ethernet"
        assert result["wlan0"]["GENERAL.TYPE"] == "wifi"
        assert result["wlan0"]["WIFI-PROPERTIES.SSID"] == "home-network"
    
    def test_parse_empty_output(self):
        """Parse empty output."""
        output = ""
        
        result = parse_nmcli_device_list(output)
        
        assert len(result) == 0
    
    def test_parse_device_with_multiple_properties(self):
        """Parse device with many properties."""
        output = """GENERAL.DEVICE:         enp0s20f0u1u1
GENERAL.TYPE:           ethernet
GENERAL.HWADDR:         AA:BB:CC:DD:EE:FF
GENERAL.MTU:            1500
IP4.ADDRESS[1]:         192.168.42.1/24
IP4.GATEWAY:            192.168.42.254
IP4.DNS[1]:             8.8.8.8
"""
        result = parse_nmcli_device_list(output)
        
        device = result["enp0s20f0u1u1"]
        assert device["GENERAL.MTU"] == "1500"
        assert device["IP4.ADDRESS[1]"] == "192.168.42.1/24"
        assert device["IP4.GATEWAY"] == "192.168.42.254"


class TestConnectionKind:
    """Tests for ConnectionKind enum."""
    
    def test_connection_kinds_exist(self):
        """Verify all connection kinds are defined."""
        assert ConnectionKind.USB_NCM.value == "usb_ncm"
        assert ConnectionKind.ETHERNET.value == "ethernet"
        assert ConnectionKind.HOTSPOT.value == "hotspot"
        assert ConnectionKind.EXISTING_NETWORK.value == "existing"
        assert ConnectionKind.UNKNOWN.value == "unknown"
