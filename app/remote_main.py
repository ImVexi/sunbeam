"""Entry point for the remote control server.

Builds a Controller, AppService, and RemoteServer, then runs the aiohttp event loop.

This module is designed to be importable without a display (no Qt dependencies).
Controller is injected as a plain Python object with the required attributes.
"""

from __future__ import annotations

import asyncio
import sys
from typing import Optional

# Import the app service and remote server
from app.core.service import AppService
from app.core.remote import RemoteServer
from app.core.theme import ThemeManager


def main(
    controller=None,
    theme: Optional[ThemeManager] = None,
    sunshine=None,
    host: str = "0.0.0.0",
    port: int = 8787,
    config_dir: Optional[str] = None,
    web_root: Optional[str] = None,
) -> None:
    """Run the remote control server.

    Args:
        controller: Controller instance (injected for testability).
                    Must have all attributes that AppService expects.
        theme: ThemeManager instance. If None, creates one.
        sunshine: SunshineSettings instance. If None, creates a minimal one.
        host: Bind host (default: 0.0.0.0).
        port: Bind port (default: 8787).
        config_dir: Config directory for remote.json and remote-clients.json.
        web_root: Static files root directory (default: app/web).
    """
    if controller is None:
        raise ValueError("controller must be provided")

    if theme is None:
        theme = ThemeManager()

    if sunshine is None:
        # Create a minimal sunshine settings object
        from app.core.sunshine_settings import SunshineSettings

        sunshine = SunshineSettings()

    # Create service
    service = AppService(controller, theme, sunshine)

    # Create server
    server = RemoteServer(
        service,
        host=host,
        port=port,
        config_dir=config_dir,
        web_root=web_root,
    )

    # Run event loop
    async def run():
        await server.start()
        print(f"Remote server running on {host}:{port}")
        try:
            # Keep running until interrupted
            while True:
                await asyncio.sleep(1)
        except KeyboardInterrupt:
            print("Shutting down...")
        finally:
            await server.stop()

    asyncio.run(run())


if __name__ == "__main__":
    # For testing, create a minimal controller
    class MinimalController:
        """Minimal controller for standalone testing."""

        connections = []
        stream_live = False
        display_mode = "idle"
        display_target = ""
        display_targets = []
        resolution = ""
        resolutions = []
        sunshine_status = "unknown"
        last_error = ""
        warnings = []
        telemetryRows = []
        telemetry_target = "laptop"
        hotspotView = {}
        current_profile_id = ""
        profileDisplayNames = {}
        profileToggles = {}
        gestureBindings = []
        host_address = "localhost"

        def refresh(self):
            pass

        def start_stream(self):
            pass

        def stop_stream(self):
            pass

        def set_display_mode(self, mode):
            self.display_mode = mode

        def set_display_target(self, target):
            self.display_target = target

        def set_resolution(self, resolution):
            self.resolution = resolution

        def select_connection(self, interface):
            pass

        def set_telemetry_target(self, target):
            self.telemetry_target = target

        def exportTelemetryCsv(self):
            return ""

        def saveHotspot(self, band, channel, width, security, hidden, txpower):
            return None

        def set_profile(self, profile_id):
            self.current_profile_id = profile_id

        def set_toggle(self, name, enabled):
            pass

        def saveGesture(self, name, zone, fingers, action):
            return True

        def restart_sunshine(self):
            pass

    controller = MinimalController()
    main(controller=controller, port=8787)
