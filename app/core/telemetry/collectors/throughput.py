"""Per-interface local-link throughput metrics: RX/TX rates from /sys/class/net counters.

Measures the actual data rate flowing through the active link to the iPad client by:
1. Reading /sys/class/net/<interface>/statistics/rx_bytes and tx_bytes
2. Computing delta since the last collection
3. Dividing by the measured interval (using monotonic clock)

Handles counter resets, first collection (warming up), and injection for testing.
"""

from __future__ import annotations

import time
from typing import Callable, Optional, List
from dataclasses import dataclass
from ..metrics import Metric, MetricStatus


@dataclass
class _ThroughputSample:
    """Single sampled state from one interface."""
    rx_bytes: int
    tx_bytes: int
    timestamp: float  # From time.monotonic()


class ThroughputCollector:
    """
    Collect local-link throughput metrics per interface.
    
    Tracks RX/TX byte counters over measured intervals and computes bit rates.
    Uses monotonic clock to be immune to NTP adjustments. First sample returns
    "warming up"; subsequent samples show actual rates.
    """
    
    def __init__(
        self,
        interface: str,
        read_path: Optional[Callable[[str], str]] = None,
        time_now: Optional[Callable[[], float]] = None,
    ):
        """
        Initialize throughput collector for a specific interface.
        
        Args:
            interface: Network interface name (e.g., "eth0", "enp0s20f0u2c2")
            read_path: Injected file reader for testability. 
                      Signature: read_path(path: str) -> str
            time_now: Injected clock. Defaults to time.monotonic().
                     Signature: time_now() -> float
        """
        self.interface = interface
        self.read_path = read_path or self._default_read_path
        self.time_now = time_now or time.monotonic
        self._last_sample: Optional[_ThroughputSample] = None
        self._counter_reset: bool = False  # Flag if we detected a reset
    
    @staticmethod
    def _default_read_path(path: str) -> str:
        """Default file reader from real /sys/class/net."""
        try:
            with open(path, "r", encoding="utf-8") as f:
                return f.read().strip()
        except (OSError, IOError):
            return ""
    
    def _read_counter(self, stat_name: str) -> Optional[int]:
        """
        Read a single counter (rx_bytes or tx_bytes).
        
        Returns:
            Integer byte count, or None if file cannot be read.
        """
        path = f"/sys/class/net/{self.interface}/statistics/{stat_name}"
        try:
            value_str = self.read_path(path)
            if not value_str:
                return None
            return int(value_str)
        except (ValueError, OSError):
            return None
    
    def collect(self) -> List[Metric]:
        """
        Collect throughput metrics for this interface.
        
        Returns:
            List of two Metric objects: [rx_rate, tx_rate]
            Status is UNAVAILABLE with reason "warming up" on first call.
            Returns UNAVAILABLE if counters cannot be read.
            Detects and reports counter resets.
        """
        now = self.time_now()
        rx_bytes = self._read_counter("rx_bytes")
        tx_bytes = self._read_counter("tx_bytes")
        
        # Handle unreadable counters
        if rx_bytes is None or tx_bytes is None:
            reason = "interface not found" if rx_bytes is None else "tx_bytes unreadable"
            return [
                Metric(
                    name=f"local_link_rx_bps",
                    value=None,
                    unit="bps",
                    status=MetricStatus.UNAVAILABLE,
                    reason=f"{self.interface}: {reason}",
                ),
                Metric(
                    name=f"local_link_tx_bps",
                    value=None,
                    unit="bps",
                    status=MetricStatus.UNAVAILABLE,
                    reason=f"{self.interface}: {reason}",
                ),
                Metric(
                    name=f"local_link_interval_ms",
                    value=None,
                    unit="ms",
                    status=MetricStatus.UNAVAILABLE,
                    reason=f"{self.interface}: counter unreadable",
                ),
            ]
        
        # First collection: return warming up
        if self._last_sample is None:
            self._last_sample = _ThroughputSample(rx_bytes, tx_bytes, now)
            return [
                Metric(
                    name=f"local_link_rx_bps",
                    value=None,
                    unit="bps",
                    status=MetricStatus.UNAVAILABLE,
                    reason="warming up",
                ),
                Metric(
                    name=f"local_link_tx_bps",
                    value=None,
                    unit="bps",
                    status=MetricStatus.UNAVAILABLE,
                    reason="warming up",
                ),
                Metric(
                    name=f"local_link_interval_ms",
                    value=None,
                    unit="ms",
                    status=MetricStatus.UNAVAILABLE,
                    reason="warming up",
                ),
            ]
        
        # Compute deltas
        last = self._last_sample
        elapsed = now - last.timestamp
        rx_delta = rx_bytes - last.rx_bytes
        tx_delta = tx_bytes - last.tx_bytes
        
        # Detect counter reset (kernel resets on interface down/up)
        reset_rx = rx_delta < 0
        reset_tx = tx_delta < 0
        
        if reset_rx or reset_tx:
            self._counter_reset = True
            reason = "counter reset detected"
            if reset_rx and reset_tx:
                reason = "RX and TX counters reset"
            elif reset_rx:
                reason = "RX counter reset"
            else:
                reason = "TX counter reset"
            
            # Store new baseline but return unavailable
            self._last_sample = _ThroughputSample(rx_bytes, tx_bytes, now)
            return [
                Metric(
                    name=f"local_link_rx_bps",
                    value=None,
                    unit="bps",
                    status=MetricStatus.UNAVAILABLE,
                    reason=reason,
                ),
                Metric(
                    name=f"local_link_tx_bps",
                    value=None,
                    unit="bps",
                    status=MetricStatus.UNAVAILABLE,
                    reason=reason,
                ),
                Metric(
                    name=f"local_link_interval_ms",
                    value=None,
                    unit="ms",
                    status=MetricStatus.UNAVAILABLE,
                    reason=reason,
                ),
            ]
        
        # Compute rates (guard against division by zero or too-fast sampling)
        if elapsed <= 0:
            return [
                Metric(
                    name=f"local_link_rx_bps",
                    value=None,
                    unit="bps",
                    status=MetricStatus.UNAVAILABLE,
                    reason="interval too short",
                ),
                Metric(
                    name=f"local_link_tx_bps",
                    value=None,
                    unit="bps",
                    status=MetricStatus.UNAVAILABLE,
                    reason="interval too short",
                ),
                Metric(
                    name=f"local_link_interval_ms",
                    value=None,
                    unit="ms",
                    status=MetricStatus.UNAVAILABLE,
                    reason="interval too short",
                ),
            ]
        
        # Bytes to bits: multiply by 8
        rx_bps = (rx_delta * 8) / elapsed
        tx_bps = (tx_delta * 8) / elapsed
        interval_ms = elapsed * 1000
        
        # Store new baseline for next call
        self._last_sample = _ThroughputSample(rx_bytes, tx_bytes, now)
        
        return [
            Metric(
                name=f"local_link_rx_bps",
                value=round(rx_bps, 2),
                unit="bps",
                status=MetricStatus.OK,
            ),
            Metric(
                name=f"local_link_tx_bps",
                value=round(tx_bps, 2),
                unit="bps",
                status=MetricStatus.OK,
            ),
            Metric(
                name=f"local_link_interval_ms",
                value=round(interval_ms, 1),
                unit="ms",
                status=MetricStatus.OK,
            ),
        ]
