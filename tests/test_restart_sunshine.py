"""B29: restart_sunshine reports failure, honours the unit name, refuses mid-stream."""
import subprocess
from types import SimpleNamespace

import pytest

from app.main import Controller


def _ctl():
    return Controller.__new__(Controller)


def test_restart_success(monkeypatch):
    seen = []
    monkeypatch.setattr("app.core.sunshine.active_stream_peer", lambda: "")
    monkeypatch.setattr(subprocess, "run", lambda argv, **k: (seen.append((argv, k)),
                        SimpleNamespace(returncode=0, stderr=""))[1])
    ctl = _ctl()
    assert ctl.restart_sunshine() is True
    assert seen[0][0] == ["systemctl", "--user", "restart", "sunshine"]
    assert seen[0][1]["timeout"] >= 30


def test_restart_unit_override(monkeypatch):
    seen = []
    monkeypatch.setenv("SUNBEAM_SUNSHINE_UNIT", "app-dev.lizardbyte.app.Sunshine.service")
    monkeypatch.setattr("app.core.sunshine.active_stream_peer", lambda: "")
    monkeypatch.setattr(subprocess, "run", lambda argv, **k: (seen.append(argv),
                        SimpleNamespace(returncode=0, stderr=""))[1])
    _ctl().restart_sunshine()
    assert seen[0][-1] == "app-dev.lizardbyte.app.Sunshine.service"


def test_restart_failure_sets_error(monkeypatch):
    monkeypatch.setattr("app.core.sunshine.active_stream_peer", lambda: "")
    monkeypatch.setattr(subprocess, "run",
                        lambda *a, **k: SimpleNamespace(returncode=5, stderr="Unit not found"))
    ctl = _ctl()
    assert ctl.restart_sunshine() is False
    assert "Unit not found" in ctl.last_error


def test_restart_refused_while_streaming(monkeypatch):
    called = []
    monkeypatch.setattr("app.core.sunshine.active_stream_peer", lambda: "10.0.0.35")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: called.append(1))
    ctl = _ctl()
    assert ctl.restart_sunshine() is False and not called
    assert "streaming" in ctl.last_error


def test_restart_timeout(monkeypatch):
    monkeypatch.setattr("app.core.sunshine.active_stream_peer", lambda: "")

    def boom(*a, **k):
        raise subprocess.TimeoutExpired("systemctl", 40)

    monkeypatch.setattr(subprocess, "run", boom)
    ctl = _ctl()
    assert ctl.restart_sunshine() is False and "timed out" in ctl.last_error
