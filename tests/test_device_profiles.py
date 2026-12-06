"""Per-device virtual display profiles, mode planning, and the vdisplay CLI."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from app.core import device_profiles as dp
from app.core.device_profiles import DeviceProfiles, plan_output
from app.core.sunshine import recommend_settings

ROOT = Path(__file__).resolve().parents[1]
VDISPLAY = ROOT / "scripts" / "vdisplay"


def launch(w, h, fps=60, uid="U1", name="Dev"):
    return {"type": "session.launch", "width": w, "height": h, "fps": fps,
            "unique_id": uid, "client_name": name}


# ---- mode planning table ---------------------------------------------------
MODE_TABLE = [
    # (w, h, fps) -> (w, h, fps, ui scale, portrait)
    ((2360, 1640, 60), (2360, 1640, 60, 1.5, False)),
    ((2796, 1290, 120), (2796, 1290, 120, 1.25, False)),
    ((1920, 1080, 60), (1920, 1080, 60, 1.0, False)),
    ((3840, 2160, 60), (3840, 2160, 60, 2.0, False)),
    ((1366, 1024, 60), (1366, 1024, 60, 1.0, False)),
    ((1290, 2796, 60), (1290, 2796, 60, 1.25, True)),
]


@pytest.mark.parametrize("req,want", MODE_TABLE)
def test_plan_exact_mode(req, want):
    m = plan_output(launch(*req))
    assert (m.width, m.height, m.fps, m.scale, m.portrait) == want
    assert m.source == "launch" and m.position == "right"


@pytest.mark.parametrize("short,scale", [(720, 1.0), (1080, 1.0), (1199, 1.0), (1200, 1.25),
                                          (1440, 1.25), (1500, 1.5), (1899, 1.5),
                                          (1900, 2.0), (2160, 2.0)])
def test_scale_classes(short, scale):
    assert dp.default_scale(short * 2, short) == scale
    assert dp.default_scale(short, short * 2) == scale  # rotation does not matter


def test_odd_dimensions_round_up_to_even():
    m = plan_output(launch(1367, 1025))
    assert (m.width, m.height) == (1368, 1026)


def test_dimensions_clamped():
    m = plan_output(launch(100000, 10))
    assert (m.width, m.height) == (8192, 320)


def test_rotation_never_swaps():
    m = plan_output(launch(1290, 2796))
    assert (m.width, m.height, m.portrait) == (1290, 2796, True)


def test_fallback_when_nothing_known():
    m = plan_output({})
    assert m.source == "fallback" and m.size == "2360x1640" and m.fps == 60


def test_precedence_override_launch_learned():
    prof = {"learned": {"width": 1000, "height": 800, "fps": 30},
            "overrides": {"scale": 1.75, "position": "above"}}
    m = plan_output(launch(1920, 1080, 90), prof)
    assert (m.size, m.fps, m.scale, m.position, m.source) == ("1920x1080", 90, 1.75, "above", "launch")
    m = plan_output({}, prof)
    assert (m.size, m.fps, m.source) == ("1000x800", 30, "learned")
    prof["overrides"].update(width=1600, height=1200, fps=75)
    m = plan_output(launch(1920, 1080, 90), prof)
    assert (m.size, m.fps, m.source) == ("1600x1200", 75, "override")


def test_bad_values_ignored():
    m = plan_output({"width": "abc", "height": None, "fps": "x"},
                    {"overrides": {"scale": 99, "position": "diagonal"}})
    assert m.source == "fallback" and m.position == "right"
    assert m.scale == dp.default_scale(m.width, m.height)


def test_vdisplay_args():
    m = plan_output(launch(1920, 1080, 60))
    assert m.vdisplay_args() == ["--width", "1920", "--height", "1080", "--refresh", "60",
                                 "--scale", "1", "--position", "right"]


# ---- store -----------------------------------------------------------------
def test_store_learn_and_get(tmp_path):
    s = DeviceProfiles(str(tmp_path / "d" / "devices.json"))
    assert s.get("U1") == {}
    assert s.learn(launch(2796, 1290, 120)) == "uuid:U1"
    e = s.get("U1")
    assert e["learned"] == {"width": 2796, "height": 1290, "fps": 120}
    assert e["key"] == "uuid:U1" and e["name"] == "Dev"
    s.learn(launch(1920, 1080, 60))
    assert s.get("U1")["learned"]["width"] == 1920


def test_store_name_fallback(tmp_path):
    s = DeviceProfiles(str(tmp_path / "devices.json"))
    s.learn({"width": 800, "height": 600, "fps": 60, "client_name": "Pad"})
    assert s.get("", "Pad")["key"] == "name:Pad"
    assert s.get("unknown-uuid", "Pad")["key"] == "name:Pad"
    assert s.get("unknown-uuid", "Other") == {}


def test_learn_ignores_incomplete(tmp_path):
    s = DeviceProfiles(str(tmp_path / "devices.json"))
    assert s.learn({"width": 100, "height": 100}) == ""
    assert s.learn({"unique_id": "x"}) == ""
    assert not os.path.exists(s.path)


def test_overrides_set_clear_validate(tmp_path):
    s = DeviceProfiles(str(tmp_path / "devices.json"))
    s.set_override("uuid:U1", scale=1.5, position="left")
    assert s.get("U1")["overrides"] == {"scale": 1.5, "position": "left"}
    s.set_override("uuid:U1", scale=None, position=None)
    assert "overrides" not in s.get("U1")
    for bad in ({"position": "up"}, {"scale": 9}, {"width": 0}, {"bogus": 1}):
        with pytest.raises(ValueError):
            s.set_override("uuid:U1", **bad)
    assert s.forget("uuid:U1") and not s.forget("uuid:U1")


def test_learn_keeps_overrides(tmp_path):
    s = DeviceProfiles(str(tmp_path / "devices.json"))
    s.set_override("uuid:U1", scale=1.75)
    s.learn(launch(1920, 1080))
    assert s.get("U1")["overrides"]["scale"] == 1.75


def test_atomic_write_leaves_no_temp_and_survives_corruption(tmp_path):
    path = tmp_path / "devices.json"
    s = DeviceProfiles(str(path))
    s.learn(launch(1920, 1080))
    assert [p.name for p in tmp_path.iterdir()] == ["devices.json"]
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    path.write_text("{not json")
    assert s.get("U1") == {}
    s.learn(launch(800, 600))          # recovers by rewriting
    assert json.loads(path.read_text())["devices"]["uuid:U1"]["learned"]["width"] == 800


def test_failed_write_keeps_old_file(tmp_path, monkeypatch):
    s = DeviceProfiles(str(tmp_path / "devices.json"))
    s.learn(launch(1920, 1080))

    def boom(*a):
        raise OSError("boom")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        s.learn(launch(800, 600))
    monkeypatch.undo()
    assert s.get("U1")["learned"]["width"] == 1920
    assert [p.name for p in tmp_path.iterdir()] == ["devices.json"]


def test_handle_launch_plans_then_learns(tmp_path):
    s = DeviceProfiles(str(tmp_path / "devices.json"))
    s.set_override("uuid:U1", position="above", scale=1.25)
    m = dp.handle_launch(launch(2796, 1290, 120), s)
    assert (m.size, m.fps, m.position, m.scale) == ("2796x1290", 120, "above", 1.25)
    assert s.get("U1")["learned"]["fps"] == 120


def test_plan_from_env(tmp_path):
    s = DeviceProfiles(str(tmp_path / "devices.json"))
    env = {"SUNSHINE_CLIENT_WIDTH": "3840", "SUNSHINE_CLIENT_HEIGHT": "2160",
           "SUNSHINE_CLIENT_FPS": "60", "SUNSHINE_CLIENT_NAME": "TV"}
    m = dp.plan_from_env(env, s)
    assert (m.size, m.scale, m.key) == ("3840x2160", 2.0, "name:TV")


# ---- recommend_settings (B32) ----------------------------------------------
@pytest.mark.parametrize("w,h,kbps", [(1024, 768, 8000), (1920, 1080, 12000),
                                      (2360, 1640, 20000), (1640, 2360, 20000),
                                      (3840, 2160, 35000), (7680, 4320, 50000)])
def test_recommend_by_pixels_not_device(w, h, kbps):
    assert recommend_settings(w, h)[0] == kbps


# ---- vdisplay CLI ----------------------------------------------------------
def run_vd(tmp_path, *args, env=None):
    e = {"PATH": os.environ["PATH"], "HOME": str(tmp_path),
         "XDG_CONFIG_HOME": str(tmp_path / "cfg")}
    e.update(env or {})
    return subprocess.run(["bash", str(VDISPLAY), *args], env=e, capture_output=True,
                          text=True, timeout=30)


def parse(out):
    first = out.splitlines()[0]
    return dict(kv.split("=", 1) for kv in first.split())


def test_vdisplay_flags(tmp_path):
    r = run_vd(tmp_path, "start", "--dry-run", "--width", "2796", "--height", "1290",
               "--refresh", "120", "--scale", "1.25", "--position", "left")
    assert r.returncode == 0, r.stderr
    f = parse(r.stdout)
    assert (f["mode"], f["refresh"], f["scale"], f["position"], f["source"]) == \
        ("2796x1290", "120", "1.25", "left", "args")
    assert "krfb-virtualmonitor --resolution 2796x1290" in r.stdout
    assert "output.Virtual-Monitor.scale.1.25" in r.stdout
    assert "position.-2237,0" in r.stdout          # 2796/1.25 logical width
    assert "not honoured" in r.stdout


@pytest.mark.parametrize("w,h,fps,scale", [(2360, 1640, 60, "1.5"), (2796, 1290, 120, "1.25"),
                                            (1920, 1080, 60, "1"), (3840, 2160, 60, "2"),
                                            (1366, 1024, 60, "1")])
def test_vdisplay_env_ui_scale_matches_python(tmp_path, w, h, fps, scale):
    r = run_vd(tmp_path, "start", "--ui", "--dry-run", env={
        "SUNSHINE_CLIENT_WIDTH": str(w), "SUNSHINE_CLIENT_HEIGHT": str(h),
        "SUNSHINE_CLIENT_FPS": str(fps)})
    f = parse(r.stdout)
    assert (f["mode"], f["refresh"], f["scale"], f["source"]) == (f"{w}x{h}", str(fps), scale, "env")
    assert float(scale) == dp.default_scale(w, h)


def test_vdisplay_games_get_canvas_scale_1(tmp_path):
    r = run_vd(tmp_path, "start", "--dry-run", env={
        "SUNSHINE_CLIENT_WIDTH": "3840", "SUNSHINE_CLIENT_HEIGHT": "2160"})
    assert parse(r.stdout)["scale"] == "1"


def test_vdisplay_position_above_and_default(tmp_path):
    r = run_vd(tmp_path, "start", "--dry-run", "--width", "1920", "--height", "1080",
               "--position", "above")
    assert "position.0,-1080" in r.stdout
    r = run_vd(tmp_path, "start", "--dry-run", "--width", "1920", "--height", "1080")
    assert "position.<panel_logical_width>,0" in r.stdout


def test_vdisplay_fallback_is_documented_not_silent(tmp_path):
    f = parse(run_vd(tmp_path, "start", "--dry-run").stdout)
    assert f["source"] == "fallback" and f["mode"] == "2360x1640"


def test_vdisplay_saved_size_beats_fallback_and_args_beat_saved(tmp_path):
    conf = tmp_path / "cfg" / "sunshine"
    conf.mkdir(parents=True)
    (conf / "vdisplay.conf").write_text("width=1600\nheight=900\n")
    assert parse(run_vd(tmp_path, "start", "--dry-run").stdout)["mode"] == "1600x900"
    f = parse(run_vd(tmp_path, "start", "--dry-run", "--width", "800", "--height", "600").stdout)
    assert f["source"] == "args" and f["mode"] == "800x600"


def test_vdisplay_res_positional_and_legacy_scale(tmp_path):
    f = parse(run_vd(tmp_path, "res", "1366x1024@60", "--scale", "1.5", "--dry-run").stdout)
    assert f["mode"] == "1366x1024" and f["scale"] == "1"   # --scale is the panel scale here


def test_vdisplay_profile_via_sunbeam_home(tmp_path):
    store = DeviceProfiles(str(tmp_path / ".config" / "sunbeam" / "devices.json"))
    store.set_override("uuid:U1", scale=1.75, position="left")
    store.learn(launch(2796, 1290, 120))
    r = run_vd(tmp_path, "start", "--ui", "--dry-run", env={
        "SUNBEAM_HOME": str(ROOT), "SUNSHINE_CLIENT_NAME": "Dev",
        "SUNSHINE_CLIENT_UNIQUE_ID": "U1", "PYTHONPATH": str(ROOT)})
    f = parse(r.stdout)
    assert (f["mode"], f["scale"], f["position"], f["source"]) == ("2796x1290", "1.75", "left", "profile")


@pytest.mark.parametrize("bad", [["--position", "diag"], ["--width", "100"],
                                  ["--scale", "abc"], ["--refresh", "x"]])
def test_vdisplay_rejects_bad_args(tmp_path, bad):
    assert run_vd(tmp_path, "start", "--dry-run", *bad).returncode == 2


def test_vdisplay_has_no_hardcoded_interfaces():
    text = VDISPLAY.read_text()
    assert "wlan0" not in text and "usb0" not in text and "eDP-1" not in text
