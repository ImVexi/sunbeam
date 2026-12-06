"""The pairing watcher must not poll Sunshine when there is nothing to pair.

An idle machine used to send an HTTPS GET to /api/pin every two seconds forever, which
showed up as dozens of requests a minute in Sunshine's log. The cheap local socket check
is enough to tell whether anybody is trying to pair; only then is the HTTP call worth it.
"""
from __future__ import annotations

import time
from types import SimpleNamespace


def _service(monkeypatch, tmp_path):
    from app.core.service import AppService

    # The watcher threads would race the assertions below (and one of them would call the
    # real SunshinePairing); the tick itself is what these tests exercise.
    monkeypatch.setattr(AppService, "_install_pairing_watch", lambda self: None)
    monkeypatch.setattr(AppService, "_install_touch_hooks", lambda self: None)

    service = AppService(SimpleNamespace(stream_live=False, display_mode="extended"),
                         theme=None, sunshine=None,
                         audit_path=str(tmp_path / "audit.log"))
    service._audit_pairing = lambda row: None
    return service


def _pairer(attached, rows, calls):
    def pairings():
        calls.append("pairings")
        return rows

    def approve(trusted, auto=True):
        calls.append("approve")
        return []

    return SimpleNamespace(
        client_attached=lambda: (attached, ["10.0.0.35:5000"] if attached else []),
        pairings=pairings,
        approve_if_trusted=approve,
        streaming=lambda: False,
        new_certificates=lambda: [],
        peers=lambda: [],
    )


def test_idle_tick_skips_pairings_and_sleeps_thirty_seconds(monkeypatch, tmp_path):
    """No client, no known session: do not touch /api/pin at all."""
    service = _service(monkeypatch, tmp_path)
    calls = []
    pairer = _pairer(False, [], calls)

    def forbidden():
        raise AssertionError("pairings() must not be called while idle")

    pairer.pairings = forbidden
    service._pairer = pairer

    from app.core.service import IDLE_PAIR_INTERVAL

    assert service._pair_tick() == IDLE_PAIR_INTERVAL
    assert IDLE_PAIR_INTERVAL <= 5.0
    assert calls == []


def test_attached_client_keeps_the_two_second_cadence(monkeypatch, tmp_path):
    """A client on the control channel means a pairing attempt may be live."""
    service = _service(monkeypatch, tmp_path)
    calls = []
    rows = [{"id": "a" * 32, "name": "roth", "address": "10.0.0.35"}]
    pairer = _pairer(True, rows, calls)
    service._pairer = pairer

    assert service._pair_tick() == 2.0
    assert "approve" in calls
    assert calls.count("pairings") == 1


def test_known_session_keeps_polling_even_between_client_connections(monkeypatch, tmp_path):
    """A session we have already seen is still pending, so keep watching it."""
    service = _service(monkeypatch, tmp_path)
    calls = []
    rows = [{"id": "b" * 32, "name": "roth", "address": "10.0.0.35"}]
    pairer = _pairer(False, rows, calls)
    service._pairer = pairer
    service._last_pairings = (time.time(), rows)

    assert service._pair_tick() == 2.0
    assert calls.count("pairings") == 1


def test_cached_pairings_returns_the_last_snapshot_without_another_request(
        monkeypatch, tmp_path):
    service = _service(monkeypatch, tmp_path)
    calls = []
    rows = [{"id": "c" * 32, "name": "roth", "address": "10.0.0.35"}]
    pairer = _pairer(True, rows, calls)
    service._pairer = pairer

    service._pair_tick()

    assert service.cached_pairings(5) == rows
    assert calls.count("pairings") == 1


def test_cached_pairings_is_none_once_the_snapshot_is_too_old(monkeypatch, tmp_path):
    service = _service(monkeypatch, tmp_path)
    service._last_pairings = (time.time() - 10, [{"id": "d" * 32, "name": "roth"}])

    assert service.cached_pairings(5) is None


def _clear_pairer(attached, calls):
    return SimpleNamespace(
        client_attached=lambda: (attached, ["10.42.1.43:53554"] if attached else []),
        clear_sessions=lambda: calls.append("clear") or {"ok": True, "remaining": []},
    )


def test_clear_refuses_while_a_device_is_mid_pairing(monkeypatch, tmp_path):
    import pytest
    from app.core.service import ServiceError

    service = _service(monkeypatch, tmp_path)
    calls = []
    service._pairer = _clear_pairer(True, calls)
    with pytest.raises(ServiceError):
        service._pairing_clear({})
    assert calls == []


def test_clear_runs_when_no_device_is_attached(monkeypatch, tmp_path):
    service = _service(monkeypatch, tmp_path)
    calls = []
    service._pairer = _clear_pairer(False, calls)
    assert service._pairing_clear({})["ok"] is True
    assert calls == ["clear"]


def test_clear_force_overrides_the_guard(monkeypatch, tmp_path):
    service = _service(monkeypatch, tmp_path)
    calls = []
    service._pairer = _clear_pairer(True, calls)
    service._pairing_clear({"force": True})
    assert calls == ["clear"]


def _adopt_pairer(sessions, calls, certs=(("fp-old", "OLD"), ("fp-new", "NEW"))):
    def adopt(certificates, name):
        calls.append([fp for fp, _ in certificates])
        return {"ok": True, "added": [fp for fp, _ in certificates]}

    return SimpleNamespace(
        streaming=lambda: False,
        pairings=lambda: sessions,
        new_certificates=lambda: list(certs),
        peers=lambda: ["10.42.1.43"],
        adopt=adopt,
    )


def test_adopt_proceeds_when_pending_session_is_on_a_trusted_link(monkeypatch, tmp_path):
    service = _service(monkeypatch, tmp_path)
    service.trusted_link = lambda addr: "USB (usb0)" if addr.startswith("10.42.") else ""
    calls = []
    pairer = _adopt_pairer([{"address": "10.42.1.43", "id": "x"}], calls)
    service._adopt_trusted_clients(pairer, True)
    assert calls == [["fp-new"]]  # newest certificate only


def test_adopt_skips_when_a_pending_session_is_untrusted(monkeypatch, tmp_path):
    service = _service(monkeypatch, tmp_path)
    service.trusted_link = lambda addr: "USB (usb0)" if addr.startswith("10.42.") else ""
    calls = []
    pairer = _adopt_pairer([{"address": "10.0.0.50", "id": "x"}], calls)
    service._adopt_trusted_clients(pairer, True)
    assert calls == []


def test_adopt_disabled_by_switch(monkeypatch, tmp_path):
    service = _service(monkeypatch, tmp_path)
    service.trusted_link = lambda addr: "USB (usb0)"
    service._save_settings = lambda: None
    service._pairing_auto({"enabled": False})
    assert service.pairing_settings() == {"auto_pair": False}
    calls = []
    service._adopt_trusted_clients(_adopt_pairer([], calls), service.pairing_settings()["auto_pair"])
    assert calls == []


def test_trusted_link_accepts_our_hotspot_profile_without_runtime_state(monkeypatch, tmp_path):
    import subprocess as _sp

    service = _service(monkeypatch, tmp_path)
    monkeypatch.setattr(_sp, "run", lambda *a, **k: SimpleNamespace(
        stdout="10.42.0.23 dev wlan0 src 10.42.0.1"))
    service.network_caps = lambda: {"adapters": [
        {"interface": "wlan0", "kind": "wifi", "connection": "ipad-bridge-hotspot"}]}
    service.network_state = lambda: {"hotspot": {"running": False}}
    assert service.trusted_link("10.42.0.23") == "hotspot (wlan0)"
    service.network_caps = lambda: {"adapters": [
        {"interface": "wlan0", "kind": "wifi", "connection": "HomeWiFi"}]}
    assert service.trusted_link("10.42.0.23") == ""
