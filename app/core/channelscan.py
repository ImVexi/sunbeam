"""Pick a channel from what is actually in the air, not from a default table.

"Automatic" used to mean a fixed pair chosen for the machine rather than for the room.
This module reads a scan of nearby access points and scores candidate blocks by how much
of each one is already occupied, then picks the widest block that is still quiet.

Pure functions over text so the choice can be tested without a radio.
"""

from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional, Tuple

# 5 GHz channels in 20 MHz steps, split by what an access point may use without a radar
# check in the US. DFS is excluded on purpose: this radio would not start an AP there.
NON_DFS_5GHZ = (36, 40, 44, 48, 149, 153, 157, 161, 165)
DFS_5GHZ = tuple(range(52, 65, 4)) + tuple(range(100, 145, 4))

# An access point this loud is worth avoiding; weaker ones are neighbours that will not
# ruin a stream.
LOUD_DBM = -75


class Nearby:
    __slots__ = ("bssid", "channel", "signal", "width", "ssid")

    def __init__(self, channel: int, signal: int, width: int = 20, ssid: str = "", bssid: str = ""):
        self.channel = channel
        self.signal = signal
        self.width = width
        self.ssid = ssid
        self.bssid = bssid

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Nearby(ch={self.channel}, sig={self.signal}, w={self.width}, ssid={self.ssid!r})"


_CHAN_LINE = re.compile(r"^\s*\*?\s*(\d+)\s+(-?\d+)\s*dBm", re.M)


def parse_scan(text: str) -> List[Nearby]:
    """Parse `iw dev <if> scan` output into nearby access points.

    Only channel, signal and the advertised HT/VHT width are useful here; everything else
    in the dump is about capabilities we are not choosing between.
    """
    found: List[Nearby] = []
    for block in re.split(r"^BSS ", text or "", flags=re.M)[1:]:
        channel = 0
        signal = -100
        width = 20
        ssid = ""
        match = re.search(r"^\s*DS Parameter set: channel (\d+)", block, re.M)
        if match:
            channel = int(match.group(1))
        else:
            match = re.search(r"^\s*\* primary channel: (\d+)", block, re.M)
            if match:
                channel = int(match.group(1))
        match = re.search(r"signal:\s*(-?\d+(?:\.\d+)?)\s*dBm", block)
        if match:
            signal = int(float(match.group(1)))
        match = re.search(r"^\s*SSID: (.+)$", block, re.M)
        if match:
            ssid = match.group(1).strip()
        match = re.search(r"channel width:\s*(\d+) MHz", block)
        if match:
            width = int(match.group(1))
        if channel:
            found.append(Nearby(channel=channel, signal=signal, width=width, ssid=ssid))
    return found


def parse_nmcli_wifi_list(text: str) -> List[Nearby]:
    """Parse `nmcli -t -f CHAN,SIGNAL,FREQ,SSID device wifi list` (SSID last, colons and all)."""
    found: List[Nearby] = []
    for line in (text or "").splitlines():
        parts = line.split(":")
        if len(parts) < 4:
            continue
        chan, signal = parts[0].strip(), parts[1].strip()
        if not chan.isdigit() or not signal.lstrip("-").isdigit():
            continue
        # nmcli reports signal as a percentage of quality, not dBm. 100 is "next to it",
        # 0 is "barely there"; the usual mapping is dBm ~= percent / 2 - 100. Reading the
        # percentage as -dBm made every nearby network look deafening.
        value = int(signal)
        if value >= 0:
            value = value // 2 - 100
        signal = value
        ssid = ":".join(parts[3:]).strip()
        partner = 0
        if parts[2].strip().isdigit():
            freq = int(parts[2])
            if 5925 <= freq <= 7125:
                partner = -1  # 6 GHz: a separate band, not a competitor for 5 GHz
        found.append(Nearby(channel=int(chan), signal=int(value), ssid=ssid))
    return [ap for ap in found if ap.channel > 0 and ap.channel != 0]


# 5 GHz is not a contiguous numbering: blocks are defined, not computed. Each tuple is one
# 80 MHz group, which is also the pair and single-channel sets inside it.
GROUPS_5GHZ = (
    (36, 40, 44, 48),
    (52, 56, 60, 64),
    (100, 104, 108, 112),
    (116, 120, 124, 128),
    (132, 136, 140, 144),
    (149, 153, 157, 161),
    (165,),
)


def _group_for(channel: int) -> Tuple[int, ...]:
    for group in GROUPS_5GHZ:
        if channel in group:
            return group
    return (channel,)


def block_for(channel: int, width: int) -> Tuple[int, ...]:
    """The 20 MHz channels a block of `width` occupies when anchored at `channel`."""
    if width <= 20:
        return (channel,)
    if channel <= 14:  # 2.4 GHz: a 40 MHz block straddles its neighbours
        return tuple(range(max(1, channel - 4), min(14, channel + 5)))
    group = _group_for(channel)
    if len(group) == 1:
        return group
    if width <= 40:
        index = group.index(channel)
        start = index - (index % 2)
        return tuple(group[start:start + 2])
    return tuple(group)


def interference(nearby: Iterable[Nearby], block: Tuple[int, ...]) -> int:
    """How many loud access points overlap a candidate block."""
    count = 0
    for ap in nearby:
        if ap.signal < LOUD_DBM:
            continue
        if set(block_for(ap.channel, max(20, ap.width))) & set(block):
            count += 1
    return count


def _candidates(width: int) -> List[int]:
    if width >= 80:
        # Only anchors that leave room for the whole block inside non-DFS spectrum.
        return [c for c in (36, 44, 149) if c in NON_DFS_5GHZ]
    if width == 40:
        return [c for c in NON_DFS_5GHZ if c in (36, 44, 149, 157)]
    return list(NON_DFS_5GHZ)


def best_5ghz(nearby: List[Nearby], widths: Iterable[int] = (80, 40, 20)) -> Dict[str, object]:
    """Widest block that is quiet enough, with the reason it won.

    Wider is better until it is not: an 80 MHz block that overlaps two loud neighbours
    will deliver less than a clean 40, so the widths are tried from widest to narrowest
    and the first acceptable one wins.
    """
    tolerance = {80: 0, 40: 1, 20: 2}
    for width in widths:
        best: Optional[Tuple[int, int]] = None
        for channel in _candidates(width):
            score = interference(nearby, block_for(channel, width))
            if best is None or score < best[0]:
                best = (score, channel)
        if best is not None and best[0] <= tolerance.get(width, 0):
            score, channel = best
            reason = ("no nearby access points overlap it" if score == 0 else
                      f"{score} loud neighbour(s) overlap it")
            return {"channel": channel, "width": width, "interference": score,
                    "reason": f"channel {channel} at {width} MHz: {reason}"}
    return {"channel": 36, "width": 20, "interference": 0,
            "reason": "channel 36 at 20 MHz: every wider block was crowded"}


def best_for_band(band: str, nearby: List[Nearby], widths: Iterable[int]) -> Dict[str, object]:
    """Band-aware entry point. 2.4 GHz is decided by which of 1/6/11 is quietest."""
    if str(band).replace(" ", "").startswith("2.4"):
        best = None
        for channel in (1, 6, 11):
            score = interference(nearby, (channel,))
            if best is None or score < best[0]:
                best = (score, channel)
        score, channel = best if best else (0, 6)
        width = 40 if score == 0 and 40 in set(widths) else 20
        return {"channel": channel, "width": width, "interference": score,
                "reason": f"channel {channel}: {score} loud neighbour(s) on 1/6/11"}
    return best_5ghz(nearby, widths)
