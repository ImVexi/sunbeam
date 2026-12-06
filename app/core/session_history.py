"""Local, append-only session history (JSONL) built from fork events.

Sunbeam already receives ``session.launch`` / ``session.start`` / ``session.stop`` from
the Sunshine fork's event socket (``app.core.sunshine_events``). This module folds those
events into one record per session and appends it to a local file, so "was it bad last
night too?" can be answered without a cloud service or a log scrape.

The file is newline-delimited JSON, one object per completed session, mode 0600. It is
rotated once to ``sessions.jsonl.1`` when the active file would exceed ``max_bytes``, so
disk use is bounded at roughly twice the cap. Malformed lines are skipped on read; a
crash mid-write loses at most the last line.

Nothing here touches clocks, paths or Sunshine unless asked: the tracker is a pure
state machine over events, and the store takes an injectable path.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from typing import Iterable, List, Optional

SCHEMA_VERSION = 1
DEFAULT_MAX_BYTES = 256 * 1024


def default_path() -> str:
    return os.path.expanduser("~/.config/sunbeam/sessions.jsonl")


def _now_ms() -> int:
    return int(time.time() * 1000)


def _event_ms(event: dict, fallback: Optional[int] = None) -> int:
    """Fork events carry epoch milliseconds; tolerate seconds and junk."""
    value = event.get("ts")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return fallback if fallback is not None else _now_ms()
    number = int(value)
    if number < 10_000_000_000:  # seconds, not milliseconds
        number *= 1000
    return number


def _iso(ms: Optional[int]) -> str:
    if not ms:
        return ""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ms / 1000))


def _int(value, default: Optional[int] = None) -> Optional[int]:
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return default
    return number if number > 0 else default


class SessionTracker:
    """Fold launch/start/stop events into at most one open session.

    ``feed`` returns a finished record when a session closes, otherwise ``None``. A new
    launch while one is open closes the old record as ``replaced`` rather than losing it.
    """

    def __init__(self) -> None:
        self._open: Optional[dict] = None

    @property
    def open_session(self) -> Optional[dict]:
        return dict(self._open) if self._open else None

    def feed(self, event: dict) -> Optional[dict]:
        if not isinstance(event, dict):
            return None
        kind = event.get("type")
        if kind == "session.launch":
            finished = None
            if self._open is not None:
                finished = self._close(_event_ms(event), "replaced")
            self._open = {
                "client": str(event.get("client_name") or event.get("client") or ""),
                "unique_id": str(event.get("unique_id") or ""),
                "width": _int(event.get("width")),
                "height": _int(event.get("height")),
                "fps": _int(event.get("fps")),
                "codec": str(event.get("codec") or ""),
                "requested_at": _event_ms(event),
                "started_at": None,
            }
            return finished
        if kind == "session.start":
            if self._open is None:
                self._open = {
                    "client": str(event.get("client_name") or event.get("client") or ""),
                    "unique_id": str(event.get("unique_id") or ""),
                    "width": _int(event.get("width")),
                    "height": _int(event.get("height")),
                    "fps": _int(event.get("fps")),
                    "codec": str(event.get("codec") or ""),
                    "requested_at": None,
                    "started_at": None,
                }
            self._open["started_at"] = _event_ms(event)
            if event.get("codec") and not self._open.get("codec"):
                self._open["codec"] = str(event["codec"])
            return None
        if kind == "session.stop":
            return self._close(_event_ms(event), str(event.get("reason") or "closed"))
        return None

    def _close(self, ended_at: int, outcome: str) -> Optional[dict]:
        session = self._open
        self._open = None
        if session is None:
            return None
        started = session.get("started_at") or session.get("requested_at") or ended_at
        duration = max(0, int(round((ended_at - started) / 1000)))
        record = dict(session)
        record.update({
            "v": SCHEMA_VERSION,
            "ended_at": ended_at,
            "ended_iso": _iso(ended_at),
            "duration_s": duration,
            "outcome": outcome,
        })
        return record


def parse_line(raw: str) -> Optional[dict]:
    """A stored record, or None for anything that is not one of ours."""
    try:
        record = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(record, dict) or record.get("v") != SCHEMA_VERSION:
        return None
    if not isinstance(record.get("ended_at"), int) or isinstance(record.get("ended_at"), bool):
        return None
    return record


class SessionHistory:
    """Append-only JSONL store with one-generation rotation."""

    def __init__(self, path: str = "", max_bytes: int = DEFAULT_MAX_BYTES) -> None:
        self.path = path or default_path()
        self.max_bytes = max(1024, int(max_bytes))
        self._lock = threading.Lock()

    @property
    def rotated_path(self) -> str:
        return self.path + ".1"

    def _size(self) -> int:
        try:
            return os.path.getsize(self.path)
        except OSError:
            return 0

    def append(self, record: dict) -> bool:
        """Write one record. Returns False when the record cannot fit the cap."""
        if not isinstance(record, dict):
            raise TypeError("record must be a dict")
        line = json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n"
        payload = line.encode("utf-8")
        if len(payload) > self.max_bytes:
            return False
        with self._lock:
            directory = os.path.dirname(self.path) or "."
            os.makedirs(directory, exist_ok=True)
            if self._size() + len(payload) > self.max_bytes:
                os.replace(self.path, self.rotated_path)
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            try:
                os.write(fd, payload)
                os.fsync(fd)
            finally:
                os.close(fd)
        return True

    def load(self, limit: int = 200) -> List[dict]:
        """Oldest first, newest last. Includes the rotated generation."""
        records: List[dict] = []
        for path in (self.rotated_path, self.path):
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as handle:
                    for line in handle:
                        record = parse_line(line)
                        if record is not None:
                            records.append(record)
            except OSError:
                continue
        records.sort(key=lambda item: (item.get("ended_at") or 0, item.get("started_at") or 0))
        if limit and limit > 0:
            records = records[-int(limit):]
        return records

    def summary(self, limit: int = 200) -> dict:
        records = self.load(limit=limit)
        if not records:
            return {"sessions": 0, "seconds": 0, "last_ended": "", "clients": []}
        clients = {}
        for record in records:
            name = record.get("client") or record.get("unique_id") or "unknown"
            clients[name] = clients.get(name, 0) + 1
        total = sum(int(record.get("duration_s") or 0) for record in records)
        return {
            "sessions": len(records),
            "seconds": total,
            "last_ended": records[-1].get("ended_iso", ""),
            "clients": sorted(clients.items(), key=lambda item: (-item[1], item[0]))[:5],
        }

    def clear(self) -> None:
        with self._lock:
            for path in (self.path, self.rotated_path):
                try:
                    os.unlink(path)
                except OSError:
                    pass

    def export(self, destination: str, limit: int = 200) -> int:
        """Copy the newest records to another JSONL file, atomically. Returns a count."""
        records = self.load(limit=limit)
        directory = os.path.dirname(destination) or "."
        os.makedirs(directory, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".sessions-export.", dir=directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                for record in records:
                    handle.write(json.dumps(record, sort_keys=True) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, destination)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return len(records)


def records_from_events(events: Iterable[dict]) -> List[dict]:
    """Convenience for tests/imports: fold a finite event stream into closed records."""
    tracker = SessionTracker()
    finished: List[dict] = []
    for event in events:
        record = tracker.feed(event)
        if record is not None:
            finished.append(record)
    return finished
