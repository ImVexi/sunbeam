"""Stream metrics: parse Sunshine log for encoder, resolution, FPS, bitrate, frames."""

import re
from typing import List, Optional, Callable, Dict, Any
from ..metrics import Metric, MetricStatus


def parse_sunshine_log_line(line: str) -> Dict[str, Optional[Any]]:
    """
    Parse a line from sunshine.log to extract stream metrics.
    
    Returns:
        Dict with 'encoder', 'resolution', 'fps_target', 'fps_actual', 'bitrate_kbps',
        'dropped_frames', 'capture_time_ms', 'encode_time_ms'
    """
    result = {
        "encoder": None,
        "resolution": None,
        "fps_target": None,
        "fps_actual": None,
        "bitrate_kbps": None,
        "dropped_frames": None,
        "capture_time_ms": None,
        "encode_time_ms": None,
    }
    
    # Encoder info lines
    # e.g., "[ENCODER] VAAPI encoder H264 initialized."
    encoder_match = re.search(r"\[ENCODER\].*encoder\s+(\w+)", line, re.IGNORECASE)
    if encoder_match:
        result["encoder"] = encoder_match.group(1)
    
    # Resolution and FPS config
    # e.g., "Resolution: 1920x1080@60"
    res_match = re.search(r"Resolution:\s+(\d+)x(\d+)@(\d+)", line)
    if res_match:
        result["resolution"] = f"{res_match.group(1)}x{res_match.group(2)}"
        result["fps_target"] = int(res_match.group(3))
    
    # Stream stats
    # e.g., "Bitrate: 15000 kbps" or "Bitrate: 15.0 Mbps"
    bitrate_match = re.search(r"Bitrate:\s+([\d.]+)\s*(kbps|Mbps|kbit/s)", line, re.IGNORECASE)
    if bitrate_match:
        value = float(bitrate_match.group(1))
        unit = bitrate_match.group(2).lower()
        if unit == "mbps":
            result["bitrate_kbps"] = int(value * 1000)
        else:
            result["bitrate_kbps"] = int(value)
    
    # Dropped frames
    # e.g., "Dropped frames: 5"
    dropped_match = re.search(r"[Dd]ropped\s+frames:\s+(\d+)", line)
    if dropped_match:
        result["dropped_frames"] = int(dropped_match.group(1))
    
    # Capture time
    # e.g., "Capture time: 2.5 ms"
    capture_match = re.search(r"[Cc]apture\s+time:\s+([\d.]+)\s*m?s", line)
    if capture_match:
        result["capture_time_ms"] = float(capture_match.group(1))
    
    # Encode time
    # e.g., "Encode time: 8.3 ms"
    encode_match = re.search(r"[Ee]ncode\s+time:\s+([\d.]+)\s*m?s", line)
    if encode_match:
        result["encode_time_ms"] = float(encode_match.group(1))
    
    # FPS actual (sometimes reported as "FPS: 60" or "fps: 59.8")
    fps_match = re.search(r"[Ff]ps:\s+([\d.]+)", line)
    if fps_match:
        result["fps_actual"] = float(fps_match.group(1))
    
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
