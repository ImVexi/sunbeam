"""Comprehensive tests for network statistics collection.

Tests cover: rate delta math, counter reset, missing interface, default-route in-use
detection, kind inference, and formatting thresholds. No network access, no real /proc reads.
"""

import pytest
from unittest.mock import Mock
from app.core.netstats import (
    build_connections,
    format_rate,
    _infer_kind,
    _parse_route_table,
    _safe_read_int,
    _safe_read_str,
)


class TestKindInference:
    """Test interface kind and name inference from interface names."""

    def test_wifi_interface(self):
        """wl* interfaces are wifi."""
        kind, name = _infer_kind("wlan0")
        assert kind == "wifi"
        assert name == "Wi-Fi"

    def test_wifi_interface_numbered(self):
        """wl* with numbers."""
        kind, name = _infer_kind("wlp3s0")
        assert kind == "wifi"
        assert name == "Wi-Fi"

    def test_usb_prefix_interface(self):
        """usb* interfaces are usb."""
        kind, name = _infer_kind("usb0")
        assert kind == "usb"
        assert name == "USB tether"

    def test_usb_numbered_interface(self):
        """usb* with numbers."""
        kind, name = _infer_kind("usb-eth0")
        assert kind == "usb"
        assert name == "USB tether"

    def test_usb_attached_ethernet(self):
        """A dock's jack is Ethernet; how it is attached is not the user's problem."""
        assert _infer_kind("enp0s20f0u2c2") == ("ethernet", "Ethernet")

    def test_usb_attached_ethernet_different_format(self):
        assert _infer_kind("enp0s3u1") == ("ethernet", "Ethernet")

    def test_plain_ethernet(self):
        """en* without 'u' in position 5+ is regular ethernet."""
        kind, name = _infer_kind("eth0")
        assert kind == "ethernet"
        assert name == "Ethernet"

    def test_plain_ethernet_pci(self):
        """enp* without USB designation is ethernet."""
        kind, name = _infer_kind("enp2s0")
        assert kind == "ethernet"
        assert name == "Ethernet"

    def test_unknown_interface(self):
        """Unknown prefixes default to unknown."""
        kind, name = _infer_kind("docker0")
        assert kind == "unknown"
        assert name == "docker0"

    def test_ap_interface_overrides_kind(self):
        """is_ap=True overrides kind to hotspot."""
        kind, name = _infer_kind("wlan0", is_ap=True)
        assert kind == "hotspot"
        assert name == "Hotspot"

    def test_ap_ethernet_becomes_hotspot(self):
        """Even ethernet can be hotspot if is_ap=True."""
        kind, name = _infer_kind("eth0", is_ap=True)
        assert kind == "hotspot"
        assert name == "Hotspot"


class TestRouteTableParsing:
    """Test parsing /proc/net/route for default route detection."""

    def test_parse_route_table_with_default(self):
        """Parse route table with default gateway (00000000)."""
        route_data = """Iface   Destination Gateway     Flags RefCnt Use Metric Mask
wlan0   00000000    0A0A0A01    0003  0     0   100    00000000
wlan0   0A0A0A00    00000000    0001  0     0   100    FFFFFF00"""
        
        read_mock = Mock(return_value=route_data)
        result = _parse_route_table(read_mock)
        assert result == "wlan0"

    def test_parse_route_table_no_default(self):
        """Route table with no default gateway returns empty string."""
        route_data = """Iface   Destination Gateway     Flags RefCnt Use Metric Mask
wlan0   0A0A0A00    00000000    0001  0     0   100    FFFFFF00"""
        
        read_mock = Mock(return_value=route_data)
        result = _parse_route_table(read_mock)
        assert result == ""

    def test_parse_route_table_missing_file(self):
        """Missing /proc/net/route returns empty string."""
        read_mock = Mock(side_effect=FileNotFoundError)
        result = _parse_route_table(read_mock)
        assert result == ""

    def test_parse_route_table_empty_file(self):
        """Empty route file returns empty string."""
        read_mock = Mock(return_value="")
        result = _parse_route_table(read_mock)
        assert result == ""

    def test_parse_route_table_with_malformed_line(self):
        """Route table with malformed lines skips them."""
        route_data = """Iface   Destination Gateway
eth0
wlan0   00000000    0A0A0A01    0003"""
        
        read_mock = Mock(return_value=route_data)
        result = _parse_route_table(read_mock)
        assert result == "wlan0"


class TestSafeReads:
    """Test safe read helpers for procfs/sysfs."""

    def test_safe_read_int_success(self):
        """Safe int read succeeds and parses."""
        read_mock = Mock(return_value="1234\n")
        result = _safe_read_int(read_mock, "/sys/class/net/eth0/carrier")
        assert result == 1234

    def test_safe_read_int_whitespace(self):
        """Safe int read handles whitespace."""
        read_mock = Mock(return_value="  5678  \n")
        result = _safe_read_int(read_mock, "/sys/class/net/eth0/carrier")
        assert result == 5678

    def test_safe_read_int_missing_file(self):
        """Safe int read returns default on missing file."""
        read_mock = Mock(side_effect=FileNotFoundError)
        result = _safe_read_int(read_mock, "/sys/class/net/eth0/carrier")
        assert result == 0

    def test_safe_read_int_custom_default(self):
        """Safe int read returns custom default on error."""
        read_mock = Mock(side_effect=OSError)
        result = _safe_read_int(read_mock, "/sys/class/net/eth0/carrier", default=-1)
        assert result == -1

    def test_safe_read_int_invalid_format(self):
        """Safe int read returns default on invalid format."""
        read_mock = Mock(return_value="not_a_number")
        result = _safe_read_int(read_mock, "/sys/class/net/eth0/carrier")
        assert result == 0

    def test_safe_read_str_success(self):
        """Safe str read succeeds."""
        read_mock = Mock(return_value="aa:bb:cc:dd:ee:ff\n")
        result = _safe_read_str(read_mock, "/sys/class/net/eth0/address")
        assert result == "aa:bb:cc:dd:ee:ff"

    def test_safe_read_str_missing_file(self):
        """Safe str read returns default on missing file."""
        read_mock = Mock(side_effect=FileNotFoundError)
        result = _safe_read_str(read_mock, "/sys/class/net/eth0/address")
        assert result == ""

    def test_safe_read_str_custom_default(self):
        """Safe str read returns custom default on error."""
        read_mock = Mock(side_effect=OSError)
        result = _safe_read_str(read_mock, "/sys/class/net/eth0/address", default="unknown")
        assert result == "unknown"


class TestBuildConnections:
    """Test the main build_connections function."""

    def _make_read_mock(self, files_dict):
        """Helper to create a read_text mock from a dict of path -> content."""
        def read_text(path):
            if path not in files_dict:
                raise FileNotFoundError(f"No mock for {path}")
            return files_dict[path]
        return read_text

    def test_single_interface_in_use(self):
        """Single interface with default route is in-use."""
        files = {
            "/proc/net/route": "Iface   Destination Gateway\nwlan0   00000000    0A0A0A01",
            "/sys/class/net/wlan0/operstate": "up\n",
            "/sys/class/net/wlan0/carrier": "1\n",
            "/sys/class/net/wlan0/statistics/rx_bytes": "1000000\n",
            "/sys/class/net/wlan0/statistics/tx_bytes": "500000\n",
            "/sys/class/net/wlan0/address": "aa:bb:cc:dd:ee:ff\n",
        }
        read_mock = self._make_read_mock(files)
        
        connections, snapshot = build_connections(read_mock, ["wlan0"], 100.0)
        
        assert len(connections) == 1
        conn = connections[0]
        assert conn["interface"] == "wlan0"
        assert conn["state"] == "in-use"
        assert conn["kind"] == "wifi"
        assert conn["rx_total"] == 1000000
        assert conn["tx_total"] == 500000
        assert conn["ip"] == "aa:bb:cc:dd:ee:ff"

    def test_multiple_interfaces(self):
        """Multiple interfaces with different states."""
        files = {
            "/proc/net/route": "Iface   Destination Gateway\nwlan0   00000000    0A0A0A01",
            "/sys/class/net/wlan0/operstate": "up\n",
            "/sys/class/net/wlan0/carrier": "1\n",
            "/sys/class/net/wlan0/statistics/rx_bytes": "1000000\n",
            "/sys/class/net/wlan0/statistics/tx_bytes": "500000\n",
            "/sys/class/net/wlan0/address": "aa:bb:cc:dd:ee:ff\n",
            "/sys/class/net/eth0/operstate": "up\n",
            "/sys/class/net/eth0/carrier": "1\n",
            "/sys/class/net/eth0/statistics/rx_bytes": "2000000\n",
            "/sys/class/net/eth0/statistics/tx_bytes": "1000000\n",
            "/sys/class/net/eth0/address": "11:22:33:44:55:66\n",
        }
        read_mock = self._make_read_mock(files)
        
        connections, snapshot = build_connections(read_mock, ["wlan0", "eth0"], 100.0)
        
        assert len(connections) == 2
        states = {c["interface"]: c["state"] for c in connections}
        assert states["wlan0"] == "in-use"  # has default route
        assert states["eth0"] == "idle"     # up with carrier but no default route

    def test_interface_no_carrier(self):
        """Interface with carrier=0 is unavailable."""
        files = {
            "/proc/net/route": "",
            "/sys/class/net/wlan0/operstate": "up\n",
            "/sys/class/net/wlan0/carrier": "0\n",
            "/sys/class/net/wlan0/statistics/rx_bytes": "0\n",
            "/sys/class/net/wlan0/statistics/tx_bytes": "0\n",
            "/sys/class/net/wlan0/address": "aa:bb:cc:dd:ee:ff\n",
        }
        read_mock = self._make_read_mock(files)
        
        connections, snapshot = build_connections(read_mock, ["wlan0"], 100.0)
        
        assert len(connections) == 1
        assert connections[0]["state"] == "unavailable"

    def test_interface_down(self):
        """Interface with operstate=down is unavailable."""
        files = {
            "/proc/net/route": "",
            "/sys/class/net/wlan0/operstate": "down\n",
            "/sys/class/net/wlan0/carrier": "-1\n",  # will read as -1 (default)
            "/sys/class/net/wlan0/statistics/rx_bytes": "0\n",
            "/sys/class/net/wlan0/statistics/tx_bytes": "0\n",
            "/sys/class/net/wlan0/address": "aa:bb:cc:dd:ee:ff\n",
        }
        read_mock = self._make_read_mock(files)
        
        connections, snapshot = build_connections(read_mock, ["wlan0"], 100.0)
        
        assert len(connections) == 1
        assert connections[0]["state"] == "unavailable"

    def test_missing_interface_files(self):
        """Missing interface files are handled gracefully."""
        def read_mock(path):
            if path == "/proc/net/route":
                return ""
            raise FileNotFoundError()
        
        connections, snapshot = build_connections(read_mock, ["wlan0"], 100.0)
        
        assert len(connections) == 1
        conn = connections[0]
        assert conn["interface"] == "wlan0"
        assert conn["rx_total"] == 0
        assert conn["tx_total"] == 0
        assert conn["ip"] is None

    def test_rate_calculation_basic(self):
        """Rate calculation: 1000 bytes in 10 seconds = 800 bps."""
        files_start = {
            "/proc/net/route": "",
            "/sys/class/net/eth0/operstate": "up\n",
            "/sys/class/net/eth0/carrier": "1\n",
            "/sys/class/net/eth0/statistics/rx_bytes": "1000\n",
            "/sys/class/net/eth0/statistics/tx_bytes": "500\n",
            "/sys/class/net/eth0/address": "aa:bb:cc:dd:ee:ff\n",
        }
        read_mock_start = self._make_read_mock(files_start)
        
        # First call, no prior data
        connections1, snapshot1 = build_connections(read_mock_start, ["eth0"], 0.0)
        assert connections1[0]["rx_bps"] == 0.0
        assert connections1[0]["tx_bps"] == 0.0
        
        # Second call, 10 seconds later
        files_later = {
            "/proc/net/route": "",
            "/sys/class/net/eth0/operstate": "up\n",
            "/sys/class/net/eth0/carrier": "1\n",
            "/sys/class/net/eth0/statistics/rx_bytes": "11000\n",  # +10000
            "/sys/class/net/eth0/statistics/tx_bytes": "5500\n",   # +5000
            "/sys/class/net/eth0/address": "aa:bb:cc:dd:ee:ff\n",
        }
        read_mock_later = self._make_read_mock(files_later)
        
        connections2, snapshot2 = build_connections(read_mock_later, ["eth0"], 10.0, previous=snapshot1)
        # (10000 bytes * 8 bits) / 10 seconds = 8000 bps
        assert connections2[0]["rx_bps"] == 8000.0
        # (5000 bytes * 8 bits) / 10 seconds = 4000 bps
        assert connections2[0]["tx_bps"] == 4000.0

    def test_rate_calculation_zero_delta_time(self):
        """Rate calculation with zero delta time returns 0 bps."""
        files = {
            "/proc/net/route": "",
            "/sys/class/net/eth0/operstate": "up\n",
            "/sys/class/net/eth0/carrier": "1\n",
            "/sys/class/net/eth0/statistics/rx_bytes": "1000\n",
            "/sys/class/net/eth0/statistics/tx_bytes": "500\n",
            "/sys/class/net/eth0/address": "aa:bb:cc:dd:ee:ff\n",
        }
        read_mock = self._make_read_mock(files)
        
        connections, snapshot = build_connections(read_mock, ["eth0"], 10.0, previous={"eth0": {"rx_bytes": 1000, "tx_bytes": 500, "time": 10.0}})
        
        # Same time means zero delta
        assert connections[0]["rx_bps"] == 0.0
        assert connections[0]["tx_bps"] == 0.0

    def test_counter_reset_handling(self):
        """Counter reset (bytes decrease) returns 0 for that delta."""
        files = {
            "/proc/net/route": "",
            "/sys/class/net/eth0/operstate": "up\n",
            "/sys/class/net/eth0/carrier": "1\n",
            "/sys/class/net/eth0/statistics/rx_bytes": "1000\n",  # Decreased from 10000
            "/sys/class/net/eth0/statistics/tx_bytes": "500\n",   # Decreased from 5000
            "/sys/class/net/eth0/address": "aa:bb:cc:dd:ee:ff\n",
        }
        read_mock = self._make_read_mock(files)
        
        # Previous had higher counters
        previous = {
            "eth0": {
                "rx_bytes": 10000,
                "tx_bytes": 5000,
                "time": 0.0,
            }
        }
        
        connections, snapshot = build_connections(read_mock, ["eth0"], 10.0, previous=previous)
        
        # Counter reset -> delta becomes 0 (via max(0, negative))
        assert connections[0]["rx_bps"] == 0.0
        assert connections[0]["tx_bps"] == 0.0

    def test_snapshot_returned_for_next_call(self):
        """Snapshot is properly formatted for use as previous in next call."""
        files = {
            "/proc/net/route": "",
            "/sys/class/net/eth0/operstate": "up\n",
            "/sys/class/net/eth0/carrier": "1\n",
            "/sys/class/net/eth0/statistics/rx_bytes": "5000\n",
            "/sys/class/net/eth0/statistics/tx_bytes": "2500\n",
            "/sys/class/net/eth0/address": "aa:bb:cc:dd:ee:ff\n",
        }
        read_mock = self._make_read_mock(files)
        
        connections, snapshot = build_connections(read_mock, ["eth0"], 42.0)
        
        assert "eth0" in snapshot
        assert snapshot["eth0"]["rx_bytes"] == 5000
        assert snapshot["eth0"]["tx_bytes"] == 2500
        assert snapshot["eth0"]["time"] == 42.0

    def test_ap_interface_becomes_hotspot(self):
        """Interface marked as AP becomes hotspot kind/name."""
        files = {
            "/proc/net/route": "Iface   Destination Gateway\nwlan0   00000000    0A0A0A01",
            "/sys/class/net/wlan0/operstate": "up\n",
            "/sys/class/net/wlan0/carrier": "1\n",
            "/sys/class/net/wlan0/statistics/rx_bytes": "0\n",
            "/sys/class/net/wlan0/statistics/tx_bytes": "0\n",
            "/sys/class/net/wlan0/address": "aa:bb:cc:dd:ee:ff\n",
        }
        read_mock = self._make_read_mock(files)
        
        connections, snapshot = build_connections(read_mock, ["wlan0"], 100.0, ap_interface="wlan0")
        
        assert len(connections) == 1
        assert connections[0]["kind"] == "hotspot"
        assert connections[0]["name"] == "Hotspot"

    def test_empty_interface_list(self):
        """Empty interface list returns empty connections and snapshot."""
        read_mock = lambda path: ""
        
        connections, snapshot = build_connections(read_mock, [], 100.0)
        
        assert len(connections) == 0
        assert len(snapshot) == 0


class TestFormatRate:
    """Test human-readable rate formatting."""

    def test_format_zero(self):
        """Zero bps."""
        assert format_rate(0) == "0 bps"

    def test_format_small_bps(self):
        """Under 1 kbps."""
        assert format_rate(500) == "500 bps"

    def test_format_kbps_exact(self):
        """Exactly 1000 bps = 1 kbps."""
        assert format_rate(1000) == "1.0 kbps"

    def test_format_kbps_small_decimal(self):
        """Small kbps with decimal."""
        assert format_rate(5500) == "5.5 kbps"

    def test_format_kbps_large(self):
        """Large kbps without decimal."""
        assert format_rate(840_000) == "840 kbps"

    def test_format_mbps_small_decimal(self):
        """Small Mbps with decimal."""
        assert format_rate(94.2e6) == "94.2 Mbps"

    def test_format_mbps_large(self):
        """Large Mbps without decimal."""
        assert format_rate(500e6) == "500 Mbps"

    def test_format_gbps(self):
        """Gbps with decimal."""
        assert format_rate(1.2e9) == "1.2 Gbps"

    def test_format_gbps_large(self):
        """Large Gbps."""
        assert format_rate(10e9) == "10.0 Gbps"

    def test_format_threshold_1kbps(self):
        """Boundary at 1000 bps."""
        assert format_rate(999) == "999 bps"
        assert format_rate(1000) == "1.0 kbps"

    def test_format_threshold_1mbps(self):
        """Boundary at 1 Mbps."""
        assert format_rate(999_999) == "999 kbps"
        assert format_rate(1_000_000) == "1.0 Mbps"

    def test_format_threshold_1gbps(self):
        """Boundary at 1 Gbps."""
        assert format_rate(999_999_999) == "999 Mbps"
        assert format_rate(1_000_000_000) == "1.0 Gbps"

    def test_format_decimal_precision_kbps(self):
        """Kbps under 10 have decimal, 10+ don't."""
        assert format_rate(5000) == "5.0 kbps"
        assert format_rate(10_000) == "10 kbps"

    def test_format_decimal_precision_mbps(self):
        """Mbps under 10 have decimal, 10+ don't."""
        assert format_rate(5e6) == "5.0 Mbps"
        assert format_rate(10e6) == "10 Mbps"


class TestRateEdgeCases:
    """Edge cases for rate calculation and formatting."""

    def test_rate_negative_delta_time(self):
        """Negative delta time (clock skew) returns 0 bps."""
        files = {
            "/proc/net/route": "",
            "/sys/class/net/eth0/operstate": "up\n",
            "/sys/class/net/eth0/carrier": "1\n",
            "/sys/class/net/eth0/statistics/rx_bytes": "10000\n",
            "/sys/class/net/eth0/statistics/tx_bytes": "5000\n",
            "/sys/class/net/eth0/address": "aa:bb:cc:dd:ee:ff\n",
        }
        
        def read_mock(path):
            if path not in files:
                raise FileNotFoundError()
            return files[path]
        
        previous = {
            "eth0": {
                "rx_bytes": 5000,
                "tx_bytes": 2500,
                "time": 100.0,  # Future compared to now
            }
        }
        
        connections, snapshot = build_connections(read_mock, ["eth0"], 50.0, previous=previous)
        
        # Negative delta time -> no rate calculation
        assert connections[0]["rx_bps"] == 0.0
        assert connections[0]["tx_bps"] == 0.0

    def test_format_rate_fractional(self):
        """Fractional bps are rounded correctly."""
        assert format_rate(1234.5) == "1.2 kbps"  # ~1.2 kbps


def test_ncm_composite_function_is_labelled_ipad_usb():
    """usbmuxd mode 3 exposes ...u<N>c<M>i<K> functions; they must not read as a dock."""
    from app.core.netstats import _infer_kind
    assert _infer_kind("enp0s20f0u3c5i2") == ("usb", "iPad USB")
    assert _infer_kind("enp0s20f0u3c5i4") == ("usb", "iPad USB")


def test_plain_usb_dock_is_labelled_by_function_not_bus():
    from app.core.netstats import _infer_kind
    assert _infer_kind("enp0s20f0u2c2") == ("ethernet", "Ethernet")
    assert _infer_kind("enp5s0") == ("ethernet", "Ethernet")
    assert _infer_kind("wlan0") == ("wifi", "Wi-Fi")
