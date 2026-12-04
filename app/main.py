#!/usr/bin/env python3
"""Sunbeam: turn an iPad into a second display for a Linux desktop.

Holds the controller that manages display, streaming, theme and remote state,
and the QML view of it.
"""

import json
import os
import subprocess
import time
import sys
from pathlib import Path


def _run_quiet(argv, timeout=5):
    """Run a command, returning stdout or "" on any failure.

    Deliberately silent: the UI shows an error string, not a traceback.
    """
    import subprocess

    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout if result.returncode == 0 else ""


def _run_ok(argv, timeout=10):
    """True only when the command ran and exited 0 (empty output is not failure)."""
    import subprocess

    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                              check=False).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


# ---- display target selection ------------------------------------------------
#
# The output to switch off in solo mode is a user choice, not a constant. It is
# remembered between runs because the same laptop is docked differently: usually the
# internal panel, sometimes an external monitor the stream should leave alone.

def _display_target_path():
    import os

    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "sunbeam", "display.conf")


def _load_display_target():
    """Saved connector name, or empty for 'decide automatically'."""
    try:
        with open(_display_target_path(), "r", encoding="utf-8") as handle:
            for line in handle:
                key, _, value = line.strip().partition("=")
                if key == "target":
                    return value.strip()
    except OSError:
        pass
    return ""


def _save_display_target(name):
    import os

    path = _display_target_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(f"target={name}\n")


def _hotspot_conf_path():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "sunbeam", "hotspot.json")


def _load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def _save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)


def _usb_vendors():
    """Vendor/product ids of attached USB devices, in the shape the probe expects."""
    import glob

    lines = []
    for path in glob.glob("/sys/bus/usb/devices/*/idVendor"):
        try:
            with open(path) as handle:
                vendor = handle.read().strip()
            product_path = path.replace("idVendor", "idProduct")
            with open(product_path) as handle:
                product = handle.read().strip()
        except OSError:
            continue
        lines.append(f"{vendor}:{product}")
    return "\n".join(lines)


class Controller:
    """Qt-independent controller that manages application state.
    
    This class holds application state and provides methods for the UI to call.
    It takes an optional injected runner for testability (no actual I/O).
    
    Args:
        runner: Optional callable for executing operations (for testing).
                If provided, operations can be injected.
    """

    def __init__(self, runner=None):
        """Initialize the Controller with optional injected runner."""
        self.runner = runner

        # Properties
        self._connections = []  # List of dicts with connection info
        self._stream_live = False
        self._display_mode = "idle"
        self._display_target = _load_display_target()
        self._display_targets = []
        self._resolution = ""
        self._resolutions = []
        self._sunshine_status = "stopped"
        self._last_error = ""
        self._host_address = "no address"
        self._selected_interface = None
        self._telemetry_target = "both"
        self._telemetry_rows = []
        self._hotspot_state = {}
        import threading as _threading

        self._refresh_lock = _threading.Lock()
        self._refresh_inflight = False
        self._hotspot_saved = _load_json(_hotspot_conf_path(), {})
        self._telemetry_summary = "Telemetry not running."
        self._environment_summary = "Environment not probed."
        self._environment_warnings = []
        self._environment_report = None
        
        # Device profile properties
        from app.core.device_profile import load_profiles, resolve_profile
        self._all_profiles = load_profiles()
        self._current_profile = resolve_profile(1920, 1080)  # Default to common res
        self._profile_display_names = {pid: p.display_name for pid, p in self._all_profiles.items()}
        
        # Probe environment on startup (non-blocking)
        try:
            from app.core.environment import probe_environment, render_text_report, load_cached_environment
            
            # Try to load from cache first
            cached_report, is_expired = load_cached_environment()
            if cached_report and not is_expired:
                self._environment_report = cached_report
            else:
                # Do full probe
                self._environment_report = probe_environment()
                # Cache the result
                from app.core.environment import cache_environment
                cache_environment(self._environment_report)
            
            # Build summary string (first line only)
            if self._environment_report:
                full_text = render_text_report(self._environment_report)
                self._environment_summary = full_text.split("\n")[1] if full_text else "Environment probed."
                self._environment_warnings = self._environment_report.warnings
        except Exception:
            self._environment_summary = "Environment probe skipped."
            self._environment_warnings = []

    # Properties
    @property
    def connections(self):
        """Get list of available connections."""
        return self._connections

    @connections.setter
    def connections(self, value):
        """Set list of connections."""
        self._connections = value

    @property
    def stream_live(self):
        """Get whether streaming is currently active."""
        return self._stream_live

    @stream_live.setter
    def stream_live(self, value):
        """Set streaming state."""
        self._stream_live = value

    @property
    def display_mode(self):
        """Get current display mode."""
        return self._display_mode

    @display_mode.setter
    def display_mode(self, value):
        """Set display mode."""
        self._display_mode = value

    @property
    def display_target(self):
        """Connector the solo switch acts on; empty means pick automatically."""
        return self._display_target

    @display_target.setter
    def display_target(self, value):
        self._display_target = value or ""

    @property
    def display_targets(self):
        """Selectable outputs for the picker."""
        return self._display_targets

    @property
    def resolution(self):
        """Active virtual-display size as 'WxH', read back from the machine."""
        return self._resolution

    @resolution.setter
    def resolution(self, value):
        self._resolution = value or ""

    @property
    def resolutions(self):
        """Sizes the UI offers: match-the-device first, then the presets."""
        return self._resolutions

    # ---- gestures ---------------------------------------------------------

    @property
    def gestureBindings(self):
        """Saved gesture bindings as plain dicts, plus a reason when one is refused."""
        from app.core.gestures import load_bindings, validate

        rows = []
        for binding in load_bindings():
            ok, reason = validate(binding)
            row = binding.to_dict()
            row["valid"] = ok
            row["reason"] = reason
            row["label"] = binding.name
            rows.append(row)
        return rows

    @property
    def gestureActions(self):
        from app.core.gestures import ACTIONS

        return [{"name": name, "label": spec["label"]} for name, spec in ACTIONS.items()]

    @property
    def gestureZones(self):
        """Every zone the editor offers. Reserved ones carry the reason they are refused."""
        from app.core.gestures import RESERVED_ZONES, SAFE_ZONES

        rows = [{"zone": zone, "label": zone.replace("_", " "), "reserved": False, "reason": ""} for zone in SAFE_ZONES]
        rows += [
            {
                "zone": zone,
                "label": zone.replace("_", " ") + " (iPadOS)",
                "reserved": True,
                "reason": data["reason"],
            }
            for zone, data in RESERVED_ZONES.items()
        ]
        return rows

    def saveGesture(self, name, zone, fingers, action):
        """Update one binding. A refusal lands in last_error and is not written."""
        from app.core.gestures import GestureBinding, load_bindings, save_bindings, validate

        bindings = load_bindings()
        candidate = GestureBinding(name, zone, int(fingers), action)
        ok, reason = validate(candidate)
        if not ok:
            self.last_error = f"{name}: {reason}"
            return False

        replaced = False
        for index, existing in enumerate(bindings):
            if existing.name == name:
                bindings[index] = candidate
                replaced = True
                break
        if not replaced:
            bindings.append(candidate)

        ok, message = save_bindings(bindings)
        self.last_error = "" if ok else message
        return ok

    @property
    def sunshine_status(self):
        """Get Sunshine server status."""
        return self._sunshine_status

    @sunshine_status.setter
    def sunshine_status(self, value):
        """Set Sunshine status."""
        self._sunshine_status = value

    @property
    def last_error(self):
        """Get last error message."""
        return self._last_error

    @last_error.setter
    def last_error(self, value):
        """Set last error message."""
        self._last_error = value

    # Slots (methods called from QML)
    def refresh(self):
        """Read real state from the machine and update the exposed properties.

        Synchronous: probe, then apply. The UI uses refresh_async() instead, because
        the probe shells out (kscreen-doctor, nmcli, ip, iw, systemctl) and froze the
        Qt thread for most of a second on every tick.
        """
        if self.runner:
            self.runner("refresh")
            return
        self.apply_refresh(self.probe_refresh())

    def refresh_async(self, done):
        """Run the probe on a worker thread; call done(result) from that thread.

        Single flight: a tick that arrives while a probe is still running is dropped,
        so a slow machine cannot pile up threads. The caller applies the result on the
        thread that owns the UI (see QMLController).
        """
        import threading

        if self.runner:
            self.runner("refresh")
            return False
        with self._refresh_lock:
            if self._refresh_inflight:
                return False
            self._refresh_inflight = True

        def work():
            try:
                result = self.probe_refresh()
            except Exception as exc:  # the worker must never die silently
                result = {"fatal": f"refresh failed: {exc}"}
            finally:
                with self._refresh_lock:
                    self._refresh_inflight = False
            done(result)

        threading.Thread(target=work, name="sunbeam-refresh", daemon=True).start()
        return True

    def probe_refresh(self):
        """All the I/O of a refresh, with no writes to controller state."""
        result = {}
        try:
            from app.core.display import DisplayManager, DisplayMode
            from app.core.connection_probe import detect_candidates_from_device_status
            from app.core.vdisplay import VDisplay

            manager = DisplayManager()
            outputs = manager.list_outputs()
            portal = manager.find_virtual_output(outputs)
            panel = manager.find_panel(outputs)
            targets = manager.disable_targets()
            virtual = VDisplay()
            resolutions = virtual.catalogue()
            configured = virtual.current_size()
            live = portal.width if portal is not None and portal.width else 0
            live_h = portal.height if portal is not None and portal.height else 0
            if portal is None:
                mode = DisplayMode.IDLE.value
            elif panel is not None and panel.enabled:
                mode = DisplayMode.EXTENDED.value
            else:
                mode = DisplayMode.ONLY.value

            status_out = _run_quiet(["nmcli", "device", "show"])
            addr_out = _run_quiet(["ip", "-4", "addr", "show"])
            iw_out = _run_quiet(["iw", "dev"])
            candidates = detect_candidates_from_device_status(
                status_out, addr_out, iw_out, _usb_vendors()
            )
            result["display"] = {
                "targets": targets,
                "resolutions": resolutions,
                "resolution": f"{live}x{live_h}" if live else configured,
                "stream_live": portal is not None,
                "mode": mode,
                # Plain strings: a Python enum arrives in QML as an opaque wrapper,
                # where "usb_ncm".toUpperCase() is not a function.
                "candidates": [
                    {"kind": c.kind.value, "interface": c.interface, "address": c.address}
                    for c in candidates
                ],
            }
        except Exception as exc:  # never crash the UI on a probe failure
            result["display_error"] = f"refresh failed: {exc}"

        try:
            from app.core.sunshine import SunshineManager

            result["sunshine"] = "running" if SunshineManager().status().running else "stopped"
        except Exception as exc:
            result["sunshine_error"] = f"sunshine status failed: {exc}"

        result["telemetry"] = self._build_telemetry()
        if not self._hotspot_state:
            result["hotspot"] = self._build_hotspot()
        return result

    def apply_refresh(self, result):
        """Publish a probe result. Cheap and pure Python: safe on the UI thread."""
        self.last_error = ""
        if result.get("fatal"):
            self.last_error = result["fatal"]
            return
        display = result.get("display")
        if display is not None:
            self._display_targets = display["targets"]
            self._resolutions = display["resolutions"]
            self._resolution = display["resolution"]
            self.stream_live = display["stream_live"]
            self.display_mode = display["mode"]
            records = [
                dict(c, selected=c["interface"] == self._selected_interface)
                for c in display["candidates"]
            ]
            if records and self._selected_interface is None:
                records[0]["selected"] = True
                self._selected_interface = records[0]["interface"]
            self.connections = records
            self._host_address = next(
                (r["address"] for r in records if r["selected"] and r.get("address")),
                "no address",
            )
        if result.get("display_error"):
            self.last_error = result["display_error"]
        if "sunshine" in result:
            self.sunshine_status = result["sunshine"]
        if result.get("sunshine_error"):
            self.last_error = result["sunshine_error"]
        telemetry = result.get("telemetry")
        if telemetry is not None:
            summary, rows = telemetry
            self._telemetry_summary = summary
            if rows is not None:
                self._telemetry_rows = rows
        if "hotspot" in result and not self._hotspot_state:
            self._hotspot_state = result["hotspot"]

    def _refresh_telemetry(self):
        summary, rows = self._build_telemetry()
        self._telemetry_summary = summary
        if rows is not None:
            self._telemetry_rows = rows

    def _build_telemetry(self):
        """Compose (summary, rows) from live collectors; rows None means "unchanged".

        Anything missing is reported as unavailable with its reason; nothing is estimated
        to fill a gap.
        """
        if self._telemetry_target == "off":
            return "Telemetry off.", None

        parts = []
        try:
            from app.core.telemetry.collectors.laptop import LaptopCollector

            metrics = {m.name: m for m in LaptopCollector().collect()}
            cpu = metrics.get("cpu_load_percent")
            ram = metrics.get("ram_used_percent")
            parts.append(f"cpu {cpu.value:.0f}%" if cpu is not None and cpu.value is not None else "cpu n/a")
            parts.append(f"ram {ram.value:.0f}%" if ram is not None and ram.value is not None else "ram n/a")
        except Exception as exc:
            parts.append(f"laptop unavailable ({exc})")

        try:
            from app.core.telemetry.collectors.link import LinkCollector

            metrics = {m.name: m for m in LinkCollector().collect()}
            signal = metrics.get("wifi_signal_dbm")
            if signal is not None and signal.value is not None:
                parts.append(f"wifi {signal.value:.0f} dBm")
            else:
                parts.append(f"wifi unavailable ({signal.reason if signal is not None else 'no interface'})")
        except Exception as exc:
            parts.append(f"link unavailable ({exc})")

        summary = " | ".join(parts)

        try:
            from app.core.telemetry.dashboard import DashboardBuilder, Snapshot

            dashboard = DashboardBuilder.build_from_snapshot(Snapshot(metrics=self._collect_telemetry_metrics()))
            rows = [row.to_dict() for row in dashboard.rows]
        except Exception:
            rows = []
        return summary, rows

    @property
    def host_address(self):
        return self._host_address

    @property
    def telemetry_summary(self):
        return self._telemetry_summary

    @property
    def telemetry_target(self):
        return self._telemetry_target

    @property
    def telemetryRows(self):
        """Per-metric rows for the dashboard card, with health and reasons."""
        return self._telemetry_rows

    @property
    def hotspotState(self):
        """Legal hotspot options for this adapter, or an error state."""
        return self._hotspot_state

    @property
    def hotspotView(self):
        """The same state, flattened into the shape the QML card binds to."""
        state = self._hotspot_state
        if not state or state.get("error"):
            return {
                "error": (state or {}).get("error", "not read yet"),
                "bandOptions": [], "channelOptions": [], "widthOptions": [],
                "securityOptions": [], "disabledReasons": {}, "healthScore": 0,
                "recommendations": [], "selectedBand": "", "selectedChannel": 0,
                "selectedWidth": 20, "selectedSecurity": "", "hiddenSSID": False,
                "txPower": 20, "valid": False, "reason": "",
            }

        reasons = {}
        for group in ("bands", "channels", "widths"):
            for key, reason in state["reasons"].get(group, {}).items():
                reasons[key] = reason
        for row in state["bands"]:
            if not row["allowed"]:
                reasons[row["label"]] = row["reason"]

        return {
            "error": "",
            "bandOptions": [row["label"] for row in state["bands"]],
            "channelOptions": [row["value"] for row in state["channels"] if row["allowed"]],
            "widthOptions": [row["value"] for row in state["widths"] if row["allowed"]],
            "securityOptions": [row["label"] for row in state["securityModes"] if row["allowed"]],
            "disabledReasons": reasons,
            "healthScore": state["health"]["score"],
            "recommendations": [
                f"{row['band']} ch {row['channel']}" for row in state["health"]["recommendations"][:3]
            ],
            "selectedBand": state["band"],
            "selectedChannel": state["channel"],
            "selectedWidth": state["width"],
            "selectedSecurity": state["security"],
            "hiddenSSID": state["hiddenSSID"],
            "txPower": state["txPower"],
            "valid": state["valid"],
            "reason": state["reason"],
        }

    def refreshHotspot(self):
        self._hotspot_state = self._build_hotspot()

    def _build_hotspot(self):
        """Hotspot state from the adapter (no writes). Never invents options."""
        from app.core.hotspot_config import HotspotConfig, SecurityMode
        from app.core.hotspot_ui import build_state
        from app.core.wifi_caps import (
            Band,
            CapabilityMatrixBuilder,
            ChannelWidth,
            parse_iw_dev,
            parse_iw_list,
            parse_iw_reg_get,
        )

        def iw(*args):
            proc = subprocess.run(["iw", *args], capture_output=True, text=True, timeout=15)
            return proc.stdout if proc.returncode == 0 else ""

        try:
            matrix = CapabilityMatrixBuilder.build(
                parse_iw_list(iw("list")),
                parse_iw_reg_get(iw("reg", "get")),
                parse_iw_dev(iw("dev")),
            )
            if not matrix.choices:
                return {
                    "error": "no capability data: `iw list` returned nothing (needs root or iw installed)"
                }
            saved = self._hotspot_saved
            width = next(
                (w for w in ChannelWidth if w.value == int(saved.get("width", 20))),
                ChannelWidth.WIDTH_20,
            )
            cfg = HotspotConfig(
                band=Band(saved.get("band", "2.5 GHz".replace("2.5", "2.4"))),
                channel=int(saved.get("channel", 6)),
                width=width,
                security=SecurityMode(saved.get("security", SecurityMode.SECURITY_WPA3.value)),
                tx_power_dbm=int(saved.get("txPower", 20)),
                hidden_ssid=bool(saved.get("hiddenSSID", False)),
            )
            return build_state(cfg, matrix, legal_max_dbm=saved.get("maxDbm"))
        except Exception as exc:
            return {"error": f"could not read the adapter: {exc}"}

    def saveHotspot(self, band, channel, width, security, hidden, txpower):
        """Persist the chosen settings and return the command that would apply them."""
        from app.core.hotspot_config import HotspotConfig, SecurityMode
        from app.core.wifi_caps import Band, ChannelWidth

        try:
            cfg = HotspotConfig(
                band=Band(band),
                channel=int(channel),
                width=ChannelWidth(int(width)),
                security=SecurityMode(security),
                tx_power_dbm=int(txpower),
                hidden_ssid=bool(hidden),
            )
            argv = cfg.to_nmcli_argv()
        except Exception as exc:
            self.last_error = f"invalid hotspot setting: {exc}"
            return ""

        self._hotspot_saved = {
            "band": band,
            "channel": int(channel),
            "width": int(width),
            "security": security,
            "hiddenSSID": bool(hidden),
            "txPower": int(txpower),
        }
        _save_json(_hotspot_conf_path(), self._hotspot_saved)
        self.refreshHotspot()
        self.last_error = ""
        return " ".join(argv)

    def exportTelemetryCsv(self, path=""):
        """Write the redacted dashboard to disk. Returns the path written, or ''."""
        from app.core.telemetry.dashboard import DashboardBuilder, DashboardRedactor, Snapshot

        try:
            metrics = self._collect_telemetry_metrics()
            dashboard = DashboardBuilder.build_from_snapshot(Snapshot(metrics=metrics))
            dashboard = DashboardRedactor.redact_dashboard(dashboard)
            target = path or os.path.join(
                os.path.expanduser("~"), ".local", "share", "sunbeam", "telemetry.csv"
            )
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "w", encoding="utf-8") as handle:
                handle.write(dashboard.to_csv_string())
        except Exception as exc:
            self.last_error = f"could not export telemetry: {exc}"
            return ""
        self.last_error = ""
        return target

    def _collect_telemetry_metrics(self):
        """Every collector that is available; failures become unavailable metrics."""
        metrics = []
        # Each target means something specific. "off" collects nothing at all, which is
        # the only honest reading of the switch.
        targets = {
            "laptop": ("laptop",),
            "ipad": ("link",),
            "both": ("laptop", "link"),
        }.get(self._telemetry_target, ())
        for name in targets:
            try:
                module = __import__(f"app.core.telemetry.collectors.{name}", fromlist=["*"])
                collector = getattr(module, f"{name.capitalize()}Collector")()
                metrics.extend(collector.collect())
            except Exception:
                continue
        return metrics

    @property
    def environment_summary(self):
        """Get environment probe summary."""
        return self._environment_summary

    @property
    def warnings(self):
        """Get list of environment warnings."""
        return self._environment_warnings

    @property
    def current_profile_id(self):
        """Get the ID of the currently active profile."""
        return self._current_profile.id

    @property
    def profile_display_name(self):
        """Get the display name of the currently active profile."""
        return self._current_profile.display_name

    @property
    def profile_display_names(self):
        """Get dict of profile IDs to display names for UI selectors."""
        return self._profile_display_names

    @property
    def profile_toggles(self):
        """Get the toggle states of the currently active profile."""
        return dict(self._current_profile.toggles)

    @property
    def profile_min_target_px(self):
        """Get the minimum target size (pixels) for the current profile."""
        return self._current_profile.min_target_px

    @property
    def profile_safe_insets(self):
        """Get safe insets of the current profile as a dict."""
        insets = self._current_profile.safe_insets
        return {
            "top": insets.top,
            "bottom": insets.bottom,
            "left": insets.left,
            "right": insets.right,
            "reason": insets.reason,
        }

    def set_profile(self, profile_id):
        """Switch to a different profile by ID."""
        if profile_id in self._all_profiles:
            self._current_profile = self._all_profiles[profile_id]
            # Persist the choice
            try:
                from app.core.device_profile import save_profiles
                save_profiles(self._all_profiles)
            except Exception:
                pass  # Silently ignore save failures
        else:
            self.last_error = f"Unknown profile: {profile_id}"

    def set_toggle(self, toggle_name, enabled):
        """Toggle an ergonomic feature in the current profile.
        
        Returns the new profile state without raising exceptions.
        Unknown toggles are silently ignored.
        """
        try:
            from app.core.device_profile import set_toggle
            self._current_profile = set_toggle(self._current_profile, toggle_name, enabled)
            # Persist the change
            self._all_profiles[self._current_profile.id] = self._current_profile
            try:
                from app.core.device_profile import save_profiles
                save_profiles(self._all_profiles)
            except Exception:
                pass  # Silently ignore save failures
        except ValueError:
            self.last_error = f"Unknown toggle: {toggle_name}"

    def select_connection(self, interface):
        self._selected_interface = interface
        for record in self._connections:
            record["selected"] = record["interface"] == interface
        self.connections = list(self._connections)

    def set_telemetry_target(self, target):
        if target not in ("laptop", "ipad", "both", "off"):
            self.last_error = f"Invalid telemetry target: {target}"
            return
        self._telemetry_target = target
        # Collect now, not at the next periodic tick: a switch that appears to do
        # nothing until an unrelated refresh fires is indistinguishable from a dead button.
        self._refresh_telemetry()

    def set_display_target(self, name):
        """Choose which output solo mode switches off, and remember it."""
        name = (name or "").strip()
        if name and "/" in name:
            self.last_error = f"Invalid output name: {name}"
            return
        self.display_target = name
        try:
            _save_display_target(name)
        except OSError as exc:
            self.last_error = f"Could not save display choice: {exc}"

    def set_resolution(self, name):
        """Apply a virtual-display size now, or hand sizing to the connecting client."""
        name = (name or "").strip()
        if self.runner:
            self.runner("set_resolution", name)
            return

        from app.core.vdisplay import VDisplay, VDisplayError

        display = VDisplay()
        try:
            if name == "client":
                display.set_manual(False)
                self.last_error = ""
                return
            if name not in {entry["name"] for entry in display.catalogue()}:
                self.last_error = f"Unknown size: {name}"
                return
            display.set_manual(True)
            display.preset(name)
        except (VDisplayError, OSError) as exc:
            self.last_error = f"could not change size: {exc}"
            return
        self.last_error = ""

    def set_display_mode(self, name):
        """Apply a display mode: connector work first, layout second.

        The privileged writes have to land before `kscreen-doctor` runs. A panel that
        still holds priority 1 makes the compositor refuse the virtual output's
        priority change, which is how solo ended up looking like it did nothing.

        Returns True only when every step succeeded; display_mode changes only then.
        """
        if name not in ("extended", "only", "idle"):
            self.last_error = f"Invalid display mode: {name}"
            return False
        if self.runner:
            self.display_mode = name
            self.runner("set_display_mode", name)
            return True

        from app.core.display import DisplayManager, DisplayMode

        manager = DisplayManager()
        try:
            plan = manager.plan_mode(DisplayMode(name), target=self._display_target or None)
        except Exception as exc:
            self.last_error = f"mode change failed: {exc}"
            return False

        if not self._apply_panel_ops(plan.panel_ops):
            return False

        if plan.panel_ops:
            # The connector list changed, so re-read it: a panel that just came back
            # is not in the plan we built a moment ago, and it needs its position and
            # priority set now that KScreen can see it again.
            try:
                plan = manager.plan_mode(DisplayMode(name), target=self._display_target or None)
            except Exception as exc:
                self.last_error = f"layout after display change failed: {exc}"
                return False

        if plan.argv and not _run_ok(plan.argv):
            self.last_error = f"layout change failed: {' '.join(plan.argv[:1])} reported an error"
            return False
        self.display_mode = name
        self.last_error = ""
        return True

    def _apply_panel_ops(self, ops):
        """Run privileged connector ops with an undo record behind them.

        Returns True when the machine reads back as intended. Order matters: the undo
        record is on disk BEFORE the panel goes dark, so a crash at any later point
        is recoverable by the guard, by the next app start, or by hand.
        """
        if not ops:
            return True
        from app.core import connectors

        connector_op = next((op for op in ops if "connector" in op or "panel" in op), None)
        key = None
        if connector_op is not None:
            key = "connector" if "connector" in connector_op else "panel"
        going_dark = connector_op is not None and connector_op[connector_op.index(key) + 2] == connectors.OFF
        if going_dark:
            try:
                connectors.record_undo(connector_op[connector_op.index(key) + 1])
            except OSError as exc:
                # No way back means no way forward.
                self.last_error = f"display not changed: cannot record undo state ({exc})"
                return False

        for op in ops:
            if op and op[0] == "sudo":
                connectors.run_helper(op)
            else:
                _run_quiet(op, timeout=15)

        if connector_op is None:
            return True
        name = connector_op[connector_op.index(key) + 1]
        want = connector_op[connector_op.index(key) + 2]
        ok, detail = connectors.verify_state(name, want)
        if going_dark:
            if not ok:
                # Half-applied: put the panel back rather than leave it in between.
                connectors.restore_panel()
                self.last_error = f"display did not change: {detail}"
                return False
        else:
            if ok:
                connectors.clear_undo()
            else:
                self.last_error = f"display did not change: {detail}"
                return False
        return True

    def recover_panel(self):
        """Startup/quit safety net: light the panel if a previous run left it dark."""
        from app.core import connectors

        if not connectors.read_undo():
            return True
        ok, detail = connectors.restore_panel()
        if not ok:
            self.last_error = f"panel restore failed: {detail}"
        return ok

    def start_stream(self):
        """Start Sunshine as a user service."""
        if self.runner:
            self.runner("start_stream")
            return
        try:
            from app.core.sunshine import SunshineManager

            if not SunshineManager().start():
                self.last_error = "start failed: systemctl did not start sunshine"
                return False
        except Exception as exc:
            self.last_error = f"start failed: {exc}"
            return False
        return True

    def stop_stream(self):
        if self.runner:
            self.runner("stop_stream")
            return
        try:
            from app.core.sunshine import SunshineManager

            if not SunshineManager().stop():
                # Still running: re-laying-out the desktop under a live stream is worse
                # than reporting that nothing stopped.
                self.last_error = "stop failed: systemctl did not stop sunshine"
                return False
        except Exception as exc:
            self.last_error = f"stop failed: {exc}"
            return False
        # Stopping the stream ends the portal session and the virtual output goes with
        # it. If the panel was switched off the bus for the stream, nothing else was
        # going to bring it back: the laptop screen stayed black with the backlight off.
        self._restore_local_display()
        return True

    def _restore_local_display(self):
        """Put the laptop back to a normal single-screen layout after a stream."""
        from app.core.display import DisplayManager, DisplayMode

        manager = DisplayManager()
        try:
            plan = manager.plan_mode(DisplayMode.IDLE, target=self._display_target or None)
        except Exception as exc:
            self.last_error = f"display restore failed: {exc}"
            return
        self._apply_panel_ops(plan.panel_ops)
        if plan.argv:
            _run_quiet(plan.argv)
        self.recover_panel()
        self.display_mode = DisplayMode.IDLE.value

    def copy_to_clipboard(self, text):
        """Copy text to the system clipboard (Wayland-safe: no X11 assumptions)."""
        if self.runner:
            self.runner("copy_to_clipboard", text)
            return
        try:
            import subprocess

            subprocess.run(["wl-copy", text], check=True, timeout=3)
        except Exception:
            try:
                from PySide6.QtGui import QGuiApplication

                QGuiApplication.clipboard().setText(text)
            except Exception as exc:
                self.last_error = f"copy failed: {exc}"

    def open_path(self, path):
        """Open a file or folder in the user's default handler."""
        try:
            import subprocess

            subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        except Exception as exc:
            self.last_error = f"open failed: {exc}"

    def helper_available(self):
        """Whether the privileged display helper is installed and usable."""
        try:
            import subprocess

            result = subprocess.run(["sudo", "-n", "test", "-x", "/usr/local/lib/sunbeam/display-priv"],
                                    capture_output=True, timeout=3, check=False)
            return result.returncode == 0
        except Exception:
            return False

    def restart_sunshine(self):
        """Restart the Sunshine service so configuration changes take effect."""
        try:
            import subprocess

            subprocess.run(["systemctl", "--user", "restart", "sunshine"], timeout=15, check=False)
        except Exception as exc:
            self.last_error = f"restart failed: {exc}"

    def refresh_environment(self):
        """Refresh the environment probe, checking for hardware/WiFi changes."""
        try:
            from app.core.environment import probe_environment, render_text_report, cache_environment
            
            # Reprobe
            report = probe_environment()
            self._environment_report = report
            
            # Cache it
            cache_environment(report)
            
            # Update properties
            if report:
                full_text = render_text_report(report)
                self._environment_summary = full_text.split("\n")[1] if full_text else "Environment probed."
                self._environment_warnings = report.warnings
        except Exception:
            pass  # Silently ignore refresh failures


def build_engine(runner=None, controller=None):
    """Build and configure the QML application engine.
    
    Args:
        runner: Optional injected runner for testability. Passed to Controller.
        controller: Optional pre-configured Controller instance. If None,
                   a new Controller is created with the provided runner.
    
    Returns:
        QQmlApplicationEngine: Configured QML engine with Controller
                             set as 'controller' context property.
    """
    try:
        # Import PySide6 components only here, not at module level
        # so tests can import core modules without PySide6 installed
        from PySide6.QtQml import QQmlApplicationEngine
        from PySide6.QtCore import QObject, Property, Slot, Signal
        from PySide6.QtGui import QGuiApplication

        # Ensure QGuiApplication exists; create one if none exists
        if not hasattr(QGuiApplication, 'instance') or QGuiApplication.instance() is None:
            QGuiApplication(sys.argv)

        # Create or use provided controller
        if controller is None:
            controller = Controller(runner=runner)

        # Create QML-aware Controller wrapper if not already a QObject
        if not isinstance(controller, QObject):
            # Wrap the controller in a QObject to expose to QML
            class QMLController(QObject):
                """QObject wrapper that exposes Controller properties and slots to QML."""

                def _state(self):
                    """One state build per refresh round.

                    Every property that needed a value called `self._service.state()` for
                    itself, so a page repaint rebuilt the whole snapshot once per card —
                    five nmcli/ip shells to draw one number, 3,000 times in a fortnight.
                    Cached against the service revision and a short clock, so a command
                    invalidates it immediately and a repaint does not.
                    """
                    now = time.monotonic()
                    cache = getattr(self, "_state_cache", None)
                    revision = self._service.revision()
                    if cache and cache[0] == revision and now - cache[1] < 0.2:
                        return cache[2]
                    snapshot = self._service.state()
                    self._state_cache = (revision, now, snapshot)
                    return snapshot

                connectionsChanged = Signal()
                _refreshReady = Signal(object)
                streamLiveChanged = Signal()
                displayModeChanged = Signal()
                sunshineStatusChanged = Signal()
                lastErrorChanged = Signal()
                profilesChanged = Signal()
                environmentChanged = Signal()
                themeChanged = Signal()
                sunSettingsChanged = Signal()

                def __init__(self, controller_impl):
                    super().__init__()
                    self._controller = controller_impl
                    from app.core.theme import ThemeManager
                    from app.core.sunshine_settings import SunshineSettings

                    scheme = "dark"
                    try:
                        from PySide6.QtGui import QGuiApplication
                        app = QGuiApplication.instance()
                        if app is not None and app.palette().window().color().lightness() > 128:
                            scheme = "light"
                    except Exception:
                        pass
                    self._theme = ThemeManager(preferred_scheme=scheme)
                    self._sun = SunshineSettings()
                    self._theme_scheme = scheme
                    # One service owns every action; the web interface drives the same one.
                    from app.core.service import AppService
                    from app.core.remote_runtime import RemoteRuntime

                    self._service = AppService(controller_impl, self._theme, self._sun)
                    self._remote = RemoteRuntime(self._service)
                    self._remote.start()
                    self._service.subscribe(lambda event: self.themeChanged.emit())
                    self._refreshReady.connect(self._apply_probe)

                    # The app had no heartbeat. A link could be unplugged and the page
                    # kept showing it until the process restarted: nothing re-read the
                    # live state, and Refresh did not notify the telemetry bindings.
                    # Re-read on a timer; the bindings do the rest.
                    from PySide6.QtCore import QTimer
                    self._live_timer = QTimer()
                    self._live_timer.setInterval(5000)
                    self._live_timer.timeout.connect(self.telemetryChanged.emit)
                    self._live_timer.start()

                def _get_connections(self):
                    return self._controller.connections

                def _set_connections(self, value):
                    self._controller.connections = value
                    self.connectionsChanged.emit()

                def _get_stream_live(self):
                    return self._controller.stream_live

                def _set_stream_live(self, value):
                    self._controller.stream_live = value
                    self.streamLiveChanged.emit()

                def _get_display_mode(self):
                    return self._controller.display_mode

                def _set_display_mode(self, value):
                    self._controller.display_mode = value
                    self.displayModeChanged.emit()

                def _get_sunshine_status(self):
                    return self._controller.sunshine_status

                def _set_sunshine_status(self, value):
                    self._controller.sunshine_status = value
                    self.sunshineStatusChanged.emit()

                def _get_last_error(self):
                    return self._controller.last_error

                def _set_last_error(self, value):
                    self._controller.last_error = value
                    self.lastErrorChanged.emit()

                connections = Property(list, _get_connections, _set_connections, notify=connectionsChanged)
                streamLive = Property(bool, _get_stream_live, _set_stream_live, notify=streamLiveChanged)
                displayMode = Property(str, _get_display_mode, _set_display_mode, notify=displayModeChanged)
                displayTarget = Property(str, lambda self: self._controller.display_target, notify=displayModeChanged)
                displayTargets = Property(list, lambda self: self._controller.display_targets, notify=displayModeChanged)
                resolution = Property(str, lambda self: self._controller.resolution, notify=displayModeChanged)
                resolutions = Property(list, lambda self: self._controller.resolutions, notify=displayModeChanged)

                def setResolution(self, name):
                    self._service.execute("display.resolution", {"resolution": name}, "desktop")
                    self._controller.refresh()
                    self.displayModeChanged.emit()

                gestureBindings = Property(list, lambda self: self._controller.gestureBindings, notify=displayModeChanged)
                gestureActions = Property(list, lambda self: self._controller.gestureActions, notify=displayModeChanged)
                gestureZones = Property(list, lambda self: self._controller.gestureZones, notify=displayModeChanged)

                @Slot(str, str, int, str, result=bool)
                def saveGesture(self, name, zone, fingers, action):
                    result = self._service.execute(
                        "gestures.save",
                        {"name": name, "zone": zone, "fingers": fingers, "action": action},
                        "desktop",
                    )
                    self.displayModeChanged.emit()
                    return result["ok"]

                def setDisplayTarget(self, name):
                    self._service.execute("display.target", {"target": name}, "desktop")
                    self.displayModeChanged.emit()
                sunshineStatus = Property(str, _get_sunshine_status, _set_sunshine_status, notify=sunshineStatusChanged)
                lastError = Property(str, _get_last_error, _set_last_error, notify=lastErrorChanged)
                telemetryChanged = Signal()
                hostAddress = Property(str, lambda self: self._controller.host_address, notify=connectionsChanged)
                telemetrySummary = Property(str, lambda self: self._controller.telemetry_summary, notify=telemetryChanged)
                telemetryTarget = Property(str, lambda self: self._controller.telemetry_target, notify=telemetryChanged)
                telemetryRows = Property(list, lambda self: self._controller.telemetryRows, notify=telemetryChanged)
                hotspotView = Property("QVariantMap", lambda self: self._controller.hotspotView, notify=telemetryChanged)

                @Slot(result=str)
                def exportTelemetry(self):
                    return self._controller.exportTelemetryCsv()

                @Slot()
                def refreshHotspot(self):
                    self._controller.refreshHotspot()
                    self.telemetryChanged.emit()

                @Slot(str, int, int, str, bool, int, result=str)
                def saveHotspot(self, band, channel, width, security, hidden, txpower):
                    result = self._service.execute(
                        "hotspot.save",
                        {"band": band, "channel": channel, "width": width,
                         "security": security, "hidden": hidden, "txpower": txpower},
                        "desktop",
                    )
                    self.telemetryChanged.emit()
                    return str(result.get("data") or result.get("error") or "")
                
                # Environment properties
                environmentSummary = Property(str, lambda self: self._controller.environment_summary, notify=environmentChanged)
                warnings = Property(list, lambda self: self._controller.warnings, notify=environmentChanged)
                
                # Profile properties
                currentProfileId = Property(str, lambda self: self._controller.current_profile_id, notify=profilesChanged)
                profileDisplayName = Property(str, lambda self: self._controller.profile_display_name, notify=profilesChanged)
                profileDisplayNames = Property(dict, lambda self: self._controller.profile_display_names, notify=profilesChanged)
                profileToggles = Property(dict, lambda self: self._controller.profile_toggles, notify=profilesChanged)
                profileMinTargetPx = Property(int, lambda self: self._controller.profile_min_target_px, notify=profilesChanged)
                profileSafeInsets = Property(dict, lambda self: self._controller.profile_safe_insets, notify=profilesChanged)

                @Slot(str)
                def selectConnection(self, interface):
                    self._service.execute("connection.select", {"interface": interface}, "desktop")
                    self.connectionsChanged.emit()

                @Slot(str)
                def setTelemetryTarget(self, target):
                    self._service.execute("telemetry.target", {"target": target}, "desktop")
                    self.telemetryChanged.emit()

                @Slot()
                def refresh(self):
                    # The probe shells out for most of a second; it runs on a worker and
                    # the result is applied here, on the UI thread, via a queued signal.
                    # Same slot, same behaviour for QML - it just no longer blocks.
                    if not self._controller.refresh_async(self._refreshReady.emit):
                        if self._controller.runner:
                            self._publish_refresh()

                def _apply_probe(self, result):
                    self._controller.apply_refresh(result)
                    self._publish_refresh()

                def _publish_refresh(self):
                    # The controller updates its own attributes directly, so the view is
                    # told explicitly; without this the UI never re-reads anything.
                    self.connectionsChanged.emit()
                    self.streamLiveChanged.emit()
                    self.displayModeChanged.emit()
                    self.sunshineStatusChanged.emit()
                    self.lastErrorChanged.emit()
                    self.profilesChanged.emit()
                    # Refresh must also refresh what the telemetry and connections cards
                    # read, or the button appears dead to every panel but the display one.
                    self.telemetryChanged.emit()

                @Slot()
                def refreshEnvironment(self):
                    self._controller.refresh_environment()
                    self.environmentChanged.emit()

                @Slot(str)
                def setDisplayMode(self, name):
                    self._service.execute("display.mode", {"mode": name}, "desktop")
                    self.displayModeChanged.emit()

                @Slot()
                def startStream(self):
                    self._service.execute("stream.start", {}, "desktop")
                    self.streamLiveChanged.emit()

                @Slot()
                def stopStream(self):
                    self._service.execute("stream.stop", {}, "desktop")
                    self.streamLiveChanged.emit()

                @Slot(str)
                def copyToClipboard(self, text):
                    self._controller.copy_to_clipboard(text)

                @Slot(str)
                def setProfile(self, profile_id):
                    self._service.execute("profile.select", {"id": profile_id}, "desktop")
                    self.profilesChanged.emit()

                @Slot(str, bool)
                def setToggle(self, toggle_name, enabled):
                    self._service.execute("profile.toggle", {"name": toggle_name, "enabled": enabled}, "desktop")
                    self.profilesChanged.emit()


                # ---------------------------------------------------------- theme
                def _theme_map(self):
                    return self._theme.resolve().to_map()

                theme = Property("QVariantMap", _theme_map, notify=themeChanged)
                themes = Property(list, lambda self: self._theme.available(), notify=themeChanged)
                themeId = Property(str, lambda self: self._theme.selection, notify=themeChanged)
                themeDir = Property(str, lambda self: self._theme.theme_dir, notify=themeChanged)
                configDir = Property(str, lambda self: __import__("os").path.expanduser("~/.config/sunbeam"),
                                     notify=themeChanged)

                @Slot(str)
                def setTheme(self, theme_id):
                    result = self._service.execute("theme.select", {"id": theme_id}, "desktop")
                    if result["ok"]:
                        self.themeChanged.emit()

                @Slot(str, result=str)
                def importTheme(self, url):
                    """Copy a theme file in. Returns an error message, or '' on success."""
                    from app.core.theme import ThemeError
                    path = url.replace("file://", "")
                    try:
                        self._theme.import_file(path)
                    except (ThemeError, OSError, ValueError, json.JSONDecodeError) as exc:
                        return str(exc)
                    self.themeChanged.emit()
                    return ""

                @Slot(str)
                def deleteTheme(self, theme_id):
                    if self._theme.delete(theme_id):
                        self.themeChanged.emit()

                @Slot()
                def openThemesFolder(self):
                    import os
                    os.makedirs(self._theme.theme_dir, exist_ok=True)
                    self._controller.open_path(self._theme.theme_dir)

                @Slot()
                def createExampleTheme(self):
                    import os
                    os.makedirs(self._theme.theme_dir, exist_ok=True)
                    target = os.path.join(self._theme.theme_dir, "my-theme.json")
                    with open(target, "w") as handle:
                        handle.write(self._theme.export_example())
                    self._controller.open_path(target)
                    self.themeChanged.emit()

                # ------------------------------------------------------- sunshine
                sunshineRows = Property(list, lambda self: self._sun.snapshot(), notify=sunSettingsChanged)
                pairingRequests = Property(list, lambda self: self._pairing_requests(),
                                           notify=sunSettingsChanged)
                pairedClients = Property(list, lambda self: self._paired_clients(),
                                          notify=sunSettingsChanged)
                sunshineConfigPath = Property(str, lambda self: self._sun.config_path, notify=sunSettingsChanged)
                helperAvailable = Property(bool, lambda self: self._controller.helper_available(),
                                           notify=sunSettingsChanged)

                def _pairing_requests(self):
                    """Pairing sessions Sunshine is holding, with the link they came from.

                    Sunshine never prints the PIN — the client generates it — so the app
                    can only tell you who is asking and take the digits. Cached briefly
                    because the UI repaints often and this is an HTTP call to Sunshine.
                    """
                    import time as _time
                    cache = getattr(self, "_pair_cache", (0.0, []))
                    if _time.time() - cache[0] < 2.0:
                        return cache[1]
                    rows = []
                    try:
                        for row in self._service.pairing().pairings():
                            address = row.get("address", "")
                            rows.append({"name": row.get("name", ""), "address": address,
                                         "id": row.get("id", ""),
                                         "link": self._service.trusted_link(address)})
                    except Exception:
                        rows = []
                    self._pair_cache = (_time.time(), rows)
                    return rows

                def _paired_clients(self):
                    names = []
                    try:
                        names = self._service.pairing().clients()
                    except Exception:
                        names = []
                    return names or self._sun.paired_clients()

                @Slot(result=str)
                def clearPairingSession(self):
                    result = self._service.execute("pairing.clear", {}, "desktop")
                    self.sunSettingsChanged.emit()
                    return "" if result["ok"] else (result.get("error") or "could not clear")

                @Slot(str, str, result=str)
                def submitPairingPin(self, pin, name):
                    result = self._service.execute(
                        "pairing.pin", {"pin": pin, "name": name}, "desktop")
                    self.sunSettingsChanged.emit()
                    return "" if result["ok"] else (result.get("error") or "pairing failed")

                @Slot(str, str, result=str)
                def saveSunSetting(self, key, value):
                    result = self._service.execute("sunshine.set", {"key": key, "value": value}, "desktop")
                    self.sunSettingsChanged.emit()
                    return result.get("data") if result["ok"] else (result.get("error") or "")

                @Slot(str)
                def resetSunSetting(self, key):
                    self._sun.reset(key)
                    self.sunSettingsChanged.emit()

                @Slot()
                def refreshSunshine(self):
                    self.sunSettingsChanged.emit()

                @Slot()
                def restartSunshine(self):
                    self._controller.restart_sunshine()
                    self.sunshineStatusChanged.emit()
                    self.sunSettingsChanged.emit()

                # ------------------------------------------------- hotspot/automation
                hotspotStatus = Property("QVariantMap", lambda self: self._state().get("hotspot_status", {}),
                                         notify=telemetryChanged)
                automationRules = Property(list, lambda self: self._state().get("automation", []),
                                           notify=telemetryChanged)
                speedSummary = Property("QVariantMap", lambda self: self._state().get("speed", {}),
                                        notify=telemetryChanged)

                @Slot(str, str, int, int, str, result=str)
                def enableHotspot(self, ssid, band, channel, width, password):
                    result = self._service.execute("hotspot.enable", {
                        "ssid": ssid, "band": band, "channel": channel,
                        "width": width, "password": password}, "desktop")
                    self.telemetryChanged.emit()
                    if not result["ok"]:
                        return result.get("error") or "could not start the hotspot"
                    return ""

                @Slot()
                def disableHotspot(self):
                    self._service.execute("hotspot.disable", {}, "desktop")
                    self.telemetryChanged.emit()

                @Slot(str, bool)
                def setAutomationEnabled(self, rule_id, enabled):
                    rules = self._state().get("automation", [])
                    rule = next((r for r in rules if r.get("id") == rule_id), None)
                    if rule is None:
                        return
                    rule["enabled"] = enabled
                    self._service.execute("automation.set", rule, "desktop")
                    self.telemetryChanged.emit()

                connectionMatrix = Property(list, lambda self: self._service.connections(),
                                            notify=telemetryChanged)
                sharedHotspot = Property("QVariantMap", lambda self: self._state().get("shared_hotspot", {}),
                                         notify=telemetryChanged)

                @Slot(str, str, result=str)
                def startSharedHotspot(self, ssid, password):
                    result = self._service.execute("hotspot.shared_enable",
                                                   {"ssid": ssid, "password": password}, "desktop")
                    self.telemetryChanged.emit()
                    if not result["ok"]:
                        return result.get("error") or "could not start the shared hotspot"
                    data = result.get("data") or {}
                    if not data.get("active"):
                        return data.get("error") or "could not start the shared hotspot"
                    return ""

                @Slot()
                def stopSharedHotspot(self):
                    self._service.execute("hotspot.shared_disable", {}, "desktop")
                    self.telemetryChanged.emit()

                # Deep link: SUNBEAM_PAGE=3 opens straight to Pairing.
                startPage = Property(int, lambda self: max(0, min(7, int(os.environ.get("SUNBEAM_PAGE", "0") or 0))),
                                     constant=True)

                remoteUrl = Property(str, lambda self: self._remote.url if self._remote.running else "",
                                     notify=themeChanged)
                remoteCode = Property(str, lambda self: self._remote.pairing_code, notify=themeChanged)
                remoteRunning = Property(bool, lambda self: self._remote.running, notify=themeChanged)
                remoteAlternates = Property(list, lambda self: self._remote.alternate_urls, notify=themeChanged)
                remoteError = Property(str, lambda self: self._remote.error, notify=themeChanged)
                remoteClients = Property(list, lambda self: self._remote.clients(), notify=themeChanged)

                @Slot()
                def rotateRemoteCode(self):
                    self._remote.rotate_code()
                    self.themeChanged.emit()

                @Slot(str)
                def revokeRemoteClient(self, client_id):
                    self._service.execute("remote.revoke", {"id": client_id}, "desktop")
                    self.themeChanged.emit()

                @Slot()
                def openSunshineLog(self):
                    self._controller.open_path(self._sun.log_path)

            qml_controller = QMLController(controller)
        else:
            qml_controller = controller

        # Create QML engine
        engine = QQmlApplicationEngine()

        # Set controller as context property for QML access.
        # The wrapper must be kept alive: a context property alone does not own the
        # object, and Python would collect it, leaving QML holding null.
        if isinstance(qml_controller, QObject):
            qml_controller.setParent(engine)
        engine._controller_ref = qml_controller
        engine.rootContext().setContextProperty("controller", qml_controller)

        # Load QML file
        qml_file = Path(__file__).parent / "main.qml"
        engine.load(str(qml_file))

        if not engine.rootObjects():
            raise RuntimeError("Failed to load QML file")

        return engine

    except ImportError as e:
        raise RuntimeError(
            f"PySide6 not installed or missing component: {e}"
        ) from e


def _install_panel_safety(app):
    """Restore a dark panel at startup, on quit, and on SIGTERM/SIGINT."""
    import signal

    from app.core import connectors

    def restore():
        try:
            connectors.restore_panel()
        except Exception:  # never block exit on the safety net
            pass

    restore()
    app.aboutToQuit.connect(restore)
    # Python only runs signal handlers when the interpreter gets control, which a
    # Qt event loop never gives it on its own.
    from PySide6.QtCore import QTimer

    wake = QTimer(app)
    wake.start(500)
    wake.timeout.connect(lambda: None)
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        try:
            signal.signal(sig, lambda *_: app.quit())
        except (ValueError, OSError):
            pass


def main():
    """Main entry point for the application."""
    # `sunbeam doctor` is deliberately handled before any Qt import: it has to work
    # over SSH and in a TTY-less bug report, where there is no display at all.
    if len(sys.argv) > 1 and sys.argv[1] == "doctor":
        from app.core.doctor import main as doctor_main

        sys.exit(doctor_main(sys.argv[2:]))

    # Handle --self-check CLI flag (no GUI needed)
    if "--self-check" in sys.argv:
        try:
            from app.core.environment import probe_environment, render_text_report, required_tools_for
            
            report = probe_environment()
            print(render_text_report(report))
            
            # Check if all required tools for 'streaming' and 'display' are available
            required_tools = set(required_tools_for("streaming") + required_tools_for("display"))
            missing_tools = []
            for tool_name in required_tools:
                tool_status = report.tools.get(tool_name)
                if tool_status is None or not tool_status.available:
                    missing_tools.append(tool_name)
            
            if missing_tools:
                print(f"\n⚠ Missing required tools: {', '.join(missing_tools)}", file=sys.stderr)
                sys.exit(1)
            else:
                print("\n✓ All required tools are available.", file=sys.stdout)
                sys.exit(0)
        except Exception as e:
            print(f"Self-check failed: {e}", file=sys.stderr)
            sys.exit(1)
    
    # Normal GUI mode
    try:
        from PySide6.QtGui import QGuiApplication

        app = QGuiApplication(sys.argv)
        engine = build_engine()
        _install_panel_safety(app)

        sys.exit(app.exec())

    except RuntimeError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
