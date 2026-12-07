"""Shared fixtures for the real-browser suite.

``panel`` runs the real RemoteServer against FakeService on a free loopback port
(never the live 8787); ``browser`` launches one Chromium for the whole session. Both skip
cleanly when Playwright or its browser is absent.
"""

from __future__ import annotations

import asyncio
import threading

import pytest

from tests.browser.test_panel import FakeService, Panel, PORT, ROOT


@pytest.fixture(scope="session")
def panel(tmp_path_factory):
    from app.core.remote import RemoteServer

    config = tmp_path_factory.mktemp("panel-config")
    service = FakeService()
    server = RemoteServer(
        service, host="127.0.0.1", port=PORT,
        config_dir=str(config), web_root=str(ROOT / "app" / "web"),
    )
    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    holder = Panel(server, service, loop, thread)
    try:
        holder.call(server.start, timeout=20)
    except OSError as error:
        holder.close()
        pytest.fail(f"port {PORT} is not available for the browser tests: {error}")
    try:
        yield holder
    finally:
        holder.close()


@pytest.fixture(scope="session")
def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        try:
            launched = p.chromium.launch(args=["--disable-gpu", "--no-sandbox"])
        except Exception as error:  # noqa: BLE001 - no browser means skip, not fail
            pytest.skip(f"Chromium could not be launched: {error}")
        yield launched
        launched.close()


def pytest_collection_modifyitems(config, items):
    """Run the browser suite last.

    Playwright's sync API keeps an asyncio loop running in the main thread for as
    long as its session fixture lives; any later test that calls ``asyncio.run``
    would fail with "cannot be called from a running event loop".
    """
    items.sort(key=lambda item: item.fspath.dirname.endswith("browser"))  # stable
