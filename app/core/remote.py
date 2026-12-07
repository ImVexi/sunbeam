"""Remote control HTTP server for Sunbeam.

Provides a web-based interface to the application via aiohttp. Clients authenticate
with a time-limited 6-digit pairing code, then receive a persistent token for
subsequent API calls.

API routes:
  GET  /api/state              -> service.state()
  POST /api/command            -> service.execute(name, payload, actor)
  GET  /api/commands           -> service.describe_commands()
  GET  /api/clients            -> connected clients
  POST /api/revoke             -> revoke a client
  GET  /api/audit              -> audit log
  POST /api/pair/code          -> rotate pairing code
  GET  /api/pair/code          -> get current code (loopback only)
  GET  /api/preview            -> opt-in JPEG thumbnail of one output
  POST /api/preview/allow      -> switch host-side previews on/off (host/own link only)
  GET  /ws                     -> websocket stream
  GET  /                       -> static files

Security:
  - 6-digit pairing code, valid 10 minutes
  - Token stored as sha256(token), never logged
  - Bearer token auth or session cookie for /api and /ws
  - Constant-time token comparison
  - Path traversal protection for static files
  - 64KB body size limit
  - Non-JSON bodies rejected
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import json
import logging
import mimetypes
import os
import re
import secrets
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional, Set

import aiohttp.web

from app.core import preview


# Sunbeam's client links only ever live on these subnets. The list is duplicated here as a
# last-resort fallback; AppService.CLIENT_SUBNETS is the source of truth and is used when
# importable, so changing it there changes the bind set too.
DEFAULT_CLIENT_SUBNETS = ("10.42.0.0/24", "10.42.1.0/24")
LOOPBACK_HOST = "127.0.0.1"
# Explicit opt-in to the old all-interfaces bind. "0.0.0.0" is deliberately NOT in this
# set: existing remote.json files (and older callers) contain it, and honouring it would
# keep the panel exposed on the home LAN after the upgrade. "all" is the documented way
# back.
WILDCARD_HOSTS = frozenset({"all", "any", "*"})
AUTO_HOSTS = frozenset({"", "auto", "link", "links", "0.0.0.0", "::"})

# Typed application key: string keys are deprecated by aiohttp and warn per access.
ALLOWED_HOSTS_KEY = aiohttp.web.AppKey("sunbeam_allowed_host_addresses", set)

# The browser's session cookie. It must be looked up by name through the parsed
# cookie jar: a substring search also matches `not_ib_session` and truncates values.
SESSION_COOKIE = "ib_session"
# Absolute lifetime of a paired token, enforced in the client registry as well as in
# the cookie. Auto-pair links are convenient, not permanent: the same 30 days applies.
SESSION_MAX_AGE = 30 * 86400


def session_token(request) -> str:
    """The session cookie value, parsed by aiohttp rather than found by substring."""
    try:
        value = request.cookies.get(SESSION_COOKIE) or ""
    except (AttributeError, ValueError):
        return ""
    return value.strip()


def peer_address(request) -> str:
    """The address the kernel accepted this connection from.

    `request.remote` is normally the same value, but the transport peername is the
    authoritative one for trust and rate-limit decisions.
    """
    transport = getattr(request, "transport", None)
    peer = transport.get_extra_info("peername") if transport is not None else None
    if peer:
        try:
            return str(peer[0])
        except (IndexError, TypeError):
            pass
    return getattr(request, "remote", "") or ""


def client_link_subnets() -> tuple:
    """Sunbeam-owned client subnets as IPv4Network objects."""
    values = DEFAULT_CLIENT_SUBNETS
    try:
        from app.core.service import AppService

        values = tuple(str(net) for net in AppService.CLIENT_SUBNETS) or values
    except Exception:  # noqa: BLE001 - importing the service must never stop the panel
        pass
    parsed = []
    for value in values:
        try:
            parsed.append(ipaddress.ip_network(value, strict=False))
        except ValueError:
            continue
    if not parsed:
        return tuple(ipaddress.ip_network(value) for value in DEFAULT_CLIENT_SUBNETS)
    return tuple(parsed)


def parse_ipv4_addresses(output: str) -> List[str]:
    """Addresses from `ip -o -4 addr show` output, in order, without duplicates."""
    addresses: List[str] = []
    for match in re.finditer(r"\binet\s+(\d{1,3}(?:\.\d{1,3}){3})", output or ""):
        address = match.group(1)
        try:
            ipaddress.IPv4Address(address)
        except ValueError:
            continue
        if address not in addresses:
            addresses.append(address)
    return addresses


def local_ipv4_addresses() -> List[str]:
    """Every IPv4 address on this machine; used to find client-link bind addresses."""
    try:
        result = subprocess.run(
            ["ip", "-o", "-4", "addr", "show"], capture_output=True, text=True, timeout=5,
        )
        if result.returncode == 0:
            addresses = parse_ipv4_addresses(result.stdout)
            if addresses:
                return addresses
    except (FileNotFoundError, subprocess.SubprocessError, OSError):
        pass
    addresses = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            address = info[4][0]
            if address not in addresses:
                addresses.append(address)
    except OSError:
        pass
    return addresses


def is_client_link_address(address: str) -> bool:
    """True when `address` belongs to a subnet Sunbeam itself hands to a client."""
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return False
    return any(parsed in subnet for subnet in client_link_subnets())


def bind_hosts(host: str, addresses: Optional[List[str]] = None) -> List[str]:
    """Addresses to listen on for a configured `host` value.

    ``auto`` (the default) is loopback plus the addresses of Sunbeam's own client links.
    ``all`` restores the historical all-interfaces bind, and any other value is used as a
    single address — plus loopback, which the app itself calls (the panel's own token
    holder is fetched over 127.0.0.1, so dropping it would lock the app out of itself).
    """
    value = (host or "").strip().lower()
    if value in WILDCARD_HOSTS:
        return ["0.0.0.0"]
    if value in AUTO_HOSTS:
        hosts = [LOOPBACK_HOST]
        for address in addresses if addresses is not None else local_ipv4_addresses():
            if is_client_link_address(address) and address not in hosts:
                hosts.append(address)
        return hosts
    if value == LOOPBACK_HOST:
        return [LOOPBACK_HOST]
    # A named address (the home LAN) never shuts out Sunbeam's own client links: a device
    # on the hotspot or the USB cable must still reach the panel it was handed. Pinning
    # the host to the LAN once made the hotspot address stop answering entirely.
    hosts = [LOOPBACK_HOST]
    for item in (part.strip() for part in host.split(",")):
        if item and item not in hosts:
            hosts.append(item)
    for address in addresses if addresses is not None else local_ipv4_addresses():
        if is_client_link_address(address) and address not in hosts:
            hosts.append(address)
    return hosts


def app_version() -> str:
    """The running application's version, from the one source the service reports.

    Imported lazily: ``app.core.service`` imports this module, so a module-level import
    would be circular.
    """
    try:
        from app.core.service import VERSION

        if VERSION:
            return str(VERSION)
    except Exception:  # noqa: BLE001 - a version string must never break the server
        pass
    try:
        import tomllib

        root = Path(__file__).resolve().parents[2]
        with open(root / "pyproject.toml", "rb") as handle:
            return str(tomllib.load(handle).get("project", {}).get("version", ""))
    except Exception:  # noqa: BLE001
        return ""


# One cached buffer per chunk size, so a speed test never allocates inside the write loop.
SPEED_CHUNK = 64 * 1024
SPEED_MAX_BYTES = 32 * 1024 * 1024
# A paired device may measure the link, not occupy it: one test at a time per token,
# a small server-wide ceiling, and a hard wall-clock cap on how long a test may run.
SPEED_MAX_SECONDS = 10.0
SPEED_MAX_CONCURRENT_PER_TOKEN = 1
SPEED_MAX_CONCURRENT_TOTAL = 4
SPEED_BUFFER = bytes((index * 37 + 11) % 256 for index in range(SPEED_CHUNK))


@aiohttp.web.middleware
async def body_limit_middleware(request, handler):
    """Cap JSON request bodies and log every request.

    Logging lives here because "it does not load" is unanswerable without knowing which
    address asked for what and what it was told.
    """
    import logging
    import time

    started = time.monotonic()
    log = logging.getLogger("sunbeam.access")

    if request.method in ("POST", "PUT", "PATCH"):
        limit = SPEED_MAX_BYTES + 1024 if request.path == "/api/speed/up" else 65536
        try:
            content_length = int(request.headers.get("Content-Length", 0))
        except ValueError:
            content_length = 0
        if content_length > limit:
            log.info("%s %s -> 413 (body %d > %d)",
                     request.remote, request.rel_url.path, content_length, limit)
            return aiohttp.web.json_response({"error": "request body too large"}, status=413)

    response = await handler(request)
    # path only: /ws?token=... would put bearer tokens in the journal
    log.info("%s %s -> %s %.0fms", request.remote, request.rel_url.path,
             response.status, (time.monotonic() - started) * 1000)
    return response


def _allowed_host_names() -> set:
    """The local names this machine legitimately answers to.

    Only loopback names and the single configured mDNS (`*.local`) name qualify. The
    bare hostname is deliberately absent: it is resolved through DNS, which is exactly
    the lookup a rebinding attack controls. Additional names are an explicit opt-in.
    """
    names = {"localhost", "localhost.localdomain"}
    try:
        from app.core.remote_runtime import mdns_name

        name = mdns_name().strip().lower().rstrip(".")
        if name:
            names.add(name)
    except Exception:  # noqa: BLE001 - the allowlist must not depend on optional modules
        pass
    extra = os.environ.get("SUNBEAM_ALLOWED_HOSTS", "")
    names.update(n.strip().lower().rstrip(".") for n in extra.split(",") if n.strip())
    return names


def allowed_host_addresses(host: str = "auto") -> Set[str]:
    """IP literals the panel is actually served on.

    A Host header naming an arbitrary address is not a local address and must not pass:
    only loopback plus the addresses on Sunbeam-owned client links count. An explicit
    single bind address is itself allowed; ``all`` means every address this machine holds.
    """
    addresses: Set[str] = {"127.0.0.1", "::1"}
    value = (host or "").strip().lower()
    if value in WILDCARD_HOSTS:
        addresses.update(local_ipv4_addresses())
    elif value in AUTO_HOSTS:
        addresses.update(a for a in local_ipv4_addresses() if is_client_link_address(a))
    else:
        # Same set bind_hosts listens on: the named address(es) plus the client links.
        addresses.update(part.strip() for part in value.split(",") if part.strip())
        addresses.update(a for a in local_ipv4_addresses() if is_client_link_address(a))
    return addresses


def _split_host(value: str) -> str:
    """Hostname part of a Host header value, without port or IPv6 brackets."""
    value = (value or "").strip().lower()
    if value.startswith("["):
        end = value.find("]")
        return value[1:end] if end > 0 else value
    if value.count(":") == 1:
        return value.split(":", 1)[0]
    return value  # bare name, or a bare IPv6 literal


def _host_allowed(value: str, addresses: Optional[Set[str]] = None) -> bool:
    import ipaddress

    name = _split_host(value).rstrip(".")
    if not name:
        return False
    if name in _allowed_host_names():
        return True
    try:
        parsed = ipaddress.ip_address(name.split("%", 1)[0])
    except ValueError:
        return False
    allowed = addresses if addresses is not None else allowed_host_addresses()
    return str(parsed) in allowed


@aiohttp.web.middleware
async def host_origin_middleware(request, handler):
    """Defend against DNS rebinding and cross-site requests.

    The Host header must name an IP literal, localhost or this machine; a rebinding
    attack arrives with the attacker's domain there. State-changing requests and the
    websocket upgrade must also be same-origin whenever the browser sends an Origin.
    """
    host = request.headers.get("Host", "")
    if not _host_allowed(host, request.app.get(ALLOWED_HOSTS_KEY)):
        return aiohttp.web.json_response({"error": f"Host not allowed ({host or 'missing'}): add it to SUNBEAM_ALLOWED_HOSTS"},
            status=403)

    origin = request.headers.get("Origin")
    guarded = request.method in ("POST", "PUT", "PATCH", "DELETE") or (
        request.headers.get("Upgrade", "").lower() == "websocket")
    if origin is not None and guarded:
        from urllib.parse import urlsplit

        try:
            origin_netloc = urlsplit(origin).netloc.lower()
        except ValueError:
            origin_netloc = ""
        if origin_netloc != host.strip().lower():
            return aiohttp.web.json_response({"error": f"Origin not allowed ({origin}): it does not match Host {host}; "
                           "open the panel at the address it is served from"},
                status=403)
    return await handler(request)


class RemoteServer:
    """HTTP server wrapping aiohttp.web for remote control."""

    def __init__(
        self,
        service,
        host: str = "auto",
        port: int = 8787,
        config_dir: str | None = None,
        web_root: str | None = None,
    ):
        """Initialize the remote server.

        Args:
            service: AppService instance providing state and execution.
            host: Bind selection. ``auto`` (default) listens on loopback and on the
                  addresses of Sunbeam's own client links, following links that appear
                  later. ``all`` listens on every interface; any other value is a single
                  address. A legacy ``0.0.0.0`` is treated as ``auto``.
            port: Bind port (default: 8787).
            config_dir: Directory for remote.json and remote-clients.json
                        (default: ~/.config/sunbeam).
            web_root: Directory for static files (default: app/web).
        """
        self.service = service
        self.host = host
        self.port = port

        if config_dir is None:
            config_dir = os.path.expanduser("~/.config/sunbeam")
        self.config_dir = config_dir

        if web_root is None:
            # Relative to this module's parent (app/core) -> app -> app/web
            web_root = os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web"
            )
        self.web_root = web_root

        # Access to a client's virtual output is opt-in and off by default: the
        # preview is the user's screen, and a misconfigured host must not leak it.
        self.previews_enabled = bool(getattr(self, "previews_enabled", False))
        self._preview_broker = None
        # Load or create config
        self._load_config()

        # Pairing state
        self._pairing_code = None
        self._pairing_expires_at = 0.0
        self._rotate_pairing_code()

        # Active websocket subscriptions: {ws_id: (ws, client_name)}
        self._ws_subscriptions: Dict[str, tuple[aiohttp.web.WebSocketResponse, str]] = {}
        self._ws_client_ids: Dict[str, str] = {}
        # Where each open panel is connecting from, so the map can say which link a
        # panel device is on now rather than the link it happened to pair over.
        self._ws_peers: Dict[str, str] = {}
        self._ws_counter = 0
        self._ws_lock = asyncio.Lock()
        # Last state that built successfully. One broken card used to take down the
        # websocket handshake and every broadcast, so the panel went dead whenever any
        # single sub-builder raised.
        self._last_state: dict = {}
        self._state_cache: Optional[dict] = None
        self._state_gen = 0
        self._state_lock = threading.Lock()  # guards _last_state/_state_error (worker threads)
        self._state_cache_at = 0.0
        self._state_task: Optional[asyncio.Future] = None
        self._state_error: Optional[str] = None
        # Live push: one hash of the serialized snapshot decides whether anything changed,
        # so a quiet host produces no traffic and a changed card is broadcast within a second.
        self._push_digest: Optional[str] = None
        self._push_task: Optional[asyncio.Task] = None
        self._version = app_version()
        # Failed pairing attempts per peer. A six-digit code is guessable by a script
        # given an unlimited number of tries; this is the only thing that bounds it.
        self._pair_failures: Dict[str, list] = {}
        # Every failure in the current window, across peers. This is a ceiling on total
        # guessing, not a reason to invalidate a code a legitimate device is typing.
        self._pair_global_failures: list = []
        # Speed-test leases, held only for the life of one down/up transfer.
        self._speed_active: Dict[str, int] = {}
        self._speed_lock = asyncio.Lock()

        # Service subscription
        self._service_unsubscribe = None

        # Server lifecycle
        self._app = None
        self._runner = None
        self._site = None
        self._sites: Dict[str, aiohttp.web.TCPSite] = {}
        self._bind_task: Optional[asyncio.Task] = None

    # -- config management -------------------------------------------------------

    def _load_config(self) -> None:
        """Load or create remote.json and remote-clients.json."""
        os.makedirs(self.config_dir, exist_ok=True)

        # Load remote.json (server config)
        self._remote_config_path = os.path.join(self.config_dir, "remote.json")
        try:
            with open(self._remote_config_path, "r") as f:
                cfg = json.load(f)
                self.host = cfg.get("host", self.host)
                self.port = cfg.get("port", self.port)
                self.enabled = cfg.get("enabled", True)
                self.previews_enabled = bool(cfg.get("previews_enabled", False))
        except (OSError, json.JSONDecodeError):
            self.enabled = True
            self._save_remote_config()

        # Load remote-clients.json
        self._clients_path = os.path.join(self.config_dir, "remote-clients.json")
        self._load_clients()

    def _save_remote_config(self) -> None:
        """Persist server config."""
        cfg = {
            "enabled": self.enabled,
            "host": self.host,
            "port": self.port,
            "previews_enabled": bool(self.previews_enabled),
        }
        self._write_private_json(self._remote_config_path, cfg)

    def _load_clients(self) -> None:
        """Load client registry, dropping tokens whose absolute lifetime has passed."""
        self._clients: List[dict] = []
        try:
            with open(self._clients_path, "r") as f:
                loaded = json.load(f)
                self._clients = loaded if isinstance(loaded, list) else []
        except (OSError, json.JSONDecodeError):
            return
        kept = [client for client in self._clients if not self._client_expired(client)]
        if len(kept) != len(self._clients):
            self._clients = kept
            self._save_clients()

    @staticmethod
    def _client_expires_at(client: dict) -> float:
        """Absolute expiry of a client record.

        Records written before expiry existed have no `expires_at`; they are given the
        same 30 days from creation, so an old long-lived token cannot outlive the rule.
        """
        value = client.get("expires_at")
        if value is None:
            try:
                created = float(client.get("created_at") or 0)
            except (TypeError, ValueError):
                created = 0.0
            return created + SESSION_MAX_AGE if created else 0.0
        try:
            return float(value)
        except (TypeError, ValueError):
            return 0.0

    def _client_expired(self, client: dict, now: Optional[float] = None) -> bool:
        return self._client_expires_at(client) <= (now if now is not None else time.time())

    def _save_clients(self) -> None:
        """Persist client registry."""
        self._write_private_json(self._clients_path, self._clients)

    @staticmethod
    def _write_private_json(path: str, data) -> None:
        """Atomically replace `path` with mode-0600 JSON (tokens' hashes live here)."""
        tmp = f"{path}.{os.getpid()}.tmp"
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump(data, f, indent=2)
            os.replace(tmp, path)
        except OSError:
            try:
                os.unlink(tmp)
            except OSError:
                pass

    LAST_SEEN_PERSIST_SECONDS = 60.0

    def _touch_client(self, client: dict) -> None:
        """Record activity; hit the disk only when last_seen moved by more than a minute."""
        now = time.time()
        previous = client.get("last_seen") or 0
        if now - previous > self.LAST_SEEN_PERSIST_SECONDS:
            client["last_seen"] = now
            self._save_clients()

    # -- pairing code management -------------------------------------------------

    def _set_session_cookie(self, response, token: str, max_age: int = SESSION_MAX_AGE) -> None:
        """Set the one session cookie with attributes identical on every path.

        The panel is plain HTTP by design, so the cookie deliberately has no `Secure`
        attribute (a Secure cookie would never be sent back); HttpOnly, SameSite=Strict,
        Path=/ and the 30-day cap are enforced on every pairing path.
        """
        response.set_cookie(
            SESSION_COOKIE,
            token,
            max_age=max_age,
            path="/",
            httponly=True,
            samesite="Strict",
        )

    def _rotate_pairing_code(self) -> None:
        """Generate a new 6-digit pairing code, valid for 10 minutes."""
        # A guessable code defeats the point of pairing; use the system CSPRNG.
        self._pairing_code = f"{secrets.randbelow(1_000_000):06d}"
        self._pairing_expires_at = time.time() + 600  # 10 minutes

    @property
    def pairing_code(self) -> str | None:
        """Return a usable pairing code, minting a fresh one if the last expired.

        Codes are single-use and time-limited, so they must be regenerated on demand —
        otherwise a device opened ten minutes after the server started can never pair.
        """
        if self._pairing_code is None or time.time() > self._pairing_expires_at:
            self._rotate_pairing_code()
        return self._pairing_code

    @property
    def pairing_expires_at(self) -> float:
        """Return when the current pairing code expires."""
        return self._pairing_expires_at

    # -- authentication ----------------------------------------------------------

    def _hash_token(self, token: str) -> str:
        """Hash a token for storage."""
        return hashlib.sha256(token.encode()).hexdigest()

    def _find_client_by_token(self, token: str) -> Optional[dict]:
        """Find a live client by token (constant-time comparison)."""
        token_hash = self._hash_token(token)
        now = time.time()
        for client in self._clients:
            # Use constant-time comparison
            if hmac.compare_digest(client.get("token_sha256", ""), token_hash):
                if self._client_expired(client, now):
                    return None
                return client
        return None

    def _get_client_by_id(self, client_id: str) -> Optional[dict]:
        """Find a client by ID."""
        for client in self._clients:
            if client.get("id") == client_id:
                return client
        return None

    # -- request handlers --------------------------------------------------------

    async def _handle_state(self, request: aiohttp.web.Request) -> aiohttp.web.Response:
        """GET /api/state -> service state snapshot."""
        await self._check_auth(request)
        return aiohttp.web.json_response(await self.state_async())

    STATE_CACHE_SECONDS = 0.75

    async def state_async(self) -> dict:
        """State snapshot built off the event loop.

        Concurrent callers share one in-flight build, and a result younger than
        STATE_CACHE_SECONDS is reused, so polling clients cannot multiply the
        subprocess spawns the builder performs.
        """
        if self._state_cache is not None and \
                time.monotonic() - self._state_cache_at < self.STATE_CACHE_SECONDS:
            return self._state_cache
        gen = self._state_gen
        task = self._state_task
        if task is None or task.done() or getattr(task, "_sunbeam_gen", gen) != gen:
            # No build, or the one in flight started before a command changed things.
            task = asyncio.ensure_future(self._build_state(gen))
            task._sunbeam_gen = gen  # type: ignore[attr-defined]
            self._state_task = task
        return await asyncio.shield(task)

    async def _build_state(self, gen: int) -> dict:
        try:
            state = await asyncio.to_thread(self._safe_state)
            state = self._decorate_state(state)
            if gen == self._state_gen:  # a build older than the last command is not cached
                self._state_cache = state
                self._state_cache_at = time.monotonic()
            return state
        finally:
            current = self._state_task
            if current is not None and getattr(current, "_sunbeam_gen", gen) == gen:
                self._state_task = None

    def _decorate_state(self, state: dict) -> dict:
        """Add what only the server knows to a service snapshot.

        The browser cannot ask a loopback-only endpoint for the pairing code or its
        expiry, cannot see the other paired clients, and cannot know which backend
        build it is talking to. All of that belongs in the one snapshot every page
        already reads, so no page needs a second request or a "refresh".
        """
        if not isinstance(state, dict):
            return state
        app = state.get("app")
        app = dict(app) if isinstance(app, dict) else {}
        app["backend_version"] = self._version
        state["app"] = app

        connected_ids = {ws_id.split("|")[0] for ws_id in self._ws_subscriptions}
        peers: Dict[str, str] = {}
        for ws_id, addr in list(self._ws_peers.items()):
            if ws_id in self._ws_subscriptions and addr:
                peers[ws_id.split("|")[0]] = addr
        preview_status = {
            "enabled": bool(self.previews_enabled),
            "watching": self._preview_broker.watching() if (self.previews_enabled and self._preview_broker) else 0,
            "max_fps": preview.MAX_FPS,
            "max_width": preview.MAX_WIDTH,
            "output": self._preview_output(state),
        }
        state["preview"] = preview_status
        # The display canvas draws previews inside the real output rectangle, so the
        # flag belongs on that output — the service built the rest before the broker
        # knew whether a viewer existed.
        displays = state.get("displays")
        if isinstance(displays, dict):
            for row in displays.get("outputs") or []:
                if isinstance(row, dict):
                    row["preview"] = bool(preview_status["output"]) and \
                        row.get("name") == preview_status["output"]
            displays["preview_output"] = preview_status["output"]
        state["remote"] = {
            "version": self._version,
            "port": self.port,
            "pairing_code": self.pairing_code,
            "pairing_code_expires_at": self.pairing_expires_at,
            "clients": [
                {
                    "id": client.get("id", ""),
                    "name": client.get("name", ""),
                    "last_seen": client.get("last_seen"),
                    "created_at": client.get("created_at"),
                    "connected": client.get("id", "") in connected_ids,
                    "address": peers.get(client.get("id", ""), ""),
                }
                for client in self._clients
            ],
        }
        describe = getattr(self.service, "describe_peer", None)
        if callable(describe):
            classify = None
            for row in state["remote"]["clients"]:
                if not row.get("address"):
                    continue
                try:
                    if classify is None:
                        classify = self.service.link_classifier()
                    row.update({"link": describe(row["address"], classify)})
                except Exception:  # noqa: BLE001 - a label must not break the snapshot
                    pass
        return state

    @staticmethod
    def _preview_output(state: dict) -> str:
        """Which output the dashboard should ask for, from the snapshot alone."""
        display_raw = state.get("display")
        display = display_raw if isinstance(display_raw, dict) else {}
        target = display.get("target") or ""
        if target:
            return str(target)
        for key in ("targets", "outputs"):
            rows = display.get(key)
            if isinstance(rows, list):
                for row in rows:
                    if isinstance(row, dict) and row.get("current") and row.get("name"):
                        return str(row["name"])
                for row in rows:
                    if isinstance(row, dict) and row.get("name"):
                        return str(row["name"])
        return ""

    @staticmethod
    def _state_digest(state: dict) -> str:
        """One cheap fingerprint of a snapshot, used to decide if it changed."""
        try:
            payload = json.dumps(state, sort_keys=True, default=str)
        except (TypeError, ValueError):
            payload = repr(state)
        return hashlib.sha256(payload.encode("utf-8", "replace")).hexdigest()

    @staticmethod
    async def _json_object(request: aiohttp.web.Request) -> dict:
        """Parse a body that must be a JSON object.

        `[]`, `null`, `"text"` and `42` all parse as valid JSON and then explode on
        `.get()`, so a client mistake surfaced as a 500 instead of a 400.
        """
        data = await request.json()
        if not isinstance(data, dict):
            raise ValueError("expected a JSON object")
        return data

    async def _handle_command(self, request: aiohttp.web.Request) -> aiohttp.web.Response:
        """POST /api/command -> execute a command."""
        client = await self._check_auth(request)
        try:
            data = await self._json_object(request)
        except (json.JSONDecodeError, ValueError):
            return aiohttp.web.json_response(
                {"ok": False, "error": "invalid JSON", "data": None}, status=400
            )

        name = data.get("name", "")
        payload = data.get("payload", {})

        # Validate command exists
        commands = {c["name"] for c in self.service.describe_commands()}
        if name not in commands:
            return aiohttp.web.json_response(
                {"ok": False, "error": f"unknown command '{name}'", "data": None}, status=400
            )

        # Execute off the event loop. A command that touches the radio can block for
        # tens of seconds while hostapd waits on a regulatory check; running it inline
        # froze every other request, so the page could not even ask what happened.
        result = await asyncio.to_thread(self.service.execute, name, payload, actor=client["name"])
        self._invalidate_state()
        return aiohttp.web.json_response(result)

    async def _handle_commands(self, request: aiohttp.web.Request) -> aiohttp.web.Response:
        """GET /api/commands -> command metadata."""
        await self._check_auth(request)
        return aiohttp.web.json_response(self.service.describe_commands())

    async def _handle_clients(self, request: aiohttp.web.Request) -> aiohttp.web.Response:
        """GET /api/clients -> connected clients."""
        await self._check_auth(request)
        # Include websocket connection status
        connected_ids: Set[str] = {
            ws_id.split("|")[0] for ws_id in self._ws_subscriptions
        }

        clients = []
        for client in self._clients:
            cid = client.get("id", "")
            clients.append(
                {
                    "id": cid,
                    "name": client.get("name", ""),
                    "last_seen": client.get("last_seen"),
                    "created_at": client.get("created_at"),
                    "connected": cid in connected_ids,
                }
            )
        return aiohttp.web.json_response(clients)

    async def _handle_ipad_log(self, request: aiohttp.web.Request) -> aiohttp.web.Response:
        """GET /api/ipad/log?lines=&process= -> short tail of the device log."""
        await self._check_auth(request)
        try:
            lines = max(20, min(400, int(request.query.get("lines", 120))))
        except ValueError:
            lines = 120
        process = (request.query.get("process") or "").strip()
        return aiohttp.web.json_response(self.service.apple_log(lines=lines, process=process))

    async def _handle_prune_clients(self, request: aiohttp.web.Request) -> aiohttp.web.Response:
        """POST /api/clients/prune -> forget clients that have been gone for a while.

        A device that is merely asleep is not stale. Only sessions that have not been
        seen for a day are dropped, so this can never sign out something in the room.
        """
        await self._check_auth(request)
        try:
            data = await self._json_object(request)
        except (json.JSONDecodeError, ValueError):
            data = {}
        max_age = float(data.get("max_age", 86400))
        cutoff = time.time() - max_age
        before = len(self._clients)
        now = time.time()
        self._clients = [
            c for c in self._clients
            if not self._client_expired(c, now) and (c.get("last_seen") or 0) >= cutoff
        ]
        self._save_clients()
        return aiohttp.web.json_response(
            {"ok": True, "removed": before - len(self._clients), "remaining": len(self._clients)}
        )

    async def _handle_revoke(self, request: aiohttp.web.Request) -> aiohttp.web.Response:
        """POST /api/revoke -> revoke a client."""
        await self._check_auth(request)
        try:
            data = await self._json_object(request)
        except (json.JSONDecodeError, ValueError):
            return aiohttp.web.json_response(
                {"ok": False, "error": "invalid JSON"}, status=400
            )

        client_id = data.get("id", "")
        client = self._get_client_by_id(client_id)
        if not client:
            return aiohttp.web.json_response({"ok": False, "error": "client not found"})

        # Remove from registry
        self._clients = [c for c in self._clients if c.get("id") != client_id]
        self._save_clients()

        # Close websockets for this client
        to_close = [
            ws_id for ws_id in self._ws_subscriptions
            if ws_id.split("|")[0] == client_id
        ]
        for ws_id in to_close:
            entry = self._ws_subscriptions.pop(ws_id, None)
            if entry is None:
                continue   # the socket's own handler already cleaned up
            ws, _cname = entry
            await ws.close(code=1001, message=b"client revoked")

        return aiohttp.web.json_response({"ok": True})

    async def _handle_audit(self, request: aiohttp.web.Request) -> aiohttp.web.Response:
        """GET /api/audit?limit=50 -> audit log."""
        await self._check_auth(request)
        try:
            limit = int(request.query.get("limit", 50))
        except (TypeError, ValueError):
            raise aiohttp.web.HTTPBadRequest(text="limit must be a number") from None
        # A negative limit reached `list[-limit:]`, which silently returns everything.
        limit = max(1, min(limit, 1000))
        entries = self.service.audit_log(limit)
        return aiohttp.web.json_response(entries)

    # -- throughput measurement ---------------------------------------------

    @staticmethod
    def _speed_key(client: dict) -> str:
        return str(client.get("id") or client.get("token_sha256") or "")

    async def _acquire_speed_slot(self, client: dict) -> bool:
        """Take one of the token's speed-test leases, or report that none is free."""
        key = self._speed_key(client)
        async with self._speed_lock:
            if sum(self._speed_active.values()) >= self.SPEED_MAX_CONCURRENT_TOTAL:
                return False
            used = self._speed_active.get(key, 0)
            if used >= self.SPEED_MAX_CONCURRENT_PER_TOKEN:
                return False
            self._speed_active[key] = used + 1
            return True

    async def _release_speed_slot(self, client: dict) -> None:
        key = self._speed_key(client)
        async with self._speed_lock:
            remaining = self._speed_active.get(key, 0) - 1
            if remaining > 0:
                self._speed_active[key] = remaining
            else:
                self._speed_active.pop(key, None)

    async def _handle_speed_ping(self, request: aiohttp.web.Request) -> aiohttp.web.Response:
        """GET /api/speed/ping -> the smallest possible round trip.

        Both timestamps are reported so a client can split the round trip into
        server processing and network time instead of blaming one for the other.
        """
        received = time.time()
        await self._check_auth(request)
        return aiohttp.web.json_response(
            {"ok": True, "received": received, "at": time.time()}
        )

    async def _handle_speed_down(self, request: aiohttp.web.Request) -> aiohttp.web.Response:
        """GET /api/speed/down?bytes=N -> a fixed-size body, for measuring download speed."""
        client = await self._check_auth(request)
        try:
            try:
                wanted = int(request.query.get("bytes", 4_000_000))
            except (TypeError, ValueError):
                raise aiohttp.web.HTTPBadRequest(text="bytes must be a number") from None
        except ValueError:
            wanted = 4_000_000
        wanted = max(1024, min(wanted, SPEED_MAX_BYTES))

        if not await self._acquire_speed_slot(client):
            return aiohttp.web.json_response(
                {"ok": False, "error": "a speed test is already running"}, status=429)
        try:
            return await self._stream_speed_down(request, wanted)  # type: ignore[return-value]
        finally:
            await self._release_speed_slot(client)

    async def _stream_speed_down(self, request: aiohttp.web.Request,
                                 wanted: int) -> aiohttp.web.StreamResponse:
        peer = peer_address(request)
        response = aiohttp.web.StreamResponse(
            status=200,
            headers={"Content-Type": "application/octet-stream",
                     "Cache-Control": "no-store",
                     # Which address the measurement actually came from, so the client can
                     # show whether it ran over the cable or over the network.
                     "X-Client-Address": peer,
                     "X-Client-Link": self._describe_peer(peer)},
        )
        response.content_length = wanted
        await response.prepare(request)
        deadline = time.monotonic() + self.SPEED_MAX_SECONDS
        sent = 0
        try:
            while sent < wanted:
                # A cancelled speed test drops the connection mid-body. Stop generating
                # instead of filling the socket buffer until aiohttp complains.
                if request.transport is None or request.transport.is_closing():
                    return response
                if time.monotonic() >= deadline:
                    # Wall-clock cap: truncate rather than let one client hold a lease
                    # (and the link) for as long as it keeps asking for bytes.
                    request.transport.close()
                    return response
                size = min(SPEED_CHUNK, wanted - sent)
                await response.write(SPEED_BUFFER[:size])
                sent += size
            await response.write_eof()
        except (ConnectionResetError, BrokenPipeError, RuntimeError):
            # The client hung up; that is a cancelled test, not a server fault.
            pass
        return response

    async def _handle_link(self, request: aiohttp.web.Request) -> aiohttp.web.Response:
        """GET /api/link -> which interface this client is actually measured over."""
        await self._check_auth(request)
        return aiohttp.web.json_response(self.service.link_for(peer_address(request)))

    async def _handle_speed_up(self, request: aiohttp.web.Request) -> aiohttp.web.Response:
        """POST /api/speed/up -> swallow a body, for measuring upload speed."""
        client = await self._check_auth(request)
        if not await self._acquire_speed_slot(client):
            return aiohttp.web.json_response(
                {"ok": False, "error": "a speed test is already running"}, status=429)
        deadline = time.monotonic() + self.SPEED_MAX_SECONDS
        received = 0
        try:
            async for chunk in request.content.iter_chunked(SPEED_CHUNK):
                if time.monotonic() >= deadline:
                    raise aiohttp.web.HTTPRequestTimeout(
                        text=json.dumps({"error": "speed test exceeded its time limit"}))
                received += len(chunk)
                if received > SPEED_MAX_BYTES:
                    raise aiohttp.web.HTTPRequestEntityTooLarge(
                        max_size=SPEED_MAX_BYTES, actual_size=received)
        finally:
            await self._release_speed_slot(client)
        return aiohttp.web.json_response(
            {"ok": True, "bytes": received, "link": self._describe_peer(peer_address(request))})

    async def _handle_pair_code_post(self, request: aiohttp.web.Request) -> aiohttp.web.Response:
        """POST /api/pair/code -> rotate pairing code (loopback or authenticated)."""
        if not self._is_loopback(request):
            await self._check_auth(request)

        self._rotate_pairing_code()
        return aiohttp.web.json_response(
            {
                "code": self._pairing_code,
                "expires_at": self._pairing_expires_at,
            }
        )

    async def _handle_pair_code_get(self, request: aiohttp.web.Request) -> aiohttp.web.Response:
        """GET /api/pair/code -> get current code (loopback only)."""
        if not self._is_loopback(request):
            return aiohttp.web.json_response({"ok": False, "error": "loopback only"}, status=403)

        code = self.pairing_code or ""
        return aiohttp.web.json_response(
            {
                "code": code,
                "expires_at": self._pairing_expires_at if code else 0,
            }
        )

    async def _handle_auto_pair(self, request: aiohttp.web.Request) -> aiohttp.web.Response:
        """POST /api/pair/auto -> pair without a code when the link is ours.

        Only a link we physically own qualifies (USB cable, direct cable, our own
        access point). Everything else must type the code, which is the whole point
        of the code existing.
        """
        link = getattr(self.service, "trusted_link", lambda _a: "")(
            request.remote or "")
        if not link:
            return aiohttp.web.json_response(
                {"ok": False, "error": "this link needs a pairing code"}, status=403
            )

        try:
            data = await self._json_object(request)
        except (json.JSONDecodeError, ValueError):
            data = {}
        name = (data.get("name") or "").strip() or f"Device on {link}"

        token = secrets.token_hex(32)
        client_id = secrets.token_hex(8)
        now = time.time()
        client = {
            "id": client_id,
            "name": name[:40],
            "token_sha256": self._hash_token(token),
            "created_at": now,
            "last_seen": now,
            "expires_at": now + SESSION_MAX_AGE,
            "auto_pair": True,
            "link": link,
        }
        self._clients.append(client)
        self._save_clients()

        response = aiohttp.web.json_response(
            {"ok": True, "token": token, "link": link,
             "client": {"id": client_id, "name": client["name"]}}
        )
        self._set_session_cookie(response, token)
        return response

    # -- opt-in screen preview ---------------------------------------------------
    # A preview is the user's screen. It is served only to an authenticated paired
    # session on loopback or on a link the host physically owns, only when the host
    # has set previews_enabled, and only at 1 fps / 320 px / JPEG.
    PREVIEW_MAX_WIDTH = preview.MAX_WIDTH

    def preview_broker(self) -> "preview.PreviewBroker":
        if self._preview_broker is None:
            self._preview_broker = preview.build_broker()
        return self._preview_broker

    def preview_allowed_from(self, request: aiohttp.web.Request) -> bool:
        if self._is_loopback(request):
            return True
        link = getattr(self.service, "trusted_link", None)
        if not callable(link):
            return False
        try:
            return bool(link(peer_address(request)))
        except Exception:  # noqa: BLE001 - a broken link probe must not open the gate
            return False

    async def _handle_preview_allow(self, request: aiohttp.web.Request) -> aiohttp.web.Response:
        """POST /api/preview/allow {enabled} -> turn host-side previews on or off.

        The dashboard's own switch. Only a paired session on the host or its own
        cable/hotspot link may flip it - the same gate the frames themselves use - so a
        device on the general LAN can never switch a screen preview on.
        """
        await self._check_auth(request)
        if not self.preview_allowed_from(request):
            return aiohttp.web.json_response(
                {"ok": False,
                 "error": "previews can only be switched on from the host or its own cable or hotspot link"},
                status=403)
        try:
            data = await self._json_object(request)
        except (json.JSONDecodeError, ValueError):
            return aiohttp.web.json_response({"ok": False, "error": "invalid JSON"}, status=400)
        self.previews_enabled = bool(data.get("enabled"))
        self._save_remote_config()
        self._invalidate_state()
        return aiohttp.web.json_response({"ok": True, "enabled": self.previews_enabled})

    async def _handle_preview(self, request: aiohttp.web.Request) -> aiohttp.web.Response:
        """GET /api/preview?output=<name> -> one low-rate JPEG thumbnail."""
        client = await self._check_auth(request)
        if not self.previews_enabled:
            return aiohttp.web.json_response(
                {"ok": False, "error": "screen previews are off on this host"}, status=403)
        if not self.preview_allowed_from(request):
            return aiohttp.web.json_response(
                {"ok": False,
                 "error": "previews are only available on the host or its own cable or hotspot link"},
                status=403)
        output = (request.query.get("output") or "").strip()
        if output and not preview._OUTPUT_NAME.match(output):
            return aiohttp.web.json_response(
                {"ok": False, "error": "invalid output name"}, status=400)
        broker = self.preview_broker()
        viewer = client.get("id") or peer_address(request)
        try:
            jpeg = await asyncio.to_thread(broker.frame, viewer, output)
        except preview.PreviewUnavailable as error:
            return aiohttp.web.json_response({"ok": False, "error": str(error)}, status=503)
        return aiohttp.web.Response(
            body=jpeg,
            headers={
                "Content-Type": "image/jpeg",
                "Cache-Control": "no-store",
                "X-Preview-Rate": f"max {preview.MAX_FPS} fps",
                "X-Preview-Width": str(preview.MAX_WIDTH),
            },
        )

    # A panel left open for days on a phone will go to sleep without closing its
    # socket; the heartbeat notices, and the caps stop one client holding the lot.
    WS_HEARTBEAT_SECONDS = 30.0
    WS_MAX_TOTAL = 32
    WS_MAX_PER_CLIENT = 8
    WS_SEND_TIMEOUT = 5.0

    PAIR_MAX_FAILURES = 5
    PAIR_WINDOW_SECONDS = 60.0

    # Defaults live at module scope; the class copies make them overridable per server.
    SPEED_MAX_SECONDS = SPEED_MAX_SECONDS
    SPEED_MAX_CONCURRENT_PER_TOKEN = SPEED_MAX_CONCURRENT_PER_TOKEN
    SPEED_MAX_CONCURRENT_TOTAL = SPEED_MAX_CONCURRENT_TOTAL

    def _pair_failures_for(self, peer: str) -> list:
        now = time.time()
        for other in list(self._pair_failures):
            kept = [w for w in self._pair_failures[other] if now - w < self.PAIR_WINDOW_SECONDS]
            if kept:
                self._pair_failures[other] = kept
            else:
                del self._pair_failures[other]
        recent = self._pair_failures.get(peer, [])
        self._pair_failures[peer] = recent
        return recent

    # A ceiling on total guessing across every peer. Reaching it refuses further
    # attempts for the rest of the window; it never rotates the code, because doing so
    # would let one attacker invalidate the code a legitimate device is about to type.
    PAIR_GLOBAL_MAX_FAILURES = 30

    def _pair_global_recent(self) -> list:
        now = time.time()
        self._pair_global_failures = [
            stamp for stamp in self._pair_global_failures
            if now - stamp < self.PAIR_WINDOW_SECONDS
        ]
        return self._pair_global_failures

    def _note_pair_failure(self, peer: str) -> None:
        now = time.time()
        self._pair_failures.setdefault(peer, []).append(now)
        self._pair_global_recent().append(now)

    def _pair_blocked(self, peer: str) -> bool:
        return (len(self._pair_failures_for(peer)) >= self.PAIR_MAX_FAILURES
                or len(self._pair_global_recent()) >= self.PAIR_GLOBAL_MAX_FAILURES)

    async def _handle_pair(self, request: aiohttp.web.Request) -> aiohttp.web.Response:
        """POST /api/pair -> authenticate with pairing code."""
        peer = peer_address(request)
        if self._pair_blocked(peer):
            return aiohttp.web.json_response(
                {"ok": False, "error": "too many attempts, wait a minute"}, status=429
            )
        try:
            data = await self._json_object(request)
        except (json.JSONDecodeError, ValueError):
            return aiohttp.web.json_response(
                {"ok": False, "error": "invalid JSON"}, status=400
            )

        code = data.get("code", "")
        name = str(data.get("name") or "iPad").strip()[:40] or "iPad"

        # Validate code
        if (not code or not hmac.compare_digest(str(code), str(self.pairing_code or ""))
                or time.time() > self._pairing_expires_at):
            self._note_pair_failure(peer)
            return aiohttp.web.json_response(
                {"ok": False, "error": "invalid or expired code"}, status=401
            )

        # Generate token
        token = secrets.token_hex(32)  # 64 hex chars
        token_hash = self._hash_token(token)

        # Create client record
        client_id = secrets.token_hex(8)  # 16 hex chars
        now = time.time()
        client = {
            "id": client_id,
            "name": name,
            "token_sha256": token_hash,
            "created_at": now,
            "last_seen": now,
            "expires_at": now + SESSION_MAX_AGE,
        }
        self._clients.append(client)
        self._save_clients()

        # Rotate code after use
        self._rotate_pairing_code()

        # Set session cookie
        response = aiohttp.web.json_response(
            {
                "ok": True,
                "token": token,
                "client": {
                    "id": client_id,
                    "name": name,
                    "created_at": client["created_at"],
                },
            }
        )
        self._set_session_cookie(response, token)
        return response

    async def _handle_ws(self, request: aiohttp.web.Request) -> aiohttp.web.WebSocketResponse:
        """GET /ws -> websocket stream."""
        # Auth via token query param or cookie
        token = request.query.get("token", "")
        if not token:
            token = session_token(request)

        if not token:
            raise aiohttp.web.HTTPUnauthorized(text=json.dumps({"error": "unauthorized"}))

        client = self._find_client_by_token(token)
        if not client:
            raise aiohttp.web.HTTPUnauthorized(text=json.dumps({"error": "unauthorized"}))

        # Update last_seen
        self._touch_client(client)

        # Create websocket
        # Cap how many sockets one client (or the whole server) can hold open.
        async with self._ws_lock:
            mine = sum(1 for ws_id in self._ws_subscriptions
                       if ws_id.startswith(f"{client['id']}|"))
            if len(self._ws_subscriptions) >= self.WS_MAX_TOTAL:
                raise aiohttp.web.HTTPTooManyRequests(
                    text=json.dumps({"error": "too many open panels"}))
            if mine >= self.WS_MAX_PER_CLIENT:
                raise aiohttp.web.HTTPTooManyRequests(
                    text=json.dumps({"error": "too many panels for this device"}))

        # heartbeat: the server pings and drops a peer that stops answering.
        ws = aiohttp.web.WebSocketResponse(heartbeat=self.WS_HEARTBEAT_SECONDS)
        await ws.prepare(request)

        # Track subscription
        async with self._ws_lock:
            self._ws_counter += 1
            ws_id = f"{client['id']}|{self._ws_counter}"
            self._ws_subscriptions[ws_id] = (ws, client["name"])
            self._ws_client_ids[ws_id] = client["id"]
            self._ws_peers[ws_id] = peer_address(request)

        try:
            # Send hello
            hello = await self.state_async()
            await ws.send_json(
                {
                    "event": "hello",
                    "state": hello,
                }
            )
            self._push_digest = self._state_digest(hello)

            # Subscribe to service updates
            if self._service_unsubscribe is None:
                self._service_unsubscribe = self.service.subscribe(self._on_service_event)

            # Ping/pong loop
            async for msg in ws:
                if msg.type == aiohttp.WSMsgType.PING:
                    await ws.pong()
                elif msg.type == aiohttp.WSMsgType.TEXT:
                    # The stream is one-way; anything a client sends is ignored, but a
                    # binary frame is a protocol error worth closing on.
                    continue
                elif msg.type in (aiohttp.WSMsgType.BINARY, aiohttp.WSMsgType.CONTINUATION):
                    await ws.close(code=aiohttp.WSCloseCode.UNSUPPORTED_DATA,
                                   message=b"binary frames are not accepted")
                    break
                elif msg.type == aiohttp.WSMsgType.CLOSE:
                    break
                elif msg.type == aiohttp.WSMsgType.ERROR:
                    break
        finally:
            async with self._ws_lock:
                self._ws_subscriptions.pop(ws_id, None)
                self._ws_client_ids.pop(ws_id, None)
                self._ws_peers.pop(ws_id, None)

        return ws

    async def _handle_static(self, request: aiohttp.web.Request) -> aiohttp.web.Response:
        """GET / and GET /<path> -> serve static files."""
        # Get the requested path
        rel_path = request.match_info.get("path", "")
        if not rel_path:
            rel_path = "index.html"

        # Prevent path traversal
        # Normalize the path and ensure it's within web_root
        try:
            full_path = Path(self.web_root).resolve() / rel_path
            full_path = full_path.resolve()  # Resolve symlinks and ..
            web_root_path = Path(self.web_root).resolve()

            # String prefixes are not containment: /srv/web-evil startswith /srv/web.
            if not full_path.is_relative_to(web_root_path):
                raise aiohttp.web.HTTPNotFound(text="forbidden")

            if not full_path.exists():
                raise aiohttp.web.HTTPNotFound()

            # Serve file
            if full_path.is_dir():
                # Try index.html in directory
                full_path = full_path / "index.html"
                if not full_path.exists():
                    raise aiohttp.web.HTTPNotFound()

            # Guess content type
            content_type, _ = mimetypes.guess_type(str(full_path))
            if content_type is None:
                content_type = "application/octet-stream"

            # The tablet's web view caches by URL, so the URLs themselves must change when the
            # files do. Stamping them here is the only way to guarantee a reload fetches the
            # new bundle instead of the copy it already has.
            if full_path.name == "index.html":
                stamp = self._asset_stamp()
                html = full_path.read_text(encoding="utf-8")
                # Every local script and stylesheet, not just the entry bundle: the
                # client is split into modules under js/, and each needs the same
                # version stamp so a tablet reload cannot mix old and new files.
                # Absolute (http(s):, //) and already-versioned URLs are left alone.
                html = re.sub(
                    r"""(src|href)=(["'])((?:(?!https?:|//)[^"'])+\.(?:js|css))\2""",
                    lambda m: f'{m.group(1)}={m.group(2)}{m.group(3)}?v={stamp}{m.group(2)}',
                    html,
                )
                # index.html is rewritten on the way out, so the build version a browser
                # actually loaded can be stamped into it too. A tab keeps this value
                # across server upgrades, which is what makes "Update app" honest.
                html = re.sub(
                    r'(<meta name="sunbeam-version" content=")[^"]*(")',
                    lambda m: f"{m.group(1)}{self._version}{m.group(2)}",
                    html,
                )
                return aiohttp.web.Response(
                    text=html,
                    headers={"Content-Type": "text/html",
                             # `no-store` also stopped the browser from revalidating;
                             # `no-cache` keeps an open panel on the newest build and
                             # still lets it reuse a copy when nothing changed.
                             "Cache-Control": "no-cache, must-revalidate"},
                )

            headers = {"Content-Type": content_type}
            # A redeploy must be visible on the next tap, not after the tablet decides to
            # drop its cached bundle. Content changes rarely carry the same name.
            if full_path.suffix in (".html", ".js", ".css", ".webmanifest"):
                headers["Cache-Control"] = "no-cache, must-revalidate"

            return aiohttp.web.FileResponse(  # type: ignore
                full_path, headers=headers
            )
        except (ValueError, OSError):
            raise aiohttp.web.HTTPNotFound() from None

    def _asset_stamp(self) -> str:
        """Fingerprint of the client bundle, used to version its URLs.

        SHA-256 rather than MD5 (FIPS builds refuse MD5), and the cache is keyed by
        the files' mtimes: a redeploy that replaces a bundle changes the stamp even if
        the service is not restarted. A new or removed file changes the key too.
        """
        import hashlib

        names = ["app.js", "styles.css"]
        js_root = Path(self.web_root) / "js"
        if js_root.is_dir():
            # The client is split by area; the stamp must cover every module or a
            # changed page script would keep its old URL.
            names.extend(
                str(p.relative_to(self.web_root)) for p in sorted(js_root.rglob("*.js"))
            )
        files = []
        key_parts = []
        for name in names:
            path = Path(self.web_root) / name
            try:
                mtime = path.stat().st_mtime_ns
            except OSError:
                continue
            files.append(path)
            key_parts.append((name, mtime))

        key = tuple(key_parts)
        cached = getattr(self, "_stamp_cache", None)
        if cached and cached[0] == key:
            return cached[1]

        digest = hashlib.sha256()
        for path in files:
            try:
                digest.update(path.read_bytes())
            except OSError:
                pass
        stamp = digest.hexdigest()[:8]
        self._stamp_cache = (key, stamp)
        return stamp

    # -- authentication helper ---------------------------------------------------

    async def _check_auth(self, request: aiohttp.web.Request) -> dict:
        """Extract and validate authentication.

        Returns:
            dict: The client record.

        Raises:
            HTTPUnauthorized: If auth is invalid or missing.
        """
        # Try Bearer token (the auth scheme is case-insensitive, RFC 7235)
        auth_header = request.headers.get("Authorization", "")
        token = None
        scheme, _, credential = auth_header.partition(" ")
        if scheme.lower() == "bearer":
            token = credential.strip()

        # Try session cookie
        if not token:
            token = session_token(request)

        if not token:
            raise aiohttp.web.HTTPUnauthorized(text=json.dumps({"error": "unauthorized"}))

        client = self._find_client_by_token(token)
        if not client:
            raise aiohttp.web.HTTPUnauthorized(text=json.dumps({"error": "unauthorized"}))

        # Update last_seen
        self._touch_client(client)

        return client

    def _is_loopback(self, request: aiohttp.web.Request) -> bool:
        """True only when the TCP peer itself is a loopback address.

        `request.remote` (and any forwarding header) is not evidence: a local process,
        another user, or a proxy can claim anything there. The transport's peername is
        the address the kernel accepted the connection from.
        """
        transport = getattr(request, "transport", None)
        peer = transport.get_extra_info("peername") if transport is not None else None
        if not peer:
            return False
        try:
            address = str(peer[0]).split("%", 1)[0]
            return ipaddress.ip_address(address).is_loopback
        except (IndexError, TypeError, ValueError):
            return False

    # -- service event handling --------------------------------------------------

    def _safe_state(self) -> dict:
        """Build the state, or serve the last one that worked and say why it is old."""
        try:
            state = self.service.state()
        except Exception as error:  # noqa: BLE001 - a UI feed must not die on one card
            signature = f"{type(error).__name__}: {error}"
            with self._state_lock:
                is_new = signature != self._state_error
                self._state_error = signature
                stale = dict(self._last_state or {})
            if is_new:
                logging.getLogger(__name__).exception("state build failed")
            stale["stale"] = True
            stale["stale_reason"] = signature
            return stale
        with self._state_lock:
            self._last_state = state
            self._state_error = None
        return state

    def _on_service_event(self, event: dict) -> None:
        """Forward service events to all websocket subscribers.

        The service can call this from the event loop or from a worker thread — commands
        run off the loop so a slow radio operation cannot stall the page. create_task only
        works on the loop thread, so detect the case and hand the coroutine over.
        """
        coro = self._broadcast_event(event)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop is not None:
            loop.create_task(coro)
            return
        target = getattr(self, "_loop", None)
        if target is None or target.is_closed():
            coro.close()
            return
        asyncio.run_coroutine_threadsafe(coro, target)

    async def _fresh_state(self) -> dict:
        """A command just changed things: drop the cache, then build off the loop."""
        self._invalidate_state()
        return await self.state_async()

    def _invalidate_state(self) -> None:
        """Drop the cache and orphan any build that started before this moment."""
        self._state_gen += 1
        self._state_cache = None

    async def _broadcast_event(self, event: dict) -> None:
        """Async helper to broadcast event to websockets."""
        # Only broadcast state changes, not every event
        if event.get("event") == "command":
            # Send the new state after a command
            state = await self._fresh_state()
            self._push_digest = self._state_digest(state)
            await self._send_state(state)
            return

        msg = event

        # Snapshot under the lock, send outside it: one stalled client must not hold
        # the lock (and with it every other client and every new connection).
        async with self._ws_lock:
            targets = list(self._ws_subscriptions.items())

        async def send(ws_id, ws):
            try:
                await asyncio.wait_for(ws.send_json(msg), self.WS_SEND_TIMEOUT)
                return None
            except Exception:  # noqa: BLE001 - closed, reset, or too slow
                return ws_id

        failed = await asyncio.gather(*(send(i, entry[0]) for i, entry in targets))
        to_remove = [i for i in failed if i]
        if to_remove:
            async with self._ws_lock:
                for ws_id in to_remove:
                    self._ws_subscriptions.pop(ws_id, None)
                    self._ws_client_ids.pop(ws_id, None)
                    self._ws_peers.pop(ws_id, None)
            for ws_id in to_remove:
                ws = dict(targets).get(ws_id, (None,))[0]
                close = getattr(ws, "close", None)
                if close:
                    try:
                        await asyncio.wait_for(close(), 1.0)
                    except Exception:  # noqa: BLE001
                        pass

    async def _send_state(self, state: dict) -> None:
        """Send one full snapshot to every subscriber, dropping sockets that cannot take it."""
        msg = {"event": "state", "state": state}
        async with self._ws_lock:
            targets = list(self._ws_subscriptions.items())

        async def send(ws_id, ws):
            try:
                await asyncio.wait_for(ws.send_json(msg), self.WS_SEND_TIMEOUT)
                return None
            except Exception:  # noqa: BLE001 - closed, reset, or too slow
                return ws_id

        failed = await asyncio.gather(*(send(i, entry[0]) for i, entry in targets))
        to_remove = [i for i in failed if i]
        if to_remove:
            async with self._ws_lock:
                for ws_id in to_remove:
                    self._ws_subscriptions.pop(ws_id, None)
                    self._ws_client_ids.pop(ws_id, None)
                    self._ws_peers.pop(ws_id, None)

    STATE_PUSH_SECONDS = 1.0

    async def _push_state_if_changed(self) -> bool:
        """Build the snapshot once and broadcast it if its fingerprint moved.

        The build itself is the existing cached one, so this adds no subprocess work of
        its own; the only new cost per second is one JSON encode and one SHA-256.
        """
        if not self._ws_subscriptions:
            return False
        try:
            state = await self.state_async()
        except Exception:  # noqa: BLE001 - the next tick tries again
            logging.getLogger(__name__).debug("state push skipped", exc_info=True)
            return False
        digest = self._state_digest(state)
        if digest == self._push_digest:
            return False
        self._push_digest = digest
        await self._send_state(state)
        return True

    async def _push_state_loop(self) -> None:
        """Server-side change detector: at most one snapshot per second, only when needed."""
        while True:
            await asyncio.sleep(self.STATE_PUSH_SECONDS)
            await self._push_state_if_changed()

    # -- lifecycle ---------------------------------------------------------------

    BIND_POLL_SECONDS = 2.0

    def _wants_auto_bind(self) -> bool:
        return (self.host or "").strip().lower() in AUTO_HOSTS

    async def _bind_one(self, host: str) -> None:
        """Open one listening socket; the runner accepts all of them."""
        if host in self._sites or self._runner is None:
            return
        site = aiohttp.web.TCPSite(self._runner, host, self.port)
        await site.start()
        self._sites[host] = site
        if self._site is None:
            self._site = site

    async def refresh_bind_sites(self) -> List[str]:
        """Add a socket for any client link that appeared since the last check.

        Binding only the addresses that exist at start would make the panel
        unreachable for a tablet plugged in afterwards. Sockets are never removed:
        when an interface disappears its address disappears with it, and keeping the
        socket lets the same address work again without a rebind race.
        """
        added: List[str] = []
        if not self._wants_auto_bind() or self._runner is None:
            return added
        for host in bind_hosts(self.host):
            if host in self._sites:
                continue
            try:
                await self._bind_one(host)
            except OSError as exc:
                # The address can vanish between enumeration and bind; the next poll
                # tries again.
                logging.getLogger("sunbeam.remote").debug("bind %s: %s", host, exc)
                continue
            added.append(host)
        if added and self._app is not None:
            # A newly bound client-link address is now a legitimate Host value. Mutate
            # the set the app already holds; assigning to a started app is deprecated.
            self._host_addresses.clear()
            self._host_addresses.update(allowed_host_addresses(self.host))
        return added

    async def _bind_watch_loop(self) -> None:
        while True:
            await asyncio.sleep(self.BIND_POLL_SECONDS)
            try:
                await self.refresh_bind_sites()
            except Exception:  # noqa: BLE001 - a watcher must outlive one bad poll
                pass

    async def start(self) -> None:
        """Start the server."""
        if self._runner is not None:
            return  # Already running

        # Keep a handle on the loop: service events can arrive from a worker thread, and
        # only the loop can schedule work onto itself.
        self._loop = asyncio.get_running_loop()

        # Create app
        # The body limit is high enough for a speed test upload; the middleware below
        # still rejects oversized JSON payloads on every other route.
        self._app = aiohttp.web.Application(
            middlewares=[host_origin_middleware, body_limit_middleware],
            client_max_size=SPEED_MAX_BYTES + 1024,
        )
        # Which IP literals a Host header may name, kept as one mutable set so a link
        # that appears later can extend it without mutating a started application.
        self._host_addresses = set(allowed_host_addresses(self.host))
        self._app[ALLOWED_HOSTS_KEY] = self._host_addresses

        # Routes
        self._app.router.add_post("/api/pair", self._handle_pair)
        self._app.router.add_post("/api/pair/auto", self._handle_auto_pair)
        self._app.router.add_post("/api/pair/code", self._handle_pair_code_post)
        self._app.router.add_get("/api/pair/code", self._handle_pair_code_get)
        self._app.router.add_get("/api/preview", self._handle_preview)
        self._app.router.add_post("/api/preview/allow", self._handle_preview_allow)
        self._app.router.add_get("/api/state", self._handle_state)
        self._app.router.add_get("/api/link", self._handle_link)
        self._app.router.add_post("/api/command", self._handle_command)
        self._app.router.add_get("/api/commands", self._handle_commands)
        self._app.router.add_get("/api/clients", self._handle_clients)
        self._app.router.add_get("/api/ipad/log", self._handle_ipad_log)
        self._app.router.add_post("/api/clients/prune", self._handle_prune_clients)
        self._app.router.add_post("/api/revoke", self._handle_revoke)
        self._app.router.add_get("/api/audit", self._handle_audit)
        self._app.router.add_get("/api/speed/ping", self._handle_speed_ping)
        self._app.router.add_get("/api/speed/down", self._handle_speed_down)
        self._app.router.add_post("/api/speed/up", self._handle_speed_up)
        self._app.router.add_get("/ws", self._handle_ws)
        self._app.router.add_get("/{path:.*}", self._handle_static)

        # Autostart is a one-shot after the server is reachable, so a bad hotspot
        # cannot prevent the page from loading.
        if hasattr(self.service, "apply_autostart"):
            self._app.on_startup.append(
                lambda app: asyncio.get_event_loop().create_task(
                    asyncio.to_thread(self.service.apply_autostart))
            )

        # Start server
        # Send request lines to stderr so they land in the service journal.
        import logging
        import sys

        access = logging.getLogger("sunbeam.access")
        if not access.handlers:
            handler = logging.StreamHandler(sys.stderr)
            handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
            access.addHandler(handler)
            access.setLevel(logging.INFO)
            access.propagate = False

        self._runner = aiohttp.web.AppRunner(self._app)
        await self._runner.setup()

        bind_error: Optional[OSError] = None
        for host in bind_hosts(self.host):
            try:
                await self._bind_one(host)
            except OSError as exc:
                bind_error = exc
                logging.getLogger("sunbeam.remote").warning("bind %s:%s failed: %s",
                                                            host, self.port, exc)
        if not self._sites:
            await self._runner.cleanup()
            self._runner = None
            raise bind_error or OSError(f"could not bind any address on port {self.port}")

        # A tablet plugged in after start gets its address bound without a restart.
        if self._wants_auto_bind() and (self._bind_task is None or self._bind_task.done()):
            self._bind_task = asyncio.create_task(self._bind_watch_loop())

        # One change detector for the whole server, not one per socket.
        if self._push_task is None or self._push_task.done():
            self._push_task = asyncio.create_task(self._push_state_loop())

    async def stop(self) -> None:
        """Stop the server."""
        if self._push_task is not None:
            self._push_task.cancel()
            try:
                await self._push_task
            except asyncio.CancelledError:
                pass
            except Exception:  # noqa: BLE001 - stopping must not raise
                pass
            self._push_task = None
        # Close all websockets
        async with self._ws_lock:
            for ws, _client_name in self._ws_subscriptions.values():
                try:
                    await ws.close()
                except Exception:
                    pass
            self._ws_subscriptions.clear()

        # Unsubscribe from service
        if self._service_unsubscribe:
            self._service_unsubscribe()
            self._service_unsubscribe = None

        # Stop server
        if self._bind_task is not None:
            self._bind_task.cancel()
            try:
                await self._bind_task
            except asyncio.CancelledError:
                pass
            except Exception:  # noqa: BLE001 - stopping must not raise
                pass
            self._bind_task = None
        for site in list(self._sites.values()):
            try:
                await site.stop()
            except Exception:  # noqa: BLE001
                pass
        self._sites.clear()
        self._site = None
        if self._runner:
            await self._runner.cleanup()
            self._runner = None

    def _describe_peer(self, address: Optional[str]) -> str:
        """Name the network a client address belongs to, so the test can say what it measured."""
        if not address:
            return ""
        try:
            rows = self.service.connections()
        except Exception:
            return ""
        # Exact address first: two links can share a /24, and the wrong name is worse than none.
        for row in rows:
            if (row.get("ip") or "") == address:
                return row.get("name") or ""

        prefix = address.rsplit(".", 1)[0] + "."
        for row in rows:
            ip = row.get("ip") or ""
            if ip and ip.rsplit(".", 1)[0] + "." == prefix:
                return row.get("name") or ""
        return ""

    def is_running(self) -> bool:
        """Check if server is running."""
        return self._runner is not None

