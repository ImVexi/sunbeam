"""Single-instance ownership of the background service loops.

Desktop launches, the systemd user unit and the web panel can all end up running
``app.main``. Each one used to start the pairing, touch-profile, virtual-display and
link-watch loops, so three processes raced to restart Sunshine and rewrite state.

Exactly one process holds an exclusive ``flock`` on a lock file under
``$XDG_RUNTIME_DIR`` and runs the loops; every other instance is a client of the
UI/web surface only. The kernel drops the lock when the owner dies, so a crash never
leaves a stale owner.
"""
from __future__ import annotations

import fcntl
import os
import tempfile
from typing import Optional

_held: Optional[int] = None
_held_path: Optional[str] = None


def lock_path() -> str:
    override = os.environ.get("SUNBEAM_SERVICE_LOCK")
    if override:
        return override
    base = os.environ.get("XDG_RUNTIME_DIR") or os.path.join(
        tempfile.gettempdir(), f"sunbeam-{os.getuid()}")
    return os.path.join(base, "sunbeam-service.lock")


def acquire() -> bool:
    """Try to become the service owner. Idempotent within a process."""
    global _held, _held_path
    path = lock_path()
    if _held is not None and _held_path == path:
        return True
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError:
        # Cannot even create the lock: fail open, a missing loop is worse than a duplicate.
        return True
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return False
    if _held is not None:
        release()
    os.ftruncate(fd, 0)
    os.write(fd, str(os.getpid()).encode())
    _held, _held_path = fd, path
    return True


def release() -> None:
    global _held, _held_path
    if _held is not None:
        try:
            os.close(_held)  # closing drops the flock
        except OSError:
            pass
    _held = _held_path = None
