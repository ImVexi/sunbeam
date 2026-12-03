"""Connection detection: USB-C NCM, ethernet, hotspot, existing network."""

from dataclasses import dataclass
from enum import Enum
from typing import Optional


class ConnectionKind(Enum):
    """Type of connection available."""
    USB_NCM = "usb_ncm"           # USB-C Network Control Model
    ETHERNET = "ethernet"         # Wired ethernet
    HOTSPOT = "hotspot"           # Device hotspot
    EXISTING_NETWORK = "existing" # Already on same network
    UNKNOWN = "unknown"


@dataclass
class Connection:
    """Uniform representation of a connection state."""
    kind: ConnectionKind
    interface: Optional[str] = None  # e.g., 'enp0s20f0u1u1' or 'eth0'
    ip: Optional[str] = None         # Local IP if assigned
    gateway: Optional[str] = None    # Gateway IP if available
    quality: Optional[float] = None  # Signal quality 0-100 or None
    mtu: Optional[int] = None        # MTU size if relevant


def detect_connection() -> Connection:
    """
    Detect available connection to iPad.
    
    Returns the best available connection in priority order:
    1. USB-C NCM
    2. Ethernet
    3. Hotspot
    4. Existing network
    5. Unknown
    
    This is a stub that always returns UNKNOWN.
    """
    # TODO: Implement detection via nmcli, ip command parsing, etc.
    return Connection(kind=ConnectionKind.UNKNOWN)


def parse_nmcli_device_list(output: str) -> dict:
    """
    Parse nmcli device output to extract connection info.
    
    Args:
        output: stdout from 'nmcli device show'
    
    Returns:
        dict mapping interface names to connection details
    """
    devices = {}
    current_device = None
    
    for line in output.strip().split('\n'):
        if not line.strip():
            continue
        
        if line.startswith('GENERAL.DEVICE:'):
            current_device = line.split(':', 1)[1].strip()
            if current_device:
                devices[current_device] = {}
        elif current_device and ':' in line:
            key, value = line.split(':', 1)
            key = key.strip()
            value = value.strip()
            devices[current_device][key] = value
    
    return devices
