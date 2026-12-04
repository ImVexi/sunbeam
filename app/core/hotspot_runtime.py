"""Turn the Wi-Fi hotspot on and off through NetworkManager.

The hotspot shares the only Wi-Fi radio, so bringing it up necessarily drops whatever
network that radio was on. The uplink is recorded before the switch so the app can put
the machine back on the network it came from, and so the interface can say what will be
lost before the user taps the toggle.
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
from dataclasses import dataclass, asdict, field
from typing import List, Optional, Sequence, Dict

CONNECTION_NAME = "sunbeam-hotspot"


# ============================================================================
# Shared Configuration and State Classes
# ============================================================================

SECURITY_CHOICES = {
    "wpa2": "WPA2 (AES)",
    "wpa3": "WPA3 (SAE)",
    "wpa2wpa3": "WPA2/WPA3 mixed",
}


@dataclass
class HotspotConfig:
    """User-requested hotspot configuration."""
    mode: str = "off"  # "off" | "shared" | "dedicated"
    ssid: str = "Sunbeam"
    password: str = ""
    security: str = "wpa2wpa3"
    band: str = "auto"  # "auto" | "2.4" | "5" | "6"
    channel: int = 0  # 0 = automatic
    width: int = 0  # 0 = automatic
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
        
        # Validate mode value
        if "mode" in data and data["mode"] not in ("off", "shared", "dedicated"):
            # Invalid mode defaults to "off"
            setattr(config, "mode", "off")
        elif "mode" in data and data["mode"] is not None:
            setattr(config, "mode", data["mode"])
        
        # Validate band value
        if "band" in data and data["band"] not in ("auto", "2.4", "5", "6"):
            # Invalid band defaults to "auto"
            setattr(config, "band", "auto")
        elif "band" in data and data["band"] is not None:
            setattr(config, "band", data["band"])
        
        # Validate security value
        if "security" in data and data["security"] not in SECURITY_CHOICES:
            # Invalid security defaults to "wpa2wpa3"
            setattr(config, "security", "wpa2wpa3")
        elif "security" in data and data["security"] is not None:
            setattr(config, "security", data["security"])
        
        # Other string fields
        for field_name in ("ssid", "password", "preferred"):
            if field_name in data and data[field_name] is not None:
                setattr(config, field_name, str(data[field_name]))
        
        # Boolean fields
        for field_name in ("hidden", "autostart"):
            if field_name in data and data[field_name] is not None:
                setattr(config, field_name, bool(data[field_name]))
        
        # Numeric fields
        for number_field in ("channel", "width"):
            try:
                setattr(config, number_field, int(data.get(number_field) or 0))
            except (TypeError, ValueError):
                setattr(config, number_field, 0)
        
        return config


@dataclass
class NegotiatedState:
    """Actual WiFi state read from system (not config)."""
    interface_name: str = ""
    band: str = ""  # "2.4 GHz", "5 GHz", "6 GHz"
    channel: int = 0
    width: int = 0  # MHz
    ssid: str = ""
    tx_power_dbm: int = 0
    security: str = ""
    # Timestamp when this was read (ms since epoch)
    read_time_ms: int = 0


def band_code(band: str) -> str:
    """NetworkManager's band names, which are not the same words the UI uses."""
    value = (band or "").replace(" ", "").lower()
    if value.startswith("2"):
        return "bg"
    if value.startswith("6"):
        return "6GHz"
    return "a"


class HotspotError(RuntimeError):
    """Raised when NetworkManager refuses an operation."""


@dataclass
class HotspotStatus:
    active: bool = False
    interface: str = "wlan0"
    connection: str = ""
    ssid: str = ""
    channel: int = 0
    band: str = ""
    uplink: str = ""
    password: str = ""
    error: str = ""

    def to_dict(self) -> dict:
        return {
            "active": self.active,
            "interface": self.interface,
            "connection": self.connection,
            "ssid": self.ssid,
            "channel": self.channel,
            "band": self.band,
            "uplink": self.uplink,
            "password": self.password,
            "error": self.error,
        }


def parse_active(connection_output: str) -> List[dict]:
    """Parse `nmcli -t -f NAME,DEVICE,TYPE,STATE connection show --active`."""
    rows = []
    for line in connection_output.splitlines():
        parts = line.split(":")
        if len(parts) < 4:
            continue
        rows.append({"name": parts[0], "device": parts[1], "type": parts[2], "state": parts[3]})
    return rows


def parse_iw_info(output: str) -> dict:
    """Read ssid and channel out of `iw dev <if> info`."""
    info = {"ssid": "", "channel": 0, "band": ""}
    for line in output.splitlines():
        stripped = line.strip()
        if stripped.startswith("ssid "):
            info["ssid"] = stripped[5:].strip()
        elif stripped.startswith("channel "):
            rest = stripped[8:].split()
            if rest and rest[0].isdigit():
                info["channel"] = int(rest[0])
            if "(6" in stripped and "GHz" in stripped:
                info["band"] = "6GHz"
    return info


def band_for_channel(channel: int) -> str:
    """Best guess from the channel number alone. 6 GHz reuses low channel numbers, so a
    low channel is read as 5 GHz unless the interface reports otherwise."""
    if channel <= 14:
        return "2.4GHz"
    if channel <= 196:
        return "5GHz"
    return "6GHz"


# What "automatic" means in practice, per band. 5 GHz uses a non-DFS channel at 80 MHz:
# wide enough to matter, no radar check, no 60-second wait before the SSID exists.
AUTO_PLAN = {
    "2.4 GHz": (6, 20),
    "2.4GHz": (6, 20),
    "5 GHz": (36, 80),
    "5GHz": (36, 80),
    "6 GHz": (5, 80),
    "6GHz": (5, 80),
}


def resolve_auto(band: str, channel: int, width: int):
    """Turn "automatic" into a channel and width the radio will actually honour."""
    plan_channel, plan_width = AUTO_PLAN.get(band or "", AUTO_PLAN["5 GHz"])
    return (channel or plan_channel, width or plan_width)


class HotspotRuntime:
    def __init__(self, interface: str = "wlan0", runner=None, connection_name: str = CONNECTION_NAME):
        self.interface = interface
        self._generated_password = ""
        self._auto_choice = {}
        self.connection_name = connection_name
        self._runner = runner or self._default_runner

    # -- process plumbing ----------------------------------------------------

    @staticmethod
    def _default_runner(argv: Sequence[str], timeout: int = 30):
        try:
            done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.SubprocessError) as exc:
            return 127, "", str(exc)
        return done.returncode, done.stdout, done.stderr

    def _call(self, argv: Sequence[str], timeout: int = 30) -> str:
        code, out, err = self._runner(argv, timeout)
        message = (err or out or "command failed").strip().splitlines()
        first = message[0][:200] if message else "command failed"
        # NetworkManager guards profile changes behind polkit, which a user session does
        # not satisfy. Retry through sudo once; the machine grants this user passwordless
        # rights, and a real refusal still surfaces as an error below.
        denied = ("Insufficient privileges", "Not authorized")
        if code != 0 and any(word in first for word in denied) and argv[:1] != ["sudo"]:
            code, out, err = self._runner(["sudo", "-n"] + list(argv), timeout)
            message = (err or out or "command failed").strip().splitlines()
            first = message[0][:200] if message else "command failed"
        if code != 0:
            raise HotspotError(first)
        return out

    # -- queries -------------------------------------------------------------

    def active_connections(self) -> List[dict]:
        try:
            out = self._call(["nmcli", "-t", "-f", "NAME,DEVICE,TYPE,STATE",
                              "connection", "show", "--active"])
        except HotspotError:
            return []
        return parse_active(out)

    def uplink(self) -> str:
        """The non-hotspot connection currently on this machine, if any."""
        for row in self.active_connections():
            if row["name"] == self.connection_name or row["type"] == "bridge":
                continue
            if row["device"] in ("", "lo"):
                continue
            return row["name"]
        return ""

    def status(self) -> HotspotStatus:
        status = HotspotStatus(interface=self.interface)
        rows = self.active_connections()
        for row in rows:
            if row["name"] == self.connection_name:
                status.active = True
                status.connection = row["name"]
        status.uplink = self.uplink()
        try:
            info = parse_iw_info(self._call(["iw", "dev", self.interface, "info"]))
        except HotspotError:
            info = {"ssid": "", "channel": 0, "band": ""}
        status.ssid = info["ssid"]
        status.channel = info["channel"]
        status.band = info["band"] or (band_for_channel(info["channel"]) if info["channel"] else "")
        return status

    # -- mutations -----------------------------------------------------------

    def _connection_exists(self) -> bool:
        try:
            out = self._call(["nmcli", "-t", "-f", "NAME", "connection", "show"])
        except HotspotError:
            return False
        return self.connection_name in {line.strip() for line in out.splitlines()}

    def _scan_nearby(self):
        """Nearby access points, or an empty list when the radio will not scan.

        Triggering a scan is polkit-protected, so it goes through sudo; reading the cached
        list is not. Results arrive asynchronously, so the list is polled rather than read
        once, and the link is dropped for a moment if hostapd is holding the radio.
        """
        from app.core import channelscan
        import time as _time

        real = getattr(self._runner, "__name__", "") == "_default_runner"

        def read():
            code, out, _err = self._runner(
                ["nmcli", "-t", "-f", "CHAN,SIGNAL,FREQ,SSID", "device", "wifi", "list"], 20)
            if code != 0:
                return []
            return channelscan.parse_nmcli_wifi_list(out or "")

        def rescan():
            self._runner(["sudo", "-n", "nmcli", "device", "wifi", "rescan"], 25)

        def wait_for_results(seconds: float = 9.0):
            if not real:
                return read()
            deadline = _time.time() + seconds
            while _time.time() < deadline:
                _time.sleep(1.5)
                found = read()
                if found:
                    return found
            return []

        try:
            rescan()
        except Exception:
            return []
        found = wait_for_results()
        if found:
            return found
        # An access point owns the radio: it cannot scan on demand. Drop the link briefly;
        # enable() rebuilds the hotspot immediately after this call anyway.
        try:
            self._runner(["sudo", "-n", "nmcli", "device", "disconnect", self.interface], 25)
        except Exception:
            return []
        if not real:
            return read()
        _time.sleep(2)
        rescan()
        return wait_for_results()

    AUTO_FILE = os.path.join(os.path.expanduser("~/.config/sunbeam"), "hotspot-auto.json")

    def auto_choice(self) -> dict:
        """The last automatic decision, surviving a restart of the app."""
        if self._auto_choice:
            return dict(self._auto_choice)
        try:
            with open(self.AUTO_FILE, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _remember_auto(self, choice: dict) -> None:
        self._auto_choice = dict(choice)
        try:
            os.makedirs(os.path.dirname(self.AUTO_FILE), exist_ok=True)
            with open(self.AUTO_FILE, "w", encoding="utf-8") as handle:
                json.dump(self._auto_choice, handle, indent=2)
        except OSError:
            pass

    def _choose_auto(self, band: str, channel: int, width: int):
        """Channel and width for "automatic", based on what is on the air right now."""
        from app.core import channelscan

        nearby = self._scan_nearby()
        band_is_5 = not str(band).replace(" ", "").startswith("2.4")
        widths = [width] if width else ([80, 40, 20] if band_is_5 else [40, 20])
        if channel:
            # Channel is pinned: only choose the width, and choose it for that channel.
            for candidate in widths:
                if channelscan.interference(nearby, channelscan.block_for(channel, candidate)) <= \
                        {80: 0, 40: 1, 20: 2}.get(candidate, 0):
                    self._remember_auto({"channel": channel, "width": candidate,
                                         "reason": f"channel {channel} kept; {candidate} MHz fits"})
                    return channel, candidate
            self._remember_auto({"channel": channel, "width": 20,
                                 "reason": f"channel {channel} kept; 20 MHz is all it will take"})
            return channel, 20
        if not nearby:
            # No scan data is not a reason to guess narrowly: fall back to the static plan.
            self._remember_auto({"channel": 0, "width": 0, "reason": "no scan data"})
            return resolve_auto(band, channel, width)
        picked = channelscan.best_for_band(band, nearby, widths)
        if width:
            picked["width"] = width
        self._remember_auto(picked)
        return int(picked["channel"]), int(picked["width"])

    def _refuse_dfs_block(self, band: str, channel: int, width: int) -> None:
        """Refuse a width that cannot be reached without DFS, in plain words.

        The driver does not say no to these. It accepts the profile, then never beacons,
        which is how an apply ends up sitting at "applying" until something gives up.

        80 MHz is checked against the block the channel actually belongs to: 44 is inside
        36-48 and needs no radar check. 160 MHz is refused outright on 5 GHz, because the
        only 160 MHz block at the bottom of the band is 36-64, and half of that is DFS.
        """
        if band_code(band) != "a" or not channel or width < 40:
            return
        from app.core import channelscan
        if width == 160:
            raise HotspotError(
                f"160 MHz is not usable on this card. The only 160 MHz block at the "
                f"bottom of the band is 36-64, and 52-64 are DFS radar channels; the "
                f"upper blocks reach channel 128, which is DFS as well. The driver accepts "
                f"the setting and then never starts the AP. Use 80 MHz, or a channel from "
                f"149 upwards at 40 or 80 MHz."
            )
        block = channelscan.block_for(channel, width)
        dfs = [c for c in block if c in channelscan.DFS_5GHZ]
        if not dfs:
            return
        raise HotspotError(
            f"{width} MHz at channel {channel} spans channels {min(block)}-{max(block)}, "
            f"and {min(dfs)}-{max(dfs)} are DFS radar channels. This card will not run an "
            f"access point there. Pick a channel from 149 upwards."
        )

    def enable(self, settings: dict) -> HotspotStatus:
        """Create or update the hotspot connection and bring it up.

        `settings` carries ssid, password, band ("2.4GHz"/"5GHz"/"6GHz"), channel and
        width in MHz. Channel 0 means "pick one", which is left to NetworkManager.
        """
        ssid = (settings.get("ssid") or "Sunbeam").strip()
        password = settings.get("password") or ""
        if not password:
            # A keyless AP is not something NetworkManager will activate, and an open
            # hotspot is not something to leave running. Mint a password and report it.
            alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
            password = "".join(secrets.choice(alphabet) for _ in range(12))
            self._generated_password = password
        band = settings.get("band") or "5 GHz"
        channel = int(settings.get("channel") or 0)
        width = int(settings.get("width") or 0)
        # "Automatic" used to mean the width was never sent to NetworkManager at all,
        # because a width without a fixed channel is rejected. NM then chose for itself
        # and chose 20 MHz every time. Automatic now resolves to a real channel and the
        # widest sane width for the band, and the status shows what it settled on.
        if not channel or not width:
            channel, width = self._choose_auto(band, channel, width)
        self._refuse_dfs_block(band, channel, width)
        security = settings.get("security") or "wpa2wpa3"
        hidden = bool(settings.get("hidden"))

        # Build under a temporary name when a profile is live, so a failure at `add`
        # leaves the running access point untouched instead of deleted.
        exists = self._connection_exists()
        new_name = f"{self.connection_name}-new" if exists else self.connection_name
        argv = ["nmcli", "connection", "add", "type", "wifi", "ifname", self.interface,
                "con-name", new_name, "ssid", ssid,
                "802-11-wireless.mode", "ap",
                "802-11-wireless.band", band_code(band),
                "ipv4.method", "shared", "ipv6.method", "ignore"]
        # A width without a fixed channel is rejected by NetworkManager, which is why the
        # pair is always resolved above rather than left to the daemon's taste.
        argv.extend(["802-11-wireless.channel", str(channel),
                     "802-11-wireless.channel-width", str(width)])
        if len(password) < 8:
            raise HotspotError("hotspot password must be at least 8 characters")
        if hidden:
            argv.extend(["802-11-wireless.hidden", "yes"])
        key_mgmt = {"wpa2": "wpa-psk", "wpa3": "sae", "wpa2wpa3": "wpa-psk"}.get(security, "wpa-psk")
        # PMF is mandatory for SAE and optional for PSK. Demanding it from a wpa-psk AP
        # makes wpa_supplicant fail with "WPA initialization failed" and the activation
        # dies - which is exactly what a "required" pmf on a wpa-psk profile did here.
        argv.extend(["802-11-wireless-security.key-mgmt", key_mgmt,
                     "802-11-wireless-security.psk", password,
                     "802-11-wireless-security.pmf",
                     "required" if security == "wpa3" else "optional"])

        if exists:
            # A stale temp profile from an interrupted run must not collide.
            try:
                self._call(["nmcli", "connection", "delete", new_name])
            except HotspotError:
                pass
        self._call(argv)
        if exists:
            # The new profile exists and is valid: only now retire the old one.
            self._call(["nmcli", "connection", "delete", self.connection_name])
            self._call(["nmcli", "connection", "modify", new_name,
                        "connection.id", self.connection_name])
        # An access point on a DFS channel waits for a clear-channel check before it
        # beacons, and NetworkManager sits on the command until that finishes. Hold it to
        # 35 s and say so, rather than letting the request hang until something upstream
        # gives up.
        try:
            self._call(["nmcli", "connection", "up", self.connection_name], timeout=35)
        except HotspotError as exc:
            if "timed out" in str(exc).lower():
                raise HotspotError(
                    f"the radio did not bring the access point up within 35 seconds "
                    f"(channel {channel}, {width} MHz). This card will not start an AP on a "  
                    f"DFS channel; pick a channel below 52, or 149 and above."
                ) from exc
            raise
        status = self.status()
        status.password = password
        return status

    def apply(self, settings: dict, probe=None) -> HotspotStatus:
        """Bring the hotspot up, then prove it works — or put the machine back as it was.

        A wrong band or channel can take the radio down and leave the machine with no way
        to be reached. The uplink that was active before the change is recorded first, and
        if `probe` reports failure the hotspot is torn down and that uplink restored.
        """
        previous = ""
        try:
            for row in self.active_connections():
                if row.get("device") == self.interface and row.get("type") == "802-11-wireless":
                    previous = row.get("name") or ""
                    break
        except HotspotError:
            previous = ""

        try:
            status = self.enable(settings)
        except HotspotError as exc:
            # A failed bring-up must not strand the radio with no uplink and no AP.
            self.disable()
            restored = self.restore_uplink(previous)
            raise HotspotError(
                f"{exc}" + (" The previous connection was restored." if restored else "")
            ) from exc
        if probe is not None:
            try:
                healthy = bool(probe())
            except Exception:  # pragma: no cover - probe is host code
                healthy = False
            if not healthy:
                self.disable()
                restored = self.restore_uplink(previous)
                raise HotspotError(
                    "The hotspot came up but the network did not answer, so the change was "
                    "reverted" + (" and the previous connection restored." if restored else ".")
                )
        return status

    def disable(self) -> HotspotStatus:
        if self._connection_exists():
            try:
                self._call(["nmcli", "connection", "down", self.connection_name], timeout=45)
            except HotspotError:
                pass
        return self.status()

    def restore_uplink(self, name: str) -> bool:
        """Put the radio back on the network it was using before the hotspot."""
        if not name:
            return False
        try:
            self._call(["nmcli", "connection", "up", name], timeout=60)
            return True
        except HotspotError:
            return False
