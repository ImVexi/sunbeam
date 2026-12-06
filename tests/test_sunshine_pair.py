"""Pairing submission: the payload has to match what Sunshine's own page sends.

Sunshine rejects the whole request before it looks at the PIN if the session is not
named in the field it expects, so a single wrong key turns a correct PIN into
"no active request" or a bare 400.
"""

import json
import os
import stat
from types import SimpleNamespace

from app.core.sunshine_pair import SunshinePairing


class _Recorder:
    def __init__(self, sessions):
        self.sessions = sessions
        self.payloads = []

    def pairings(self):
        return list(self.sessions)

    def _authed(self, method, payload):
        self.payloads.append(payload)
        return SimpleNamespace()  # urlopen is patched below


def test_submit_names_the_session_under_pairing_id(monkeypatch):
    pairer = SunshinePairing()
    session_id = "096de7adde129a02d64c00680ecf80f5"
    recorder = _Recorder([{"id": session_id, "name": "roth", "address": "10.0.0.35"}])

    monkeypatch.setattr(pairer, "credentials", lambda: ("admin", "secret"))
    monkeypatch.setattr(pairer, "pairings", recorder.pairings)
    monkeypatch.setattr(pairer, "_authed", recorder._authed)

    class _Response:
        status = 200

        def read(self):
            return b'{"status":true}'

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr("urllib.request.urlopen", lambda request, **kw: _Response())

    result = pairer.submit("2340")

    assert result["ok"] is True
    assert recorder.payloads, "nothing was posted"
    payload = recorder.payloads[0]
    assert payload["pin"] == "2340"
    assert payload["name"] == "roth"
    assert payload["pairing_id"] == session_id
    assert "id" not in payload


def test_submit_refuses_when_sunshine_holds_no_session(monkeypatch):
    pairer = SunshinePairing()
    monkeypatch.setattr(pairer, "credentials", lambda: ("admin", "secret"))
    monkeypatch.setattr(pairer, "pairings", lambda: [])

    result = pairer.submit("2340")

    assert result["ok"] is False
    assert "no pairing request" in result["error"]


def test_submit_asks_for_a_name_when_two_clients_are_waiting(monkeypatch):
    pairer = SunshinePairing()
    sessions = [
        {"id": "a" * 32, "name": "roth", "address": "10.0.0.35"},
        {"id": "b" * 32, "name": "tablet", "address": "10.0.0.36"},
    ]
    monkeypatch.setattr(pairer, "credentials", lambda: ("admin", "secret"))
    monkeypatch.setattr(pairer, "pairings", lambda: sessions)

    result = pairer.submit("2340")

    assert result["ok"] is False
    assert result["pairings"] == ["roth", "tablet"]


def test_check_credentials_is_a_read_only_get(monkeypatch):
    import urllib.error
    import urllib.request

    pairer = SunshinePairing()
    monkeypatch.setattr(pairer, "credentials", lambda: ("admin", "pw"))
    seen = []

    class _R:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake(request, **kw):
        seen.append((request.get_method(), request.full_url, request.data))
        return _R()

    monkeypatch.setattr(urllib.request, "urlopen", fake)
    assert pairer.check_credentials()["ok"] is True
    assert seen == [("GET", "https://127.0.0.1:47990/api/clients/list", None)]


def test_check_credentials_reports_wrong_password(monkeypatch):
    import io
    import urllib.error
    import urllib.request

    pairer = SunshinePairing()
    monkeypatch.setattr(pairer, "credentials", lambda: ("admin", "pw"))

    def fake(request, **kw):
        raise urllib.error.HTTPError(request.full_url, 401, "no", {}, io.BytesIO(b""))

    monkeypatch.setattr(urllib.request, "urlopen", fake)
    assert pairer.check_credentials() == {"ok": False, "error": "wrong password", "status": 401}


def test_service_credentials_probe_never_submits_a_pin():
    import inspect
    from app.core import service
    src = inspect.getsource(service.AppService._pairing_credentials)
    assert "submit(" not in src and "check_credentials" in src


def test_clear_sessions_refuses_while_a_client_is_attached(monkeypatch):
    import subprocess
    pairer = SunshinePairing()
    monkeypatch.setattr(pairer, "streaming", lambda: False)
    monkeypatch.setattr(pairer, "client_attached", lambda: (True, ["10.0.0.5:5000"]))
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: calls.append(a))
    result = pairer.clear_sessions()
    assert result["ok"] is False and calls == []


def test_clear_sessions_restarts_when_idle(monkeypatch):
    import subprocess
    import time
    pairer = SunshinePairing()
    monkeypatch.setattr(pairer, "streaming", lambda: False)
    monkeypatch.setattr(pairer, "client_attached", lambda: (False, []))
    monkeypatch.setattr(pairer, "pairings", lambda: [])
    monkeypatch.setattr(time, "sleep", lambda s: None)
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: calls.append(a[0]))
    assert pairer.clear_sessions()["ok"] is True
    assert calls and calls[0][-2:] == ["restart", "sunshine"]


def test_adopt_restarts_sunshine_when_write_fails_with_non_oserror(tmp_path, monkeypatch):
    import json
    import subprocess
    pairer = SunshinePairing()
    pairer._state_path = tmp_path / "state.json"
    pairer._state_path.write_text(json.dumps({"root": {"named_devices": []}}))
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda argv, **k: calls.append(argv[2]))

    from app.core import sunshine_pair

    def boom(*a, **k):
        raise UnicodeEncodeError("utf-8", "x", 0, 1, "bad")

    monkeypatch.setattr(sunshine_pair, "atomic_write", boom)
    result = pairer.adopt([("abcd", "pem")], "n")
    assert result["ok"] is False
    assert calls[0] == "stop" and calls[-1] == "start"


def test_atomic_write_creates_private_file_and_leaves_no_temp(tmp_path):
    import os
    import stat
    from app.core.sunshine_pair import atomic_write
    target = tmp_path / "creds.json"
    atomic_write(target, "secret", mode=0o600)
    assert target.read_text() == "secret"
    assert stat.S_IMODE(os.stat(target).st_mode) == 0o600
    assert [p.name for p in tmp_path.iterdir()] == ["creds.json"]


def test_atomic_write_failure_keeps_original(tmp_path, monkeypatch):
    import os
    import pytest
    from app.core.sunshine_pair import atomic_write
    target = tmp_path / "state.json"
    target.write_text("old")
    monkeypatch.setattr(os, "replace", lambda *a: (_ for _ in ()).throw(OSError("x")))
    with pytest.raises(OSError):
        atomic_write(target, "new")
    assert target.read_text() == "old"
    assert [p.name for p in tmp_path.iterdir()] == ["state.json"]


def test_settings_set_writes_atomically(tmp_path):
    from app.core.sunshine_settings import SunshineSettings
    conf = tmp_path / "sunshine.conf"
    conf.write_text("# c\n")
    import inspect
    from app.core import sunshine_settings
    assert "atomic_write" in inspect.getsource(sunshine_settings.SunshineSettings.set)


def _ss(monkeypatch, out):
    import subprocess
    monkeypatch.setattr(subprocess, "run",
                        lambda *a, **k: SimpleNamespace(stdout=out, returncode=0))


def test_local_port_is_exact():
    from app.core.sunshine_pair import local_port
    assert local_port("10.0.0.1:47989") == 47989
    assert local_port("[::1]:47989") == 47989
    assert local_port("10.0.0.1:147989") == 147989
    assert local_port("*") is None


def test_client_attached_ignores_foreign_peer_port(monkeypatch):
    pairer = SunshinePairing()
    # outbound connection from another app whose ephemeral port is 47989
    _ss(monkeypatch, "0 0 10.0.0.9:51000 1.2.3.4:47989\n")
    assert pairer.client_attached() == (False, [])
    _ss(monkeypatch, "0 0 10.0.0.9:47989 10.0.0.35:50000\n")
    assert pairer.client_attached() == (True, ["10.0.0.35:50000"])


def test_streaming_only_counts_local_video_ports(monkeypatch):
    pairer = SunshinePairing()
    _ss(monkeypatch, "0 0 10.0.0.9:40000 10.0.0.35:47998\n")
    assert pairer.streaming() is False
    _ss(monkeypatch, "0 0 10.0.0.9:47998 10.0.0.35:40000\n")
    assert pairer.streaming() is True
# -- credential storage -------------------------------------------------------


def test_set_credentials_is_private_even_with_a_permissive_umask(tmp_path):
    pairer = SunshinePairing(config_dir=tmp_path)
    previous = os.umask(0)
    try:
        pairer.set_credentials("admin", "s3cret")
    finally:
        os.umask(previous)

    path = tmp_path / "sunshine-web.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert json.loads(path.read_text()) == {"username": "admin", "password": "s3cret"}
    assert not [p.name for p in tmp_path.iterdir() if p.name.endswith(".tmp")]


def test_rewriting_credentials_never_leaves_a_readable_file(tmp_path):
    path = tmp_path / "sunshine-web.json"
    path.write_text(json.dumps({"username": "admin", "password": "old"}))
    os.chmod(path, 0o644)

    pairer = SunshinePairing(config_dir=tmp_path)
    pairer.set_credentials("admin", "new")

    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert pairer.credentials() == ("admin", "new")


def test_reading_credentials_repairs_a_world_readable_file(tmp_path):
    path = tmp_path / "sunshine-web.json"
    path.write_text(json.dumps({"username": "admin", "password": "old"}))
    os.chmod(path, 0o644)

    pairer = SunshinePairing(config_dir=tmp_path)

    assert pairer.credentials() == ("admin", "old")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
