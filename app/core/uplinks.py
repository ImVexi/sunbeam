"""Automatic network uplink selection for Linux hosts.

This module discovers, classifies, and selects the best available internet uplink
(ethernet or wifi), keeping passthrough working across switches without pinning to
specific interface names. All network operations are injectable so tests remain hermetic.

Design decisions:
- Classification: Ethernet > WiFi > others. Excludes loopback, docker, veth.
- Health: Requires both link-up AND active internet path (DNS + TCP probes).
- Anti-flap: Hold-down period (5s default) before switch, failure threshold (2 consecutive).
- Apply: Returns a plan as immutable data; execution is optional and subprocess-injectable.
- Settings: Dataclass tree serializable to JSON, following service.py conventions.
- Status: Returns active uplink, reason, and per-interface health with None for unmeasured.

No Qt, polkit, or live network config here — this is pure, unit-testable Python.
All system calls (subprocess, nmcli, nftables) go through the injectable runner.
"""

from __future__ import annotations

import json
import logging
import os
import re
import socket
import subprocess
import time
from dataclasses import dataclass, field, replace, asdict
from enum import Enum
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

# USB gadget drivers a phone or tablet uses when it is tethered. A real USB
# Ethernet dongle binds a NIC driver (r8152, ax88179_178a, ...) instead, so the
# driver - not the interface name - decides whether the link is an uplink.
_USB_GADGET_DRIVERS = frozenset({"cdc_ncm", "cdc_mbim", "ipheth", "rndis_host", "rndis_wlan"})
_APPLE_USB_VENDOR = "05ac"
_SYSFS_NET = "/sys/class/net"

# udev names a USB Ethernet interface enx<mac> when it has no PCI slot id, and
# predictable names encode the USB port path as enp<slot>u<port>[c<cfg>][i<intf>].
_USB_MAC_NAME = re.compile(r"^enx[0-9a-f]{12}$")
_USB_PATH_NAME = re.compile(r"^en\w*u\d+")


def _read_sysfs(path: str) -> str:
    try:
        with open(path) as handle:
            return handle.read().strip()
    except OSError:
        return ""


def _usb_identity(name: str) -> Tuple[str, str]:
    """(driver, USB vendor id) for an interface, empty strings when not known.

    Read live from sysfs so classification reflects the device rather than its
    name. Both are empty for interfaces that do not exist, which is what keeps
    the name-only fallbacks below testable and useful.
    """
    device = f"{_SYSFS_NET}/{name}/device"
    try:
        driver = os.path.basename(os.readlink(f"{device}/driver"))
    except OSError:
        driver = ""
    for candidate in (f"{device}/idVendor", f"{device}/../idVendor", f"{device}/../../idVendor"):
        vendor = _read_sysfs(candidate)
        if vendor:
            return driver, vendor.lower()
    return driver, ""

# Type alias for a subprocess runner: (argv, timeout) -> (returncode, stdout, stderr)
Runner = Callable[[List[str], int], Tuple[int, str, str]]


def _default_runner(argv: List[str], timeout: int = 5) -> Tuple[int, str, str]:
    """Execute a shell command and return (returncode, stdout, stderr)."""
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as error:
        return 1, "", str(error)
    return done.returncode, done.stdout, done.stderr


def _tcp_probe(ip: str = "1.1.1.1", port: int = 443, timeout: float = 2) -> bool:
    """Can this Host reach the internet? A TCP connect, nothing else.

    This used to shell out to `nc`, which is not installed on the Host. Every probe then
    exited 127 and the answer was "link up but no internet" on every interface, forever -
    a missing binary reported as a dead network. The kernel is the source of truth here,
    and a socket needs nothing installed.
    """
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


def _dns_probe(ip: str = "1.1.1.1", port: int = 53, timeout: float = 2) -> bool:
    """Reach a public resolver over TCP. Kept separate so a blocked 443 still speaks."""
    return _tcp_probe(ip, port, timeout)


class InterfaceType(Enum):
    """Classification of network interfaces."""
    INTERNET_UPLINK_ETHERNET = "internet_ethernet"
    INTERNET_UPLINK_WIFI = "internet_wifi"
    CLIENT_LINK_USB = "client_usb"
    CLIENT_LINK_HOTSPOT = "client_hotspot"
    IGNORED = "ignored"


@dataclass(frozen=True)
class Interface:
    """A network interface and its classification."""
    name: str
    type: InterfaceType
    metric: int = 100  # Higher = less preferred; used for tie-breaking within same type
    
    @property
    def is_uplink(self) -> bool:
        return self.type in (InterfaceType.INTERNET_UPLINK_ETHERNET, 
                             InterfaceType.INTERNET_UPLINK_WIFI)
    
    @property
    def is_client_link(self) -> bool:
        return self.type in (InterfaceType.CLIENT_LINK_USB, 
                             InterfaceType.CLIENT_LINK_HOTSPOT)
    
    @property
    def rank(self) -> Tuple[int, int]:
        """Sort key: (type_priority, metric). Lower values = more preferred."""
        priority = {
            InterfaceType.INTERNET_UPLINK_ETHERNET: 0,
            InterfaceType.INTERNET_UPLINK_WIFI: 1,
            InterfaceType.CLIENT_LINK_USB: 2,
            InterfaceType.CLIENT_LINK_HOTSPOT: 3,
            InterfaceType.IGNORED: 999,
        }
        return (priority.get(self.type, 999), self.metric)


@dataclass(frozen=True)
class InterfaceHealth:
    """Health status of an interface."""
    name: str
    link_up: bool
    has_internet: Optional[bool]  # None = unmeasured, True = confirmed, False = down
    reason: str = ""


@dataclass(frozen=True)
class Plan:
    """Immutable plan describing network changes needed."""
    active_uplink: str  # Interface name to use
    # NAT/masquerade rules for client subnets toward active_uplink
    nat_rules: List[Dict[str, str]] = field(default_factory=list)
    # Forwarding rules
    forward_rules: List[Dict[str, str]] = field(default_factory=list)
    # Whether to enable IP forwarding
    enable_forwarding: bool = True
    # Description of the plan
    reason: str = ""


@dataclass
class UplinkSettings:
    """Configuration for uplink selection and failover."""
    enabled: bool = True
    priority_order: List[str] = field(default_factory=lambda: ["ethernet", "wifi"])
    forced_uplink: Optional[str] = None
    allow_fallback: bool = True
    client_subnets: List[str] = field(default_factory=lambda: ["10.42.0.0/24", "10.42.1.0/24"])
    passthrough_enabled: bool = True
    # Hold-down period before switching to a new uplink (seconds)
    hold_down_secs: float = 5.0
    # Number of consecutive failures before abandoning current uplink
    failure_threshold: int = 2
    # Per-connection capability switches, keyed by interface name:
    # {"eth0": {"internet": True, "streaming": False}}. Missing means both on.
    connections: Dict[str, Dict[str, bool]] = field(default_factory=dict)

    def allows(self, interface: str, purpose: str) -> bool:
        """Whether a connection may be used for 'internet' or 'streaming'."""
        flags = self.connections.get(interface) or {}
        return bool(flags.get(purpose, True))

    def set_connection(self, interface: str, **flags: Optional[bool]) -> None:
        """Update toggles for one connection; unknown purposes are ignored."""
        row = self.connections.setdefault(interface, {})
        for purpose in ("internet", "streaming"):
            value = flags.get(purpose)
            if value is not None:
                row[purpose] = bool(value)

    def to_dict(self) -> Dict:
        """Serialize to dict for JSON."""
        return {
            "enabled": self.enabled,
            "priority_order": self.priority_order,
            "forced_uplink": self.forced_uplink,
            "allow_fallback": self.allow_fallback,
            "client_subnets": self.client_subnets,
            "passthrough_enabled": self.passthrough_enabled,
            "hold_down_secs": self.hold_down_secs,
            "failure_threshold": self.failure_threshold,
            "connections": {k: dict(v) for k, v in self.connections.items()},
        }
    
    @classmethod
    def from_dict(cls, data: Dict) -> "UplinkSettings":
        """Deserialize from dict. Tolerant of missing keys."""
        return cls(
            enabled=data.get("enabled", True),
            priority_order=data.get("priority_order", ["ethernet", "wifi"]),
            forced_uplink=data.get("forced_uplink"),
            allow_fallback=data.get("allow_fallback", True),
            client_subnets=data.get("client_subnets", ["10.42.0.0/24", "10.42.1.0/24"]),
            passthrough_enabled=data.get("passthrough_enabled", True),
            hold_down_secs=data.get("hold_down_secs", 5.0),
            failure_threshold=data.get("failure_threshold", 2),
            connections={
                str(k): {p: bool(v) for p, v in (row or {}).items() if p in ("internet", "streaming")}
                for k, row in (data.get("connections") or {}).items()
                if isinstance(row, dict)
            },
        )


class UplinkSelector:
    """Discovers, classifies, and selects the best network uplink."""
    
    def __init__(self, runner: Optional[Runner] = None, 
                 health_prober: Optional[Callable] = None):
        """
        Args:
            runner: Subprocess runner (injectable for testing). Defaults to _default_runner.
            health_prober: Function to probe uplink health (injectable). 
                          Defaults to built-in DNS+TCP probe.
        """
        self.runner = runner or _default_runner
        self.health_prober = health_prober or self._default_health_probe
        self.settings = UplinkSettings()
        
        # State for anti-flap logic
        self._active_uplink: Optional[str] = None
        self._candidate_uplink: Optional[str] = None
        self._candidate_since: float = 0.0
        self._consecutive_failures: int = 0
    
    def discover_interfaces(self) -> List[Interface]:
        """Enumerate network interfaces and classify them.
        
        Returns sorted list (best candidates first) based on built-in priority.
        Classification rules:
        - Exclude loopback, docker bridges, veth pairs
        - Ethernet interfaces (eth*, en*) -> INTERNET_UPLINK_ETHERNET
        - WiFi interfaces (wlan*, wlp*) with no hotspot flag -> INTERNET_UPLINK_WIFI
        - WiFi hotspot interfaces or iface names matching patterns -> CLIENT_LINK_HOTSPOT
        - USB gadget (usb*, ncm*) -> CLIENT_LINK_USB
        - Others -> IGNORED
        """
        interfaces: List[Interface] = []
        
        # Query interfaces with ip link show
        rc, stdout, _ = self.runner(["ip", "link", "show"], timeout=5)
        if rc != 0:
            logger.warning("Failed to discover interfaces: ip link show failed")
            return interfaces
        
        # Parse output: "2: eth0: <BROADCAST,MULTICAST,UP,LOWER_UP> ..."
        for line in stdout.splitlines():
            parts = line.split()
            if not parts or not parts[0].endswith(":"):
                continue
            
            name = parts[1].rstrip(":")
            if not name or name == "lo":
                continue
            
            iface = self._classify_interface(name)
            if iface.type != InterfaceType.IGNORED:
                interfaces.append(iface)
        
        # Sort by rank (best candidates first)
        interfaces.sort(key=lambda i: i.rank)
        return interfaces
    
    def _classify_interface(self, name: str) -> Interface:
        """Classify a single interface by driver, then by name.

        The driver is the reliable signal: the same enx<mac> name is a phone
        tether (gadget driver) or a USB Ethernet dongle (NIC driver), and only
        sysfs tells them apart. Name shapes remain as the fallback for
        interfaces that are not present (tests, unplugged hardware).
        """
        # Exclude docker, veth
        if name.startswith(("docker", "veth", "br-")):
            return Interface(name, InterfaceType.IGNORED)

        driver, vendor = _usb_identity(name)
        if driver in _USB_GADGET_DRIVERS:
            return Interface(name, InterfaceType.CLIENT_LINK_USB, metric=0)
        if driver == "cdc_ether" and vendor == _APPLE_USB_VENDOR:
            return Interface(name, InterfaceType.CLIENT_LINK_USB, metric=0)
        if vendor == _APPLE_USB_VENDOR and name.startswith(("usb", "en")):
            # iPhone/iPad tether: Apple's vendor id is conclusive even when the
            # driver symlink is unreadable.
            return Interface(name, InterfaceType.CLIENT_LINK_USB, metric=0)

        # Ethernet uplink
        if name.startswith(("eth", "en")):
            if not driver and (_USB_MAC_NAME.match(name) or _USB_PATH_NAME.match(name)):
                # No device to ask: enx<mac> and enp…u<port>… are USB-attached.
                return Interface(name, InterfaceType.CLIENT_LINK_USB, metric=0)
            if name.startswith("enp") and "s" in name:  # enp*s* = PCI device
                return Interface(name, InterfaceType.INTERNET_UPLINK_ETHERNET, metric=0)
            return Interface(name, InterfaceType.INTERNET_UPLINK_ETHERNET, metric=1)
        
        # WiFi uplink. `wlx<mac>` is the udev name when the card has no PCI slot id.
        if name.startswith(("wlan", "wlp", "wlx")):
            # Check if it's a hotspot (names like wlan-hotspot, etc.)
            if "hotspot" in name.lower() or name.endswith("-ap"):
                return Interface(name, InterfaceType.CLIENT_LINK_HOTSPOT, metric=1)
            return Interface(name, InterfaceType.INTERNET_UPLINK_WIFI, metric=0)
        
        # USB gadget / client link
        if name.startswith(("usb", "ncm", "cdc")):
            return Interface(name, InterfaceType.CLIENT_LINK_USB, metric=0)
        
        # Hotspot patterns
        if "hotspot" in name.lower() or name.endswith(("-ap", "-guest")):
            return Interface(name, InterfaceType.CLIENT_LINK_HOTSPOT, metric=0)
        
        return Interface(name, InterfaceType.IGNORED)
    
    def _default_health_probe(self, interface: str) -> Optional[bool]:
        """Probe an interface for internet connectivity.
        
        Returns True if healthy, False if link is up but no internet, None if link is down.
        Uses both link state and active probes (DNS + TCP).
        """
        # First check if link is actually up
        rc, stdout, _ = self.runner(["ip", "link", "show", interface], timeout=5)
        if rc != 0:
            return None
        
        # Look for "UP" in output
        if "UP" not in stdout or "LOWER_UP" not in stdout:
            return None
        
        # Link is up; now probe for internet. Either proof is enough: some networks
        # drop 443 and some drop bare TCP/53, and a Host that can reach either one is
        # not offline.
        return _tcp_probe() or _dns_probe()
    
    def health(self, interfaces: Optional[List[Interface]] = None) -> Dict[str, InterfaceHealth]:
        """Get health status of all interfaces (or just uplinks if interfaces is None).
        
        Returns dict keyed by interface name. Unmeasured health (health_prober returns None)
        is recorded as None.
        """
        if interfaces is None:
            interfaces = self.discover_interfaces()
        
        result = {}
        for iface in interfaces:
            if not iface.is_uplink:
                continue
            
            # Check link state
            rc, stdout, _ = self.runner(["ip", "link", "show", iface.name], timeout=5)
            link_up = rc == 0 and "LOWER_UP" in stdout
            
            # Probe for internet (only if link is up)
            has_internet = None
            if link_up:
                has_internet = self.health_prober(iface.name)
            
            reason = ""
            if not link_up:
                reason = "Link is down"
            elif has_internet is False:
                reason = "Link up but no internet"
            elif has_internet is True:
                reason = "Healthy"
            
            result[iface.name] = InterfaceHealth(
                name=iface.name,
                link_up=link_up,
                has_internet=has_internet,
                reason=reason
            )
        
        return result
    
    def select_uplink(self, interfaces: Optional[List[Interface]] = None,
                      health_map: Optional[Dict[str, InterfaceHealth]] = None) -> str:
        """Select the best uplink based on settings and health.
        
        Implements anti-flap logic:
        - If forced_uplink is set, prefer it (with fallback if allow_fallback=True)
        - Otherwise, pick the highest-priority uplink that is healthy
        - Hold-down: don't switch to a candidate until it's been healthy for hold_down_secs
        - Failure threshold: require failure_threshold consecutive failures before abandoning current
        
        Returns the selected interface name, or empty string if no uplink is available.
        """
        if interfaces is None:
            interfaces = self.discover_interfaces()
        if health_map is None:
            health_map = self.health(interfaces)
        
        # Uplinks only, minus any the user has switched off for internet use
        uplinks = [i for i in interfaces if i.is_uplink and self.settings.allows(i.name, "internet")]
        uplinks.sort(key=lambda i: i.rank)
        
        # Check if forced uplink is requested
        if self.settings.forced_uplink:
            forced = next((i for i in uplinks if i.name == self.settings.forced_uplink), None)
            if forced and health_map.get(forced.name, InterfaceHealth(forced.name, False, None)).has_internet:
                self._active_uplink = forced.name
                self._candidate_uplink = None
                self._consecutive_failures = 0
                return forced.name
            
            if not self.settings.allow_fallback:
                # Forced uplink unavailable and no fallback allowed
                return self._active_uplink or ""
        
        # Pick the best available uplink by priority
        best_healthy = None
        for iface in uplinks:
            health = health_map.get(iface.name, InterfaceHealth(iface.name, False, None))
            if health.has_internet:
                best_healthy = iface
                break
        
        if best_healthy:
            # We found a healthy uplink
            now = time.time()
            if best_healthy.name == self._active_uplink:
                # Already active, keep it
                self._consecutive_failures = 0
                self._candidate_uplink = None
                return best_healthy.name
            
            if best_healthy.name != self._candidate_uplink:
                # New candidate; start hold-down timer
                self._candidate_uplink = best_healthy.name
                self._candidate_since = now
                # If no current active uplink, switch immediately
                if not self._active_uplink:
                    self._active_uplink = best_healthy.name
                    self._candidate_uplink = None
                    self._consecutive_failures = 0
                    return best_healthy.name
                return self._active_uplink
            
            # Same candidate; check if hold-down has expired
            if now - self._candidate_since >= self.settings.hold_down_secs:
                # Hold-down expired; switch to candidate
                self._active_uplink = best_healthy.name
                self._candidate_uplink = None
                self._consecutive_failures = 0
                return best_healthy.name
            
            return self._active_uplink or ""  # Still in hold-down
        
        # No healthy uplinks found
        if self._active_uplink:
            self._consecutive_failures += 1
            if self._consecutive_failures >= self.settings.failure_threshold:
                # Current uplink has failed consistently; give up
                self._active_uplink = None
                self._candidate_uplink = None
                self._consecutive_failures = 0
        
        return self._active_uplink or ""
    
    def plan(self, active_uplink: str) -> Plan:
        """Generate a plan for applying the selected uplink.
        
        Returns an immutable Plan with:
        - Active uplink interface name
        - NAT/masquerade rules for each client subnet
        - Forwarding rules
        - IP forwarding state
        """
        if not active_uplink or not self.settings.passthrough_enabled:
            return Plan(active_uplink="", reason="Passthrough disabled or no active uplink")
        
        nat_rules = []
        forward_rules = []
        
        # Generate NAT rules for each client subnet toward the active uplink
        for subnet in self.settings.client_subnets:
            nat_rules.append({
                "action": "masquerade",
                "subnet": subnet,
                "out_interface": active_uplink,
            })
            forward_rules.append({
                "action": "forward",
                "subnet": subnet,
                "out_interface": active_uplink,
            })
        
        return Plan(
            active_uplink=active_uplink,
            nat_rules=nat_rules,
            forward_rules=forward_rules,
            enable_forwarding=True,
            reason=f"Forward {len(self.settings.client_subnets)} client subnets via {active_uplink}",
        )
    
    def apply(self, plan: Plan, dry_run: bool = True) -> Dict[str, bool]:
        """Apply a plan to the system.
        
        Args:
            plan: The Plan to apply.
            dry_run: If True, don't execute anything; just validate (default True for safety).
        
        Returns dict with per-rule execution status.
        """
        if dry_run:
            logger.info(f"[DRY RUN] Would apply plan: {plan.reason}")
            return {"dry_run": True, "applied": False}
        
        result = {"applied": True}
        
        # Enable IP forwarding
        if plan.enable_forwarding:
            rc, _, _ = self.runner(["sysctl", "-w", "net.ipv4.ip_forward=1"], timeout=5)
            result["ip_forward"] = rc == 0
        
        # Apply NAT rules (nftables)
        for rule in plan.nat_rules:
            rc, _, _ = self.runner([
                "nft", "add", "rule", "inet", "nat", "postrouting",
                f"oif {rule['out_interface']} masquerade"
            ], timeout=5)
            result[f"nat_{rule['subnet']}"] = rc == 0
        
        return result
    
    def status(self) -> Dict:
        """Return current uplink selection status.
        
        Returns dict with:
        - active_uplink: selected interface name or ""
        - reason: why it was selected
        - interfaces: dict of per-interface health
        - latency: dict of latency samples (optional, None if unmeasured)
        """
        interfaces = self.discover_interfaces()
        health_map = self.health(interfaces)
        active = self.select_uplink(interfaces, health_map)
        
        return {
            "active_uplink": active,
            "reason": f"Selected {active}" if active else "No uplink available",
            "interfaces": {
                name: {
                    "link_up": health.link_up,
                    "has_internet": health.has_internet,
                    "reason": health.reason,
                }
                for name, health in health_map.items()
            },
            "latency": None,  # Can be filled in later by caller
        }
