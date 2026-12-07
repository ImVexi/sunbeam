"""State machine for scripts/vdisplay apply_layout against a fake compositor.

The fake `kscreen-doctor` keeps a JSON world; the fake display-priv flips the panel
connector in a fake sysfs and the panel then vanishes from / reappears in KScreen, the
way the real eDP-1 does. Every start state is driven to every mode.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = str(Path(__file__).resolve().parent.parent / "scripts" / "vdisplay")

FAKE_KSCREEN = r'''#!/usr/bin/env python3
import json, os, sys
root = os.environ["FAKE_ROOT"]
st = json.load(open(root + "/world.json"))
connected = open(root + "/sys/class/drm/card0-eDP-1/status").read().strip() == "connected"
log = open(root + "/calls.log", "a")
def listed():
    return {n: o for n, o in st["outputs"].items() if n != "eDP-1" or connected}
args = sys.argv[1:]
if args == ["-o"]:
    for i, (n, o) in enumerate(listed().items(), 1):
        print(f"Output: {i} {n} uuid")
        if n.startswith("Virtual-"):
            print("\tdisable unsupported")
        print("\tdisabled" if not o["enabled"] else "\tenabled")
        print("\tconnected")
        print(f"\tpriority {o['prio']}")
        print(f"\tGeometry: {o['x']},{o['y']} {o['w']}x{o['h']}")
    sys.exit(0)
for a in args:
    log.write(a + "\n")
    _, name, op, *val = a.split(".", 3)[0:1] + a.split(".", 3)[1:2] + a.split(".", 3)[2:3] + a.split(".", 3)[3:]
    o = listed().get(name)
    if o is None:
        continue
    val = val[0] if val else ""
    if op == "enable":
        if not (name.startswith("Virtual-") and st.get("refuse_virtual_enable")):
            o["enabled"] = True
    elif op == "disable":
        o["enabled"] = False
    elif op == "priority":
        o["prio"] = int(val)
        for n2, o2 in st["outputs"].items():
            if n2 != name and o2["prio"] == o["prio"]:
                o2["prio"] += 1
    elif op == "position":
        x, y = val.split(",")
        o["x"], o["y"] = int(x), int(y)
json.dump(st, open(root + "/world.json", "w"))
'''

FAKE_PRIV = r'''#!/bin/sh
echo "$@" >> "$FAKE_ROOT/priv.log"
case "$1 $2 $3" in
  "connector eDP-1 off") echo disconnected > "$FAKE_ROOT/sys/class/drm/card0-eDP-1/status" ;;
  "connector eDP-1 on")
     echo connected > "$FAKE_ROOT/sys/class/drm/card0-eDP-1/status"
     # KWin brings a re-attached panel back enabled, but with default priority/position.
     python3 - "$FAKE_ROOT" <<'PY'
import json, sys
r = sys.argv[1]; w = json.load(open(r + "/world.json"))
p = w["outputs"]["eDP-1"]; p.update(enabled=True, prio=3, x=0, y=0)
json.dump(w, open(r + "/world.json", "w"))
PY
     ;;
esac
exit 0
'''

PANEL = dict(enabled=True, prio=1, x=0, y=0, w=1536, h=960)


def world(panel=None, virtual=None, **extra):
    outs = {}
    if panel is not None:
        outs["eDP-1"] = {**PANEL, **panel}
    if virtual is not None:
        outs["Virtual-Monitor"] = {**dict(enabled=True, prio=2, x=1536, y=0, w=1349, h=938), **virtual}
    return {"outputs": outs, **extra}


EXTENDED = world(virtual={})
SOLO = world(panel=dict(enabled=False, prio=2), virtual=dict(prio=1, x=0, y=0))
NO_VIRTUAL = world()


class Rig:
    def __init__(self, tmp_path, w, panel_connected):
        self.root = tmp_path
        (tmp_path / "bin").mkdir()
        (tmp_path / "cfg" / "sunshine").mkdir(parents=True)
        drm = tmp_path / "sys/class/drm/card0-eDP-1"
        drm.mkdir(parents=True)
        (drm / "status").write_text("connected\n" if panel_connected else "disconnected\n")
        w.setdefault("outputs", {})
        w["outputs"].setdefault("eDP-1", {**PANEL})
        if "Virtual-Monitor" not in w["outputs"] and w.get("_no_virtual"):
            pass
        (tmp_path / "world.json").write_text(json.dumps(w))
        for name, body in (("kscreen-doctor", FAKE_KSCREEN), ("priv", FAKE_PRIV),
                           ("sudo", '#!/bin/sh\nshift; exec "$@"\n')):
            f = tmp_path / "bin" / name
            f.write_text(body)
            f.chmod(0o755)
        self.env = {
            **os.environ,
            "PATH": f"{tmp_path/'bin'}:{os.environ['PATH']}",
            "HOME": str(tmp_path / "home"),
            "XDG_CONFIG_HOME": str(tmp_path / "cfg"),
            "FAKE_ROOT": str(tmp_path),
            "VD_SYSFS": str(tmp_path / "sys"),
            "SUNBEAM_DISPLAY_PRIV": str(tmp_path / "bin" / "priv"),
            "VD_SETTLE": "0",
        }
        (tmp_path / "home").mkdir()
        os.makedirs(self.env["XDG_CONFIG_HOME"] + "/sunshine", exist_ok=True)

    def run(self, *args):
        for f in ("calls.log", "priv.log"):
            (self.root / f).write_text("")
        return subprocess.run([SCRIPT, *args], env=self.env, capture_output=True, text=True, timeout=60)

    def calls(self):
        return [c for c in (self.root / "calls.log").read_text().split() if c]

    def priv(self):
        return [c for c in (self.root / "priv.log").read_text().splitlines() if c]

    def listed(self):
        w = json.loads((self.root / "world.json").read_text())
        on = (self.root / "sys/class/drm/card0-eDP-1/status").read_text().strip() == "connected"
        return {n: o for n, o in w["outputs"].items() if n != "eDP-1" or on}

    def saved_mode(self):
        conf = Path(self.env["XDG_CONFIG_HOME"]) / "sunshine" / "vdisplay.conf"
        for line in conf.read_text().splitlines():
            if line.startswith("mode="):
                return line[5:]


def build(tmp_path, start):
    if start == "extended":
        return Rig(tmp_path, json.loads(json.dumps(EXTENDED)), True)
    if start == "solo":
        return Rig(tmp_path, json.loads(json.dumps(SOLO)), False)
    if start == "no_virtual_panel_dark":
        w = json.loads(json.dumps(SOLO)); del w["outputs"]["Virtual-Monitor"]
        return Rig(tmp_path, w, False)
    raise AssertionError(start)


# ---- the pure decision table -------------------------------------------------

@pytest.mark.parametrize("saved,have,expect", [
    ("extended", "1", "extended"), ("only", "1", "only"), ("mirror", "1", "mirror"),
    ("idle", "1", "panel"),
    ("extended", "0", "panel"), ("only", "0", "panel"), ("mirror", "0", "panel"),
    ("idle", "0", "panel"), ("garbage", "1", "extended"), ("", "1", "extended"),
])
def test_decision_table(saved, have, expect):
    out = subprocess.run([SCRIPT, "decide", saved, have], capture_output=True, text=True,
                         env={**os.environ, "HOME": "/nonexistent-home-for-test"})
    assert out.stdout.strip() == expect


# ---- start state x target mode ----------------------------------------------

@pytest.mark.parametrize("start", ["extended", "solo"])
def test_to_extended(tmp_path, start):
    rig = build(tmp_path, start)
    r = rig.run("mode", "extended")
    assert r.returncode == 0, r.stderr
    out = rig.listed()
    assert out["eDP-1"]["enabled"] and out["eDP-1"]["prio"] == 1 and (out["eDP-1"]["x"], out["eDP-1"]["y"]) == (0, 0)
    v = out["Virtual-Monitor"]
    assert v["enabled"] and v["prio"] == 2 and (v["x"], v["y"]) == (1536, 0)
    assert rig.saved_mode() == "extended"


@pytest.mark.parametrize("start", ["extended", "solo"])
def test_to_solo(tmp_path, start):
    rig = build(tmp_path, start)
    r = rig.run("mode", "only")
    assert r.returncode == 0, r.stderr
    out = rig.listed()
    assert "eDP-1" not in out or not out["eDP-1"]["enabled"]
    v = out["Virtual-Monitor"]
    assert v["enabled"] and v["prio"] == 1 and (v["x"], v["y"]) == (0, 0)
    assert rig.saved_mode() == "only"


@pytest.mark.parametrize("start,mode", [("extended", "extended"), ("solo", "only")])
def test_repeat_is_a_noop(tmp_path, start, mode):
    rig = build(tmp_path, start)
    assert rig.run("mode", mode).returncode == 0
    again = rig.run("mode", mode)
    assert again.returncode == 0, again.stderr
    assert rig.calls() == [] and rig.priv() == [], (rig.calls(), rig.priv())


def test_seesaw_sequence_converges_every_time(tmp_path):
    rig = build(tmp_path, "solo")
    for mode in ("extended", "only", "extended", "only", "extended"):
        assert rig.run("mode", mode).returncode == 0
        out = rig.listed()
        if mode == "extended":
            assert out["eDP-1"]["enabled"] and out["Virtual-Monitor"]["x"] == 1536
        else:
            assert "eDP-1" not in out and out["Virtual-Monitor"]["prio"] == 1
        assert rig.saved_mode() == mode


# ---- lock-out safety ---------------------------------------------------------

@pytest.mark.parametrize("mode", ["only", "extended", "mirror"])
def test_no_virtual_output_always_leaves_the_panel_on(tmp_path, mode):
    rig = build(tmp_path, "no_virtual_panel_dark")
    r = rig.run("mode", mode)
    assert r.returncode == 0, r.stderr
    out = rig.listed()
    assert "eDP-1" in out and out["eDP-1"]["enabled"] and out["eDP-1"]["prio"] == 1
    assert "Virtual-Monitor" not in out
    assert rig.saved_mode() == mode          # the choice is still saved for the next stream


def test_idle_powers_the_panel_on_and_keeps_the_saved_choice(tmp_path):
    rig = build(tmp_path, "solo")
    assert rig.run("mode", "only").returncode == 0
    assert rig.run("mode", "idle").returncode == 0
    assert rig.listed()["eDP-1"]["enabled"]
    assert rig.saved_mode() == "only"


def test_solo_keeps_panel_lit_if_virtual_cannot_be_enabled(tmp_path):
    w = json.loads(json.dumps(EXTENDED))
    w["outputs"]["Virtual-Monitor"]["enabled"] = False
    w["refuse_virtual_enable"] = True
    rig = Rig(tmp_path, w, True)
    r = rig.run("mode", "only")
    assert r.returncode != 0
    assert ["connector", "eDP-1", "off"] not in [p.split() for p in rig.priv()]
    assert rig.listed()["eDP-1"]["enabled"]
