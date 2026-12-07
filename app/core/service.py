"""The application service layer.

Both front ends — the Qt desktop interface and the remote web interface — drive the machine
through this object. It owns every action and every piece of state the interfaces can see, so
neither surface contains business logic of its own and they cannot drift apart.

Shape of the contract:

    state()                     -> a JSON-serialisable snapshot
    execute(name, payload, actor) -> {"ok": bool, "error": str|None, "data": ...}
    subscribe(callback)         -> called with an event dict whenever state changes

Commands are namespaced by area: ``stream.start``, ``display.mode``, ``sunshine.set``. A
command that changes state notifies every subscriber, which is what keeps two open clients
looking at the same thing.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import re
import secrets
import subprocess
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Callable, Dict, List, Optional

VERSION = "1.1.0"
log = logging.getLogger(__name__)
from app.core import automation as automation_rules
from app.core import clientpath, hotspot_plan, hotspot_runtime, netcaps, netstats, shared_ap, wifi_caps
from app.core import power_presets
from app.core.session_history import SessionHistory, SessionTracker
from app.core.sunshine import recommend_settings as sunshine_recommend
from app.core.uplinks import UplinkSelector, UplinkSettings
from app.core.telemetry.collectors.throughput import ThroughputCollector
from app.core.telemetry.collectors import usb as usb_collector
from app.core.telemetry.collectors import client_link
from app.core import notify
from app.core.telemetry.metrics import Metric, MetricStatus

try:  # written by a separate module; the app still runs without it
    from app.core import speedtest
except ImportError:  # pragma: no cover
    speedtest = None

# Commands whose effect only becomes real after Sunshine restarts. The interface marks these
# instead of pretending the change is already live.
RESTART_REQUIRED = {"sunshine.set", "sunshine.reset"}

# Commands that can interrupt a live stream. The remote interface asks for confirmation.
DISRUPTIVE = {"stream.stop", "display.mode", "sunshine.restart", "remote.revoke",
              "network.hotspot_mode"}


class ServiceError(ValueError):
    """Raised for a rejected command."""


_CLIENT_BUILD: Optional[str] = None


def client_build() -> str:
    """Short fingerprint of the served web client, so a tablet can tell what it is running."""
    global _CLIENT_BUILD
    if _CLIENT_BUILD is not None:
        return _CLIENT_BUILD
    import hashlib
    from pathlib import Path

    asset = Path(__file__).resolve().parent.parent / "web" / "app.js"
    try:
        _CLIENT_BUILD = hashlib.md5(asset.read_bytes()).hexdigest()[:8]
    except OSError:
        _CLIENT_BUILD = ""
    return _CLIENT_BUILD


def drop_private_usb(rows: List[dict]) -> List[dict]:
    """Remove the iPad's private NCM function; it carries no address and no user traffic.

    Both functions arrive from netstats as "iPad USB". Only the one with an IPv4 address is a
    connection; the other is Apple's device channel and would read as a second, broken cable.
    """
    return [row for row in rows
            if not (row.get("name") == "iPad USB" and not row.get("ip"))]


class AppService:
    # Client subnets for local-link identification
    CLIENT_SUBNETS = [
        ipaddress.IPv4Network("10.42.0.0/24"),
        ipaddress.IPv4Network("10.42.1.0/24"),
    ]

    def __init__(self, controller, theme, sunshine, audit_path: Optional[str] = None):
        self.controller = controller
        self.theme = theme
        self.sunshine = sunshine
        self.audit_path = audit_path or os.path.expanduser("~/.config/sunbeam/audit.log")
        self.hotspot = hotspot_runtime.HotspotRuntime()
        self.automation = automation_rules.AutomationStore()
        self._speed_samples: List[dict] = []
        self._last_speed: dict = {}
        self._net_previous: dict = {}
        self._net_at: float = 0.0
        self._lan_down_since: float = 0.0
        # state() is read on every poll and every broadcast, and it shells out to ip/nmcli.
        # Two calls inside one second must not pay for that twice.
        self._net_cache: tuple = (0.0, [])
        self._hotspot_cache: tuple = (0.0, {})
        self.shared = shared_ap.SharedAp()
        self._caps_cache: tuple = (0.0, {})
        self._path_state = {"interface": "", "streak": 0}
        self._apple_device = None
        self.network_config_path = os.path.expanduser("~/.config/sunbeam/network.json")
        self.settings_path = os.path.expanduser("~/.config/sunbeam/settings.json")
        # Initialize uplink selector before loading settings (settings loads uplink config)
        self._uplink_selector = UplinkSelector()
        self._uplink_cache: tuple = (0.0, {})
        self._settings = self._load_settings()
        self._touch = None
        self._touch_gap_since = 0.0
        self._live_cache: tuple = (0.0, None)
        self._pending_cache: tuple = (0.0, [])
        self._network_config = self._load_network_config()
        self._pairer = None
        self._pair_state: dict = {}
        # Throughput collectors for each interface (created on demand in connections())
        self._throughput_collectors: Dict[str, ThroughputCollector] = {}
        self._history = SessionHistory()
        self._history_tracker = SessionTracker()
        self._device_profiles = None
        self._usb_watch = None
        self._events = self._start_events()
        if self._settings.get("autostart_usb"):
            try:
                self._start_usb_watch()
            except Exception:
                self._usb_watch = None
        # Only one process per user runs the background loops (B12); other instances
        # serve their UI/web surface and leave pairing, touch and vdisplay upkeep alone.
        from app.core import instance_lock

        self.owns_loops = instance_lock.acquire()
        self._install_touch_hooks()
        if self.owns_loops:
            self._install_pairing_watch()
            self._readopt_slots()
        self._listeners: List[Callable[[dict], None]] = []
        self._restart_pending = False
        self._revision = 0
        self._section_errors: Dict[str, dict] = {}
        self._section_log_interval: float = 300.0
        self._handlers = {
            "app.refresh": self._refresh,
            "config.export": self._config_export,
            "config.import": self._config_import,
            "history.list": self._history_list,
            "power.preset": self._power_preset,
            "audio.rnnoise": self._audio_rnnoise,
            "stream.start": self._stream_start,
            "stream.stop": self._stream_stop,
            "display.mode": self._display_mode,
            "display.target": self._display_target,
            "display.resolution": self._display_resolution,
            "connection.select": self._connection_select,
            "sunshine.set": self._sunshine_set,
            "sunshine.reset": self._sunshine_reset,
            "sunshine.restart": self._sunshine_restart,
            "theme.select": self._theme_select,
            "apple.refresh": self._apple_refresh,
            "pairing.auto": self._pairing_auto,
            "pairing.credentials": self._pairing_credentials,
            "pairing.pin": self._pairing_pin,
            "pairing.clear": self._pairing_clear,
            "touch.toggle": self._touch_toggle,
            "touch.restore": self._touch_restore,
            "touch.keyboard": self._touch_keyboard,
            "telemetry.target": self._telemetry_target,
            "telemetry.export": self._telemetry_export,
            "hotspot.save": self._hotspot_save,
            "profile.select": self._profile_select,
            "profile.toggle": self._profile_toggle,
            "gestures.save": self._gestures_save,
            "remote.revoke": self._remote_revoke,
            "hotspot.enable": self._hotspot_enable,
            "hotspot.disable": self._hotspot_disable,
            "automation.set": self._automation_set,
            "automation.remove": self._automation_remove,
            "speed.report": self._speed_report,
            "network.prefer": self._network_prefer,
            "display.end_session": self._display_end_session,
            "network.hotspot_config": self._network_hotspot_config,
            "network.hotspot_mode": self._network_hotspot_mode,
            "network.hotspot_start": self._network_hotspot_start,
            "network.hotspot_stop": self._network_hotspot_stop,
            "hotspot.shared_enable": self._hotspot_shared_enable,
            "hotspot.shared_disable": self._hotspot_shared_disable,
            "uplink.status": self._uplink_status,
            "uplink.set_priority": self._uplink_set_priority,
            "uplink.force": self._uplink_force,
            "uplink.resume_automatic": self._uplink_resume_automatic,
            "uplink.set_passthrough": self._uplink_set_passthrough,
            "uplink.set_connection": self._uplink_set_connection,
            "uplink.plan": self._uplink_plan,
            "uplink.apply": self._uplink_apply,
            "instances.list": self._instances_list,
            "instances.add": self._instances_add,
            "instances.remove": self._instances_remove,
            "instances.layout.set": self._instances_layout_set,
            "layout.set": self._instances_layout_set,
            "displays.layout.set": self._displays_layout_set,
        }

    # -- subscription --------------------------------------------------------

    def subscribe(self, callback: Callable[[dict], None]) -> Callable[[], None]:
        self._listeners.append(callback)

        def unsubscribe():
            if callback in self._listeners:
                self._listeners.remove(callback)

        return unsubscribe

    def revision(self) -> int:
        """Counter bumped on every change. Lets a reader cache the snapshot exactly."""
        return self._revision

    def _notify(self, event: str, **extra) -> None:
        self._revision += 1
        payload = {"event": event, "revision": self._revision, "at": time.time()}
        payload.update(extra)
        for listener in list(self._listeners):
            try:
                listener(payload)
            except Exception:
                continue

    # -- state ---------------------------------------------------------------

    def _preference_options(self, links: List[dict]) -> List[dict]:
        """The transports that exist on this machine, with a reason when one is absent."""
        present = {link.get("kind") for link in links}
        order = ["usb", "ethernet", "wifi", "hotspot"]
        options = [{"value": "auto", "label": "Automatic", "enabled": True,
                    "reason": "USB-C, then direct Ethernet, then Wi-Fi."}]
        names = {"usb": "USB-C", "ethernet": "Direct Ethernet", "wifi": "Wi-Fi",
                 "hotspot": "Hotspot"}
        for kind in order:
            options.append({
                "value": kind,
                "label": names[kind],
                "enabled": kind in present,
                "reason": "" if kind in present else f"No {names[kind]} link is up.",
            })
        return options

    def _install_touch_hooks(self) -> None:
        """Apply and restore the touch profile wherever the display mode changes.

        The mode is set from the QML window, the web page and the command bus, so the
        hook goes on the controller method itself rather than on any one caller.
        """
        for name in ("set_display_mode", "stop_stream"):
            original = getattr(self.controller, name, None)
            if not callable(original) or getattr(original, "_touch_hooked", False):
                continue

            def wrapped(*args, __original=original, **kwargs):
                result = __original(*args, **kwargs)
                try:
                    self.sync_touch_profile()
                except Exception:
                    pass
                return result

            wrapped._touch_hooked = True
            try:
                setattr(self.controller, name, wrapped)
            except (AttributeError, TypeError):
                pass

        # A profile left behind by a crash, a logout or a reboot is undone on the next
        # start, before anything draws the desktop.
        import threading

        if not getattr(self, "owns_loops", True):
            return
        threading.Thread(target=self._restore_leftover_profile, daemon=True).start()
        self._install_touch_watch()
        self._install_vdisplay_watch()
        return

    def _install_vdisplay_watch(self) -> None:
        """Take down a virtual output that nothing is using.

        Sunshine creates the output in its prep command and removes it in its undo
        command. When Sunshine dies without running undo - crash, kill, failed start -
        the output stays registered, sitting at the same origin as the panel. That is
        what turns an extended desktop into a mirror and leaves a phantom screen no
        client is watching.

        Two quiet checks in a row before acting: Sunshine creates the output moments
        before it reports itself running, and deleting it in that gap would break the
        connection it was just made for.
        """
        import shutil as _shutil
        import threading

        if _shutil.which("vdisplay") is None:
            return

        def loop():
            streak = 0
            while True:
                try:
                    streak = streak + 1 if self._vdisplay_leftover() else 0
                    if streak >= 2:
                        self._remove_leftover_vdisplay()
                        streak = 0
                except Exception:
                    streak = 0
                time.sleep(20)

        threading.Thread(target=loop, name="vdisplay-cleanup", daemon=True).start()

    def _vdisplay_leftover(self) -> bool:
        """A virtual output exists while nothing is streaming into it."""
        from app.core.vdisplay import VDisplay

        if not VDisplay().live():
            return False
        # Only a definite "nothing is capturing" counts. An unreadable state must not
        # delete the output a stream is using.
        return self.stream_running() is False

    def _remove_leftover_vdisplay(self, display=None) -> bool:
        """Remove the orphan, re-checking at the last moment so a stream that just
        started keeps its output. Returns whether anything was removed."""
        from app.core.vdisplay import VDisplay

        display = display or VDisplay()
        live = display.live()
        if not live or self.stream_running() is not False:
            return False
        # Ask the shell guard to remove it instead of doing it here. `vdisplay reconcile`
        # holds the same lock the prep uses, waits out the handshake grace, and asks the
        # sockets the same question - one implementation, one answer.
        removed = bool(display.reconcile())
        if removed:
            self._audit("service", "vdisplay.removed", {"output": live})
        return removed

    def _install_touch_watch(self) -> None:
        """Keep the touch profile matching reality.

        `vdisplay` re-creates the virtual monitor on every connect and it comes back at
        scale 1, so a profile applied once would silently stop applying after the iPad
        reconnects. This re-asserts it, and restores it when the mode ends.
        """
        import threading

        def loop():
            while True:
                try:
                    if self._settings.get("touch_profile") or self.touch_profile().active:
                        self.sync_touch_profile()
                except Exception:
                    pass
                time.sleep(5)

        threading.Thread(target=loop, name="touch-profile", daemon=True).start()

    def pairing(self):
        if self._pairer is None:
            from app.core.sunshine_pair import SunshinePairing

            self._pairer = SunshinePairing()
        return self._pairer

    def _install_pairing_watch(self) -> None:
        """Approve Moonlight-style clients automatically on links we own."""
        import threading

        def loop():
            while True:
                try:
                    self._pair_tick()
                except Exception:
                    pass
                time.sleep(2)

        threading.Thread(target=loop, name="sunshine-pairing", daemon=True).start()

        # Client-link transitions must be observed even when nobody has the panel open,
        # otherwise a plug or unplug goes unnoticed and no notification is sent.
        def link_loop():
            while True:
                try:
                    self._client_link_payload()
                except Exception:
                    pass
                time.sleep(5)

        threading.Thread(target=link_loop, name="client-links", daemon=True).start()

    def _readopt_slots(self) -> None:
        """After a restart or reboot, bring back the second-device instance(s) the owner
        switched on: unit template, config, web login and the running unit."""
        mgr = self.instance_manager()   # built here, not in the thread: no race with callers

        def run() -> None:
            try:
                rows = mgr.reconcile()
                if rows:
                    self._audit_pairing({"event": "instances.readopt", "at": int(time.time()),
                                         "slots": rows})
            except Exception as error:  # never block start-up on this
                self._audit_pairing({"event": "instances.readopt_failed", "at": int(time.time()),
                                     "reason": str(error)[:200]})

        threading.Thread(target=run, name="slots-readopt", daemon=True).start()

    def _pair_tick(self) -> None:
        auto = bool(self._settings.get("auto_pair", True))
        pairer = self.pairing()
        results = pairer.approve_if_trusted(self.trusted_link, auto=auto)
        for row in results:
            self._pair_state = dict(row, at=int(time.time()))
            self._audit_pairing(row)
        self._expire_stale_session(pairer)
        self._adopt_trusted_clients(pairer, auto)
        self._slot_pair_tick(auto)
        self._slot_layout_guard()

    # -- second-device (slot) pairing and layout upkeep -----------------------------------
    def slot_pairing(self, slot: int):
        """The pairing helper for one extra Sunshine instance (own web port, log, ports)."""
        pairers = self.__dict__.setdefault("_slot_pairers", {})
        n = int(slot)
        if n not in pairers:
            from app.core import instances as inst
            from app.core.sunshine_pair import SunshinePairing

            mgr = self.instance_manager()
            ports = inst.slot_ports(n)
            pairers[n] = SunshinePairing(
                config_dir=mgr.creds_dir, log_path=mgr.log_path(n), base_url=mgr.web_url(n),
                creds_path=mgr.creds_path(n), state_path=mgr.state_path(n),
                control_ports=(str(ports["https"]), str(ports["http"])),
                video_ports=tuple(str(ports[k]) for k in ("video", "control", "audio", "rtsp")),
                unit=mgr.unit(n))
        return pairers[n]

    def _slot_pair_tick(self, auto: bool) -> None:
        mgr = self.instance_manager()
        try:
            slots = [int(k) for k in mgr._load()["slots"]]
        except Exception:
            slots = []
        pending = self.__dict__.setdefault("_slot_pending", {})
        for gone in [k for k in pending if k not in slots]:
            pending.pop(gone, None)
            self.__dict__.setdefault("_slot_pairers", {}).pop(gone, None)
        for n in slots:
            pairer = self.slot_pairing(n)
            if not pairer.has_credentials():
                pending[n] = []
                continue
            # A slot session left behind by an abandoned attempt blocks the client's next
            # one with "a pairing session with this uniqueid already exists", and the
            # client answers that by showing no PIN at all.
            self._expire_stale_session(pairer, slot=n)
            for row in pairer.approve_if_trusted(self.trusted_link, auto=auto,
                                                 name=f"auto-approved on {mgr.sunshine_name(n)}"):
                self._pair_state = dict(row, slot=n, at=int(time.time()))
                self._audit_pairing(self._pair_state)
            rows = []
            for row in pairer.pairings():
                address = row.get("address", "")
                rows.append({"name": row.get("name", ""), "address": address,
                             "id": row.get("id", ""), "link": self.trusted_link(address)})
            pending[n] = rows

    def _slot_layout_guard(self) -> None:
        """Keep every virtual display beside the panel with no overlap while slots exist."""
        now = time.time()
        if now - self.__dict__.get("_guard_at", 0.0) < 6.0:
            return
        self._guard_at = now
        mgr = self.instance_manager()
        slots = mgr._load()["slots"]
        if not slots:
            return
        from app.core.instances import find_detached, find_overlaps
        outputs = (self.displays_state() or {}).get("outputs") or []
        overlap, detached = find_overlaps(outputs), find_detached(outputs)
        if not overlap and not detached:
            return
        if now - self.__dict__.get("_guard_fixed_at", 0.0) < 12.0:
            return
        self._guard_fixed_at = now
        positions = {int(k): v.get("position", "right") for k, v in slots.items()}
        result = mgr.set_layout(positions, apply=True)
        self.display_probe().invalidate()
        self._audit_pairing({"event": "layout.guard", "at": int(now),
                             "applied": result.get("applied"), "reason": result.get("reason", ""),
                             "overlap": overlap, "detached": detached})

    def _slot_pairing_rows(self) -> list:
        mgr = self.instance_manager()
        rows = []
        try:
            slots = [int(k) for k in mgr._load()["slots"]]
        except Exception:
            return rows
        pending = self.__dict__.get("_slot_pending", {})
        for n in sorted(slots):
            pairer = self.slot_pairing(n)
            rows.append({"slot": n, "name": mgr.sunshine_name(n),
                         "has_credentials": pairer.has_credentials(),
                         "pending": pending.get(n, []),
                         "pin_known": bool(pairer.last_pin)})
        return rows

    def _expire_stale_session(self, pairer, slot: Optional[int] = None) -> None:
        """Abandoned sessions block the next attempt, so retire them on a timer."""
        try:
            rows = pairer.pairings()
        except Exception:
            return
        # Each slot instance holds its own session list; the main instance keeps using the
        # attribute the tests and the audit already know.
        seen_key = "_session_seen" if slot is None else f"_session_seen_slot_{int(slot)}"
        ids = {row.get("id") or row.get("name") for row in rows}
        now = time.time()
        if not ids:
            setattr(self, seen_key, {})
            return
        seen = getattr(self, seen_key, None) or {}
        seen = {key: seen.get(key, now) for key in ids}
        setattr(self, seen_key, seen)
        oldest = min(seen.values())
        if now - oldest > 120:
            # A client sitting on the control channel is mid-pairing: it is showing a PIN
            # and waiting for it. Restarting Sunshine here destroys that attempt and the
            # client simply mints another PIN, which reads as "the PIN was wrong".
            attached, peers = pairer.client_attached()
            if attached or pairer.streaming():
                setattr(self, seen_key, {key: now for key in ids})
                return
            result = pairer.clear_sessions()
            setattr(self, seen_key, {})
            self._pair_state = dict(result, event="pairing.expired", at=int(now),
                                    slot=slot if slot is not None else 0)
            self._audit_pairing(self._pair_state)

    def _adopt_trusted_clients(self, pairer, auto: bool) -> None:
        """Register a client certificate outright when it arrives over a link we own.

        This needs no Sunshine password and no PIN: possession of the cable or the
        hotspot is the credential.
        """
        if not auto or pairer.streaming():
            return
        # A restart to load a new certificate would kill the very pairing session the
        # client is waiting on, and Moonlight answers that with an immediate unpair.
        if pairer.pairings():
            return
        certificates = pairer.new_certificates()
        if not certificates:
            return
        # sunshine.log holds every certificate ever seen, with no peer attached. With
        # more than one unknown certificate we cannot tell which belongs to the
        # trusted peer, so adopt nothing rather than trust a stranger's.
        if len(certificates) != 1:
            self._audit_pairing({"event": "pairing.adopt_refused", "at": int(time.time()),
                                 "reason": f"{len(certificates)} unknown certificates"})
            return
        peers = pairer.peers()
        labels = {peer: self.trusted_link(peer) for peer in peers} if peers else {}
        if len(peers) != 1 or not all(labels.values()):
            return
        link = next(iter(labels.values()))
        result = pairer.adopt(certificates, f"Auto-paired on {link}")
        result.update({"at": int(time.time()), "link": link, "event": "pairing.adopt"})
        self._pair_state = result
        self._audit_pairing(result)

    def _audit_pairing(self, row: dict) -> None:
        try:
            with open(self.audit_path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps({"event": "pairing.auto", **row,
                                         "actor": "system"}) + "\n")
        except OSError:
            pass

    def pairing_state(self) -> dict:
        """Pairing status. Never blocks the caller on Sunshine's web server.

        The window's first paint builds this section on the UI thread. When Sunshine's
        web server wedged (accept queue full, every request hung for the full timeout),
        the window never appeared at all. The fetch now runs on a worker; the caller
        waits a moment for a fast answer and otherwise gets the last known list.
        """
        pairer = self.pairing()
        now = time.time()
        if now - self._pending_cache[0] > 3:
            self._refresh_pending(pairer, now)
        return {
            "auto": bool(self._settings.get("auto_pair", True)),
            "has_credentials": pairer.has_credentials(),
            "last": self._pair_state,
            "pending": self._pending_cache[1],
            "slots": self._slot_pairing_rows(),
        }

    def _refresh_pending(self, pairer, now: float, wait: float = 0.3) -> None:
        worker = getattr(self, "_pending_worker", None)
        if worker is None or not worker.is_alive():
            def fetch() -> None:
                rows = []
                if pairer.has_credentials():
                    for row in pairer.pairings():
                        address = row.get("address", "")
                        rows.append({"name": row.get("name", ""), "address": address,
                                     "id": row.get("id", ""), "link": self.trusted_link(address)})
                self._pending_cache = (time.time(), rows)

            worker = threading.Thread(target=fetch, name="pairing-fetch", daemon=True)
            self._pending_worker = worker
            worker.start()
        worker.join(wait)

    def _pairing_auto(self, payload: dict) -> dict:
        self._settings["auto_pair"] = bool(payload.get("enabled"))
        self._save_settings()
        return self.pairing_state()

    def _pairing_credentials(self, payload: dict) -> dict:
        username = str(payload.get("username") or "admin").strip() or "admin"
        password = str(payload.get("password") or "")
        if not password:
            raise ServiceError("a Sunshine web password is required")
        self.pairing().set_credentials(username, password)
        # Prove it now rather than discovering it at the moment a client asks.
        probe = self.pairing().check_credentials()
        state = self.pairing_state()
        state["probe"] = probe
        return state

    # -- extra Sunshine instances (multi-client; inert until one is added) ----------------
    def instance_manager(self):
        mgr = getattr(self, "_instances", None)
        if mgr is None:
            from app.core.instances import InstanceManager
            from app.core.sunshine_events import SunshineEvents

            def factory(path):
                ev = SunshineEvents(path=path, mode="auto")
                ev.start()
                return ev

            mgr = self._instances = InstanceManager(
                max_instances=self._settings.get("instances_max"), events_factory=factory)
        return mgr

    def _instances_snapshot(self) -> list:
        return self.instance_manager().list()

    def _instances_call(self, fn):
        from app.core.instances import InstanceError
        try:
            return fn(self.instance_manager())
        except InstanceError as error:
            raise ServiceError(str(error))

    def _instances_list(self, payload: dict) -> dict:
        return {"instances": self._instances_call(lambda m: m.list()),
                "max": self.instance_manager().max_instances}

    def _instances_add(self, payload: dict) -> dict:
        slot = payload.get("slot")
        row = self._instances_call(lambda m: m.add(
            slot=int(slot) if slot not in (None, "") else None,
            position=str(payload.get("position") or "right"),
            copy_pairing=bool(payload.get("copy_pairing", False)),
            start=bool(payload.get("start", True))))
        self._notify("instances.add", slot=row["slot"])
        return row

    def _instances_remove(self, payload: dict) -> dict:
        if payload.get("slot") in (None, ""):
            raise ServiceError("slot required")
        res = self._instances_call(lambda m: m.remove(int(payload["slot"]),
                                                      purge=bool(payload.get("purge", False))))
        self._notify("instances.remove", slot=res["slot"])
        return res

    def _instances_layout_set(self, payload: dict) -> dict:
        raw = payload.get("positions")
        if not isinstance(raw, dict) or not raw:
            raise ServiceError("positions {slot: right|left|above} required")
        try:
            positions = {int(k): str(v) for k, v in raw.items()}
        except (TypeError, ValueError):
            raise ServiceError("positions keys must be slot numbers")
        return self._instances_call(lambda m: m.set_layout(positions, apply=bool(payload.get("apply", True))))

    # -- real display geometry (read-only) ------------------------------------------
    def display_probe(self):
        probe = getattr(self, "_display_probe", None)
        if probe is None:
            from app.core.displays import DisplayProbe

            probe = self._display_probe = DisplayProbe()
        return probe

    def displays_state(self) -> dict:
        """What KWin has configured, with who is using each output.

        Read-only and cached (2 s). The dashboard draws the laptop panel and every
        virtual output at their real logical geometry, so this must come from the
        compositor and not from Sunbeam's intent.
        """
        from app.core import displays

        payload = self.display_probe().read()
        instances = []
        try:
            instances = self._instances_snapshot()
        except Exception:
            instances = []
        return displays.annotate_usage(payload, instances=instances,
                                       stream=self.stream_state())

    def _displays_layout_set(self, payload: dict) -> dict:
        raw = payload.get("positions")
        if not isinstance(raw, dict) or not raw:
            raise ServiceError("positions {output: right|left|above} required")
        positions = {str(key): str(value) for key, value in raw.items()}
        from app.core import displays

        result = displays.apply_layout(self.displays_state(), positions,
                                       apply=bool(payload.get("apply", True)),
                                       verify=lambda: displays.annotate_usage(
                                           self.display_probe().read(force=True),
                                           instances=[],
                                           stream=self.stream_state()))
        self.display_probe().invalidate()
        if result.get("applied"):
            self._notify("displays.layout", applied=True)
        return result

    def _pairing_clear(self, payload: dict) -> dict:
        result = self.pairing().clear_sessions()
        self._pending_cache = (0.0, [])
        self._pair_state = dict(result, event="pairing.clear", at=int(time.time()))
        return result

    def _pairing_pin(self, payload: dict) -> dict:
        pin = str(payload.get("pin") or "").strip()
        slot = payload.get("slot")
        pairer = self.pairing()
        if slot not in (None, ""):
            try:
                slot = int(slot)
            except (TypeError, ValueError):
                raise ServiceError("slot must be a number")
            if str(slot) not in self.instance_manager()._load()["slots"]:
                raise ServiceError(f"slot {slot} does not exist")
            pairer = self.slot_pairing(slot)
            # Approve with no digits uses the PIN Sunshine itself printed, when it did.
            pin = pin or pairer.last_pin
            if not pin:
                raise ServiceError("type the 4 digits the device is showing")
        if not pin.isdigit():
            raise ServiceError("PIN must be digits")
        result = pairer.submit(pin, str(payload.get("name") or ""))
        if slot not in (None, ""):
            result["slot"] = slot
            pairer.last_pin = ""
            self.__dict__.setdefault("_slot_pending", {}).pop(slot, None)
        # The PIN itself is not kept: it is a one-shot credential, and _pair_state is
        # served to every authenticated client in /api/state.
        self._pair_state = dict(result, at=int(time.time()))
        return result

    def _restore_leftover_profile(self) -> None:
        """Recover from a crash or force-quit before anything else runs.

        The leftover virtual output goes first: it is what breaks the layout, and
        restoring the profile around a screen that should not exist would just re-apply
        the damage.
        """
        try:
            self._remove_leftover_vdisplay()
        except Exception:
            pass
        profile = self.touch_profile()
        reconcile = getattr(profile, "reconcile", None)
        if reconcile is None:
            # touch_profile.reconcile() was lost in a refactor. Saying so beats a silent
            # `except: pass` that made the recovery look like it ran for weeks.
            self._audit("service", "touch.reconcile_missing", {})
            return
        try:
            reconcile()
        except Exception as exc:
            self._audit("service", "touch.reconcile_failed", {"error": str(exc)})

    def _load_settings(self) -> dict:
        defaults = {
            "touch_profile": False, 
            "auto_pair": True, 
            "touch_keyboard": False,
            "uplinks": UplinkSettings().to_dict(),
            "uplink_apply_enabled": False,
        }
        try:
            with open(self.settings_path, "r", encoding="utf-8") as handle:
                stored = json.load(handle)
            if isinstance(stored, dict):
                # Preserve new keys and old keys that exist in defaults
                for k in defaults:
                    if k in stored:
                        if k == "uplinks" and isinstance(stored[k], dict):
                            # Migrate uplinks settings
                            defaults[k] = UplinkSettings.from_dict(stored[k]).to_dict()
                        else:
                            defaults[k] = stored[k]
                # Also preserve other keys not in defaults (for forward compatibility)
                for k, v in stored.items():
                    if k not in defaults:
                        defaults[k] = v
        except (OSError, ValueError):
            pass
        # Ensure uplinks is always properly formatted
        if "uplinks" in defaults and not isinstance(defaults["uplinks"], dict):
            defaults["uplinks"] = UplinkSettings().to_dict()
        self._uplink_selector.settings = UplinkSettings.from_dict(defaults.get("uplinks", {}))
        return defaults

    def _save_settings(self) -> None:
        try:
            os.makedirs(os.path.dirname(self.settings_path), exist_ok=True)
            with open(self.settings_path, "w", encoding="utf-8") as handle:
                json.dump(self._settings, handle, indent=2)
        except OSError:
            pass

    def touch_profile(self):
        if self._touch is None:
            from app.core.touch_profile import TouchProfile

            self._touch = TouchProfile()
        return self._touch

    def touch_state(self) -> dict:
        """What the page shows about the touch profile, and why it is or is not on."""
        wanted = bool(self._settings.get("touch_profile"))
        state = {"enabled": wanted, "mode_ok": self._ipad_only_live(),
                 "active": False, "supported": False, "note": "", "changes": []}
        try:
            profile = self.touch_profile()
            state.update(profile.status())
            state["enabled"] = wanted
            state["input"] = self.streamed_input_devices()
        except Exception as error:
            state["note"] = f"Profile unavailable: {error}"
            return state
        if not wanted:
            state["note"] = "Off. Your KDE configuration is never touched."
        elif not state["mode_ok"]:
            state["note"] = "Waiting for iPad-only mode. Desktop settings are untouched."
        elif state["active"]:
            state["note"] = "Touch profile active across the whole desktop."
        else:
            state["note"] = "Ready; applying on the next check."
        return state

    def _start_events(self):
        """Optional reader for the Sunshine fork's event socket.

        `sunshine_events` = auto|off. Sunbeam never writes `sunbeam_events_socket` into
        sunshine.conf itself; in auto mode the reader only connects once that socket file
        exists, so stock Sunshine is simply never contacted.
        """
        from app.core.sunshine_events import SunshineEvents

        try:
            mode = str(self._settings.get("sunshine_events", "auto") or "auto").lower()
            path = str(self._settings.get("sunshine_events_socket", "") or "")
            events = SunshineEvents(path=path, mode=mode)
            events.add_callback(lambda _event: setattr(self, "_live_cache", (0.0, None)))
            events.add_callback(self._on_session_launch)
            events.add_callback(self._history_event)
            events.start()
            return events
        except Exception:
            return None

    def _start_usb_watch(self):
        from app.core.autostart_usb import LinkWatcher
        self._usb_watch = LinkWatcher(
            lambda event: self.execute("stream.start", {}, "usb"),
            ready=lambda: bool(getattr(self.controller, "sunshine_status", "")) == "running"
            and not self.stream_running())
        self._usb_watch.start()

    def _history_event(self, event) -> None:
        """Fold session events into the local history store."""
        try:
            record = self._history_tracker.feed(event)
        except Exception:
            return
        if record is not None:
            self._history.append(record)
            self._live_cache = (0.0, None)

    def _config_export(self, payload):
        from app.core.config_bundle import export_bundle
        result = export_bundle(str(payload["path"]), app_version=VERSION)
        return {"path": result.get("path", payload["path"]),
                "sections": sorted(result.get("sections", {}).keys())}

    def _config_import(self, payload):
        from app.core.config_bundle import import_bundle, preview_bundle
        path = str(payload["path"])
        if payload.get("preview"):
            return preview_bundle(path)
        return import_bundle(path, dry_run=bool(payload.get("dry_run")))

    def _history_list(self, payload):
        limit = int(payload.get("limit", 50) or 50)
        return self._history.load(limit=max(1, min(limit, 500)))

    def _power_preset(self, payload):
        return power_presets.choose_preset(power_presets.read_power_state()).to_dict()

    def _audio_section(self):
        from app.core import rnnoise_filter as rn
        path = rn.default_config_path()
        return {"path": str(path), "installed": os.path.exists(path),
                "plugin_default": rn.DEFAULT_PLUGIN}

    def _audio_rnnoise(self, payload):
        from app.core import rnnoise_filter as rn
        if payload.get("uninstall"):
            return {"removed": rn.uninstall()}
        settings = rn.RnnoiseSettings(
            source_node=str(payload.get("source", "")),
            channels=int(payload.get("channels", 1) or 1),
            plugin=str(payload.get("plugin") or rn.DEFAULT_PLUGIN))
        return rn.install(settings, dry_run=bool(payload.get("dry_run")),
                          exists=os.path.exists)

    def _on_session_launch(self, event) -> None:
        """Learn the client's requested mode into its device profile."""
        if not isinstance(event, dict) or event.get("type") != "session.launch":
            return
        try:
            from app.core.device_profiles import DeviceProfiles, handle_launch
            if getattr(self, "_device_profiles", None) is None:
                self._device_profiles = DeviceProfiles()
            handle_launch(event, self._device_profiles)
        except Exception:
            pass

    def _diagnosis_section(self, state: dict) -> dict:
        from app.core.diagnosis import diagnose, summarize
        findings = diagnose(self._telemetry_rows(), state)
        return {"findings": findings, "counts": summarize(findings)}

    def stream_state(self) -> dict:
        """Where the session truth comes from: the event socket, else inference."""
        events = getattr(self, "_events", None)
        if events is not None and events.connected:
            snap = events.snapshot()
            return {"source": "events", "active": snap["active"],
                    "session": snap["session"], "last_event_at": snap["last_event_at"]}
        return {"source": "inferred", "active": self.stream_running(),
                "session": None, "last_event_at": 0.0}

    def stream_running(self) -> Optional[bool]:
        """Is anything capturing the desktop right now?

        Tri-state on purpose. `self.sunshine` is not always a status source: the app
        hands this service a `SunshineSettings`, which has no `status()` at all, and the
        controller's `stream_live` flag is set by the UI and survives a crashed service.
        Trusting either one reports a live stream that no longer exists.

        Returns None when no source can answer. Callers that destroy something must
        treat None as "do not act" - an unknown state is not permission.
        """
        events = getattr(self, "_events", None)
        if events is not None and events.connected:
            return events.session() is not None
        # First ask the sockets: an established connection to a Moonlight port is proof of
        # a session, and its absence is proof of none. `status().running` only means the
        # daemon is up, which is always, so the leftover-output cleaner never fired and a
        # phantom monitor outlived every stream and every reboot.
        try:
            from app.core import sunshine as sunshine_module

            peer = sunshine_module.active_stream_peer()
        except Exception:
            peer = None
        if peer is not None:
            return bool(peer)

        candidates = [self.sunshine]
        try:
            from app.core.sunshine import SunshineManager

            candidates.append(SunshineManager())
        except Exception:
            pass
        for source in candidates:
            if source is None or not hasattr(source, "status"):
                continue
            try:
                return bool(getattr(source.status(), "running", False))
            except Exception:
                continue
        return None

    def sunshine_live(self) -> bool:
        """Is Sunshine actually running?

        The controller's `stream_live` flag is set by the UI and survives a crashed
        service, which left the page claiming a live stream while Sunshine was dead and
        unreachable. Ask the system first; consult the flag only when nothing can
        answer. Cache briefly, this is polled.
        """
        now = time.time()
        cached_at, cached = self._live_cache
        if cached is not None and now - cached_at < 3:
            return cached
        live = self.stream_running()
        if live is None:
            live = bool(getattr(self.controller, "stream_live", False))
        self._live_cache = (now, live)
        return live

    def streamed_input_devices(self) -> dict:
        """Which virtual input devices Sunshine has created right now.

        The touch device only exists once the client actually sends touch packets, so
        this doubles as proof of what the iPad is transmitting: a touchscreen here means
        real multitouch arrived; only a pointer means the client sent mouse movement.
        """
        found = {"touch": [], "pen": [], "pointer": [], "keyboard": []}
        try:
            with open("/proc/bus/input/devices", "r", encoding="utf-8") as handle:
                blocks = handle.read().split("\n\n")
        except OSError:
            return found
        for block in blocks:
            name = ""
            for line in block.splitlines():
                if line.startswith("N: Name="):
                    name = line.split("=", 1)[1].strip('"')
            if "libvirtualhid" not in name:
                continue
            lowered = name.lower()
            if "touch" in lowered:
                found["touch"].append(name)
            elif "pen" in lowered:
                found["pen"].append(name)
            elif "mouse" in lowered or "pointer" in lowered:
                found["pointer"].append(name)
            elif "keyboard" in lowered:
                found["keyboard"].append(name)
        return found

    def _ipad_only_live(self) -> bool:
        """True only when the iPad is the sole display and the panel is really off."""
        controller = self.controller
        if getattr(controller, "display_mode", "") != "only":
            return False
        if not getattr(controller, "stream_live", False):
            return False
        # `stream_live` is a flag the controller sets; it can outlive the actual session.
        # The streamed output is the physical evidence, so require it to exist.
        try:
            if not self.touch_profile().streamed_output():
                return False
        except Exception:
            pass
        try:
            from app.core import connectors

            # The panel is genuinely off only when its connector is detached from the bus
            # — an "enabled" connector with the backlight killed still holds the layout.
            internal = [row for row in connectors.scan_connectors() if row.is_internal]
        except Exception:
            return True
        return bool(internal) and all(not row.connected for row in internal)

    def sync_touch_profile(self) -> dict:
        """Apply or restore the touch profile to match the current mode.

        Apply only after iPad-only is confirmed working, restore the moment it is not.
        A short grace window covers Moonlight reconnecting: the panel stays off while the
        client is still coming back, and is restored if it does not.
        """
        state = self.touch_state()
        if not state["supported"]:
            return state
        wanted = state["enabled"] and state["mode_ok"]
        profile = self.touch_profile()
        if wanted and not profile.active:
            profile.apply()
        elif wanted and profile.active and not profile.verify():
            # Still supposed to be on, but something moved it: a reconnect re-created the
            # streamed output at scale 1, or a theme was changed by hand.
            profile.reassert()
        elif not wanted and profile.active:
            if self._settings.get("touch_profile") and self._stream_gap():
                state["note"] = "Gap detected; waiting for the iPad to reconnect."
                return self.touch_state()
            profile.restore()
        return self.touch_state()

    def _stream_gap(self) -> bool:
        """True while inside the reconnect grace window."""
        import time as _time

        if not getattr(self.controller, "stream_live", False):
            if not self._touch_gap_since:
                self._touch_gap_since = _time.time()
            return (_time.time() - self._touch_gap_since) < 20
        self._touch_gap_since = 0.0
        self._live_cache: tuple = (0.0, None)
        self._pending_cache: tuple = (0.0, [])
        return False

    def _touch_toggle(self, payload: dict) -> dict:
        wanted = bool(payload.get("enabled"))
        self._settings["touch_profile"] = wanted
        self._save_settings()
        if not wanted and self.touch_profile().active:
            self.touch_profile().restore()
        return self.sync_touch_profile()

    def _touch_restore(self, payload: dict) -> dict:
        self._settings["touch_profile"] = False
        self._save_settings()
        profile = self.touch_profile()
        if profile.active:
            profile.restore()
        return self.touch_state()

    def _touch_keyboard(self, payload: dict) -> dict:
        """Show the on-screen keyboard on demand."""
        import subprocess as _sp

        for binary in ("plasma-keyboard", "maliit-keyboard", "onboard", "squeekboard"):
            try:
                _sp.Popen([binary], stdout=_sp.DEVNULL, stderr=_sp.DEVNULL,
                          start_new_session=True)
                return {"started": binary}
            except OSError:
                continue
        raise ServiceError("no virtual keyboard binary is installed")

    def apple_device(self):
        if self._apple_device is None:
            from app.core.apple import AppleDevice

            self._apple_device = AppleDevice()
            self._apple_device.start_watch()
        return self._apple_device

    def apple_state(self) -> dict:
        try:
            return self.apple_device().snapshot()
        except Exception as error:  # never take the status page down with the phone
            return {"present": None, "reason": f"iPad data unavailable: {error}"}

    def apple_log(self, lines: int = 120, process: str = "") -> dict:
        try:
            return self.apple_device().syslog(lines=lines, process=process)
        except Exception as error:
            return {"lines": [], "total": 0, "error": str(error)[:160]}

    def _apple_refresh(self, payload: dict) -> dict:
        return self.apple_device().snapshot(force=True)

    def _telemetry_rows(self) -> List[dict]:
        """Controller rows plus what is actually known about the link to the tablet."""
        rows = list(getattr(self.controller, "telemetryRows", []) or [])
        target = getattr(self.controller, "telemetry_target", "both")
        if target not in ("ipad", "both"):
            return rows
        if target == "ipad":
            # Wi-Fi signal means nothing while the tablet rides the cable; a row that
            # can only say "unavailable" is noise dressed as data.
            rows = [row for row in rows
                    if not (str(row.get("value", "")).lower() == "unavailable"
                            and "signal" in str(row.get("label", "")).lower())]

        try:
            network = self.network_state()
            summary = network.get("summary") or {}
            iface = ""
            for link in network.get("links", []):
                if link.get("interface") and link["interface"] in (summary.get("path") or ""):
                    iface = link["interface"]
                    break
            rates = next((row for row in self.connections()
                          if row.get("interface") == iface), {})
            rows.append({"label": "Path to client", "value": summary.get("path") or "—",
                         "unit": "", "health": "ok", "reason": ""})
            rows.append({"label": "Internet source", "value": summary.get("internet") or "—",
                         "unit": "", "health": "ok", "reason": ""})
            for label, key in (("Download", "rx_bps"), ("Upload", "tx_bps")):
                value = rates.get(key)
                rows.append({
                    "label": f"Link {label.lower()}",
                    "value": round(value / 1000) if isinstance(value, (int, float)) else None,
                    "unit": "kbps",
                    "health": "ok" if isinstance(value, (int, float)) else "unavailable",
                    "reason": "" if isinstance(value, (int, float)) else "no traffic measured yet",
                })
            if summary.get("band") and summary.get("band") != "Wired":
                rows.append({"label": "Wi-Fi band", "value": summary.get("band"),
                             "unit": "", "health": "ok", "reason": ""})
                rows.append({"label": "Wi-Fi channel", "value": summary.get("channel"),
                             "unit": "", "health": "ok", "reason": ""})
                rows.append({"label": "Wi-Fi width", "value": summary.get("width"),
                             "unit": "", "health": "ok", "reason": ""})
        except Exception as error:
            rows.append({"label": "Link telemetry", "value": None, "unit": "",
                         "health": "unavailable", "reason": str(error)[:120]})
        return rows

    def mdns_name(self) -> str:
        """The name other devices can type instead of an address.

        Configurable because publishing a name is the system's job, not the app's:
        whatever avahi or systemd-resolved answers to is the only honest answer.
        """
        import socket

        override = os.environ.get("SUNBEAM_MDNS", "").strip()
        if override:
            return override
        host = socket.gethostname().split(".")[0]
        return f"{host}.local" if host else ""

    def _display_state(self) -> dict:
        """Everything the Display page needs, including where the size came from.

        The size is either pinned by the user (a preset) or follows whatever the
        client reports. Saying which one is in force is the difference between an
        answer and an empty box.
        """
        c = self.controller
        targets = list(getattr(c, "display_targets", []) or [])
        presets: list = []
        size = getattr(c, "resolution", "") or ""
        current = ""
        manual = False
        note = ""
        live = ""
        try:
            from app.core.vdisplay import VDisplay

            display = VDisplay()
            live = display.live()
            presets = display.catalogue()
            conf = display.read_conf()
            manual = conf.get("manual", "0") == "1"
            configured = display.current_size()
            current = "client" if not manual else next(
                (row["name"] for row in presets if row["size"] == configured), "")
            if not size:
                size = configured
        except Exception as exc:  # no tooling on this machine: say so, do not guess
            note = f"Virtual display unavailable: {exc}"

        if not targets and not note:
            note = ("The laptop panel is off in Only mode, so there is no other output "
                    "to pick." if getattr(c, "display_mode", "") == "only" else
                    "No other output is connected.")

        return {
            "mode": getattr(c, "display_mode", "idle"),
            "saved_mode": self._saved_display_mode(),
            "live": live,
            "target": getattr(c, "display_target", ""),
            "targets": targets,
            "resolution": size,
            "resolutions": presets,
            "presets": presets,
            "current": current,
            "manual": manual,
            "note": note,
        }

    def _uplink_snapshot(self) -> dict:
        """Cached uplink status; queries network interfaces."""
        cached_at, cached = self._uplink_cache
        if cached and time.time() - cached_at < 2.0:
            return cached
        try:
            status = self._uplink_selector.status()
            settings = self._uplink_selector.settings
            snapshot = {
                "active": status.get("active_uplink", ""),
                "reason": status.get("reason", ""),
                "interfaces": status.get("interfaces", {}),
                "latency": status.get("latency"),
                "priority_order": settings.priority_order,
                "connections": settings.to_dict().get("connections", {}),
                "passthrough_enabled": settings.passthrough_enabled,
                "forced_uplink": settings.forced_uplink,
                "allow_fallback": settings.allow_fallback,
            }
            self._prune_stale_connections(snapshot, settings)
        except Exception:
            snapshot = {
                "active": "",
                "reason": "uplink detection unavailable",
                "interfaces": {},
                "latency": None,
                "priority_order": [],
                "connections": {},
                "passthrough_enabled": False,
                "forced_uplink": None,
                "allow_fallback": True,
            }
        self._uplink_cache = (time.time(), snapshot)
        return snapshot

    def _client_link_payload(self) -> dict:
        """Collect client links, attaching a detached USB client and notifying changes.

        Attaching is attempted through NetworkManager by device, never by interface name,
        so a port change or a rename cannot break it.
        """
        links = [
            link for link in self.client_links()
            if link.get("interface") and link.get("kind") in ("wifi", "usb", "ethernet")
        ]
        collected = client_link.collect([(l["interface"], l["kind"]) for l in links])

        for link in links:
            if link["kind"] == "usb" and not link.get("address"):
                self._attach_usb(link["interface"])

        self._notify_link_changes(collected)
        return client_link.as_payload(collected)

    def _attach_usb(self, interface: str) -> None:
        """Ask NetworkManager to bring one cable up, at most once a minute.

        This used to fire on every watcher tick for every addressless USB interface. On a
        multi-function device that meant hammering activation for the private channel, which
        cannot carry an address, four times a second forever.
        """
        now = time.time()
        if now - getattr(self, "_usb_attach_at", {}).get(interface, 0.0) < 60:
            return
        if not hasattr(self, "_usb_attach_at"):
            self._usb_attach_at = {}
        self._usb_attach_at[interface] = now
        try:
            subprocess.run(["nmcli", "device", "connect", interface],
                           capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.SubprocessError):
            pass

    def _notify_link_changes(self, collected) -> None:
        """Notify only on transitions, so a steady state stays silent."""
        previous = getattr(self, "_link_notify_state", {})
        current = {}
        for item in collected:
            key = f"{item.interface}:{item.link_type}:{item.client or '-'}"
            current[key] = item
            if key not in previous:
                self._note_delivery(
                    notify.EVENT_LINK_UP,
                    notify.link_up(item.interface, item.link_type.title(), item.detail),
                )
                if item.measured_rx_mbps is None and item.link_type != "wifi":
                    pass
        for key, item in previous.items():
            if key not in current:
                self._note_delivery(notify.EVENT_LINK_DOWN, notify.link_down(item.interface))
        self._link_notify_state = current

    def _note_delivery(self, event: str, result) -> None:
        """Record a notification the desktop swallowed instead of counting it as sent."""
        if result.delivered:
            return
        self._audit("service", "notify.suppressed", {
            "event": event,
            "accepted": result.accepted,
            "reason": result.reason,
        })

    def _theme_section(self) -> dict:
        return {
            "active": self.theme.resolve().to_map(),
            "available": self.theme.available(),
            "selection": self.theme.selection,
        }

    def _sunshine_section(self) -> dict:
        return {
            "rows": self.sunshine.snapshot(),
            "config_path": self.sunshine.config_path,
            "pin": self.sunshine.pairing_pin() or "",
            "clients": self.sunshine.paired_clients(),
            "restart_pending": self._restart_pending,
        }

    def _speed_section(self) -> dict:
        return {
            "last": self._last_speed,
            "summary": (speedtest.summarise(self._speed_samples)
                        if speedtest and self._speed_samples else {}),
            "advice": self._speed_advice(),
        }

    def _section(self, key: str, producer, fallback):
        """Build one card of the state, and keep its failure to itself.

        A missing attribute in the speed advice used to raise out of `state()`, which
        took the whole feed down: 3,143 identical tracebacks, 100 HTTP 500s and 34 dead
        broadcast tasks, all from one property. Each section now fails alone, is counted,
        and is reported at most once every five minutes rather than once per request.
        """
        try:
            return producer()
        except Exception as error:  # noqa: BLE001 - a card must not kill the page
            signature = f"{key}: {type(error).__name__}: {error}"
            now = time.monotonic()
            record = self._section_errors.get(signature)
            if record is None:
                self._section_errors[signature] = {"last": now, "count": 1}
                logging.getLogger(__name__).exception("state section %r failed", key)
            else:
                record["count"] += 1
                if now - record["last"] >= self._section_log_interval:
                    logging.getLogger(__name__).warning(
                        "state section %r failed %d times since last report: %s",
                        key, record["count"], signature,
                    )
                    record["last"] = now
                    record["count"] = 0
            return fallback() if callable(fallback) else fallback

    def state(self) -> dict:
        c = self.controller
        snapshot = {
            "app": {
                "name": "Sunbeam",
                "version": VERSION,
                "host": getattr(c, "host_address", ""),
                "mdns": self.mdns_name(),
                "revision": self._revision,
                "build": client_build(),
            },
            "status": {
                "sunshine": getattr(c, "sunshine_status", "unknown"),
                "stream_live": self._section("stream_live", self.sunshine_live, False),
                "display_mode": getattr(c, "display_mode", "idle"),
                "resolution": getattr(c, "resolution", ""),
                "error": getattr(c, "last_error", ""),
                "warnings": list(getattr(c, "warnings", []) or []),
                "connections": self.connections(),
            },
            "stream": self._section("stream", self.stream_state,
                                    {"source": "inferred", "active": None, "session": None,
                                     "last_event_at": 0.0}),
            "display": self._section("display", self._display_state, {}),
            "displays": self._section("displays", self.displays_state,
                                      {"available": False, "reason": "display state unavailable",
                                       "outputs": [], "panel": "", "panel_enabled": False}),
            "usb": self._section("usb", usb_collector.as_payload, {}),
            "client_links": self._section("client_links", self._client_link_payload, {}),
            "sessions": self._section("sessions", self.client_sessions, []),
            "sunshine": self._section("sunshine", self._sunshine_section, {
                "rows": [], "config_path": "", "pin": "", "clients": [],
                "restart_pending": self._restart_pending,
            }),
            "theme": self._section("theme", self._theme_section, {"active": {}, "available": [], "selection": ""}),
            "apple": self._section("apple", self.apple_state, {}),
            "touch": self._section("touch", self.touch_state, {}),
            "pairing": self._section("pairing", self.pairing_state, {}),
            "instances": self._section("instances", self._instances_snapshot, []),
            "power": self._section("power", lambda: power_presets.choose_preset(
                power_presets.read_power_state()).to_dict(), {}),
            "history": self._section("history", lambda: self._history.summary(), {}),
            "audio": self._section("audio", self._audio_section, {}),
            "telemetry": {
                "rows": self._section("telemetry", self._telemetry_rows, []),
                "target": getattr(c, "telemetry_target", "laptop"),
            },
            "hotspot": getattr(c, "hotspotView", {}) or {},
            "profiles": {
                "current": getattr(c, "current_profile_id", ""),
                "names": getattr(c, "profileDisplayNames", {}) or {},
                "toggles": getattr(c, "profileToggles", {}) or {},
            },
            "gestures": list(getattr(c, "gestureBindings", []) or []),
            "network": self._section("network", self.network_state, {}),
            "hotspot_status": self._section("hotspot_status", self.hotspot_snapshot, {}),
            "shared_hotspot": self._section("shared_hotspot", lambda: self.shared.status().to_dict(), {}),
            "connections": self._section("connections", self.connections, {}),
            "automation": self._section("automation", lambda: [r.to_dict() for r in self.automation.load()], []),
            "speed": self._section("speed", self._speed_section, {}),
            "uplinks": self._section("uplinks", self._uplink_snapshot, {}),
        }
        snapshot["diagnosis"] = self._section(
            "diagnosis", lambda: self._diagnosis_section(snapshot), {"findings": [], "counts": {}})
        return snapshot

    def _prune_stale_connections(self, snapshot: dict, settings) -> None:
        """Forget toggles for interfaces that no longer exist.

        `connections` is keyed by interface name and persisted, so every cable, hub and
        port the iPad has ever used left an entry behind. Nothing removed them, and the
        Connections list grew without bound - five hundred ways to describe one cable.

        Only prune when the live list is populated: an interface can be absent because
        the machine just booted, and wiping settings in that window would be worse than
        a long list.
        """
        live = set((snapshot.get("interfaces") or {}).keys())
        if not live or not settings.connections:
            return
        stale = [name for name in list(settings.connections) if name not in live]
        if not stale:
            return
        for name in stale:
            settings.connections.pop(name, None)
        if settings.forced_uplink and settings.forced_uplink not in live:
            settings.forced_uplink = None
        been_pruned = snapshot.get("connections") or {}
        snapshot["connections"] = {name: flags for name, flags in been_pruned.items()
                                   if name in live}
        snapshot["forced_uplink"] = settings.forced_uplink
        self._settings["uplinks"] = settings.to_dict()
        self._save_settings()

    def _speed_advice(self) -> dict:
        """What the measured link says Sunshine could be asked for.

        Bulk throughput is an upper bound, so the slower direction wins; the display
        size decides how much of it the picture can actually use.
        """
        if not speedtest or not self._speed_samples:
            return {}
        if getattr(self, "sunshine", None) is None:
            return {}
        summary = speedtest.summarise(self._speed_samples)
        average = summary.get("average") or {}
        measured = min(average.get("down_mbps", 0.0) or 0.0,
                       average.get("up_mbps", 0.0) or 0.0)
        if measured <= 0:
            return {}
        resolution = str(self._display_state().get("resolution") or "")
        try:
            width, height = (int(part) for part in resolution.lower().split("x"))
        except (ValueError, TypeError):
            width, height = 1920, 1080
        # The service is given whatever the caller had - a SunshineManager in some
        # entry points, a SunshineSettings in others. The calculation depends on
        # neither, so it is called as a function instead of a method on the object.
        bitrate_kbps, out_resolution, fps = sunshine_recommend(
            width, height, phy_rate_mbps=measured)
        return {
            "bitrate_kbps": bitrate_kbps,
            "resolution": out_resolution,
            "fps": fps,
            "measured_mbps": round(measured, 2),
            "cap_mbps": 500,
        }

    # -- network snapshot ----------------------------------------------------

    @staticmethod
    def _read_text(path: str) -> str:
        try:
            with open(path, "r", encoding="utf-8") as handle:
                return handle.read().strip()
        except OSError:
            return ""

    @staticmethod
    def _interfaces() -> List[str]:
        try:
            names = os.listdir("/sys/class/net")
        except OSError:
            return []
        skip = ("lo", "docker0", "br-", "veth", "virbr", "p2p-")
        # /sys/class/net also exposes files like bonding_masters; only directories are links.
        return [name for name in sorted(names)
                if not name.startswith(skip) and os.path.isdir(os.path.join("/sys/class/net", name))]

    @staticmethod
    def _addresses() -> Dict[str, str]:
        """Interface -> IPv4 address, via iproute2, so a MAC never gets shown as an address."""
        import subprocess

        try:
            out = subprocess.run(["ip", "-4", "-o", "addr", "show"],
                                 capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return {}
        found = {}
        for line in out.splitlines():
            parts = line.split()
            if len(parts) < 4:
                continue
            found[parts[1]] = parts[3].split("/")[0]
        return found

    # -- network -------------------------------------------------------------

    def _load_network_config(self) -> "hotspot_plan.HotspotConfig":
        try:
            with open(self.network_config_path, "r", encoding="utf-8") as handle:
                return hotspot_plan.HotspotConfig.from_dict(json.load(handle))
        except (OSError, ValueError):
            return hotspot_plan.HotspotConfig(ssid="Sunbeam", password=secrets.token_urlsafe(9))

    def _save_network_config(self) -> None:
        try:
            os.makedirs(os.path.dirname(self.network_config_path), exist_ok=True)
            with open(self.network_config_path, "w", encoding="utf-8") as handle:
                json.dump(self._network_config.to_dict(), handle, indent=2)
            os.chmod(self.network_config_path, 0o600)
        except OSError:
            pass

    def network_caps(self) -> dict:
        """Detected hardware capabilities; cached, because it shells out to iw and nmcli."""
        cached_at, cached = self._caps_cache
        if cached and time.time() - cached_at < 15:
            return cached
        try:
            caps = netcaps.detect()
        except Exception as error:  # detection must never take the page down
            caps = {"adapters": [], "wifi": {}, "tools": {},
                    "notes": [f"Hardware detection failed: {error}"]}
        self._caps_cache = (time.time(), caps)
        return caps

    def _default_route_interfaces(self) -> set:
        import subprocess

        try:
            out = subprocess.run(["ip", "route", "show", "default"], capture_output=True,
                                 text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return set()
        names = set()
        for line in out.splitlines():
            parts = line.split()
            if "dev" in parts:
                names.add(parts[parts.index("dev") + 1])
        return names

    def client_links(self) -> List[dict]:
        """Connections annotated with what path selection needs: address, route, reachability."""
        routes = self._default_route_interfaces()
        links = []
        for row in self.connections():
            if row.get("kind") in ("bridge", "loopback"):
                continue
            if not row.get("ip") and row.get("kind") != "usb":
                continue
            links.append({
                "interface": row.get("interface", ""),
                "kind": row.get("kind", ""),
                "name": row.get("name", ""),
                "state": row.get("state", ""),
                "address": row.get("ip", ""),
                "channel": row.get("channel") or 0,
                "band": row.get("band") or "",
                "detail": row.get("detail", ""),
                "device": row.get("device"),
                "generation": row.get("generation", ""),
                "speed_mbps": row.get("speed_mbps"),
                "has_route": row.get("interface") in routes,
                "reachable": row.get("state") != "idle" or bool(row.get("rx_bps") or row.get("tx_bps")),
            })
        return links

    @staticmethod
    def _route_device(address: str) -> str:
        """The interface the kernel would use to reach `address`, or ""."""
        if not address:
            return ""
        try:
            out = subprocess.run(["ip", "route", "get", address], capture_output=True,
                                 text=True, timeout=3).stdout
        except (OSError, subprocess.SubprocessError):
            return ""
        match = re.search(r"\bdev\s+(\S+)", out or "")
        return match.group(1) if match else ""

    def client_sessions(self) -> List[dict]:
        """Every live stream, with the link it actually runs over.

        The address comes from the Sunshine fork's session.start event; the interface is
        what the kernel routes that address through. Nothing here is inferred from which
        device is plugged in, so an unplugged cable cannot keep a session drawn on it.
        """
        found: List[dict] = []

        def add(session: Optional[dict], slot: int) -> None:
            if not session:
                return
            address = str(session.get("address") or "")
            iface = self._route_device(address) if address else ""
            found.append({"client": str(session.get("client") or ""), "address": address,
                          "interface": iface, "slot": slot})

        try:
            add((self.stream_state() or {}).get("session"), 0)
        except Exception:
            pass
        mgr = getattr(self, "_instances", None)
        if mgr is not None:
            for row in self._safe_slot_rows(mgr):
                ev = mgr._events_for(int(row["slot"])) if hasattr(mgr, "_events_for") else None
                snap = ev.snapshot() if ev is not None and hasattr(ev, "snapshot") else {}
                add((snap or {}).get("session"), int(row["slot"]))

        if not found:
            return found
        classify = self.link_classifier()
        for item in found:
            item.update(classify(item["interface"]))
        return found

    def link_classifier(self):
        """A function: interface name -> {"kind", "label"} for how a client is attached.

        Built once per snapshot so the connection list and hotspot status are read once.
        """
        try:
            kinds = {row.get("interface"): row for row in self.connections()}
        except Exception:
            kinds = {}
        try:
            status = self.hotspot.status()
            ap = status.interface if status.active else None
        except Exception:
            ap = None

        def classify(iface: str) -> dict:
            kind = (kinds.get(iface) or {}).get("kind") or ""
            if iface and iface == ap:
                return {"kind": "hotspot", "label": "Hotspot"}
            if kind == "usb":
                return {"kind": "usb", "label": "USB cable"}
            if kind == "wifi":
                return {"kind": "wifi", "label": "Wi-Fi"}
            if kind == "ethernet":
                return {"kind": "lan", "label": "Home network"}
            if iface:
                return {"kind": kind or "other", "label": iface}
            return {"kind": "unknown", "label": "link not reported"}

        return classify

    def describe_peer(self, address: str, classify=None) -> dict:
        """Interface, kind and label for a client address; empty when unknown."""
        if not address or address in ("127.0.0.1", "::1"):
            return {"interface": "", "kind": "local" if address else "", "label":
                    "this machine" if address else ""}
        iface = self._route_device(address)
        result = {"interface": iface}
        result.update((classify or self.link_classifier())(iface))
        return result
        kinds = {row.get("interface"): row for row in self.connections()}
        status = self.hotspot.status()
        ap = status.interface if status.active else None
        for item in found:
            row = kinds.get(item["interface"]) or {}
            kind = row.get("kind") or ""
            if item["interface"] and item["interface"] == ap:
                item["kind"], item["label"] = "hotspot", "Hotspot"
            elif kind == "usb":
                item["kind"], item["label"] = "usb", "USB cable"
            elif kind == "wifi":
                item["kind"], item["label"] = "wifi", "Wi-Fi"
            elif kind == "ethernet":
                item["kind"], item["label"] = "lan", "Home network"
            elif item["interface"]:
                item["kind"], item["label"] = kind or "other", item["interface"]
            else:
                item["kind"], item["label"] = "unknown", "link not reported"
        return found

    @staticmethod
    def _safe_slot_rows(mgr) -> List[dict]:
        try:
            return [{"slot": int(k)} for k in (mgr._load().get("slots") or {})]
        except Exception:
            return []

    # Drivers that only exist for a USB cable between two machines. An Ethernet port
    # carries the home LAN too, so it is not on this list.
    USB_DRIVERS = ("cdc_ncm", "cdc_ether", "cdc_subset", "rndis_host", "ipheth", "usbnet")

    def trusted_link(self, address: str) -> str:
        """Return a label when `address` arrives over a link we own, else "".

        A cable or our own access point is possession: whoever can reach the server
        that way already has the machine in their hands. The home LAN is not — other
        things live there (and the home-LAN Ethernet adapter may itself be a USB
        dongle using cdc_ncm) — so it still has to type the pairing code.

        Trust requires a point-to-point link Sunbeam owns: the peer address and our
        source address both sit in a Sunbeam client subnet, the route is direct (no
        gateway) and the interface carries no default route. Driver alone never
        counts. Anything uncertain returns "".
        """
        if not address or address.startswith(("127.", "::1")):
            return ""
        try:
            peer = ipaddress.IPv4Address(address)
        except ValueError:
            return ""
        subnet = next((n for n in self.CLIENT_SUBNETS if peer in n), None)
        if subnet is None:
            return ""
        try:
            out = subprocess.run(["ip", "route", "get", address], capture_output=True,
                                 text=True, timeout=3).stdout
        except (OSError, subprocess.SubprocessError):
            return ""
        match = re.search(r"\bdev\s+(\S+)", out or "")
        if not match or re.search(r"\bvia\b", out or ""):
            return ""
        device = match.group(1)
        src = re.search(r"\bsrc\s+(\S+)", out or "")
        if src:
            try:
                if ipaddress.IPv4Address(src.group(1)) not in subnet:
                    return ""
            except ValueError:
                return ""
        if device in self._default_route_interfaces():
            return ""
        adapter = next((a for a in self.network_caps().get("adapters", [])
                        if a.get("interface") == device), None)
        if adapter is None:
            return ""
        driver = (adapter.get("driver") or "").lower()
        if adapter.get("kind") == "ethernet" and any(d in driver for d in self.USB_DRIVERS):
            return f"USB ({device})"
        if adapter.get("kind") == "wifi":
            hotspot = (self.network_state().get("hotspot") or {})
            if hotspot.get("running") and hotspot.get("interface") == device:
                return f"hotspot ({device})"
        return ""

    def network_state(self) -> dict:
        caps = self.network_caps()
        links = self.client_links()
        preferred = getattr(self._network_config, "preferred", "auto")
        decision = clientpath.choose(links, previous=self._path_state.get("interface"),
                                     streak=self._path_state.get("streak", 0),
                                     preferred=preferred)
        self._path_state = {"interface": decision.get("interface", ""),
                            "streak": decision.get("streak", 0)}
        chosen = next((l for l in links if l["interface"] == decision.get("interface")), None)
        internet = clientpath.internet_source(links)
        wifi_link = next((l for l in links if l["kind"] == "wifi"), None)

        uplink = {}
        if wifi_link and wifi_link.get("address"):
            info = self.link_for(wifi_link.get("address") or "")
            wifi = (info or {}).get("wifi") or {}
            uplink = {"band": wifi.get("band", ""), "channel": wifi.get("channel", 0),
                      "width": wifi.get("width", 0),
                      "address": wifi_link.get("address", "")}

        config = self._network_config
        wired = internet.get("kind") in ("ethernet", "usb")
        # Intent only: ask for automatic channel selection and let NetworkManager and
        # the driver choose. Planning bands/channels ourselves duplicates the driver.
        plan = {
            "mode": getattr(config, "mode", "off"),
            # 0 still means "let the radio choose", but a pinned choice has to survive
            # to the panel or the card and the radio disagree about what was asked for.
            "channel": int(getattr(config, "channel", 0) or 0),
            "band": getattr(config, "band", ""),
            "width": int(getattr(config, "width", 0) or 0),
            "errors": [],
        }
        plan["warnings"] = []
        _want_w = int(getattr(config, "width", 0) or 0)
        _want_c = int(getattr(config, "channel", 0) or 0)
        if _want_w >= 160 and 36 <= _want_c <= 48:
            # 36-64 is one 160 MHz block and 52-64 are DFS, so an AP cannot simply
            # beacon across it. The driver answers by narrowing, not by refusing.
            plan["warnings"].append(
                f"{_want_w} MHz from channel {_want_c} spans channels {_want_c}-64, and 52-64 are "
                "DFS. The access point will fall back to a narrow width instead of refusing.")
        options = hotspot_plan.options_for_ui(caps.get("wifi", {}), config, uplink, internet_ok=wired)
        status = self.hotspot_snapshot()
        try:
            shared = self.shared.status().to_dict()
        except Exception:
            shared = {}
        shared_active = bool(shared.get("active"))
        running = bool(status.get("active")) or shared_active
        mode_in_use = "shared" if shared_active else ("dedicated" if status.get("active") else "off")

        problems = list(caps.get("notes") or [])
        problems += plan.get("errors") or []
        if status.get("active"):
            if status.get("error"):
                problems.append(status["error"])
        if running and config.mode != mode_in_use:
            problems.append(
                f"Configured for {config.mode}, but {mode_in_use} is what is running. "
                "Switch the mode to apply it.")
        elif not running and config.mode != "off":
            problems.append("Hotspot is configured but not running.")

        # A width the driver will not honour is not a failure the panel can see: the AP
        # comes up happily on a narrower channel. Compare the request with the radio and
        # say it out loud instead of leaving the dropdown showing a lie.
        live = self._hotspot_live(status)
        declined = {}
        if running and live:
            want_w = int(getattr(config, "width", 0) or 0)
            got_w = int(live.get("width") or 0)
            want_c = int(getattr(config, "channel", 0) or 0)
            got_c = int(live.get("channel") or 0)
            if want_w and got_w and want_w != got_w:
                declined["width"] = {"requested": want_w, "actual": got_w}
                problems.append(
                    f"Asked for {want_w} MHz on channel {want_c or 'auto'}; the radio is running "
                    f"{got_w} MHz. The driver narrowed it rather than refusing, so the request "
                    "did not take.")
            if want_c and got_c and want_c != got_c:
                declined["channel"] = {"requested": want_c, "actual": got_c}
                problems.append(
                    f"Asked for channel {want_c}; the radio is on channel {got_c}.")

        return {
            "caps": caps,
            "path": decision,
            "summary": clientpath.describe(chosen, internet, uplink),
            "preferred": preferred,
            "preference_options": self._preference_options(links),
            "links": links,
            "internet": internet,
            "hotspot": {
                "config": config.to_dict(),
                "plan": plan,
                "options": options,
                "status": status,
                "shared": shared,
                "live": live,
                "declined": declined,
                "capabilities": {"summary": self._ap_capability_summary(caps.get("wifi", {}))},
                "auto": self.hotspot.auto_choice(),
                "problems": problems,
                "running": running,
                "mode_in_use": mode_in_use,
            },
        }

    @staticmethod
    def _ap_capability_summary(caps: dict) -> str:
        """One line describing what the radio can actually broadcast, not what it can receive."""
        bands = caps.get("bands") or {}
        parts = []
        for label in ("2.4 GHz", "5 GHz", "6 GHz"):
            band = bands.get(label) or {}
            widths = band.get("ap_widths") or band.get("widths") or []
            if widths:
                parts.append(f"{label.split()[0]} GHz to {max(widths)} MHz")
        if not parts:
            return ""
        summary = "Access point on this card: " + ", ".join(parts) + "."
        if any(160 in ((bands.get(l) or {}).get("ap_widths") or []) for l in bands):
            summary += (" 160 MHz sits on DFS channels, which need a radar check before the "
                        "SSID exists and a channel change if radar appears.")
        return summary

    def _hotspot_live(self, status: dict) -> dict:
        """What the radio is actually doing, not what the config asked for.

        Reporting intent alone is why a running access point showed a dash for channel
        and width: the stored values were "auto", so the panel had nothing to print.
        """
        interface = (status or {}).get("interface") or ""
        if not interface:
            return {}
        try:
            text = subprocess.run(["iw", "dev"], capture_output=True, text=True,
                                  timeout=3).stdout
        except (OSError, subprocess.SubprocessError):
            return {}
        return wifi_caps.parse_ap_info(text, interface)

    def apply_autostart(self) -> None:
        """Start the hotspot on service launch when the user asked for it."""
        config = self._network_config
        if not config.autostart or config.mode == "off":
            return
        try:
            # Start the mode that was actually selected. Autostart used to launch the
            # dedicated access point whatever the mode said, so "shared" lit up in the
            # panel and a dedicated AP came up at boot.
            self._network_hotspot_mode({"mode": config.mode})
        except Exception:
            # A failed autostart must not stop the service; the page reports the reason.
            self._hotspot_cache = (0.0, {})

    def _network_prefer(self, payload: dict) -> dict:
        """Choose which transport wins when several are alive."""
        choice = str(payload.get("link", "auto")).strip() or "auto"
        if choice not in ("auto", "usb", "ethernet", "wifi", "hotspot"):
            raise ServiceError(f"unknown link '{choice}'")
        self._network_config = replace(self._network_config, preferred=choice) \
            if hasattr(self._network_config, "__dataclass_fields__") else self._network_config
        self._save_network_config()
        # A new preference applies at once, not after the reluctant-switch window.
        self._path_state = {"interface": "", "streak": 0}
        return choice

    def _display_end_session(self, payload: dict) -> dict:
        """Put the laptop panel back and drop the virtual output, on request.

        Everything else that removes the output is either Sunshine finishing a session or
        a timer deciding one is over. Both can be wrong about a person's intent, so this
        exists: the user says the session is done and it is done, streaming or not.
        """
        from app.core.vdisplay import VDisplay, VDisplayError

        display = VDisplay()
        live = display.live()
        if not live:
            return {"ok": True, "message": "No virtual output to remove."}
        try:
            display.stop(force=True)
        except VDisplayError as exc:
            return {"ok": False, "message": str(exc)}
        self._audit("user", "display.end_session", {"output": live})
        return {"ok": True, "message": "Session ended, panel restored."}

    def _network_hotspot_config(self, payload: dict) -> dict:
        merged = self._network_config.to_dict()
        merged.update({k: v for k, v in (payload or {}).items() if k in merged})
        self._network_config = hotspot_plan.HotspotConfig.from_dict(merged)
        self._save_network_config()
        self._notify("network.updated")
        return {"config": self._network_config.to_dict(), "network": self.network_state()}

    def _network_hotspot_mode(self, payload: dict) -> dict:
        """Make the radio match the mode the panel shows as selected.

        The mode used to be a string written to a JSON file that no start path read, so
        choosing Shared rewrote the config and left the same access point running: the card
        and the radio disagreed and the button was decorative. Each mode now performs its
        own action, and a failed switch puts back whatever was running before instead of
        leaving the machine with no access point.
        """
        mode = str((payload or {}).get("mode", "")).strip()
        if mode not in ("off", "shared", "dedicated"):
            raise ServiceError("mode must be 'off', 'shared' or 'dedicated'")

        config = self._network_config
        previous = str(getattr(config, "mode", "off") or "off")

        def bring_up(which: str) -> None:
            if which == "dedicated":
                self._network_hotspot_start({})
            elif which == "shared":
                status = self.shared.start(config.ssid or "Sunbeam", config.password or "")
                if not getattr(status, "active", False):
                    raise RuntimeError("the shared hotspot did not come up")

        try:
            if mode == "off":
                self.shared.stop(quiet=True)
                self._hotspot_disable({})
            elif mode == "dedicated":
                self.shared.stop(quiet=True)
                bring_up("dedicated")
            else:
                self._hotspot_stop_quiet()
                bring_up("shared")
        except Exception as error:
            restored = False
            if previous not in ("off", mode):
                try:
                    bring_up(previous)
                    restored = True
                except Exception:
                    restored = False
            message = str(error)
            if restored:
                message += f" The previous mode ('{previous}') was restored."
            # ServiceError, not RuntimeError: only this one keeps its text. Anything else
            # is reported to the client as a generic failure, and "the command failed" is
            # exactly the answer that sends someone back to the same dropdown.
            raise ServiceError(message) from error

        self._network_config = hotspot_plan.HotspotConfig.from_dict(
            {**config.to_dict(), "mode": mode})
        self._save_network_config()
        self._hotspot_cache = (0.0, {})
        self._invalidate_network()
        self._notify("network.updated")
        return {"mode": mode, "network": self.network_state()}

    def _hotspot_stop_quiet(self) -> None:
        """Take the NetworkManager access point down without reporting a full state."""
        try:
            self.hotspot.disable()
        except hotspot_runtime.HotspotError:
            pass

    def _network_hotspot_start(self, payload: dict) -> dict:
        if payload:
            self._network_hotspot_config(payload)
        caps = self.network_caps()
        links = self.client_links()
        internet = clientpath.internet_source(links)
        wifi_link = next((l for l in links if l["kind"] == "wifi"), None)
        uplink = {}
        if wifi_link and wifi_link.get("address"):
            info = self.link_for(wifi_link.get("address") or "")
            wifi = (info or {}).get("wifi") or {}
            uplink = {"band": wifi.get("band", ""), "channel": wifi.get("channel", 0)}

        config = self._network_config
        # Intent only: channel 0 lets NetworkManager and the driver pick the channel and
        # band. We keep a default width as the preference and read back what was negotiated.
        band_setting = getattr(config, "band", "") or ""
        width_setting = hotspot_plan.default_width(caps.get("wifi", {}), band_setting, 0) \
            if hasattr(hotspot_plan, "default_width") else 0

        settings = {
            "ssid": config.ssid, "password": config.password, "security": config.security,
            "band": {"2.4": "2.4 GHz", "5": "5 GHz", "6": "6 GHz"}.get(band_setting, band_setting),
            "channel": 0, "width": width_setting, "hidden": config.hidden,
        }
        try:
            status = self.hotspot.apply(settings, probe=lambda: self.hotspot.status().active)
        except hotspot_runtime.HotspotError as exc:
            self._hotspot_cache = (0.0, {})
            raise RuntimeError(str(exc))
        self._hotspot_cache = (0.0, {})
        self._notify("hotspot.started", hotspot=status.to_dict())
        return {"status": status.to_dict(), "network": self.network_state()}

    def _network_hotspot_stop(self, payload: dict) -> dict:
        status = self.hotspot.disable()
        self._hotspot_cache = (0.0, {})
        self._restore_uplink_band()
        self._notify("hotspot.stopped", hotspot=status.to_dict())
        return {"status": status.to_dict(), "network": self.network_state()}

    def _restore_uplink_band(self) -> None:
        """After the radio stops being an AP, put it back on the best network it can hear."""
        try:
            self.hotspot.restore_uplink(self._best_uplink_connection())
        except Exception:
            pass

    def _best_uplink_connection(self) -> str:
        """Strongest saved Wi-Fi profile, preferring 6 GHz, then 5 GHz, then 2.4 GHz."""
        import subprocess

        try:
            out = subprocess.run(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"],
                                 capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return ""
        candidates = [line.rsplit(":", 1)[0] for line in out.splitlines()
                      if line.endswith(":802-11-wireless")]
        if not candidates:
            return ""
        try:
            scan = subprocess.run(["nmcli", "-t", "-f", "SSID,SIGNAL,FREQ", "device", "wifi", "list"],
                                  capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            return candidates[0]
        best, best_score = "", -1
        for line in scan.splitlines():
            parts = line.split(":")
            if len(parts) < 3:
                continue
            ssid, signal, freq = parts[0], parts[1], parts[2]
            try:
                mhz = int(float(freq.split()[-1].replace("MHz", "")))
                score = int(signal) + (30 if mhz >= 5950 else 20 if mhz >= 5000 else 0)
            except (TypeError, ValueError):
                score = 0
            if ssid in candidates and score > best_score:
                best, best_score = ssid, score
        return best or candidates[0]

    def hotspot_snapshot(self) -> dict:
        """Cached hotspot status; the lookup runs nmcli and iw."""
        cached_at, cached = self._hotspot_cache
        if cached and time.time() - cached_at < 1.0:
            return cached
        snapshot = self.hotspot.status().to_dict()
        self._hotspot_cache = (time.time(), snapshot)
        return snapshot

    def connections(self) -> List[dict]:
        """Every interface with live rates, so an interface can show what is idle and what is in use."""
        cached_at, cached = self._net_cache
        # Cache on the timestamp, not on truthiness: a machine with no interfaces is a
        # real answer, and re-probing it on every call is how the panel spun on shells.
        if cached_at and time.time() - cached_at < 1.0:
            return cached

        status = self.hotspot.status()
        ap_interface = status.interface if status.active else None
        now = time.time()
        rows, snapshot = netstats.build_connections(
            self._read_text, self._interfaces(), now,
            previous=self._net_previous, ap_interface=ap_interface,
        )
        self._net_previous = snapshot
        self._net_at = now

        addresses = self._addresses()
        for row in rows:
            row["ip"] = addresses.get(row["interface"], "")
        rows = drop_private_usb(rows)

        rows = self._label_usb_links(rows)
        rows = self._one_usb_function_per_device(rows)

        peers = self._peers()
        for row in rows:
            # Only the cable needs this: it is never the default route, yet it is in use.
            if (row["state"] == "idle" and row["kind"] == "usb"
                    and peers.get(row["interface"])):
                row["state"] = "connected"

        # The link that carries traffic is the one we have actually measured.
        last = self._last_speed or {}
        for row in rows:
            row["latency_ms"] = None
            row["jitter_ms"] = None
            if row["state"] == "in-use" and last:
                row["latency_ms"] = last.get("latency_ms")
                row["jitter_ms"] = last.get("jitter_ms")
            if row["kind"] == "hotspot" and status.active:
                row["channel"] = status.channel
                row["band"] = status.band
            if row["kind"] == "wifi":
                row.setdefault("channel", 0)
            
            # Add local-link throughput metrics
            local_link = self._get_local_link_mbps(row["interface"])
            if local_link:
                # Identify if this is a client link by checking IP against client subnets
                if self._is_client_link(row.get("ip", "")):
                    local_link["direction"] = "client"
                else:
                    local_link["direction"] = "other" if row.get("ip") else None
                row["local_link_mbps"] = local_link
            else:
                row["local_link_mbps"] = None
        
        self._net_cache = (time.time(), rows)
        return rows

    def _is_client_link(self, interface_ip: str) -> bool:
        """Check if the interface IP is in one of the client subnets (10.42.0.0/24 or 10.42.1.0/24)."""
        if not interface_ip:
            return False
        try:
            ip = ipaddress.IPv4Address(interface_ip)
            for subnet in self.CLIENT_SUBNETS:
                if ip in subnet:
                    return True
        except (ValueError, ipaddress.AddressValueError):
            pass
        return False

    @staticmethod
    def _one_usb_function_per_device(rows: List[dict]) -> List[dict]:
        """Collapse a multi-function USB client into one row.

        The iPad exposes the tether channel and an Apple Private channel. Both look like a
        cable, only one carries an address, and listing both read as two iPads - worse, the
        watcher tried to bring both up.
        """
        best: Dict[str, tuple] = {}
        others: List[dict] = []
        for row in rows:
            if row.get("kind") != "usb":
                others.append(row)
                continue
            ident = client_link.usb_identity(row["interface"])
            key = str(ident["device"] or row["interface"])
            # The tethering channel is the lowest-numbered function. Ranking by address
            # first kept the private channel whenever NetworkManager had put the address
            # there, and the client could not answer on it.
            rank = (int(ident["number"]), 0 if row.get("ip") else 1)
            if key not in best or rank < best[key][0]:
                best[key] = (rank, row)
        kept = [row for _, row in best.values()]
        return others + kept

    @staticmethod
    def _label_usb_links(rows: List[dict]) -> List[dict]:
        """Name the USB generation on a cable link.

        The bus speed lives on the USB *device*, one directory above the interface sysfs
        points at, so a naive read found nothing and every USB link reported "bus speed
        unavailable" with no way to tell USB 2.0 from 3.x.
        """
        for row in rows:
            if row.get("kind") == "usb":
                summary = client_link.usb_summary(row["interface"])
                row["speed_mbps"] = summary["speed_mbps"]
                row["generation"] = summary["generation"]
                row["device"] = summary["device"]
                row["detail"] = summary["detail"]
        return rows

    def _get_local_link_mbps(self, interface: str) -> Optional[dict]:
        """
        Get local-link throughput metrics for an interface via ThroughputCollector.
        
        Returns a dict with keys: interface, rx_mbps, tx_mbps, direction, 
        interval_seconds, reason_when_unavailable (None if available).
        Returns None if collector cannot be created or returns no metrics.
        """
        try:
            # Create or reuse collector for this interface
            if interface not in self._throughput_collectors:
                self._throughput_collectors[interface] = ThroughputCollector(
                    interface,
                    read_path=self._read_text,  # Inject our file reader for consistency
                )
            
            collector = self._throughput_collectors[interface]
            metrics = collector.collect()
            
            if not metrics or len(metrics) < 3:
                return None
            
            # Extract metrics: rx_bps, tx_bps, interval_ms
            rx_metric = next((m for m in metrics if m.name == "local_link_rx_bps"), None)
            tx_metric = next((m for m in metrics if m.name == "local_link_tx_bps"), None)
            interval_metric = next((m for m in metrics if m.name == "local_link_interval_ms"), None)
            
            if not (rx_metric and tx_metric and interval_metric):
                return None
            
            # Both rx and tx must have the same status
            if rx_metric.status != MetricStatus.OK or tx_metric.status != MetricStatus.OK:
                # Unavailable or warming up
                reason = rx_metric.reason or tx_metric.reason or "unknown reason"
                return {
                    "interface": interface,
                    "rx_mbps": None,
                    "tx_mbps": None,
                    "direction": None,
                    "interval_seconds": None,
                    "reason_when_unavailable": reason,
                }
            
            # Convert bps to mbps: divide by 1,000,000
            rx_mbps = (rx_metric.value or 0) / 1_000_000
            tx_mbps = (tx_metric.value or 0) / 1_000_000
            interval_seconds = (interval_metric.value or 0) / 1000
            
            return {
                "interface": interface,
                "rx_mbps": round(rx_mbps, 3),
                "tx_mbps": round(tx_mbps, 3),
                "direction": None,  # Will be set by caller if needed
                "interval_seconds": round(interval_seconds, 3),
                "reason_when_unavailable": None,
            }
        except Exception:
            # If anything goes wrong, return None; never crash on telemetry
            return None

    @staticmethod
    def _peers() -> Dict[str, int]:
        """Count resolved neighbours per interface, so a non-default link can show as connected."""
        import subprocess

        counts: Dict[str, int] = {}
        try:
            out = subprocess.run(["ip", "-4", "neigh", "show"], capture_output=True,
                                 text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return counts
        for line in out.splitlines():
            parts = line.split()
            if "dev" in parts and "FAILED" not in parts and "INCOMPLETE" not in parts:
                counts[parts[parts.index("dev") + 1]] = counts.get(parts[parts.index("dev") + 1], 0) + 1
        return counts

    def link_for(self, address: str) -> dict:
        """Describe the network a client is actually using, for the speed test's link line."""
        import subprocess

        if not address:
            return {}
        rows = self.connections()
        match = None
        for row in rows:
            if row.get("ip") == address:
                match = row
                break
        if match is None:
            prefix = address.rsplit(".", 1)[0] + "."
            for row in rows:
                ip = row.get("ip") or ""
                if ip and ip.rsplit(".", 1)[0] + "." == prefix:
                    match = row
                    break
        if match is None:
            return {}

        iface = match.get("interface", "")
        info = {
            "name": match.get("name", ""),
            "interface": iface,
            "kind": match.get("kind", ""),
            "ip": match.get("ip", ""),
            "client_ip": address,
            "link_speed_mbps": None,
            "wifi": None,
        }

        # Wired and USB links report their negotiated speed in sysfs.
        try:
            speed = int(Path(f"/sys/class/net/{iface}/speed").read_text().strip())
            if speed > 0:
                info["link_speed_mbps"] = speed
        except (OSError, ValueError):
            pass

        if match.get("kind") == "wifi" or iface.startswith("wl"):
            wifi = {}
            try:
                out = subprocess.run(["iw", "dev", iface, "link"], capture_output=True,
                                     text=True, timeout=3).stdout
            except (OSError, subprocess.SubprocessError):
                out = ""
            for line in out.splitlines():
                text = line.strip()
                if text.startswith("freq:"):
                    try:
                        freq = float(text.split(":", 1)[1].split()[0])
                        if freq >= 5925:
                            wifi["band"] = "6 GHz"
                        elif freq >= 4900:
                            wifi["band"] = "5 GHz"
                        else:
                            wifi["band"] = "2.4 GHz"
                        wifi["freq_mhz"] = int(freq)
                    except (ValueError, IndexError):
                        pass
                elif text.startswith("signal:"):
                    try:
                        wifi["signal_dbm"] = int(float(text.split(":", 1)[1].split()[0]))
                    except (ValueError, IndexError):
                        pass
                elif text.startswith("width:"):
                    # "width: 160 MHz (5250 MHz)" — the negotiated operating width.
                    try:
                        wifi["width"] = int(text.split(":", 1)[1].split()[0])
                    except (ValueError, IndexError):
                        pass
                elif text.startswith("bitrate:"):
                    try:
                        wifi["bitrate_mbps"] = float(text.split(":", 1)[1].split()[0])
                    except (ValueError, IndexError):
                        pass
            # Channel from the operating frequency, so the label matches the band.
            freq = wifi.get("freq_mhz")
            if freq:
                if freq == 2484:
                    wifi["channel"] = 14
                elif freq < 2484:
                    wifi["channel"] = int((freq - 2407) / 5)
                elif freq < 5925:
                    wifi["channel"] = int((freq - 5000) / 5)
                else:
                    wifi["channel"] = int((freq - 5950) / 5)
            if wifi.get("bitrate_mbps") and not info["link_speed_mbps"]:
                info["link_speed_mbps"] = int(round(wifi["bitrate_mbps"]))
            if not wifi.get("width"):
                try:
                    info_out = subprocess.run(["iw", "dev", iface, "info"], capture_output=True,
                                              text=True, timeout=3).stdout
                    width_match = re.search(r"width:\s*(\d+)\s*MHz", info_out)
                    if width_match:
                        wifi["width"] = int(width_match.group(1))
                except (OSError, subprocess.SubprocessError):
                    pass
            info["wifi"] = wifi or None

        bits = [info["name"] or iface]
        if info["link_speed_mbps"]:
            bits.append(f"{info['link_speed_mbps']} Mbps link")
        if info["wifi"]:
            w = info["wifi"]
            if w.get("band"):
                bits.append(w["band"])
            if w.get("channel"):
                bits.append(f"ch {w['channel']}")
            if w.get("signal_dbm") is not None:
                bits.append(f"{w['signal_dbm']} dBm")
        info["summary"] = " · ".join(bits)
        return info

    def describe_commands(self) -> List[dict]:
        """Metadata so an interface can label and guard its controls without hardcoding."""
        return [
            {"name": "app.refresh", "disruptive": False},
            {"name": "stream.start", "disruptive": False},
            {"name": "stream.stop", "disruptive": True},
            {"name": "display.mode", "disruptive": True},
            {"name": "display.target", "disruptive": False},
            {"name": "display.resolution", "disruptive": False},
            {"name": "connection.select", "disruptive": False},
            {"name": "sunshine.set", "disruptive": False, "restart": True},
            {"name": "sunshine.reset", "disruptive": False, "restart": True},
            {"name": "sunshine.restart", "disruptive": True},
            {"name": "theme.select", "disruptive": False},
            {"name": "apple.refresh", "disruptive": False},
            {"name": "pairing.auto", "disruptive": False},
            {"name": "pairing.credentials", "disruptive": False},
            {"name": "pairing.pin", "disruptive": False},
            {"name": "pairing.clear", "disruptive": False},
            {"name": "touch.toggle", "disruptive": False},
            {"name": "touch.restore", "disruptive": False},
            {"name": "touch.keyboard", "disruptive": False},
            {"name": "telemetry.target", "disruptive": False},
            {"name": "telemetry.export", "disruptive": False},
            {"name": "hotspot.save", "disruptive": False},
            {"name": "profile.select", "disruptive": False},
            {"name": "profile.toggle", "disruptive": False},
            {"name": "gestures.save", "disruptive": False},
            {"name": "remote.revoke", "disruptive": True},
            {"name": "hotspot.enable", "disruptive": True},
            {"name": "hotspot.disable", "disruptive": True},
            {"name": "automation.set", "disruptive": False},
            {"name": "automation.remove", "disruptive": False},
            {"name": "speed.report", "disruptive": False},
            {"name": "hotspot.shared_enable", "disruptive": True},
            {"name": "network.prefer", "disruptive": False},
            {"name": "network.hotspot_config", "disruptive": False},
            {"name": "network.hotspot_mode", "disruptive": True},
            {"name": "network.hotspot_start", "disruptive": True},
            {"name": "network.hotspot_stop", "disruptive": True},
            {"name": "hotspot.shared_disable", "disruptive": False},
            {"name": "uplink.status", "disruptive": False},
            {"name": "uplink.set_priority", "disruptive": False},
            {"name": "uplink.force", "disruptive": False},
            {"name": "uplink.resume_automatic", "disruptive": False},
            {"name": "uplink.set_passthrough", "disruptive": False},
            {"name": "uplink.plan", "disruptive": False},
            {"name": "uplink.apply", "disruptive": False},
            {"name": "instances.list", "disruptive": False},
            {"name": "instances.add", "disruptive": True},
            {"name": "instances.remove", "disruptive": True},
            {"name": "instances.layout.set", "disruptive": True},
            {"name": "layout.set", "disruptive": True},
            {"name": "displays.layout.set", "disruptive": True},
        ]

    # -- execution -----------------------------------------------------------

    def execute(self, name: str, payload: Optional[dict] = None, actor: str = "local") -> dict:
        payload = payload or {}
        handler = self._handlers.get(name)
        if handler is None:
            return {"ok": False, "error": f"unknown command '{name}'", "data": None}
        try:
            data = handler(payload)
        except ServiceError as exc:
            self._audit(actor, name, {"payload": payload, "error": str(exc)})
            return {"ok": False, "error": str(exc), "data": None}
        except Exception as exc:
            # Anything else is our bug, not the caller's. The traceback goes to the
            # log; the client gets the command name and nothing it could mistake for
            # an instruction.
            log.exception("command %s failed", name)
            self._audit(actor, name, {"payload": payload,
                                      "error": f"{type(exc).__name__}: {exc}"})
            return {"ok": False,
                    "error": f"'{name}' failed unexpectedly, details in the log",
                    "data": None}

        if name in RESTART_REQUIRED and data is not False:
            self._restart_pending = True
        self._audit(actor, name, {"payload": payload})
        self._notify("command", command=name, actor=actor)
        return {"ok": True, "error": None, "data": data}

    # -- handlers ------------------------------------------------------------

    def _refresh(self, payload):
        self.controller.refresh()
        return None

    def _stream_start(self, payload):
        self.controller.start_stream()
        return None

    def _stream_stop(self, payload):
        self.controller.stop_stream()
        return None

    def _saved_display_mode(self) -> str:
        try:
            from app.core.vdisplay import VDisplay

            return VDisplay().saved_mode()
        except Exception:
            return ""

    def _display_mode(self, payload):
        mode = str(payload.get("mode", ""))
        if mode not in ("only", "extended", "idle"):
            raise ServiceError("mode must be 'only', 'extended' or 'idle'")
        self.controller.set_display_mode(mode)
        return mode

    def _display_target(self, payload):
        target = str(payload.get("target", ""))
        if not target:
            raise ServiceError("a target output is required")
        if target not in (getattr(self.controller, "display_targets", []) or []):
            raise ServiceError(f"'{target}' is not an available output")
        self.controller.set_display_target(target)
        return target

    def _display_resolution(self, payload):
        name = payload.get("resolution")
        if not isinstance(name, str) or not name.strip():
            raise ServiceError("a resolution name is required")
        self.controller.set_resolution(name)
        return name

    def _connection_select(self, payload):
        interface = str(payload.get("interface", ""))
        if not interface:
            raise ServiceError("an interface is required")
        self.controller.select_connection(interface)
        return interface

    def _sunshine_set(self, payload):
        key = str(payload.get("key", ""))
        value = payload.get("value", "")
        if not key:
            raise ServiceError("a setting key is required")
        return self.sunshine.set(key, str(value))

    def _sunshine_reset(self, payload):
        key = str(payload.get("key", ""))
        if not self.sunshine.reset(key):
            raise ServiceError(f"{key} is not set")
        return None

    def _sunshine_restart(self, payload):
        if self.controller.restart_sunshine() is False:
            raise ServiceError(getattr(self.controller, "last_error", "") or "Sunshine restart failed")
        self._restart_pending = False
        return None

    def _theme_select(self, payload):
        theme_id = str(payload.get("id", ""))
        if not self.theme.select(theme_id):
            raise ServiceError(f"no theme called '{theme_id}'")
        return theme_id

    def _telemetry_target(self, payload):
        target = str(payload.get("target", ""))
        if target not in ("laptop", "ipad", "both"):
            raise ServiceError("target must be laptop, ipad or both")
        self.controller.set_telemetry_target(target)
        return target

    def _telemetry_export(self, payload):
        return self.controller.exportTelemetryCsv()

    def _hotspot_save(self, payload):
        command = self.controller.saveHotspot(
            str(payload.get("band", "")),
            int(payload.get("channel", 0)),
            int(payload.get("width", 20)),
            str(payload.get("security", "wpa2")),
            bool(payload.get("hidden", False)),
            int(payload.get("txpower", 20)),
        )
        return command

    def _profile_select(self, payload):
        profile_id = str(payload.get("id", ""))
        self.controller.set_profile(profile_id)
        return profile_id

    def _profile_toggle(self, payload):
        name = str(payload.get("name", ""))
        self.controller.set_toggle(name, bool(payload.get("enabled", False)))
        return name

    def _gestures_save(self, payload):
        try:
            fingers = int(payload.get("fingers", 3))
        except (TypeError, ValueError):
            raise ServiceError("fingers must be a whole number")
        ok = self.controller.saveGesture(str(payload.get("name", "")), str(payload.get("zone", "")),
                                         fingers, str(payload.get("action", "")))
        if not ok:
            raise ServiceError("that binding is not allowed in this zone")
        return None

    def _remote_revoke(self, payload):
        # Handled by the remote server, which owns its client table.
        raise ServiceError("no remote client registry available")

    # -- hotspot and automation ----------------------------------------------

    def _invalidate_network(self) -> None:
        self._net_cache = (0.0, [])
        self._hotspot_cache = (0.0, {})

    def _hotspot_enable(self, payload):
        settings = dict(payload or {})
        view = getattr(self.controller, "hotspotView", {}) or {}
        settings.setdefault("ssid", view.get("ssid") or "Sunbeam")
        if "band" not in settings and view.get("band"):
            settings["band"] = view["band"]
        if "channel" not in settings and view.get("channel"):
            settings["channel"] = view["channel"]
        if "width" not in settings and view.get("width"):
            settings["width"] = view["width"]
        try:
            status = self.hotspot.enable(settings)
        except hotspot_runtime.HotspotError as exc:
            raise ServiceError(str(exc))
        self._invalidate_network()
        self._notify("hotspot.started", hotspot=status.to_dict())
        return status.to_dict()

    def _hotspot_disable(self, payload):
        try:
            status = self.hotspot.disable()
        except hotspot_runtime.HotspotError as exc:
            raise ServiceError(str(exc))
        self._invalidate_network()
        self._notify("hotspot.stopped", hotspot=status.to_dict())
        return status.to_dict()

    def _automation_set(self, payload):
        payload = payload or {}
        rule = automation_rules.Rule.from_dict(payload)
        if not rule.id:
            raise ServiceError("a rule needs an id")
        if rule.kind not in automation_rules.RULE_KINDS:
            raise ServiceError(f"unknown rule kind '{rule.kind}'")
        rules = self.automation.upsert(rule)
        self._notify("automation.changed")
        return [item.to_dict() for item in rules]

    def _automation_remove(self, payload):
        rule_id = (payload or {}).get("id") or ""
        rules = self.automation.remove(rule_id)
        self._notify("automation.changed")
        return [item.to_dict() for item in rules]

    def _hotspot_shared_enable(self, payload):
        payload = payload or {}
        try:
            status = self.shared.start(str(payload.get("ssid") or "Sunbeam"),
                                       str(payload.get("password") or ""))
        except Exception as error:  # the reason matters more than the exception type
            return {"ok": False, "error": str(error)}
        self._invalidate_network()
        self._notify("hotspot.shared", status=status.to_dict())
        return status.to_dict()

    def _hotspot_shared_disable(self, payload):
        status = self.shared.stop(quiet=True)
        self._invalidate_network()
        self._notify("hotspot.shared", status=status.to_dict())
        return status.to_dict()

    @staticmethod
    def _rate(value, ceiling: float = 100_000.0) -> float:
        """A measurable rate: finite, non-negative, and below any sane ceiling.

        A client can post anything, and a non-finite number here serialises as
        `Infinity`, which is not JSON — one bad report would make the whole state
        payload unparseable for every browser client.
        """
        try:
            number = float(value or 0)
        except (TypeError, ValueError):
            return 0.0
        if number != number or number in (float("inf"), float("-inf")):
            return 0.0
        return round(min(max(number, 0.0), ceiling), 2)

    def _speed_report(self, payload):
        payload = payload or {}
        sample = {
            "down_mbps": self._rate(payload.get("down_mbps")),
            "up_mbps": self._rate(payload.get("up_mbps")),
            "latency_ms": self._rate(payload.get("latency_ms"), ceiling=60_000.0),
            "jitter_ms": self._rate(payload.get("jitter_ms"), ceiling=60_000.0),
            "method": str(payload.get("method") or "unknown")[:40],
            "at": time.time(),
        }
        self._speed_samples.append(sample)
        del self._speed_samples[:-50]
        self._last_speed = sample
        self._notify("speed.measured", speed=sample)
        return sample

    # -- uplink management ---------------------------------------------------

    def _uplink_status(self, payload: dict) -> dict:
        """Get current uplink status."""
        try:
            status = self._uplink_selector.status()
            return {
                "active": status.get("active_uplink", ""),
                "reason": status.get("reason", ""),
                "interfaces": status.get("interfaces", {}),
                "latency": status.get("latency"),
            }
        except Exception as error:
            raise ServiceError(f"uplink status unavailable: {error}")

    def _uplink_set_priority(self, payload: dict) -> dict:
        """Set uplink priority order."""
        payload = payload or {}
        priority = payload.get("priority_order", [])
        if not isinstance(priority, list):
            raise ServiceError("priority_order must be a list")
        if not priority:
            raise ServiceError("priority_order cannot be empty")
        
        self._uplink_selector.settings.priority_order = priority
        self._settings["uplinks"] = self._uplink_selector.settings.to_dict()
        self._save_settings()
        self._notify("uplink.settings_changed")
        return {"priority_order": priority}

    def _uplink_force(self, payload: dict) -> dict:
        """Force uplink to specific interface."""
        payload = payload or {}
        interface = str(payload.get("interface", "")).strip() or None
        allow_fallback = bool(payload.get("allow_fallback", True))
        
        self._uplink_selector.settings.forced_uplink = interface
        self._uplink_selector.settings.allow_fallback = allow_fallback
        self._settings["uplinks"] = self._uplink_selector.settings.to_dict()
        self._save_settings()
        self._notify("uplink.settings_changed")
        return {
            "forced_uplink": interface,
            "allow_fallback": allow_fallback,
        }

    def _uplink_resume_automatic(self, payload: dict) -> dict:
        """Resume automatic uplink selection."""
        self._uplink_selector.settings.forced_uplink = None
        self._settings["uplinks"] = self._uplink_selector.settings.to_dict()
        self._save_settings()
        self._notify("uplink.settings_changed")
        return {"mode": "automatic"}

    def _uplink_set_passthrough(self, payload: dict) -> dict:
        """Enable or disable passthrough."""
        payload = payload or {}
        enabled = bool(payload.get("enabled", True))
        
        self._uplink_selector.settings.passthrough_enabled = enabled
        self._settings["uplinks"] = self._uplink_selector.settings.to_dict()
        self._save_settings()
        self._notify("uplink.settings_changed")
        return {"passthrough_enabled": enabled}

    def _uplink_set_connection(self, payload: dict) -> dict:
        """Enable or disable one connection for internet and/or streaming."""
        payload = payload or {}
        name = str(payload.get("name") or "").strip()
        if not name:
            return {"error": "name is required"}

        flags = {}
        for purpose in ("internet", "streaming"):
            if purpose in payload:
                value = payload.get(purpose)
                if not isinstance(value, bool):
                    return {"error": f"{purpose} must be true or false"}
                flags[purpose] = value

        if not flags:
            return {"error": "nothing to change: pass internet and/or streaming"}

        known = {row.name for row in self._uplink_selector.discover_interfaces()}
        if name not in known:
            return {"error": f"unknown connection: {name}"}

        settings = self._uplink_selector.settings
        settings.set_connection(name, **flags)
        self._settings["uplinks"] = settings.to_dict()
        self._save_settings()
        self._notify("uplink.settings_changed")
        return {"name": name, "connections": settings.to_dict()["connections"].get(name, {})}

    def _uplink_plan(self, payload: dict) -> dict:
        """Generate a plan for the current uplink."""
        try:
            interfaces = self._uplink_selector.discover_interfaces()
            health_map = self._uplink_selector.health(interfaces)
            active = self._uplink_selector.select_uplink(interfaces, health_map)
            
            plan = self._uplink_selector.plan(active)
            
            return {
                "active_uplink": plan.active_uplink,
                "reason": plan.reason,
                "nat_rules": plan.nat_rules,
                "forward_rules": plan.forward_rules,
                "enable_forwarding": plan.enable_forwarding,
            }
        except Exception as error:
            raise ServiceError(f"failed to generate uplink plan: {error}")

    def _uplink_apply(self, payload: dict) -> dict:
        """Apply uplink changes (dry run only unless explicitly enabled)."""
        payload = payload or {}
        
        # Check if live apply is enabled
        if not self._settings.get("uplink_apply_enabled", False):
            # Dry run mode: return what would be done
            try:
                interfaces = self._uplink_selector.discover_interfaces()
                health_map = self._uplink_selector.health(interfaces)
                active = self._uplink_selector.select_uplink(interfaces, health_map)
                
                plan = self._uplink_selector.plan(active)
                result = self._uplink_selector.apply(plan, dry_run=True)
                
                self._audit("service", "uplink.apply", {
                    "mode": "dry_run",
                    "plan": {
                        "active_uplink": plan.active_uplink,
                        "reason": plan.reason,
                    }
                })
                
                return {
                    "mode": "dry_run",
                    "applied": False,
                    "active_uplink": plan.active_uplink,
                    "reason": plan.reason,
                    "nat_rules": plan.nat_rules,
                    "forward_rules": plan.forward_rules,
                }
            except Exception as error:
                raise ServiceError(f"uplink apply failed: {error}")
        
        # Live apply is enabled
        raise ServiceError("live uplink apply is not yet implemented")

    # -- audit ---------------------------------------------------------------

    AUDIT_DETAIL_LIMIT = 2000

    def _audit(self, actor: str, action: str, detail: dict) -> None:
        # A command payload is attacker-shaped and can be megabytes; the log is an
        # append-only file with no rotation, so it gets a bounded copy.
        rendered = json.dumps(detail, default=str)
        if len(rendered) > self.AUDIT_DETAIL_LIMIT:
            detail = {"truncated": True, "bytes": len(rendered),
                      "preview": rendered[:self.AUDIT_DETAIL_LIMIT]}
        entry = {"at": time.time(), "actor": actor, "action": action, "detail": detail}
        try:
            os.makedirs(os.path.dirname(self.audit_path), exist_ok=True)
            with open(self.audit_path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry) + "\n")
        except OSError:
            pass

    def audit_log(self, limit: int = 100) -> List[dict]:
        try:
            with open(self.audit_path, "r", encoding="utf-8") as handle:
                lines = handle.readlines()[-limit:]
        except OSError:
            return []
        entries = []
        for line in lines:
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return list(reversed(entries))
