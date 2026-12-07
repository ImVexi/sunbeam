"""Virtual-monitor control for the KWin/krfb path.

The monitor's size is fixed at creation, so every resolution change recreates it:
stop the service, drop KWin's saved entry for the dead virtual output, restart at the
new size, re-apply layout. `scripts/vdisplay` does that in shell; this module is the
single entry point the app and CLI use, so nothing hardcodes a resolution.

Refresh rate: KWin virtual outputs come up at 60 Hz regardless of what is requested.
The value is accepted, passed through, and reported back as unchanged - never silently
pretended to be honoured.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from typing import Mapping

PRESETS = {
    "ipad": (2360, 1640),
    "1080p": (1920, 1080),
    "1440p": (2560, 1440),
    "4k": (3840, 2160),
}

SUPPORTED_REFRESH_HZ = (60,)

# Display names for the presets. Purely cosmetic; the geometry comes from PRESETS.
PRESET_LABELS = {
    "ipad": "iPad Air",
    "1080p": "1080p",
    "1440p": "1440p",
    "4k": "4K",
}


class VDisplayError(RuntimeError):
    pass


@dataclass(frozen=True)
class VirtualDisplayRequest:
    width: int
    height: int
    refresh_hz: int = 60
    scale: float = 1.0

    def __post_init__(self) -> None:
        if self.width <= 0 or self.height <= 0:
            raise VDisplayError("width and height must be positive")
        if self.scale <= 0:
            raise VDisplayError("scale must be positive")

    @property
    def size(self) -> str:
        return f"{self.width}x{self.height}"

    @property
    def refresh_is_native(self) -> bool:
        return self.refresh_hz in SUPPORTED_REFRESH_HZ

    @classmethod
    def from_preset(cls, name: str, **kw) -> "VirtualDisplayRequest":
        try:
            w, h = PRESETS[name.lower()]
        except KeyError:
            raise VDisplayError(f"unknown preset: {name}") from None
        return cls(w, h, **kw)

    @classmethod
    def parse(cls, spec: str, scale: float = 1.0) -> "VirtualDisplayRequest":
        """Parse 'WxH' or 'WxH@fps'."""
        text = spec.strip().lower()
        refresh = 60
        if "@" in text:
            text, _, fps = text.partition("@")
            try:
                refresh = int(float(fps))
            except ValueError:
                raise VDisplayError(f"bad refresh rate: {fps}") from None
        try:
            w, h = text.split("x")
            return cls(int(w), int(h), refresh, scale)
        except ValueError:
            raise VDisplayError(f"bad size: {spec}") from None

    @classmethod
    def from_client_env(cls, env: Mapping[str, str] | None = None) -> "VirtualDisplayRequest | None":
        """Sunshine exports SUNSHINE_CLIENT_WIDTH/HEIGHT/FPS to prep commands."""
        source: Mapping[str, str] = env if env is not None else os.environ
        try:
            w = int(source["SUNSHINE_CLIENT_WIDTH"])
            h = int(source["SUNSHINE_CLIENT_HEIGHT"])
        except (KeyError, ValueError):
            return None
        fps = source.get("SUNSHINE_CLIENT_FPS")
        refresh = 60
        if fps:
            try:
                refresh = int(float(fps))
            except ValueError:
                refresh = 60
        return cls(w, h, refresh)


class VDisplay:
    """Thin, testable wrapper around scripts/vdisplay."""

    def __init__(self, script: str | None = None, runner=subprocess.run, conf_path: str | None = None):
        self._script = script or os.environ.get("VDISPLAY_SCRIPT") or shutil.which("vdisplay")
        self._run = runner
        self._conf = conf_path or os.path.join(
            os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
            "sunshine",
            "vdisplay.conf",
        )

    # ---- configuration -----------------------------------------------------

    def read_conf(self) -> dict:
        """The persisted geometry, as written by the vdisplay script."""
        values: dict = {}
        try:
            with open(self._conf, "r", encoding="utf-8") as handle:
                for line in handle:
                    key, _, value = line.strip().partition("=")
                    if key:
                        values[key] = value
        except OSError:
            return {}
        return values

    def saved_mode(self) -> str:
        """The saved layout choice: 'extended', 'only' or 'mirror'. vdisplay.conf is the
        only place it lives; the script defaults to extended when the key is absent."""
        mode = self.read_conf().get("mode", "").strip()
        return mode if mode in ("extended", "only", "mirror") else "extended"

    def current_size(self) -> str:
        """'WxH' as configured, or empty when nothing has been chosen yet."""
        conf = self.read_conf()
        width, height = conf.get("width"), conf.get("height")
        if width and height:
            return f"{width}x{height}"
        return ""

    def catalogue(self) -> list:
        """Presets the UI may offer, plus the client-driven option.

        The list is built from PRESETS so a new size is added in one place. Nothing
        here assumes a particular tablet's resolution.
        """
        entries = [
            {"name": "client", "label": "Match this device", "size": ""},
        ]
        for name, (width, height) in PRESETS.items():
            label = PRESET_LABELS.get(name, name)
            entries.append({"name": name, "label": f"{label} - {width}x{height}", "size": f"{width}x{height}"})
        return entries

    def set_manual(self, manual: bool) -> None:
        """Pin the saved size (True) or follow the connecting client (False).

        The vdisplay script reads `manual` from this same file, so writing it here keeps
        one source of truth instead of a second preference store.
        """
        conf = self.read_conf()
        conf["manual"] = "1" if manual else "0"
        order = ["width", "height", "scale", "mode", "manual", "virtual_x", "virtual_y"]
        lines = [f"{k}={conf[k]}" for k in order if k in conf]
        lines += [f"{k}={v}" for k, v in conf.items() if k not in order]
        os.makedirs(os.path.dirname(self._conf), exist_ok=True)
        with open(self._conf, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")

    def _call(self, *args: str, timeout: int = 120) -> str:
        if not self._script:
            raise VDisplayError("vdisplay not found")
        proc = self._run([self._script, *args], capture_output=True, text=True, timeout=timeout)
        if getattr(proc, "returncode", 1) != 0:
            raise VDisplayError((proc.stderr or proc.stdout or "vdisplay failed").strip())
        return proc.stdout.strip()

    def apply(self, request: VirtualDisplayRequest) -> str:
        args = ["res", request.size]
        if request.scale != 1.0:
            args += ["--scale", str(request.scale)]
        return self._call(*args)

    def preset(self, name: str) -> str:
        return self._call("preset", name)

    def match_client(self, env: Mapping[str, str] | None = None) -> str:
        request = VirtualDisplayRequest.from_client_env(env)
        if request is None:
            raise VDisplayError("client size not available in environment")
        return self.apply(request)

    def mode(self, name: str) -> str:
        if name not in ("extended", "only", "mirror", "idle"):
            raise VDisplayError(f"unknown mode: {name}")
        return self._call("mode", name)

    def status(self) -> str:
        return self._call("status", timeout=30)

    def live(self) -> str:
        """Name of the registered virtual output, or '' when there is none."""
        return self._call("live", timeout=30)

    def reconcile(self) -> bool:
        """Let the shell guard decide whether an output is an orphan.

        Returns True when an output that was live before the call is gone afterwards.
        The script owns the grace window, the flock and the socket rules; duplicating
        that logic in the app gave two watchdogs with different ideas about idle, and
        the app's copy is what tore down live sessions.
        """
        before = self.live()
        self._call("reconcile", timeout=60)
        return bool(before) and not self.live()

    def stop(self, force: bool = False) -> str:
        """Remove the virtual output and put the physical displays back.

        Sunshine runs this as its undo command. It also has to run when Sunshine never
        gets the chance: a crash or a kill leaves the output registered at the same
        origin as the panel, which mirrors the desktop and leaves a phantom screen
        behind. Removing it is what the leftover is waiting for.
        """
        if not force:
            return self._call("stop", timeout=90)
        # A person pressed a button: the streaming refusal is for timers that guess, not
        # for the hand that owns the machine.
        import os as _os
        previous = _os.environ.get("VD_FORCE_TEARDOWN")
        _os.environ["VD_FORCE_TEARDOWN"] = "1"
        try:
            return self._call("stop", timeout=90)
        finally:
            if previous is None:
                _os.environ.pop("VD_FORCE_TEARDOWN", None)
            else:
                _os.environ["VD_FORCE_TEARDOWN"] = previous
