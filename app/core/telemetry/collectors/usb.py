"""Report the USB link each connected device actually negotiated.

The kernel already knows this: every USB device exposes its declared USB version and
the speed it negotiated in sysfs. We read those and report them. No inference beyond
what the numbers support, which is why the verdict below never claims to identify a
cable when a port produces an identical result.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Dict, List, Optional

# Speeds the kernel reports in /sys/bus/usb/devices/<dev>/speed, in Mb/s.
USB2_MAX = 480
USB3_MAX = 5000

# A device whose declared version is 3.x or higher but which negotiated 480 Mb/s has
# fallen back somewhere between the device and the host.
_MISMATCH_SPEED = USB2_MAX


@dataclass
class UsbDevice:
    """One USB device as the kernel describes it."""

    bus_id: str
    vendor_id: Optional[str]
    product_id: Optional[str]
    name: Optional[str]
    speed_mbps: Optional[int]
    usb_version: Optional[str]
    max_power_ma: Optional[int]
    verdict: str
    reason: str


def _read(root: Path, name: str) -> Optional[str]:
    try:
        return (root / name).read_text().strip()
    except OSError:
        return None


def _to_int(value: Optional[str]) -> Optional[int]:
    if not value:
        return None
    try:
        return int(value)
    except ValueError:
        try:
            return int(float(value))
        except ValueError:
            return None


def _version_major(version: Optional[str]) -> Optional[int]:
    if not version:
        return None
    head = version.split(".")[0]
    try:
        return int(head)
    except ValueError:
        return None


def classify(speed_mbps: Optional[int], usb_version: Optional[str]) -> tuple[str, str]:
    """Return (verdict, reason) for one device.

    Only two things are knowable from sysfs: the speed that was negotiated, and the
    speed the device is capable of. Which link component caused a fallback is not
    knowable, so the reason never names one.
    """
    if speed_mbps is None or usb_version is None:
        return "unknown", "The system did not report this device's speed or USB version."

    major = _version_major(usb_version)
    if major is None:
        return "unknown", f"Unrecognised USB version '{usb_version}'."

    if major >= 3 and speed_mbps <= _MISMATCH_SPEED:
        return (
            "slower_than_device",
            f"The device supports USB {usb_version} but this link runs at "
            f"{speed_mbps} Mb/s. A USB 2 cable or a USB 2 port produces the same "
            f"result, so software cannot tell you which one to replace.",
        )

    if major >= 3 and speed_mbps >= USB3_MAX:
        return "full", f"Running at USB 3 speed ({speed_mbps} Mb/s)."

    if major < 3 and speed_mbps <= _MISMATCH_SPEED:
        return "full", f"Running at USB {usb_version} speed ({speed_mbps} Mb/s), as expected."

    return "unknown", f"Unusual combination: USB {usb_version} at {speed_mbps} Mb/s."


def scan(sysfs_root: Path = Path("/sys/bus/usb/devices")) -> List[UsbDevice]:
    """Return every non-hub USB device the system currently shows."""
    devices: List[UsbDevice] = []
    try:
        entries = sorted(sysfs_root.iterdir())
    except OSError:
        return devices

    for entry in entries:
        if not entry.is_dir():
            continue
        vendor = _read(entry, "idVendor")
        if not vendor:
            continue
        # Hubs report class 09 and carry no product identity worth showing.
        if _read(entry, "bDeviceClass") == "09":
            continue

        speed = _to_int(_read(entry, "speed"))
        version = _read(entry, "version")
        verdict, reason = classify(speed, version)
        devices.append(
            UsbDevice(
                bus_id=entry.name,
                vendor_id=vendor,
                product_id=_read(entry, "idProduct"),
                name=_read(entry, "product"),
                speed_mbps=speed,
                usb_version=version,
                max_power_ma=_to_int(_read(entry, "bMaxPower")),
                verdict=verdict,
                reason=reason,
            )
        )

    return devices


def as_payload(sysfs_root: Path = Path("/sys/bus/usb/devices")) -> Dict[str, object]:
    """Shape the scan for the state payload."""
    devices = [asdict(d) for d in scan(sysfs_root)]
    return {
        "devices": devices,
        "unavailable_reason": None if devices else "No USB device is attached.",
    }
