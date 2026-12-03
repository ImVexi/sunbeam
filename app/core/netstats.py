"""Collect per-interface network statistics from procfs/sysfs.

Every file read is injected so tests never touch the real system. Statistics include
RX/TX bytes and bitrates. The default-route interface is marked "in-use"; others
carrying traffic are "idle"; down or no-carrier are "unavailable". Each interface is
typed by its name (ethernet, wifi, usb, hotspot, unknown).
"""

from __future__ import annotations

import re

from typing import Callable, Optional
from dataclasses import dataclass


@dataclass(frozen=True)
class InterfaceStats:
    """Network statistics for a single interface."""
    interface: str
    kind: str  # "ethernet", "wifi", "usb", "hotspot", "unknown"
    name: str  # Human label: "USB ethernet", "Wi-Fi", "USB tether", "Hotspot"
    state: str  # "in-use", "idle", "unavailable"
    ip: Optional[str]
    rx_bps: float  # Bits per second
    tx_bps: float  # Bits per second
    rx_total: int  # Total bytes
    tx_total: int  # Total bytes


_NCM_INTERFACE = re.compile(r"^en\w*u\d+c\d+i\d+$")


def _infer_kind(interface: str, is_ap: bool = False) -> tuple[str, str]:
    """Infer interface kind and human name from interface name.

    Args:
        interface: Interface name (e.g. "enp0s20f0u2c2", "wlan0", "usb0")
        is_ap: True if this interface is running as a hotspot

    Returns:
        (kind, name) tuple
    """
    if is_ap:
        return ("hotspot", "Hotspot")
    
    if interface.startswith("wl"):
        return ("wifi", "Wi-Fi")
    
    if interface.startswith("usb"):
        return ("usb", "USB tether")
    
    if interface.startswith("eth"):
        return ("ethernet", "Ethernet")
    
    if interface.startswith("en"):
        # CDC-NCM composite functions end in an interface index: ...u3c5i2.
        # That is the iPad's data link (usbmuxd mode 3), not a USB dock.
        if _NCM_INTERFACE.match(interface):
            return ("usb", "iPad USB")
        # A dock's jack and a built-in port do the same job; label by function, not by bus.
        return ("ethernet", "Ethernet")
    
    return ("unknown", interface)


def _parse_route_table(read_text: Callable[[str], str]) -> str:
    """Parse /proc/net/route to find the default-route interface.

    Returns the interface name carrying 0.0.0.0, or empty string if none found.
    """
    try:
        content = read_text("/proc/net/route")
    except (OSError, FileNotFoundError):
        return ""
    
    for line in content.splitlines()[1:]:  # Skip header
        parts = line.split()
        if len(parts) < 2:
            continue
        iface = parts[0]
        dest = parts[1]
        if dest == "00000000":  # 0.0.0.0 in hex
            return iface
    
    return ""


def _safe_read_int(read_text: Callable[[str], str], path: str, default: int = 0) -> int:
    """Safely read and parse an integer from a file, returning default on error."""
    try:
        return int(read_text(path).strip())
    except (OSError, ValueError, FileNotFoundError):
        return default


def _safe_read_str(read_text: Callable[[str], str], path: str, default: str = "") -> str:
    """Safely read a string from a file, returning default on error."""
    try:
        return read_text(path).strip()
    except (OSError, FileNotFoundError):
        return default


def build_connections(
    read_text: Callable[[str], str],
    interfaces: list[str],
    now: float,
    previous: Optional[dict] = None,
    ap_interface: Optional[str] = None,
) -> tuple[list[dict], dict]:
    """Collect per-interface network statistics from procfs/sysfs.

    Args:
        read_text: Callable to read file contents (injected for testability)
        interfaces: List of interface names to collect stats for
        now: Current timestamp (seconds since epoch)
        previous: Previous snapshot dict (from prior call) for rate calculation
        ap_interface: Interface name running as AP (hotspot), if any

    Returns:
        (connections_list, snapshot_dict) where snapshot is used as previous
        on the next call for rate delta calculation
    """
    previous = previous or {}
    snapshot = {}
    connections = []
    default_iface = _parse_route_table(read_text)
    
    for iface in interfaces:
        kind, name = _infer_kind(iface, is_ap=(iface == ap_interface))
        
        # Determine state
        operstate = _safe_read_str(read_text, f"/sys/class/net/{iface}/operstate", "unknown")
        carrier = _safe_read_int(read_text, f"/sys/class/net/{iface}/carrier", -1)
        
        if operstate not in ("up", "unknown"):
            state = "unavailable"
        elif carrier == 0:
            state = "unavailable"
        elif iface == default_iface:
            state = "in-use"
        else:
            state = "idle"
        
        # Read counters
        rx_bytes = _safe_read_int(read_text, f"/sys/class/net/{iface}/statistics/rx_bytes", 0)
        tx_bytes = _safe_read_int(read_text, f"/sys/class/net/{iface}/statistics/tx_bytes", 0)
        
        # Calculate rates
        rx_bps = 0.0
        tx_bps = 0.0
        
        prev_entry = previous.get(iface, {})
        prev_rx = prev_entry.get("rx_bytes", 0)
        prev_tx = prev_entry.get("tx_bytes", 0)
        prev_time = prev_entry.get("time")
        
        if prev_time is not None and now > prev_time:
            delta_time = now - prev_time
            # Guard against counter resets
            rx_delta = max(0, rx_bytes - prev_rx)
            tx_delta = max(0, tx_bytes - prev_tx)
            rx_bps = (rx_delta * 8) / delta_time
            tx_bps = (tx_delta * 8) / delta_time
        
        # Read IP address
        ip = _safe_read_str(read_text, f"/sys/class/net/{iface}/address", "")
        
        # Build entry and snapshot
        entry = {
            "interface": iface,
            "kind": kind,
            "name": name,
            "state": state,
            "ip": ip if ip else None,
            "rx_bps": round(rx_bps, 2),
            "tx_bps": round(tx_bps, 2),
            "rx_total": rx_bytes,
            "tx_total": tx_bytes,
        }
        connections.append(entry)
        
        snapshot[iface] = {
            "rx_bytes": rx_bytes,
            "tx_bytes": tx_bytes,
            "time": now,
        }
    
    return (connections, snapshot)


def format_rate(bits_per_second: float) -> str:
    """Format bits per second as human-readable string.

    Examples:
        0 bps, 840 kbps, 94.2 Mbps, 1.2 Gbps
    """
    if bits_per_second < 1000:
        return f"{int(bits_per_second)} bps"
    
    if bits_per_second < 1_000_000:
        kbps = bits_per_second / 1000
        if kbps < 10:
            return f"{kbps:.1f} kbps"
        return f"{int(kbps)} kbps"
    
    if bits_per_second < 1_000_000_000:
        mbps = bits_per_second / 1_000_000
        # Format with decimal unless it's a whole number >= 10
        if mbps >= 10 and mbps == int(mbps):
            return f"{int(mbps)} Mbps"
        # For values near the boundary, use int format to avoid rounding up
        if mbps >= 999:
            return f"{int(mbps)} Mbps"
        return f"{mbps:.1f} Mbps"
    
    gbps = bits_per_second / 1_000_000_000
    return f"{gbps:.1f} Gbps"
