"""Pure parsing functions for detecting candidate connections from command output.

No I/O operations; all functions take string inputs only.
Detects USB-C/ethernet/wifi candidates with ranking based on connection type and
whether IPv4 is available.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Optional
import re

from app.core.connection import ConnectionKind


@dataclass
class CandidateConnection:
    """A candidate connection detected from system state."""
    kind: ConnectionKind
    interface: str
    address: Optional[str] = None  # IPv4 address if detected
    score: int = 0  # Ranking score: higher = better
    reason: str = ""  # Human-readable reason for detection


def detect_candidates_from_device_status(
    nmcli_output: str,
    ip_output: str,
    iw_output: str,
    sysfs_vendor: str,
) -> list[CandidateConnection]:
    """
    Detect all candidate connections from injected command output.
    
    Args:
        nmcli_output: stdout from 'nmcli device show' or similar
        ip_output: stdout from 'ip addr show' or similar
        iw_output: stdout from 'iw' commands (station dump, link, etc.)
        sysfs_vendor: vendor/device info from /sys/bus/usb or similar
    
    Returns:
        list[CandidateConnection] sorted by score (highest first)
        
    Scoring rules:
        - USB_NCM with IPv4: 100
        - USB_NCM without IPv4: 80
        - ETHERNET with IPv4: 70
        - ETHERNET without IPv4: 50
        - Other with IPv4: 30
        - Other without IPv4: 10
    """
    candidates = []
    
    # Build IP address map from ip output: interface -> IPv4
    ip_map = _parse_ip_addr_output(ip_output)
    
    # Detect USB-C/USB_NCM interfaces (highest priority)
    usb_candidates = _detect_usb_ncm(nmcli_output, ip_map, sysfs_vendor)
    candidates.extend(usb_candidates)
    
    # Detect Ethernet interfaces
    ethernet_candidates = _detect_ethernet(nmcli_output, ip_map)
    candidates.extend(ethernet_candidates)
    
    # Detect WiFi/Hotspot
    wifi_candidates = _detect_wifi(nmcli_output, iw_output, ip_map)
    candidates.extend(wifi_candidates)
    
    # Sort by score descending
    candidates.sort(key=lambda c: c.score, reverse=True)
    
    return candidates


def _parse_ip_addr_output(output: str) -> dict[str, str | None]:
    """
    Parse 'ip addr show' output to map interface -> IPv4 address.
    
    Args:
        output: stdout from 'ip addr show'
    
    Returns:
        dict mapping interface names to IPv4 address (or None if not found)
    """
    ip_map = {}
    current_interface = None
    
    for line in output.strip().split('\n'):
        # Lines like "1: lo: <LOOPBACK,UP,LOWER_UP>"
        match = re.match(r'^\d+:\s+(\S+):', line)
        if match:
            current_interface = match.group(1)
            ip_map[current_interface] = None
        
        # Lines like "    inet 192.168.42.1/24 brd 192.168.42.255 scope global"
        elif current_interface and 'inet ' in line and not 'inet6' in line:
            match = re.search(r'inet\s+(\S+)', line)
            if match:
                addr_with_mask = match.group(1)
                # Extract just the IP without /24
                ip_addr = addr_with_mask.split('/')[0]
                ip_map[current_interface] = ip_addr
    
    return ip_map


def _detect_usb_ncm(
    nmcli_output: str,
    ip_map: Mapping[str, str | None],
    sysfs_vendor: str,
) -> list[CandidateConnection]:
    """
    Detect USB-C NCM connections from nmcli output.
    
    USB interfaces typically have names like enp0s20f0u1u1 or usb0, and
    can be identified by vendor info or naming conventions.
    """
    candidates = []
    devices = _parse_nmcli_devices(nmcli_output)
    
    for interface, props in devices.items():
        # Check if this looks like a USB interface
        if _is_usb_interface(interface, props, sysfs_vendor):
            address = ip_map.get(interface)
            has_ipv4 = address is not None
            
            score = 100 if has_ipv4 else 80
            reason = (
                f"USB-C NCM on {interface}"
                + (f" with IPv4 {address}" if has_ipv4 else " (no IP yet)")
            )
            
            candidates.append(CandidateConnection(
                kind=ConnectionKind.USB_NCM,
                interface=interface,
                address=address,
                score=score,
                reason=reason,
            ))
    
    return candidates


def _is_usb_interface(
    interface: str,
    props: Mapping[str, str],
    sysfs_vendor: str,
) -> bool:
    """
    Determine if an interface is a USB device.
    
    Heuristics:
    - Interface name contains 'usb' or matches USB naming patterns (enp0s20f0u*)
    - TYPE is 'ethernet' (NCM appears as ethernet)
    - Vendor info contains USB identifiers
    """
    # Check interface name patterns
    if 'usb' in interface.lower():
        return True
    
    # USB naming: enp0s20f0u1u1 (EnumeratePort0, Slot20, Function0, Usb1, Usb1)
    if re.match(r'^enp\d+s\d+f\d+u\d+', interface):
        return True
    
    # Check if TYPE is ethernet (USB NCM appears as ethernet)
    device_type = props.get('GENERAL.TYPE', '').lower()
    if device_type == 'ethernet':
        # Check hardware info for USB
        hwaddr = props.get('GENERAL.HWADDR', '')
        driver = props.get('GENERAL.DRIVER', '')
        
        # If sysfs indicates USB, consider this USB
        if 'usb' in sysfs_vendor.lower() or 'cdc_ncm' in driver.lower():
            return True
    
    return False


def _detect_ethernet(
    nmcli_output: str,
    ip_map: Mapping[str, str | None],
) -> list[CandidateConnection]:
    """
    Detect ethernet connections from nmcli output.
    Excludes USB interfaces which are handled separately.
    """
    candidates = []
    devices = _parse_nmcli_devices(nmcli_output)
    
    for interface, props in devices.items():
        device_type = props.get('GENERAL.TYPE', '').lower()
        
        # Ethernet but not USB
        if device_type == 'ethernet' and not _is_usb_interface(interface, props, ''):
            # Check carrier status if available
            carrier = props.get('WIRED-PROPERTIES.CARRIER', '').lower()
            if carrier and carrier != 'on':
                continue  # Skip disconnected ethernet
            
            address = ip_map.get(interface)
            has_ipv4 = address is not None
            
            score = 70 if has_ipv4 else 50
            reason = (
                f"Ethernet on {interface}"
                + (f" with IPv4 {address}" if has_ipv4 else " (no IP yet)")
            )
            
            candidates.append(CandidateConnection(
                kind=ConnectionKind.ETHERNET,
                interface=interface,
                address=address,
                score=score,
                reason=reason,
            ))
    
    return candidates


def _detect_wifi(
    nmcli_output: str,
    iw_output: str,
    ip_map: Mapping[str, str | None],
) -> list[CandidateConnection]:
    """
    Detect WiFi/hotspot connections.
    Lower priority than wired connections.
    """
    candidates = []
    devices = _parse_nmcli_devices(nmcli_output)
    
    for interface, props in devices.items():
        device_type = props.get('GENERAL.TYPE', '').lower()
        
        if device_type == 'wifi':
            # Extract SSID if available
            ssid = props.get('WIFI-PROPERTIES.SSID', '')
            
            # Check connection state
            state = props.get('GENERAL.STATE', '').lower()
            if 'disconnected' in state:
                continue
            
            address = ip_map.get(interface)
            has_ipv4 = address is not None
            
            # Determine connection kind
            # Hotspot if connected and can determine it's a hotspot
            kind = ConnectionKind.EXISTING_NETWORK
            if _is_hotspot(interface, props, iw_output):
                kind = ConnectionKind.HOTSPOT
            
            score = 30 if has_ipv4 else 10
            reason = (
                f"{kind.value} on {interface}"
                + (f" (SSID: {ssid})" if ssid else "")
                + (f" with IPv4 {address}" if has_ipv4 else " (no IP)")
            )
            
            candidates.append(CandidateConnection(
                kind=kind,
                interface=interface,
                address=address,
                score=score,
                reason=reason,
            ))
    
    return candidates


def _is_hotspot(interface: str, props: Mapping[str, str], iw_output: str) -> bool:
    """
    Determine if a WiFi interface is a hotspot (AP mode) vs client mode.
    
    Heuristics:
    - Check iw output for interface type (AP vs client/station)
    - Device SSID often starts with device name in hotspot mode
    """
    # Check iw output for AP mode
    if f'type AP' in iw_output or f'type master' in iw_output:
        return True
    
    # Check interface name (hotspot often uses 'ap0', 'wlan0-ap', etc.)
    if 'ap' in interface.lower():
        return True
    
    return False


def _parse_nmcli_devices(output: str) -> dict[str, dict[str, str]]:
    """
    Parse nmcli device output into structured format.
    
    Format: "KEY: value" lines, with GENERAL.DEVICE as section header.
    
    Returns:
        dict mapping interface names to property dicts
    """
    devices = {}
    current_device = None
    
    for line in output.strip().split('\n'):
        line = line.rstrip()
        
        if not line.strip():
            continue
        
        # Device header: "GENERAL.DEVICE:         eth0"
        if line.startswith('GENERAL.DEVICE:'):
            current_device = line.split(':', 1)[1].strip()
            if current_device:
                devices[current_device] = {}
        
        # Property line: "GENERAL.TYPE:           ethernet"
        elif current_device and ':' in line:
            key, value = line.split(':', 1)
            key = key.strip()
            value = value.strip()
            devices[current_device][key] = value
    
    return devices
