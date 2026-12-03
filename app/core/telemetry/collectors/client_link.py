"""Report the link between the host and each connected client.

Three numbers matter for a client link, and they answer different questions:

  negotiated  what the link agreed to (Wi-Fi PHY rate, USB bus speed, Ethernet rate)
  measured    what is actually moving right now, from interface counters
  link type   which ceiling applies before anything is tested

Nothing here is device-specific. A Wi-Fi client is a station, a USB client is a gadget
interface, a wired client is a neighbour on the Ethernet segment. No vendor names, no
per-device presets.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Callable, Dict, List, Optional

_RATE_RE = re.compile(r"(tx|rx)\s+bitrate:\s*([\d.]+)\s*(MBit/s|GBit/s)", re.IGNORECASE)
_STATION_RE = re.compile(r"^Station\s+([0-9a-f:]{17})", re.IGNORECASE)
_SPEED_RE = re.compile(r"^\s*Speed:\s*(\d+)\s*Mb/s", re.MULTILINE)


@dataclass
class ClientLink:
    """One client link as the system describes it."""

    interface: str
    link_type: str                 # usb | wifi | ethernet | unknown
    client: Optional[str]          # station MAC, USB device name, or wired peer
    negotiated_rx_mbps: Optional[float]
    negotiated_tx_mbps: Optional[float]
    measured_rx_mbps: Optional[float]
    measured_tx_mbps: Optional[float]
    detail: str                    # short human-readable line
    reason: Optional[str] = None   # why a value is missing, when it is
    device: Optional[str] = None   # product string the device reports, when it has one


def parse_station_bitrates(output: str) -> List[Dict[str, object]]:
    """Pull per-station negotiated rates out of `iw dev <if> station dump`."""
    stations: List[Dict[str, object]] = []
    current: Optional[Dict[str, object]] = None
    for line in output.splitlines():
        match = _STATION_RE.match(line.strip())
        if match:
            current = {"mac": match.group(1).lower(), "rx_mbps": None, "tx_mbps": None}
            stations.append(current)
            continue
        if current is None:
            continue
        rate = _RATE_RE.search(line)
        if rate:
            value = float(rate.group(2))
            if rate.group(3).lower() == "gbit/s":
                value *= 1000
            key = "tx_mbps" if rate.group(1).lower() == "tx" else "rx_mbps"
            # The station dump repeats bitrates per chain; keep the highest seen.
            existing = current.get(key)
            if existing is None or value > float(existing):
                current[key] = value
    return stations


def parse_ethtool_speed(output: str) -> Optional[int]:
    match = _SPEED_RE.search(output)
    return int(match.group(1)) if match else None


def _usb_device(sysfs_root: Path, interface: str) -> Optional[Path]:
    """The USB *device* behind a gadget interface.

    /sys/class/net/<if>/device resolves to the USB *interface* (…/3-3:5.2), which carries
    no speed or product string. Those live one directory up, on the device itself.
    """
    try:
        device = Path(os.path.realpath(Path(sysfs_root) / interface / "device"))
    except OSError:
        return None
    if not device.exists():
        return None
    if ":" in device.name and device.parent.exists():
        return device.parent
    return device


def _usb_attr(device: Path, name: str) -> str:
    try:
        return (device / name).read_text().strip()
    except OSError:
        return ""


def usb_bus_speed(sysfs_root: Path, interface: str) -> Optional[int]:
    """Bus speed for a USB gadget interface, read from its device's sysfs entry."""
    device = _usb_device(sysfs_root, interface)
    if device is None:
        return None
    for node in (device, *list(device.parents)[:2]):
        try:
            return int(float((node / "speed").read_text().strip()))
        except (OSError, ValueError):
            continue
    return None


def usb_identity(interface: str, sysfs_root: Path = Path("/sys/class/net")) -> Dict[str, object]:
    """Which USB device this interface belongs to, and which function of it.

    A gadget can publish several CDC-NCM functions per configuration: one carries the
    client's traffic, another is a private device channel that never takes an address.
    They share one USB device, so the device path identifies the client and the function
    number breaks the tie.
    """
    try:
        device = Path(os.path.realpath(Path(sysfs_root) / interface / "device"))
    except OSError:
        return {"device": "", "number": 99}
    number = 99
    name = device.name
    if ":" in name:
        try:
            number = int(name.split(":", 1)[1].split(".")[-1])
        except ValueError:
            number = 99
    return {"device": str(device.parent), "number": number}


def usb_generation(speed: Optional[int]) -> str:
    """Name the USB generation a bus speed implies.

    The speed is the fact; the generation is what the user is looking for. A 480 Mb/s link
    is USB 2.0 whatever the cable claims.
    """
    if not speed:
        return ""
    if speed <= 12:
        return "USB 1.1"
    if speed <= 480:
        return "USB 2.0"
    if speed <= 5000:
        return "USB 3.2 Gen 1 (5 Gb/s)"
    if speed <= 10000:
        return "USB 3.2 Gen 2 (10 Gb/s)"
    return "USB 3.2 Gen 2x2 (20 Gb/s)"



def usb_summary(interface: str, sysfs_root: Path = Path("/sys/class/net")) -> Dict[str, object]:
    """Speed, generation and product name for one USB link. sysfs only, no subprocess."""
    speed = usb_bus_speed(sysfs_root, interface)
    device_dir = _usb_device(sysfs_root, interface)
    product = _usb_attr(device_dir, "product") if device_dir else ""
    generation = usb_generation(speed)
    if speed and generation:
        detail = f"{generation} at {speed} Mb/s"
    elif speed:
        detail = f"USB at {speed} Mb/s"
    else:
        detail = "USB bus speed unavailable"
    if product:
        detail += f" ({product})"
    return {"speed_mbps": speed, "generation": generation,
            "device": product or None, "detail": detail}


def build(
    interface: str,
    link_type: str,
    *,
    station_output: Callable[[str], str],
    ethtool_output: Callable[[str], str],
    sysfs_root: Path = Path("/sys/class/net"),
    measured: Optional[Dict[str, Optional[float]]] = None,
) -> List[ClientLink]:
    """Build one entry per client found on this interface.

    Every reader is injected so tests never touch the running system.
    """
    measured = measured or {}
    links: List[ClientLink] = []

    if link_type == "wifi":
        text = station_output(interface) or ""
        stations = parse_station_bitrates(text)
        if not stations:
            return [ClientLink(interface, "wifi", None, None, None,
                               measured.get("rx_mbps"), measured.get("tx_mbps"),
                               "No client is associated with this Wi-Fi interface.",
                               "No associated station")]
        for station in stations:
            links.append(ClientLink(
                interface=interface,
                link_type="wifi",
                client=str(station["mac"]),
                negotiated_rx_mbps=_as_float(station.get("rx_mbps")),
                negotiated_tx_mbps=_as_float(station.get("tx_mbps")),
                measured_rx_mbps=measured.get("rx_mbps"),
                measured_tx_mbps=measured.get("tx_mbps"),
                detail=_describe(interface, "Wi-Fi", _as_float(station.get("rx_mbps")), _as_float(station.get("tx_mbps"))),
            ))
        return links

    if link_type == "usb":
        speed = usb_bus_speed(sysfs_root, interface)
        generation = usb_generation(speed)
        device = _usb_device(sysfs_root, interface)
        product = _usb_attr(device, "product") if device else ""
        reason = None if speed else "The USB bus speed could not be read for this interface."
        if speed and generation:
            detail = f"{interface}: {generation} at {speed} Mb/s"
        elif speed:
            detail = f"{interface}: USB bus at {speed} Mb/s"
        else:
            detail = f"{interface}: USB bus speed unavailable"
        if product:
            detail += f" ({product})"
        links.append(ClientLink(
            interface=interface,
            link_type="usb",
            client=None,
            negotiated_rx_mbps=float(speed) if speed else None,
            negotiated_tx_mbps=float(speed) if speed else None,
            measured_rx_mbps=measured.get("rx_mbps"),
            measured_tx_mbps=measured.get("tx_mbps"),
            detail=detail,
            reason=reason,
            device=product or None,
        ))
        return links

    if link_type == "ethernet":
        speed = parse_ethtool_speed(ethtool_output(interface) or "")
        links.append(ClientLink(
            interface=interface,
            link_type="ethernet",
            client=None,
            negotiated_rx_mbps=float(speed) if speed else None,
            negotiated_tx_mbps=float(speed) if speed else None,
            measured_rx_mbps=measured.get("rx_mbps"),
            measured_tx_mbps=measured.get("tx_mbps"),
            detail=(f"{interface}: Ethernet at {speed} Mb/s" if speed
                    else f"{interface}: Ethernet speed unavailable"),
            reason=None if speed else "No negotiated Ethernet speed was reported.",
        ))
        return links

    links.append(ClientLink(
        interface=interface, link_type="unknown", client=None,
        negotiated_rx_mbps=None, negotiated_tx_mbps=None,
        measured_rx_mbps=measured.get("rx_mbps"), measured_tx_mbps=measured.get("tx_mbps"),
        detail=f"{interface}: link type not recognised",
        reason="This interface is not a recognised client link.",
    ))
    return links


def _as_float(value: object) -> Optional[float]:
    return float(value) if isinstance(value, (int, float)) else None


def collect(interfaces: List[tuple]) -> List[ClientLink]:
    """Real-system entry point. `interfaces` is [(name, link_type), ...].

    Kept separate from build() so tests never shell out.
    """
    import subprocess

    def station_output(interface: str) -> str:
        try:
            return subprocess.run(["iw", "dev", interface, "station", "dump"],
                                  capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return ""

    def ethtool_output(interface: str) -> str:
        try:
            return subprocess.run(["ethtool", interface],
                                  capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return ""

    links: List[ClientLink] = []
    for name, kind in interfaces:
        links.extend(build(name, kind, station_output=station_output,
                           ethtool_output=ethtool_output))
    return links


def _describe(interface: str, kind: str, rx: Optional[float], tx: Optional[float]) -> str:
    if rx is None and tx is None:
        return f"{interface}: {kind} link, no negotiated rate reported"
    # In `iw station dump`, rx is what the AP receives FROM the client and tx is what
    # it sends TO the client. Getting this backwards misreports the direction of every
    # link, so the labels are stated explicitly here.
    parts = []
    if tx is not None:
        parts.append(f"{tx:.0f} Mb/s to client")
    if rx is not None:
        parts.append(f"{rx:.0f} Mb/s from client")
    return f"{interface}: {kind} link, " + ", ".join(parts)


def as_payload(links: List[ClientLink]) -> Dict[str, object]:
    return {
        "links": [asdict(link) for link in links],
        "unavailable_reason": None if links else "No client link is present.",
    }
