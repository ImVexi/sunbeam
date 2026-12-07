"""Real-browser tests for the panel: every page, live push, reconnect, update control.

These tests run the real ``RemoteServer`` from this worktree against a fake
``AppService`` whose snapshot can be mutated from the test thread, then drive
Chromium through Playwright. They are skipped, with a reason, when Playwright or
its browser is not installed: the panel is a UI, and a UI test that cannot open a
browser proves nothing.

Requirements (see ``docs/research/browser-testing.md``)::

    python -m venv --system-site-packages <venv>
    <venv>/bin/python -m pip install pytest playwright
    <venv>/bin/python -m playwright install chromium

The server listens on a free 127.0.0.1 port only, never 8787 (the live panel).
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import json
import os
import socket
import re
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip(
    "playwright.sync_api",
    reason="Playwright is not installed in this interpreter; browser tests skipped "
           "(install playwright + chromium, see docs/research/browser-testing.md)",
)

ROOT = Path(__file__).resolve().parents[2]


def _free_port() -> int:
    """Whatever the kernel hands out.

    A fixed port collides with anything else listening on this machine (a proxy, another
    run), and the whole suite then fails at fixture time for a reason that has nothing to
    do with the code under test.
    """
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


PORT = int(os.environ.get("SUNBEAM_TEST_PORT") or _free_port())
BASE = f"http://127.0.0.1:{PORT}"
SHOTS = ROOT / "docs" / "screenshots"

PAGES = [
    ("dashboard", "Mission control"),
    ("overview", "Overview"),
    ("display", "Display"),
    ("streaming", "Streaming"),
    ("pairing", "Pairing"),
    ("input", "Input"),
    ("network", "Network"),
    ("ipad", "iPad"),
    ("telemetry", "Telemetry"),
    ("settings", "Settings"),
]

BANNED_CONTROL = re.compile(r"refresh|rescan|reload|check again", re.I)


# --------------------------------------------------------------------------- #
# Fake backend
# --------------------------------------------------------------------------- #

def build_state() -> dict:
    """A snapshot with one row of every card the ten pages read."""
    return {
        "app": {
            "name": "Sunbeam",
            "host": "192.0.2.10",
            "mdns": "sunbeam.local",
            "version": "1.2.3",
            "build": "abcdef12",
        },
        "status": {
            "sunshine": "running",
            "display_mode": "extended",
            "stream_live": False,
            "warnings": [],
            "connections": [
                {"interface": "usb0", "state": "in-use", "label": "USB",
                 "rx_bps": 1200000, "tx_bps": 800000, "latency_ms": 2,
                 "jitter_ms": 0.4},
                {"interface": "wlan0", "state": "connected", "label": "Wi-Fi",
                 "rx_bps": 0, "tx_bps": 0, "latency_ms": 8, "jitter_ms": 1.2},
            ],
        },
        "display": {
            "mode": "extended",
            "resolution": "2560x1600",
            "target": "Virtual-Monitor",
            "targets": [{"name": "eDP-1", "current": True},
                        {"name": "Virtual-Monitor", "current": True}],
            "outputs": [{"name": "eDP-1", "current": True},
                        {"name": "Virtual-Monitor", "current": True}],
            "chosen_by": "client",
            "profile": "tablet",
        },
        # Real shape from kscreen-doctor -j, annotated the way the service does it.
        "displays": {
            "available": True,
            "source": "kscreen-doctor -j",
            "reason": "",
            "panel": "eDP-1",
            "panel_enabled": True,
            "captured_at": 1765000000,
            "layout": {"x": 0, "y": 0, "width": 3109, "height": 1093},
            "virtuals": ["Virtual-Monitor"],
            "enabled_virtuals": ["Virtual-Monitor"],
            "outputs": [
                {"name": "eDP-1", "kind": "panel", "enabled": True, "connected": True,
                 "x": 0, "y": 0, "width": 1536, "height": 960, "scale": 1.25,
                 "mode": "1920×1200@60", "mode_width": 1920, "mode_height": 1200,
                 "refresh_hz": 60.0, "priority": 1},
                {"name": "Virtual-Monitor", "kind": "virtual", "enabled": True,
                 "connected": True, "x": 1536, "y": 0, "width": 1573, "height": 1093,
                 "scale": 1.5, "mode": "2360×1640@60", "mode_width": 2360,
                 "mode_height": 1640, "refresh_hz": 60.0, "priority": 2,
                 "usage": {"kind": "stream", "label": "iPad", "active": True,
                           "session": {"client": "iPad", "codec": "h264",
                                       "width": 2360, "height": 1640, "fps": 60}}},
            ],
        },
        "instances": [],
        "stream": {
            "active": True,
            "source": "events",
            "session": {"client": "iPad", "codec": "h264", "width": 2360,
                        "height": 1640, "fps": 60, "started_at": 1764999000.0},
        },
        "sunshine": {
            "clients": ["iPad"],
            "pin": "",
            "restart_pending": False,
            "rows": [
                {"key": "encoder", "label": "Encoder", "group": "video", "kind": "choice",
                 "value": "nvenc", "options": ["nvenc", "vaapi"], "present": True},
                {"key": "fps", "label": "Frame rate", "group": "video", "kind": "number",
                 "value": 60, "present": True},
                {"key": "hevc_mode", "label": "HEVC", "group": "video", "kind": "toggle",
                 "value": True, "present": True},
            ],
        },
        "apple": {
            "present": True,
            "stale": False,
            "device": {"name": "iPad", "model": "iPad14,3", "ios": "18.2"},
            "battery": {"level": 82, "charging": True},
            "storage": {"free_gb": 30, "total_gb": 256},
            "profiles": [],
            "crashes": [],
        },
        "network": {
            "links": [
                {"interface": "usb0", "kind": "usb", "state": "in-use",
                 "speed_mbps": 480, "address": "10.42.0.2", "has_route": False,
                 "reachable": True, "generation": "USB 2.0",
                 "detail": "USB gadget (iPad)"},
                {"interface": "enp1s0", "kind": "ethernet", "state": "up",
                 "speed_mbps": 1000, "address": "192.0.2.10", "has_route": True,
                 "reachable": True, "detail": ""},
            ],
            "internet": {"interface": "enp1s0", "online": True},
        },
        "connections": [
            {"interface": "usb0", "state": "in-use", "rx_bps": 9_000_000, "tx_bps": 1_200_000,
             "latency_ms": 2, "jitter_ms": 0.3},
            {"interface": "enp1s0", "rx_bps": 1200000, "tx_bps": 800000},
            {"interface": "wlan0", "rx_bps": 0, "tx_bps": 0},
        ],
        "uplinks": {
            "active": "enp1s0",
            "reason": "",
            "interfaces": {
                "enp1s0": {"link_up": True, "has_internet": True, "reason": ""},
                "wlan0": {"link_up": True, "has_internet": False,
                          "reason": "No default route."},
            },
            "passthrough_enabled": False,
        },
        "telemetry": {
            "target": "both",
            "rows": [
                {"label": "Cpu Load", "value": 14, "unit": "%", "health": "ok"},
                {"label": "Temp Core 0", "value": 48, "unit": "C", "health": "ok"},
            ],
        },
        "shared_hotspot": {"active": False, "ssid": "", "band": "", "channel": 0},
        "hotspot": {"mode": "off", "running": False, "ssid": "", "plan": {"errors": []}},
        "profiles": {"active": "tablet", "available": [{"id": "tablet", "name": "Tablet"}],
                     "toggles": {}},
        "theme": {"active": {}, "available": [], "selection": ""},
        "audit": [],
        "speed": {"advice": ""},
    }


class FakeService:
    """The smallest AppService the server and every page accept.

    ``payload`` is a plain dict; the test thread mutates it and the server's
    one-second change detector turns that into a websocket push, exactly as a
    real temperature or link change would.
    """

    def __init__(self):
        self.payload = build_state()
        self.executed: list[tuple[str, dict]] = []
        self.layout_result = None

    def state(self):
        return copy.deepcopy(self.payload)

    def describe_commands(self):
        return [
            {"name": name, "label": name, "args": {}}
            for name in ("stream.start", "stream.stop", "display.mode",
                         "sunshine.set", "sunshine.restart", "pairing.pin",
                         "instances.layout.set", "displays.layout.set",
                         "instances.add", "instances.remove")
        ]

    def execute(self, name, payload=None, actor=""):
        self.executed.append((name, dict(payload or {})))
        if name in ("displays.layout.set", "instances.layout.set") and self.layout_result is not None:
            return {"ok": True, "data": dict(self.layout_result)}
        return {"ok": True, "data": None}

    def subscribe(self, callback):
        self._callback = callback
        return lambda: None

    def trusted_link(self, address: str) -> str:
        return "usb" if str(address).startswith("127.") else ""

    def link_for(self, address: str) -> dict:
        return {"interface": "lo", "kind": "loopback", "address": address}

    def apple_log(self, lines=120, process=""):
        return {"lines": [], "path": ""}


class Panel:
    """The server, its loop and thread, with helpers safe to call from a test."""

    def __init__(self, server, service, loop, thread):
        self.server = server
        self.service = service
        self.loop = loop
        self.thread = thread

    def call(self, coro_factory, timeout=10):
        return asyncio.run_coroutine_threadsafe(coro_factory(), self.loop).result(timeout)

    def stop_sites(self):
        async def _stop():
            for site in list(self.server._sites.values()):
                await site.stop()
        self.call(_stop)

    def start_sites(self):
        async def _start():
            for site in list(self.server._sites.values()):
                await site.start()
        self.call(_start)

    def close_sockets(self):
        async def _close():
            for ws, _name in list(self.server._ws_subscriptions.values()):
                with contextlib.suppress(Exception):
                    await ws.close(code=1012, message=b"test: server restart")
        self.call(_close)

    def close(self):
        with contextlib.suppress(Exception):
            self.call(self.server.stop, timeout=15)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(timeout=5)


# ``panel`` and ``browser`` live in conftest.py so both browser modules share one
# server and one Chromium.


# --------------------------------------------------------------------------- #
# Page helpers
# --------------------------------------------------------------------------- #

class Probe:
    """Console errors, failed requests and any non-local request."""

    def __init__(self, page):
        self.page = page
        self.console: list[str] = []
        self.failed: list[str] = []
        self.foreign: list[str] = []
        self.responses: list[tuple[int, str]] = []
        page.on("console", self._console)
        page.on("pageerror", lambda exc: self.console.append(f"pageerror: {exc}"))
        page.on("requestfailed", lambda req: self.failed.append(
            f"{req.method} {req.url} — {req.failure}"))
        page.on("response", self._response)
        page.on("request", self._request)

    def _console(self, message):
        if message.type == "error":
            self.console.append(message.text)

    def _response(self, response):
        if response.status >= 400:
            self.responses.append((response.status, response.url))
            self.failed.append(f"HTTP {response.status} {response.url}")

    def _request(self, request):
        url = request.url
        if url.startswith(("data:", "blob:", "about:")):
            return
        host = re.sub(r"^[a-z]+://", "", url).split("/", 1)[0].split(":", 1)[0]
        if host not in ("127.0.0.1", "localhost"):
            self.foreign.append(url)

    def assert_clean(self, where):
        assert not self.console, f"{where}: console errors: {self.console}"
        assert not self.failed, f"{where}: failed requests: {self.failed}"
        assert not self.foreign, f"{where}: requests left the host: {self.foreign}"


@contextlib.contextmanager
def open_panel(browser, panel, viewport=(1440, 900), color_scheme="dark"):
    context = browser.new_context(
        viewport={"width": viewport[0], "height": viewport[1]},
        color_scheme=color_scheme,
    )
    page = context.new_page()
    probe = Probe(page)
    try:
        page.goto(f"{BASE}/", wait_until="domcontentloaded")
        # The app auto-pairs over the trusted (loopback) link and stores a token,
        # then renders the shell. Waiting for that is waiting for a real paired client.
        page.locator("#app").wait_for(state="visible", timeout=15000)
        page.wait_for_function("() => Boolean(window.Sunbeam && Sunbeam.parts.state)",
                               timeout=15000)
        page.wait_for_function(
            "() => document.getElementById('connection-pill').dataset.state === 'connected'",
            timeout=15000)
        yield page, probe
    finally:
        context.close()


# The panel has five views behind a floating dock. Every older page name is an alias that
# lands on its own block inside one of them, so the walkthroughs below still reach each one.
VIEW_OF = {
    "live": "live", "dashboard": "live", "overview": "live",
    "display": "display", "network": "network",
    "devices": "devices", "ipad": "devices", "pairing": "devices", "input": "devices",
    "more": "more", "streaming": "more", "telemetry": "more", "settings": "more",
}


def go(page, name):
    """Tap the dock item for ``name``'s view, then bring the block for ``name`` into view."""
    view = VIEW_OF[name]
    page.locator(f'#tab-bar .tab-btn[data-page="{view}"]').click()
    page.locator(f"#view-{view}.active").wait_for(state="visible", timeout=5000)
    if name != view:
        page.evaluate("(n) => Sunbeam.parts.navigateTo(n)", name)
        page.locator(f"#page-{name}").wait_for(state="visible", timeout=5000)
    page.wait_for_timeout(150)


def assert_no_refresh_controls(page, where):
    offenders = []
    locator = page.locator('button, a, [role="button"], input[type="submit"], '
                           'input[type="button"]')
    for i in range(locator.count()):
        element = locator.nth(i)
        try:
            if not element.is_visible():
                continue
            text = (element.inner_text() or element.get_attribute("value") or "").strip()
            aria = element.get_attribute("aria-label") or ""
        except Exception:  # noqa: BLE001 - element vanished between query and read
            continue
        if not BANNED_CONTROL.search(f"{text} {aria}"):
            continue
        if element.get_attribute("id") == "btn-reload-app":
            continue  # the one allowed reload, and only when it has work to do
        offenders.append(f"{text or aria!r}")
    assert not offenders, f"{where}: refresh/rescan/reload controls exist: {offenders}"


# --------------------------------------------------------------------------- #
# Tests
# --------------------------------------------------------------------------- #

def test_every_page_renders_clean(browser, panel):
    """Walk the ten pages; no console error, no failed request, no refresh control."""
    with open_panel(browser, panel) as (page, probe):
        for name, _title in PAGES:
            go(page, name)
            assert page.locator("#page-title").inner_text().strip()
            assert_no_refresh_controls(page, name)
            probe.assert_clean(name)


def test_dashboard_shows_live_backend_changes(browser, panel):
    audio = "usb0-test"
    client = "iPad mini"
    with open_panel(browser, panel) as (page, probe):
        go(page, "dashboard")
        table = page.locator("#dash-table-body")

        link = {"interface": audio, "kind": "usb", "state": "up", "speed_mbps": 5000,
                "address": "192.0.2.12", "has_route": False, "reachable": True,
                "detail": "USB gadget"}
        panel.service.payload["network"]["links"].append(link)
        table.get_by_text(audio, exact=False).wait_for(timeout=2000)

        panel.service.payload["sunshine"]["clients"].append(client)
        table.get_by_text(client, exact=False).wait_for(timeout=2000)

        # Removing the cable must remove the link from the map as fast as it appeared.
        panel.service.payload["network"]["links"] = [
            row for row in panel.service.payload["network"]["links"]
            if row["interface"] != audio]
        page.wait_for_function(
            "() => !document.getElementById('dash-table-body').textContent.includes("
            f"{json.dumps(audio)})", timeout=2000)
        probe.assert_clean("dashboard live")


def test_telemetry_updates_without_interaction(browser, panel):
    with open_panel(browser, panel) as (page, probe):
        go(page, "telemetry")
        row = page.locator("#telemetry-tbody tr", has_text="Cpu Load")
        row.wait_for(timeout=5000)
        panel.service.payload["telemetry"]["rows"][0]["value"] = 87
        page.locator("#telemetry-tbody").get_by_text("87", exact=False).wait_for(timeout=2000)
        probe.assert_clean("telemetry live")


def test_reconnect_indicator_and_resync(browser, panel):
    with open_panel(browser, panel) as (page, probe):
        pill = page.locator("#connection-pill")
        assert "connected" == pill.get_attribute("data-state")

        # Kill the server side of the socket and stop accepting new ones: the panel
        # must say so before its backoff retry succeeds.
        panel.close_sockets()
        panel.stop_sites()
        page.wait_for_function(
            "() => /reconnect/i.test(document.getElementById('connection-pill').textContent)",
            timeout=2000)
        assert pill.get_attribute("data-state") in ("reconnecting", "disconnected")

        # A change made while the socket is down must be there after the resync, with
        # no interaction from the user.
        panel.service.payload["status"]["stream_live"] = True
        panel.start_sites()
        page.wait_for_function(
            "() => document.getElementById('connection-pill').dataset.state === 'connected'",
            timeout=15000)
        page.wait_for_function(
            "() => document.getElementById('status-stream-live').textContent.trim() === 'Live'",
            timeout=5000)
        probe.assert_clean("reconnect")


def test_typing_survives_a_pushed_snapshot(browser, panel):
    """A push must not rebuild the Sunshine form under the user's fingers."""
    panel.service.payload["sunshine"]["rows"].append(
        {"key": "output_name", "label": "Output name", "group": "video",
         "kind": "text", "value": "HDMI-1", "present": True})
    try:
        with open_panel(browser, panel) as (page, probe):
            go(page, "streaming")
            field = page.locator("#sun-field-output_name input")
            field.wait_for(timeout=5000)
            field.click()
            field.press("End")
            field.type("-extra", delay=20)
            typed = field.input_value()

            panel.service.payload["telemetry"]["rows"][0]["value"] = 33
            page.wait_for_timeout(2500)  # at least two pushes

            assert page.locator("#sun-field-output_name input").input_value() == typed
            assert page.evaluate(
                "() => document.activeElement === document.querySelector("
                "'#sun-field-output_name input')"), "focus moved during a push"
            probe.assert_clean("streaming typing")
    finally:
        panel.service.payload["sunshine"]["rows"] = [
            row for row in panel.service.payload["sunshine"]["rows"]
            if row.get("key") != "output_name"]


def test_update_app_is_conditional_on_the_backend_version(browser, panel):
    original = panel.server._version
    with open_panel(browser, panel) as (page, probe):
        go(page, "settings")
        button = page.locator("#btn-reload-app")
        assert not button.is_visible(), "Update app must be hidden while versions match"

        panel.server._version = "9.9.9-browser-test"
        try:
            try:
                button.wait_for(state="visible", timeout=8000)
            except Exception:  # noqa: BLE001 - report why the control stayed hidden
                detail = page.evaluate(
                    "() => ({loaded: Sunbeam.parts.frontendVersion,"
                    " backend: Sunbeam.parts.state && Sunbeam.parts.state.app.backend_version,"
                    " available: Sunbeam.parts.updateAvailable(),"
                    " pill: document.getElementById('connection-pill').dataset.state})")
                raise AssertionError(f"Update app stayed hidden: {detail}")
            assert "Update app" in button.inner_text()
        finally:
            panel.server._version = original

        button.wait_for(state="hidden", timeout=3000)
        probe.assert_clean("update control")


def test_theme_and_content_do_not_leak_off_host(browser, panel):
    """Every request made by a page load and a full navigation stays on 127.0.0.1."""
    with open_panel(browser, panel) as (page, probe):
        for name, _title in PAGES:
            go(page, name)
        assert not probe.foreign, probe.foreign


def test_preview_is_opt_in_and_stops_when_the_dashboard_closes(browser, panel):
    """A preview needs both switches, is small, and stops when nobody watches."""
    import base64

    from app.core.preview import FakeCapture, PreviewBroker

    # 1x1 JPEG, so the browser can decode the frame the fake backend serves.
    one_pixel = base64.b64decode(
        "/9j/4AAQSkZJRgABAQEAYABgAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRof"
        "Hh0aHBwcJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPDs0NDT/wAALCAABAAEBAREA/8QAFAAB"
        "AAAAAAAAAAAAAAAAAAAACf/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AKp//2Q==")
    capture = FakeCapture(one_pixel)
    panel.server.previews_enabled = True
    panel.server._preview_broker = PreviewBroker(capture=capture, encode=lambda b: b)
    try:
        with open_panel(browser, panel) as (page, probe):
            go(page, "dashboard")
            box = page.locator("#dash-preview")
            page.wait_for_function(
                "() => !document.getElementById('dash-preview').disabled", timeout=5000)
            assert box.is_enabled(), "the host allows previews, so the switch is usable"
            assert not page.locator("#dash-preview-card").is_visible(), \
                "nothing is shown or captured until the user opts in"

            box.check()
            page.wait_for_function(
                "() => { const img = document.getElementById('dash-preview-image');"
                " return img && img.naturalWidth > 0; }", timeout=5000)
            page.wait_for_function(
                "() => !document.getElementById('dash-preview-on').hidden", timeout=5000)
            assert capture.calls, "a frame was actually requested"

            # Leaving the page stops the requests, and the server forgets the viewer.
            go(page, "display")   # another view: the overview now shares the live view
            before = len(capture.calls)
            page.wait_for_timeout(2500)
            assert len(capture.calls) == before, "capture continued with the dashboard closed"
            page.wait_for_timeout(2500)
            assert panel.server.preview_broker().watching() == 0
            probe.assert_clean("preview")
    finally:
        panel.server.previews_enabled = False
        panel.server._preview_broker = None


def test_preview_switch_turns_host_previews_on(browser, panel):
    """With previews off on the host, the switch is still live: ticking it asks the
    host to turn them on (the host decides; the loopback test page is allowed)."""
    panel.server.previews_enabled = False
    panel.server._invalidate_state()
    with open_panel(browser, panel) as (page, probe):
        page.evaluate("() => localStorage.setItem('sunbeam_dash_preview', '0')")
        go(page, "dashboard")
        page.wait_for_function("() => Boolean(document.getElementById('dash-preview'))", timeout=5000)
        page.wait_for_function("() => !document.getElementById('dash-preview').checked", timeout=5000)
        assert page.locator("#dash-preview").is_enabled()
        assert not page.locator("#dash-preview-card").is_visible()
        with page.expect_request(lambda r: r.url.endswith("/api/preview/allow")
                                 and r.method == "POST") as req:
            page.locator("#dash-preview").click()
        assert '"enabled":true' in (req.value.post_data or "").replace(" ", "")
        page.wait_for_timeout(300)
        assert panel.server.previews_enabled is True
    panel.server.previews_enabled = False


def test_glass_theme_blurs_its_surfaces(browser, panel):
    """The glass theme is the only one that asks the page for a blur, so the CSS hook and
    the theme flag have to agree or the theme renders as flat grey."""
    from app.core.theme import BUILTIN

    entry = BUILTIN["glass"]
    active = {"id": "glass", "name": "Glass", "radius": entry["radius"], "dark": True,
              "glass": True, **entry["colors"]}
    panel.service.payload["theme"] = {"active": active, "available": [], "selection": "glass"}
    try:
        with open_panel(browser, panel, viewport=(1440, 900), color_scheme="dark") as (page, probe):
            page.wait_for_selector("body.is-glass", timeout=5000)
            filter_value = page.evaluate(
                "getComputedStyle(document.querySelector('.card')).backdropFilter")
            assert "blur" in filter_value
            go(page, "dashboard")
            page.wait_for_timeout(400)
            SHOTS.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(SHOTS / "testdata-dashboard-desktop-glass.png"),
                            full_page=True)
        assert not probe.console, probe.console
    finally:
        panel.service.payload["theme"] = {"active": {}, "available": [], "selection": ""}


@pytest.mark.parametrize("viewport", [(1440, 900), (1180, 820)], ids=["desktop", "ipad"])
@pytest.mark.parametrize("scheme", ["dark", "light"])
def test_screenshots(browser, panel, viewport, scheme):
    """Save a PNG of every page in both viewports and both themes.

    These files are TEST DATA: a fake backend on 127.0.0.1, not a real host.
    """
    from app.core.theme import DARK, LIGHT

    palette = dict(DARK if scheme == "dark" else LIGHT)
    panel.service.payload["theme"] = {
        "active": {"id": scheme, "name": scheme.title(), "radius": 12,
                   "dark": scheme == "dark", **palette},
        "available": [], "selection": scheme,
    }
    SHOTS.mkdir(parents=True, exist_ok=True)
    width, height = viewport
    label = "desktop" if width == 1440 else "ipad"
    try:
        with open_panel(browser, panel, viewport=viewport, color_scheme=scheme) as (page, probe):
            page.wait_for_function(
                "bg => getComputedStyle(document.documentElement)"
                ".getPropertyValue('--bg').trim() === bg", arg=palette["bg"], timeout=5000)
            for name, _title in PAGES:
                go(page, name)
                page.screenshot(
                    path=str(SHOTS / f"testdata-{name}-{label}-{scheme}.png"),
                    full_page=True,
                )
        assert not probe.console, probe.console
    finally:
        panel.service.payload["theme"] = {"active": {}, "available": [], "selection": ""}

