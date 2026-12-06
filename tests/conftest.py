"""Pytest configuration and fixtures."""

import sys
from pathlib import Path

import pytest

# Add app directory to path for imports
app_dir = Path(__file__).parent.parent
sys.path.insert(0, str(app_dir))


class _SilentNotifier:
    """Stands in for the desktop during tests.

    AppService starts its client-link watcher during construction, and that watcher
    notifies on every transition. Without this the suite opens a real D-Bus connection
    and fails on any machine that has no notification server - the tests would then say
    more about the machine than about the code.
    """

    EVENT_LINK_UP = "link_up"
    EVENT_LINK_DOWN = "link_down"

    def __init__(self):
        self.calls = []

    def _record(self, event, *args, **kwargs):
        from app.core.notify import Delivery

        self.calls.append((event, args))
        return Delivery(delivered=True, accepted=True)

    def link_up(self, *args, **kwargs):
        return self._record(self.EVENT_LINK_UP, *args, **kwargs)

    def link_down(self, *args, **kwargs):
        return self._record(self.EVENT_LINK_DOWN, *args, **kwargs)


@pytest.fixture(autouse=True)
def silent_notifier(monkeypatch):
    """Keep every test off the real notification bus."""
    from app.core import service as service_module

    notifier = _SilentNotifier()
    monkeypatch.setattr(service_module, "notify", notifier)
    return notifier


@pytest.fixture(autouse=True)
def _isolated_service_lock(tmp_path, monkeypatch):
    """Never contend for (or hold) the real user's service lock during tests."""
    from app.core import instance_lock

    monkeypatch.setenv("SUNBEAM_SERVICE_LOCK", str(tmp_path / "sunbeam-service.lock"))
    yield
    instance_lock.release()
