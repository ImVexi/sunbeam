"""Pairing watcher + commands: dead sessions are cancelled, Sunshine is never restarted."""
from __future__ import annotations

import subprocess
from types import SimpleNamespace


from app.core.service import IDLE_PAIR_INTERVAL


def _service(monkeypatch, tmp_path):
    from app.core.service import AppService

    monkeypatch.setattr(AppService, "_install_pairing_watch", lambda self: None)
    monkeypatch.setattr(AppService, "_install_touch_hooks", lambda self: None)
    service = AppService(SimpleNamespace(stream_live=False, display_mode="extended"),
                         theme=None, sunshine=None, audit_path=str(tmp_path / "audit.log"))
    service.trusted_link = lambda address: "cable" if address else ""

    def forbid(*a, **k):
        raise AssertionError(f"no subprocess allowed in pairing paths: {a}")

    monkeypatch.setattr(subprocess, "run", forbid)
    return service


class FakeSunshine:
    def __init__(self, sessions=(), peers=(), error=None):
        self.sessions = [dict(s) for s in sessions]
        self.live = None if peers is None else list(peers)
        self.error = error
        self.calls = []
        self.audits = []

    def has_credentials(self): return True
    def clients(self): return ["old-phone"]
    def client_attached(self):
        live = self.live or []
        return bool(live) or bool(self.sessions), [p + ":5000" for p in live]
    def peers(self): return None if self.live is None else list(self.live)

    def pairings_status(self):
        self.calls.append("list")
        return list(self.sessions), self.error

    def cancel(self, pid):
        self.calls.append(("cancel", pid))
        self.sessions = [s for s in self.sessions if s["id"] != pid]
        return {"ok": True}

    def submit(self, pin, name="", pairing_id=None):
        self.calls.append(("submit", pin, name, pairing_id))
        if pin == "0000":
            return {"ok": False, "error": "Wrong PIN, or the device stopped waiting"}
        self.sessions = [s for s in self.sessions if s["id"] != pairing_id]
        return {"ok": True}

    def check_credentials(self):
        self.calls.append("check")
        return True, None


def S(i, addr):
    return {"id": f"{i:032x}", "name": "roth", "address": addr}


def test_idle_tick_makes_no_http_calls(monkeypatch, tmp_path):
    service = _service(monkeypatch, tmp_path)
    service._pairer = FakeSunshine()
    assert service._pair_tick() == IDLE_PAIR_INTERVAL <= 5.0
    assert service._pairer.calls == []


def _ticks(service, n, step=2.0):
    for _ in range(n):
        service._pair_tick()
        service._t += step


def _clocked(service):
    service._t = 100.0
    service._clock = lambda: service._t
    return service


def test_dead_session_cancelled_after_two_misses_and_age(monkeypatch, tmp_path):
    service = _clocked(_service(monkeypatch, tmp_path))
    fake = service._pairer = FakeSunshine([S(1, "10.0.0.5")], peers=["10.0.0.9"])
    assert service._pair_tick() == 2.0          # miss 1, age 0
    service._t += 2.0
    service._pair_tick()                        # miss 2, age 2 < 4
    assert not any(isinstance(c, tuple) for c in fake.calls)
    service._t += 2.0
    service._pair_tick()                        # miss 3, age 4
    assert ("cancel", f"{1:032x}") in fake.calls
    assert "pairing.cancel_dead" in (tmp_path / "audit.log").read_text()
    assert service.pairing_snapshot()["pending"] == []


def test_two_misses_but_too_young_is_kept(monkeypatch, tmp_path):
    service = _clocked(_service(monkeypatch, tmp_path))
    fake = service._pairer = FakeSunshine([S(1, "10.0.0.5")], peers=["10.0.0.9"])
    _ticks(service, 2, step=1.0)
    assert not any(isinstance(c, tuple) for c in fake.calls)


def test_single_miss_is_kept_and_presence_resets(monkeypatch, tmp_path):
    service = _clocked(_service(monkeypatch, tmp_path))
    fake = service._pairer = FakeSunshine([S(1, "10.0.0.5")], peers=["10.0.0.9"])
    _ticks(service, 1, step=10.0)               # one miss, old enough
    fake.live = ["10.0.0.5"]
    _ticks(service, 1, step=10.0)               # present: reset
    fake.live = ["10.0.0.9"]
    _ticks(service, 1, step=10.0)               # one miss again
    assert not any(isinstance(c, tuple) for c in fake.calls)
    _ticks(service, 1, step=10.0)               # second consecutive miss
    assert ("cancel", f"{1:032x}") in fake.calls


def test_ss_failure_never_cancels(monkeypatch, tmp_path):
    service = _clocked(_service(monkeypatch, tmp_path))
    fake = service._pairer = FakeSunshine([S(1, "10.0.0.5")], peers=None)
    _ticks(service, 5, step=10.0)
    assert not any(isinstance(c, tuple) for c in fake.calls)
    assert len(service.pairing_snapshot()["pending"]) == 1


def test_forgotten_ids_are_dropped(monkeypatch, tmp_path):
    service = _clocked(_service(monkeypatch, tmp_path))
    fake = service._pairer = FakeSunshine([S(1, "10.0.0.5")], peers=["10.0.0.9"])
    _ticks(service, 1)
    assert f"{1:032x}" in service._pair_track
    fake.sessions = []
    _ticks(service, 1)
    assert service._pair_track == {}


def test_cached_snapshot_never_hits_network(monkeypatch, tmp_path):
    service = _service(monkeypatch, tmp_path)

    class Boom(FakeSunshine):
        def pairings_status(self): raise AssertionError("network")
        def clients(self): raise AssertionError("network")

    service._pairer = Boom([S(1, "a")])
    assert service.cached_pairing_snapshot()["pending"] == []
    service._pair_snap = (0.0, {"pending": [S(1, "a")], "error": None, "paired": ["x"]})
    assert service.cached_pairing_snapshot()["paired"] == ["x"]


def test_refresh_async_updates_cache(monkeypatch, tmp_path):
    import threading
    service = _service(monkeypatch, tmp_path)
    service._pairer = FakeSunshine([S(1, "10.0.0.5")])
    ev = threading.Event()
    service.refresh_pairing_async(ev.set)
    assert ev.wait(3)
    assert len(service.cached_pairing_snapshot()["pending"]) == 1


def test_clear_unknown_id_is_an_error(monkeypatch, tmp_path):
    service = _service(monkeypatch, tmp_path)
    service._pairer = FakeSunshine([S(1, "a")])
    result = service.execute("pairing.clear", {"id": "nope"})
    assert result["ok"] is False and "gone" in result["error"]


def test_no_auto_in_pairing_state(monkeypatch, tmp_path):
    service = _service(monkeypatch, tmp_path)
    service._pairer = FakeSunshine()
    assert "auto" not in service.pairing_state()
    assert "auto" not in service.pairing_snapshot()


def test_live_session_is_kept(monkeypatch, tmp_path):
    service = _service(monkeypatch, tmp_path)
    fake = service._pairer = FakeSunshine([S(1, "10.0.0.5")], peers=["10.0.0.5"])
    service._pair_tick()
    assert not any(isinstance(c, tuple) for c in fake.calls)
    assert len(service.pairing_snapshot()["pending"]) == 1


def test_scenario_device_disappears(monkeypatch, tmp_path):
    service = _clocked(_service(monkeypatch, tmp_path))
    fake = service._pairer = FakeSunshine([S(1, "10.0.0.5")], peers=["10.0.0.5"])
    service._pair_tick()
    assert len(service.pairing_snapshot()["pending"]) == 1
    fake.live = []  # device goes away; the pending row is still known
    _ticks(service, 3)
    assert service.pairing_snapshot(max_age=0)["pending"] == []
    assert service._pair_tick() == IDLE_PAIR_INTERVAL


def test_snapshot_cached_two_seconds(monkeypatch, tmp_path):
    service = _service(monkeypatch, tmp_path)
    fake = service._pairer = FakeSunshine([S(1, "10.0.0.5")], peers=["10.0.0.5"])
    service.pairing_snapshot(); service.pairing_snapshot()
    assert fake.calls.count("list") == 1
    snap = service.pairing_snapshot()
    assert snap["pending"][0]["link"] == "cable" and snap["paired"] == ["old-phone"]


def test_snapshot_carries_error(monkeypatch, tmp_path):
    service = _service(monkeypatch, tmp_path)
    service._pairer = FakeSunshine(error="Sunshine rejected the saved password")
    assert service.pairing_snapshot()["error"] == "Sunshine rejected the saved password"
    assert service.pairing_state()["error"] == "Sunshine rejected the saved password"


def test_pin_success_invalidates_cache(monkeypatch, tmp_path):
    service = _service(monkeypatch, tmp_path)
    fake = service._pairer = FakeSunshine([S(1, "10.0.0.5")])
    assert len(service.pairing_snapshot()["pending"]) == 1
    result = service.execute("pairing.pin", {"pin": "1234", "id": f"{1:032x}", "name": "roth"})
    assert result["ok"] is True
    assert ("submit", "1234", "roth", f"{1:032x}") in fake.calls
    assert service.pairing_snapshot()["pending"] == []


def test_pin_failure_reports_error(monkeypatch, tmp_path):
    service = _service(monkeypatch, tmp_path)
    service._pairer = FakeSunshine([S(1, "10.0.0.5")])
    result = service.execute("pairing.pin", {"pin": "0000", "id": f"{1:032x}"})
    assert result["ok"] is False and "Wrong PIN" in result["error"]
    assert "0000" not in str(service._pair_state)


def test_clear_one_and_all_without_restart(monkeypatch, tmp_path):
    service = _service(monkeypatch, tmp_path)
    fake = service._pairer = FakeSunshine([S(1, "a"), S(2, "b"), S(3, "c")])
    assert service.execute("pairing.clear", {"id": f"{2:032x}"})["ok"] is True
    assert [s["id"] for s in fake.sessions] == [f"{1:032x}", f"{3:032x}"]
    assert service.pairing_snapshot()["pending"][0]["id"] == f"{1:032x}"
    assert service.execute("pairing.clear", {})["ok"] is True
    assert fake.sessions == []


def test_clear_reports_sunshine_error(monkeypatch, tmp_path):
    service = _service(monkeypatch, tmp_path)
    service._pairer = FakeSunshine(error="Sunshine is not answering")
    result = service.execute("pairing.clear", {})
    assert result["ok"] is False and "not answering" in result["error"]


def test_credentials_use_read_only_check(monkeypatch, tmp_path):
    service = _service(monkeypatch, tmp_path)
    fake = service._pairer = FakeSunshine()
    fake.set_credentials = lambda u, p: fake.calls.append("set")
    state = service.execute("pairing.credentials", {"password": "x"})["data"]
    assert state["probe"]["ok"] is True
    assert "check" in fake.calls and not any(isinstance(c, tuple) and c[0] == "submit"
                                              for c in fake.calls)


def test_trusted_link_accepts_our_hotspot_profile_without_runtime_state(monkeypatch, tmp_path):
    from app.core.service import AppService

    monkeypatch.setattr(AppService, "_install_pairing_watch", lambda self: None)
    monkeypatch.setattr(AppService, "_install_touch_hooks", lambda self: None)
    service = AppService(SimpleNamespace(stream_live=False, display_mode="extended"),
                         theme=None, sunshine=None, audit_path=str(tmp_path / "a.log"))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(
        stdout="10.42.0.23 dev wlan0 src 10.42.0.1"))
    service.network_caps = lambda: {"adapters": [
        {"interface": "wlan0", "kind": "wifi", "connection": "ipad-bridge-hotspot"}]}
    service.network_state = lambda: {"hotspot": {"running": False}}
    assert service.trusted_link("10.42.0.23") == "hotspot (wlan0)"
    service.network_caps = lambda: {"adapters": [
        {"interface": "wlan0", "kind": "wifi", "connection": "HomeWiFi"}]}
    assert service.trusted_link("10.42.0.23") == ""
