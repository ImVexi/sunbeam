"""Network traffic metrics: rates, peaks, totals, errors from /proc/net/dev."""

import re
import time
from typing import List, Optional, Callable, Tuple
from dataclasses import dataclass
from ..metrics import Metric, MetricStatus


@dataclass
class TrafficSample:
    """A snapshot of interface traffic counters at one moment."""
    timestamp: float                    # monotonic time.monotonic()
    tx_bytes: int
    rx_bytes: int
    tx_errors: int
    rx_errors: int
    tx_dropped: int
    rx_dropped: int


def parse_proc_net_dev(output: str, interface: str) -> Optional[TrafficSample]:
    """
    Parse /proc/net/dev to extract counters for a single interface.
    
    Returns:
        TrafficSample with current counters, or None if interface not found
    """
    # Format (after the header line):
    # Interface | RX bytes RX pkts RX errors RX dropped RX fifo RX frame | TX bytes TX pkts ...
    
    for line in output.split("\n"):
        line = line.strip()
        if not line or ":" not in line:
            continue
        
        iface, rest = line.split(":", 1)
        iface = iface.strip()
        
        if iface != interface:
            continue
        
        # Parse the numbers
        parts = rest.split()
        if len(parts) < 16:
            # Not enough fields
            return None
        
        try:
            rx_bytes = int(parts[0])
            rx_pkts = int(parts[1])
            rx_errors = int(parts[2])
            rx_dropped = int(parts[3])
            # rx_fifo = int(parts[4])
            # rx_frame = int(parts[5])
            
            tx_bytes = int(parts[8])
            tx_pkts = int(parts[9])
            tx_errors = int(parts[10])
            tx_dropped = int(parts[11])
            
            return TrafficSample(
                timestamp=time.monotonic(),
                tx_bytes=tx_bytes,
                rx_bytes=rx_bytes,
                tx_errors=tx_errors,
                rx_errors=rx_errors,
                tx_dropped=tx_dropped,
                rx_dropped=rx_dropped,
            )
        except (ValueError, IndexError):
            return None
    
    return None


class TrafficCollector:
    """
    Collect network traffic metrics for an interface.
    
    Tracks rates (bytes/sec), peaks, averages, and running totals by keeping
    the previous sample and computing deltas.
    """
    
    def __init__(
        self,
        interface: str = "wlan0",
        read_path: Optional[Callable[[str], Optional[str]]] = None,
    ):
        """
        Initialize traffic collector.
        
        Args:
            interface: Interface to monitor (e.g., "wlan0", "eth0")
            read_path: Callable(path: str) -> str | None, or None to use real filesystem
        """
        self.interface = interface
        self.read_path = read_path or self._default_read_path
        self.prev_sample: Optional[TrafficSample] = None
        self.samples: List[TrafficSample] = []
    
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
        Collect traffic metrics.
        
        Returns:
            List of Metric objects. Rates are UNAVAILABLE on first sample.
        """
        metrics = []
        
        # Read current counters
        proc_output = self.read_path("/proc/net/dev")
        if not proc_output:
            metrics.append(Metric(
                name="traffic_rx_bytes_per_sec",
                status=MetricStatus.UNAVAILABLE,
                unit="B/s",
                reason="/proc/net/dev not available",
            ))
            metrics.append(Metric(
                name="traffic_tx_bytes_per_sec",
                status=MetricStatus.UNAVAILABLE,
                unit="B/s",
                reason="/proc/net/dev not available",
            ))
            return metrics
        
        sample = parse_proc_net_dev(proc_output, self.interface)
        if not sample:
            metrics.append(Metric(
                name="traffic_rx_bytes_per_sec",
                status=MetricStatus.UNAVAILABLE,
                unit="B/s",
                reason=f"Interface {self.interface} not found in /proc/net/dev",
            ))
            metrics.append(Metric(
                name="traffic_tx_bytes_per_sec",
                status=MetricStatus.UNAVAILABLE,
                unit="B/s",
                reason=f"Interface {self.interface} not found in /proc/net/dev",
            ))
            return metrics
        
        self.samples.append(sample)
        
        # On first sample, rates are unavailable
        if self.prev_sample is None:
            self.prev_sample = sample
            
            metrics.append(Metric(
                name="traffic_rx_bytes_per_sec",
                status=MetricStatus.UNAVAILABLE,
                unit="B/s",
                reason="first sample",
            ))
            metrics.append(Metric(
                name="traffic_tx_bytes_per_sec",
                status=MetricStatus.UNAVAILABLE,
                unit="B/s",
                reason="first sample",
            ))
            metrics.append(Metric(
                name="traffic_rx_total_bytes",
                value=sample.rx_bytes,
                unit="B",
                status=MetricStatus.OK,
            ))
            metrics.append(Metric(
                name="traffic_tx_total_bytes",
                value=sample.tx_bytes,
                unit="B",
                status=MetricStatus.OK,
            ))
            metrics.append(Metric(
                name="traffic_rx_errors",
                value=sample.rx_errors,
                unit="count",
                status=MetricStatus.OK,
            ))
            metrics.append(Metric(
                name="traffic_tx_errors",
                value=sample.tx_errors,
                unit="count",
                status=MetricStatus.OK,
            ))
            metrics.append(Metric(
                name="traffic_rx_dropped",
                value=sample.rx_dropped,
                unit="count",
                status=MetricStatus.OK,
            ))
            metrics.append(Metric(
                name="traffic_tx_dropped",
                value=sample.tx_dropped,
                unit="count",
                status=MetricStatus.OK,
            ))
            return metrics
        
        # Compute rate from previous to current
        time_delta = sample.timestamp - self.prev_sample.timestamp
        if time_delta <= 0:
            time_delta = 1  # Avoid division by zero
        
        rx_rate = (sample.rx_bytes - self.prev_sample.rx_bytes) / time_delta
        tx_rate = (sample.tx_bytes - self.prev_sample.tx_bytes) / time_delta
        
        metrics.append(Metric(
            name="traffic_rx_bytes_per_sec",
            value=rx_rate,
            unit="B/s",
            status=MetricStatus.OK,
        ))
        metrics.append(Metric(
            name="traffic_tx_bytes_per_sec",
            value=tx_rate,
            unit="B/s",
            status=MetricStatus.OK,
        ))
        
        # Peak and average since start
        all_rx_rates = []
        all_tx_rates = []
        for i in range(1, len(self.samples)):
            dt = self.samples[i].timestamp - self.samples[i-1].timestamp
            if dt > 0:
                all_rx_rates.append((self.samples[i].rx_bytes - self.samples[i-1].rx_bytes) / dt)
                all_tx_rates.append((self.samples[i].tx_bytes - self.samples[i-1].tx_bytes) / dt)
        
        if all_rx_rates:
            metrics.append(Metric(
                name="traffic_rx_peak_bytes_per_sec",
                value=max(all_rx_rates),
                unit="B/s",
                status=MetricStatus.OK,
            ))
            metrics.append(Metric(
                name="traffic_rx_avg_bytes_per_sec",
                value=sum(all_rx_rates) / len(all_rx_rates),
                unit="B/s",
                status=MetricStatus.OK,
            ))
        
        if all_tx_rates:
            metrics.append(Metric(
                name="traffic_tx_peak_bytes_per_sec",
                value=max(all_tx_rates),
                unit="B/s",
                status=MetricStatus.OK,
            ))
            metrics.append(Metric(
                name="traffic_tx_avg_bytes_per_sec",
                value=sum(all_tx_rates) / len(all_tx_rates),
                unit="B/s",
                status=MetricStatus.OK,
            ))
        
        # Totals and errors
        metrics.append(Metric(
            name="traffic_rx_total_bytes",
            value=sample.rx_bytes,
            unit="B",
            status=MetricStatus.OK,
        ))
        metrics.append(Metric(
            name="traffic_tx_total_bytes",
            value=sample.tx_bytes,
            unit="B",
            status=MetricStatus.OK,
        ))
        metrics.append(Metric(
            name="traffic_rx_errors",
            value=sample.rx_errors,
            unit="count",
            status=MetricStatus.OK,
        ))
        metrics.append(Metric(
            name="traffic_tx_errors",
            value=sample.tx_errors,
            unit="count",
            status=MetricStatus.OK,
        ))
        metrics.append(Metric(
            name="traffic_rx_dropped",
            value=sample.rx_dropped,
            unit="count",
            status=MetricStatus.OK,
        ))
        metrics.append(Metric(
            name="traffic_tx_dropped",
            value=sample.tx_dropped,
            unit="count",
            status=MetricStatus.OK,
        ))
        
        self.prev_sample = sample
        return metrics
