"""Sunshine fork event-socket client: parsing, reconnect, fallback, snapshot source."""

import json
import os
import socket
import tempfile
import threading
import time
from types import SimpleNamespace

import pytest

import app.core.sunshine as sunshine_module
from app.core.sunshine_events import SunshineEvents, parse_line


class FakeServer:
    def __init__(self, path):
        self.path = path
        self.clients = []
        self._srv = None
        self._stop = False

    def start(self):
        if os.path.exists(self.path):
            os.unlink(self.path)
        self._srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._srv.bind(self.path)
        self._srv.listen(4)
        self._srv.settimeout(0.1)
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while self._srv is not None:
            try:
                conn, _ = self._srv.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            self.clients.append(conn)

    def send(self, obj):
        data = obj if isinstance(obj, bytes) else (json.dumps(obj) + "\n").encode()
        for c in self.clients:
            c.sendall(data)

    def stop(self):
        srv, self._srv = self._srv, None
        for c in self.clients:
            c.close()
        self.clients = []
        if srv:
            srv.close()
        if os.path.exists(self.path):
            os.unlink(self.path)


def wait_for(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def ev(type_, **kw):
    return {"v": 1, "ts": int(time.time() * 1000), "type": type_, **kw}


@pytest.fixture
def sock_path():
    d = tempfile.mkdtemp(prefix="sbev")
    path = os.path.join(d, "e.sock")
    yield path
    if os.path.exists(path):
        os.unlink(path)
    os.rmdir(d)


@pytest.fixture
def server(sock_path):
    s = FakeServer(sock_path)
    s.start()
    yield s
    s.stop()


def make_reader(path, mode="auto"):
    r = SunshineEvents(path=path, mode=mode)
    r.backoff_start = 0.05
    r.backoff_max = 0.2
    return r


def test_parse_line_validates_version_type_and_shape():
    assert parse_line(json.dumps(ev("session.stop"))) is not None
    assert parse_line("not json") is None
    assert parse_line("[1]") is None
    assert parse_line(json.dumps({**ev("session.stop"), "v": 2})) is None
    assert parse_line(json.dumps(ev("future.thing"))) is None


def test_connect_and_session_lifecycle(server):
    r = make_reader(server.path)
    r.start()
    try:
        assert wait_for(lambda: r.connected and server.clients)
        server.send(ev("session.launch", client_name="iPad", unique_id="u1",
                       width=2388, height=1668, fps=60, codec="hevc"))
        server.send(ev("session.start", session_id=7, active_sessions=1))
        assert wait_for(lambda: r.session() is not None)
        s = r.session()
        assert (s["client"], s["width"], s["height"], s["fps"], s["codec"]) == \
            ("iPad", 2388, 1668, 60, "hevc")
        assert s["started_at"] > 0 and r.last_event_at > 0
        server.send(ev("session.stop", session_id=7, active_sessions=0))
        assert wait_for(lambda: r.session() is None)
    finally:
        r.stop()


def test_malformed_and_unknown_events_are_ignored(server):
    r = make_reader(server.path)
    r.start()
    try:
        assert wait_for(lambda: r.connected and server.clients)
        server.send(b"{broken json\n")
        server.send({**ev("session.start"), "v": 9})
        server.send(ev("something.new"))
        server.send(ev("session.start", session_id=1, active_sessions=1))
        assert wait_for(lambda: r.session() is not None)
        assert r.connected
    finally:
        r.stop()


def test_reconnects_after_server_restart(server):
    r = make_reader(server.path)
    r.start()
    try:
        assert wait_for(lambda: r.connected and server.clients)
        server.send(ev("session.start", session_id=1, active_sessions=1))
        assert wait_for(lambda: r.session() is not None)
        server.stop()
        assert wait_for(lambda: not r.connected)
        assert r.session() is None  # stale state dropped with the connection
        server.start()
        assert wait_for(lambda: r.connected and server.clients)
        server.send(ev("session.start", session_id=2, active_sessions=1))
        assert wait_for(lambda: r.session() is not None)
    finally:
        r.stop()


def test_absent_socket_stays_disconnected_and_off_mode_never_starts(sock_path):
    r = make_reader(sock_path)
    r.start()
    time.sleep(0.2)
    assert not r.connected and r.session() is None
    r.stop()
    off = make_reader(sock_path, mode="off")
    off.start()
    assert off._thread is None


def _service(sock_path, monkeypatch, mode="auto"):
    from app.core.service import AppService

    monkeypatch.setattr(sunshine_module, "active_stream_peer", lambda: False)
    monkeypatch.setattr(AppService, "_load_settings",
                        lambda self: {"sunshine_events": mode,
                                      "sunshine_events_socket": sock_path})
    controller = SimpleNamespace(stream_live=False, display_mode="idle")
    sunshine = SimpleNamespace(status=lambda: SimpleNamespace(running=True))
    return AppService(controller, theme=None, sunshine=sunshine)


def test_snapshot_source_is_inferred_when_socket_absent(sock_path, monkeypatch):
    svc = _service(sock_path, monkeypatch)
    try:
        st = svc.stream_state()
        assert st["source"] == "inferred" and st["session"] is None
    finally:
        svc._events.stop()


def test_snapshot_source_is_events_while_connected(server, monkeypatch):
    svc = _service(server.path, monkeypatch)

    def boom():
        raise AssertionError("inference must be skipped while events are connected")

    try:
        assert wait_for(lambda: svc._events.connected and server.clients)
        monkeypatch.setattr(sunshine_module, "active_stream_peer", boom)
        server.send(ev("session.launch", client_name="Phone", width=1920, height=1080,
                       fps=120, codec="av1"))
        server.send(ev("session.start", session_id=3, active_sessions=1))
        assert wait_for(lambda: svc._events.session() is not None)
        st = svc.stream_state()
        assert st["source"] == "events" and st["active"] is True
        assert st["session"]["client"] == "Phone"
        assert svc.stream_running() is True
        assert svc.state()["stream"]["source"] == "events"
    finally:
        svc._events.stop()
