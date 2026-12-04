"""kscreen-doctor call sites run under the C locale."""
import os

from app.core import environment, kscreen


def test_env_for_kscreen_doctor_forces_c_locale_and_keeps_env(monkeypatch):
    monkeypatch.setenv("LC_ALL", "de_DE.UTF-8")
    monkeypatch.setenv("SUNBEAM_KEEP", "1")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    env = environment._env_for(["kscreen-doctor", "-o"])
    assert env["LC_ALL"] == "C" and env["LANG"] == "C"
    assert env["SUNBEAM_KEEP"] == "1"
    assert "QT_QPA_PLATFORM" not in env


def test_env_for_other_tools_is_untouched(monkeypatch):
    monkeypatch.setenv("LC_ALL", "de_DE.UTF-8")
    assert environment._env_for(["vainfo"])["LC_ALL"] == "de_DE.UTF-8"


def test_run_for_parser_passes_c_locale(monkeypatch):
    seen = {}

    def fake_run(argv, **kw):
        seen.update(kw)
        class R:
            stdout, stderr, returncode = "", "", 0
        return R()

    monkeypatch.setattr("subprocess.run", fake_run)
    environment._run_for_parser(["kscreen-doctor", "-o"])
    assert seen["env"]["LC_ALL"] == "C"


def test_doctor_default_runner_uses_doctor_env(monkeypatch):
    from app.core import doctor
    seen = {}

    def fake_run(argv, **kw):
        seen.update(kw)
        class R:
            stdout, stderr, returncode = "", "", 0
        return R()

    monkeypatch.setenv("SUNBEAM_KEEP", "1")
    monkeypatch.setattr(doctor.subprocess, "run", fake_run)
    doctor._default_runner(["kscreen-doctor", "-o"])
    assert seen["env"]["LC_ALL"] == "C" and seen["env"]["SUNBEAM_KEEP"] == "1"


def test_unrelated_lines_do_not_open_outputs_or_add_modes():
    text = (
        "Note: 5 apples\n"
        "Output: 1 eDP-1 abc\n"
        "    connected\n"
        "    see 1:1920x1080@60.00 in the log\n"
        "1:1920x1080@60.00\n"
        "    Modes:  1:1920x1080@60.00*! 2:1280x720@60.00\n"
        "    Geometry: 0,0 1920x1080\n"
    ).replace("\\\n", "\n")
    outs = kscreen.parse_kscreen_doctor_output(text)
    assert [o.name for o in outs] == ["eDP-1"]
    assert [m.id for m in outs[0].modes] == [1, 2]


def test_localized_modes_label_still_parses():
    text = "Output: 1 HDMI-A-1\n    Modi:  1:1920x1080@60.00*!\n"
    out = kscreen.parse_kscreen_doctor_output(text)[0]
    assert out.current_mode.width == 1920


def test_localized_output_header_still_parses():
    out = kscreen.parse_kscreen_doctor_output("Ausgabe: 2 DP-3 uuid\n")
    assert out[0].name == "DP-3" and out[0].index == 2
