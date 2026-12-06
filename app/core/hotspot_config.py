"""Hotspot configuration validation and nmcli command generation.

Validates hotspot settings (band, channel, width, mode, security, TX power, hidden SSID)
against a capability matrix, provides reasons for illegal options, and generates nmcli
command arguments. No Qt, networking, or subprocess calls.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple, Dict
from enum import Enum

from app.core.wifi_caps import (
    Band,
    ChannelWidth,
    CapabilityMatrix,
    ChannelSurvey,
)
from app.core.channel_health import (
    ChannelHealth,
    ChannelOption,
)


# ============================================================================
# Enums and Dataclasses
# ============================================================================

class WifiMode(Enum):
    """WiFi standard/mode."""
    MODE_802_11N = "802.11n"      # HT
    MODE_802_11AC = "802.11ac"    # VHT
    MODE_802_11AX = "802.11ax"    # HE
    MODE_802_11BE = "802.11be"    # EHT


class SecurityMode(Enum):
    """Security/authentication mode."""
    SECURITY_OPEN = "open"
    SECURITY_WPA2 = "WPA2"
    SECURITY_WPA3 = "WPA3"


@dataclass(frozen=True)
class ValidatedOption:
    """A single option with its allowed state and reason."""
    value: int | str | bool  # The actual value
    allowed: bool            # Whether it's legal
    reason: str              # Explanation


@dataclass(frozen=True)
class HealthScore:
    """Health score for a hotspot configuration."""
    score: int               # 0-100
    reason: str              # Plain English explanation
    top_channels_per_band: Dict[Band, List[ChannelOption]] = field(default_factory=dict)


@dataclass(frozen=True)
class HotspotConfig:
    """Hotspot configuration with user-selected settings."""
    ssid: str = "Sunbeam"
    band: Band = Band.BAND_2GHZ
    channel: int = 6
    width: ChannelWidth = ChannelWidth.WIDTH_20
    wifi_mode: WifiMode = WifiMode.MODE_802_11AX
    security: SecurityMode = SecurityMode.SECURITY_WPA3
    password: str = ""
    tx_power_dbm: int = 20
    hidden_ssid: bool = False
    
    def validate_against_matrix(
        self,
        matrix: CapabilityMatrix,
    ) -> Tuple[bool, str]:
        """
        Validate this configuration against a capability matrix.
        
        Returns:
            (is_valid, reason_string)
        """
        # Check if the current band/channel/width combination is allowed
        for choice in matrix.choices:
            if (choice.band == self.band and
                choice.channel == self.channel and
                choice.width == self.width):
                if choice.allowed:
                    return (True, "configuration is valid")
                else:
                    return (False, f"channel {self.channel} not allowed: {choice.reason}")
        
        return (False, f"channel {self.channel} not in capability matrix for band {self.band.value}")
    
    def get_legal_bands(self, matrix: CapabilityMatrix) -> List[ValidatedOption]:
        """Get all bands with their legal state and reasons."""
        bands_seen: Dict[Band, Tuple[bool, str]] = {}
        
        for choice in matrix.choices:
            if choice.band not in bands_seen:
                bands_seen[choice.band] = (choice.allowed, choice.reason)
        
        return [
            ValidatedOption(
                value=band.value,
                allowed=allowed,
                reason=reason,
            )
            for band, (allowed, reason) in bands_seen.items()
        ]
    
    def get_legal_channels(
        self,
        band: Band,
        matrix: CapabilityMatrix,
    ) -> List[ValidatedOption]:
        """Get all channels for a band with their legal state and reasons."""
        channels_seen: Dict[int, Tuple[bool, str]] = {}
        
        for choice in matrix.choices:
            if choice.band == band and choice.channel not in channels_seen:
                channels_seen[choice.channel] = (choice.allowed, choice.reason)
        
        return [
            ValidatedOption(
                value=channel,
                allowed=allowed,
                reason=reason,
            )
            for channel, (allowed, reason) in sorted(channels_seen.items())
        ]
    
    def get_legal_widths(
        self,
        band: Band,
        channel: int,
        matrix: CapabilityMatrix,
    ) -> List[ValidatedOption]:
        """Get all widths for a band/channel with their legal state and reasons."""
        widths_seen: Dict[ChannelWidth, Tuple[bool, str]] = {}
        
        for choice in matrix.choices:
            if (choice.band == band and
                choice.channel == channel and
                choice.width not in widths_seen):
                widths_seen[choice.width] = (choice.allowed, choice.reason)
        
        # If we didn't find any widths for this channel (not in matrix),
        # mark all standard widths as not allowed
        if not widths_seen:
            for width in ChannelWidth:
                widths_seen[width] = (False, f"channel {channel} not in capability matrix")
        
        return [
            ValidatedOption(
                value=width.value,
                allowed=allowed,
                reason=reason,
            )
            for width, (allowed, reason) in sorted(widths_seen.items(), key=lambda x: x[0].value)
        ]
    
    def get_legal_wifi_modes(self) -> List[ValidatedOption]:
        """Get all WiFi modes (always available but noted for reference)."""
        return [
            ValidatedOption(
                value=mode.value,
                allowed=True,
                reason="available",
            )
            for mode in WifiMode
        ]
    
    def get_legal_security_modes(self) -> List[ValidatedOption]:
        """Get all security modes (always available but noted for reference)."""
        return [
            ValidatedOption(
                value=mode.value,
                allowed=True,
                reason="available",
            )
            for mode in SecurityMode
        ]
    
    def get_legal_tx_powers(
        self,
        matrix: CapabilityMatrix,
        legal_max_dbm: Optional[int] = None,
    ) -> List[ValidatedOption]:
        """TX power levels, bounded by the regulatory maximum the caller read.

        The previous version defaulted to 20 dBm, then took max(20, 30) -- so it always
        offered 30 dBm as legal regardless of country. That is invented regulation, and
        a hotspot configured above the local limit fails to start with a confusing error.
        Callers pass the parsed maximum; when it is unknown the cap is the conservative
        20 dBm and the reason says so.
        """
        if legal_max_dbm is None:
            cap, caveat = 20, " (regulatory maximum not read; using 20 dBm)"
        else:
            cap, caveat = int(legal_max_dbm), ""

        levels = [lvl for lvl in (1, 5, 10, 15, 20, 25, 30) if lvl <= cap]
        if cap not in levels:
            levels.append(cap)
            levels.sort()

        return [
            ValidatedOption(
                value=lvl,
                allowed=True,
                reason=f"{lvl} dBm is within the {cap} dBm limit{caveat}" if lvl > 0 else "allowed",
            )
            for lvl in levels
        ]

    def get_legal_hidden_ssid(self) -> List[ValidatedOption]:
        """Get legal hidden SSID options."""
        return [
            ValidatedOption(value=False, allowed=True, reason="broadcast SSID"),
            ValidatedOption(value=True, allowed=True, reason="hide SSID from broadcasts"),
        ]
    
    def to_nmcli_argv(
        self,
        interface: str = "wlan0",
        connection_name: Optional[str] = None,
    ) -> List[str]:
        """
        Generate nmcli command arguments to create this hotspot.
        
        Args:
            interface: WiFi interface name
            connection_name: NetworkManager connection name (defaults to hotspot-{ssid})
        
        Returns:
            List of argv for nmcli command execution
        
        Note:
            Returns pure Python list; caller is responsible for execution via subprocess.
            No subprocess calls here.
        """
        if not self.ssid or len(self.ssid) > 32:
            raise ValueError("SSID must be 1-32 characters")
        
        if self.security != SecurityMode.SECURITY_OPEN:
            if not self.password or len(self.password) < 8 or len(self.password) > 63:
                raise ValueError("Password must be 8-63 characters for WPA2/WPA3")
        
        # Check for shell metacharacters
        if any(c in self.ssid for c in ';&|`$()[]{}'):
            raise ValueError("SSID contains shell metacharacters")
        
        if self.password and any(c in self.password for c in ';&|`$()[]{}'):
            raise ValueError("Password contains shell metacharacters")
        
        con_name = connection_name or f"hotspot-{self.ssid}"
        
        argv = [
            "nmcli", "connection", "add",
            "type", "wifi",
            "ifname", interface,
            "con-name", con_name,
            "ssid", self.ssid,
        ]
        
        # Add band
        band_str = "a" if self.band == Band.BAND_5GHZ else \
                   "bg" if self.band == Band.BAND_2GHZ else \
                   "a"  # Default to 5GHz for 6GHz (not directly supported in nmcli band)
        argv.extend(["802-11-wireless.band", band_str])
        
        # Add channel
        argv.extend(["802-11-wireless.channel", str(self.channel)])
        
        # Add width in MHz (convert ChannelWidth enum to MHz value)
        argv.extend(["802-11-wireless.channel-width", str(self.width.value)])
        
        # Add security
        if self.security == SecurityMode.SECURITY_OPEN:
            argv.extend(["802-11-wireless-security.key-mgmt", "none"])
        elif self.security == SecurityMode.SECURITY_WPA3:
            argv.extend(["802-11-wireless-security.key-mgmt", "sae"])
            argv.extend(["802-11-wireless-security.psk", self.password])
        else:  # WPA2
            argv.extend(["802-11-wireless-security.key-mgmt", "wpa-psk"])
            argv.extend(["802-11-wireless-security.psk", self.password])
        
        # Add TX power
        argv.extend(["802-11-wireless.tx-power", str(self.tx_power_dbm)])
        
        # Add SSID hiding
        if self.hidden_ssid:
            argv.extend(["802-11-wireless.hidden", "yes"])
        
        # IPv4 shared network
        argv.extend(["ipv4.method", "shared"])
        
        return argv
    
    def health(
        self,
        survey_dict: Optional[Dict[int, ChannelSurvey]] = None,
        neighbours: Optional[List[Tuple[int, int]]] = None,
        matrix: Optional[CapabilityMatrix] = None,
    ) -> HealthScore:
        """
        Score this hotspot configuration's channel quality 0-100.
        
        Uses ChannelHealth.rank_options() to get top-3 channels per band.
        
        Args:
            survey_dict: Dict of channel -> ChannelSurvey with air quality stats
            neighbours: List of (channel, power_dbm) for neighbouring APs/uplinks
        
        Returns:
            HealthScore with score 0-100, reason, and top-3 channels per band
        """
        survey_dict = survey_dict or {}
        neighbours = neighbours or []
        
        # Enumerate candidates from the capability matrix. Hardcoding channel lists here
        # (1/6/11, the UNII table, the 6 GHz list) produced suggestions the adapter may
        # not support and the regulator may forbid; the matrix already answers both.
        all_options: List[Tuple[int, int, Band]] = []
        if matrix is not None:
            for choice in matrix.choices:
                if not choice.allowed:
                    continue
                all_options.append((choice.channel, choice.width.value, choice.band))

        # Score the current configuration regardless, so a matrix-less call still reports
        # something true about the channel it is actually on.
        health_score = ChannelHealth.score(
            channel=self.channel,
            width=self.width,
            survey=survey_dict.get(self.channel),
            neighbours=neighbours,
        )

        # Rank options
        ranked = ChannelHealth.rank_options(
            all_options,
            survey_dict=survey_dict,
            neighbours=neighbours,
        )
        
        # Build reason string
        if health_score.score >= 80:
            quality = "excellent"
        elif health_score.score >= 60:
            quality = "good"
        elif health_score.score >= 40:
            quality = "fair"
        else:
            quality = "poor"
        
        reason = f"{quality}: {health_score.reason}"
        
        return HealthScore(
            score=health_score.score,
            reason=reason,
            top_channels_per_band=ranked,
        )


# ============================================================================
# Validation helpers
# ============================================================================

def validate_band_channel_width(
    band: Band,
    channel: int,
    width: ChannelWidth,
    matrix: CapabilityMatrix,
) -> Tuple[bool, str]:
    """
    Validate a band/channel/width combination against the capability matrix.
    
    Returns:
        (is_allowed, reason_string)
    """
    for choice in matrix.choices:
        if (choice.band == band and
            choice.channel == channel and
            choice.width == width):
            return (choice.allowed, choice.reason)
    
    return (False, f"combination not in capability matrix")


def infer_dfs_requirement(channel: int, band: Band) -> bool:
    """
    Infer if a channel requires DFS (Channel Availability Check).
    
    5 GHz channels 52-144 require DFS in most regulatory domains.
    6 GHz has similar restrictions in some domains.
    
    Returns:
        True if channel requires DFS
    """
    if band == Band.BAND_5GHZ:
        # UNII-2 (52-144 MHz, channels 52-144) requires DFS
        return 52 <= channel <= 144
    elif band == Band.BAND_6GHZ:
        # Some 6 GHz channels require DFS depending on regulatory domain
        # For safety, check if channel is in typical DFS range
        # Channels 120-253 are typically DFS in 6 GHz
        return 120 <= channel <= 253
    
    return False


def infer_indoor_only(channel: int, band: Band) -> bool:
    """
    Infer if a channel is INDOOR-ONLY.
    
    6 GHz channels are typically INDOOR-ONLY unless explicitly marked otherwise
    in the regulatory domain.
    
    Returns:
        True if channel is INDOOR-ONLY
    """
    return band == Band.BAND_6GHZ


# ============================================================================
# Saved-config hygiene (B17)
# ============================================================================
#
# `~/.config/sunbeam/hotspot.json` is written by the Qt panel and read back without
# validation. Real files in the field contain `"band": "5 GHz"` with `"channel": 1`
# (channel 1 exists only in 2.4 GHz) and `"security": "open"` for an access point that
# serves the panel and Sunshine. NetworkManager then either refuses the profile or,
# worse, brings up an open AP. Normalise before it is used.

BAND_LABELS = {
    Band.BAND_2GHZ: "2.4 GHz",
    Band.BAND_5GHZ: "5 GHz",
    Band.BAND_6GHZ: "6 GHz",
}

# Channel ranges that actually exist per band. 5 GHz starts at 32; a low channel
# number copied from a 2.4 GHz profile is the exact inconsistency seen in the field.
BAND_CHANNEL_RANGES = {
    Band.BAND_2GHZ: range(1, 15),
    Band.BAND_5GHZ: range(32, 197),
    Band.BAND_6GHZ: range(1, 234),
}

BAND_DEFAULT_CHANNEL = {
    Band.BAND_2GHZ: 6,
    Band.BAND_5GHZ: 36,
    Band.BAND_6GHZ: 5,
}

ALLOWED_WIDTHS = (20, 40, 80, 160, 320)

_SECURITY_ALIASES = {
    "open": SecurityMode.SECURITY_OPEN.value,
    "wpa2": SecurityMode.SECURITY_WPA2.value,
    "wpa2-psk": SecurityMode.SECURITY_WPA2.value,
    "wpa3": SecurityMode.SECURITY_WPA3.value,
    "wpa3-sae": SecurityMode.SECURITY_WPA3.value,
}


def parse_saved_band(value: object) -> Optional[Band]:
    """Accept "5", "5GHz", "5 GHz" or a Band; return None for anything else."""
    if isinstance(value, Band):
        return value
    text = str(value or "").strip().lower().replace(" ", "")
    for band in Band:
        if text in (band.value.lower().replace(" ", ""), band.value.split()[0].lower()):
            return band
    return None


def channel_in_band(channel: int, band: Band) -> bool:
    return channel in BAND_CHANNEL_RANGES.get(band, range(0))


def normalise_security(value: object, *, allow_open: bool = False) -> SecurityMode:
    """Map a saved security string to a SecurityMode, refusing open by default."""
    text = str(value or "").strip().lower()
    mapped = _SECURITY_ALIASES.get(text)
    if mapped is None:
        return SecurityMode.SECURITY_WPA3
    mode = SecurityMode(mapped)
    if mode is SecurityMode.SECURITY_OPEN and not allow_open:
        return SecurityMode.SECURITY_WPA3
    return mode


def sanitise_saved_hotspot(
    saved: Optional[dict],
    *,
    allow_open: bool = False,
    network_security: Optional[str] = None,
) -> Tuple[dict, List[str]]:
    """Return a consistent hotspot.json payload plus human-readable repairs.

    Band/channel pairs are corrected, widths are limited to ones a radio can use, and
    `open` is refused unless the caller explicitly opted in. When NetworkManager's own
    `network.json` names a security mode, that is preferred over silently downgrading.
    """
    data = dict(saved or {})
    warnings: List[str] = []

    band = parse_saved_band(data.get("band"))
    if band is None:
        band = Band.BAND_2GHZ
        warnings.append(f"unknown band {data.get('band')!r}; using 2.4 GHz")

    try:
        channel = int(data.get("channel") or 0)
    except (TypeError, ValueError):
        channel = 0
    if channel and not channel_in_band(channel, band):
        replacement = BAND_DEFAULT_CHANNEL[band]
        warnings.append(
            f"channel {channel} is not valid for {BAND_LABELS[band]}; using {replacement}"
        )
        channel = replacement
    if not channel:
        channel = BAND_DEFAULT_CHANNEL[band]

    try:
        width = int(data.get("width") or 20)
    except (TypeError, ValueError):
        width = 20
    if width not in ALLOWED_WIDTHS:
        warnings.append(f"unsupported width {width} MHz; using 20 MHz")
        width = 20

    raw_security = str(data.get("security") or "").strip().lower()
    if raw_security == "open" and not allow_open:
        fallback = normalise_security(network_security or "wpa2", allow_open=False)
        warnings.append("open hotspot refused; using " + fallback.value)
        security = fallback
    else:
        security = normalise_security(raw_security, allow_open=allow_open)

    try:
        tx_power = int(data.get("txPower", 20))
    except (TypeError, ValueError):
        tx_power = 20

    clean = {
        "band": BAND_LABELS[band],
        "channel": channel,
        "width": width,
        "security": security.value,
        "txPower": tx_power,
        "hiddenSSID": bool(data.get("hiddenSSID", False)),
    }
    return clean, warnings


def reconcile_hotspot_security(hotspot: Optional[dict], network: Optional[dict]) -> dict:
    """Merge the two saved formats so `hotspot.json` cannot contradict `network.json`.

    `network.json` is the config the service actually starts the AP from; it wins on
    security and SSID. Channel/band stay from the capability-aware hotspot file.
    """
    merged = dict(hotspot or {})
    network = network or {}
    if network.get("security"):
        merged["security"] = network["security"]
    if network.get("ssid"):
        merged["ssid"] = network["ssid"]
    return merged
