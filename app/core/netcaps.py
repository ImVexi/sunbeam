"""Read what this machine's radios can actually do.

Nothing here is hardcoded to one laptop: interfaces, drivers, bands, widths, regulatory
domain and AP support all come from the machine at runtime. Every probe is allowed to
fail; a failed probe removes an option and records a reason, it never raises.

The output is plain JSON-ready data. The UI disables what is missing and shows the note,
so an unsupported feature always has a sentence next to it instead of a broken button.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence

Runner = Callable[[Sequence[str], int], "tuple[int, str, str]"]

WIDTHS_ALL = (20, 40, 80, 160, 320)

# Frequencies that are not a plain channel number multiple away from a band edge.
_SPECIAL_CHANNELS = {2484: (14, "2.4 GHz")}


def _default_runner(argv: Sequence[str], timeout: int = 5) -> "tuple[int, str, str]":
    try:
        done = subprocess.run(list(argv), capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as error:  # pragma: no cover - host dependent
        return 1, "", str(error)
    return done.returncode, done.stdout, done.stderr


def channel_for_freq(freq: int) -> Optional[int]:
    """Map a centre frequency to its channel number, or None when it is not a WiFi channel."""
    if freq in _SPECIAL_CHANNELS:
        return _SPECIAL_CHANNELS[freq][0]
    if 2412 <= freq <= 2472:
        return (freq - 2407) // 5
    if 5000 <= freq < 5925:
        return (freq - 5000) // 5
    if 5950 <= freq <= 7125:
        return (freq - 5950) // 5
    return None


def band_for_channel(channel: int) -> str:
    if channel == 14:
        return "2.4 GHz"
    if 1 <= channel <= 14:
        return "2.4 GHz"
    if 32 <= channel <= 196:
        return "5 GHz"
    if channel >= 200:
        return "6 GHz"
    return ""


def band_for_freq(freq: int) -> str:
    if freq < 3000:
        return "2.4 GHz"
    if freq < 5925:
        return "5 GHz"
    return "6 GHz"


def _widths_in(text: str) -> list:
    """Widths named inside one iftype section of `iw list`."""
    found = set()
    for pattern in (r"NSS set\s*(?:<=\s*)?(\d+)\s*MHz",
                    r"BW\s*=\s*(\d+)",
                    r"Supported Channel Width:\s*(\d+)\s*MHz"):
        for match in re.finditer(pattern, text or ""):
            found.add(int(match.group(1)))
    return sorted(found)


def parse_iw_list(text: str) -> dict:
    """Extract bands, allowed widths, AP support and interface combinations from `iw list`."""
    result = {
        "bands": {},          # band name -> {"channels": [...], "widths": [...]}
        "ap_mode": False,
        "concurrent_ap_sta": False,
        "concurrent_bands": 1,
        "supports_6ghz": False,
    }

    if not text.strip():
        return result

    # Split into per-band blocks so capabilities stay attached to the right band.
    blocks: List[tuple[str, List[str]]] = []
    current_name = None
    current: List[str] = []
    for line in text.splitlines():
        match = re.match(r"\s*Band (\d+):", line)
        if match:
            if current_name:
                blocks.append((current_name, current))
            number = int(match.group(1))
            current_name = {1: "2.4 GHz", 2: "5 GHz", 4: "6 GHz"}.get(number, f"Band {number}")
            current = []
            continue
        if current_name:
            current.append(line)
    if current_name:
        blocks.append((current_name, current))

    for name, lines in blocks:
        body = "\n".join(lines)
        channels: List[int] = []
        # `iw list` prints "2412.0 MHz [1]" on newer kernels and "2412 MHz [1]" on older ones.
        for chan_match in re.finditer(r"\*\s+(\d{4,5})(?:\.\d+)?\s+MHz\s+\[(\d+)\]", body):
            channels.append(int(chan_match.group(2)))
        if not channels:
            continue
        widths = [20, 40]
        has_eht = "EHT Iftypes" in body or re.search(r"BW\s*=\s*(160|320)", body) is not None
        # VHT is not printed for 6 GHz, where HE is the baseline: an HE Iftype on a
        # 6 GHz band therefore implies 80 MHz even though no VHT block appears.
        if "VHT Capabilities" in body or has_eht or "HE Iftypes" in body:
            widths.append(80)
        # A width implies the narrower ones: 320 MHz hardware also runs 160.
        if has_eht or "160 MHz" in body:
            widths.append(160)
        if re.search(r"BW\s*=\s*320", body) or "320 MHz" in body:
            widths.append(320)
        if name == "2.4 GHz":
            widths = [w for w in widths if w <= 40]
        if name == "6 GHz":
            widths = [w for w in widths if w >= 20]
        # What the card can do in AP mode is not what it can do as a client: a laptop
        # that joins at 160 MHz may only beacon at 80. The AP section of `iw list` is
        # the only place that distinction is written down.
        ap_section = ""
        ap_match = re.search(r"Iftypes:\s*AP(.*?)(?=Iftypes:|\Z)", body, re.S)
        if ap_match:
            ap_section = ap_match.group(1)
        ap_widths = _widths_in(ap_section)
        # A width above the band's own maximum is noise from a neighbouring field:
        # 2.4 GHz caps at 40 and some firmware still prints "NSS set <= 80 MHz".
        if widths:
            top = max(widths)
            ap_widths = [w for w in ap_widths if w <= top]
        result["bands"][name] = {
            "channels": sorted(set(channels)),
            "widths": sorted(set(widths)),
            "ap_widths": [w for w in ap_widths if w in WIDTHS_ALL] or [],
        }
        if name == "6 GHz":
            result["supports_6ghz"] = True

    if re.search(r"^\s*\*\s*AP\s*$", text, re.MULTILINE):
        result["ap_mode"] = True

    # "valid interface combinations" describes what may run at the same time.
    combo_text = text.split("valid interface combinations", 1)[-1] if "valid interface combinations" in text else ""
    best_channels = 1
    for chunk in re.split(r"\n\s*\*\s+", combo_text):
        ap_max = re.search(r"#\{\s*AP\s*\}\s*<=\s*(\d+)", chunk)
        managed_max = re.search(r"#\{\s*managed[^}]*\}\s*<=\s*(\d+)", chunk)
        channels = re.search(r"#channels\s*<=\s*(\d+)", chunk)
        if not (ap_max and managed_max):
            continue
        if int(ap_max.group(1)) < 1 or int(managed_max.group(1)) < 1:
            continue
        result["concurrent_ap_sta"] = True
        if channels:
            best_channels = max(best_channels, int(channels.group(1)))
    result["concurrent_bands"] = best_channels
    if not result["ap_mode"]:
        result["concurrent_ap_sta"] = False
        result["concurrent_bands"] = 0
    return result


def parse_reg(text: str) -> dict:
    """Country code and the allowed frequency ranges from `iw reg get`."""
    country = ""
    # `iw reg get` prints "country 00: DFS-UNSET" for the world regulatory domain;
    # 00 is a valid two-character code, not a missing domain.
    match = re.search(r"country\s+([A-Z0-9]{2})", text)
    if match:
        country = match.group(1)
    ranges = []
    for range_match in re.finditer(r"\((\d{3,4})\s*-\s*(\d{3,4})\s*@\s*(\d+)", text):
        start, end, width = (int(range_match.group(1)), int(range_match.group(2)),
                             int(range_match.group(3)))
        ranges.append({"start_mhz": start, "end_mhz": end, "max_width_mhz": width})
    return {"country": country, "ranges": ranges}


def parse_nm_devices(text: str) -> List[dict]:
    """`nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device` -> one row per interface."""
    rows = []
    for line in text.splitlines():
        parts = line.split(":")
        if len(parts) < 3 or not parts[0]:
            continue
        rows.append({
            "interface": parts[0],
            "kind": parts[1],
            "state": parts[2],
            "connection": parts[3] if len(parts) > 3 else "",
        })
    return rows


@dataclass
class Detected:
    adapters: List[dict] = field(default_factory=list)
    wifi: dict = field(default_factory=dict)
    tools: Dict[str, bool] = field(default_factory=dict)
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "adapters": self.adapters,
            "wifi": self.wifi,
            "tools": self.tools,
            "notes": self.notes,
        }


class Detector:
    def __init__(self, runner: Optional[Runner] = None, which: Optional[Callable[[str], bool]] = None):
        self._run = runner or _default_runner
        self._which = which or (lambda name: shutil.which(name) is not None)

    def _text(self, argv: Sequence[str]) -> str:
        code, out, _err = self._run(argv, 5)
        return out if code == 0 else ""

    def tools(self) -> Dict[str, bool]:
        return {name: self._which(name) for name in ("iw", "nmcli", "hostapd", "dnsmasq", "ethtool")}

    def wifi_interface(self, adapters: List[dict]) -> str:
        for row in adapters:
            if row["kind"] == "wifi" and row["state"] in ("connected", "disconnected", "unavailable"):
                return row["interface"]
        return ""

    def detect(self) -> Detected:
        out = Detected()
        out.tools = self.tools()

        nm_devices = self.parse_devices()
        out.adapters = self.enrich(nm_devices)
        out.wifi = self.wifi_caps(out.adapters, out.tools, out.notes)

        if not out.adapters:
            out.notes.append("No network adapters were reported by NetworkManager.")
        if not out.tools.get("nmcli"):
            out.notes.append("NetworkManager is missing, so connections and hotspots cannot be changed.")
        return out

    def parse_devices(self) -> List[dict]:
        text = self._text(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device"])
        rows = parse_nm_devices(text)
        ip_text = self._text(["ip", "-o", "link"])
        macs = {}
        for line in ip_text.splitlines():
            match = re.match(r"\d+:\s+([^:@]+)[^:]*:.*link/ether\s+([0-9a-f:]{17})", line)
            if match:
                macs[match.group(1)] = match.group(2)
        for row in rows:
            row["mac"] = macs.get(row["interface"], "")
            try:
                speed = int(open(f"/sys/class/net/{row['interface']}/speed").read().strip())
                row["link_speed_mbps"] = speed if speed > 0 else None
            except (OSError, ValueError):
                row["link_speed_mbps"] = None
            try:
                row["driver"] = __import__("os").readlink(
                    f"/sys/class/net/{row['interface']}/device/driver").rsplit("/", 1)[-1]
            except OSError:
                row["driver"] = ""
        return rows

    def enrich(self, rows: List[dict]) -> List[dict]:
        """Add the address each adapter holds, so the UI can name the path to the client."""
        text = self._text(["ip", "-o", "-4", "addr", "show"])
        addresses = {}
        for line in text.splitlines():
            match = re.match(r"\d+:\s+(\S+)\s+inet\s+(\d+\.\d+\.\d+\.\d+)/(\d+)", line)
            if match:
                addresses[match.group(1)] = f"{match.group(2)}/{match.group(3)}"
        for row in rows:
            row["address"] = addresses.get(row["interface"], "")
            if row["kind"] == "wifi-p2p":
                row["hidden"] = True
        return [row for row in rows if not row.get("hidden")]

    def wifi_caps(self, adapters: List[dict], tools: Dict[str, bool], notes: List[str]) -> dict:
        interface = self.wifi_interface(adapters)
        caps = {
            "interface": interface,
            "phy": "",
            "driver": "",
            "bands": {},
            "ap_mode": False,
            "concurrent_ap_sta": False,
            "concurrent_bands": 0,
            "country": "",
            "supported_widths": [],
            "wifi_client": bool(interface),
        }
        if not interface:
            notes.append("No Wi-Fi adapter found; hotspot modes are unavailable.")
            return caps
        row = next((r for r in adapters if r["interface"] == interface), {})
        caps["driver"] = row.get("driver", "")

        if not tools.get("iw"):
            notes.append("The iw tool is missing, so band and channel capabilities cannot be read.")
            return caps

        phy_path = f"/sys/class/net/{interface}/phy80211/name"
        try:
            caps["phy"] = open(phy_path).read().strip()
        except OSError:
            caps["phy"] = ""

        listing = self._text(["iw", "list"])
        parsed = parse_iw_list(listing)
        caps.update({
            "bands": parsed["bands"],
            "ap_mode": parsed["ap_mode"],
            "concurrent_ap_sta": parsed["concurrent_ap_sta"],
            "concurrent_bands": parsed["concurrent_bands"],
        })

        # Run the iw we actually found: distros install it in /usr/bin, /usr/sbin or
        # /sbin, and a hardcoded /usr/sbin/iw fails on the ones that use another path.
        iw_bin = shutil.which("iw") or "iw"
        reg = parse_reg(self._text([iw_bin, "reg", "get"]))
        if not reg.get("country") and iw_bin != "iw":
            reg = parse_reg(self._text(["iw", "reg", "get"]))
        caps["country"] = reg.get("country", "")

        # A width is offered only when a band declares it; the union is what the picker shows.
        widths = sorted({w for band in caps["bands"].values() for w in band["widths"]})
        caps["supported_widths"] = widths or [20, 40]

        if not caps["ap_mode"]:
            notes.append("This Wi-Fi card does not support access point mode.")
        elif not caps["concurrent_ap_sta"]:
            notes.append("This card cannot serve a hotspot and stay on Wi-Fi at the same time; "
                         "only the dedicated mode is available.")
        elif caps["concurrent_bands"] < 2:
            notes.append("The radio can only use one channel at a time, so the hotspot shares the "
                         "uplink's band rather than running on a second one.")
        if "6 GHz" not in caps["bands"]:
            notes.append("No 6 GHz band on this card.")
        return caps


def detect(runner: Optional[Runner] = None, which: Optional[Callable[[str], bool]] = None) -> dict:
    return Detector(runner=runner, which=which).detect().to_dict()


def valid_widths(caps: dict, band: str, channel: Optional[int] = None) -> List[int]:
    """Widths offered for a band, restricted by the channel when regulation limits it."""
    band_caps = (caps.get("bands") or {}).get(band) or {}
    widths = list(band_caps.get("widths") or [])
    if not widths:
        return []
    if channel is not None and band == "2.4 GHz" and channel == 14:
        widths = [20]
    return [w for w in WIDTHS_ALL if w in widths]


def channels_for(caps: dict, band: str) -> List[int]:
    return list(((caps.get("bands") or {}).get(band) or {}).get("channels") or [])
