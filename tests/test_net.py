"""Unit tests for network module."""

import pytest
from app.core.net import (
    parse_nmcli_connection_show, NetworkProfile, NetworkManager,
    WifiClient, FirewallRule, parse_nmcli_connection_list,
    parse_iw_station_dump, parse_ufw_status
)


class TestParseNmcliConnectionShow:
    """Tests for nmcli connection show output parsing."""
    
    def test_parse_single_connection(self):
        """Parse a single connection profile."""
        output = """connection.id:          home-network
connection.uuid:       12345678-1234-1234-1234-123456789012
connection.interface-name:  wlan0
connection.type:       802-11-wireless
connection.autoconnect: yes
"""
        result = parse_nmcli_connection_show(output)
        
        assert len(result) == 1
        assert result[0].name == "home-network"
        assert result[0].interface == "wlan0"
        assert result[0].type == "802-11-wireless"
        assert result[0].uuid == "12345678-1234-1234-1234-123456789012"
        assert result[0].autoconnect is True
    
    def test_parse_multiple_connections(self):
        """Parse multiple connection profiles."""
        output = """connection.id:          home-network
connection.interface-name:  wlan0
connection.type:       802-11-wireless

connection.id:          ethernet-work
connection.interface-name:  eth0
connection.type:       802-3-ethernet
connection.autoconnect: no
"""
        result = parse_nmcli_connection_show(output)
        
        assert len(result) == 2
        assert result[0].name == "home-network"
        assert result[0].interface == "wlan0"
        assert result[1].name == "ethernet-work"
        assert result[1].interface == "eth0"
        assert result[1].autoconnect is False
    
    def test_parse_connection_without_uuid(self):
        """Parse connection without UUID."""
        output = """connection.id:          local-only
connection.interface-name:  eth1
connection.type:       ethernet
"""
        result = parse_nmcli_connection_show(output)
        
        assert len(result) == 1
        assert result[0].uuid is None
    
    def test_parse_empty_output(self):
        """Parse empty output."""
        output = ""
        
        result = parse_nmcli_connection_show(output)
        
        assert len(result) == 0
    
    def test_parse_autoconnect_values(self):
        """Parse various autoconnect values."""
        output = """connection.id:          auto-yes
connection.autoconnect: yes

connection.id:          auto-no
connection.autoconnect: no

connection.id:          auto-true
connection.autoconnect: true
"""
        result = parse_nmcli_connection_show(output)
        
        assert result[0].autoconnect is True
        assert result[1].autoconnect is False
        assert result[2].autoconnect is False  # 'true' != 'yes'


class TestParseNmcliConnectionList:
    """Tests for nmcli terse connection list output."""
    
    def test_parse_single_connection(self):
        """Parse single connection in terse format."""
        output = "home-network:802-11-wireless:wlan0"
        
        result = parse_nmcli_connection_list(output)
        
        assert len(result) == 1
        assert result[0].name == "home-network"
        assert result[0].type == "802-11-wireless"
        assert result[0].interface == "wlan0"
    
    def test_parse_multiple_connections_terse(self):
        """Parse multiple connections in terse format."""
        output = """home-network:802-11-wireless:wlan0
ethernet-work:802-3-ethernet:eth0
hotspot:802-11-wireless:wlan1"""
        
        result = parse_nmcli_connection_list(output)
        
        assert len(result) == 3
        assert result[0].name == "home-network"
        assert result[1].name == "ethernet-work"
        assert result[2].name == "hotspot"


class TestParseIwStationDump:
    """Tests for iw station dump output parsing."""
    
    def test_parse_single_client(self):
        """Parse a single connected client."""
        output = """Station aa:bb:cc:dd:ee:ff (on wlan0)
	inactive time:	1234 ms
	rx bytes:	123456
	rx packets:	1000
	tx bytes:	654321
	tx packets:	800
	tx bitrate:	54.0 Mbit/s
	rx bitrate:	48.0 Mbit/s
	signal:  	-45 [-46, -44] dBm
"""
        result = parse_iw_station_dump(output)
        
        assert len(result) == 1
        assert result[0].mac == "aa:bb:cc:dd:ee:ff"
        assert result[0].signal_dbm == -45
        assert result[0].inactive_ms == 1234
    
    def test_parse_multiple_clients(self):
        """Parse multiple connected clients."""
        output = """Station aa:bb:cc:dd:ee:ff (on wlan0)
	signal:  	-45 dBm
	inactive time:	1000 ms

Station 11:22:33:44:55:66 (on wlan0)
	signal:  	-55 dBm
	inactive time:	2000 ms
"""
        result = parse_iw_station_dump(output)
        
        assert len(result) == 2
        assert result[0].mac == "aa:bb:cc:dd:ee:ff"
        assert result[0].signal_dbm == -45
        assert result[1].mac == "11:22:33:44:55:66"
        assert result[1].signal_dbm == -55
    
    def test_parse_client_with_bitrates(self):
        """Parse client with RX/TX bitrates."""
        output = """Station aa:bb:cc:dd:ee:ff (on wlan0)
	rx bitrate:	54.0 Mbit/s
	tx bitrate:	36.0 Mbit/s
"""
        result = parse_iw_station_dump(output)
        
        assert len(result) == 1
        assert result[0].rx_bitrate == "54.0 Mbit/s"
        assert result[0].tx_bitrate == "36.0 Mbit/s"
    
    def test_parse_empty_output(self):
        """Parse empty station dump."""
        output = ""
        
        result = parse_iw_station_dump(output)
        
        assert len(result) == 0


class TestParseUfwStatus:
    """Tests for ufw status output parsing."""
    
    def test_parse_single_rule(self):
        """Parse a single firewall rule."""
        output = """Status: active

     To                         Action      From
     --                         ------      ----
48010/tcp                  ALLOW       Anywhere
"""
        result = parse_ufw_status(output)
        
        assert len(result) == 1
        assert result[0].port == 48010
        assert result[0].protocol == "tcp"
        assert result[0].action == "allow"
    
    def test_parse_multiple_rules(self):
        """Parse multiple rules."""
        output = """Status: active

     To                         Action      From
     --                         ------      ----
22/tcp                     ALLOW       Anywhere
80/tcp                     ALLOW       Anywhere
443/tcp                    ALLOW       Anywhere
"""
        result = parse_ufw_status(output)
        
        assert len(result) == 3
        assert result[0].port == 22
        assert result[1].port == 80
        assert result[2].port == 443
    
    def test_parse_mixed_protocols(self):
        """Parse rules with different protocols."""
        output = """Status: active

     To                         Action      From
     --                         ------      ----
5353/udp                   ALLOW       Anywhere
48010/tcp                  ALLOW       Anywhere
5004/udp                   DENY        Anywhere
"""
        result = parse_ufw_status(output)
        
        assert len(result) == 3
        assert result[0].protocol == "udp"
        assert result[0].action == "allow"
        assert result[1].protocol == "tcp"
        assert result[2].action == "deny"
    
    def test_parse_empty_ruleset(self):
        """Parse empty firewall status."""
        output = """Status: inactive"""
        
        result = parse_ufw_status(output)
        
        assert len(result) == 0


class TestNetworkManager:
    """Tests for NetworkManager class."""
    
    def test_build_hotspot_argv_valid(self):
        """Build valid hotspot creation argv."""
        manager = NetworkManager()
        argv = manager.build_hotspot_argv(
            ssid="MyHotspot",
            band="2.4GHz",
            channel=6,
            password="SecurePassword123",
            interface="wlan0"
        )
        
        assert "nmcli" in argv[0]
        assert "connection" in argv
        assert "add" in argv
        assert "MyHotspot" in argv
        assert "SecurePassword123" in argv
        assert "wlan0" in argv
    
    def test_build_hotspot_ssid_too_long(self):
        """Reject SSID that's too long."""
        manager = NetworkManager()
        
        with pytest.raises(ValueError, match="SSID must be 1-32"):
            manager.build_hotspot_argv(
                ssid="x" * 33,
                password="ValidPassword123"
            )
    
    def test_build_hotspot_ssid_empty(self):
        """Reject empty SSID."""
        manager = NetworkManager()
        
        with pytest.raises(ValueError, match="SSID must be 1-32"):
            manager.build_hotspot_argv(
                ssid="",
                password="ValidPassword123"
            )
    
    def test_build_hotspot_password_too_short(self):
        """Reject password that's too short."""
        manager = NetworkManager()
        
        with pytest.raises(ValueError, match="Password must be 8-63"):
            manager.build_hotspot_argv(
                ssid="TestNet",
                password="short"
            )
    
    def test_build_hotspot_password_too_long(self):
        """Reject password that's too long."""
        manager = NetworkManager()
        
        with pytest.raises(ValueError, match="Password must be 8-63"):
            manager.build_hotspot_argv(
                ssid="TestNet",
                password="x" * 64
            )
    
    def test_build_hotspot_ssid_metacharacters(self):
        """Reject SSID with shell metacharacters."""
        manager = NetworkManager()
        
        for bad_char in ';&|`$()[]{}':
            with pytest.raises(ValueError, match="shell metacharacters"):
                manager.build_hotspot_argv(
                    ssid=f"Bad{bad_char}SSID",
                    password="ValidPassword123"
                )
    
    def test_build_hotspot_password_metacharacters(self):
        """Reject password with shell metacharacters."""
        manager = NetworkManager()
        
        for bad_char in ';&|`$()[]{}':
            with pytest.raises(ValueError, match="shell metacharacters"):
                manager.build_hotspot_argv(
                    ssid="TestNet",
                    password=f"BadPass{bad_char}123"
                )
    
    def test_get_clients_success(self):
        """Get clients list from WiFi interface."""
        def mock_runner(argv, **kwargs):
            class Result:
                returncode = 0
                stdout = """Station aa:bb:cc:dd:ee:ff (on wlan0)
	signal:  	-45 dBm
"""
                stderr = ""
            return Result()
        
        manager = NetworkManager(command_runner=mock_runner)
        clients = manager.get_clients("wlan0")
        
        assert len(clients) == 1
        assert clients[0].mac == "aa:bb:cc:dd:ee:ff"
    
    def test_list_profiles(self):
        """List network profiles."""
        def mock_runner(argv, **kwargs):
            class Result:
                returncode = 0
                stdout = "home:802-11-wireless:wlan0\nwork:802-3-ethernet:eth0"
                stderr = ""
            return Result()
        
        manager = NetworkManager(command_runner=mock_runner)
        profiles = manager.list_profiles()
        
        assert len(profiles) == 2
        assert profiles[0].name == "home"
        assert profiles[1].name == "work"


class TestNetworkProfile:
    """Tests for NetworkProfile dataclass."""
    
    def test_create_profile(self):
        """Create a NetworkProfile."""
        profile = NetworkProfile(
            name="home",
            interface="wlan0",
            type="wifi",
            uuid="12345678-1234-1234-1234-123456789012",
            autoconnect=True
        )
        
        assert profile.name == "home"
        assert profile.interface == "wlan0"
        assert profile.type == "wifi"
        assert profile.uuid == "12345678-1234-1234-1234-123456789012"
        assert profile.autoconnect is True
    
    def test_profile_defaults(self):
        """Check default values in NetworkProfile."""
        profile = NetworkProfile(name="test", interface="eth0", type="ethernet")
        
        assert profile.uuid is None
        assert profile.autoconnect is False


class TestWifiClient:
    """Tests for WifiClient dataclass."""
    
    def test_create_client(self):
        """Create a WifiClient."""
        client = WifiClient(
            mac="aa:bb:cc:dd:ee:ff",
            signal_dbm=-45,
            rx_bitrate="54.0 Mbit/s",
            tx_bitrate="48.0 Mbit/s",
            inactive_ms=1000
        )
        
        assert client.mac == "aa:bb:cc:dd:ee:ff"
        assert client.signal_dbm == -45
        assert client.rx_bitrate == "54.0 Mbit/s"


class TestFirewallRule:
    """Tests for FirewallRule dataclass."""
    
    def test_create_rule(self):
        """Create a FirewallRule."""
        rule = FirewallRule(
            action="allow",
            protocol="tcp",
            port=48010,
            direction="in"
        )
        
        assert rule.action == "allow"
        assert rule.protocol == "tcp"
        assert rule.port == 48010
        assert rule.direction == "in"
