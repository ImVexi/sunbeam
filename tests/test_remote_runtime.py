"""The app's address presentation: one stable name, numeric fallbacks."""

import pytest

from app.core import remote_runtime


class StubService:
    def state(self):
        return {}


def test_url_uses_the_mdns_name(monkeypatch):
    # The name is configuration now, not a constant in the source.
    monkeypatch.setenv("IPAD_BRIDGE_MDNS_NAME", "vexbridge.local")
    runtime = remote_runtime.RemoteRuntime(StubService(), port=8787)
    assert runtime.url == "http://vexbridge.local:8787/"


def test_url_keeps_the_configured_port(monkeypatch):
    monkeypatch.setenv("IPAD_BRIDGE_MDNS_NAME", "vexbridge.local")
    runtime = remote_runtime.RemoteRuntime(StubService(), port=9100)
    assert runtime.url == "http://vexbridge.local:9100/"


def test_alternates_skip_loopback_and_container_bridges(monkeypatch):
    sample = "\n".join([
        "1: lo    inet 127.0.0.1/8 scope host lo",
        "2: enp0s20f0u2c2    inet 10.0.0.199/8 brd 10.255.255.255 scope global enp0s20f0u2c2",
        "3: wlan0    inet 10.0.0.231/24 brd 10.0.0.255 scope global wlan0",
        "4: docker0    inet 172.17.0.1/16 brd 172.17.255.255 scope global docker0",
        "5: vethabc    inet 172.18.0.1/16 brd 172.18.255.255 scope global vethabc",
    ])

    class Done:
        stdout = sample

    monkeypatch.setattr(remote_runtime.subprocess, "run", lambda *a, **k: Done())
    runtime = remote_runtime.RemoteRuntime(StubService(), port=8787)
    assert runtime.alternate_urls == [
        "http://10.0.0.199:8787/",
        "http://10.0.0.231:8787/",
    ]


def test_alternates_fall_back_to_a_single_address(monkeypatch):
    class Done:
        stdout = ""

    monkeypatch.setattr(remote_runtime.subprocess, "run", lambda *a, **k: Done())
    monkeypatch.setattr(remote_runtime, "lan_address", lambda: "10.0.0.5")
    runtime = remote_runtime.RemoteRuntime(StubService(), port=8787)
    assert runtime.alternate_urls == ["http://10.0.0.5:8787/"]


def test_local_addresses_skips_tunnels_and_bridges(monkeypatch):
    """WireGuard and container bridges were advertised as reachable addresses."""
    import app.core.remote_runtime as rr

    class Result:
        stdout = "\n".join([
            "1: lo    inet 127.0.0.1/8 scope host lo",
            "2: eth0    inet 10.0.0.231/24 scope global eth0",
            "3: wg0    inet 10.8.0.1/24 scope global wg0",
            "4: br-abc    inet 172.18.0.1/16 scope global br-abc",
            "5: docker0    inet 172.17.0.1/16 scope global docker0",
            "6: usb0    inet 10.42.1.1/24 scope global usb0",
        ])

    monkeypatch.setattr(rr.subprocess, "run", lambda *a, **k: Result())
    assert rr.local_addresses() == ["10.0.0.231", "10.42.1.1"]


def test_mdns_name_is_not_baked_into_the_build(monkeypatch):
    import app.core.remote_runtime as rr

    monkeypatch.delenv("IPAD_BRIDGE_MDNS_NAME", raising=False)
    monkeypatch.setattr(rr.socket, "gethostname", lambda: "someone-else")
    assert rr.mdns_name() == "someone-else.local"

    monkeypatch.setenv("IPAD_BRIDGE_MDNS_NAME", "vexbridge.local")
    assert rr.mdns_name() == "vexbridge.local"
