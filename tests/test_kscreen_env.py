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
