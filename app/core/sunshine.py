"""Sunshine streaming server management and configuration."""

import configparser
import os
import re
import subprocess
from dataclasses import dataclass
from typing import Optional, Tuple, List, Callable


@dataclass
class SunshineConfig:
    """Sunshine server configuration."""
    bitrate: Optional[int] = None      # kbps
    resolution: Optional[str] = None   # e.g., '1920x1080'
    fps: Optional[int] = None
    encoder: Optional[str] = None      # 'h264', 'hevc', etc.
    capture: Optional[str] = None      # Capture method
    native_pen_touch: Optional[bool] = None
    gamepad: Optional[bool] = None
    qp: Optional[int] = None           # Quantization parameter
    port: Optional[int] = None
    upnp_enabled: bool = False


# Ports a Moonlight client keeps open for the life of a session. A connected client has
# one established socket to one of these; an idle server has none. `running` cannot answer
# the question — the daemon is running whenever the machine is.
STREAM_PORTS = (47984, 47989, 48010)

# Encoder names Sunshine logs across vendors: VAAPI, NVENC, AMD (AMF/VCE), QSV and
# the software fallbacks. The log line is "Found encoder hevc_nvenc" and friends.
ENCODER_RE = re.compile(
    r"\b((?:h264|hevc|h265|av1)_(?:vaapi|nvenc|amdvce|amf|qsv|software)"
    r"|lib(?:x264|x265|svtav1|aom-av1))\b",
    re.IGNORECASE,
)


def active_stream_peer() -> Optional[str]:
    """Peer address of a client mid-session, '' when nobody is connected.

    Returns None when the question cannot be answered at all (no `ss`, no permission), so
    callers that destroy things can tell "idle" from "unknown".
    """
    try:
        result = subprocess.run(
            ["ss", "-Htn", "state", "established"],
            capture_output=True, text=True, timeout=5,
        )
    except (FileNotFoundError, subprocess.SubprocessError, OSError):
        return None
    if result.returncode != 0:
        return None
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) < 4:
            continue
        local = fields[2]
        _, _, port = local.rpartition(":")
        if not port.isdigit() or int(port) not in STREAM_PORTS:
            continue
        peer = fields[3].rpartition(":")[0].strip("[]")
        if peer.startswith("127.") or peer in ("::1", "localhost"):
            continue
        return peer
    return ""


@dataclass
class SunshineStatus:
    """Current Sunshine server status."""
    running: bool
    pin: Optional[str] = None
    clients_connected: int = 0
    config: Optional[SunshineConfig] = None
    stream_resolution: Optional[str] = None
    encoder: Optional[str] = None


@dataclass
class SunshineLogEntry:
    """Entry from sunshine.log."""
    encoder: Optional[str] = None
    stream_resolution: Optional[str] = None
    client_connected: bool = False
    client_disconnected: bool = False


class SunshineManager:
    """Manage Sunshine streaming server."""
    
    def __init__(self, 
                 systemctl_bin: str = "systemctl",
                 config_path: str = "~/.config/sunshine/config.conf",
                 log_path: str = "~/.config/sunshine/sunshine.log",
                 command_runner: Optional[Callable] = None):
        """
        Initialize Sunshine manager.
        
        Args:
            systemctl_bin: Path to systemctl executable
            config_path: Path to Sunshine config file
            log_path: Path to Sunshine log file
            command_runner: Callable(argv: List[str]) -> CompletedProcess, or None for subprocess.run
        """
        self.systemctl_bin = systemctl_bin
        self.config_path = os.path.expanduser(config_path)
        self.log_path = os.path.expanduser(log_path)
        self.command_runner = command_runner or subprocess.run
    
    def build_start_argv(self) -> List[str]:
        """Build argv for systemctl --user start sunshine."""
        return [self.systemctl_bin, "--user", "start", "sunshine"]

    def build_reset_failed_argv(self) -> List[str]:
        """Clearing a crash is part of starting again."""
        return [self.systemctl_bin, "--user", "reset-failed", "sunshine"]
    
    def build_stop_argv(self) -> List[str]:
        """Build argv for systemctl --user stop sunshine."""
        return [self.systemctl_bin, "--user", "stop", "sunshine"]
    
    def build_restart_argv(self) -> List[str]:
        """Build argv for systemctl --user restart sunshine."""
        return [self.systemctl_bin, "--user", "restart", "sunshine"]
    
    def build_status_argv(self) -> List[str]:
        """Build argv for systemctl --user is-active sunshine."""
        return [self.systemctl_bin, "--user", "is-active", "sunshine"]
    
    def start(self) -> bool:
        """
        Start Sunshine server via systemctl --user.
        
        Returns:
            True on success
        """
        try:
            # A crashed Sunshine leaves the unit in `failed`, which silently refuses a
            # plain start and makes the button look dead.
            self.command_runner(self.build_reset_failed_argv(), capture_output=True, timeout=10)
            result = self.command_runner(
                self.build_start_argv(),
                capture_output=True,
                timeout=10
            )
            return result.returncode == 0
        except (FileNotFoundError, subprocess.TimeoutExpired, Exception):
            return False
    
    def stop(self) -> bool:
        """
        Stop Sunshine server.
        
        Returns:
            True on success
        """
        try:
            result = self.command_runner(
                self.build_stop_argv(),
                capture_output=True,
                timeout=10
            )
            return result.returncode == 0
        except (FileNotFoundError, subprocess.TimeoutExpired, Exception):
            return False
    
    def restart(self) -> bool:
        """
        Restart Sunshine server.
        
        Returns:
            True on success
        """
        try:
            result = self.command_runner(
                self.build_restart_argv(),
                capture_output=True,
                timeout=10
            )
            return result.returncode == 0
        except (FileNotFoundError, subprocess.TimeoutExpired, Exception):
            return False
    
    def status(self) -> SunshineStatus:
        """
        Get Sunshine server status.
        
        Returns:
            SunshineStatus object
        """
        try:
            result = self.command_runner(
                self.build_status_argv(),
                capture_output=True,
                text=True,
                timeout=5
            )
            running = result.returncode == 0
        except (FileNotFoundError, subprocess.TimeoutExpired, Exception):
            running = False
        
        config = self.get_config()
        log_entry = self.parse_log()
        
        return SunshineStatus(
            running=running,
            config=config,
            stream_resolution=log_entry.stream_resolution,
            encoder=log_entry.encoder
        )
    
    def get_config(self) -> Optional[SunshineConfig]:
        """
        Parse Sunshine configuration.
        
        Returns:
            SunshineConfig if config file exists
        """
        try:
            with open(self.config_path, 'r') as f:
                content = f.read()
            return parse_sunshine_config(content)
        except (FileNotFoundError, IOError):
            return None
    
    def parse_log(self) -> SunshineLogEntry:
        """
        Parse Sunshine log file for recent entries.
        
        Returns:
            SunshineLogEntry with latest status
        """
        entry = SunshineLogEntry()
        try:
            with open(self.log_path, 'r') as f:
                content = f.read()
            
            # Parse log - look for recent encoder, resolution, and client connection lines
            lines = content.split('\n')
            client_event_seen = False

            # Scan from end backwards to find most recent info
            for line in reversed(lines):
                if not line.strip():
                    continue
                
                line_lower = line.lower()
                
                # Look for encoder lines from any vendor, e.g. hevc_vaapi,
                # h264_nvenc, hevc_amdvce, hevc_qsv or libx264. The scan is newest
                # first, so the first match is the one in use; older sessions must
                # not overwrite it.
                encoder_match = ENCODER_RE.search(line)
                if encoder_match and not entry.encoder:
                    entry.encoder = encoder_match.group(1).lower()
                
                # Look for stream resolution
                res_match = re.search(r'(\d{3,4}x\d{3,4})', line)
                if res_match and not entry.stream_resolution:
                    entry.stream_resolution = res_match.group(1)
                
                # Look for client connection/disconnection. Only the newest event
                # decides the state: a connect followed by a disconnect is not both
                # "connected" and "disconnected".
                if not client_event_seen:
                    if 'client connected' in line_lower or 'client_connected' in line_lower:
                        entry.client_connected = True
                        client_event_seen = True
                    elif 'client disconnected' in line_lower or 'client_disconnected' in line_lower:
                        entry.client_disconnected = True
                        client_event_seen = True
            
            return entry
        except (FileNotFoundError, IOError, Exception):
            return entry
    
    def recommend_settings(self, screen_width: int, screen_height: int,
                           latency_ms: Optional[float] = None,
                           jitter_ms: Optional[float] = None,
                           phy_rate_mbps: Optional[float] = None,
                           max_bitrate_mbps: float = 500.0) -> Tuple[int, str, int]:
        """Delegate to the module function.

        The calculation depends on nothing the manager holds, and the service is handed
        a SunshineSettings, not a manager - so keeping it here made every caller that
        only had settings crash with AttributeError.
        """
        return recommend_settings(screen_width, screen_height, latency_ms=latency_ms,
                                  jitter_ms=jitter_ms, phy_rate_mbps=phy_rate_mbps,
                                  max_bitrate_mbps=max_bitrate_mbps)


def _heuristic_bitrate_kbps(width: int, height: int) -> int:
    """Bitrate for a mode when no link rate was measured, from its pixel count.

    Steps are by pixels per frame at 60 fps so a portrait or odd-shaped panel gets the
    same answer as its landscape twin. Tiers: <=0.8 MP (up to ~1024x768) 8 Mbps;
    <=2.1 MP (up to 1080p) 12 Mbps; <=4.2 MP (up to ~2360x1640 / 1440p) 20 Mbps;
    <=8.3 MP (up to 4K) 35 Mbps; above that 50 Mbps.
    """
    pixels = max(int(width), 0) * max(int(height), 0)
    for limit, kbps in ((800_000, 8000), (2_100_000, 12000), (4_200_000, 20000),
                        (8_400_000, 35000)):
        if pixels <= limit:
            return kbps
    return 50000


def recommend_settings(screen_width: int, screen_height: int,
                      latency_ms: Optional[float] = None,
                      jitter_ms: Optional[float] = None,
                      phy_rate_mbps: Optional[float] = None,
                      max_bitrate_mbps: float = 500.0) -> Tuple[int, str, int]:
    """
    Recommend bitrate, resolution, and FPS for given display size.
    
    Uses formula: 60% of the measured rate, floored at 20 Mbps and capped at
    `max_bitrate_mbps`. The cap is Sunshine's own ceiling - 500 Mbps when the
    experimental high-bitrate option is enabled - not a limit this app invents.
    Without a measured rate the bitrate comes from the pixel count of the requested
    mode (see `_heuristic_bitrate_kbps`), not from any particular device.
    
    Args:
        screen_width: Display width in pixels
        screen_height: Display height in pixels
        latency_ms: Network latency in milliseconds (optional)
        jitter_ms: Network jitter in milliseconds (optional)
        phy_rate_mbps: PHY layer rate in Mbps (optional)
    
    Returns:
        Tuple of (bitrate_kbps, resolution_str, fps)
    """
    # Default recommendations based on resolution
    if phy_rate_mbps is not None:
        # Formula: 60% of the measured rate, capped at max_bitrate_mbps, floor 20 Mbps
        recommended_mbps = min(phy_rate_mbps * 0.6, max_bitrate_mbps)
        recommended_mbps = max(recommended_mbps, 20)
        bitrate_kbps = int(recommended_mbps * 1000)
    else:
        bitrate_kbps = _heuristic_bitrate_kbps(screen_width, screen_height)
    
    # Keep resolution as requested
    resolution_str = f"{screen_width}x{screen_height}"
    fps = 60
    
    return (bitrate_kbps, resolution_str, fps)


def parse_sunshine_config(content: str) -> SunshineConfig:
    """
    Parse Sunshine config.conf file (key=value format, # for comments).
    
    Args:
        content: Full file content
    
    Returns:
        SunshineConfig object
    """
    config = SunshineConfig()
    
    # Simple key=value parsing without section headers
    for line in content.split('\n'):
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        
        if '=' not in line:
            continue
        
        key, value = line.split('=', 1)
        key = key.strip().lower()
        value = value.strip()
        
        if key == 'bitrate':
            try:
                config.bitrate = int(value)
            except ValueError:
                pass
        elif key == 'resolution':
            config.resolution = value
        elif key == 'fps':
            try:
                config.fps = int(value)
            except ValueError:
                pass
        elif key == 'encoder':
            config.encoder = value
        elif key == 'capture':
            config.capture = value
        elif key == 'native_pen_touch':
            config.native_pen_touch = value.lower() in ('true', '1', 'yes')
        elif key == 'gamepad':
            config.gamepad = value.lower() in ('true', '1', 'yes')
        elif key == 'qp':
            try:
                config.qp = int(value)
            except ValueError:
                pass
        elif key == 'port':
            try:
                config.port = int(value)
            except ValueError:
                pass
        elif key in ('upnp_enabled', 'upnp'):
            config.upnp_enabled = value.lower() in ('true', '1', 'yes')
    
    return config
