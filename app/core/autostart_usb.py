"""Start a session when the tablet's USB network link appears.

An iPad (or Android tablet) shared over USB shows up as a new network interface a second
or two after the cable is plugged in. Polling sysfs or udev for that is either busy-work
or another dependency; the kernel already announces it on the rtnetlink group that
``ip monitor link`` prints. This module parses that stream and emits a single event when
a *USB* interface comes up.

The parser is pure: :func:`parse_line` / :func:`iter_events` take text and return
:class:`LinkEvent` values. :class:`LinkWatcher` owns the subprocess and calls a callback;
it de-duplicates repeated ``UP`` lines, re-arms after ``DOWN``, and refuses to re-fire
for the same interface inside a debounce window.

The callback runs on the reader thread, so it must return quickly (start a worker
thread); it is wrapped so an exception cannot kill the watcher.
"""

from __future__ import annotations

import logging
import re
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Callable, Iterable, Iterator, Optional

log = logging.getLogger(__name__)

LINK_LINE = re.compile(
    r"^(?:(?P<action>Deleted|Added|Changed)\s+)?"
    r"(?P<index>\d+):\s+(?P<name>[^:@\s]+)(?:@[^:\s]+)?:\s+<(?P<flags>[^>]*)>"
)
USB_NAME = re.compile(
    r"^(?:usb\d+|enx[0-9a-f]{12}|enp\d+s\d+(?:f\d+)?u\d+(?:c\d+)?(?:i\d+)?)$",
    re.IGNORECASE,
)
NON_LINK = re.compile(r"^(?:\d+:|link/|\s+link/|\s+altname|\s+inet|\s+inet6|\s+promiscuity|\s+txqlen)")


@dataclass(frozen=True)
class LinkEvent:
    action: str          # added | changed | deleted
    ifname: str
    index: int
    up: bool
    lower_up: bool

    def to_dict(self) -> dict:
        return {
            "action": self.action,
            "ifname": self.ifname,
            "index": self.index,
            "up": self.up,
            "lower_up": self.lower_up,
        }


def parse_line(line: str) -> Optional[LinkEvent]:
    """One ``ip monitor link`` header line -> LinkEvent, else None."""
    text = (line or "").rstrip("\n")
    match = LINK_LINE.match(text)
    if not match:
        return None
    flags = {flag.strip().lower() for flag in match.group("flags").split(",") if flag.strip()}
    action = (match.group("action") or "changed").lower()
    return LinkEvent(
        action=action,
        ifname=match.group("name"),
        index=int(match.group("index")),
        up="up" in flags,
        lower_up="lower_up" in flags,
    )


def iter_events(lines: Iterable[str]) -> Iterator[LinkEvent]:
    """Yield only the link events from a stream that also contains detail lines."""
    for line in lines:
        event = parse_line(line)
        if event is not None:
            yield event


def is_usb_link(ifname: str) -> bool:
    """True for interfaces the kernel names after a USB port, not Wi-Fi/lo/bridges."""
    name = (ifname or "").strip()
    if not name or name in ("lo",) or name.startswith(("wl", "docker", "veth", "br-", "virbr")):
        return False
    return bool(USB_NAME.match(name))


class LinkWatcher:
    """Read ``ip monitor link`` and call ``on_up`` when a USB link comes up."""

    def __init__(self, on_up: Callable[[LinkEvent], None],
                 command: tuple = ("ip", "monitor", "link"),
                 popen: Callable = subprocess.Popen,
                 candidate: Callable[[str], bool] = is_usb_link,
                 debounce_s: float = 2.0,
                 ready: Optional[Callable[[], bool]] = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.on_up = on_up
        self.command = tuple(command)
        self._popen = popen
        self.candidate = candidate
        self.debounce_s = max(0.0, float(debounce_s))
        self.ready = ready
        self._clock = clock
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._process = None
        self._last_fire: dict = {}
        self._is_up: set = set()

    # ---- pure-ish decision ---------------------------------------------------
    def handle(self, event: LinkEvent) -> bool:
        """Update state; return True when the callback should fire for this event."""
        if event.action == "deleted" or not event.up or not event.lower_up:
            self._is_up.discard(event.ifname)
            return False
        if not self.candidate(event.ifname):
            return False
        if event.ifname in self._is_up:
            return False
        now = self._clock()
        last = self._last_fire.get(event.ifname)
        if last is not None and now - last < self.debounce_s:
            return False
        if self.ready is not None:
            try:
                if not self.ready():
                    return False
            except Exception:
                log.exception("link readiness check failed")
                return False
        self._is_up.add(event.ifname)
        self._last_fire[event.ifname] = now
        return True

    def feed(self, event: LinkEvent) -> bool:
        if not self.handle(event):
            return False
        try:
            self.on_up(event)
        except Exception:
            log.exception("link callback failed")
        return True

    # ---- process -------------------------------------------------------------
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="usb-link-watch", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        process = self._process
        if process is not None:
            try:
                process.terminate()
            except OSError:
                pass
        if self._thread:
            self._thread.join(timeout=3)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                process = self._popen(list(self.command), stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL, text=True, bufsize=1)
            except (OSError, ValueError):
                log.exception("cannot start %s", " ".join(self.command))
                return
            self._process = process
            try:
                assert process.stdout is not None
                for line in process.stdout:
                    if self._stop.is_set():
                        break
                    event = parse_line(line)
                    if event is not None:
                        self.feed(event)
            except Exception:
                if not self._stop.is_set():
                    log.exception("link monitor stream failed")
            finally:
                try:
                    process.terminate()
                except OSError:
                    pass
                self._process = None
            if self._stop.is_set():
                return
            # `ip monitor` only exits on error; back off instead of spinning.
            self._stop.wait(2.0)
