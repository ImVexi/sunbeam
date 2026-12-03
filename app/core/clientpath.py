"""Pick the path to the client, and the path to the internet, without asking.

The rule is fixed: a working cable beats a working wired link beats whatever network the
client is on. What is not fixed is which interface those are on a given machine, so
everything is by kind and by observed state.

Switching is deliberately reluctant — a candidate must be healthy on consecutive polls
before it replaces a path that still works. Unplugging is different: when the current
path disappears the best healthy candidate takes over at once, because there is nothing
left to be reluctant about.
"""

from __future__ import annotations

from typing import Dict, List, Optional

PRIORITY = {"usb": 0, "ethernet": 1, "wifi": 2, "hotspot": 3}

LABELS = {"usb": "USB-C", "ethernet": "Ethernet", "wifi": "Wi-Fi", "hotspot": "Hotspot"}


def label(kind: str) -> str:
    return LABELS.get(kind or "", (kind or "").title())

# A link is healthy when it is up and has an address. "idle" means no traffic is moving
# through it right now, which is exactly what a standby Wi-Fi link looks like — treating
# it as dead made a preferred Wi-Fi transport impossible to select while the cable was in.
UNHEALTHY_STATES = ("", "disconnected", "unavailable", "unmanaged", "down", "carrier-down")


def is_healthy(link: dict) -> bool:
    """A link counts when it is up with an address and has not been marked unreachable."""
    if link.get("reachable") is False:
        return False
    if not link.get("address"):
        return False
    return (link.get("state") or "").lower() not in UNHEALTHY_STATES


def rank(link: dict, preferred: str = "auto") -> int:
    """Order links: the preferred kind first when it is alive, then the fixed ladder."""
    kind = link.get("kind") or ""
    if preferred and preferred != "auto":
        return 0 if kind == preferred else 1 + PRIORITY.get(kind, 9)
    return PRIORITY.get(kind, 9)


def best_link(links: List[dict], preferred: str = "auto") -> Optional[dict]:
    healthy = [link for link in links if is_healthy(link)]
    if not healthy:
        return None
    return sorted(healthy, key=lambda link: (rank(link, preferred),
                                             link.get("interface") or ""))[0]


def choose(links: List[dict], previous: Optional[str] = None, streak: int = 0,
           threshold: int = 2, preferred: str = "auto") -> dict:
    """Return which interface carries the client, plus why.

    `streak` is how many consecutive polls the best candidate has been seen healthy; the
    caller passes the returned value back in. `threshold` is how many it needs before it
    displaces a path that still works.
    """
    winner = best_link(links, preferred)
    if winner is None:
        return {
            "interface": "",
            "kind": "",
            "reason": "No interface is carrying a client right now.",
            "streak": 0,
            "switched": bool(previous),
        }

    current = next((link for link in links if link.get("interface") == previous), None)
    if current is not None and is_healthy(current) and rank(current) == rank(winner):
        return {
            "interface": current["interface"],
            "kind": current.get("kind", ""),
            "reason": "Staying on the path already in use.",
            "streak": 0,
            "switched": False,
        }

    if current is not None and is_healthy(current):
        # A better class of link appeared. Confirm it before moving the client.
        new_streak = streak + 1
        if new_streak < threshold:
            return {
                "interface": current["interface"],
                "kind": current.get("kind", ""),
                "reason": f"Waiting for {winner.get('kind')} to settle before switching.",
                "streak": new_streak,
                "switched": False,
                "pending": winner["interface"],
            }
        return {
            "interface": winner["interface"],
            "kind": winner.get("kind", ""),
            "reason": f"Switched to {winner.get('kind')} — it is confirmed reachable and ranks higher.",
            "streak": 0,
            "switched": True,
        }

    if previous and current is None:
        reason = "The previous path disappeared; moved to the best remaining link."
    elif previous:
        reason = "The previous path stopped answering; moved to the best remaining link."
    else:
        reason = "First healthy link chosen."
    return {
        "interface": winner["interface"],
        "kind": winner.get("kind", ""),
        "reason": reason,
        "streak": 0,
        "switched": bool(previous) and previous != winner["interface"],
    }


def internet_source(links: List[dict]) -> dict:
    """Wired internet wins over Wi-Fi; if neither is up, say so instead of guessing."""
    for kind in ("ethernet", "usb"):
        for link in links:
            if link.get("kind") == kind and is_healthy(link) and link.get("has_route"):
                return {"kind": kind, "interface": link["interface"],
                        "reason": f"Internet over {kind}."}
    for link in links:
        if link.get("kind") == "wifi" and is_healthy(link):
            return {"kind": "wifi", "interface": link["interface"], "reason": "Internet over Wi-Fi."}
    return {"kind": "", "interface": "", "reason": "No interface has a working route to the internet."}


def describe(link: Optional[dict], internet: dict, uplink_wifi: Optional[dict] = None) -> Dict[str, str]:
    """Flatten the chosen path into the read-only rows the Network page shows."""
    if not link:
        return {
            "path": "No connection",
            "internet": internet.get("reason") or "None",
            "band": "—",
            "channel": "—",
            "width": "—",
            "address": "—",
        }
    uplink_wifi = uplink_wifi or {}
    wired = (link.get("kind") in ("usb", "ethernet"))
    if wired:
        # A cable has no band, channel or width. Saying so is better than borrowing the
        # Wi-Fi uplink's numbers and implying they describe the path to the client.
        band, channel, width = "Wired", "Wired", "Wired"
    else:
        band = link.get("band") or uplink_wifi.get("band") or "—"
        channel_no = link.get("channel") or uplink_wifi.get("channel") or 0
        width_no = link.get("width") or uplink_wifi.get("width") or 0
        channel = f"Channel {channel_no}" if channel_no else "—"
        width = f"{width_no} MHz" if width_no else "—"

    internet_kind = internet.get("kind") or ""
    internet_label = label(internet_kind) if internet_kind else "None"
    if internet_kind and internet.get("interface"):
        internet_label = f"{internet_label} · {internet['interface']}"

    return {
        "path": f"{label(link.get('kind'))} · {link['interface']}",
        "internet": internet_label,
        "band": band,
        "channel": channel,
        "width": width,
        "address": link.get("address") or "—",
    }
