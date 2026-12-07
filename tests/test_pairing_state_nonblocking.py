"""A hung Sunshine web server must not block the window's first paint."""
import threading
import time
from types import SimpleNamespace

from app.core.service import AppService


def test_pairing_state_returns_fast_when_sunshine_hangs():
    release = threading.Event()
    pairer = SimpleNamespace(has_credentials=lambda: True,
                             pairings=lambda: (release.wait(5), [])[1])
    svc = AppService.__new__(AppService)
    svc._pending_cache = (0.0, [])
    svc._settings = {}
    svc._pair_state = None
    svc.pairing = lambda: pairer
    svc.trusted_link = lambda address: ""
    started = time.monotonic()
    state = svc.pairing_state()
    elapsed = time.monotonic() - started
    release.set()
    assert elapsed < 1.0
    assert state["pending"] == []
