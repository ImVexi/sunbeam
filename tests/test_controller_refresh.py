"""Controller.refresh must not run its subprocess work on the caller's (UI) thread."""

import threading
import time

from app import main as app_main


def test_refresh_async_probes_off_the_calling_thread(monkeypatch):
    ctl = app_main.Controller()
    seen = {}
    done = threading.Event()

    def probe():
        seen["thread"] = threading.current_thread()
        return {"sunshine": "running"}

    monkeypatch.setattr(ctl, "probe_refresh", probe)
    results = []
    assert ctl.refresh_async(lambda r: (results.append(r), done.set()))
    assert done.wait(5)
    assert seen["thread"] is not threading.main_thread()
    assert results == [{"sunshine": "running"}]
    # State is only touched when the result is applied (on the UI thread).
    assert ctl.sunshine_status != "running"
    ctl.apply_refresh(results[0])
    assert ctl.sunshine_status == "running"


def test_refresh_async_is_single_flight(monkeypatch):
    ctl = app_main.Controller()
    gate = threading.Event()
    finished = threading.Event()
    monkeypatch.setattr(ctl, "probe_refresh", lambda: (gate.wait(5), {})[1])
    assert ctl.refresh_async(lambda r: finished.set())
    assert not ctl.refresh_async(lambda r: None)  # dropped, not queued
    gate.set()
    assert finished.wait(5)
    time.sleep(0.05)
    assert ctl.refresh_async(lambda r: None)


def test_probe_failure_is_reported_not_raised(monkeypatch):
    ctl = app_main.Controller()
    monkeypatch.setattr(ctl, "probe_refresh", lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    done = threading.Event()
    out = []
    ctl.refresh_async(lambda r: (out.append(r), done.set()))
    assert done.wait(5)
    ctl.apply_refresh(out[0])
    assert "boom" in ctl.last_error


def test_apply_refresh_publishes_display_state():
    ctl = app_main.Controller()
    ctl.apply_refresh({
        "display": {"targets": [], "resolutions": [], "resolution": "2360x1640",
                    "stream_live": True, "mode": "only",
                    "candidates": [{"kind": "usb_ncm", "interface": "usb0", "address": "10.0.0.2"}]},
        "sunshine": "running", "telemetry": ("cpu 1%", []),
    })
    assert ctl.stream_live and ctl.display_mode == "only"
    assert ctl.host_address == "10.0.0.2"
    assert ctl.connections[0]["selected"] is True
