#!/usr/bin/env python3
"""Disposable instance of the remote server, for adversarial testing.

Runs the real aiohttp surface (auth, pairing, websocket, speed endpoints, static
files) against a stand-in controller, so a hunter can hammer it — including killing
it — without touching the live machine that is streaming to an iPad.

    .venv/bin/python tools/hunt_server.py [--port 8899] [--config /tmp/hunt-config]

Every run starts from a clean config directory unless --keep is given, which is
where the pairing code and client list live.
"""
from __future__ import annotations

import argparse
import asyncio
import pathlib
import shutil
import sys
import types

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from app.core.remote import RemoteServer  # noqa: E402
from app.core.service import AppService  # noqa: E402
from app.core.sunshine_settings import SunshineSettings  # noqa: E402
from app.core.theme import ThemeManager  # noqa: E402


def build_controller() -> types.SimpleNamespace:
    """The attributes AppService reads. Anything not here must be tolerated."""
    return types.SimpleNamespace(
        host_address="127.0.0.1",
        connections=[],
        telemetryRows=[],
        telemetry_target="both",
        display_mode="extended",
        stream_live=False,
        hotspotView={},
        theme={"name": "dark"},
        automationView={},
        pairingView={},
        appleView={},
        vdisplay={},
        refresh=lambda *a, **k: None,
        # Methods the dispatcher calls directly. Without these, a hunter testing those
        # commands hit an AttributeError from the stub and filed it as an app bug.
        start_stream=lambda *a, **k: {"started": True},
        stop_stream=lambda *a, **k: {"started": False},
        set_display_mode=lambda *a, **k: None,
        set_display_target=lambda *a, **k: None,
        set_resolution=lambda *a, **k: None,
        select_connection=lambda *a, **k: None,
        restart_sunshine=lambda *a, **k: True,
        exportTelemetryCsv=lambda *a, **k: "/tmp/telemetry.csv",
        saveHotspot=lambda *a, **k: {"ok": True},
        set_profile=lambda *a, **k: None,
        set_toggle=lambda *a, **k: None,
        saveGesture=lambda *a, **k: True,
        gestureZones=[],
        profileDisplayNames={},
        profileToggles={},
        display_targets=["DP-1", "HDMI-A-1"],
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8899)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--config", default="/tmp/hunt-config")
    parser.add_argument("--keep", action="store_true", help="reuse the config dir")
    args = parser.parse_args()

    config = pathlib.Path(args.config)
    if not args.keep and config.exists():
        shutil.rmtree(config)
    config.mkdir(parents=True, exist_ok=True)

    root = pathlib.Path(__file__).resolve().parent.parent
    service = AppService(build_controller(), ThemeManager(),
                         SunshineSettings(config_path=str(config / "sunshine.conf")))
    server = RemoteServer(service, host=args.host, port=args.port,
                          config_dir=str(config), web_root=str(root / "app" / "web"))

    async def run() -> None:
        await server.start()
        print(f"hunt target listening on http://{args.host}:{args.port}", flush=True)
        try:
            while True:
                await asyncio.sleep(1)
        except (KeyboardInterrupt, asyncio.CancelledError):
            pass
        finally:
            await server.stop()

    asyncio.run(run())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
