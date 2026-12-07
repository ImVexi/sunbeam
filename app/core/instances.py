"""Extra Sunshine fork instances, one per additional client (multi-client, architecture B).

Everything is off until `add()` is called: constructing the manager and calling `list()`
or `snapshot()` performs no write and starts nothing. Each slot ``n`` (1..max) gets:

* a systemd user unit instance ``sunshine-sunbeam@n.service`` from the template unit;
* ``~/.config/sunshine-sunbeam/<n>/sunshine.conf`` with ``port = 47989 + 100*n``,
  ``sunshine_name = <host>-<n>``, ``output_name = Sunbeam-<n>``, strict output capture,
  its own events socket and its own prep/undo commands calling ``vdisplay --name``;
* its own appdata (``<n>/appdata/sunshine``) so pairing state, portal token and
  ``display_device.state`` never race the main instance.

Pairing: Sunshine keeps paired clients in ``sunshine_state.json`` under
``root.named_devices`` (list of {name, uuid, cert}). `copy_pairing()` copies that list so
the new instance accepts already-paired devices; see docs/MULTI-CLIENT.md for the limits.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional, Tuple

from app.core import displays as displays_mod
from app.core import layout as layout_mod

BASE_PORT = 47989
PORT_STEP = 100
DEFAULT_MAX = 3
UNIT_TEMPLATE = "sunshine-sunbeam@.service"
# (name, offset, proto): the fixed GameStream offsets from the base port (P6 §1.4).
PORT_MAP = (("https", -5, "tcp"), ("http", 0, "tcp"), ("web", 1, "tcp"), ("video", 9, "udp"),
            ("control", 10, "udp"), ("audio", 11, "udp"), ("rtsp", 21, "tcp"))
# Encoder/capture keys inherited from the main config. Identity, ports, outputs and
# prep commands are deliberately not copied.
INHERIT_KEYS = ("capture", "encoder", "adapter_name", "hevc_mode", "av1_mode", "qp", "fps",
                "min_threads", "sw_preset", "sw_tune", "nv_preset", "nv_tune", "nv_rc",
                "vaapi_strict_rc_buffer", "amd_usage", "amd_rc", "amd_quality",
                "gamepad", "keyboard", "mouse", "audio_sink", "stream_audio", "channels",
                "minimum_fps_target", "fec_percentage", "lan_encryption_mode")
Runner = Callable[[List[str]], Tuple[int, str]]


class InstanceError(ValueError):
    pass


def slot_base_port(slot: int) -> int:
    return BASE_PORT + PORT_STEP * int(slot)


def slot_ports(slot: int) -> Dict[str, int]:
    base = slot_base_port(slot)
    out = {"base": base}
    out.update({name: base + off for name, off, _ in PORT_MAP})
    return out


def slot_ports_proto(slot: int) -> List[Tuple[int, str]]:
    base = slot_base_port(slot)
    return [(base + off, proto) for _, off, proto in PORT_MAP]


def parse_ss_ports(text: str) -> set:
    """Local ports from `ss -tulnH` output (any address form, v4/v6/[::]/*)."""
    ports = set()
    for line in text.splitlines():
        cols = line.split()
        if len(cols) < 5:
            continue
        m = re.search(r":(\d+)$", cols[4])
        if m:
            ports.add(int(m.group(1)))
    return ports


def sunshine_password_hash(password: str, salt: str) -> str:
    """Sunshine's stored web password: sha256(password + salt), hex of the digest bytes in
    REVERSE order, uppercase (util::hex(hash, rev=false) in the fork prints the array backwards;
    verified against `sunshine --creds`)."""
    return hashlib.sha256((password + salt).encode()).digest()[::-1].hex().upper()


def find_overlaps(outputs) -> List[Tuple[str, str]]:
    """Pairs of enabled outputs whose logical rectangles overlap (touching is fine)."""
    boxes = []
    for o in outputs or []:
        if not o.get("enabled", True) or not o.get("connected", True):
            continue
        try:
            box = (str(o["name"]), int(o["x"]), int(o["y"]), int(o["width"]), int(o["height"]))
        except (KeyError, TypeError, ValueError):
            continue
        if box[3] <= 0 or box[4] <= 0:      # a placeholder row for an output with no mode
            continue
        boxes.append(box)
    bad = []
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            if a[1] < b[1] + b[3] and b[1] < a[1] + a[3] and a[2] < b[2] + b[4] and b[2] < a[2] + a[4]:
                bad.append((a[0], b[0]))
    return bad


def find_detached(outputs) -> List[str]:
    """Enabled outputs that neither touch nor overlap any other enabled output (a gap of
    dead desktop, or parked far away, where the pointer can never reach them)."""
    boxes = []
    for o in outputs or []:
        if not o.get("enabled", True) or not o.get("connected", True):
            continue
        try:
            box = (str(o["name"]), int(o["x"]), int(o["y"]), int(o["width"]), int(o["height"]))
        except (KeyError, TypeError, ValueError):
            continue
        if box[3] <= 0 or box[4] <= 0:      # a placeholder row for an output with no mode
            continue
        boxes.append(box)
    lone = []
    if len(boxes) < 2:
        return lone
    gap = 4        # 1 px rounding between kscreen's JSON and text output is not a hole
    for a in boxes:
        if not any(not (a[1] > b[1] + b[3] + gap or b[1] > a[1] + a[3] + gap
                        or a[2] > b[2] + b[4] + gap or b[2] > a[2] + a[4] + gap)
                   for b in boxes if b is not a):
            lone.append(a[0])
    return lone


def _default_run(argv: List[str]) -> Tuple[int, str]:
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=30)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.SubprocessError) as error:
        return 127, str(error)


def parse_conf(text: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def second_screen_name(hostname: str, slot: int) -> str:
    """The name a second-screen instance publishes to Moonlight.

    A bare ``<host>-1`` sat one digit from the main host, and Sunshine adds " #2"
    to whichever instance registers second, so the two entries could not be told
    apart in Moonlight's list - picking the wrong one mirrored the first device.
    """
    # Dashes only: Sunshine sanitises the mDNS instance name by dropping anything that
    # is not alphanumeric or a dash, so brackets or spaces would be cut off there.
    return f"{hostname}-second-screen-{int(slot)}"


def render_conf(slot: int, main_conf: Dict[str, str], *, hostname: str, runtime_dir: str,
                base_dir: str, vdisplay: str = "vdisplay", position: str = "right") -> str:
    """The sunshine.conf text for one extra instance."""
    name = f"Sunbeam-{slot}"
    lines = ["# Generated by Sunbeam (app/core/instances.py). Edits are overwritten on `add`.",
             f"port = {slot_base_port(slot)}",
             f"sunshine_name = {second_screen_name(hostname, slot)}",
             f"output_name = Virtual-{name}",
             "sunbeam_strict_output = true",
             f"sunbeam_events_socket = {runtime_dir}/sunshine-sunbeam-{slot}.sock",
             f"file_state = {base_dir}/{slot}/appdata/sunshine_state.json",
             # Two instances would fight over the same router mappings.
             "upnp = off"]
    for key in INHERIT_KEYS:
        if key in main_conf and main_conf[key] != "":
            lines.append(f"{key} = {main_conf[key]}")
    # The output exists only while a client streams: prep creates it (sized to the client),
    # undo removes it on disconnect, so no window can be stranded on an invisible screen.
    # Safe for a running instance because the Sunbeam Sunshine fork only enforces
    # sunbeam_strict_output past its startup encoder probe; the unit's ExecStopPost still
    # removes the output if the instance dies mid-session.
    prep = [{"do": f"{vdisplay} start --name {name} --position {position}",
             "undo": f"{vdisplay} stop --name {name}", "elevated": False}]
    lines.append("global_prep_cmd = " + json.dumps(prep, separators=(",", ":")))
    return "\n".join(lines) + "\n"


def _atomic_write(path: Path, text: str, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-")
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class InstanceManager:
    def __init__(self, *, base_dir: str = "", main_conf: str = "", main_state: str = "",
                 unit_dir: str = "", template: str = "", run: Optional[Runner] = None,
                 ss: Optional[Callable[[], str]] = None, max_instances: Optional[int] = None,
                 hostname: str = "", runtime_dir: str = "", vdisplay: str = "",
                 sunshine_bin: str = "", events_factory: Optional[Callable[[str], object]] = None,
                 panel_size: Optional[Callable[[], Tuple[int, int]]] = None,
                 panel_enabled: Optional[Callable[[], bool]] = None,
                 creds_dir: str = "") -> None:
        home = os.path.expanduser("~")
        cfg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
        self.base_dir = Path(base_dir or os.path.join(cfg, "sunshine-sunbeam"))
        self.main_conf = Path(main_conf or os.path.join(cfg, "sunshine", "sunshine.conf"))
        self.main_state = Path(main_state or os.path.join(cfg, "sunshine", "sunshine_state.json"))
        self.unit_dir = Path(unit_dir or os.path.join(cfg, "systemd", "user"))
        self.template = Path(template or Path(__file__).resolve().parents[2]
                             / "packaging" / "systemd" / UNIT_TEMPLATE)
        self._run = run or _default_run
        self._panel_enabled_probe = panel_enabled
        self._ss = ss or self._default_ss
        self._max_arg = max_instances
        self.hostname = hostname or socket.gethostname().split(".")[0]
        self.runtime_dir = runtime_dir or os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
        self.vdisplay = vdisplay or os.path.join(home, ".local", "bin", "vdisplay")
        self.sunshine_bin = sunshine_bin or shutil.which("sunshine") or "/usr/bin/sunshine"
        self._events_factory = events_factory
        self._events: Dict[int, object] = {}
        self._panel_size = panel_size
        self.registry_path = self.base_dir / "instances.json"
        self.creds_dir = Path(creds_dir or os.path.join(cfg, "sunbeam"))
        self._addr_cache: Tuple[float, List[dict]] = (0.0, [])
        self._why_cache: Dict[int, Tuple[float, str]] = {}

    # -- registry --------------------------------------------------------------
    def _load(self) -> dict:
        try:
            data = json.loads(self.registry_path.read_text())
            if isinstance(data, dict):
                data.setdefault("slots", {})
                return data
        except (OSError, ValueError):
            pass
        return {"slots": {}}

    def _save(self, data: dict) -> None:
        _atomic_write(self.registry_path, json.dumps(data, indent=2, sort_keys=True) + "\n")

    @property
    def max_instances(self) -> int:
        if self._max_arg is not None:
            return max(0, int(self._max_arg))
        try:
            return max(0, int(self._load().get("max", DEFAULT_MAX)))
        except (TypeError, ValueError):
            return DEFAULT_MAX

    def set_max(self, n: int) -> None:
        data = self._load()
        data["max"] = max(0, int(n))
        self._save(data)

    # -- ports -------------------------------------------------------------------
    @staticmethod
    def _default_ss() -> str:
        return _default_run(["ss", "-tulnH"])[1]

    def busy_ports(self) -> set:
        return parse_ss_ports(self._ss())

    def clashes(self, slot: int, busy: Optional[set] = None, *, ignore_own: bool = False) -> List[int]:
        busy = self.busy_ports() if busy is None else busy
        return sorted(p for p, _ in slot_ports_proto(slot) if p in busy)

    def allocate_slot(self, wanted: Optional[int] = None) -> int:
        data = self._load()
        used = {int(k) for k in data["slots"]}
        busy = self.busy_ports()
        cands = [wanted] if wanted else range(1, self.max_instances + 1)
        for n in cands:
            if n is None or n < 1 or n > self.max_instances:
                raise InstanceError(f"slot must be 1..{self.max_instances}")
            if n in used:
                if wanted:
                    raise InstanceError(f"slot {n} already exists")
                continue
            clash = self.clashes(n, busy)
            if clash:
                if wanted:
                    raise InstanceError(f"slot {n}: ports in use: {clash}")
                continue
            return n
        raise InstanceError("no free slot (limit reached or ports in use)")

    # -- unit / config ---------------------------------------------------------------
    def unit(self, slot: int) -> str:
        return f"sunshine-sunbeam@{int(slot)}.service"

    def conf_path(self, slot: int) -> Path:
        return self.base_dir / str(int(slot)) / "sunshine.conf"

    def state_path(self, slot: int) -> Path:
        return self.base_dir / str(int(slot)) / "appdata" / "sunshine_state.json"

    def log_path(self, slot: int) -> Path:
        return self.base_dir / str(int(slot)) / "appdata" / "sunshine" / "sunshine.log"

    def creds_path(self, slot: int) -> Path:
        return self.creds_dir / f"sunshine-web-slot{int(slot)}.json"

    def web_url(self, slot: int) -> str:
        return f"https://127.0.0.1:{slot_ports(slot)['web']}"

    def sunshine_name(self, slot: int) -> str:
        return second_screen_name(self.hostname, slot)

    def event_socket(self, slot: int) -> str:
        return f"{self.runtime_dir}/sunshine-sunbeam-{int(slot)}.sock"

    def _systemctl(self, *args: str) -> Tuple[int, str]:
        return self._run(["systemctl", "--user", *args])

    def _install_unit(self) -> None:
        try:
            text = self.template.read_text()
        except OSError as error:
            raise InstanceError(f"unit template missing: {self.template} ({error})")
        _atomic_write(self.unit_dir / UNIT_TEMPLATE, text.replace("@SUNSHINE_BIN@", self.sunshine_bin), 0o644)
        self._systemctl("daemon-reload")

    def _main_conf(self) -> Dict[str, str]:
        try:
            return parse_conf(self.main_conf.read_text())
        except OSError:
            return {}

    def write_conf(self, slot: int, position: str = "right") -> Path:
        text = render_conf(slot, self._main_conf(), hostname=self.hostname,
                           runtime_dir=self.runtime_dir, base_dir=str(self.base_dir),
                           vdisplay=self.vdisplay, position=position)
        path = self.conf_path(slot)
        _atomic_write(path, text)
        (path.parent / "appdata" / "sunshine").mkdir(parents=True, exist_ok=True)
        return path

    # -- pairing -----------------------------------------------------------------------
    def copy_pairing(self, slot: int) -> int:
        """Copy the main instance's paired clients into slot's state. Returns the count.

        Only ``root.named_devices`` is copied (what the server checks incoming client
        certificates against). The server identity (uniqueid, credentials/) is NOT
        copied, so Moonlight still lists the new instance as a separate host.
        """
        try:
            src = json.loads(self.main_state.read_text())
        except (OSError, ValueError):
            return 0
        devices = (src.get("root") or {}).get("named_devices") or []
        dst_path = self.base_dir / str(int(slot)) / "appdata" / "sunshine_state.json"
        try:
            dst = json.loads(dst_path.read_text())
        except (OSError, ValueError):
            dst = {}
        have = {d.get("uuid") for d in dst.setdefault("root", {}).setdefault("named_devices", [])}
        for d in devices:
            if d.get("uuid") not in have:
                dst["root"]["named_devices"].append(d)
        _atomic_write(dst_path, json.dumps(dst, indent=2))
        return len(dst["root"]["named_devices"])

    # -- web login -----------------------------------------------------------------------
    def ensure_web_credentials(self, slot: int) -> dict:
        """Give the slot's Sunshine a web login Sunbeam knows, before the slot starts.

        A fresh Sunshine has no web login, and its pairing API answers nothing without
        one. Sunshine keeps the login at the top level of ``sunshine_state.json``
        (``username``, ``salt``, ``password`` = see :func:`sunshine_password_hash`). If the
        main instance's login is known to Sunbeam (``sunshine-web.json``) the slot gets the
        same user and password; otherwise a random password is generated. Either way the
        pair is saved 0600 in ``sunshine-web-slot<n>.json`` for the pairing watcher.
        """
        n = int(slot)
        user, password = "admin", ""
        try:
            main = json.loads((self.creds_dir / "sunshine-web.json").read_text())
            user = str(main.get("username") or "admin")
            password = str(main.get("password") or "")
        except (OSError, ValueError):
            pass
        if not password:
            try:
                mine = json.loads(self.creds_path(n).read_text())
                user, password = str(mine.get("username") or "admin"), str(mine.get("password") or "")
            except (OSError, ValueError):
                pass
        generated = not password
        if generated:
            password = secrets.token_urlsafe(15)
        salt = secrets.token_hex(8).upper()
        digest = sunshine_password_hash(password, salt)
        path = self.state_path(n)
        try:
            state = json.loads(path.read_text())
        except (OSError, ValueError):
            state = {}
        state.update({"username": user, "salt": salt, "password": digest})
        _atomic_write(path, json.dumps(state, indent=2))
        _atomic_write(self.creds_path(n), json.dumps({"username": user, "password": password}))
        return {"username": user, "generated": generated}

    # -- lifecycle -----------------------------------------------------------------------
    def add(self, slot: Optional[int] = None, position: str = "right",
            copy_pairing: bool = False, start: bool = True) -> dict:
        if position not in layout_mod.SIDES:
            raise InstanceError(f"position must be one of {layout_mod.SIDES}")
        n = self.allocate_slot(slot)
        self._install_unit()
        self.write_conf(n, position)
        paired = self.copy_pairing(n) if copy_pairing else 0
        self.ensure_web_credentials(n)
        data = self._load()
        data["slots"][str(n)] = {"position": position, "paired_copied": paired}
        self._save(data)
        if start:
            rc, out = self._systemctl("enable", "--now", self.unit(n))
            if rc != 0:
                raise InstanceError(f"systemctl start failed: {out.strip()[:200]}")
        return self._row(n, data["slots"][str(n)])

    def remove(self, slot: int, purge: bool = False) -> dict:
        n = int(slot)
        data = self._load()
        if str(n) not in data["slots"]:
            raise InstanceError(f"slot {n} does not exist")
        self._systemctl("disable", "--now", self.unit(n))
        # The unit's ExecStopPost removes the output; do it here too, for this name only.
        self._run([self.vdisplay, "stop", "--name", f"Sunbeam-{n}"])
        data["slots"].pop(str(n), None)
        self._save(data)
        ev = self._events.pop(n, None)
        if ev is not None and hasattr(ev, "stop"):
            ev.stop()
        if purge:
            shutil.rmtree(self.base_dir / str(n), ignore_errors=True)
            try:
                self.creds_path(n).unlink()
            except OSError:
                pass
        return {"slot": n, "removed": True, "purged": bool(purge)}

    def reconcile(self) -> List[dict]:
        """Bring every registered slot back after a reboot or a Sunbeam restart.

        The unit is enabled by `add`, so systemd normally starts it with the graphical
        session; this covers the cases where it did not (failed, stopped, template or
        config missing after an update). Never restarts a slot that is already running.
        """
        slots = self._load()["slots"]
        if not slots:
            return []
        out = []
        try:
            installed = (self.unit_dir / UNIT_TEMPLATE).read_text()
        except OSError:
            installed = ""
        wanted = ""
        try:
            wanted = self.template.read_text().replace("@SUNSHINE_BIN@", self.sunshine_bin)
        except OSError:
            pass
        if wanted and installed != wanted:
            self._install_unit()
        for key, meta in sorted(slots.items(), key=lambda kv: int(kv[0])):
            n = int(key)
            if not self.conf_path(n).exists():
                self.write_conf(n, meta.get("position", "right"))
            else:
                # Older confs had an empty undo (the output lived as long as the unit).
                # Refresh them once so the output goes away on disconnect; the unit is
                # restarted below because Sunshine only reads its conf at startup.
                try:
                    old = self.conf_path(n).read_text()
                except OSError:
                    old = ""
                if '"undo":""' in old and "global_prep_cmd" in old:
                    self.write_conf(n, meta.get("position", "right"))
                    self._systemctl("restart", self.unit(n))
            if not self.creds_path(n).exists():
                self.ensure_web_credentials(n)
            rc, _ = self._systemctl("is-active", "--quiet", self.unit(n))
            if rc != 0:
                self._systemctl("enable", "--now", self.unit(n))
            out.append({"slot": n, "was_active": rc == 0})
        return out

    # -- views ------------------------------------------------------------------------------
    def _events_for(self, n: int):
        if self._events_factory is None:
            return None
        if n not in self._events:
            self._events[n] = self._events_factory(self.event_socket(n))
        return self._events[n]

    def _addresses(self) -> List[dict]:
        """This machine's IPv4 addresses with a plain label (cached 10 s)."""
        if time.time() - self._addr_cache[0] < 10:
            return self._addr_cache[1]
        rows: List[dict] = []
        try:
            _, out = self._run(["ip", "-4", "-o", "addr", "show"])
        except Exception:
            out = ""
        for line in (out or "").splitlines():
            parts = line.split()
            if len(parts) < 4 or parts[2] != "inet":
                continue
            dev, ip = parts[1], parts[3].split("/")[0]
            if ip.startswith("127.") or dev.startswith(("docker", "br-", "veth", "virbr", "tailscale")):
                continue
            label = ("USB cable" if dev.startswith("usb")
                     else "Hotspot" if dev.startswith(("wlan", "wlp")) and ip.startswith("10.42.")
                     else "Home network")
            rows.append({"label": label, "interface": dev, "ip": ip})
        self._addr_cache = (time.time(), rows)
        return rows

    def _why(self, n: int) -> str:
        """Why a slot is not running: the last error line from its own journal."""
        cached = self._why_cache.get(n)
        if cached and time.time() - cached[0] < 8:
            return cached[1]
        try:
            _, out = self._run(["journalctl", "--user", "-u", self.unit(n), "-n", "12",
                                "-o", "cat", "--no-pager"])
        except Exception:
            out = ""
        lines = [ln.strip() for ln in (out or "").splitlines() if ln.strip()]
        pick = next((ln for ln in reversed(lines)
                     if re.search(r"fatal|error|fail|cannot|unable", ln, re.I)), lines[-1] if lines else "")
        pick = re.sub(r"^\[[^\]]*\]:?\s*", "", pick)[:160]
        self._why_cache[n] = (time.time(), pick)
        return pick

    def _row(self, n: int, meta: dict) -> dict:
        rc, state_out = self._systemctl("is-active", self.unit(n))
        unit_state = (state_out or "").strip().splitlines()[0] if (state_out or "").strip() else (
            "active" if rc == 0 else "inactive")
        client, mode = "", ""
        ev = self._events_for(n)
        if ev is not None:
            sess = (ev.snapshot() or {}).get("session") if hasattr(ev, "snapshot") else None
            if sess:
                client = str(sess.get("client") or "")
                if sess.get("width") and sess.get("height"):
                    mode = f"{sess['width']}x{sess['height']}" + (f"@{sess['fps']}" if sess.get("fps") else "")
        ports = slot_ports(n)
        reason = ""
        if rc != 0:
            state = "starting" if unit_state in ("activating", "reloading") else "error"
            if state == "error":
                reason = self._why(n) or ("the service is not running" if unit_state != "failed"
                                           else "the service failed to start")
        elif ports["web"] not in self.busy_ports():
            state = "starting"
        else:
            state = "connected" if client else "waiting"
        xy = meta.get("xy")
        return {"slot": n, "unit": self.unit(n), "ports": ports, "active": rc == 0,
                "client": client, "mode": mode or meta.get("mode", ""), "output": f"Sunbeam-{n}",
                "position": meta.get("position", "right"), "xy": xy,
                "name": self.sunshine_name(n), "state": state, "reason": reason,
                "unit_state": unit_state, "addresses": [
                    dict(a, port=ports["http"], text=f"{a['ip']}:{ports['http']}")
                    for a in self._addresses()]}

    def list(self) -> List[dict]:
        slots = self._load()["slots"]
        return [self._row(int(k), v) for k, v in sorted(slots.items(), key=lambda kv: int(kv[0]))]

    # -- layout --------------------------------------------------------------------------------
    def _panel(self) -> Tuple[int, int]:
        if self._panel_size:
            return self._panel_size()
        rc, out = self._run(["kscreen-doctor", "-o"])
        out = re.sub(r"\x1b\[[0-9;]*m", "", out)
        name = None
        for line in out.splitlines():
            m = re.match(r"Output: \d+ (\S+)", line)
            if m:
                name = m.group(1)
            g = re.search(r"Geometry: (-?\d+),(-?\d+) (\d+)x(\d+)", line)
            if g and name and name.startswith("eDP"):
                return int(g.group(3)), int(g.group(4))
        return 1920, 1080

    def _panel_name(self) -> str:
        """The laptop panel's connector name, for kscreen-doctor."""
        try:
            _, out = self._run(["kscreen-doctor", "-o"])
        except Exception:
            return "eDP-1"
        for line in (out or "").splitlines():
            if line.startswith("Output:") and "eDP" in line:
                return line.split()[2]
        return "eDP-1"

    def _main_virtuals(self) -> List[dict]:
        """Enabled virtual outputs with their real logical size (slot outputs included).

        The ones that are not slot outputs (the first device's display) keep the side
        closest to the panel, so a slot is never planned on top of them.
        """
        try:
            _, out = self._run(["kscreen-doctor", "-o"])
        except Exception:
            return []
        out = re.sub(r"\x1b\[[0-9;]*m", "", out or "")
        rows, name, enabled = [], None, False
        for line in out.splitlines():
            m = re.match(r"Output: \d+ (\S+)", line)
            if m:
                name, enabled = m.group(1), True
                continue
            if name and line.strip() == "disabled":
                enabled = False
            g = re.search(r"Geometry: (-?\d+),(-?\d+) (\d+)x(\d+)", line)
            if g and name and enabled and name.startswith("Virtual-"):
                rows.append({"name": name, "width": int(g.group(3)), "height": int(g.group(4)),
                             "position": "right"})
        return rows

    def plan_layout(self) -> List[layout_mod.Placement]:
        outs = []
        slot_rows = self.list()
        every = self._main_virtuals()
        real = {o["name"]: (o["width"], o["height"]) for o in every}
        main_outs = [o for o in every if not o["name"].startswith("Virtual-Sunbeam-")]
        for row in slot_rows:
            w, h = 1920, 1080
            m = re.match(r"(\d+)x(\d+)", row["mode"] or "")
            if m:
                w, h = int(m.group(1)), int(m.group(2))
            if f"Virtual-{row['output']}" in real:
                w, h = real[f"Virtual-{row['output']}"]
            outs.append({"name": row["output"], "width": w, "height": h, "position": row["position"]})
        panel_on = self._panel_enabled()
        pw, ph = self._panel() if panel_on else (0, 0)
        name = self._panel_name()
        self._panel_placement, plan = layout_mod.plan_with_panel(pw, ph, main_outs + outs, panel_name=name)
        return plan

    def _panel_enabled(self) -> bool:
        """Whether the laptop panel is currently an active output (not 'only' mode)."""
        probe = getattr(self, "_panel_enabled_probe", None)
        if probe is not None:
            return bool(probe())
        try:
            _, out = self._run(["kscreen-doctor", "-o"])
        except Exception:
            return True
        for block in (out or "").split("Output: ")[1:]:
            head = block.splitlines()[0] if block else ""
            if "eDP" in head:
                return "disabled" not in block.lower()
        return False

    def set_layout(self, positions: Dict[int, str], apply: bool = True) -> dict:
        """Save per-slot sides (right/left/above) and optionally apply with kscreen-doctor."""
        data = self._load()
        for k, side in positions.items():
            if str(int(k)) not in data["slots"]:
                raise InstanceError(f"slot {k} does not exist")
            if side not in layout_mod.SIDES:
                raise InstanceError(f"position must be one of {layout_mod.SIDES}")
        before = {str(int(k)): data["slots"][str(int(k))].get("position", "right")
                  for k in positions}
        for k, side in positions.items():
            data["slots"][str(int(k))]["position"] = side
        self._save(data)
        plan = self.plan_layout()
        data = self._load()
        for p in plan:
            if not p.name.startswith("Sunbeam-"):
                continue
            slot = p.name.split("-", 1)[1]
            if slot in data["slots"]:
                data["slots"][slot]["xy"] = [p.x, p.y]
        self._save(data)
        panel = getattr(self, "_panel_placement", None)
        translated = bool(panel and (panel.x or panel.y))
        argv = layout_mod.kscreen_args(plan, panel if translated else None)
        applied = False
        reason = ""
        # A side that needs a coordinate origin only exists if the panel is on. Moving a
        # disabled output is a silent no-op in KWin, which used to be reported as success.
        needs_panel = bool(panel and translated) if translated else False
        if needs_panel and not self._panel_enabled():
            reason = ("the laptop panel is off in this display mode, so there is nothing to "
                      "place the display beside; switch to Extended and try again")
            rc = 1
        elif apply and plan:
            rc, _ = self._run(argv)
            applied = rc == 0
            if not applied:
                reason = "kscreen-doctor rejected the layout"
            else:
                landed = self._landed_side(positions, panel)
                if landed:
                    applied = False
                    reason = ("this desktop keeps the laptop screen at 0,0, so a display "
                              "cannot go to its left or above it; it was put back on the "
                              "right instead")
        else:
            rc = 0
        if apply and not applied:
            # A saved side the compositor refused would draw the display where it is not and
            # let the layout guard retry it forever, so put the old side back.
            self._restore_sides(before)
        return {"layout": [p.to_dict() for p in plan], "argv": argv,
                "applied": applied, "reason": reason}

    def _restore_sides(self, sides: Mapping[str, str]) -> None:
        data = self._load()
        for slot, side in sides.items():
            if slot in data["slots"]:
                data["slots"][slot]["position"] = side
        self._save(data)

    def _landed_side(self, positions: Mapping[int, str], panel) -> Optional[str]:
        """The requested side for a slot output that the panel did not actually honour.

        Read back from the compositor, because kscreen-doctor exits 0 for a move KWin
        drops. Returns None when every requested output is where it was asked to be.
        """
        try:
            reading = displays_mod.read_outputs(self._run)
        except Exception:
            return None
        outputs = {row.get("name"): row for row in reading.get("outputs") or []}
        panel_row = next((row for row in outputs.values() if row.get("kind") == "panel"), None)
        if not panel_row:
            return None
        for slot, side in positions.items():
            row = outputs.get(f"Virtual-Sunbeam-{int(slot)}")
            if not row or not row.get("enabled"):
                continue
            actual = displays_mod._side_from_geometry(panel_row, row)
            if actual != side:
                return side
        return None

    # -- firewall ---------------------------------------------------------------------------------
    def ufw_commands(self, slots: Optional[List[int]] = None, source: str = "") -> List[str]:
        """ufw allow commands for the given slots (default: every registered one). Never run."""
        slots = slots if slots is not None else [int(k) for k in sorted(self._load()["slots"], key=int)]
        return ufw_commands(slots, source)


def ufw_commands(slots: List[int], source: str = "") -> List[str]:
    cmds = []
    for n in slots:
        for port, proto in slot_ports_proto(n):
            frm = f"from {source} " if source else ""
            cmds.append(f"ufw allow {frm}to any port {port} proto {proto} comment 'sunbeam slot {n}'")
    return cmds
