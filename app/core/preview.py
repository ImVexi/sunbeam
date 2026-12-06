"""Opt-in, private screen previews for the web panel.

A preview is a small, low-rate JPEG of one virtual output, shown only on the
dashboard and only when the host has turned the feature on. Everything here is
deliberately conservative:

* **Off by default.** ``previews_enabled`` in ``remote.json`` must be true.
* **Never public.** The HTTP route accepts a request only from the loopback peer
  or from a link the host physically owns (USB cable, direct cable, our own
  access point); a paired client on ordinary Wi-Fi is refused.
* **Low rate and small.** One capture per output per second at most, 320 px wide,
  JPEG. No continuous capture loop: the broker grabs only while requests are
  arriving, so closing the dashboard stops the capture by itself.
* **Behind an interface.** ``Capture`` is a protocol. ``SpectacleCapture`` is the
  real KDE/Wayland implementation; ``FakeCapture`` is used by tests. The capture
  path has not been exercised on a live KDE session from this machine — see
  ``docs/research/preview-design.md``.

The encoder uses Qt (already a dependency of the desktop application) so no new
package is needed for JPEG resizing.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, Optional, Protocol

LOGGER = logging.getLogger(__name__)

MAX_WIDTH = 320
MAX_FPS = 1
MIN_INTERVAL_SECONDS = 1.0 / MAX_FPS
# A viewer that stops requesting for this long no longer counts as watching, so the
# "Preview on" indicator and the snapshot field reflect reality within a few seconds.
WATCHER_TTL_SECONDS = 3.0

_OUTPUT_NAME = re.compile(r"^[A-Za-z0-9._:@+-]{0,64}$")


class PreviewUnavailable(RuntimeError):
    """The preview cannot be produced right now; the message is user-facing."""


class Capture(Protocol):
    """One prompt-free grab of an output, returning image bytes (PNG)."""

    name: str

    def grab(self, output: str) -> bytes: ...


class SpectacleCapture:
    """Capture with ``spectacle`` in background mode.

    ``spectacle -b -n -f -o <file>`` captures without a window, a notification or
    a prompt, which is the requirement for an unattended preview. KDE's CLI takes
    no output name, so a multi-output host would need the KWin D-Bus API (see the
    design note). The output name is still validated and recorded so the caller
    can tell which screen the preview claims to show.
    """

    name = "spectacle"

    def __init__(self, binary: str = "spectacle",
                 runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
                 timeout: float = 4.0):
        self.binary = binary
        self.runner = runner
        self.timeout = timeout

    def grab(self, output: str = "") -> bytes:
        if output and not _OUTPUT_NAME.match(output):
            raise PreviewUnavailable("the output name has characters a display cannot have")
        handle, path = tempfile.mkstemp(prefix="sunbeam-preview-", suffix=".png")
        os.close(handle)
        try:
            try:
                result = self.runner(
                    [self.binary, "-b", "-n", "-f", "-o", path],
                    capture_output=True, timeout=self.timeout,
                )
            except FileNotFoundError:
                raise PreviewUnavailable(
                    "spectacle is not installed, so the screen cannot be captured") from None
            except subprocess.TimeoutExpired:
                raise PreviewUnavailable(
                    "the screen capture did not finish within "
                    f"{self.timeout:.0f} s") from None
            if getattr(result, "returncode", 1) != 0:
                detail = (getattr(result, "stderr", b"") or b"").decode("utf-8", "replace")
                raise PreviewUnavailable(
                    "spectacle refused the capture" + (f": {detail.strip()[:160]}" if detail else ""))
            try:
                with open(path, "rb") as fh:
                    data = fh.read()
            except OSError as error:
                raise PreviewUnavailable(f"the capture produced no image: {error}") from None
            if not data:
                raise PreviewUnavailable("the capture produced an empty image")
            return data
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass


class FakeCapture:
    """Deterministic bytes for tests; never touches a display."""

    name = "fake"

    def __init__(self, payload: bytes = b"\xff\xd8fake-jpeg\xff\xd9"):
        self.payload = payload
        self.calls: list[str] = []

    def grab(self, output: str = "") -> bytes:
        self.calls.append(output)
        return self.payload


def _identity(data: bytes) -> bytes:
    return data


def make_thumbnail(raw: bytes) -> bytes:
    """Downscale to at most ``MAX_WIDTH`` and encode JPEG.

    Qt is imported lazily: the browser tests and the pure unit tests must not need
    a display stack, and a headless developer machine may have no PySide6 at all.
    """
    try:
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        from PySide6.QtGui import QImage
    except ImportError:  # pragma: no cover - depends on the machine
        raise PreviewUnavailable("this build has no image support (PySide6 is missing)") from None

    image = QImage()
    if not image.loadFromData(QByteArray(raw)):
        raise PreviewUnavailable("the capture was not an image the host can read")
    if image.width() > MAX_WIDTH:
        image = image.scaledToWidth(MAX_WIDTH)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "JPEG", 70):
        raise PreviewUnavailable("the preview could not be encoded as JPEG")
    return bytes(buffer.data())


@dataclass
class _Frame:
    data: bytes
    at: float


@dataclass
class PreviewBroker:
    """Rate-limits captures and remembers who is watching.

    There is no background task: a frame exists only because a dashboard asked for
    one. That is what makes "stops when nobody watches" true rather than a promise.
    """

    capture: Capture
    encode: Callable[[bytes], bytes] = _identity
    clock: Callable[[], float] = time.monotonic
    max_width: int = MAX_WIDTH
    _frames: Dict[str, _Frame] = field(default_factory=dict)
    _viewers: Dict[str, float] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _captures: int = 0

    # -- viewers ---------------------------------------------------------------
    def watch(self, viewer: str) -> None:
        if not viewer:
            return
        with self._lock:
            self._viewers[viewer] = self.clock()

    def prune(self) -> None:
        now = self.clock()
        with self._lock:
            for viewer, seen in list(self._viewers.items()):
                if now - seen > WATCHER_TTL_SECONDS:
                    self._viewers.pop(viewer, None)

    def watching(self) -> int:
        self.prune()
        with self._lock:
            return len(self._viewers)

    # -- frames ----------------------------------------------------------------
    def frame(self, viewer: str, output: str = "") -> bytes:
        """Return a JPEG no more than once per second per output."""
        self.watch(viewer)
        key = output or ""
        with self._lock:
            cached = self._frames.get(key)
            now = self.clock()
            if cached and now - cached.at < MIN_INTERVAL_SECONDS:
                return cached.data
        # Capture outside the lock: a slow spectacle run must not block the status
        # endpoint or another output. The trade-off is a possible double capture on
        # a burst; the rate limit below still keeps the steady state at 1 fps.
        try:
            raw = self.capture.grab(key)
            jpeg = self.encode(raw)
        except PreviewUnavailable:
            raise
        except Exception as error:  # noqa: BLE001 - a capture failure is a UI message
            LOGGER.debug("preview capture failed", exc_info=True)
            raise PreviewUnavailable(f"the screen could not be captured: {error}") from None
        if not jpeg:
            raise PreviewUnavailable("the capture produced an empty preview")
        with self._lock:
            self._frames[key] = _Frame(jpeg, self.clock())
            self._captures += 1
        return jpeg

    def status(self) -> dict:
        return {
            "enabled": False,          # the server owns the switch
            "watching": self.watching(),
            "max_fps": MAX_FPS,
            "max_width": self.max_width,
        }


def build_broker(capture: Optional[Capture] = None,
                 encode: Optional[Callable[[bytes], bytes]] = None) -> PreviewBroker:
    """Default wiring: spectacle + Qt thumbnail, or a caller-supplied pair."""
    return PreviewBroker(capture=capture or SpectacleCapture(),
                         encode=encode or make_thumbnail)
