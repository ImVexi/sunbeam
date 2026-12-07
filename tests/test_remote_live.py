"""Live web panel: snapshot decoration, server-side change push, cache headers.

The panel is meant to be live, not polled. These tests pin the two halves of that:
the server puts what only it knows (backend version, pairing code + expiry, paired
clients) in the snapshot, and it pushes that snapshot at most once a second when the
fingerprint moves — never when nothing changed.
"""

from __future__ import annotations

import asyncio
import socket
import time
from pathlib import Path

import aiohttp
import pytest

from app.core.remote import RemoteServer, app_version


class StubService:
    """The smallest service the snapshot builder needs."""

    def __init__(self):
        self.payload = {"app": {"name": "Sunbeam", "version": "1.1.0"}, "status": {}}

    def state(self):
        return dict(self.payload)


class FakeSocket:
    def __init__(self):
        self.sent = []

    async def send_json(self, message):
        self.sent.append(message)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def server(tmp_path):
    web_root = tmp_path / "web"
    web_root.mkdir()
    (web_root / "index.html").write_text(
        '<html><head><meta name="sunbeam-version" content="dev"></head></html>',
        encoding="utf-8",
    )
    (web_root / "manifest.webmanifest").write_text('{"name": "Sunbeam"}', encoding="utf-8")
    return RemoteServer(
        StubService(), host="127.0.0.1", port=_free_port(),
        config_dir=str(tmp_path / "config"), web_root=str(web_root),
    )


def test_app_version_comes_from_the_running_service():
    from app.core.service import VERSION

    assert app_version() == VERSION
    assert app_version()


def test_snapshot_carries_backend_version_and_remote_facts(server):
    state = server._decorate_state({"app": {"name": "Sunbeam"}})

    assert state["app"]["backend_version"] == server._version
    assert state["app"]["name"] == "Sunbeam"
    remote = state["remote"]
    assert remote["pairing_code"] == server.pairing_code
    assert len(remote["pairing_code"]) == 6
    assert remote["pairing_code_expires_at"] > time.time()
    assert remote["clients"] == []


def test_snapshot_lists_paired_clients_with_their_connection_state(server):
    server._clients = [{"id": "aa" * 8, "name": "Tablet"}]
    server._ws_subscriptions = {f"{'aa' * 8}|1": (FakeSocket(), "Tablet")}

    clients = server._decorate_state({})["remote"]["clients"]

    assert clients == [{
        "id": "aa" * 8,
        "name": "Tablet",
        "last_seen": None,
        "created_at": None,
        "connected": True,
        # The fake socket in this test has no peer, so no address and no link.
        "address": "",
    }]


@pytest.mark.asyncio
async def test_state_is_pushed_only_when_it_changes(server):
    socket_ = FakeSocket()
    server._ws_subscriptions = {"client|1": (socket_, "client")}

    assert await server._push_state_if_changed() is True
    assert len(socket_.sent) == 1
    assert socket_.sent[0]["event"] == "state"
    assert socket_.sent[0]["state"]["app"]["backend_version"] == server._version

    # Same snapshot: the digest matches and nothing is sent.
    assert await server._push_state_if_changed() is False
    assert len(socket_.sent) == 1

    # A real change is noticed and broadcast.
    server.service.payload["status"] = {"stream_live": True}
    server._invalidate_state()
    assert await server._push_state_if_changed() is True
    assert len(socket_.sent) == 2
    assert socket_.sent[1]["state"]["status"]["stream_live"] is True


@pytest.mark.asyncio
async def test_no_push_without_subscribers(server):
    """An empty server must not spend a state build every second."""
    server.service.payload["status"] = {"stream_live": True}
    assert await server._push_state_if_changed() is False
    assert server._push_digest is None


@pytest.mark.asyncio
async def test_index_is_revalidated_and_version_stamped(server):
    await server.start()
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(f"http://127.0.0.1:{server.port}/") as resp:
                body = await resp.text()
                assert resp.headers["Cache-Control"] == "no-cache, must-revalidate"
        # The served page names the backend version the browser has loaded.
        assert f'content="{server._version}"' in body
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_websocket_hello_is_a_full_snapshot(server):
    await server.start()
    try:
        token = "t" * 64
        server._clients = [{
            "id": "bb" * 8, "name": "panel", "token_sha256": server._hash_token(token),
            "created_at": time.time(), "last_seen": time.time(),
        }]
        async with aiohttp.ClientSession() as session:
            async with session.ws_connect(
                f"ws://127.0.0.1:{server.port}/ws?token={token}"
            ) as ws:
                message = await asyncio.wait_for(ws.receive_json(), timeout=5)
        assert message["event"] == "hello"
        assert message["state"]["app"]["backend_version"] == server._version
        assert message["state"]["remote"]["clients"][0]["name"] == "panel"
    finally:
        await server.stop()


def test_manifest_is_named_sunbeam():
    manifest = Path(__file__).resolve().parents[1] / "app" / "web" / "manifest.webmanifest"
    text = manifest.read_text(encoding="utf-8")
    assert '"name": "Sunbeam"' in text
    assert "iPad Bridge" not in text
