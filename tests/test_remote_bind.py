"""B05: the panel binds loopback plus Sunbeam's own client links, not the home LAN."""

import socket

import aiohttp
import pytest

from app.core import remote as remote_module
from app.core.remote import (
    RemoteServer,
    bind_hosts,
    client_link_subnets,
    parse_ipv4_addresses,
)


class StubService:
    auto_pair = False

    def state(self):
        return {}


def _free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_parse_ipv4_addresses_reads_ip_output():
    output = (
        "1: lo    inet 127.0.0.1/8 scope host lo\n"
        "2: enp1s0    inet 10.0.0.121/24 brd 10.0.0.255 scope global enp1s0\n"
        "3: usb0    inet 10.42.0.1/24 brd 10.42.0.255 scope global usb0\n"
        "4: wlan0    inet 10.42.1.1/24 brd 10.42.1.255 scope global wlan0\n"
    )
    assert parse_ipv4_addresses(output) == [
        "127.0.0.1", "10.0.0.121", "10.42.0.1", "10.42.1.1",
    ]


def test_auto_binds_loopback_and_client_links_only():
    hosts = bind_hosts("auto", ["127.0.0.1", "10.0.0.121", "10.42.0.1", "10.42.1.1"])
    assert hosts == ["127.0.0.1", "10.42.0.1", "10.42.1.1"]
    assert "10.0.0.121" not in hosts


def test_legacy_all_interfaces_value_is_now_auto():
    """Existing remote.json files say 0.0.0.0; honouring it would leave the LAN exposed."""
    hosts = bind_hosts("0.0.0.0", ["127.0.0.1", "10.0.0.121", "10.42.0.1"])
    assert "0.0.0.0" not in hosts
    assert hosts == ["127.0.0.1", "10.42.0.1"]


def test_all_is_the_explicit_all_interfaces_opt_in():
    assert bind_hosts("all", ["10.0.0.121"]) == ["0.0.0.0"]


def test_explicit_address_keeps_loopback_for_the_app_itself():
    """An address picked by hand must still answer the app's own 127.0.0.1 calls."""
    assert bind_hosts("10.0.0.121", ["127.0.0.1"]) == ["127.0.0.1", "10.0.0.121"]
    assert bind_hosts("127.0.0.1", ["10.0.0.121"]) == ["127.0.0.1"]


def test_client_subnets_come_from_the_service():
    from app.core.service import AppService

    assert tuple(str(net) for net in client_link_subnets()) == tuple(
        str(net) for net in AppService.CLIENT_SUBNETS
    )


@pytest.mark.asyncio
async def test_server_without_links_listens_on_loopback_only(tmp_path, monkeypatch):
    monkeypatch.setattr(remote_module, "local_ipv4_addresses", lambda: ["10.0.0.121"])
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<html></html>")
    server = RemoteServer(StubService(), host="auto", port=_free_port(),
                          config_dir=str(tmp_path / "cfg"), web_root=str(web))
    await server.start()
    try:
        assert list(server._sites) == ["127.0.0.1"]
        async with aiohttp.ClientSession() as session:
            async with session.get(f"http://127.0.0.1:{server.port}/") as response:
                assert response.status == 200
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_link_that_appears_later_is_bound_without_a_restart(tmp_path, monkeypatch):
    addresses = ["10.0.0.121"]
    monkeypatch.setattr(remote_module, "local_ipv4_addresses", lambda: list(addresses))
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<html></html>")
    server = RemoteServer(StubService(), host="auto", port=_free_port(),
                          config_dir=str(tmp_path / "cfg"), web_root=str(web))
    await server.start()
    try:
        bound = []

        async def fake_bind(host):
            bound.append(host)
            server._sites[host] = None  # type: ignore[assignment]

        server._bind_one = fake_bind
        assert await server.refresh_bind_sites() == []

        addresses.append("10.42.0.1")
        assert await server.refresh_bind_sites() == ["10.42.0.1"]
        assert bound == ["10.42.0.1"]
        # A second poll does not open a second socket for the same address.
        assert await server.refresh_bind_sites() == []
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_explicit_all_does_not_start_the_link_watcher(tmp_path):
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<html></html>")
    server = RemoteServer(StubService(), host="all", port=_free_port(),
                          config_dir=str(tmp_path / "cfg"), web_root=str(web))
    await server.start()
    try:
        assert server._bind_task is None
    finally:
        await server.stop()


def test_every_registered_command_is_published_to_interfaces():
    """The HTTP layer rejects anything missing from describe_commands, so a handler that
    is registered but not described is unreachable. That is how drag-to-arrange died:
    the browser sent displays.layout.set and the server answered "unknown command"."""
    import inspect
    import re

    from app.core.service import AppService

    source = inspect.getsource(AppService.__init__)
    registered = set(re.findall(r'^\s+"([a-z][\w.]+)":\s*self\._', source, re.MULTILINE))
    described = {c["name"] for c in AppService.describe_commands(AppService.__new__(AppService))}
    # These are driven by the desktop app in-process, or are deliberately host-only
    # (importing a config from a paired browser is not a remote operation). Everything
    # else must be reachable from the panel, or the button that sends it just errors.
    host_only = {
        "audio.rnnoise", "config.export", "config.import", "display.end_session",
        "history.list", "power.preset", "uplink.set_connection",
    }
    missing = sorted(registered - described - host_only)
    assert not missing, f"registered but never published: {missing}"


def test_a_named_lan_host_still_serves_the_hotspot_and_cable():
    """Pinning the panel to the home LAN made 10.42.0.1 stop answering: a device on the
    hotspot could not open the panel at all."""
    hosts = bind_hosts("10.0.0.121", ["127.0.0.1", "10.0.0.121", "10.42.0.1", "192.168.1.5"])
    assert hosts == ["127.0.0.1", "10.0.0.121", "10.42.0.1"]
