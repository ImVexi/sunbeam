"""Decide which band, channel and width a hotspot can actually use here.

Pure decisions, no side effects: give it the detected capabilities and the requested
settings, get back a plan plus the reasons behind it. Everything the UI shows as
disabled or explained comes from this file, so the rules live in one testable place.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Dict, List, Optional

from app.core import netcaps

SECURITY_CHOICES = {
    "wpa2": "WPA2 (AES)",
    "wpa3": "WPA3 (SAE)",
    "wpa2wpa3": "WPA2/WPA3 mixed",
}

DFS_5GHZ = set(range(52, 65)) | set(range(100, 145))

PREFERRED_WIDTHS = {20: 20, 40: 40, 80: 80, 160: 160, 320: 320}


@dataclass
class HotspotConfig:
    mode: str = "off"               # off | shared | dedicated
    ssid: str = "iPad Bridge"
    password: str = ""
    security: str = "wpa2wpa3"
    band: str = "auto"              # auto | 2.4 | 5 | 6
    channel: int = 0                # 0 = automatic
    width: int = 0                  # 0 = automatic
    hidden: bool = False
    autostart: bool = False
    # Which transport the client should ride when several are up. "auto" is the
    # ladder USB-C > direct Ethernet > Wi-Fi > hotspot; anything else is a preference
    # that only applies while that kind of link is actually alive.
    preferred: str = "auto"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Optional[dict]) -> "HotspotConfig":
        data = data or {}
        config = cls()
        for field_name in ("mode", "ssid", "password", "security", "band", "hidden", "autostart",
                           "preferred"):
            if field_name in data and data[field_name] is not None:
                setattr(config, field_name, data[field_name])
        for number_field in ("channel", "width"):
            try:
                setattr(config, number_field, int(data.get(number_field) or 0))
            except (TypeError, ValueError):
                setattr(config, number_field, 0)
        return config


def _band_label(caps: dict, band: str) -> str:
    return {"2.4": "2.4 GHz", "5": "5 GHz", "6": "6 GHz"}.get(band, band)


def _available_bands(caps: dict) -> List[str]:
    bands = []
    for short, label in (("6", "6 GHz"), ("5", "5 GHz"), ("2.4", "2.4 GHz")):
        if (caps.get("bands") or {}).get(label, {}).get("channels"):
            bands.append(short)
    return bands


def bandwidth_options(caps: dict, band: str, channel: int = 0) -> List[int]:
    """Widths valid for this card in that band, in the order the picker shows them."""
    label = _band_label(caps, band)
    widths = netcaps.valid_widths(caps, label, channel or None)
    # Client capability is not access-point capability. Offering 160 MHz because the
    # card can receive it is how a request ends up silently narrowed by the driver.
    ap_widths = ((caps.get("bands") or {}).get(label) or {}).get("ap_widths") or []
    if ap_widths:
        # The AP section names the widest it can go, not the only widths it can use: a card
        # reporting 80 and 160 still runs 20 and 40. Treating the list as exhaustive hid
        # 20 MHz from the picker while the radio was sitting on exactly that.
        ceiling = max(ap_widths)
        widths = [w for w in widths if w <= ceiling]
    return [w for w in (20, 40, 80, 160, 320) if w in widths]


def channel_options(caps: dict, band: str) -> List[int]:
    channels = netcaps.channels_for(caps, _band_label(caps, band))
    if band == "5":
        # DFS channels need a channel availability check; keep them out of the quick list
        # and let the radio pick one itself when "auto" is chosen.
        channels = [c for c in channels if c not in DFS_5GHZ] or channels
    return sorted(channels)


def default_channel(caps: dict, band: str) -> int:
    channels = channel_options(caps, band)
    if not channels:
        return 0
    if band == "2.4":
        for preferred in (1, 6, 11):
            if preferred in channels:
                return preferred
        return channels[0]
    return channels[0]


def default_width(caps: dict, band: str, channel: int) -> int:
    widths = bandwidth_options(caps, band, channel)
    if not widths:
        return 20
    if band == "6" and 160 in widths:
        return 160
    if band == "5":
        return 80 if 80 in widths else widths[-1]
    return 40 if 40 in widths else widths[0]


def options_for_ui(caps: dict, config: HotspotConfig, uplink: Optional[dict] = None,
                   internet_ok: bool = True) -> dict:
    """Everything the Hotspot card needs to draw itself, including disabled reasons."""
    available = _available_bands(caps)
    bands = [{"value": "auto", "label": "Auto", "enabled": True, "reason": ""}]
    for short in ("2.4", "5", "6"):
        enabled = short in available
        reason = "" if enabled else (
            "No 6 GHz band on this card." if short == "6"
            else "Not reported by this card or blocked in this region."
        )
        bands.append({"value": short, "label": _band_label(caps, short), "enabled": enabled,
                      "reason": reason})

    current = config.band if config.band in ("2.4", "5", "6") else "auto"
    effective_band = current if current != "auto" else (
        "5" if "5" in available else (available[0] if available else "2.4"))
    channels = channel_options(caps, effective_band)
    widths = bandwidth_options(caps, effective_band, config.channel or 0)

    modes = []
    for value, label in (("off", "Off"), ("shared", "Shared"),
                         ("dedicated", "Dedicated")):
        reason = ""
        enabled = True
        if value == "shared" and not caps.get("concurrent_ap_sta"):
            enabled = False
            reason = "This card cannot serve a hotspot and stay on Wi-Fi at the same time."
        if value in ("shared", "dedicated") and not caps.get("ap_mode"):
            enabled = False
            reason = "This card does not support access point mode."
        modes.append({"value": value, "label": label, "enabled": enabled, "reason": reason})

    return {
        "modes": modes,
        "bands": bands,
        "channels": [{"value": 0, "label": "Auto"}] + [
            {"value": c, "label": f"Channel {c}"} for c in channels],
        "widths": [{"value": 0, "label": "Auto"}] + [
            {"value": w, "label": f"{w} MHz"} for w in widths],
        "security": [{"value": k, "label": v} for k, v in SECURITY_CHOICES.items()],
        "can_start": bool(caps.get("ap_mode")),
    }
