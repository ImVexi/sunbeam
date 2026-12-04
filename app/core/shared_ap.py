"""Serve an access point on the same radio that is already associated with a network.

Windows does this by pinning its hotspot to the uplink's channel and sharing the
connection. Linux can do the same, but only when the hardware permits both roles on
one channel, and only on a channel the radio may transmit a beacon on. Radar-protected
(DFS) channels are the exception: the driver cannot run channel availability checks
while the same radio is already a client on that frequency, so those uplinks are
refused up front rather than failing halfway through.
"""

from __future__ import annotations

import re
import os
import subprocess
from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence

AP_INTERFACE = "ap0"
CONFIG_PATH = "/run/sunbeam/hostapd.conf"
DNSMASQ_PATH = "/run/sunbeam/dnsmasq.conf"
DEFAULT_ADDRESS = "10.42.0.1"
STATE_PATH = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", "sunbeam-shared-ap.json")

DFS_CHANNELS_5GHZ = set(range(52, 65)) | set(range(100, 145))


def _private_base() -> Optional[str]:
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    return runtime if runtime and os.path.isdir(runtime) and os.access(runtime, os.W_OK) else None


def _read_ip_forward() -> str:
    try:
        with open("/proc/sys/net/ipv4/ip_forward", encoding="utf-8") as handle:
            return handle.read().strip() or "0"
    except OSError:
        return "0"


def _save_state(data: dict) -> None:
    """Write the state file atomically with mode 0600 (best effort)."""
    import json

    tmp = STATE_PATH + ".tmp"
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        os.replace(tmp, STATE_PATH)
    except OSError:
        pass


def _load_state() -> Optional[dict]:
    import json

    try:
        with open(STATE_PATH, encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _clear_state() -> None:
    try:
        os.unlink(STATE_PATH)
    except OSError:
        pass


def reconcile_stale(runner: Optional["Runner"] = None) -> bool:
    """Undo an access point left behind by a crashed or killed process.

    Call once at service startup. Returns True when leftovers were found (and cleaned).
    """
    state = _load_state()
    if not state:
        return False
    ap = SharedAp(uplink=state.get("uplink") or "wlan0", runner=runner)
    ap.ap = state.get("ap") or ap.ap
    ap.stop(quiet=True)
    if state.get("ip_forward_previous") == "0":
        try:
            ap._sudo(["sysctl", "-w", "net.ipv4.ip_forward=0"])
        except SharedApError:
            pass
    _clear_state()
    return True


def _is_wireless(name: str) -> bool:
    base = f"/sys/class/net/{name}"
    return os.path.exists(f"{base}/wireless") or os.path.exists(f"{base}/phy80211")


def default_uplink() -> str:
    """The interface the hotspot should borrow.

    "wlan0" is a guess that happens to be right on some machines and wrong on most
    modern ones, where the name is wlan1, wlp3s0 or something udev invented. Prefer
    the wireless interface that actually carries the default route.
    """
    try:
        with open("/proc/net/route", encoding="utf-8") as handle:
            for line in handle.readlines()[1:]:
                fields = line.split()
                if len(fields) > 2 and fields[1] == "00000000" and _is_wireless(fields[0]):
                    return fields[0]
    except OSError:
        pass
    try:
        for name in sorted(os.listdir("/sys/class/net")):
            if _is_wireless(name):
                return name
    except OSError:
        pass
    return "wlan0"


def free_ap_interface() -> str:
    """First unused apN name, so a leftover access point does not block a new one."""
    for index in range(0, 8):
        candidate = f"ap{index}"
        if not os.path.exists(f"/sys/class/net/{candidate}"):
            return candidate
    return AP_INTERFACE


def validate_ssid(ssid: str) -> str:
    """Return the cleaned SSID or raise. Control characters would inject hostapd directives."""
    if not isinstance(ssid, str):
        raise SharedApError("hotspot name must be text")
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in ssid):
        raise SharedApError("hotspot name must not contain control characters")
    ssid = ssid.strip()
    if not ssid:
        raise SharedApError("hotspot needs a name")
    if len(ssid.encode("utf-8")) > 32:
        raise SharedApError("hotspot name must be at most 32 bytes")
    return ssid


def validate_passphrase(password: str) -> str:
    """WPA2 passphrase: 8-63 printable ASCII characters, or exactly 64 hex digits."""
    if not isinstance(password, str):
        raise SharedApError("hotspot password must be text")
    if re.fullmatch(r"[0-9A-Fa-f]{64}", password):
        return password
    if not 8 <= len(password) <= 63:
        raise SharedApError("hotspot password must be 8-63 characters (or 64 hex digits)")
    if not all(0x20 <= ord(ch) <= 0x7E for ch in password):
        raise SharedApError("hotspot password must be printable ASCII with no control characters")
    return password


Runner = Callable[[Sequence[str], int], "tuple[int, str, str]"]


class SharedApError(RuntimeError):
    """Raised when a concurrent access point cannot be provided."""


@dataclass
class SharedApStatus:
    active: bool = False
    ssid: str = ""
    password: str = ""
    interface: str = AP_INTERFACE
    uplink: str = ""
    address: str = ""
    channel: int = 0
    band: str = ""
    reason: str = ""

    def to_dict(self) -> dict:
        return {
            "active": self.active,
            "ssid": self.ssid,
            "password": self.password,
            "interface": self.interface,
            "uplink": self.uplink,
            "address": self.address,
            "channel": self.channel,
            "band": self.band,
            "reason": self.reason,
        }


def parse_channel(iw_output: str) -> tuple[int, str]:
    """Return (channel, band) from `iw dev <if> info` output."""
    match = re.search(r"channel\s+(\d+)\s+\((\d+)\s+MHz\)", iw_output)
    if not match:
        raise SharedApError("could not determine the uplink channel")
    channel = int(match.group(1))
    frequency = int(match.group(2))
    band = "2.4GHz" if frequency < 3000 else "5GHz"
    return channel, band


def is_dfs(channel: int) -> bool:
    return channel in DFS_CHANNELS_5GHZ


def _default_runner(argv: Sequence[str], timeout: int = 30) -> tuple[int, str, str]:
    try:
        completed = subprocess.run(list(argv), capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as error:  # pragma: no cover - host dependent
        return 1, "", str(error)
    return completed.returncode, completed.stdout, completed.stderr


class SharedAp:
    """Access point on the uplink's own channel, sharing its connection."""

    def __init__(self, uplink: Optional[str] = None, runner: Optional[Runner] = None):
        uplink = uplink or default_uplink()
        self.uplink = uplink
        self.ap = free_ap_interface()
        self._runner = runner or _default_runner
        self._status = SharedApStatus(uplink=uplink)

    # -- helpers -------------------------------------------------------------

    def _sudo(self, argv: Sequence[str], timeout: int = 30) -> str:
        code, out, err = self._runner(["sudo", "-n"] + list(argv), timeout)
        if code != 0:
            first = (err or out or "command failed").strip().splitlines()
            raise SharedApError(first[0][:200] if first else "command failed")
        return out

    def uplink_channel(self) -> tuple[int, str]:
        out = self._sudo(["iw", "dev", self.uplink, "info"])
        return parse_channel(out)

    def status(self) -> SharedApStatus:
        return self._status

    # -- lifecycle -----------------------------------------------------------

    def start(self, ssid: str, password: str) -> SharedApStatus:
        ssid = validate_ssid(ssid)
        validate_passphrase(password)

        channel, band = self.uplink_channel()
        if is_dfs(channel):
            raise SharedApError(
                "the uplink is on channel {ch}, a radar-protected channel. This radio cannot "
                "serve an access point there while it is also a client on it, so the hotspot "
                "must use the exclusive mode or the uplink must move to a non-DFS channel "
                "(2.4 GHz, or 5 GHz channels 36-48 and 149-165).".format(ch=channel)
            )

        self.stop(quiet=True)
        self._sudo(["iw", "dev", self.uplink, "interface", "add", self.ap, "type", "__ap"])
        # NetworkManager would otherwise adopt the new interface and reset its type.
        self._sudo(["nmcli", "device", "set", self.ap, "managed", "no"])
        self._sudo(["ip", "link", "set", self.ap, "up"])

        self._sudo(["mkdir", "-p", "/run/sunbeam"])
        try:
            return self._activate(ssid, password, band, channel)
        except SharedApError:
            self.stop(quiet=True)
            raise

    def _activate(self, ssid: str, password: str, band: str, channel: int) -> SharedApStatus:
        hardware_mode = "g" if band == "2.4GHz" else "a"
        config = "\n".join([
            "interface=" + self.ap,
            "driver=nl80211",
            "ssid=" + ssid.strip(),
            "hw_mode=" + hardware_mode,
            "channel=" + str(channel),
            "wpa=2",
            "wpa_passphrase=" + password,
            "wpa_key_mgmt=WPA-PSK",
            "rsn_pairwise=CCMP",
            "country_code=US",
            "ieee80211d=1",
            "ieee80211h=1",
            "ignore_broadcast_ssid=0",
            "",
        ])
        self._write(CONFIG_PATH, config)
        self._sudo(["hostapd", "-B", "-P", "/run/sunbeam/hostapd.pid", CONFIG_PATH], timeout=90)

        self._sudo(["ip", "addr", "flush", "dev", self.ap])
        self._sudo(["ip", "addr", "add", DEFAULT_ADDRESS + "/24", "dev", self.ap])

        dnsmasq = "\n".join([
            "interface=" + self.ap,
            "bind-interfaces",
            "dhcp-range=10.42.0.50,10.42.0.200,12h",
            "dhcp-option=3," + DEFAULT_ADDRESS,
            "dhcp-option=6," + DEFAULT_ADDRESS,
            "server=1.1.1.1",
            "no-resolv",
            "",
        ])
        self._write(DNSMASQ_PATH, dnsmasq)
        self._sudo(["dnsmasq", "--conf-file=" + DNSMASQ_PATH])

        previous_forward = _read_ip_forward()
        # Persist before changing anything so a crash from here on is recoverable.
        _save_state({
            "ap": self.ap, "uplink": self.uplink,
            "hostapd_pidfile": "/run/sunbeam/hostapd.pid",
            "ip_forward_previous": previous_forward,
            "iptables": [" ".join(rule) for rule in self._rules()],
        })
        self._sudo(["sysctl", "-w", "net.ipv4.ip_forward=1"])
        self._share_rules(add=True)

        self._status = SharedApStatus(
            active=True, ssid=ssid.strip(), password=password, interface=self.ap,
            uplink=self.uplink, address=DEFAULT_ADDRESS, channel=channel, band=band,
        )
        return self._status

    def stop(self, quiet: bool = False) -> SharedApStatus:
        def attempt(argv: Sequence[str], tolerant: bool) -> None:
            try:
                self._sudo(argv)
            except SharedApError:
                if not (tolerant or quiet):
                    raise

        # Nothing running is the normal case for the first stop, so a failed pkill is
        # not an error; a failed teardown of the interface still is.
        attempt(["pkill", "-f", CONFIG_PATH], True)
        attempt(["pkill", "-f", "dnsmasq --conf-file=" + DNSMASQ_PATH], True)
        self._share_rules(add=False, tolerant=True)
        # A missing interface means the teardown is already complete.
        attempt(["iw", "dev", self.ap, "del"], True)
        self._status = SharedApStatus(uplink=self.uplink)
        if not quiet or self._state_is_ours():
            _clear_state()
        return self._status

    # -- internals

    def _state_is_ours(self) -> bool:
        state = _load_state()
        return bool(state) and state.get("ap") == self.ap

    def _rules(self, flag: str = "-A") -> list:
        return [
            ["iptables", flag, "POSTROUTING", "-t", "nat", "-s", "10.42.0.0/24",
             "-o", self.uplink, "-j", "MASQUERADE"],
            ["iptables", flag, "FORWARD", "-i", self.ap, "-o", self.uplink, "-j", "ACCEPT"],
            ["iptables", flag, "FORWARD", "-i", self.uplink, "-o", self.ap,
             "-m", "state", "--state", "ESTABLISHED,RELATED", "-j", "ACCEPT"],
        ]

    def _share_rules(self, add: bool, tolerant: bool = False) -> None:
        rules = self._rules("-A" if add else "-D")
        for rule in rules:
            try:
                self._sudo(rule)
            except SharedApError:
                if not tolerant:
                    raise

    def _write(self, path: str, content: str) -> None:
        """/run belongs to root, so stage the file then install it with the right mode."""
        import shutil
        import tempfile

        staging = tempfile.mkdtemp(prefix="sunbeam-ap-", dir=_private_base())  # mode 0700
        try:
            staged = os.path.join(staging, os.path.basename(path))
            fd = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(content)
            self._sudo(["install", "-m", "600", staged, path])
        finally:
            shutil.rmtree(staging, ignore_errors=True)
