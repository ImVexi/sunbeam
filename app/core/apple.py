"""What the iPad reports about itself over the cable, via libimobiledevice.

Everything here is best effort: the device can be unplugged, asleep, or running a build
where Apple has removed a domain. Every call returns a value or a reason, never an
exception, because this feeds a status page that must render whether or not a cable is in.
"""
from __future__ import annotations

import os
import plistlib
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional

CACHE_SECONDS = 20
PROFILE_CACHE_SECONDS = 600


def _run(args: List[str], timeout: float = 8.0) -> tuple:
    try:
        proc = subprocess.run(args, capture_output=True, timeout=timeout)
        return proc.returncode, proc.stdout.decode(errors="replace"), proc.stderr.decode(errors="replace")
    except subprocess.TimeoutExpired:
        return -9, "", "timed out"
    except OSError as error:
        return -1, "", str(error)


def _parse_expiry(text: str) -> Optional[float]:
    """Apple prints ISO-8601 with a Z; accept the older ctime form too."""
    if not text:
        return None
    from datetime import datetime, timezone

    for fmt in ("%Y-%m-%dT%H:%M:%SZ",):
        try:
            return datetime.strptime(text.strip(), fmt).replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text.strip().replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _plist(raw: str) -> Optional[dict]:
    try:
        return plistlib.loads(raw.encode())
    except Exception:
        return None


class AppleDevice:
    """Cached view of the attached device. Safe to call from a render loop."""

    def __init__(self, data_dir: Optional[Path] = None):
        self._data_dir = Path(data_dir or os.environ.get(
            "SUNBEAM_DATA", os.path.expanduser("~/.local/share/sunbeam")))
        self._crash_dir = self._data_dir / "ipad-crashes"
        self._cache: Dict[str, object] = {}
        self._cache_at = 0.0
        self._profiles: List[dict] = []
        self._profiles_at = 0.0
        self._lock = threading.Lock()
        self._lock_state = "unknown"
        self._watcher: Optional[threading.Thread] = None
        self._refreshing = False
        self._refresh_lock = threading.Lock()
        self._stop = threading.Event()

    # ---------------------------------------------------------------- helpers

    def _udid(self) -> str:
        code, out, _err = _run(["idevice_id", "-l"], timeout=5)
        return (out.split() or [""])[0] if code == 0 else ""

    def _domain(self, name: str) -> Optional[dict]:
        code, out, _err = _run(["ideviceinfo", "-q", name, "-x"], timeout=8)
        if code != 0 or not out.strip():
            return None
        return _plist(out)

    # ---------------------------------------------------------------- public

    def snapshot(self, force: bool = False) -> dict:
        """Never block the caller: a stale cache is refreshed in the background.

        Every read here shells out to libimobiledevice, which can take seconds when the
        device is asleep. The status page must still render, so it gets the last answer
        and a flag saying a fresh one is on the way.
        """
        now = time.time()
        if not force and self._cache and now - self._cache_at < CACHE_SECONDS:
            return self._cache
        if not force and self._cache:
            self._refresh_async()
            return dict(self._cache, stale=True)
        if not force:
            self._refresh_async()
            return {"present": None, "warming": True, "checked": int(now)}
        return self._refresh()

    def _refresh_async(self) -> None:
        with self._refresh_lock:
            if self._refreshing:
                return
            self._refreshing = True
        threading.Thread(target=self._refresh_guarded, name="apple-refresh", daemon=True).start()

    def _refresh_guarded(self) -> None:
        try:
            self._refresh()
        finally:
            self._refreshing = False

    def _refresh(self) -> dict:
        now = time.time()
        snap: dict = {"present": False, "checked": int(now)}
        udid = self._udid()
        if not udid:
            snap["reason"] = "No iPad on the cable."
            self._cache, self._cache_at = snap, now
            return snap

        snap["present"] = True
        snap["udid"] = udid
        base = _plist(_run(["ideviceinfo", "-x"], timeout=8)[1])
        if base:
            snap["device"] = {
                "name": base.get("DeviceName", ""),
                "model": base.get("ProductType", ""),
                "ios": base.get("ProductVersion", ""),
                "build": base.get("BuildVersion", ""),
                "serial": base.get("SerialNumber", ""),
                "region": base.get("RegionInfo", ""),
            }

        battery = self._domain("com.apple.mobile.battery")
        if battery:
            snap["battery"] = {
                "level": battery.get("BatteryCurrentCapacity"),
                "charging": bool(battery.get("BatteryIsCharging")),
                "external": bool(battery.get("ExternalConnected")),
                "fully_charged": bool(battery.get("FullyCharged")),
            }

        disk = self._domain("com.apple.disk_usage")
        if disk:
            def gb(value):
                try:
                    return round(int(value) / 1_000_000_000, 1)
                except (TypeError, ValueError):
                    return None
            snap["storage"] = {
                "capacity_gb": gb(disk.get("TotalDataCapacity")),
                "available_gb": gb(disk.get("TotalDataAvailable")),
                "media_gb": gb(disk.get("TotalMediaAvailable")),
            }

        wireless = self._domain("com.apple.mobile.wireless_lockdown")
        if wireless:
            snap["wireless"] = {
                "mac": (wireless.get("BonjourFullServiceName") or "").split("@")[0],
                "wifi_sync": bool(wireless.get("SupportsWifiSyncing")),
                "wifi_debug": bool(wireless.get("EnableWifiDebugging")),
            }

        snap["profiles"] = self.profiles()
        snap["crashes"] = self.crashes(limit=8)
        snap["locked"] = self._lock_state
        self._cache, self._cache_at = snap, now
        return snap

    def profiles(self, force: bool = False) -> List[dict]:
        """Installed provisioning profiles with real expiry dates.

        Sideloaded apps die when their profile lapses; the date is the whole point of
        showing these, so the profile is copied off and read rather than just named.
        """
        now = time.time()
        if not force and self._profiles and now - self._profiles_at < PROFILE_CACHE_SECONDS:
            return self._profiles

        listing = _run(["ideviceprovision", "list"], timeout=10)
        if listing[0] != 0:
            return self._profiles

        names = {}
        for line in listing[1].splitlines():
            match = re.match(r"^([0-9a-fA-F-]{36})\s+-\s+(.+)$", line.strip())
            if match:
                names[match.group(1)] = match.group(2)

        dump_dir = self._data_dir / "ipad-profiles"
        dump_dir.mkdir(parents=True, exist_ok=True)
        _run(["ideviceprovision", "copy", str(dump_dir)], timeout=20)

        rows = []
        for uuid, name in names.items():
            path = dump_dir / f"{uuid}.mobileprovision"
            expiry, team = "", ""
            if path.exists():
                code, out, _err = _run(["ideviceprovision", "dump", str(path)], timeout=10)
                if code == 0:
                    match = re.search(r"ExpirationDate:\s*(.+)", out)
                    if match:
                        expiry = match.group(1).strip()
                    match = re.search(r"TeamName:\s*(.+)", out)
                    if match:
                        team = match.group(1).strip()
            expires_at = _parse_expiry(expiry)
            days = round((expires_at - now) / 86400, 1) if expires_at else None
            rows.append({"id": uuid, "name": name, "team": team, "expires": expiry,
                         "days_left": days,
                         "expiring": days is not None and days < 3})
        rows.sort(key=lambda row: (row["days_left"] is None, row["days_left"]))
        self._profiles, self._profiles_at = rows, now
        return rows

    def crashes(self, limit: int = 8) -> List[dict]:
        """Recent device crash reports, copied (not moved) into a local folder."""
        self._crash_dir.mkdir(parents=True, exist_ok=True)
        _run(["idevicecrashreport", "-k", str(self._crash_dir)], timeout=45)
        rows = []
        for path in sorted(self._crash_dir.glob("*.ips"), key=lambda p: p.stat().st_mtime, reverse=True):
            process, kind = "", ""
            match = re.match(r"^(?:(\w+)\.)?([\w.]+)-(\d{4}-\d{2}-\d{2})", path.name)
            if match:
                process, kind = match.group(1) or "", match.group(2)
            rows.append({"file": path.name, "process": process, "kind": kind,
                         "when": int(path.stat().st_mtime)})
            if len(rows) >= limit:
                break
        return rows

    def syslog(self, lines: int = 120, process: str = "", seconds: float = 2.0) -> dict:
        """A short tail of the device log, optionally for one process.

        Two seconds of stream is enough to see whether a subsystem is complaining, and
        short enough that asking for it feels instant.
        """
        code, out, err = _run(["timeout", str(seconds), "idevicesyslog"], timeout=seconds + 6)
        text = out.splitlines()
        if process:
            needle = process.lower()
            text = [line for line in text if needle in line.lower()]
        return {"lines": text[-lines:], "total": len(text),
                "error": "" if text or code in (0, 124) else (err or "no output")[:160]}

    def lock_state(self) -> str:
        return self._lock_state

    def start_watch(self) -> None:
        """Follow lock and screen-blank events; the stream should not run into a dark screen."""
        if self._watcher and self._watcher.is_alive():
            return
        self._stop.clear()
        self._watcher = threading.Thread(target=self._watch_loop, name="apple-watch", daemon=True)
        self._watcher.start()

    def stop_watch(self) -> None:
        self._stop.set()
        # The loop is blocked reading the child's stdout; without ending the child it
        # never sees the flag.
        proc = getattr(self, "_watch_proc", None)
        if proc is not None:
            self._reap(proc)

    @staticmethod
    def _reap(proc) -> None:
        """Terminate and collect a child so it cannot linger as a zombie."""
        try:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3)
        except (OSError, subprocess.SubprocessError):
            pass

    def _watch_loop(self) -> None:
        while not self._stop.is_set():
            if not self._udid():
                time.sleep(5)
                continue
            try:
                proc = subprocess.Popen(
                    ["idevicenotificationproxy", "observe",
                     "com.apple.springboard.lockstate",
                     "com.apple.springboard.hasBlankedScreen",
                     "com.apple.springboard.lockcomplete"],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            except OSError:
                time.sleep(10)
                continue
            self._watch_proc = proc
            try:
                if proc.stdout is None:  # pragma: no cover - subprocess contract
                    time.sleep(5)
                    continue
                for line in proc.stdout:
                    if self._stop.is_set():
                        break
                    low = line.lower()
                    if "lockstate" in low:
                        self._lock_state = "locked" if re.search(r"lockstate[:= ]+\s*1", low) else "unlocked"
                    elif "hasblankedscreen" in low:
                        self._lock_state = "asleep" if re.search(r"hasblankedscreen[:= ]+\s*1", low) else "awake"
            finally:
                # Always collect the child: a bare terminate() left a zombie per reconnect.
                self._reap(proc)
                self._watch_proc = None
            self._stop.wait(2)
