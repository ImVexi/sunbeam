"""Which links may pair without a code, and which may not."""

from types import SimpleNamespace

import app.core.service as service_mod
from app.core.service import AppService


class StubController:
    host_address = "10.0.0.5"
    display_mode = "idle"
    resolution = ""


def make_service(caps, hotspot=None, defaults=()):
    svc = AppService(StubController(), theme=None, sunshine=None)
    svc.network_caps = lambda: caps
    svc._default_route_interfaces = lambda: set(defaults)
    svc.network_state = lambda: {"hotspot": hotspot or {"running": False}}
    return svc


ADAPTERS = [
    {"interface": "enp0s20f0u3c5i2", "kind": "ethernet", "driver": "cdc_ncm"},
    {"interface": "enp0s20f0u2c2", "kind": "ethernet", "driver": "r8169"},
    {"interface": "wlan0", "kind": "wifi", "driver": "mt7925e"},
]


def route_to(device):
    return SimpleNamespace(stdout=f"10.42.1.50 dev {device} src 10.42.1.1 uid 1000\n")


def test_usb_gadget_counts_as_possession(monkeypatch):
    svc = make_service({"adapters": ADAPTERS})
    monkeypatch.setattr(service_mod.subprocess, "run", lambda *a, **k: route_to("enp0s20f0u3c5i2"))
    assert svc.trusted_link("10.42.1.50") == "USB (enp0s20f0u3c5i2)"


def test_plain_ethernet_does_not(monkeypatch):
    svc = make_service({"adapters": ADAPTERS})
    monkeypatch.setattr(service_mod.subprocess, "run", lambda *a, **k: route_to("enp0s20f0u2c2"))
    assert svc.trusted_link("10.0.0.9") == ""


def test_hotspot_counts_only_while_running(monkeypatch):
    caps = {"adapters": ADAPTERS}
    out = SimpleNamespace(stdout="10.42.0.20 dev wlan0 src 10.42.0.1 uid 1000\n")
    monkeypatch.setattr(service_mod.subprocess, "run", lambda *a, **k: out)
    off = make_service(caps, {"running": False, "interface": "wlan0"})
    assert off.trusted_link("10.42.0.20") == ""
    on = make_service(caps, {"running": True, "interface": "wlan0"})
    assert on.trusted_link("10.42.0.20") == "hotspot (wlan0)"


def test_loopback_and_unknown_never_trusted(monkeypatch):
    svc = make_service({"adapters": ADAPTERS})
    monkeypatch.setattr(service_mod.subprocess, "run", lambda *a, **k: route_to("lo"))
    assert svc.trusted_link("127.0.0.1") == ""
    assert svc.trusted_link("::1") == ""
    assert svc.trusted_link("10.9.9.9") == ""


def test_missing_ip_command_does_not_raise(monkeypatch):
    svc = make_service({"adapters": ADAPTERS})

    def boom(*a, **k):
        raise OSError("ip is not installed")

    monkeypatch.setattr(service_mod.subprocess, "run", boom)
    assert svc.trusted_link("10.42.1.50") == ""


LAN_ADAPTERS = [{"interface": "enp0s13f0u3c2", "kind": "ethernet", "driver": "cdc_ncm"}]


def test_usb_ethernet_dongle_on_home_lan_is_not_trusted(monkeypatch):
    """B02 regression: ASIX AX88179B uses cdc_ncm and carries the home LAN."""
    svc = make_service({"adapters": LAN_ADAPTERS}, defaults=["enp0s13f0u3c2"])
    out = SimpleNamespace(stdout="10.0.0.50 dev enp0s13f0u3c2 src 10.0.0.121 uid 0\n")
    monkeypatch.setattr(service_mod.subprocess, "run", lambda *a, **k: out)
    assert svc.trusted_link("10.0.0.50") == ""


def test_cdc_ncm_with_default_route_never_trusted_even_in_client_subnet(monkeypatch):
    svc = make_service({"adapters": LAN_ADAPTERS}, defaults=["enp0s13f0u3c2"])
    monkeypatch.setattr(service_mod.subprocess, "run", lambda *a, **k: route_to("enp0s13f0u3c2"))
    assert svc.trusted_link("10.42.1.50") == ""


def test_routed_via_gateway_not_trusted(monkeypatch):
    svc = make_service({"adapters": ADAPTERS})
    out = SimpleNamespace(stdout="10.42.1.50 via 10.42.1.254 dev enp0s20f0u3c5i2 src 10.42.1.1\n")
    monkeypatch.setattr(service_mod.subprocess, "run", lambda *a, **k: out)
    assert svc.trusted_link("10.42.1.50") == ""
