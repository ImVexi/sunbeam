"""Network management: NetworkManager profiles and firewall rules."""

import re
import subprocess
from dataclasses import dataclass
from typing import List, Optional, Callable, Dict


@dataclass
class NetworkProfile:
    """NetworkManager connection profile."""
    name: str              # Connection name
    interface: str         # Interface name
    type: str              # 'wifi', 'wired', 'hotspot', etc.
    uuid: Optional[str] = None
    autoconnect: bool = False


@dataclass
class WifiClient:
    """Connected WiFi client record."""
    mac: str               # MAC address
    signal_dbm: int        # Signal strength in dBm
    rx_bitrate: Optional[str] = None  # e.g., "54.0 Mbit/s"
    tx_bitrate: Optional[str] = None
    inactive_ms: Optional[int] = None  # Inactive time in ms


@dataclass
class FirewallRule:
    """UFW firewall rule."""
    action: str            # 'allow', 'deny', 'reject'
    protocol: str          # 'tcp', 'udp'
    port: int              # Port number (start of a range)
    direction: str         # 'in', 'out'
    port_end: Optional[int] = None  # Last port of a range such as 47998:48000/udp


class NetworkManager:
    """Manage NetworkManager profiles and firewall rules."""
    
    def __init__(self, 
                 nmcli_bin: str = "nmcli",
                 iw_bin: str = "iw",
                 ufw_bin: str = "ufw",
                 command_runner: Optional[Callable] = None):
        """
        Initialize network manager.
        
        Args:
            nmcli_bin: Path to nmcli executable
            iw_bin: Path to iw executable
            ufw_bin: Path to ufw executable
            command_runner: Callable(argv: List[str]) -> CompletedProcess, or None for subprocess.run
        """
        self.nmcli_bin = nmcli_bin
        self.iw_bin = iw_bin
        self.ufw_bin = ufw_bin
        self.command_runner = command_runner or subprocess.run
    
    def list_profiles(self) -> List[NetworkProfile]:
        """
        List available NetworkManager profiles via nmcli.
        
        Returns:
            List of NetworkProfile objects
        """
        try:
            result = self.command_runner(
                [self.nmcli_bin, "-t", "-f", "NAME,TYPE,DEVICE", "connection", "show"],
                capture_output=True,
                text=True,
                timeout=5
            )
            if result.returncode == 0:
                return parse_nmcli_connection_list(result.stdout)
        except (FileNotFoundError, subprocess.TimeoutExpired, Exception):
            pass
        return []
    
    def build_hotspot_argv(self, ssid: str, band: str = "2.4GHz", channel: int = 1,
                          password: str = "", interface: str = "wlan0") -> List[str]:
        """
        Build argv to create a shared IPv4 hotspot profile.
        
        Validates SSID (max 32 chars) and password (8-63 chars for WPA2).
        
        Args:
            ssid: Network SSID
            band: "2.4GHz" or "5GHz"
            channel: WiFi channel
            password: Hotspot password (8-63 chars, no shell metacharacters)
            interface: WiFi interface name
        
        Returns:
            List of argv for nmcli command
        
        Raises:
            ValueError: If inputs invalid
        """
        # Validate inputs
        if not ssid or len(ssid) > 32:
            raise ValueError("SSID must be 1-32 characters")
        
        if len(password) < 8 or len(password) > 63:
            raise ValueError("Password must be 8-63 characters for WPA2")
        
        # Check for shell metacharacters
        if any(c in ssid for c in ';&|`$()[]{}'):
            raise ValueError("SSID contains shell metacharacters")
        
        if any(c in password for c in ';&|`$()[]{}'):
            raise ValueError("Password contains shell metacharacters")
        
        # Build nmcli command for hotspot
        # nmcli connection add type wifi ifname wlan0 con-name <name> ssid <ssid> \
        #   802-11-wireless-security.key-mgmt wpa-psk \
        #   802-11-wireless-security.psk <password> \
        #   ipv4.method shared
        
        argv = [
            self.nmcli_bin, "connection", "add",
            "type", "wifi",
            "ifname", interface,
            "con-name", f"hotspot-{ssid}",
            "ssid", ssid,
            "802-11-wireless.band", band,
            "802-11-wireless.channel", str(channel),
            "802-11-wireless-security.key-mgmt", "wpa-psk",
            "802-11-wireless-security.psk", password,
            "ipv4.method", "shared"
        ]
        
        return argv
    
    def to_nmcli_argv(self, ssid: str, band: str = "bg", channel: int = 1,
                      password: str = "", interface: str = "wlan0") -> List[str]:
        """
        Build argv to create a shared IPv4 hotspot profile (alias for build_hotspot_argv).
        
        Validates SSID (max 32 chars) and password (8-63 chars for WPA2).
        
        Args:
            ssid: Network SSID
            band: "bg" (2.4GHz), "a" (5GHz), or other band string
            channel: WiFi channel
            password: Hotspot password (8-63 chars, no shell metacharacters)
            interface: WiFi interface name
        
        Returns:
            List of argv for nmcli command
        
        Raises:
            ValueError: If inputs invalid
        """
        return self.build_hotspot_argv(ssid=ssid, band=band, channel=channel,
                                       password=password, interface=interface)
    
    def get_clients(self, interface: str) -> List[WifiClient]:
        """
        Parse connected WiFi clients via iw dev <interface> station dump.
        
        Args:
            interface: WiFi interface name
        
        Returns:
            List of WifiClient records
        """
        try:
            result = self.command_runner(
                [self.iw_bin, "dev", interface, "station", "dump"],
                capture_output=True,
                text=True,
                timeout=5
            )
            if result.returncode == 0:
                return parse_iw_station_dump(result.stdout)
        except (FileNotFoundError, subprocess.TimeoutExpired, Exception):
            pass
        return []
    
    def get_firewall_rules(self) -> List[FirewallRule]:
        """
        Get active UFW firewall rules.
        
        Returns:
            List of FirewallRule objects
        """
        try:
            result = self.command_runner(
                [self.ufw_bin, "status"],
                capture_output=True,
                text=True,
                timeout=5
            )
            if result.returncode == 0:
                return parse_ufw_status(result.stdout)
        except (FileNotFoundError, subprocess.TimeoutExpired, Exception):
            pass
        return []


def parse_nmcli_connection_show(output: str) -> List[NetworkProfile]:
    """
    Parse nmcli connection show output (detailed format).
    
    Args:
        output: stdout from 'nmcli connection show'
    
    Returns:
        List of NetworkProfile objects
    """
    profiles = []
    current_profile = {}
    
    lines = output.strip().split('\n')
    
    for i, line in enumerate(lines):
        line = line.strip()
        
        if not line:
            # Empty line marks end of profile
            if current_profile and 'connection.id' in current_profile:
                profiles.append(NetworkProfile(
                    name=current_profile.get('connection.id', ''),
                    interface=current_profile.get('connection.interface-name', ''),
                    type=current_profile.get('connection.type', ''),
                    uuid=current_profile.get('connection.uuid'),
                    autoconnect=current_profile.get('connection.autoconnect', '').lower() == 'yes'
                ))
            current_profile = {}
            continue
        
        if ':' not in line:
            continue
        
        key, value = line.split(':', 1)
        key = key.strip()
        value = value.strip()
        current_profile[key] = value
    
    # Don't forget the last profile if the file doesn't end with an empty line
    if current_profile and 'connection.id' in current_profile:
        profiles.append(NetworkProfile(
            name=current_profile.get('connection.id', ''),
            interface=current_profile.get('connection.interface-name', ''),
            type=current_profile.get('connection.type', ''),
            uuid=current_profile.get('connection.uuid'),
            autoconnect=current_profile.get('connection.autoconnect', '').lower() == 'yes'
        ))
    
    return profiles


def parse_nmcli_connection_list(output: str) -> List[NetworkProfile]:
    """
    Parse nmcli -t connection show output (terse format: NAME:TYPE:DEVICE).
    
    Args:
        output: stdout from 'nmcli -t -f NAME,TYPE,DEVICE connection show'
    
    Returns:
        List of NetworkProfile objects
    """
    profiles = []
    
    for line in output.strip().split('\n'):
        if not line.strip():
            continue
        
        # Format: name:type:device
        parts = line.split(':')
        if len(parts) >= 3:
            profiles.append(NetworkProfile(
                name=parts[0].strip(),
                type=parts[1].strip(),
                interface=parts[2].strip()
            ))
    
    return profiles


def parse_iw_station_dump(output: str) -> List[WifiClient]:
    """
    Parse iw dev <interface> station dump output into client records.
    
    Args:
        output: stdout from 'iw dev <if> station dump'
    
    Returns:
        List of WifiClient records
    """
    clients = []
    current_mac = None
    client_data = {}
    
    for line in output.strip().split('\n'):
        line = line.strip()
        
        if not line:
            continue
        
        # Station MAC address line: "Station aa:bb:cc:dd:ee:ff (on wlan0)"
        if line.startswith('Station '):
            if current_mac and client_data:
                clients.append(WifiClient(
                    mac=current_mac,
                    signal_dbm=client_data.get('signal_dbm', 0),
                    rx_bitrate=client_data.get('rx_bitrate'),
                    tx_bitrate=client_data.get('tx_bitrate'),
                    inactive_ms=client_data.get('inactive_ms')
                ))
            
            match = re.search(r'Station ([\da-f:]+)', line)
            if match:
                current_mac = match.group(1)
                client_data = {}
        
        # Parse various iw fields
        elif 'signal' in line.lower():
            # "signal: -45 [-46, -44] dBm"
            match = re.search(r'signal:?\s*(-?\d+)', line)
            if match:
                client_data['signal_dbm'] = int(match.group(1))
        
        elif 'rx bitrate' in line.lower():
            # "rx bitrate: 54.0 Mbit/s"
            match = re.search(r'rx bitrate:?\s*([0-9.]+\s*\w+/s)', line)
            if match:
                client_data['rx_bitrate'] = match.group(1)
        
        elif 'tx bitrate' in line.lower():
            # "tx bitrate: 36.0 Mbit/s"
            match = re.search(r'tx bitrate:?\s*([0-9.]+\s*\w+/s)', line)
            if match:
                client_data['tx_bitrate'] = match.group(1)
        
        elif 'inactive' in line.lower():
            # "inactive time: 1234 ms"
            match = re.search(r'inactive time:?\s*(\d+)', line)
            if match:
                client_data['inactive_ms'] = int(match.group(1))
    
    # Add last client
    if current_mac and client_data:
        clients.append(WifiClient(
            mac=current_mac,
            signal_dbm=client_data.get('signal_dbm', 0),
            rx_bitrate=client_data.get('rx_bitrate'),
            tx_bitrate=client_data.get('tx_bitrate'),
            inactive_ms=client_data.get('inactive_ms')
        ))
    
    return clients


def parse_ufw_status(output: str) -> List[FirewallRule]:
    """
    Parse ufw status output into rule records.
    
    Args:
        output: stdout from 'ufw status'
    
    Returns:
        List of FirewallRule objects
    """
    rules = []
    
    lines = output.strip().split('\n')
    in_rules = False
    
    for line in lines:
        line = line.strip()
        
        if not line or line.startswith('-'):
            in_rules = True
            continue
        
        if not in_rules:
            continue
        
        # Format: "port/protocol  ALLOW/DENY/REJECT  Anywhere"
        # or "port/protocol  ALLOW/DENY/REJECT  port/protocol"
        parts = line.split()
        
        if len(parts) < 2:
            continue
        
        port_proto = parts[0]
        action = parts[1].lower()
        
        # Parse port/protocol. ufw prints a range as "47998:48000/udp".
        if '/' in port_proto:
            port_str, protocol = port_proto.rsplit('/', 1)
            start_text, separator, end_text = port_str.partition(':')
            try:
                port = int(start_text)
                port_end = int(end_text) if separator else None
            except ValueError:
                continue
            # Assume 'in' direction for listed rules
            rules.append(FirewallRule(
                action=action,
                protocol=protocol,
                port=port,
                direction='in',
                port_end=port_end,
            ))
    
    return rules
