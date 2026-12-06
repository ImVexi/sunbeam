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
        n = self.state_calls  # snapshot taken when the build starts
        self.state_threads.append(threading.current_thread())
        if self.state_delay:
            time.sleep(self.state_delay)
        return {"n": n}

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
@pytest.mark.parametrize("host", ["127.0.0.1:1", "localhost", "localhost.localdomain", "[::1]:8787",
                                  "127.0.0.1"])
async def test_legit_host_headers_are_accepted(srv, host):
    async with aiohttp.ClientSession() as s:
        async with s.get(_url(srv, "/"), headers={"Host": host}) as r:
            assert r.status == 200


@pytest.mark.asyncio
async def test_mdns_host_header_is_accepted(srv):
    from app.core.remote_runtime import mdns_name

    async with aiohttp.ClientSession() as s:
        async with s.get(_url(srv, "/"), headers={"Host": mdns_name()}) as r:
            assert r.status == 200


@pytest.mark.asyncio
@pytest.mark.parametrize("host", ["203.0.113.7", "8.8.8.8", "203.0.113.7:8787", "fe80::1"])
async def test_unassigned_ip_literal_host_is_rejected(srv, host):
    async with aiohttp.ClientSession() as s:
        async with s.get(_url(srv, "/"), headers={"Host": host}) as r:
            assert r.status == 403


def test_host_addresses_follow_sunbeam_owned_interfaces(monkeypatch):
    from app.core import remote as remote_mod

    monkeypatch.setattr(remote_mod, "local_ipv4_addresses",
                        lambda: ["10.42.0.1", "192.168.1.5"])
    allowed = remote_mod.allowed_host_addresses("auto")
    assert {"127.0.0.1", "::1", "10.42.0.1"} <= allowed
    assert "192.168.1.5" not in allowed
    assert remote_mod._host_allowed("10.42.0.1:8787", allowed)
    assert not remote_mod._host_allowed("192.168.1.5", allowed)
    assert not remote_mod._host_allowed("8.8.8.8", allowed)


def test_bare_hostname_is_not_a_trusted_name(monkeypatch):
    from app.core import remote as remote_mod

    monkeypatch.delenv("SUNBEAM_ALLOWED_HOSTS", raising=False)
    monkeypatch.setenv("SUNBEAM_MDNS_NAME", "sunbeam.local")
    assert remote_mod._host_allowed("sunbeam.local", {"127.0.0.1"})
    assert not remote_mod._host_allowed(socket.gethostname(), {"127.0.0.1"})


# -- loopback detection -------------------------------------------------------


class _PeerTransport:
    def __init__(self, peer):
        self.peer = peer

    def get_extra_info(self, name):
        return self.peer if name == "peername" else None


def _fake_request(remote, peer=None):
    from types import SimpleNamespace

    return SimpleNamespace(remote=remote,
                           transport=_PeerTransport(peer) if peer is not None else None,
                           headers={})


def test_is_loopback_uses_the_socket_peer_not_the_claimed_address(srv):
    assert srv._is_loopback(_fake_request("10.42.0.5", ("127.0.0.1", 5000)))
    assert not srv._is_loopback(_fake_request("127.0.0.1", ("10.42.0.5", 5000)))
    assert srv._is_loopback(_fake_request("10.0.0.9", ("::1", 5000, 0, 0)))
    assert not srv._is_loopback(_fake_request("127.0.0.1", None))


def test_pair_rate_limit_key_is_the_socket_peer():
    from app.core.remote import peer_address

    assert peer_address(_fake_request("127.0.0.1", ("10.42.0.5", 5000))) == "10.42.0.5"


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


# -- state off the loop, coalesced -------------------------------------------


@pytest.mark.asyncio
async def test_state_is_built_off_the_event_loop(srv, service):
    import threading
    token = await _pair(srv)
    async with aiohttp.ClientSession() as s:
        async with s.get(_url(srv, "/api/state"), headers={"Authorization": "Bearer " + token}) as r:
            assert r.status == 200
    assert service.state_threads
    assert all(t is not threading.main_thread() for t in service.state_threads)


@pytest.mark.asyncio
async def test_concurrent_state_requests_share_one_build(srv, service):
    token = await _pair(srv)
    service.state_delay = 0.3
    service.state_calls = 0
    async with aiohttp.ClientSession() as s:
        async def one():
            async with s.get(_url(srv, "/api/state"),
                             headers={"Authorization": "Bearer " + token}) as r:
                return await r.json()
        results = await asyncio.gather(*[one() for _ in range(8)])
    assert service.state_calls == 1
    assert all(r == results[0] for r in results)


@pytest.mark.asyncio
async def test_state_is_cached_briefly_then_refreshed(srv, service, monkeypatch):
    first = await srv.state_async()
    again = await srv.state_async()
    assert first == again and service.state_calls == 1
    srv._state_cache_at -= 5  # age the cache
    fresh = await srv.state_async()
    assert service.state_calls == 2 and fresh != first


# -- client registry persistence ----------------------------------------------


@pytest.mark.asyncio
async def test_last_seen_is_not_rewritten_on_every_request(srv, monkeypatch):
    token = await _pair(srv)
    writes = []
    orig = srv._save_clients
    monkeypatch.setattr(srv, "_save_clients", lambda: (writes.append(1), orig())[1])
    async with aiohttp.ClientSession() as s:
        for _ in range(5):
            async with s.get(_url(srv, "/api/commands"),
                             headers={"Authorization": "Bearer " + token}) as r:
                assert r.status == 200
    assert writes == []


@pytest.mark.asyncio
async def test_last_seen_persists_after_a_minute(srv):
    token = await _pair(srv)
    client = srv._find_client_by_token(token)
    client["last_seen"] -= 120
    old = client["last_seen"]
    async with aiohttp.ClientSession() as s:
        async with s.get(_url(srv, "/api/commands"),
                         headers={"Authorization": "Bearer " + token}) as r:
            assert r.status == 200
    saved = json.load(open(srv._clients_path))
    assert saved[0]["last_seen"] > old + 100


@pytest.mark.asyncio
async def test_clients_file_is_0600_and_atomic(srv):
    await _pair(srv)
    mode = stat.S_IMODE(os.stat(srv._clients_path).st_mode)
    assert mode == 0o600
    assert not [f for f in os.listdir(srv.config_dir) if f.endswith(".tmp")]


# -- websocket broadcast ------------------------------------------------------


class SlowWs:
    def __init__(self, delay):
        self.delay = delay
        self.sent = []

    async def send_json(self, msg):
        await asyncio.sleep(self.delay)
        self.sent.append(msg)


class DeadWs:
    async def send_json(self, msg):
        raise ConnectionResetError()


@pytest.mark.asyncio
async def test_stalled_socket_does_not_block_broadcast_or_lock(srv, monkeypatch):
    srv.WS_SEND_TIMEOUT = 0.2
    good = SlowWs(0)
    stalled = SlowWs(30)
    srv._ws_subscriptions["a|1"] = (stalled, "a")
    srv._ws_subscriptions["b|2"] = (good, "b")
    srv._ws_subscriptions["c|3"] = (DeadWs(), "c")
    task = asyncio.create_task(srv._broadcast_event({"event": "x"}))
    await asyncio.sleep(0.05)
    # lock must be free while the stalled send is still pending
    await asyncio.wait_for(srv._ws_lock.acquire(), 0.5)
    srv._ws_lock.release()
    await asyncio.wait_for(task, 2)
    assert good.sent == [{"event": "x"}]
    assert set(srv._ws_subscriptions) == {"b|2"}


# -- hardening ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_access_log_never_contains_ws_token(srv, caplog):
    import logging
    token = await _pair(srv)
    with caplog.at_level(logging.INFO, logger="sunbeam.access"):
        logging.getLogger("sunbeam.access").propagate = True
        async with aiohttp.ClientSession() as s:
            async with s.get(_url(srv, "/api/commands") + "?token=" + token,
                             headers={"Authorization": "Bearer " + token}):
                pass
    assert token not in caplog.text


@pytest.mark.asyncio
async def test_pair_name_is_capped(srv):
    async with aiohttp.ClientSession() as s:
        async with s.post(_url(srv, "/api/pair"),
                          json={"code": srv.pairing_code, "name": "n" * 500}) as r:
            body = await r.json()
    assert len(body["client"]["name"]) <= 40
    assert len(srv._clients[-1]["name"]) <= 40


@pytest.mark.asyncio
async def test_global_failures_do_not_rotate_the_code(srv):
    code = srv.pairing_code
    for i in range(srv.PAIR_GLOBAL_MAX_FAILURES):
        srv._note_pair_failure(f"10.42.1.{i % 250}")
    assert srv.pairing_code == code
    assert len(srv._pair_global_recent()) >= srv.PAIR_GLOBAL_MAX_FAILURES


@pytest.mark.asyncio
async def test_global_ceiling_refuses_pairing_instead_of_invalidating_the_code(srv):
    code = srv.pairing_code
    srv._pair_global_failures = [time.time()] * srv.PAIR_GLOBAL_MAX_FAILURES
    async with aiohttp.ClientSession() as s:
        async with s.post(_url(srv, "/api/pair"),
                          json={"code": code, "name": "iPad"}) as r:
            assert r.status == 429
    assert srv.pairing_code == code


@pytest.mark.asyncio
async def test_per_peer_limit_is_independent_of_other_peers(srv):
    srv._pair_failures["10.42.0.9"] = [time.time()] * srv.PAIR_MAX_FAILURES
    async with aiohttp.ClientSession() as s:
        async with s.post(_url(srv, "/api/pair"),
                          json={"code": srv.pairing_code, "name": "iPad"}) as r:
            assert r.status == 200


@pytest.mark.asyncio
async def test_idle_failure_entries_are_pruned(srv, monkeypatch):
    srv._pair_failures["1.2.3.4"] = [time.time() - 1000]
    srv._pair_failures_for("5.6.7.8")
    assert "1.2.3.4" not in srv._pair_failures


@pytest.mark.asyncio
async def test_fresh_state_does_not_join_prebuild_started_before_command(srv, service):
    service.state_delay = 0.3
    old = asyncio.ensure_future(srv.state_async())
    await asyncio.sleep(0.05)  # build in flight, started pre-command
    service.state_delay = 0.0
    fresh = await srv._fresh_state()
    stale = await old
    assert fresh["n"] > stale["n"]
    assert (await srv.state_async())["n"] == fresh["n"]  # stale result not cached over it


@pytest.mark.asyncio
async def test_http_command_invalidates_state_cache(srv, service):
    token = await _pair(srv)
    before = await srv.state_async()
    async with aiohttp.ClientSession() as s:
        async with s.post(_url(srv, "/api/command"), json={"name": "noop"},
                          headers={"Authorization": "Bearer " + token}) as r:
            assert r.status == 200
    assert (await srv.state_async())["n"] > before["n"]


def test_safe_state_writes_are_guarded_by_lock(srv):
    import threading
    done = threading.Event()
    srv._state_lock.acquire()
    try:
        t = threading.Thread(target=lambda: (srv._safe_state(), done.set()))
        t.start()
        assert not done.wait(0.3)  # blocked on the lock while it is held
        assert srv._last_state == {}
    finally:
        srv._state_lock.release()
    t.join(2)
    assert done.is_set() and srv._last_state


@pytest.mark.asyncio
async def test_reject_bodies_say_how_to_fix(srv):
    async with aiohttp.ClientSession() as s:
        async with s.get(_url(srv, "/api/pair/code"), headers={"Host": "evil.example.com"}) as r:
            assert r.status == 403
            assert "SUNBEAM_ALLOWED_HOSTS" in (await r.json())["error"]
        async with s.post(_url(srv, "/api/pair/code"), json={},
                          headers={"Origin": "http://evil.example.com"}) as r:
            assert r.status == 403
            assert "Origin" in (await r.json())["error"]


@pytest.mark.asyncio
async def test_configured_mdns_name_is_an_allowed_host(srv, monkeypatch):
    monkeypatch.setenv("SUNBEAM_MDNS_NAME", "panel.example.local")
    async with aiohttp.ClientSession() as s:
        async with s.get(_url(srv, "/"), headers={"Host": "panel.example.local:8787"}) as r:
            assert r.status == 200


# -- cookie parsing -----------------------------------------------------------


@pytest.mark.asyncio
async def test_session_cookie_is_matched_by_name_not_substring(srv):
    token = await _pair(srv)
    url = _url(srv, "/api/commands")
    async with aiohttp.ClientSession() as s:
        # A different cookie whose name merely ends in the session name is not auth.
        async with s.get(url, headers={"Cookie": f"not_ib_session={token}"}) as r:
            assert r.status == 401
        async with s.get(url, headers={"Cookie": f"xib_session={token}"}) as r:
            assert r.status == 401
        # The real cookie is still found alongside decoys, whatever the order.
        async with s.get(url, headers={"Cookie": f"not_ib_session=bogus; ib_session={token}"}) as r:
            assert r.status == 200


@pytest.mark.asyncio
async def test_bearer_scheme_is_case_insensitive(srv):
    token = await _pair(srv)
    async with aiohttp.ClientSession() as s:
        async with s.get(_url(srv, "/api/commands"),
                         headers={"Authorization": "bearer " + token}) as r:
            assert r.status == 200


# -- speed-test limits --------------------------------------------------------


@pytest.mark.asyncio
async def test_speed_test_lease_is_per_token_and_released(srv):
    token = await _pair(srv)
    client = srv._find_client_by_token(token)
    assert await srv._acquire_speed_slot(client)
    async with aiohttp.ClientSession() as s:
        async with s.get(_url(srv, "/api/speed/down?bytes=2048"),
                         headers={"Authorization": "Bearer " + token}) as r:
            assert r.status == 429
    await srv._release_speed_slot(client)
    assert srv._speed_active == {}
    async with aiohttp.ClientSession() as s:
        async with s.get(_url(srv, "/api/speed/down?bytes=2048"),
                         headers={"Authorization": "Bearer " + token}) as r:
            assert r.status == 200
            assert len(await r.read()) == 2048
    assert srv._speed_active == {}


@pytest.mark.asyncio
async def test_speed_test_global_ceiling_is_enforced_and_released(srv):
    from app.core.remote import SPEED_MAX_CONCURRENT_TOTAL

    clients = [{"id": f"c{i}"} for i in range(SPEED_MAX_CONCURRENT_TOTAL)]
    for client in clients:
        assert await srv._acquire_speed_slot(client)
    assert not await srv._acquire_speed_slot({"id": "one-too-many"})
    for client in clients:
        await srv._release_speed_slot(client)
    assert srv._speed_active == {}
    assert await srv._acquire_speed_slot({"id": "after"})


@pytest.mark.asyncio
async def test_speed_down_stops_at_the_wall_clock_limit(srv):
    token = await _pair(srv)
    srv.SPEED_MAX_SECONDS = 0.0
    received = 0
    async with aiohttp.ClientSession() as s:
        async with s.get(_url(srv, "/api/speed/down?bytes=4000000"),
                         headers={"Authorization": "Bearer " + token}) as r:
            assert r.status == 200
            try:
                received = len(await r.read())
            except (aiohttp.ClientPayloadError, ConnectionResetError,
                    aiohttp.ServerDisconnectedError):
                received = 0
    assert received < 4_000_000
    assert srv._speed_active == {}


def _session_cookie_header(response) -> str:
    headers = [h for h in response.headers.getall("Set-Cookie", [])
               if h.startswith("ib_session=")]
    assert headers, "no session cookie was set"
    return headers[0].lower()


@pytest.mark.asyncio
async def test_code_pair_cookie_attributes_and_lifetime(srv):
    async with aiohttp.ClientSession() as s:
        async with s.post(_url(srv, "/api/pair"),
                          json={"code": srv.pairing_code, "name": "t"}) as r:
            assert r.status == 200
            cookie = _session_cookie_header(r)
    assert "httponly" in cookie
    assert "samesite=strict" in cookie
    assert "path=/" in cookie
    assert "max-age=2592000" in cookie
    client = srv._clients[-1]
    assert client["expires_at"] == pytest.approx(time.time() + 30 * 86400, abs=60)


@pytest.mark.asyncio
async def test_auto_pair_cookie_has_the_same_attributes_and_30_day_cap(srv, monkeypatch):
    monkeypatch.setattr(srv.service, "trusted_link", lambda _address: "USB")
    async with aiohttp.ClientSession() as s:
        async with s.post(_url(srv, "/api/pair/auto"), json={"name": "cable"}) as r:
            assert r.status == 200
            cookie = _session_cookie_header(r)
            body = await r.json()
    assert "httponly" in cookie
    assert "samesite=strict" in cookie
    assert "path=/" in cookie
    assert "max-age=2592000" in cookie
    assert srv._find_client_by_token(body["token"]) is not None


@pytest.mark.asyncio
async def test_session_cookie_does_not_claim_secure_over_plain_http(srv):
    token = await _pair(srv)
    async with aiohttp.ClientSession() as s:
        async with s.post(_url(srv, "/api/pair"),
                          json={"code": srv.pairing_code, "name": "t2"}) as r:
            cookie = _session_cookie_header(r)
    assert "secure" not in cookie
    assert token


@pytest.mark.asyncio
async def test_expired_token_is_refused_even_if_the_cookie_is_still_sent(srv):
    token = await _pair(srv)
    client = srv._find_client_by_token(token)
    client["expires_at"] = time.time() - 1
    async with aiohttp.ClientSession() as s:
        async with s.get(_url(srv, "/api/commands"),
                         headers={"Authorization": "Bearer " + token}) as r:
            assert r.status == 401


@pytest.mark.asyncio
async def test_expired_records_are_pruned_when_the_registry_loads(srv):
    now = time.time()
    srv._clients = [
        {"id": "old", "name": "old", "token_sha256": "x",
         "created_at": now - 40 * 86400, "last_seen": now, "expires_at": now - 86400},
        {"id": "live", "name": "live", "token_sha256": "y",
         "created_at": now, "last_seen": now, "expires_at": now + 86400},
    ]
    srv._save_clients()
    srv._load_clients()
    assert [c["id"] for c in srv._clients] == ["live"]


