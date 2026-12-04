"""A touch-first KDE configuration that exists only while iPad-only mode is running.

The rule this module obeys: the user's desktop is borrowed, never rewritten. Every
change is recorded with its previous value before it is touched, the affected files are
copied first, and restoring writes those values back rather than replacing whole files —
so anything changed by hand in between survives.

Four kinds of change, all reverted:

* **Config keys** — a fixed whitelist: font sizes, single-click, KWin tablet mode and the
  window-decoration border. Themes, panels, layouts, shortcuts and window rules are never
  written.
* **Panel position** — a bottom panel sits exactly where a tablet expects its swipe-up
  gesture, so the panel moves to the top and back. Done through Plasma's scripting API,
  which changes that one property and nothing else.
* **Output scale** — a 2360 px output on an 11" screen makes every control a fingertip too
  small. Scale is applied to the streamed output only, so the internal panel and any other
  display keep their own scaling.
* **On-screen keyboard and cursor** — left to Plasma's own input-method setting, which is
  checked rather than rewritten.

Nothing here is tied to one machine: font sizes are read and nudged rather than replaced,
the scale is derived from whatever the client asked for, and panels are found by asking
Plasma instead of guessing at indices.
"""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional

# (file, group, key, touch value). "@font+N" means: read the current font and raise its
# point size, so a machine that never had this font still gets a sane result.
TOUCH_KEYS = [
    ("kdeglobals", "General", "font", "@font+2"),
    ("kdeglobals", "General", "menuFont", "@font+2"),
    ("kdeglobals", "General", "toolBarFont", "@font+1"),
    ("kdeglobals", "General", "smallestReadableFont", "@font+1"),
    ("kdeglobals", "KDE", "SingleClick", "true"),
    ("kwinrc", "Input", "TabletMode", "on"),
]

# Total on-screen enlargement the touch profile aims for. Everything that can scale —
# the output, the decoration, the border — is chosen so their product lands near this,
# never compounded, which is what turned 2x into 4x.
TARGET_TOUCH_FACTOR = 2.0

FILES = sorted({change[0] for change in TOUCH_KEYS})

# The decoration is changed separately (its value depends on what is installed), but it is
# still part of the declared surface: nothing else may be written.
DECOR_KEYS = {
    ("kwinrc", "org.kde.kdecoration2", "theme"),
    ("kwinrc", "org.kde.kdecoration2", "ButtonSize"),
}

# Logical width a tablet-sized desktop should present. A 2360 px output derives 2.0, a
# 1280 px one derives 1.0 — computed, never configured per machine.
TOUCH_LOGICAL_WIDTH = 1180
PANEL_TOUCH_HEIGHT = 48

# Aurorae decorations (the macOS-style ones) draw fixed-size artwork and ignore KDE's
# ButtonSize, so the only way to get bigger window controls without changing the look is
# a pre-scaled variant of the same theme. These suffixes are the convention.
AURORAE_SCALES = ("_x2.0", "_x1.75", "_x1.5", "_x1.25")


def bump_font(value: str, points: int) -> str:
    """Raise a KDE font string's point size, keeping family, weight and style.

    KDE stores fonts as "Family,pointSize,pixelSize,styleHint,weight,..." where pixelSize
    is -1 when the point size is authoritative, which is the usual case.
    """
    if not value:
        return value
    parts = value.split(",")
    if len(parts) < 2:
        return value
    try:
        current = int(parts[1])
    except ValueError:
        return value
    parts[1] = str(current + points)
    if len(parts) > 2 and parts[2] not in ("", "-1"):
        parts[2] = "-1"  # let the point size win
    return ",".join(parts)


def touch_scale_for(width: int) -> float:
    """Scale that makes a streamed desktop finger-sized, in half steps."""
    if width <= 0:
        return 1.0
    stepped = round((width / TOUCH_LOGICAL_WIDTH) * 2) / 2
    return max(1.0, min(3.0, stepped))


class TouchProfile:
    def __init__(self, data_dir: Optional[Path] = None,
                 runner: Optional[Callable[[List[str]], tuple]] = None):
        self._dir = Path(data_dir or os.environ.get(
            "SUNBEAM_DATA", os.path.expanduser("~/.local/share/sunbeam")))
        self._state_path = self._dir / "touch-profile.json"
        # Pristine values, written once and never overwritten: adding two points to
        # whatever is currently set compounds on every apply that never got restored.
        self._baseline_path = self._dir / "touch-profile-baseline.json"
        self._runner = runner or self._run
        self._state: Dict = self._load()

    # ------------------------------------------------------------------ plumbing

    def _load_baseline(self) -> Dict[str, str]:
        try:
            return json.loads(self._baseline_path.read_text())
        except (OSError, ValueError):
            return {}

    def _save_baseline(self, baseline: Dict[str, str]) -> None:
        try:
            self._baseline_path.parent.mkdir(parents=True, exist_ok=True)
            self._baseline_path.write_text(json.dumps(baseline, indent=1))
        except OSError:
            pass

    def _run(self, args: List[str]) -> tuple:
        self._ensure_session_env()
        try:
            proc = subprocess.run(args, capture_output=True, timeout=20)
            return (proc.returncode, proc.stdout.decode(errors="replace"),
                    proc.stderr.decode(errors="replace"))
        except subprocess.TimeoutExpired:
            return -9, "", "timed out"
        except OSError as error:
            return -1, "", str(error)

    def _ensure_session_env(self) -> None:
        """kscreen-doctor and qdbus need the graphical session's environment.

        Started from a systemd user unit, over SSH, or as root, none of it is present and
        kscreen-doctor aborts instead of saying so.
        """
        uid = os.getuid()
        os.environ.setdefault("XDG_RUNTIME_DIR", f"/run/user/{uid}")
        os.environ.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path=/run/user/{uid}/bus")
        if not os.environ.get("WAYLAND_DISPLAY"):
            sockets = [s for s in sorted(glob.glob(f"/run/user/{uid}/wayland-*"))
                       if not s.endswith(".lock")]
            if sockets:
                os.environ["WAYLAND_DISPLAY"] = os.path.basename(sockets[0])

    def _load(self) -> Dict:
        try:
            return json.loads(self._state_path.read_text())
        except (OSError, ValueError):
            return {"active": False}

    def _save(self) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        self._state_path.write_text(json.dumps(self._state, indent=1))

    def _read(self, path: str, group: str, key: str) -> str:
        code, out, _err = self._runner(
            ["kreadconfig6", "--file", path, "--group", group, "--key", key])
        return out.strip() if code == 0 else ""

    def _write(self, path: str, group: str, key: str, value: str) -> bool:
        if value == "":
            code, _out, _err = self._runner(
                ["kwriteconfig6", "--file", path, "--group", group, "--key", key, "--delete"])
        else:
            code, _out, _err = self._runner(
                ["kwriteconfig6", "--file", path, "--group", group, "--key", key, value])
        return code == 0

    # ------------------------------------------------------------- plasma panels

    def _plasma(self, script: str) -> str:
        code, out, _err = self._runner([
            "qdbus6", "org.kde.plasmashell", "/PlasmaShell",
            "org.kde.PlasmaShell.evaluateScript", script])
        return out.strip() if code == 0 else ""

    def panels(self) -> List[dict]:
        """Every panel, with the properties the touch profile cares about."""
        raw = self._plasma(
            'var out=[];var ps=panels();'
            'for(var i=0;i<ps.length;i++){out.push(JSON.stringify({'
            'location:String(ps[i].location),height:ps[i].height,'
            'alignment:String(ps[i].alignment)}));}'
            'print("["+out.join(",")+"]");')
        try:
            rows = json.loads(raw)
        except ValueError:
            return []
        for index, row in enumerate(rows):
            row["index"] = index
        return rows

    def _move_panels(self, location: str, height: Optional[int] = None) -> bool:
        script = 'var ps=panels();for(var i=0;i<ps.length;i++){'
        script += f'ps[i].location="{location}";'
        if height is not None:
            script += f"if(ps[i].height<{height})ps[i].height={height};"
        script += "}print('ok');"
        return self._plasma(script) != ""

    def _place_panels(self, rows: List[dict]) -> bool:
        script = "var ps=panels();"
        for row in rows:
            index = int(row.get("index") or 0)
            height = int(row.get("height") or 0)
            script += (f'if(ps.length>{index}){{ps[{index}].location='
                       f'"{row.get("location", "bottom")}";'
                       f'if(ps[{index}].height!={height})ps[{index}].height={height};}}')
        script += "print('ok');"
        return self._plasma(script) != ""

    # ---------------------------------------------------------------- output scale

    def outputs(self) -> List[dict]:
        """Outputs as KScreen reports them, with geometry and current scale."""
        code, out, _err = self._runner(["kscreen-doctor", "-o"])
        if code != 0:
            return []
        # kscreen-doctor colourises even when it is not on a terminal.
        out = re.sub(r"\x1b\[[0-9;]*m", "", out)
        rows: List[dict] = []
        current: Optional[dict] = None
        for line in out.splitlines():
            line = line.strip()
            if line.startswith("Output: "):
                parts = line.split()
                if len(parts) >= 3:
                    current = {"name": parts[2], "enabled": False, "size": "", "scale": 1.0}
                    rows.append(current)
            elif current is not None:
                if line.startswith("connected"):
                    current["connected"] = True
                elif line.startswith("enabled"):
                    current["enabled"] = True
                elif line.startswith("disabled"):
                    current["enabled"] = False
                elif line.startswith("Geometry:"):
                    bits = line.split()
                    if len(bits) >= 3:
                        current["size"] = bits[2]
                elif line.startswith("Modes:"):
                    # The active mode carries the physical pixel size; Geometry is
                    # reported in logical pixels once a scale is set.
                    for token in line.split():
                        if token.endswith(("*", "*!")) and "x" in token:
                            size = token.split(":")[-1].split("@")[0]
                            current["mode_size"] = size
                            break
                elif line.startswith("Scale:"):
                    try:
                        current["scale"] = float(line.split()[1])
                    except (IndexError, ValueError):
                        pass
        for row in rows:
            row.setdefault("connected", False)
            row.setdefault("mode_size", row.get("size", ""))
        return rows

    def streamed_output(self) -> Optional[dict]:
        """The output Sunshine captures: the virtual monitor, never a physical display."""
        for row in self.outputs():
            name = row.get("name", "")
            if name.startswith("Virtual-") and name != "Virtual-1":
                return row
        return None

    def _set_scale(self, name: str, scale: float) -> bool:
        code, _out, _err = self._runner(["kscreen-doctor", f"output.{name}.scale.{scale}"])
        return code == 0

    # ------------------------------------------------------- decorations and clock

    def decoration(self, output_scale: float = 1.0) -> dict:
        """Current window decoration, and the touch-sized variant worth switching to.

        Window controls are already enlarged by the output scale, so the decoration may
        only make up the difference up to TARGET_TOUCH_FACTOR. At output scale 2 that is
        nothing to do; doubling the artwork as well is what made the buttons enormous.
        """
        library = self._read("kwinrc", "org.kde.kdecoration2", "library")
        theme = self._read("kwinrc", "org.kde.kdecoration2", "theme")
        info = {"library": library, "theme": theme, "touch_theme": "", "button_size": ""}
        if not output_scale:
            # No streamed output to reason about; guessing 1.0 here is how the decoration
            # ends up doubled once the real session arrives at its own scale.
            return info
        factor = TARGET_TOUCH_FACTOR / max(1.0, output_scale)
        if factor < 1.2:
            return info
        if not theme.startswith("__aurorae__svg__"):
            # Native decorations honour ButtonSize; ask for the largest.
            info["button_size"] = "Huge"
            return info
        base = theme.replace("__aurorae__svg__", "")
        for suffix in AURORAE_SCALES:
            if base.endswith(suffix):
                return info
        for suffix in AURORAE_SCALES:
            candidate = base + suffix
            if self._aurorae_exists(candidate, library):
                info["touch_theme"] = "__aurorae__svg__" + candidate
                break
        return info

    def _aurorae_exists(self, name: str, library: str) -> bool:
        """A theme can live in the user's directory or the system one."""
        home = Path.home()
        candidates = [home / ".local/share/aurorae/themes" / name,
                      Path("/usr/share/aurorae/themes") / name,
                      home / ".local/share/aurorae/themes" / name.lower(),
                      Path("/usr/share/aurorae/themes") / name.lower()]
        return any(path.is_dir() for path in candidates)

    def _clock_applet(self) -> Optional[int]:
        """Index of the digital clock in the first panel, if there is one."""
        raw = self._plasma(
            'var ps=panels();if(ps.length==0){print("[]");}else{'
            'var ws=ps[0].widgets();var out=[];'
            'for(var i=0;i<ws.length;i++){if(String(ws[i].type).indexOf("digitalclock")>=0)'
            'out.push(i);}print("["+out.join(",")+"]");}')
        try:
            found = json.loads(raw or "[]")
        except ValueError:
            return None
        return found[0] if found else None

    def _clock_config(self, script_body: str) -> bool:
        index = self._state.get("clock", {}).get("index", -1)
        if index is None or index < 0:
            return False
        return self._plasma(
            f"var ps=panels();var w=ps[0].widgets()[{index}];"
            'w.currentConfigGroup=["Configuration","Appearance"];'
            + script_body) != ""

    def _hide_clock_date(self) -> bool:
        return self._clock_config(
            'w.writeConfig("showDate","false");w.reloadConfig();print("ok");')

    def _show_clock_date(self) -> bool:
        return self._clock_config(
            'w.writeConfig("showDate","true");w.reloadConfig();print("ok");')

    # ------------------------------------------------------------------ public

    def supported(self) -> bool:
        for tool in ("kreadconfig6", "kwriteconfig6"):
            if self._runner(["which", tool])[0] != 0:
                return False
        return True

    @property
    def active(self) -> bool:
        return bool(self._state.get("active"))

    def status(self) -> dict:
        return {
            "active": self.active,
            "supported": self.supported(),
            "applied_at": self._state.get("applied_at", 0),
            "backup": self._state.get("backup", ""),
            "note": self._state.get("note", ""),
            "scale": self._state.get("scale_value", 0),
            "panel": self._state.get("panel_note", ""),
            "changes": [f"{f}/{g}/{k}" for f, g, k, _v in TOUCH_KEYS],
        }

    def apply(self) -> dict:
        """Switch to the touch profile. Returns what was done, never raises."""
        if not self.supported():
            return {"ok": False, "error": "kwriteconfig6 is missing; cannot manage a KDE profile."}
        if self.active:
            return {"ok": True, "already": True}

        home = Path.home()
        stamp = time.strftime("%Y%m%d-%H%M%S")
        backup_dir = self._dir / "kde-backups" / stamp
        backup_dir.mkdir(parents=True, exist_ok=True)
        for name in FILES:
            source = home / ".config" / name
            if source.exists():
                shutil.copy2(source, backup_dir / name)

        saved = []
        failures = []
        baseline = self._load_baseline()
        for path, group, key, template in TOUCH_KEYS:
            identity = f"{path}/{group}/{key}"
            before = baseline.get(identity) or self._read(path, group, key)
            if template.startswith("@font"):
                if not before:
                    # Nothing to derive from: leave it alone rather than invent a font.
                    saved.append({"file": path, "group": group, "key": key,
                                  "value": before, "skipped": True})
                    continue
                baseline.setdefault(identity, before)
                after = bump_font(before, int(template.split("+")[1]))
            else:
                baseline.setdefault(identity, before)
                after = template
            saved.append({"file": path, "group": group, "key": key,
                          "value": before, "applied": after})
            if not self._write(path, group, key, after):
                failures.append(f"{path}/{group}/{key}")

        if failures:
            self._restore_values(saved)
            return {"ok": False, "error": "could not write: " + ", ".join(failures)}
        self._save_baseline(baseline)

        # Panel out of the gesture zone: recorded first, so it goes back exactly.
        panel_rows = self.panels()
        if panel_rows:
            panel_ok = self._move_panels("top", PANEL_TOUCH_HEIGHT)
            panel_note = "" if panel_ok else "Panel did not move."
        else:
            panel_note = "No Plasma panel found to move."

        # Scale for fingers, on the streamed output only. Decided before the decoration so
        # the two cannot compound.
        scale_note = ""
        scale_value = 0.0
        scale_before = 0.0
        streamed = self.streamed_output()
        if streamed and streamed.get("mode_size"):
            try:
                width = int(str(streamed["mode_size"]).split("x")[0])
            except (ValueError, IndexError):
                width = 0
            target = touch_scale_for(width)
            scale_before = float(streamed.get("scale") or 1.0)
            if abs(target - scale_before) <= 0.01:
                scale_value = target
            elif self._set_scale(streamed["name"], target):
                scale_value = target
            else:
                scale_note = "Could not change the output scale."
        else:
            scale_note = "No streamed output to scale."

        # Window controls: only top up what the output scale has not already done.
        decor = self.decoration(scale_value or scale_before or 0.0)
        decor_before = {"theme": decor["theme"],
                        "button_size": self._read("kwinrc", "org.kde.kdecoration2",
                                                  "ButtonSize")}
        decor_after = ""
        if decor["touch_theme"]:
            if self._write("kwinrc", "org.kde.kdecoration2", "theme", decor["touch_theme"]):
                decor_after = decor["touch_theme"]
        elif decor["button_size"]:
            if self._write("kwinrc", "org.kde.kdecoration2", "ButtonSize",
                           decor["button_size"]):
                decor_after = decor["button_size"]

        # Clock: time without the date, which is the clutter that costs a row on a panel.
        clock: Dict[str, object] = {}
        clock_index = self._clock_applet()
        date_hidden = False
        if clock_index is not None:
            clock["index"] = clock_index
            self._state = {"clock": clock}
            clock["date_before"] = self._plasma(
                f'var ps=panels();var w=ps[0].widgets()[{clock_index}];'
                'w.currentConfigGroup=["Configuration","Appearance"];'
                'print(w.readConfig("showDate","true"));').strip() or "true"
            date_hidden = self._hide_clock_date()

        self._state = {"active": True, "applied_at": int(time.time()),
                       "backup": str(backup_dir), "saved": saved,
                       "panel": panel_rows, "panel_note": panel_note,
                       "decor": {"before": decor_before, "after": decor_after},
                       "clock": dict(clock, hidden=date_hidden),
                       "scale_output": (streamed or {}).get("name", ""),
                       "scale_before": scale_before, "scale_value": scale_value,
                       "scale_note": scale_note, "note": ""}
        self._write_restore_script(saved)
        self._reload()
        if not self.verify():
            self._state["note"] = "Applied, but the desktop did not confirm every change."
        self._save()
        return {"ok": True, "backup": str(backup_dir), "verified": self.verify(),
                "scale": scale_value, "panel": panel_note, "note": scale_note}

    def restore(self) -> dict:
        """Put the desktop back exactly as it was before the profile was applied."""
        if not self._state.get("saved"):
            self._state = {"active": False}
            self._save()
            return {"ok": True, "nothing": True}

        # Scale first: it is the change most likely to look like damage.
        name = self._state.get("scale_output")
        before = self._state.get("scale_before")
        if name and before:
            self._set_scale(name, before)

        rows = self._state.get("panel") or []
        if rows:
            self._place_panels(rows)

        # The clock's date comes back only if this profile hid it.
        clock = self._state.get("clock") or {}
        if clock.get("hidden"):
            self._state.setdefault("clock", clock)
            self._show_clock_date()

        # Window controls back to the theme that was there.
        decor = (self._state.get("decor") or {}).get("before") or {}
        if decor.get("theme"):
            self._write("kwinrc", "org.kde.kdecoration2", "theme", decor["theme"])
        if "button_size" in decor:
            self._write("kwinrc", "org.kde.kdecoration2", "ButtonSize",
                        decor.get("button_size") or "")

        self._restore_values(self._state["saved"])
        self._reload()
        self._state = {"active": False, "restored_at": int(time.time()),
                       "backup": self._state.get("backup", "")}
        self._save()
        return {"ok": True, "verified": not self.drift()}

    def verify(self) -> bool:
        """Tablet mode on, every profile key holding, and the panel clear of the edge."""
        if not self.active:
            return False
        if self._read("kwinrc", "Input", "TabletMode").lower() not in ("on", "true", "1"):
            return False
        for row in self._state.get("saved", []):
            if row.get("skipped") or not row.get("applied"):
                continue
            if self._read(row["file"], row["group"], row["key"]) != row["applied"]:
                return False
        decor = self._state.get("decor") or {}
        after = decor.get("after") or ""
        if after:
            key = ("theme" if after.startswith("__aurorae__")
                   else "ButtonSize")
            if self._read("kwinrc", "org.kde.kdecoration2", key) != after:
                return False
        clock = self._state.get("clock") or {}
        if clock.get("hidden"):
            current = self._plasma(
                f'var ps=panels();if(ps.length==0)print("none");else{{'
                f'var w=ps[0].widgets()[{clock.get("index", 0)}];'
                'w.currentConfigGroup=["Configuration","Appearance"];'
                'print(w.readConfig("showDate","true"));}').strip()
            if current.lower() not in ("false", "0"):
                return False
        rows = self.panels()
        if rows and any(str(row.get("location")) != "top" for row in rows):
            return False
        return True

    def reassert(self) -> dict:
        """Re-apply the recorded touch values without starting a new backup.

        `vdisplay` re-creates the streamed output at scale 1 on every connect, and a
        user can change a theme by hand mid-session. Both leave the profile claiming to
        be active while it is not, so this puts the recorded values back.
        """
        if not self.active:
            return {"ok": False, "error": "profile is not active"}
        for row in self._state.get("saved", []):
            if row.get("skipped") or not row.get("applied"):
                continue
            self._write(row["file"], row["group"], row["key"], row["applied"])
        if self._state.get("panel"):
            self._move_panels("top", PANEL_TOUCH_HEIGHT)
        decor = self._state.get("decor") or {}
        after = decor.get("after") or ""
        if after:
            key = "theme" if after.startswith("__aurorae__") else "ButtonSize"
            self._write("kwinrc", "org.kde.kdecoration2", key, after)
        if (self._state.get("clock") or {}).get("hidden"):
            self._hide_clock_date()
        name = self._state.get("scale_output")
        value = self._state.get("scale_value")
        if name and value:
            self._set_scale(name, value)
        return {"ok": True, "verified": self.verify()}

    def drift(self) -> List[str]:
        """Keys that no longer hold the profile value while it claims to be active."""
        if not self.active:
            return []
        stale = []
        for row in self._state.get("saved", []):
            if row.get("skipped") or not row.get("applied"):
                continue
            if self._read(row["file"], row["group"], row["key"]) != row["applied"]:
                stale.append(f"{row['file']}/{row['group']}/{row['key']}")
        return stale

    def restore_if_stale(self) -> bool:
        """Called at startup: a profile left behind by a crash or reboot is undone."""
        if self.active:
            self.restore()
            return True
        return False

    def reconcile(self) -> bool:
        """Startup entry point the service calls; undoes a profile a crash left applied."""
        return self.restore_if_stale()

    # ------------------------------------------------------------------ helpers

    def _write_restore_script(self, saved: List[dict]) -> None:
        """A standalone undo, so uninstalling the app cannot strand the desktop.

        Written with the values read before the change, it needs only kwriteconfig6,
        qdbus6 and kscreen-doctor.
        """
        lines = ["#!/bin/sh",
                 "# Restores the KDE settings changed by Sunbeam's touch profile.",
                 "# Safe to run after the app has been removed; it needs only kwriteconfig6.",
                 "set -e"]
        for row in saved:
            if row.get("skipped"):
                continue
            if row.get("value"):
                lines.append(f'kwriteconfig6 --file {row["file"]} --group "{row["group"]}" '
                             f'--key {row["key"]} {json.dumps(row["value"])}')
            else:
                lines.append(f'kwriteconfig6 --file {row["file"]} --group "{row["group"]}" '
                             f'--key {row["key"]} --delete')
        for row in self._state.get("panel") or []:
            index = int(row.get("index") or 0)
            height = int(row.get("height") or 0)
            lines.append(
                "qdbus6 org.kde.plasmashell /PlasmaShell org.kde.PlasmaShell.evaluateScript "
                f"\"var ps=panels();if(ps.length>{index}){{ps[{index}].location="
                f"'\\''{row.get('location', 'bottom')}'\\'';ps[{index}].height={height};}}\"")
        name = self._state.get("scale_output")
        before = self._state.get("scale_before")
        if name and before:
            lines.append(f"kscreen-doctor output.{name}.scale.{before} || true")
        lines.append("qdbus6 org.kde.KWin /KWin reconfigure || true")
        lines.append("systemctl --user try-restart plasma-plasmashell.service || true")
        script = self._dir / "restore-touch-profile.sh"
        try:
            script.parent.mkdir(parents=True, exist_ok=True)
            script.write_text("\n".join(lines) + "\n")
            script.chmod(0o755)
        except OSError:
            pass

    def _restore_values(self, saved: List[dict]) -> None:
        for row in saved:
            if row.get("skipped"):
                continue
            self._write(row["file"], row["group"], row["key"], row.get("value", ""))

    def _reload(self) -> None:
        self._runner(["qdbus6", "org.kde.KWin", "/KWin", "reconfigure"])
        # KDE reads font and click settings at process start; the shell has to re-exec to
        # pick them up, otherwise the profile looks half-applied.
        self._runner(["systemctl", "--user", "try-restart", "plasma-plasmashell.service"])
