"""Sunshine /api/pin client: mocked HTTP only, no network, no restarts."""
import io
import json
import os
import subprocess
import urllib.error

import pytest

from app.core.sunshine_pair import SunshinePairing

SID = "096de7adde129a02d64c00680ecf80f5"


class _Resp:
    def __init__(self, status=200, body=None):
        self.status = status
        self._body = json.dumps(body if body is not None else {}).encode()

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class Fake:
    """Routes urlopen by HTTP method; records (method, payload)."""

    def __init__(self, monkeypatch, get=None, post=None, delete=None):
        self.routes = {"GET": get, "POST": post, "DELETE": delete}
        self.calls = []
        monkeypatch.setattr("urllib.request.urlopen", self._open)
        monkeypatch.setattr(subprocess, "run", self._forbid)

    @staticmethod
    def _forbid(*a, **k):
        raise AssertionError(f"subprocess must not run: {a}")

    def _open(self, request, **kw):
        method = request.get_method()
        payload = json.loads(request.data) if request.data else None
        self.calls.append((method, payload))
        route = self.routes[method]
        if isinstance(route, Exception):
            raise route
        if isinstance(route, int):
            raise urllib.error.HTTPError(request.full_url, route, "x", {}, io.BytesIO(b"{}"))
        return _Resp(*route) if isinstance(route, tuple) else _Resp(200, route)


def _pairer(tmp_path):
    p = SunshinePairing(config_dir=tmp_path)
    p.set_credentials("admin", "secret")
    return p


def _rows(*names):
    return {"pairings": [{"id": f"{i:032x}", "name": n, "address": f"10.0.0.{i}"}
                         for i, n in enumerate(names, 1)]}


def test_wrong_pin_is_an_error_not_success(monkeypatch, tmp_path):
    Fake(monkeypatch, get=_rows("roth"), post={"status": False})
    result = _pairer(tmp_path).submit("1234")
    assert result["ok"] is False and "Wrong PIN" in result["error"]


def test_password_rejected_surfaces(monkeypatch, tmp_path):
    Fake(monkeypatch, get=401)
    p = _pairer(tmp_path)
    assert p.pairings_status() == ([], "Sunshine rejected the saved password")
    assert p.submit("1234")["error"] == "Sunshine rejected the saved password"
    assert p.pairings() == []


def test_sunshine_down_surfaces(monkeypatch, tmp_path):
    Fake(monkeypatch, get=urllib.error.URLError("refused"))
    p = _pairer(tmp_path)
    assert p.pairings_status() == ([], "Sunshine is not answering")
    assert p.check_credentials() == (False, "Sunshine is not answering")


def test_pin_with_leading_zero_accepted(monkeypatch, tmp_path):
    fake = Fake(monkeypatch, get=_rows("roth"), post={"status": True})
    assert _pairer(tmp_path).submit(" 0123 ")["ok"] is True
    method, payload = fake.calls[-1]
    assert method == "POST" and payload["pin"] == "0123"


@pytest.mark.parametrize("pin", ["123", "12345", "²²²²", "١٢٣٤", "12 34", "abcd", ""])
def test_bad_pins_rejected_without_http(monkeypatch, tmp_path, pin):
    fake = Fake(monkeypatch, get=_rows("roth"))
    assert _pairer(tmp_path).submit(pin)["ok"] is False
    assert fake.calls == []


def test_submit_uses_pairing_id(monkeypatch, tmp_path):
    fake = Fake(monkeypatch, get=_rows("roth", "roth"), post={"status": True})
    target = f"{2:032x}"
    assert _pairer(tmp_path).submit("1111", "roth", target)["ok"] is True
    assert fake.calls[-1][1]["pairing_id"] == target


def test_same_named_sessions_require_id(monkeypatch, tmp_path):
    fake = Fake(monkeypatch, get=_rows("roth", "roth"), post={"status": True})
    result = _pairer(tmp_path).submit("1111", "roth")
    assert result["ok"] is False
    assert all(m != "POST" for m, _ in fake.calls)


def test_unique_name_matches(monkeypatch, tmp_path):
    fake = Fake(monkeypatch, get=_rows("roth", "tab"), post={"status": True})
    assert _pairer(tmp_path).submit("1111", "tab")["ok"] is True
    assert fake.calls[-1][1]["pairing_id"] == f"{2:032x}"


def test_vanished_id_is_reported(monkeypatch, tmp_path):
    Fake(monkeypatch, get=_rows("roth"))
    assert "gone" in _pairer(tmp_path).submit("1111", "", "f" * 32)["error"]


def test_already_exists_never_restarts(monkeypatch, tmp_path):
    Fake(monkeypatch, get=_rows("roth"), post=409)
    result = _pairer(tmp_path).submit("1111")
    assert result["ok"] is False  # _forbid would raise on any systemctl call


def test_credential_check_is_get_only(monkeypatch, tmp_path):
    fake = Fake(monkeypatch, get=_rows())
    assert _pairer(tmp_path).check_credentials() == (True, None)
    assert [m for m, _ in fake.calls] == ["GET"]


def test_cancel_uses_delete(monkeypatch, tmp_path):
    fake = Fake(monkeypatch, delete={"status": True})
    assert _pairer(tmp_path).cancel(SID)["ok"] is True
    assert fake.calls == [("DELETE", {"pairing_id": SID})]
    Fake(monkeypatch, delete={"status": False})
    assert _pairer(tmp_path).cancel(SID)["ok"] is False


def test_credentials_file_is_private(tmp_path):
    p = _pairer(tmp_path)
    assert os.stat(p._creds_path).st_mode & 0o777 == 0o600


def test_peers_none_when_ss_fails(monkeypatch):
    from types import SimpleNamespace
    from app.core.sunshine_pair import SunshinePairing

    pairer = SunshinePairing.__new__(SunshinePairing)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError("no ss")))
    assert pairer.peers() is None
    monkeypatch.setattr(subprocess, "run",
                        lambda *a, **k: SimpleNamespace(returncode=1, stdout=""))
    assert pairer.peers() is None
    monkeypatch.setattr(subprocess, "run",
                        lambda *a, **k: SimpleNamespace(returncode=0, stdout=""))
    assert pairer.peers() == []
