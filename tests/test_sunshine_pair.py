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
