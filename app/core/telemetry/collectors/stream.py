"""Stream metrics: parse Sunshine log for encoder, resolution, FPS, bitrate, frames."""

import re
from typing import List, Optional, Callable, Dict, Any
from ..metrics import Metric, MetricStatus


# Patterns below are written against lines this Sunshine build actually logs. The
# previous ones ([ENCODER]/"Bitrate:"/"Dropped frames:") matched nothing in a real log,
# so the card silently reported nothing. Examples come from
# tests/fixtures/sunshine-log-real.txt.
_ENCODER_RES = (
    re.compile(r"Creating encoder \[([A-Za-z0-9_]+)\]"),
    re.compile(r"Found (?:H\.264|HEVC|AV1|legacy) encoder:\s*([A-Za-z0-9_]+)"),
)
_RESOLUTION_RE = re.compile(
    r"(?:\[[A-Za-z]+\]\s+)?(?:Using negotiated\s+)?Resolution:\s*(\d{2,5})x(\d{2,5})\b"
)
_PIPEWIRE_FPS_FRACTION_RE = re.compile(
    r"\[pipewire\] Requested frame rate:\s*(\d+)/(\d+), approx\.\s*([\d.]+) fps"
)
_PIPEWIRE_FPS_RE = re.compile(r"\[pipewire\] Requested frame rate:\s*([\d.]+)\s*fps")
_WLGRAB_FPS_RE = re.compile(
    r"\[wlgrab\] Requested frame rate \[\s*(\d+)/(\d+), approx\.\s*([\d.]+) fps\]"
)
_NEGOTIATED_FPS_RE = re.compile(
    r"\[pipewire\] Compositor negotiated frame rate:\s*(\d+)/(\d+)"
)
_WLGRAB_ACTUAL_FPS_RE = re.compile(r"\[wlgrab\] Frame capture:.*\bstream\s+([\d.]+)\s*fps")
_STREAM_BITRATE_RE = re.compile(r"Streaming bitrate is\s+(\d+)")
_CLIENT_BITRATE_RE = re.compile(
    r"(?:Client configured|Final adjusted video encoding) bitrate is\s+(\d+)\s*Kbps",
    re.IGNORECASE,
)


def parse_sunshine_log_line(line: str) -> Dict[str, Optional[Any]]:
    """
    Parse one line from sunshine.log and extract stream metrics.

    Returns:
        Dict with 'encoder', 'resolution', 'fps_target', 'fps_actual', 'bitrate_kbps',
        'dropped_frames', 'capture_time_ms', 'encode_time_ms'
    """
    result: Dict[str, Optional[Any]] = {
        "encoder": None,
        "resolution": None,
        "fps_target": None,
        "fps_actual": None,
        "bitrate_kbps": None,
        "dropped_frames": None,
        "capture_time_ms": None,
        "encode_time_ms": None,
    }

    # Encoder: "Info: Creating encoder [av1_vaapi]" at session start, and the probe's
    # "Info: Found HEVC encoder: hevc_vaapi [vaapi]".
    for pattern in _ENCODER_RES:
        match = pattern.search(line)
        if match:
            result["encoder"] = match.group(1)
            break

    # Resolution: "[wayland] Resolution: 2360x1640" or
    # "[pipewire] Using negotiated Resolution: 2360x1640". No "@fps" suffix is logged;
    # the frame rate arrives on a separate line.
    res_match = _RESOLUTION_RE.search(line)
    if res_match:
        result["resolution"] = f"{res_match.group(1)}x{res_match.group(2)}"

    # Requested (target) frame rate from the capture backend.
    fps_match = _PIPEWIRE_FPS_FRACTION_RE.search(line) or _WLGRAB_FPS_RE.search(line)
    if fps_match:
        result["fps_target"] = float(fps_match.group(3))
    else:
        fps_match = _PIPEWIRE_FPS_RE.search(line)
        if fps_match:
            result["fps_target"] = float(fps_match.group(1))

    # Negotiated fixed rate is the closest thing to an actual value the host knows.
    negotiated = _NEGOTIATED_FPS_RE.search(line)
    if negotiated and int(negotiated.group(1)) > 0:
        result["fps_actual"] = round(
            int(negotiated.group(1)) / int(negotiated.group(2)), 2
        )
    actual = _WLGRAB_ACTUAL_FPS_RE.search(line)
    if actual:
        result["fps_actual"] = float(actual.group(1))

    # "Streaming bitrate is 1000000" is bits per second; the metric is kbps.
    bitrate_match = _STREAM_BITRATE_RE.search(line)
    if bitrate_match:
        result["bitrate_kbps"] = int(bitrate_match.group(1)) // 1000
    else:
        bitrate_match = _CLIENT_BITRATE_RE.search(line)
        if bitrate_match:
            result["bitrate_kbps"] = int(bitrate_match.group(1))

    # dropped_frames, capture_time_ms and encode_time_ms stay None: this build does
    # not log them (there is no per-frame stats line), so reporting a number would be
    # an invention. The collector marks those metrics unavailable.

    return result


class StreamCollector:
    """
    Collect streaming metrics from Sunshine log.
    """
    
    def __init__(
        self,
        log_path: str = "~/.config/sunshine/sunshine.log",
        read_path: Optional[Callable[[str], Optional[str]]] = None,
    ):
        """
        Initialize stream collector.
        
        Args:
            log_path: Path to Sunshine log file
            read_path: Callable(path: str) -> str | None, or None to use real filesystem
        """
        import os
        self.log_path = os.path.expanduser(log_path)
        self.read_path = read_path or self._default_read_path
    
    @staticmethod
    def _default_read_path(path: str) -> Optional[str]:
        """Default path reader: read from filesystem."""
        try:
            with open(path, "r") as f:
                return f.read()
        except (FileNotFoundError, IOError, OSError):
            return None
    
    def collect(self) -> List[Metric]:
        """
        Collect stream metrics from Sunshine log.
        
        Returns:
            List of Metric objects
        """
        metrics = []
        
        log_content = self.read_path(self.log_path)
        if not log_content:
            # Log not available
            metrics.append(Metric(
                name="stream_encoder",
                status=MetricStatus.UNAVAILABLE,
                unit="",
                reason=f"Sunshine log not available at {self.log_path}",
            ))
            metrics.append(Metric(
                name="stream_resolution",
                status=MetricStatus.UNAVAILABLE,
                unit="",
                reason=f"Sunshine log not available at {self.log_path}",
            ))
            metrics.append(Metric(
                name="stream_fps_target",
                status=MetricStatus.UNAVAILABLE,
                unit="fps",
                reason=f"Sunshine log not available at {self.log_path}",
            ))
            metrics.append(Metric(
                name="stream_bitrate_kbps",
                status=MetricStatus.UNAVAILABLE,
                unit="kbps",
                reason=f"Sunshine log not available at {self.log_path}",
            ))
            return metrics
        
        # Parse last relevant lines from the log
        last_encoder = None
        last_resolution = None
        last_fps_target = None
        last_fps_actual = None
        last_bitrate = None
        last_dropped_frames = None
        last_capture_time = None
        last_encode_time = None
        
        for line in log_content.split("\n"):
            parsed = parse_sunshine_log_line(line)
            
            if parsed["encoder"]:
                last_encoder = parsed["encoder"]
            if parsed["resolution"]:
                last_resolution = parsed["resolution"]
            if parsed["fps_target"]:
                last_fps_target = parsed["fps_target"]
            if parsed["fps_actual"]:
                last_fps_actual = parsed["fps_actual"]
            if parsed["bitrate_kbps"]:
                last_bitrate = parsed["bitrate_kbps"]
            if parsed["dropped_frames"] is not None:
                last_dropped_frames = parsed["dropped_frames"]
            if parsed["capture_time_ms"]:
                last_capture_time = parsed["capture_time_ms"]
            if parsed["encode_time_ms"]:
                last_encode_time = parsed["encode_time_ms"]
        
        # Build metrics from latest values
        if last_encoder:
            metrics.append(Metric(
                name="stream_encoder",
                value=last_encoder,
                unit="",
                status=MetricStatus.OK,
            ))
        else:
            metrics.append(Metric(
                name="stream_encoder",
                status=MetricStatus.UNAVAILABLE,
                unit="",
                reason="encoder not found in Sunshine log",
            ))
        
        if last_resolution:
            metrics.append(Metric(
                name="stream_resolution",
                value=last_resolution,
                unit="",
                status=MetricStatus.OK,
            ))
        else:
            metrics.append(Metric(
                name="stream_resolution",
                status=MetricStatus.UNAVAILABLE,
                unit="",
                reason="resolution not found in Sunshine log",
            ))
        
        if last_fps_target is not None:
            metrics.append(Metric(
                name="stream_fps_target",
                value=last_fps_target,
                unit="fps",
                status=MetricStatus.OK,
            ))
        else:
            metrics.append(Metric(
                name="stream_fps_target",
                status=MetricStatus.UNAVAILABLE,
                unit="fps",
                reason="FPS target not found in Sunshine log",
            ))
        
        if last_fps_actual is not None:
            metrics.append(Metric(
                name="stream_fps_actual",
                value=last_fps_actual,
                unit="fps",
                status=MetricStatus.OK,
            ))
        else:
            metrics.append(Metric(
                name="stream_fps_actual",
                status=MetricStatus.UNAVAILABLE,
                unit="fps",
                reason="actual FPS not reported by Sunshine",
            ))
        
        if last_bitrate is not None:
            metrics.append(Metric(
                name="stream_bitrate_kbps",
                value=last_bitrate,
                unit="kbps",
                status=MetricStatus.OK,
            ))
        else:
            metrics.append(Metric(
                name="stream_bitrate_kbps",
                status=MetricStatus.UNAVAILABLE,
                unit="kbps",
                reason="bitrate not found in Sunshine log",
            ))
        
        if last_dropped_frames is not None:
            metrics.append(Metric(
                name="stream_dropped_frames",
                value=last_dropped_frames,
                unit="count",
                status=MetricStatus.OK,
            ))
        else:
            metrics.append(Metric(
                name="stream_dropped_frames",
                status=MetricStatus.UNAVAILABLE,
                unit="count",
                reason="dropped frames not found in Sunshine log",
            ))
        
        if last_capture_time is not None:
            metrics.append(Metric(
                name="stream_capture_time_ms",
                value=last_capture_time,
                unit="ms",
                status=MetricStatus.OK,
            ))
        else:
            metrics.append(Metric(
                name="stream_capture_time_ms",
                status=MetricStatus.UNAVAILABLE,
                unit="ms",
                reason="capture time not found in Sunshine log",
            ))
        
        if last_encode_time is not None:
            metrics.append(Metric(
                name="stream_encode_time_ms",
                value=last_encode_time,
                unit="ms",
                status=MetricStatus.OK,
            ))
        else:
            metrics.append(Metric(
                name="stream_encode_time_ms",
                status=MetricStatus.UNAVAILABLE,
                unit="ms",
                reason="encode time not found in Sunshine log",
            ))
        
        # Decode time is never available on host side
        metrics.append(Metric(
            name="stream_decode_time_ms",
            status=MetricStatus.UNAVAILABLE,
            unit="ms",
            reason="reported only by Moonlight overlay",
        ))
        
        return metrics
