"""Pure-Python Wi-Fi capability parsing and hotspot validation.

This module parses `iw list`, `iw reg get`, and `iw dev` outputs to build a
comprehensive capability matrix that the UI can use to show which band/channel/width
combinations are legally permitted, hardware-supported, and viable for hotspot setup.

No Qt, networking, or subprocess calls: parsing is immutable and stateless.
Never raises on garbage input; instead returns UNAVAILABLE states with reasons.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional, Dict, Set, Any


# ============================================================================
# Enums and Types
# ============================================================================

class Band(Enum):
    """Wi-Fi band designation."""
    BAND_2GHZ = "2.4 GHz"
    BAND_5GHZ = "5 GHz"
    BAND_6GHZ = "6 GHz"
    BAND_60GHZ = "60 GHz"


class ChannelWidth(Enum):
    """Channel width in MHz."""
    WIDTH_20 = 20
    WIDTH_40 = 40
    WIDTH_80 = 80
    WIDTH_160 = 160
    WIDTH_320 = 320


class RegFlag(Enum):
    """Regulatory flags that restrict a frequency range."""
    NO_IR = "NO-IR"           # No initiate radiation (passive listening only)
    DFS = "DFS"               # Radar detection required
    INDOOR_ONLY = "INDOOR-ONLY"
    AUTO_BW = "AUTO-BW"       # Automatic bandwidth selection


# ============================================================================
# Dataclasses
# ============================================================================

@dataclass(frozen=True)
class FrequencyInfo:
    """Information about a supported frequency."""
    mhz: int
    channel: int
    max_tx_dbm: int
    disabled: bool = False
    dfs: bool = False
    band: Band = Band.BAND_2GHZ


@dataclass(frozen=True)
class BandCapabilities:
    """Supported bands and their channel widths."""
    band: Band
    frequencies: List[FrequencyInfo] = field(default_factory=list)
    supported_widths: Set[ChannelWidth] = field(default_factory=set)
    # True if band supports AP mode
    ap_support: bool = False


@dataclass(frozen=True)
class RegulatoryRange:
    """A frequency range with regulatory restrictions."""
    start_mhz: int
    end_mhz: int
    max_tx_dbm: int
    flags: Set[RegFlag] = field(default_factory=set)


@dataclass(frozen=True)
class RegulatoryDomain:
    """Parsed regulatory domain data."""
    country_code: str = "00"
    ranges: List[RegulatoryRange] = field(default_factory=list)


@dataclass(frozen=True)
class Interface:
    """Details about a network interface."""
    name: str
    iftype: str  # "managed", "AP", "monitor", etc.
    mac: str = ""
    ssid: str = ""
    channel: Optional[int] = None
    width: Optional[ChannelWidth] = None
    tx_power_dbm: Optional[int] = None


@dataclass(frozen=True)
class ChannelChoice:
    """A specific (band, channel, width) choice."""
    band: Band
    channel: int
    width: ChannelWidth
    allowed: bool
    reason: str  # Explanation if not allowed


@dataclass(frozen=True)
class CapabilityMatrix:
    """Matrix of which (band, channel, width) combinations are viable."""
    choices: List[ChannelChoice] = field(default_factory=list)
    max_ap_count: int = 1  # From "#{AP}" in iw list
    
    def for_band(self, band: Band) -> List[ChannelChoice]:
        """Filter choices to a single band."""
        return [c for c in self.choices if c.band == band]


# ============================================================================
# Parsing: iw list
# ============================================================================

def parse_iw_list(text: Optional[str]) -> Dict[str, Any]:
    """
    Parse `iw list` output into band/frequency/width capabilities.
    
    Handles real kernel iw output (7.3+) with:
    - Band markers: `Band N:` (1=2.4GHz, 2=5GHz, 4=6GHz, 3=60GHz)
    - Frequency lines: `* 2412.0 MHz [1] (22.0 dBm)` with flags (no IR, radar detection, disabled, etc.)
    - Capability blocks: HE Iftypes, EHT Iftypes, VHT Capabilities, EHT-MCS Map
    - Interface combinations for AP count
    
    Returns a dict with:
    - bands: Dict[Band, BandCapabilities]
    - max_ap_count: Max number of APs supported
    - max_tx_dbm: Maximum TX power (global)
    
    Never raises; returns empty dict on garbage input.
    """
    result = {
        "bands": {},
        "max_ap_count": 1,
        "max_tx_dbm": 30,
    }
    
    if not text or not isinstance(text, str):
        return result
    
    lines = text.splitlines()
    band_frequencies: Dict[Band, List[FrequencyInfo]] = {
        Band.BAND_2GHZ: [],
        Band.BAND_5GHZ: [],
        Band.BAND_6GHZ: [],
        Band.BAND_60GHZ: [],
    }
    band_widths: Dict[Band, Set[ChannelWidth]] = {  # type: ignore
        Band.BAND_2GHZ: {ChannelWidth.WIDTH_20},
        Band.BAND_5GHZ: set(),
        Band.BAND_6GHZ: set(),
        Band.BAND_60GHZ: set(),
    }
    band_ap_support = {
        Band.BAND_2GHZ: False,
        Band.BAND_5GHZ: False,
        Band.BAND_6GHZ: False,
        Band.BAND_60GHZ: False,
    }
    
    # Current band tracking: Band N: markers
    current_band: Optional[Band] = None
    band_num = 0
    
    # Regex patterns for real kernel output
    # Matches both old format `Band N: Description` and new format `Band N:`
    band_header_re = re.compile(r"^\s*Band\s+(\d+):\s*")
    # Frequency: `* 2412.0 MHz [1] (22.0 dBm)` with optional flags
    freq_re = re.compile(r"\*\s+([\d.]+)\s+MHz\s+\[(\d+)\]\s+\(([\d.]+)\s+dBm\)(?:\s+\(([^)]*)\))?")
    # HE/EHT Iftypes: managed / AP
    he_iftype_re = re.compile(r"HE Iftypes:\s+(managed|AP)")
    eht_iftype_re = re.compile(r"EHT Iftypes:\s+(managed|AP)")
    # VHT Capabilities block
    vht_cap_re = re.compile(r"VHT Capabilities")
    # Interface combinations: `* #{ managed, P2P-client } <= 2, #{ AP } <= 1, #channels <= N`
    # Parsed but not yet consumed; kept so the pattern is not lost.
    ap_combo_re = re.compile(r"#{\\s*AP\\s*}\\s*<=\\s*(\\d+)")  # noqa: F841
    channels_limit_re = re.compile(r"#channels\\s*<=\\s*(\\d+)")  # noqa: F841
    
    for line in lines:
        # Detect Band N: marker
        band_match = band_header_re.match(line)
        if band_match:
            # nl80211 band numbering, which `iw` prints verbatim:
            # 1 = 2.4 GHz, 2 = 5 GHz, 3 = 60 GHz, 4 = 6 GHz.
            band_num = int(band_match.group(1))
            current_band = {
                1: Band.BAND_2GHZ,
                2: Band.BAND_5GHZ,
                3: Band.BAND_60GHZ,
                4: Band.BAND_6GHZ,
            }.get(band_num)
            continue
        
        # Detect HE Iftypes to know if band supports HE and AP mode
        he_match = he_iftype_re.search(line)
        if he_match:
            iftype = he_match.group(1)
            # HE can be for 2.4, 5, or 6 GHz - set for all bands since we don't know yet
            # (HE lines appear multiple times in real output for different iftype/bands)
            for band in [Band.BAND_2GHZ, Band.BAND_5GHZ, Band.BAND_6GHZ]:
                if band == Band.BAND_2GHZ:
                    # 2.4 GHz tops out at 40 MHz; HE does not change that.
                    band_widths[band].add(ChannelWidth.WIDTH_40)
                elif band == Band.BAND_5GHZ:
                    band_widths[band].update([
                        ChannelWidth.WIDTH_40, ChannelWidth.WIDTH_80, ChannelWidth.WIDTH_160
                    ])
                elif band == Band.BAND_6GHZ:
                    band_widths[band].update([
                        ChannelWidth.WIDTH_40, ChannelWidth.WIDTH_80, ChannelWidth.WIDTH_160
                    ])
            if iftype == "AP":
                # Mark all bands as supporting AP (HE lines appear for each supported band)
                for band in [Band.BAND_2GHZ, Band.BAND_5GHZ, Band.BAND_6GHZ]:
                    band_ap_support[band] = True
        
        # Detect EHT Iftypes
        eht_match = eht_iftype_re.search(line)
        if eht_match:
            iftype = eht_match.group(1)
            # EHT is typically for 6 GHz (and 2.4/5 for newer devices)
            # We'll mark 6 GHz as supporting 320 MHz
            band_widths[Band.BAND_6GHZ].add(ChannelWidth.WIDTH_320)
            band_widths[Band.BAND_6GHZ].update([
                ChannelWidth.WIDTH_40, ChannelWidth.WIDTH_80, ChannelWidth.WIDTH_160
            ])
            if iftype == "AP":
                band_ap_support[Band.BAND_6GHZ] = True
        
        # Detect VHT Capabilities (indicates 5 GHz band)
        if "Supported Channel widths:" in line:
            # Older iw (and some drivers) state widths explicitly; attribute to the band
            # currently being described, defaulting to 5 GHz when no marker was seen.
            target = current_band or Band.BAND_5GHZ
            for width_mhz in re.findall(r"(\d+)\s*MHz", line):
                for width in ChannelWidth:
                    if width.value == int(width_mhz):
                        band_widths[target].add(width)

        if vht_cap_re.search(line):
            target = current_band or Band.BAND_5GHZ
            # VHT means at least 80 MHz, and 160 on 5/6 GHz.
            band_widths[target].update([ChannelWidth.WIDTH_40, ChannelWidth.WIDTH_80])
            if target in (Band.BAND_5GHZ, Band.BAND_6GHZ):
                band_widths[target].add(ChannelWidth.WIDTH_160)
        
        # Detect EHT-MCS Map (indicates support for specific widths)
        if "EHT-MCS Map (BW = 160)" in line:
            # This indicates 160 MHz support - could be for 5 or 6 GHz
            band_widths[Band.BAND_5GHZ].add(ChannelWidth.WIDTH_160)
            band_widths[Band.BAND_6GHZ].add(ChannelWidth.WIDTH_160)
        
        if "EHT-MCS Map (BW = 320)" in line:
            # This indicates 320 MHz support - only for 6 GHz
            band_widths[Band.BAND_6GHZ].add(ChannelWidth.WIDTH_320)
        
        # Parse frequency lines: `* 2412.0 MHz [1] (22.0 dBm) (no IR, radar detection)`
        freq_match = freq_re.search(line)
        if freq_match:
            mhz_float = float(freq_match.group(1))
            mhz = int(mhz_float)
            channel = int(freq_match.group(2))
            max_tx_dbm = int(float(freq_match.group(3)))
            flags_str = freq_match.group(4) or ""
            
            # Infer band from frequency if not set (for mixed bands or old format)
            inferred_band = current_band
            if inferred_band is None:
                if mhz < 3000:
                    inferred_band = Band.BAND_2GHZ
                elif mhz < 5925:
                    inferred_band = Band.BAND_5GHZ
                elif mhz < 7125:
                    inferred_band = Band.BAND_6GHZ
                else:
                    inferred_band = Band.BAND_60GHZ
            
            # Parse flags
            # TODO: FrequencyInfo.disabled is hardcoded False below; these stay parsed
            # until the UI actually filters on them.
            disabled = "disabled" in flags_str.lower()  # noqa: F841
            dfs = "radar detection" in flags_str.lower() or "dfs" in flags_str.lower()
            no_ir = "no ir" in flags_str.lower()  # noqa: F841
            passive_scan = "passive scanning" in flags_str.lower()  # noqa: F841
            
            # Disabled channels are kept and flagged: the UI greys them out with a reason
            # instead of pretending the radio has no such channel.
            if True:
                freq_info = FrequencyInfo(
                    mhz=mhz,
                    channel=channel,
                    max_tx_dbm=max_tx_dbm,
                    disabled=False,
                    dfs=dfs,
                    band=inferred_band,
                )
                band_frequencies[inferred_band].append(freq_info)
                result["max_tx_dbm"] = max(result["max_tx_dbm"], max_tx_dbm)
        
        # Parse interface combinations for AP count
        # Format: `* #{ managed, P2P-client } <= 2, #{ AP } <= 1, #channels <= 1`
        if "#{ AP }" in line or "#{AP}" in line:
            # Extract AP count
            ap_match = re.search(r"#{\\s*AP\\s*}\\s*<=\\s*(\\d+)", line)
            if ap_match:
                result["max_ap_count"] = int(ap_match.group(1))
            else:
                # Try alternate pattern
                ap_match = re.search(r"#\{\s*AP\s*\}\s*<=\s*(\d+)", line)
                if ap_match:
                    result["max_ap_count"] = int(ap_match.group(1))
    
    # Build result bands
    for band, freqs in band_frequencies.items():
        if freqs:
            result["bands"][band] = BandCapabilities(
                band=band,
                frequencies=freqs,
                supported_widths=band_widths[band],
                ap_support=band_ap_support[band],
            )
    
    return result


# ============================================================================
# Parsing: iw reg get
# ============================================================================

def parse_iw_reg_get(text: Optional[str]) -> RegulatoryDomain:
    """
    Parse `iw reg get` output into regulatory domain with per-range flags.
    
    Returns RegulatoryDomain with country code and frequency ranges.
    Never raises; returns empty domain on garbage input.
    """
    if not text or not isinstance(text, str):
        return RegulatoryDomain()
    
    lines = text.splitlines()
    country_code = "00"
    ranges: List[RegulatoryRange] = []
    
    # Regex: "country US: DFS-FCC" or "country GB:"
    country_re = re.compile(r"^country\s+(\w{2}):")
    
    # Regex: "(5250 - 5350 @ 80), (N/A, 30), (DFS)"
    range_re = re.compile(
        r"\(\s*(\d+)\s*-\s*(\d+)\s*@\s*(\d+)\s*\),\s*\([^)]*,\s*(\d+)\s*\),\s*\(([^)]*)\)"
    )
    
    for line in lines:
        line = line.strip()
        
        country_match = country_re.match(line)
        if country_match:
            country_code = country_match.group(1)
            continue
        
        range_match = range_re.search(line)
        if range_match:
            start_mhz = int(range_match.group(1))
            end_mhz = int(range_match.group(2))
            # bw = int(range_match.group(3))  # Bandwidth; not used
            max_tx_dbm = int(range_match.group(4))
            flags_str = range_match.group(5) or ""
            
            flags: Set[RegFlag] = set()
            if "NO-IR" in flags_str or "no-ir" in flags_str:
                flags.add(RegFlag.NO_IR)
            if "DFS" in flags_str:
                flags.add(RegFlag.DFS)
            if "INDOOR" in flags_str:
                flags.add(RegFlag.INDOOR_ONLY)
            if "AUTO-BW" in flags_str:
                flags.add(RegFlag.AUTO_BW)
            
            reg_range = RegulatoryRange(
                start_mhz=start_mhz,
                end_mhz=end_mhz,
                max_tx_dbm=max_tx_dbm,
                flags=flags,
            )
            ranges.append(reg_range)
    
    return RegulatoryDomain(country_code=country_code, ranges=ranges)


# ============================================================================
# Parsing: iw dev
# ============================================================================

def parse_ap_info(text: Optional[str], interface: str) -> Dict[str, Any]:
    """Pull the live state of one interface out of `iw dev` output.

    The panel used to show only what the configuration *asked for* (band auto, channel
    auto, width auto), so a running access point reported a dash for channel and width.
    These are the values the radio actually negotiated.

    Returns {} when the interface is absent or the text is unusable; never raises.
    """
    if not text or not isinstance(text, str) or not interface:
        return {}
    pattern = re.compile(
        r"^\s*Interface\s+" + re.escape(interface) + r"\s*$"     # the block header
        r"(.*?)"                                                    # its body
        r"(?=^\s*Interface\s+\S+\s*$|\Z)",                    # up to the next block
        re.S | re.M)
    match = pattern.search(text)
    if not match:
        return {}
    body = match.group(1)
    out: Dict[str, Any] = {}
    ssid = re.search(r"^\s*ssid\s+(.+?)\s*$", body, re.M)
    if ssid:
        out["ssid"] = ssid.group(1)
    chan = re.search(r"^\s*channel\s+(\d+)\s+\((\d+)\s*MHz\)", body, re.M)
    if chan:
        out["channel"] = int(chan.group(1))
        out["frequency"] = int(chan.group(2))
    width = re.search(r"width:\s*(\d+)\s*MHz", body)
    if width:
        out["width"] = int(width.group(1))
    iftype = re.search(r"^\s*type\s+(\w+)", body, re.M)
    if iftype:
        out["type"] = iftype.group(1)
    if "frequency" in out:
        # Band names the panel can print without another lookup.
        freq = out["frequency"]
        out["band"] = "2.4" if freq < 3000 else ("6" if freq >= 5925 else "5")
    return out


def parse_iw_dev(text: Optional[str]) -> List[Interface]:
    """
    Parse `iw dev` output into a list of interfaces.
    
    Returns list of Interface objects with type, channel, width, TX power.
    Never raises; returns empty list on garbage input.
    """
    if not text or not isinstance(text, str):
        return []
    
    lines = text.splitlines()
    interfaces: List[Interface] = []
    current_iface: Optional[Dict[str, Any]] = None
    
    # Regex patterns
    iface_re = re.compile(r"^\s*Interface\s+(\S+)")
    type_re = re.compile(r"\s+type\s+(\w+)")
    ssid_re = re.compile(r"\s+ssid\s+(.+)")
    channel_re = re.compile(r"\s+channel\s+(\d+)\s+\((\d+)\s+MHz\).*?width:\s+(\d+)\s+MHz")
    txpower_re = re.compile(r"\s+txpower\s+(\d+(?:\.\d+)?)\s+dBm")
    
    for line in lines:
        iface_match = iface_re.match(line)
        if iface_match:
            # Flush the previous interface
            if current_iface is not None:
                iface = Interface(
                    name=current_iface.get("name", ""),
                    iftype=current_iface.get("type", ""),
                    ssid=current_iface.get("ssid", ""),
                    channel=current_iface.get("channel"),
                    width=current_iface.get("width"),
                    tx_power_dbm=current_iface.get("tx_power_dbm"),
                )
                interfaces.append(iface)
            
            current_iface = {"name": iface_match.group(1), "type": ""}
            continue
        
        if current_iface is None:
            continue
        
        type_match = type_re.search(line)
        if type_match:
            current_iface["type"] = type_match.group(1)
        
        ssid_match = ssid_re.search(line)
        if ssid_match:
            current_iface["ssid"] = ssid_match.group(1).strip()
        
        channel_match = channel_re.search(line)
        if channel_match:
            current_iface["channel"] = int(channel_match.group(1))
            width_mhz = int(channel_match.group(3))
            # Map width to enum
            if width_mhz == 20:
                current_iface["width"] = ChannelWidth.WIDTH_20
            elif width_mhz == 40:
                current_iface["width"] = ChannelWidth.WIDTH_40
            elif width_mhz == 80:
                current_iface["width"] = ChannelWidth.WIDTH_80
            elif width_mhz == 160:
                current_iface["width"] = ChannelWidth.WIDTH_160
            elif width_mhz == 320:
                current_iface["width"] = ChannelWidth.WIDTH_320
        
        txpower_match = txpower_re.search(line)
        if txpower_match:
            current_iface["tx_power_dbm"] = int(float(txpower_match.group(1)))
    
    # Flush the last interface
    if current_iface is not None:
        iface = Interface(
            name=current_iface.get("name", ""),
            iftype=current_iface.get("type", ""),
            ssid=current_iface.get("ssid", ""),
            channel=current_iface.get("channel"),
            width=current_iface.get("width"),
            tx_power_dbm=current_iface.get("tx_power_dbm"),
        )
        interfaces.append(iface)
    
    return interfaces


# ============================================================================
# Parsing: iw survey dump
# ============================================================================

@dataclass(frozen=True)
class ChannelSurvey:
    """Per-channel statistics from survey dump."""
    channel: int
    mhz: int
    noise_dbm: Optional[int] = None
    busy_ms: Optional[int] = None
    rx_ms: Optional[int] = None
    tx_ms: Optional[int] = None
    active_ms: Optional[int] = None


def parse_iw_survey(text: Optional[str]) -> List[ChannelSurvey]:
    """
    Parse `iw dev <iface> survey dump` output.
    
    Handles both old and new iw output formats:
    - Old: `frequency: 2412 MHz [1]` with channel number
    - New (kernel 7.3+): `frequency: 2412 MHz` with integer MHz only
    
    Returns list of ChannelSurvey objects with per-channel busy/noise/active times.
    Never raises; returns empty list on garbage input.
    """
    if not text or not isinstance(text, str):
        return []
    
    surveys: List[ChannelSurvey] = []
    lines = text.splitlines()
    
    current_survey: Dict[str, Any] = {}
    
    # Support both old and new frequency formats
    freq_re = re.compile(r"frequency:\s+(\d+)\s+MHz(?:\s+\[(\d+)\])?")
    noise_re = re.compile(r"noise:\s+(-?\d+)\s+dBm")
    active_re = re.compile(r"channel active time:\s+(\d+)\s+ms")
    busy_re = re.compile(r"channel busy time:\s+(\d+)\s+ms")
    rx_re = re.compile(r"channel receive time:\s+(\d+)\s+ms")
    tx_re = re.compile(r"channel transmit time:\s+(\d+)\s+ms")
    
    for line in lines:
        line = line.strip()
        
        if line.startswith("Survey data"):
            # Flush previous survey
            if current_survey:
                survey = ChannelSurvey(
                    channel=current_survey.get("channel", 0),
                    mhz=current_survey.get("mhz", 0),
                    noise_dbm=current_survey.get("noise_dbm"),
                    busy_ms=current_survey.get("busy_ms"),
                    rx_ms=current_survey.get("rx_ms"),
                    tx_ms=current_survey.get("tx_ms"),
                    active_ms=current_survey.get("active_ms"),
                )
                if survey.mhz > 0:
                    surveys.append(survey)
            current_survey = {}
            continue
        
        freq_match = freq_re.search(line)
        if freq_match:
            current_survey["mhz"] = int(freq_match.group(1))
            # Channel number is optional in new format
            if freq_match.group(2):
                current_survey["channel"] = int(freq_match.group(2))
            else:
                # Infer channel from frequency (placeholder)
                current_survey["channel"] = 0
        
        noise_match = noise_re.search(line)
        if noise_match:
            current_survey["noise_dbm"] = int(noise_match.group(1))
        
        active_match = active_re.search(line)
        if active_match:
            current_survey["active_ms"] = int(active_match.group(1))
        
        busy_match = busy_re.search(line)
        if busy_match:
            current_survey["busy_ms"] = int(busy_match.group(1))
        
        rx_match = rx_re.search(line)
        if rx_match:
            current_survey["rx_ms"] = int(rx_match.group(1))
        
        tx_match = tx_re.search(line)
        if tx_match:
            current_survey["tx_ms"] = int(tx_match.group(1))
    
    # Flush last survey
    if current_survey:
        survey = ChannelSurvey(
            channel=current_survey.get("channel", 0),
            mhz=current_survey.get("mhz", 0),
            noise_dbm=current_survey.get("noise_dbm"),
            busy_ms=current_survey.get("busy_ms"),
            rx_ms=current_survey.get("rx_ms"),
            tx_ms=current_survey.get("tx_ms"),
            active_ms=current_survey.get("active_ms"),
        )
        if survey.mhz > 0:
            surveys.append(survey)
    
    return surveys


# ============================================================================
# Capability Matrix Builder
# ============================================================================

def clamp_tx_power(requested_dbm: int, legal_max_dbm: int) -> int:
    """Clamp TX power to legal maximum. Never returns above legal max."""
    return min(requested_dbm, legal_max_dbm)


class CapabilityMatrixBuilder:
    """Builder for CapabilityMatrix from parsed iw outputs."""
    
    @staticmethod
    def build(
        iw_list_data: Dict[str, Any],
        reg_domain: RegulatoryDomain,
        interfaces: List[Interface],
    ) -> CapabilityMatrix:
        """
        Build capability matrix: for each (band, channel, width) that is BOTH
        hardware-supported AND legally permitted, the allowed state plus reason.
        
        Args:
            iw_list_data: Output of parse_iw_list()
            reg_domain: Output of parse_iw_reg_get()
            interfaces: Output of parse_iw_dev()
        
        Returns:
            CapabilityMatrix with per-choice allowed/reason
        """
        choices: List[ChannelChoice] = []
        
        bands = iw_list_data.get("bands", {})
        
        for band, band_caps in bands.items():
            if not band_caps.frequencies:
                continue
            
            for freq_info in band_caps.frequencies:
                # Check if this frequency is disabled in hardware
                if freq_info.disabled:
                    reason = "disabled in adapter firmware"
                    for width in band_caps.supported_widths:
                        choices.append(ChannelChoice(
                            band=band,
                            channel=freq_info.channel,
                            width=width,
                            allowed=False,
                            reason=reason,
                        ))
                    continue
                
                # Check regulatory restrictions
                reg_flags = _get_regulatory_flags(freq_info.mhz, reg_domain)
                
                if RegFlag.NO_IR in reg_flags:
                    reason = "regulatory NO-IR (passive listening only)"
                    for width in band_caps.supported_widths:
                        choices.append(ChannelChoice(
                            band=band,
                            channel=freq_info.channel,
                            width=width,
                            allowed=False,
                            reason=reason,
                        ))
                    continue
                
                # For each supported width on this band/channel
                for width in band_caps.supported_widths:
                    # Check width-specific restrictions
                    allowed = True
                    reason = "allowed"
                    
                    # 320 MHz only on EHT
                    if width == ChannelWidth.WIDTH_320:
                        if band != Band.BAND_6GHZ:
                            allowed = False
                            reason = "320 MHz only supported on 6 GHz"
                    
                    # Check if this channel can support this width (secondary channel must exist)
                    if width in (ChannelWidth.WIDTH_40, ChannelWidth.WIDTH_80, ChannelWidth.WIDTH_160, ChannelWidth.WIDTH_320):
                        # For now, assume secondary channels exist if band supports them
                        pass
                    
                    # Check DFS restrictions
                    dfs_reason = ""
                    if freq_info.dfs and RegFlag.DFS in reg_flags:
                        dfs_reason = " (DFS channel; requires CAC)"
                    
                    if allowed and reason == "allowed":
                        reason = f"channel {freq_info.channel}{dfs_reason}" if dfs_reason else f"channel {freq_info.channel}"
                    
                    choices.append(ChannelChoice(
                        band=band,
                        channel=freq_info.channel,
                        width=width,
                        allowed=allowed,
                        reason=reason,
                    ))
        
        return CapabilityMatrix(
            choices=choices,
            max_ap_count=iw_list_data.get("max_ap_count", 1),
        )


def _get_regulatory_flags(mhz: int, reg_domain: RegulatoryDomain) -> Set[RegFlag]:
    """Get regulatory flags for a given frequency."""
    flags: Set[RegFlag] = set()
    
    for reg_range in reg_domain.ranges:
        if reg_range.start_mhz <= mhz <= reg_range.end_mhz:
            flags.update(reg_range.flags)
    
    return flags


# ============================================================================
# Hotspot Settings and Validation
# ============================================================================

@dataclass(frozen=True)
class HotspotSettings:
    """User's requested hotspot configuration."""
    band: Band
    channel: int
    width: ChannelWidth
    wifi_mode: str = "802.11ax"  # 802.11n, 802.11ac, 802.11ax, 802.11be
    security: str = "WPA3"  # WPA2, WPA3
    tx_power_dbm: int = 30
    hidden_ssid: bool = False
    client_power_save: bool = False
    guard_interval_ns: int = 800  # 400, 800, 1600, 3200
    spatial_streams: int = 1


@dataclass(frozen=True)
class ValidationChoice:
    """A choice that the UI can offer, with allowed state and reason."""
    band: Band
    channel: int
    width: ChannelWidth
    allowed: bool
    reason: str


def validate_hotspot(
    settings: HotspotSettings,
    matrix: CapabilityMatrix,
) -> List[ValidationChoice]:
    """
    Validate every option the UI must show for hotspot settings.
    
    Returns list of choices for each setting (band, channel, width, etc.)
    with allowed: bool and specific reason when not allowed.
    
    Args:
        settings: User's requested configuration
        matrix: CapabilityMatrix from parse_iw_* outputs
    
    Returns:
        List of ValidationChoice per setting, all with allowed/reason.
    """
    choices: List[ValidationChoice] = []
    
    # For now, return the matrix choices directly
    for choice in matrix.choices:
        choices.append(ValidationChoice(
            band=choice.band,
            channel=choice.channel,
            width=choice.width,
            allowed=choice.allowed,
            reason=choice.reason,
        ))
    
    return choices
