import json
import math

import pytest

from app.core.service import AppService
from app.core.sunshine_settings import SunshineSettings
from app.core.theme import ThemeManager


class Controller:
    host_address = "10.0.0.199"
    connections = []


@pytest.fixture()
def service(tmp_path):
    return AppService(Controller(), ThemeManager(), SunshineSettings(),
                      audit_path=str(tmp_path / "audit.log"))


# -- speed report sanitising -------------------------------------------------


@pytest.mark.parametrize("value,expected", [
    (94.2, 94.2),
    ("56.8", 56.8),
    (-5, 0.0),
    (float("inf"), 0.0),
    (float("-inf"), 0.0),
    (float("nan"), 0.0),
    (None, 0.0),
    ("abc", 0.0),
    ([], 0.0),
    (1e12, 100_000.0),
])
def test_rate_sanitiser(service, value, expected):
    assert service._rate(value) == expected


def test_speed_report_never_produces_non_finite_state(service):
    sample = service.execute("speed.report",
                             {"down_mbps": float("inf"), "up_mbps": -3,
                              "latency_ms": "nan", "jitter_ms": None}, "test")["data"]
    assert sample["down_mbps"] == 0.0
    assert sample["up_mbps"] == 0.0
    assert all(math.isfinite(sample[key]) for key in
               ("down_mbps", "up_mbps", "latency_ms", "jitter_ms"))
    # The whole payload must survive a strict JSON encoder, which is what browsers use.
    json.dumps(service.state(), allow_nan=False)


def test_speed_report_caps_method_length(service):
    sample = service.execute("speed.report", {"method": "x" * 200}, "test")["data"]
    assert len(sample["method"]) <= 40


def test_state_is_strict_json_with_a_poisoned_history(service):
    for payload in ({"down_mbps": float("inf")}, {"down_mbps": float("nan")},
                    {"down_mbps": -1, "up_mbps": 1e15}):
        service.execute("speed.report", payload, "test")
    json.dumps(service.state(), allow_nan=False)


def test_connection_probe_is_cached_between_state_reads(service, monkeypatch):
    """A cached read must not re-probe.

    An uncached read costs more than one probe (the peer lookup wants addresses too),
    and how many depends on what hardware is present - so counting total calls measured
    the machine, not the cache. Count what the second read adds instead: nothing.
    """
    import app.core.service as service_module

    calls = []
    clock = {"now": 1000.0}
    monkeypatch.setattr(service_module.time, "time", lambda: clock["now"])

    def counted():
        calls.append(1)
        return {"eth0": "10.0.0.5"}

    monkeypatch.setattr(AppService, "_addresses", staticmethod(counted))

    service.connections()
    uncached = len(calls)
    assert uncached >= 1

    service.connections()
    assert len(calls) == uncached, "cached read must not probe again"

    clock["now"] += 2.0
    service.connections()
    assert len(calls) > uncached, "an expired cache must probe again"


def test_hotspot_status_is_cached_between_state_reads(service, monkeypatch):
    calls = []

    class Status:
        def to_dict(self):
            calls.append(1)
            return {"active": False}

    monkeypatch.setattr(service.hotspot, "status", lambda: Status())
    service.hotspot_snapshot()
    service.hotspot_snapshot()
    assert len(calls) == 1
