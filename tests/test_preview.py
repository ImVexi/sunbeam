"""Opt-in screen previews: off by default, link-gated, 1 fps, JPEG.

The capture backend is a fake here. The real backend (spectacle on KDE/Wayland)
needs a live desktop session and was not exercised on this machine; see
docs/research/preview-design.md.
"""

from __future__ import annotations

import asyncio
import socket
import time

import aiohttp
import pytest
from pathlib import Path

from app.core import preview
from app.core.preview import FakeCapture, PreviewBroker, PreviewUnavailable, SpectacleCapture


JPEG = b"\xff\xd8" + b"jpeg" * 10 + b"\xff\xd9"


class StubService:
    def __init__(self):
        self.payload = {"app": {"name": "Sunbeam"}, "status": {}}
        self.trusted = False

    def state(self):
        return dict(self.payload)

    def trusted_link(self, address):
        return "usb" if self.trusted else ""


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


# --------------------------------------------------------------------------- #
# Broker
# --------------------------------------------------------------------------- #

def test_broker_captures_at_most_once_per_second():
    capture = FakeCapture(JPEG)
    clock = Clock()
    broker = PreviewBroker(capture=capture, clock=clock)

    first = broker.frame("viewer", "eDP-1")
    second = broker.frame("viewer", "eDP-1")
    assert first == second == JPEG
    assert capture.calls == ["eDP-1"], "a burst must reuse the cached frame"

    clock.now += 1.0
    broker.frame("viewer", "eDP-1")
    assert capture.calls == ["eDP-1", "eDP-1"]


def test_broker_stops_counting_a_viewer_that_goes_away():
    clock = Clock()
    broker = PreviewBroker(capture=FakeCapture(JPEG), clock=clock)
    assert broker.watching() == 0
    broker.watch("panel")
    assert broker.watching() == 1
    clock.now += preview.WATCHER_TTL_SECONDS + 0.1
    assert broker.watching() == 0, "closing the dashboard must end the preview session"


def test_broker_surfaces_a_capture_failure_as_a_message():
    class Broken(FakeCapture):
        def grab(self, output=""):
            raise PreviewUnavailable("no capture backend here")

    broker = PreviewBroker(capture=Broken())
    with pytest.raises(PreviewUnavailable, match="no capture backend"):
        broker.frame("viewer", "")


def test_spectacle_runs_prompt_free_in_background_mode(tmp_path):
    calls = []

    class Result:
        returncode = 0
        stderr = b""

    def runner(argv, **kwargs):
        calls.append(argv)
        # Write a real file, as spectacle would.
        Path(argv[argv.index("-o") + 1]).write_bytes(b"\x89PNG\r\n\x1a\nfake")
        return Result()

    capture = SpectacleCapture(runner=runner)
    data = capture.grab("eDP-1")
    assert data.startswith(b"\x89PNG")
    argv = calls[0]
    assert argv[0] == "spectacle"
    for flag in ("-b", "-n", "-f", "-o"):
        assert flag in argv, f"{flag} keeps the capture unattended"
    assert not Path(argv[argv.index("-o") + 1]).exists(), "the temp file is cleaned up"


def test_spectacle_rejects_an_output_name_with_shell_metacharacters():
    capture = SpectacleCapture(runner=lambda *a, **k: None)
    with pytest.raises(PreviewUnavailable):
        capture.grab("eDP-1; rm -rf /")


def test_thumbnail_is_jpeg_at_most_320_px_wide():
    pytest.importorskip("PySide6.QtGui")
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QImage

    source = QImage(800, 480, QImage.Format.Format_RGB32)
    source.fill(0x336699)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    source.save(buffer, "PNG")

    jpeg = preview.make_thumbnail(bytes(buffer.data()))
    assert jpeg[:2] == b"\xff\xd8", "the wire format is JPEG"

    decoded = QImage()
    assert decoded.loadFromData(jpeg)
    assert decoded.width() == preview.MAX_WIDTH
    assert decoded.height() < 480


# --------------------------------------------------------------------------- #
# HTTP route
# --------------------------------------------------------------------------- #

def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def server(tmp_path):
    from app.core.remote import RemoteServer

    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<html></html>", encoding="utf-8")
    service = StubService()
    instance = RemoteServer(service, host="127.0.0.1", port=_free_port(),
                            config_dir=str(tmp_path / "config"), web_root=str(web))
    instance.service = service
    token = "p" * 64
    instance._clients = [{
        "id": "cc" * 8, "name": "panel", "token_sha256": instance._hash_token(token),
        "created_at": time.time(), "last_seen": time.time(),
    }]
    instance._preview_broker = PreviewBroker(capture=FakeCapture(JPEG), encode=lambda b: b)
    return instance, token


async def _get(instance, token, query=""):
    async with aiohttp.ClientSession() as session:
        return await session.get(
            f"http://127.0.0.1:{instance.port}/api/preview{query}",
            headers={"Authorization": f"Bearer {token}"})


@pytest.mark.asyncio
async def test_preview_is_off_by_default(server):
    instance, token = server
    assert instance.previews_enabled is False
    await instance.start()
    try:
        response = await _get(instance, token)
        assert response.status == 403
        assert "off on this host" in (await response.json())["error"]
    finally:
        await instance.stop()


@pytest.mark.asyncio
async def test_preview_requires_a_paired_session(server):
    instance, _token = server
    instance.previews_enabled = True
    await instance.start()
    try:
        response = await _get(instance, "")
        assert response.status == 401
    finally:
        await instance.stop()


@pytest.mark.asyncio
async def test_preview_refuses_a_client_that_is_not_on_our_link(server, monkeypatch):
    instance, token = server
    instance.previews_enabled = True
    monkeypatch.setattr(instance, "_is_loopback", lambda request: False)
    await instance.start()
    try:
        response = await _get(instance, token)
        assert response.status == 403
        assert "cable or hotspot" in (await response.json())["error"]

        instance.service.trusted = True  # the same request on the USB link is allowed
        response = await _get(instance, token)
        assert response.status == 200
    finally:
        await instance.stop()


@pytest.mark.asyncio
async def test_preview_serves_one_jpeg_and_marks_it_uncacheable(server):
    instance, token = server
    instance.previews_enabled = True
    capture = FakeCapture(JPEG)
    instance._preview_broker = PreviewBroker(capture=capture, encode=lambda b: b)
    await instance.start()
    try:
        response = await _get(instance, token, "?output=eDP-1")
        assert response.status == 200
        assert response.headers["Content-Type"] == "image/jpeg"
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers["X-Preview-Rate"] == "max 1 fps"
        assert await response.read() == JPEG
        assert capture.calls == ["eDP-1"]

        # A second request inside the same second is served from the cache.
        response = await _get(instance, token, "?output=eDP-1")
        assert response.status == 200
        assert capture.calls == ["eDP-1"]
    finally:
        await instance.stop()


@pytest.mark.asyncio
async def test_snapshot_reports_the_preview_switch_and_viewers(server):
    instance, _token = server
    state = instance._decorate_state({"display": {"outputs": [{"name": "DP-2", "current": True}]}})
    assert state["preview"]["enabled"] is False
    assert state["preview"]["watching"] == 0
    assert state["preview"]["max_fps"] == 1
    assert state["preview"]["max_width"] == 320
    assert state["preview"]["output"] == "DP-2"

    instance.previews_enabled = True
    instance.preview_broker().watch("panel")
    assert instance._decorate_state({})["preview"]["watching"] == 1


def test_config_round_trips_the_switch(tmp_path):
    from app.core.remote import RemoteServer

    config = tmp_path / "config"
    config.mkdir()
    (config / "remote.json").write_text(
        '{"enabled": true, "host": "127.0.0.1", "port": 8799, "previews_enabled": true}',
        encoding="utf-8")
    instance = RemoteServer(StubService(), host="127.0.0.1", port=8799,
                            config_dir=str(config), web_root=str(tmp_path))
    assert instance.previews_enabled is True
    instance._save_remote_config()
    assert '"previews_enabled": true' in (config / "remote.json").read_text(encoding="utf-8")
