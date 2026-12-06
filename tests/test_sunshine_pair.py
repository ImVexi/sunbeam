"""Pairing submission: the payload has to match what Sunshine's own page sends.

Sunshine rejects the whole request before it looks at the PIN if the session is not
named in the field it expects, so a single wrong key turns a correct PIN into
"no active request" or a bare 400.
"""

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


def test_new_certificates_reads_the_journal_when_log_lacks_them(monkeypatch, tmp_path):
    from app.core import sunshine_pair as sp

    pairer = sp.SunshinePairing.__new__(sp.SunshinePairing)
    pairer._log_path = tmp_path / "sunshine.log"
    pairer._log_path.write_text("no certs here\n")
    monkeypatch.setattr(sp.SunshinePairing, "paired_fingerprints", lambda self: [])
    monkeypatch.setattr(sp.SunshinePairing, "_fingerprint", staticmethod(lambda pem: "fp-" + pem[28:34]))
    monkeypatch.setattr(sp.SunshinePairing, "_journal_text", staticmethod(
        lambda: "-----BEGIN CERTIFICATE-----\nABCDEF\n-----END CERTIFICATE-----\n"))
    assert [fp for fp, _ in pairer.new_certificates()] == ["fp-ABCDEF"]
