"""Runs the remote server alongside the desktop application.

The server is asyncio; the desktop UI is not. This module owns a dedicated event loop on its
own thread so the two never block each other, and exposes plain synchronous accessors for the
few values the interface shows (the address to open, and the pairing code).
"""

from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import threading
from typing import Optional

# Names no client on the LAN can reach: tunnels, container bridges and point-to-point
# links. They were previously offered as "backup addresses" because the filter only
# knew about docker.
_UNROUTABLE_PREFIXES = (
    "lo", "docker", "br-", "veth", "virbr", "wg", "tun", "tap", "tailscale", "zt",
    "ppp", "utun", "lxcbr", "cni", "flannel", "dummy",
)


def _avahi_host_name(path: str = "/etc/avahi/avahi-daemon.conf") -> str:
    """host-name from the [server] section of avahi-daemon.conf, or ''."""
    try:
        with open(path, encoding="utf-8") as fh:
            section = ""
            for raw in fh:
                line = raw.split("#", 1)[0].strip()
                if line.startswith("[") and line.endswith("]"):
                    section = line[1:-1].strip().lower()
                elif section == "server" and "=" in line:
                    key, value = (part.strip() for part in line.split("=", 1))
                    if key == "host-name" and value:
                        return value.split(".")[0]
    except OSError:
        pass
    return ""


def mdns_name() -> str:
    """The name this machine advertises on the LAN.

    It used to be a constant, so every install pointed at whoever built it. A value set
    in SUNBEAM_MDNS_NAME wins (existing installs keep their bookmark); otherwise the
    machine's own hostname is used.
    """
    configured = os.environ.get("SUNBEAM_MDNS_NAME", "").strip()
    if configured:
        return configured
    # Avahi advertises its own host-name when one is set, not the system hostname.
    # Using the hostname here made the panel reject the name the iPad actually uses.
    avahi = _avahi_host_name()
    if avahi:
        return f"{avahi}.local"
    host = socket.gethostname().split(".")[0] or "sunbeam"
    return f"{host}.local"


def local_addresses() -> list:
    """Every routable IPv4 address this machine holds, LAN interfaces first."""
    addresses = []
    try:
        out = subprocess.run(["ip", "-4", "-o", "addr", "show"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        out = ""
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        interface, cidr = parts[1], parts[3]
        if interface.startswith(_UNROUTABLE_PREFIXES):
            continue
        address = cidr.split("/")[0]
        if address.startswith("127.") or address.startswith("172.17."):
            continue
        addresses.append(address)
    if not addresses:
        addresses.append(lan_address())
    return addresses


def lan_address() -> str:
    """The address other devices on the network can reach this machine on."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("8.8.8.8", 80))
        return probe.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        probe.close()


class RemoteRuntime:
    def __init__(self, service, host: str = "0.0.0.0", port: int = 8787):
        self.service = service
        self.host = host
        self.port = port
        self._server = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()
        self._error = ""

    # -- lifecycle -----------------------------------------------------------

    def start(self) -> bool:
        if self._thread is not None:
            return True
        from app.core.remote import RemoteServer

        self._server = RemoteServer(self.service, host=self.host, port=self.port)
        self._thread = threading.Thread(target=self._run, name="remote-server", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=10)
        return not self._error

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._server.start())
        except OSError as exc:
            self._error = str(exc)
            self._ready.set()
            return
        except Exception as exc:  # keep the desktop app alive even if the server cannot bind
            self._error = str(exc)
            self._ready.set()
            return
        self._ready.set()
        try:
            loop.run_forever()
        finally:
            try:
                loop.run_until_complete(self._server.stop())
            except Exception:
                pass
            loop.close()

    def stop(self) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread = None

    # -- accessors -----------------------------------------------------------

    @property
    def running(self) -> bool:
        return self._thread is not None and not self._error

    @property
    def error(self) -> str:
        return self._error

    @property
    def url(self) -> str:
        """The stable address. mDNS keeps this name valid on every connection, so the
        numeric address is only a fallback for clients that cannot resolve it."""
        port = self._server.port if self._server else self.port
        return f"http://{mdns_name()}:{port}/"

    @property
    def alternate_urls(self) -> list:
        """Numeric addresses for each interface, for clients without mDNS."""
        port = self._server.port if self._server else self.port
        return [f"http://{address}:{port}/" for address in local_addresses()]

    @property
    def pairing_code(self) -> str:
        if self._server is None:
            return ""
        return self._server.pairing_code or ""

    def rotate_code(self) -> str:
        if self._server is not None:
            self._server._rotate_pairing_code()
            return self.pairing_code
        return ""

    def clients(self):
        """Paired clients, as the desktop Pairing page shows them."""
        if self._server is None:
            return []
        return [
            {"id": c.get("id", ""), "name": c.get("name", ""), "last_seen": c.get("last_seen", 0)}
            for c in self._server._clients
        ]
