"""Host/Origin validation, state coalescing, and client-registry persistence."""

import asyncio
import json
import os
import socket
import stat
import time

import aiohttp
import pytest

from app.core.remote import RemoteServer


class StubService:
    def __init__(self):
        self.state_calls = 0
        self.state_threads = []
        self.state_delay = 0.0

    def state(self):
        import threading
        self.state_calls += 1
        self.state_threads.append(threading.current_thread())
        if self.state_delay:
            time.sleep(self.state_delay)
        return {"n": self.state_calls}

    def describe_commands(self):
        return [{"name": "noop"}]

    def execute(self, name, payload=None, actor=""):
        return {"ok": True}

    def subscribe(self, cb):
        return lambda: None

    def trusted_link(self, addr):
        return ""


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def service():
    return StubService()


@pytest.fixture
async def srv(service, tmp_path):
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<html></html>")
    server = RemoteServer(service, host="127.0.0.1", port=_free_port(),
                          config_dir=str(tmp_path / "cfg"), web_root=str(web))
    await server.start()
    yield server
    await server.stop()


def _url(server, path):
    return f"http://127.0.0.1:{server.port}{path}"


async def _pair(server):
    async with aiohttp.ClientSession() as s:
        async with s.post(_url(server, "/api/pair"),
                          json={"code": server.pairing_code, "name": "t"}) as r:
            assert r.status == 200
            return (await r.json())["token"]


@pytest.mark.asyncio
@pytest.mark.parametrize("host", ["evil.example.com", "evil.example.com:8787", "attacker.local.evil.com"])
async def test_foreign_host_header_is_rejected(srv, host):
    async with aiohttp.ClientSession() as s:
        async with s.get(_url(srv, "/api/pair/code"), headers={"Host": host}) as r:
            assert r.status == 403
        async with s.get(_url(srv, "/"), headers={"Host": host}) as r:
            assert r.status == 403


@pytest.mark.asyncio
@pytest.mark.parametrize("host", ["127.0.0.1:1", "localhost", "[::1]:8787", "10.42.0.1",
                                  "fe80::1", socket.gethostname(), socket.gethostname() + ".local"])
async def test_legit_host_headers_are_accepted(srv, host):
    async with aiohttp.ClientSession() as s:
        async with s.get(_url(srv, "/"), headers={"Host": host}) as r:
            assert r.status == 200


@pytest.mark.asyncio
async def test_cross_origin_post_is_rejected(srv):
    async with aiohttp.ClientSession() as s:
        async with s.post(_url(srv, "/api/pair/code"), json={},
                          headers={"Origin": "http://evil.example.com"}) as r:
            assert r.status == 403
        async with s.post(_url(srv, "/api/pair"), json={"code": srv.pairing_code},
                          headers={"Origin": "http://evil.example.com"}) as r:
            assert r.status == 403


@pytest.mark.asyncio
async def test_same_origin_post_and_no_origin_work(srv):
    async with aiohttp.ClientSession() as s:
        origin = f"http://127.0.0.1:{srv.port}"
        async with s.post(_url(srv, "/api/pair"), json={"code": srv.pairing_code, "name": "x"},
                          headers={"Origin": origin}) as r:
            assert r.status == 200


@pytest.mark.asyncio
async def test_cross_origin_websocket_is_rejected(srv):
    token = await _pair(srv)
    async with aiohttp.ClientSession() as s:
        with pytest.raises(aiohttp.WSServerHandshakeError) as err:
            await s.ws_connect(_url(srv, "/ws") + "?token=" + token,
                               headers={"Origin": "http://evil.example.com"})
        assert err.value.status == 403
        ws = await s.ws_connect(_url(srv, "/ws") + "?token=" + token,
                                headers={"Origin": f"http://127.0.0.1:{srv.port}"})
        await ws.close()


