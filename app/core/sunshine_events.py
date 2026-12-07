"""Client for the Sunshine fork's local event socket (``sunbeam_events_socket``).

The fork serves newline-delimited JSON on a unix socket::

    {"v":1,"ts":<ms>,"type":"session.launch|session.start|session.stop|client.paired|client.unpaired",...}

When that socket exists and answers, session state comes from these events instead of
``ss``/``pw-dump`` inference. Stock Sunshine has no such socket (it only prints an
"Unrecognized configurable option" warning for the key), so the client is optional:
mode ``auto`` connects only when the socket file exists, ``off`` never connects.
Sunbeam does not write the key into ``sunshine.conf``; the operator enables it.

The reader is a daemon thread (the rest of the service runs thread loops, not asyncio).
"""

from __future__ import annotations

import json
import logging
import os
import socket
import stat
import threading
import time
from typing import Callable, Dict, List, Optional

log = logging.getLogger(__name__)

SCHEMA_VERSION = 1
KNOWN_TYPES = frozenset({
    "session.launch", "session.start", "session.stop", "client.paired", "client.unpaired",
})
MAX_LINE = 64 * 1024
BACKOFF_START = 0.5
BACKOFF_MAX = 15.0


def default_socket_path() -> str:
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return os.path.join(runtime, "sunbeam-events.sock")


def parse_line(raw: bytes | str) -> Optional[dict]:
    """Return a validated event dict, or None for anything malformed/unsupported."""
    try:
        text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
        event = json.loads(text)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(event, dict) or event.get("v") != SCHEMA_VERSION:
        return None
    if isinstance(event.get("v"), bool) or event.get("type") not in KNOWN_TYPES:
        return None
    ts = event.get("ts")
    if isinstance(ts, bool) or not isinstance(ts, (int, float)):
        return None
    return event


class SunshineEvents:
    """Reconnecting reader that folds events into current-session state."""

    def __init__(self, path: str = "", mode: str = "auto") -> None:
        self.path = path or default_socket_path()
        self.mode = mode if mode in ("auto", "off") else "auto"
        self._lock = threading.Lock()
        self._connected = False
        self._last_event_at: float = 0.0
        self._session: Optional[dict] = None
        self._pending_launch: Optional[dict] = None
        self._callbacks: List[Callable[[dict], None]] = []
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._sock: Optional[socket.socket] = None
        self.backoff_start = BACKOFF_START
        self.backoff_max = BACKOFF_MAX

    # ---- public API -------------------------------------------------------------
    def add_callback(self, callback: Callable[[dict], None]) -> None:
        self._callbacks.append(callback)

    @property
    def connected(self) -> bool:
        with self._lock:
            return self._connected

    @property
    def last_event_at(self) -> float:
        with self._lock:
            return self._last_event_at

    def session(self) -> Optional[dict]:
        """Current session (client, width, height, fps, codec, started_at) or None."""
        with self._lock:
            return dict(self._session) if self._session else None

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "connected": self._connected,
                "last_event_at": self._last_event_at,
                "active": self._session is not None,
                "session": dict(self._session) if self._session else None,
            }

    def start(self) -> None:
        if self.mode == "off" or (self._thread and self._thread.is_alive()):
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="sunshine-events", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        sock = self._sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        if self._thread:
            self._thread.join(timeout=3)

    # ---- reader -----------------------------------------------------------------
    def _socket_exists(self) -> bool:
        try:
            return stat.S_ISSOCK(os.stat(self.path).st_mode)
        except OSError:
            return False

    def _run(self) -> None:
        delay = self.backoff_start
        while not self._stop.is_set():
            got_data = False
            if self._socket_exists():
                try:
                    got_data = self._read_once()
                except OSError:
                    pass
                except Exception:
                    log.exception("sunshine events reader failed")
            self._set_connected(False)
            delay = self.backoff_start if got_data else min(delay * 2, self.backoff_max)
            self._stop.wait(delay)

    def _read_once(self) -> bool:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(1.0)
        self._sock = sock
        got = False
        try:
            sock.connect(self.path)
            self._set_connected(True)
            buf = b""
            while not self._stop.is_set():
                try:
                    chunk = sock.recv(4096)
                except socket.timeout:
                    continue
                if not chunk:
                    return got
                got = True
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    self.feed(line)
                if len(buf) > MAX_LINE:
                    buf = b""  # runaway line without newline: drop it
            return got
        finally:
            self._sock = None
            try:
                sock.close()
            except OSError:
                pass

    def _set_connected(self, value: bool) -> None:
        with self._lock:
            changed = self._connected != value
            self._connected = value
            if not value:
                # State from a dead stream is not evidence of anything.
                self._session = None
                self._pending_launch = None
        if changed:
            self._notify({"type": "connection", "connected": value})

    def feed(self, line: bytes | str) -> Optional[dict]:
        """Apply one raw line; returns the event if it was accepted."""
        event = parse_line(line)
        if event is None:
            return None
        with self._lock:
            self._last_event_at = time.time()
            self._apply(event)
        self._notify(event)
        return event

    def _apply(self, event: dict) -> None:
        kind = event["type"]
        ts = event["ts"] / 1000.0
        if kind == "session.launch":
            self._pending_launch = {
                "client": str(event.get("client_name") or ""),
                "unique_id": str(event.get("unique_id") or ""),
                "width": event.get("width"),
                "height": event.get("height"),
                "fps": event.get("fps"),
                "codec": event.get("codec"),
            }
        elif kind == "session.start":
            session: Dict[str, object] = dict(self._pending_launch or {
                "client": "", "unique_id": "", "width": None, "height": None,
                "fps": None, "codec": None,
            })
            session["session_id"] = event.get("session_id")
            session["started_at"] = ts
            # Older fork builds do not send it; an empty address means "link unknown".
            session["address"] = str(event.get("address") or "")
            self._session = session
            self._pending_launch = None
        elif kind == "session.stop":
            # active_sessions counts what is left; another may still be running.
            remaining = event.get("active_sessions")
            if not (isinstance(remaining, int) and remaining > 0):
                self._session = None
            self._pending_launch = None

    def _notify(self, event: dict) -> None:
        for callback in list(self._callbacks):
            try:
                callback(event)
            except Exception:
                log.exception("sunshine events callback failed")
