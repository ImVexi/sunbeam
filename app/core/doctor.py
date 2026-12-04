"""`sunbeam doctor`: one read-only report of whether this machine can run Sunbeam.

Every probe is best-effort.  A probe that raises, times out or finds a tool missing
turns into a ``warn``/``unknown`` line with a one-line hint - it never takes the rest
of the report down with it.  The same report is what ``sunbeam doctor --json`` emits,
so bug reports can carry the machine state without leaking identifiers.

Design rules
------------
* Subprocesses always run with ``LC_ALL=C`` and a timeout of at most 5 seconds, so
  parsing does not depend on the user's locale and a hung daemon cannot hang doctor.
* Parsing of ``iw``, ``ufw``, ``kscreen-doctor`` and ``nmcli`` output is delegated to
  the existing modules instead of being re-implemented here.
* Output is redacted before it leaves this module: MAC addresses, serial numbers,
  hostnames, usernames and home paths, SSIDs, tokens and public IP addresses.  RFC1918
  addresses stay readable because subnet conflicts are the point of the interface check.

Exit status is 0 for ok/warn/unknown and 1 only when a check actually fails.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple, cast

from app.core import connectors, environment, kscreen, netcaps, wifi_caps
from app.core.net import parse_ufw_status

# Paths the installer owns; patched in tests.
HELPER_PATH = "/usr/local/lib/sunbeam/display-priv"
SUDOERS_PATH = "/etc/sudoers.d/sunbeam"
OS_RELEASE_PATH = "/etc/os-release"

STATUSES = ("ok", "warn", "fail", "unknown")

# What a working streaming setup needs; anything else is a per-feature tool.
CORE_TOOLS = ("sunshine", "kscreen-doctor", "nmcli", "iw", "ip")
FEATURE_TOOLS = {
    "krfb-virtualmonitor": "virtual display (needs Plasma 6 KWin)",
    "hostapd": "hotspot without NetworkManager",
    "dnsmasq": "hotspot DHCP/DNS",
    "ufw": "firewall integration (ufw)",
    "firewall-cmd": "firewall integration (firewalld)",
}

# The subnets Sunbeam hands to the iPad.  An uplink that already uses one of them
# makes client detection ambiguous, which is why the interface check looks for it.
CLIENT_SUBNETS = (ipaddress.ip_network("10.42.0.0/24"), ipaddress.ip_network("10.42.1.0/24"))

SUNSHINE_TCP = {47984, 47989, 47990, 48010}
SUNSHINE_UDP = {47998, 47999, 48000}

GPU_DRIVERS = {
    "i915": "intel",
    "xe": "intel",
    "amdgpu": "amd",
    "radeon": "amd",
    "nvidia": "nvidia",
    "nvidia-drm": "nvidia",
    "nouveau": "nvidia",
}

# Encoder family per kernel driver.  nouveau is deliberately "none": it has no
# working hardware H.264 encoder, so recommending it would be a lie.
ENCODER_BY_DRIVER = {
    "i915": "vaapi",
    "xe": "vaapi",
    "amdgpu": "vaapi",
    "radeon": "vaapi",
    "nvidia": "nvenc",
    "nvidia-drm": "nvenc",
    "nouveau": "none",
}

INTERNAL_PREFIXES = ("eDP", "LVDS", "DSI")
USB_DRIVERS = {"cdc_ncm", "cdc_ether", "cdc_subset", "rndis_host", "ipheth", "usbnet"}
VPN_PREFIXES = ("wg", "tun", "tap", "ppp", "ipsec", "tailscale")
BRIDGE_PREFIXES = ("docker", "veth", "br-", "virbr", "podman", "cni")


Runner = Callable[[Sequence[str], int], Tuple[int, str, str]]


def _default_runner(argv: Sequence[str], timeout: int = 5) -> Tuple[int, str, str]:
    """Run a probe command with the C locale and a hard timeout."""
    env = kscreen.doctor_env()  # LC_ALL=C, LANG=C, rest of the environment kept
    env["LANGUAGE"] = "C"
    try:
        done = subprocess.run(
            list(argv), capture_output=True, text=True, timeout=min(abs(timeout), 5),
            env=env,
        )
    except FileNotFoundError:
        return 127, "", f"{argv[0]}: not found"
    except subprocess.TimeoutExpired:
        return 124, "", f"{argv[0]}: timed out"
    except OSError as error:
        return 126, "", str(error)
    return done.returncode, done.stdout, done.stderr


def _default_read_text(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return ""


def _parse_os_release(text: str) -> Dict[str, str]:
    data: Dict[str, str] = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        data[key.strip()] = value.strip().strip('"').strip("'")
    return data


def _distro_family(data: Dict[str, str]) -> str:
    haystack = " ".join(
        data.get(key, "") for key in ("ID", "ID_LIKE", "NAME")
    ).lower()
    if any(token in haystack for token in ("arch", "cachy", "manjaro", "endeavour", "garuda")):
        return "arch"
    if any(token in haystack for token in ("debian", "ubuntu", "mint", "pop", "kali")):
        return "debian"
    if any(token in haystack for token in ("fedora", "rhel", "centos", "red hat")):
        return "fedora"
    if "suse" in haystack:
        return "suse"
    return "unknown"


def _install_hint(family: str, tools: Iterable[str]) -> str:
    # Package names differ per family; reuse the table environment.py already keeps
    # so a hint says `network-manager`, not `nmcli`, on Debian.
    packages = []
    for tool in sorted(set(tools)):
        table = environment.TOOL_PACKAGES.get(tool, {})
        packages.append(table.get(family, tool) if family in table else tool)
    command = {
        "arch": "sudo pacman -S",
        "debian": "sudo apt install",
        "fedora": "sudo dnf install",
        "suse": "sudo zypper install",
    }.get(family, "install")
    return f"{command} {' '.join(packages)}"

@dataclass
class Check:
    id: str
    title: str
    status: str
    detail: str
    hint: str = ""
    data: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


class Probe:
    """Shared probe context: runner, file reader, tool lookup and sysfs root."""

    def __init__(
        self,
        runner: Optional[Runner] = None,
        read_text: Optional[Callable[[str], str]] = None,
        which: Optional[Callable[[str], Optional[str]]] = None,
        sys_root: str = "/sys",
        env: Optional[Dict[str, str]] = None,
    ) -> None:
        self.run = runner or _default_runner
        self._read_text = read_text or _default_read_text
        self._which = which or shutil.which
        self.sys_root = sys_root
        self.env = dict(os.environ if env is None else env)

    def text(self, argv: Sequence[str], timeout: int = 5) -> Tuple[int, str, str]:
        try:
            result = self.run(argv, min(abs(int(timeout)), 5))
        except Exception as error:  # a broken runner must not kill the report
            return 1, "", f"runner failed: {error}"
        if isinstance(result, str):
            return 0, result, ""
        try:
            code, out, err = result
        except Exception:
            return 1, "", ""
        return int(code), out or "", err or ""

    def read(self, path: str) -> str:
        try:
            return self._read_text(path) or ""
        except OSError:
            return ""

    def which(self, name: str) -> bool:
        try:
            return bool(self._which(name))
        except Exception:
            return False

    def sys(self, *parts: str) -> str:
        return os.path.join(self.sys_root, *parts)


def _check(cid: str, title: str, status: str, detail: str, hint: str = "", data: Optional[dict] = None) -> Check:
    if status not in STATUSES:
        status = "unknown"
    return Check(cid, title, status, detail, hint, data or {})


# ---------------------------------------------------------------------------
# Individual probes
# ---------------------------------------------------------------------------


def _check_distro(p: Probe) -> Check:
    text = p.read(OS_RELEASE_PATH)
    if not text.strip():
        return _check("distro", "Distribution", "unknown", "No /etc/os-release found",
                      "Doctor expects a Linux distribution with os-release; report the distro manually.")
    data = _parse_os_release(text)
    name = data.get("PRETTY_NAME") or data.get("NAME") or data.get("ID") or "unknown"
    family = _distro_family(data)
    hint = "" if family != "unknown" else "Package names in hints may not match this distribution."
    return _check("distro", "Distribution", "ok", f"{name} ({family})", hint,
                  {"id": data.get("ID", ""), "family": family, "version": data.get("VERSION_ID", "")})


def _check_python(p: Probe) -> Check:
    version = sys.version_info
    text = f"Python {version.major}.{version.minor}.{version.micro}"
    if (version.major, version.minor) >= (3, 10):
        return _check("python", "Python version", "ok", text, "", {"version": text})
    return _check("python", "Python version", "fail", text,
                  "Sunbeam requires Python 3.10 or newer (pyproject requires-python).",
                  {"version": text})


def _check_session(p: Probe) -> Check:
    session = (p.env.get("XDG_SESSION_TYPE") or "").strip().lower()
    wayland = bool(p.env.get("WAYLAND_DISPLAY"))
    if not session and wayland:
        session = "wayland"
    desktop = p.env.get("XDG_CURRENT_DESKTOP", "")
    if session == "wayland":
        return _check("session", "Session type", "ok", f"Wayland ({desktop or 'desktop unknown'})",
                      "", {"session": session, "desktop": desktop})
    if session == "x11":
        return _check("session", "Session type", "warn", f"X11 ({desktop or 'desktop unknown'})",
                      "Solo mode (panel off, virtual display) needs a Plasma Wayland session; streaming still works.",
                      {"session": session, "desktop": desktop})
    return _check("session", "Session type", "unknown",
                  f"XDG_SESSION_TYPE is {session or 'unset'}",
                  "Log into a Plasma Wayland session before starting Sunbeam.",
                  {"session": session, "desktop": desktop})


def _check_desktop(p: Probe) -> Check:
    rc, out, err = p.text(["plasmashell", "--version"])
    current = p.env.get("XDG_CURRENT_DESKTOP", "")
    if rc != 0 or not out.strip():
        return _check("desktop", "Desktop / Plasma", "warn",
                      f"plasmashell not available ({current or 'desktop unknown'})",
                      "Sunbeam's virtual display and panel control are built for KDE Plasma 6 on Wayland.",
                      {"desktop": current})
    version_text = out.strip().splitlines()[0]
    match = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", version_text)
    data: dict = {"desktop": current, "version": version_text}
    if not match:
        return _check("desktop", "Desktop / Plasma", "unknown", version_text,
                      "Could not parse the Plasma version; expected 'plasmashell 6.x.y'.", data)
    major = int(match.group(1))
    data["major"] = major
    if "kde" in current.lower() or "plasma" in current.lower() or major >= 5:
        if major >= 6:
            return _check("desktop", "Desktop / Plasma", "ok", version_text, "", data)
        return _check("desktop", "Desktop / Plasma", "warn", version_text,
                      "Plasma 6 is required: Plasma 5 lacks krfb-virtualmonitor and the qdbus6/kreadconfig6 tools.",
                      data)
    return _check("desktop", "Desktop / Plasma", "warn", f"{current} / {version_text}",
                  "Sunbeam targets KDE Plasma 6; other desktops can stream but not switch the panel or add a virtual display.",
                  data)


def _check_tools(p: Probe) -> Check:
    present = {name: p.which(name) for name in CORE_TOOLS + tuple(FEATURE_TOOLS)}
    missing_core = [name for name in CORE_TOOLS if not present[name]]
    missing_optional = [name for name in FEATURE_TOOLS if not present[name]]
    data = {"present": present, "missing_core": missing_core, "missing_optional": missing_optional}

    if missing_core:
        return _check("tools", "Required tools", "fail",
                      "missing: " + ", ".join(missing_core),
                      _install_hint(_family(p), missing_core) + " (Sunshine is usually installed from its own release page).",
                      data)
    if missing_optional:
        details = ", ".join(f"{name} ({FEATURE_TOOLS[name]})" for name in missing_optional)
        return _check("tools", "Required tools", "warn", "missing optional: " + details,
                      _install_hint(_family(p), missing_optional)
                      + " - only the features named above are affected.", data)
    return _check("tools", "Required tools", "ok", f"all {len(present)} tools present", "", data)


def _family(p: Probe) -> str:
    return _distro_family(_parse_os_release(p.read(OS_RELEASE_PATH)))


def _check_networkmanager(p: Probe) -> Check:
    if not p.which("nmcli"):
        return _check("networkmanager", "NetworkManager", "unknown", "nmcli is not installed",
                      "Install NetworkManager, or use the hostapd hotspot path (hostapd + dnsmasq).")
    rc, out, err = p.text(["nmcli", "-t", "-f", "RUNNING", "general"])
    state = (out or err).strip().splitlines()
    value = state[0].strip() if state else ""
    if rc == 0 and value == "running":
        return _check("networkmanager", "NetworkManager", "ok", "running", "", {"running": True})
    if rc == 0:
        return _check("networkmanager", "NetworkManager", "fail", f"nmcli reports {value or 'not running'}",
                      "Start it with 'sudo systemctl enable --now NetworkManager'; without it Wi-Fi profiles and shared hotspots cannot be created.",
                      {"running": False})
    return _check("networkmanager", "NetworkManager", "fail", f"nmcli failed: {(err or out).strip()[:120]}",
                  "Start NetworkManager ('sudo systemctl enable --now NetworkManager') or use the hostapd path.",
                  {"running": False})


def _parse_iw_dev(text: str) -> List[dict]:
    """`iw dev` -> [{'interface': name, 'phy': 'phy0', 'type': 'managed'}]."""
    cards: List[dict] = []
    phy = ""
    current: Optional[dict] = None
    for raw in (text or "").splitlines():
        line = raw.strip()
        phy_match = re.match(r"phy#(\d+)", line)
        if phy_match:
            phy = f"phy{phy_match.group(1)}"
            continue
        iface_match = re.match(r"Interface\s+(\S+)", line)
        if iface_match:
            current = {"interface": iface_match.group(1), "phy": phy, "type": ""}
            cards.append(current)
            continue
        type_match = re.match(r"type\s+(\S+)", line)
        if type_match and current is not None:
            current["type"] = type_match.group(1)
    return cards


def _driver_of(p: Probe, interface: str) -> str:
    path = p.sys("class", "net", interface, "device", "driver")
    if not os.path.lexists(path):
        return ""
    return os.path.basename(os.path.realpath(path).rstrip("/"))


def _check_wifi(p: Probe) -> Check:
    if not p.which("iw"):
        return _check("wifi", "Wi-Fi cards", "unknown", "iw is not installed",
                      "Install 'iw' to read bands, AP support and the regulatory domain.")
    rc, out, err = p.text(["iw", "dev"])
    if rc != 0:
        return _check("wifi", "Wi-Fi cards", "unknown", f"iw dev failed: {(err or out).strip()[:120]}",
                      "Check that the wireless driver is loaded ('iw dev' should list an interface).")
    interfaces = _parse_iw_dev(out)
    if not interfaces:
        return _check("wifi", "Wi-Fi cards", "unknown", "no Wi-Fi interface",
                      "No wireless card found; use the USB tether path (cdc_ncm) instead.",
                      {"cards": []})

    reg_text = p.text(["iw", "reg", "get"])[1] or ""
    reg = wifi_caps.parse_iw_reg_get(reg_text)
    country = reg.country_code or ""
    dfs_ranges = [
        (item.start_mhz, item.end_mhz)
        for item in reg.ranges
        if wifi_caps.RegFlag.DFS in item.flags
    ]

    cards: List[dict] = []
    seen_phys = set()
    for entry in interfaces:
        phy = entry.get("phy") or ""
        # Two interfaces on one phy are one radio; do not report it twice.
        key = phy or entry["interface"]
        if key in seen_phys:
            for card in cards:
                if card.get("phy") == phy:
                    card["interfaces"].append(entry["interface"])
            continue
        seen_phys.add(key)

        argv = ["iw", "phy", phy, "info"] if phy else ["iw", "list"]
        caps_text = p.text(argv)[1] or ""
        nc = netcaps.parse_iw_list(caps_text)
        wc = wifi_caps.parse_iw_list(caps_text)

        bands = [name for name in ("2.4 GHz", "5 GHz", "6 GHz") if name in nc.get("bands", {})]
        if not bands and wc.get("bands"):
            bands = sorted({cap.band.value for cap in wc["bands"].values()})

        dfs_by_band: Dict[str, int] = {}
        for band_enum, capability in (wc.get("bands") or {}).items():
            dfs_by_band[band_enum.value] = sum(1 for freq in capability.frequencies if freq.dfs)

        widths = sorted({
            width
            for band in (nc.get("bands") or {}).values()
            for width in band.get("widths", [])
        })

        cards.append({
            "interface": entry["interface"],
            "interfaces": [entry["interface"]],
            "phy": phy,
            "driver": _driver_of(p, entry["interface"]),
            "type": entry.get("type", ""),
            "bands": bands,
            "ap_mode": bool(nc.get("ap_mode")),
            "six_ghz": "6 GHz" in bands,
            "widths": widths,
            "dfs_channels": dfs_by_band,
        })

    data = {"cards": cards, "reg_domain": country, "dfs_ranges": dfs_ranges}
    if not cards:
        return _check("wifi", "Wi-Fi cards", "unknown", "iw dev listed no usable interface",
                      "No wireless card found; use the USB tether path instead.", data)

    parts = []
    for card in cards:
        bands = "/".join(name.replace(" GHz", "") for name in card["bands"]) or "no bands"
        flags = [f"{bands} GHz"]
        flags.append("AP" if card["ap_mode"] else "no AP")
        if card["six_ghz"]:
            flags.append("6E")
        dfs = sum(card["dfs_channels"].values())
        if dfs:
            flags.append(f"{dfs} DFS ch")
        driver = card["driver"] or "unknown driver"
        parts.append(f"{card['interface']} ({driver}): " + ", ".join(flags))
    detail = "; ".join(parts) + (f"; reg={country}" if country else "; reg unknown")

    if country in ("", "00"):
        return _check("wifi", "Wi-Fi cards", "warn", detail,
                      "Regulatory domain is unset/world (00): 5 GHz AP channels may be restricted. Set it with 'iw reg set <CC>'.",
                      data)
    if not any(card["ap_mode"] for card in cards):
        return _check("wifi", "Wi-Fi cards", "warn", detail,
                      "No listed card supports AP mode: the hotspot is unavailable, use USB tethering.",
                      data)
    return _check("wifi", "Wi-Fi cards", "ok", detail, "", data)


def _load_ip_addr(p: Probe) -> Tuple[Optional[List[dict]], str]:
    rc, out, err = p.text(["ip", "-j", "addr", "show"])
    if rc != 0 or not out.strip():
        rc, out, err = p.text(["ip", "-j", "addr"])
    if rc != 0 or not out.strip():
        return None, (err or out).strip()[:120] or "ip -j addr returned nothing"
    try:
        parsed = json.loads(out)
    except (ValueError, TypeError) as error:
        return None, f"could not parse ip -j addr: {error}"
    if not isinstance(parsed, list):
        return None, "ip -j addr did not return a list"
    return parsed, ""


def _classify_interface(p: Probe, entry: dict) -> str:
    name = entry.get("ifname", "")
    if name == "lo":
        return "loopback"
    if name == "docker0" or name.startswith(BRIDGE_PREFIXES):
        return "docker" if name.startswith(("docker", "veth", "podman", "cni")) else "bridge"
    if name.startswith(VPN_PREFIXES):
        return "vpn"
    driver = _driver_of(p, name)
    wireless = os.path.lexists(p.sys("class", "net", name, "wireless"))
    if wireless or name.startswith("wl") or driver.startswith(("iwl", "mt79", "rtw", "ath", "brcmf")):
        return "wifi"
    if driver in USB_DRIVERS or name.startswith(("usb", "ncm")):
        return "usb"
    if name.startswith("enx") and re.match(r"enx[0-9a-f]{12}$", name):
        return "usb"
    # USB gadget interfaces on a tethered iPad look like enp0s20f0u3c5i2.
    if re.match(r"^en.*u\d", name) or driver in ("cdc_ncm", "cdc_ether", "rndis_host"):
        return "usb"
    if entry.get("link_type") == "ether":
        return "ethernet"
    return "other"


def _check_interfaces(p: Probe) -> Check:
    if not p.which("ip"):
        return _check("interfaces", "Network interfaces", "unknown", "ip is not installed",
                      "Install iproute2 so interface addresses can be inspected.")
    entries, error = _load_ip_addr(p)
    if entries is None:
        return _check("interfaces", "Network interfaces", "unknown", f"ip failed: {error}",
                      "Run 'ip -j addr' manually; doctor could not read the interface list.")

    interfaces: List[dict] = []
    conflicts: List[str] = []
    ipv6_only: List[str] = []
    for entry in entries:
        name = entry.get("ifname", "")
        if not name:
            continue
        kind = _classify_interface(p, entry)
        v4: List[str] = []
        v6: List[str] = []
        for info in entry.get("addr_info") or []:
            local = info.get("local", "")
            prefix = info.get("prefixlen")
            if not local:
                continue
            if info.get("family") == "inet":
                v4.append(f"{local}/{prefix}" if prefix is not None else local)
            elif info.get("family") == "inet6":
                v6.append(f"{local}/{prefix}" if prefix is not None else local)
        record = {
            "name": name,
            "type": kind,
            "driver": _driver_of(p, name),
            "ipv4": v4,
            "ipv6": v6,
            "up": "UP" in (entry.get("flags") or []),
            "client_link": kind in ("usb", "wifi"),
        }
        interfaces.append(record)

        if kind in ("loopback", "docker", "bridge"):
            continue
        for address in v4:
            try:
                network = ipaddress.ip_network(address, strict=False)
            except ValueError:
                continue
            for client_net in CLIENT_SUBNETS:
                if network.overlaps(client_net):
                    # The machine's own hotspot address (.1) is expected, not a conflict,
                    # and so is the host endpoint of a USB tether.
                    host = address.split("/", 1)[0]
                    if kind == "wifi" and host in ("10.42.0.1", "10.42.1.1"):
                        continue
                    if kind == "usb" and host in ("10.42.0.1", "10.42.1.1"):
                        continue
                    conflicts.append(f"{name} uses {network} (overlaps {client_net})")
        if kind in ("usb", "wifi") and v6 and not v4:
            ipv6_only.append(name)

    data = {
        "interfaces": interfaces,
        "conflicts": conflicts,
        "ipv6_only": ipv6_only,
        "client_links": [item["name"] for item in interfaces if item["client_link"]],
    }
    if not interfaces:
        return _check("interfaces", "Network interfaces", "fail", "no interfaces were reported",
                      "Check that iproute2 works and that the kernel exposes network devices.", data)

    summary = ", ".join(
        f"{item['name']}={item['type']}" + (f"[{','.join(item['ipv4'])}]" if item["ipv4"] else "")
        for item in interfaces
    )
    if conflicts:
        return _check("interfaces", "Network interfaces", "warn", summary,
                      "Subnet conflict: " + "; ".join(conflicts)
                      + ". Change the uplink or Sunbeam's client subnets, or client links will be misdetected.",
                      data)
    if ipv6_only:
        return _check("interfaces", "Network interfaces", "warn", summary,
                      f"{', '.join(ipv6_only)} has no IPv4 address; Sunbeam identifies client links by the 10.42.x addresses.",
                      data)
    hint = "" if data["client_links"] else "No client link yet: connect the iPad by USB or start the hotspot."
    return _check("interfaces", "Network interfaces", "ok", summary, hint, data)


def _check_ipad_usb(p: Probe) -> Check:
    root = p.sys("bus", "usb")
    devices: List[dict] = []
    if os.path.isdir(root):
        for dirpath, _dirnames, filenames in os.walk(root):
            if "idVendor" not in filenames:
                continue
            vendor = p.read(os.path.join(dirpath, "idVendor")).strip().lower()
            if vendor != "05ac":
                continue
            devices.append({
                "product": p.read(os.path.join(dirpath, "product")).strip(),
                "manufacturer": p.read(os.path.join(dirpath, "manufacturer")).strip(),
                "id_product": p.read(os.path.join(dirpath, "idProduct")).strip(),
                "serial": p.read(os.path.join(dirpath, "serial")).strip(),
                "path": dirpath,
            })
    if not os.path.isdir(root):
        return _check("ipad-usb", "iPad on USB", "unknown", "USB bus information is unavailable",
                      "Check /sys/bus/usb is mounted; connect the iPad by cable and trust the computer.")
    if not devices:
        return _check("ipad-usb", "iPad on USB", "unknown", "no Apple USB device (vendor 05ac)",
                      "Plug the iPad in with a data cable, unlock it and tap Trust; or use the Wi-Fi hotspot.",
                      {"devices": []})
    products = ", ".join(device["product"] or device["id_product"] or "Apple device" for device in devices)
    return _check("ipad-usb", "iPad on USB", "ok", f"found {len(devices)}: {products}",
                  "If tethering does not come up, check that the cdc_ncm driver bound to the interface.",
                  {"devices": devices})


def _drm_cards(p: Probe) -> List[dict]:
    root = p.sys("class", "drm")
    cards: List[dict] = []
    try:
        entries = sorted(os.listdir(root))
    except OSError:
        return cards
    for entry in entries:
        if not re.match(r"^card\d+$", entry):
            continue
        driver_path = os.path.join(root, entry, "device", "driver")
        driver = ""
        if os.path.lexists(driver_path):
            driver = os.path.basename(os.path.realpath(driver_path).rstrip("/"))
        if not driver:
            uevent = p.read(os.path.join(root, entry, "device", "uevent"))
            match = re.search(r"^DRIVER=(.+)$", uevent, re.MULTILINE)
            if match:
                driver = match.group(1).strip()
        cards.append({"card": entry, "driver": driver})
    return cards


def _lspci_gpus(p: Probe) -> List[dict]:
    rc, out, _err = p.text(["lspci", "-nn"])
    if rc != 0:
        return []
    found: List[dict] = []
    for line in out.splitlines():
        if not re.search(r"(VGA compatible|3D controller|Display controller)", line):
            continue
        vendor = "unknown"
        if re.search(r"\[8086:", line):
            vendor = "intel"
        elif re.search(r"\[1002:", line):
            vendor = "amd"
        elif re.search(r"\[10de:", line):
            vendor = "nvidia"
        found.append({"description": line.strip(), "vendor": vendor, "driver": ""})
    return found


def _vainfo_profiles(p: Probe) -> List[str]:
    if not p.which("vainfo"):
        return []
    _rc, out, _err = p.text(["vainfo"])
    # Decode-only profiles cannot drive Sunshine; only count encode entrypoints.
    encode_lines = [
        line for line in out.splitlines()
        if "VAProfile" in line and re.search(r"EncSlice|EncAV1|EncEntrypoint", line)
    ]
    return sorted(set(re.findall(r"VAProfile(?:H264|HEVC|AV1)\w*", "\n".join(encode_lines))))


def _check_gpu(p: Probe) -> Check:
    cards = _drm_cards(p)
    drivers = [card["driver"] for card in cards if card["driver"]]
    source = "sysfs"
    if not cards:
        cards = _lspci_gpus(p)
        drivers = [card.get("vendor", "") for card in cards]
        source = "lspci"
    if not cards:
        return _check("gpu", "GPU / encoder", "unknown", "no DRM card and no PCI display device found",
                      "Run 'lspci -nn | grep -Ei \"vga|3d|display\"' and check that the GPU driver is loaded.",
                      {"cards": []})

    profiles = _vainfo_profiles(p)
    nvidia_smi = False
    nvidia_name = ""
    if p.which("nvidia-smi"):
        rc, out, _err = p.text(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"])
        if rc == 0 and out.strip():
            nvidia_smi = True
            nvidia_name = out.strip().splitlines()[0]

    encoder = "none"
    mapped = {ENCODER_BY_DRIVER.get(driver) for driver in drivers}
    # A hybrid laptop exposes both GPUs; the discrete NVIDIA path is the one that
    # actually encodes, so prefer nvenc over the iGPU's VAAPI.
    if "nvenc" in mapped and nvidia_smi:
        encoder = "nvenc"
    elif "vaapi" in mapped and profiles:
        encoder = "vaapi"

    data = {
        "cards": cards,
        "drivers": drivers,
        "source": source,
        "encoder": encoder,
        "vaapi_profiles": profiles,
        "nvidia_smi": nvidia_smi,
        "nvidia_gpu": nvidia_name,
    }
    description = ", ".join(
        f"{card.get('card', 'gpu')}:{card.get('driver') or card.get('vendor', 'unknown')}"
        for card in cards
    )
    if encoder in ("vaapi", "nvenc"):
        return _check("gpu", "GPU / encoder", "ok", f"{description}; hardware encoder: {encoder}", "", data)
    if any(driver in ENCODER_BY_DRIVER for driver in drivers):
        hint = ("Install 'vainfo' (libva-utils) to confirm the VAAPI profiles."
                if not p.which("vainfo") and any(ENCODER_BY_DRIVER.get(d) == "vaapi" for d in drivers)
                else "The driver is present but no working hardware encoder was found; "
                     "install the vendor's media stack (intel-media-driver / mesa-va-drivers / NVIDIA driver).")
        return _check("gpu", "GPU / encoder", "warn", f"{description}; hardware encoder not confirmed", hint, data)
    return _check("gpu", "GPU / encoder", "warn", f"{description}; no known hardware encoder",
                  "Streaming will fall back to software encoding; install the GPU driver for this card.", data)


def _check_displays(p: Probe) -> Check:
    outputs: List[dict] = []
    rc, out, _err = p.text(["kscreen-doctor", "-o"])
    kscreen_names = set()
    if rc == 0 and out.strip():
        for item in kscreen.parse_kscreen_doctor_output(out):
            current = item.current_mode
            outputs.append({
                "name": item.name,
                "connected": item.connected,
                "enabled": item.enabled,
                "internal": item.name.startswith(INTERNAL_PREFIXES),
                "virtual": kscreen.is_portal_output(item),
                "mode": f"{item.width}x{item.height}" if item.width else (f"{current.width}x{current.height}" if current else ""),
                "source": "kscreen",
            })
            kscreen_names.add(item.name)

    for connector in connectors.scan_connectors(p.sys("class", "drm")):
        if connector.name in kscreen_names:
            continue
        outputs.append({
            "name": connector.name,
            "connected": connector.connected,
            "enabled": connector.enabled == "enabled",
            "internal": connector.is_internal,
            "virtual": connector.is_virtual,
            "mode": "",
            "source": "sysfs",
        })

    data: dict = {"outputs": outputs}
    internal = [item for item in outputs if item["internal"]]
    data["internal_panel"] = bool(internal)
    data["internal_connected"] = any(item["connected"] for item in internal)
    if not outputs:
        return _check("displays", "Displays", "unknown", "no outputs from kscreen-doctor or sysfs",
                      "Run 'kscreen-doctor -o' manually; KWin must be running for output information.", data)

    summary = ", ".join(
        f"{item['name']}" + (f"({item['mode']})" if item["mode"] else "")
        + ("" if item["connected"] else "[disconnected]")
        for item in outputs
    )
    if not internal:
        return _check("displays", "Displays", "warn", summary,
                      "No internal panel (eDP/LVDS/DSI): solo mode cannot switch a panel off; streaming to the iPad still works.",
                      data)
    if not data["internal_connected"]:
        return _check("displays", "Displays", "warn", summary,
                      "The internal panel is present but not connected; solo mode has nothing to switch off.", data)
    hint = "" if len([item for item in outputs if item["connected"]]) > 1 else "Only one connected output: plug in a monitor or use the virtual display."
    return _check("displays", "Displays", "ok", summary, hint, data)


def _check_sunshine(p: Probe) -> Check:
    if not p.which("sunshine"):
        return _check("sunshine", "Sunshine", "fail", "Sunshine is not installed",
                      "Install Sunshine from https://github.com/LizardByte/Sunshine/releases or your distro package.",
                      {"installed": False})
    rc, out, err = p.text(["sunshine", "--version"])
    version_text = (out or err).strip().splitlines()[0] if (out or err).strip() else "unknown"
    version_match = re.search(r"(\d+\.\d+(?:\.\d+)?)", version_text)
    version = version_match.group(1) if version_match else version_text

    state = "unknown"
    if p.which("systemctl"):
        rc, out, _err = p.text(["systemctl", "--user", "is-active", "sunshine"])
        state = (out or "").strip().splitlines()[0] if out.strip() else "inactive"
        if rc != 0 and not state:
            state = "inactive"
    data = {"installed": True, "version": version, "service": state}
    if state == "active":
        return _check("sunshine", "Sunshine", "ok", f"v{version}, service active", "", data)
    if state in ("inactive", "failed"):
        return _check("sunshine", "Sunshine", "warn", f"v{version}, service {state}",
                      "Start it with 'systemctl --user start sunshine' (or enable it for login).", data)
    return _check("sunshine", "Sunshine", "unknown", f"v{version}, service state {state}",
                  "Check 'systemctl --user status sunshine' from the graphical session.", data)


def _check_sudoers(p: Probe) -> Check:
    helper = os.path.exists(HELPER_PATH)
    executable = helper and os.access(HELPER_PATH, os.X_OK)
    rule = os.path.exists(SUDOERS_PATH)
    data = {"helper": helper, "executable": executable, "sudoers": rule, "path": HELPER_PATH}
    if helper and executable and rule:
        return _check("sudoers", "Privileged helper", "ok", f"{HELPER_PATH} + sudoers rule", "", data)
    if not helper:
        return _check("sudoers", "Privileged helper", "warn", f"{HELPER_PATH} is missing",
                      "Solo mode (panel off) needs the helper: re-run packaging/install.sh.", data)
    if not executable:
        return _check("sudoers", "Privileged helper", "warn", f"{HELPER_PATH} is not executable",
                      "Fix with 'sudo chmod 755 /usr/local/lib/sunbeam/display-priv'.", data)
    return _check("sudoers", "Privileged helper", "warn", f"{SUDOERS_PATH} is missing",
                  "The helper cannot run without its NOPASSWD rule: re-run packaging/install.sh.", data)


def _ports_from_text(text: str) -> Tuple[set, set]:
    """TCP/UDP ports allowed by `ufw status` or `firewall-cmd --list-ports` output."""
    tcp: set = set()
    udp: set = set()
    for line in (text or "").splitlines():
        for match in re.finditer(r"(?<![\w-])(\d{1,5})(?::|-)?(\d{1,5})?/(tcp|udp)\b", line, re.IGNORECASE):
            start = int(match.group(1))
            end = int(match.group(2)) if match.group(2) else start
            if end < start:
                start, end = end, start
            if end > 65535:
                end = 65535
            target = tcp if match.group(3).lower() == "tcp" else udp
            target.update(range(start, end + 1))
    return tcp, udp


def _missing_ports(tcp: set, udp: set) -> List[str]:
    missing = [f"{port}/tcp" for port in sorted(SUNSHINE_TCP - tcp)]
    missing += [f"{port}/udp" for port in sorted(SUNSHINE_UDP - udp)]
    return missing


def _check_firewall(p: Probe) -> Check:
    ufw = p.which("ufw")
    firewalld = p.which("firewall-cmd")
    data: dict = {"ufw": bool(ufw), "firewalld": bool(firewalld)}

    if not ufw and not firewalld:
        return _check("firewall", "Firewall", "warn", "neither ufw nor firewalld is installed",
                      "Make sure TCP 47984-48010 and UDP 47998-48000 reach this machine from the iPad's subnet.",
                      data)

    if ufw:
        rc, out, err = p.text(["ufw", "status"])
        data["ufw_status"] = (out or err).strip().splitlines()[0] if (out or err).strip() else ""
        if rc != 0 or "inactive" in out.lower():
            if rc != 0 and "root" in (err or "").lower():
                return _check("firewall", "Firewall", "unknown",
                              "ufw status needs root",
                              "Run 'sudo ufw status' as root; doctor can read rules only when permitted.", data)
            if "inactive" in out.lower():
                return _check("firewall", "Firewall", "warn", "ufw is inactive",
                              "Enable it ('sudo ufw enable') and open the Sunshine ports, or accept that the ports are open to the LAN.",
                              data)
            return _check("firewall", "Firewall", "unknown", f"ufw status: {(out or err).strip()[:120]}",
                          "Run 'sudo ufw status' as root; doctor can read rules only when permitted.", data)
        tcp, udp = _ports_from_text(out)
        # parse_ufw_status is the project's canonical parser; its records cover single ports.
        for rule in parse_ufw_status(out):
            if rule.action.lower() not in ("allow", "limit"):
                continue
            target = tcp if rule.protocol == "tcp" else udp
            target.add(rule.port)
        missing = _missing_ports(tcp, udp)
        data.update({"missing": missing, "backend": "ufw", "tcp": sorted(tcp), "udp": sorted(udp)})
        if missing:
            return _check("firewall", "Firewall", "warn", "ufw active, missing " + ", ".join(missing),
                          "Open them with 'sudo ufw allow 47984:48010/tcp' and 'sudo ufw allow 47998:48000/udp'.",
                          data)
        return _check("firewall", "Firewall", "ok", "ufw active, Sunshine ports allowed", "", data)

    rc, out, _err = p.text(["firewall-cmd", "--state"])
    state = out.strip()
    data["firewalld_state"] = state
    if rc != 0 or state != "running":
        return _check("firewall", "Firewall", "warn", f"firewalld is {state or 'not running'}",
                      "Start firewalld ('sudo systemctl enable --now firewalld') and open the Sunshine ports.", data)
    _rc, ports_text, _err = p.text(["firewall-cmd", "--list-ports"])
    tcp, udp = _ports_from_text(ports_text)
    missing = _missing_ports(tcp, udp)
    data.update({"missing": missing, "backend": "firewalld"})
    if missing:
        return _check("firewall", "Firewall", "warn", "firewalld running, missing " + ", ".join(missing),
                      "Open them with 'sudo firewall-cmd --permanent --add-port=47984-48010/tcp' "
                      "and '--add-port=47998-48000/udp', then reload.", data)
    return _check("firewall", "Firewall", "ok", "firewalld running, Sunshine ports allowed", "", data)


# ---------------------------------------------------------------------------
# Redaction
# ---------------------------------------------------------------------------

MAC_RE = re.compile(r"\b[0-9A-Fa-f]{2}(?:([:-])[0-9A-Fa-f]{2}(?:\1[0-9A-Fa-f]{2}){4})\b")
# udev names USB/Wi-Fi NICs enx<mac>/wlx<mac>: the interface name carries the MAC.
IFACE_MAC_RE = re.compile(r"(?i)\b(enx|wlx)[0-9a-f]{12}\b")
SERIAL_RE = re.compile(r"(?i)\b(serial(?:\s*(?:number|no\.?))?)\s*[:=]?\s*([A-Za-z0-9][A-Za-z0-9._-]{3,})\b")
SSID_RE = re.compile(r"(?im)\b(ssid)(?:\s*[:=]\s*|\s+)(?!<ssid>)(.+?)\s*$")
TOKEN_RE = re.compile(r"(?i)\b(token|password|passwd|secret|api[_-]?key|pin)\b\s*[:=]\s*\S+")
IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
IPV6_RE = re.compile(r"(?<![\w:])(?:[0-9A-Fa-f]{0,4}:){3,7}[0-9A-Fa-f]{0,4}(?![\w:])")
HOME_RE = re.compile(r"/home/[^/\s]+")

KEEP_NETWORKS = tuple(ipaddress.ip_network(cidr) for cidr in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8",
    "169.254.0.0/16", "0.0.0.0/8", "224.0.0.0/4", "255.255.255.255/32",
))
KEEP_V6 = tuple(ipaddress.ip_network(cidr) for cidr in (
    "::1/128", "fe80::/10", "fc00::/7", "::/128",
))

# Keys whose value is an identifier even when it does not match a label pattern
# (a USB serial or interface MAC is stored bare in the data block).
SENSITIVE_KEYS = {
    "serial": "<serial>",
    "serial_number": "<serial>",
    "mac": "<mac>",
    "mac_address": "<mac>",
    "hostname": "<host>",
    "ssid": "<ssid>",
    "username": "<user>",
}


def _keep_ipv4(text: str) -> bool:
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return True
    return any(address in network for network in KEEP_NETWORKS)


def _keep_ipv6(text: str) -> bool:
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return True
    return any(address in network for network in KEEP_V6)


class _Redactor:
    def __init__(self, env: Dict[str, str]) -> None:
        self.count = 0
        literals: List[Tuple[str, str]] = []
        home = env.get("HOME", "")
        if home and len(home) > 1:
            literals.append((home, "~"))
        host = env.get("HOSTNAME") or platform.node()
        if host and len(host) > 2:
            literals.append((host, "<host>"))
        user = env.get("USER") or env.get("LOGNAME") or ""
        if user and len(user) > 2:
            literals.append((user, "<user>"))
        self.literals = sorted(literals, key=lambda pair: len(pair[0]), reverse=True)

    def _sub(self, pattern: re.Pattern, replacement, text: str) -> str:
        def wrapped(match):
            self.count += 1
            return replacement(match)
        return pattern.sub(wrapped, text)

    def text(self, value: str) -> str:
        if not value:
            return value
        result = self._sub(IFACE_MAC_RE, lambda m: f"{m.group(1).lower()}<mac>", value)
        result = self._sub(MAC_RE, lambda _m: "<mac>", result)
        result = self._sub(SERIAL_RE, lambda m: f"{m.group(1)} <serial>", result)
        result = self._sub(SSID_RE, lambda m: f"{m.group(1)} <ssid>", result)
        result = self._sub(TOKEN_RE, lambda m: f"{m.group(1)}=<redacted>", result)
        for literal, replacement in self.literals:
            if len(literal) <= 4:
                # Short names must not rewrite the inside of longer words.
                pattern = re.compile(rf"(?<![\w-]){re.escape(literal)}(?![\w-])")
                result = self._sub(pattern, lambda _m, r=replacement: r, result)
            elif literal in result:
                self.count += result.count(literal)
                result = result.replace(literal, replacement)
        result = self._sub(HOME_RE, lambda _m: "~", result)
        result = self._sub(
            IPV4_RE,
            lambda m: m.group(0) if _keep_ipv4(m.group(0)) else "<public-ip>",
            result,
        )
        result = self._sub(
            IPV6_RE,
            lambda m: m.group(0) if _keep_ipv6(m.group(0)) else "<public-ipv6>",
            result,
        )
        return result

    def obj(self, value):
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, list):
            return [self.obj(item) for item in value]
        if isinstance(value, dict):
            redacted = {}
            for key, item in value.items():
                marker = SENSITIVE_KEYS.get(str(key).lower())
                if marker and isinstance(item, str) and item:
                    self.count += 1
                    redacted[key] = marker
                else:
                    redacted[key] = self.obj(item)
            return redacted
        return value


# ---------------------------------------------------------------------------
# Report assembly
# ---------------------------------------------------------------------------

CHECKS = (
    ("distro", "Distribution", _check_distro),
    ("python", "Python version", _check_python),
    ("session", "Session type", _check_session),
    ("desktop", "Desktop / Plasma", _check_desktop),
    ("tools", "Required tools", _check_tools),
    ("networkmanager", "NetworkManager", _check_networkmanager),
    ("wifi", "Wi-Fi cards", _check_wifi),
    ("interfaces", "Network interfaces", _check_interfaces),
    ("ipad-usb", "iPad on USB", _check_ipad_usb),
    ("gpu", "GPU / encoder", _check_gpu),
    ("displays", "Displays", _check_displays),
    ("sunshine", "Sunshine", _check_sunshine),
    ("sudoers", "Privileged helper", _check_sudoers),
    ("firewall", "Firewall", _check_firewall),
)


def _run_one(p: Probe, cid: str, title: str, probe: Callable[[Probe], Check]) -> Check:
    try:
        result = probe(p)
        if not isinstance(result, Check):
            return _check(cid, title, "unknown", "probe returned no result",
                          "This is a doctor bug; re-run with --json and report it.")
        return result
    except Exception as error:  # one broken probe must not take down the report
        return _check(cid, title, "unknown", f"probe failed: {type(error).__name__}: {error}",
                      "Re-run with --json and include this line in a bug report.")


def _summary(checks: List[Check]) -> dict:
    counts = {status: 0 for status in STATUSES}
    for check in checks:
        counts[check.status] = counts.get(check.status, 0) + 1
    status = "fail" if counts["fail"] else ("warn" if counts["warn"] else "ok")
    return {"status": status, **counts, "total": len(checks)}


def run_doctor(
    runner: Optional[Runner] = None,
    *,
    read_text: Optional[Callable[[str], str]] = None,
    which: Optional[Callable[[str], Optional[str]]] = None,
    sys_root: str = "/sys",
    env: Optional[Dict[str, str]] = None,
) -> dict:
    """Probe the machine and return a JSON-ready report.

    ``runner`` follows the rest of the core modules: ``runner(argv, timeout)`` returns
    ``(returncode, stdout, stderr)``.  ``which``, ``read_text``, ``sys_root`` and ``env``
    exist so tests can stand in a machine without touching the host.
    """
    probe = Probe(runner=runner, read_text=read_text, which=which, sys_root=sys_root, env=env)
    checks = [_run_one(probe, cid, title, fn) for cid, title, fn in CHECKS]
    report: dict = {
        "schema": 1,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "checks": [check.to_dict() for check in checks],
        "summary": _summary(checks),
    }
    redactor = _Redactor(dict(os.environ if env is None else env))
    report = cast(dict, redactor.obj(report))
    report["redactions"] = redactor.count
    return report


def format_report(report: dict) -> str:
    """Human-readable rendering of :func:`run_doctor` output."""
    checks = report.get("checks") or []
    lines: List[str] = ["Sunbeam doctor", "=" * 14]
    for check in checks:
        status = check.get("status", "unknown")
        lines.append(f"[{status:<7}] {check.get('id', ''):<14} {check.get('detail', '')}")
        hint = check.get("hint") or ""
        if hint:
            lines.append(f"{'':10}{hint}")
    summary = report.get("summary") or {}
    lines.append("")
    lines.append(
        "Summary: {ok} ok, {warn} warn, {fail} fail, {unknown} unknown".format(
            ok=summary.get("ok", 0),
            warn=summary.get("warn", 0),
            fail=summary.get("fail", 0),
            unknown=summary.get("unknown", 0),
        )
    )
    if report.get("redactions"):
        lines.append(f"(redacted {report['redactions']} identifier(s))")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="sunbeam doctor",
        description="Report whether this machine can run Sunbeam (read-only).",
    )
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(argv)

    report = run_doctor()
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=False))
    else:
        print(format_report(report))
    return 1 if report["summary"]["status"] == "fail" else 0


if __name__ == "__main__":
    sys.exit(main())
