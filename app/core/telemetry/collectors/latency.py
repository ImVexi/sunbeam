"""Latency metrics: RTT, jitter, min/avg/max, spike detection."""

from typing import List, Optional, Callable
from dataclasses import dataclass, field
from collections import deque
from ..metrics import Metric, MetricStatus


@dataclass
class LatencySample:
    """A single RTT measurement."""
    rtt_ms: float                       # Round-trip time in milliseconds


@dataclass
class LatencyWindow:
    """Rolling window of RTT samples for statistics."""
    max_samples: int = 100              # Keep rolling window of samples
    samples: deque = field(default_factory=lambda: deque(maxlen=100))
    
    # Thresholds for spike detection
    spike_threshold_ms: float = 100     # RTT > 100ms is a spike
    
    def add_sample(self, rtt_ms: float) -> None:
        """Add a new RTT sample to the window."""
        self.samples.append(rtt_ms)
    
    def get_min_max_avg(self) -> tuple:
        """Get min, max, average RTT in ms."""
        if not self.samples:
            return None, None, None
        
        min_rtt = min(self.samples)
        max_rtt = max(self.samples)
        avg_rtt = sum(self.samples) / len(self.samples)
        
        return min_rtt, max_rtt, avg_rtt
    
    def get_jitter(self) -> Optional[float]:
        """
        Compute jitter as mean absolute deviation of consecutive differences.
        
        Jitter = mean( |RTT[i] - RTT[i-1]| )
        """
        if len(self.samples) < 2:
            return None
        
        samples_list = list(self.samples)
        diffs = [abs(samples_list[i] - samples_list[i-1]) for i in range(1, len(samples_list))]
        
        if not diffs:
            return None
        
        return sum(diffs) / len(diffs)
    
    def detect_spikes(self) -> List[float]:
        """
        Find RTT values above spike_threshold_ms.
        
        Returns:
            List of spike values
        """
        return [rtt for rtt in self.samples if rtt > self.spike_threshold_ms]
    
    def get_loss_percent(self, total_pings: int) -> Optional[float]:
        """
        Calculate packet loss percentage.
        
        Args:
            total_pings: Total number of pings sent
        
        Returns:
            Loss percentage, or None if total_pings is 0
        """
        if total_pings == 0:
            return None
        
        # Samples received is the number of samples in the window
        # This is a simplified approach; in practice you'd track failures
        received = len(self.samples)
        loss_pct = max(0, (total_pings - received) / total_pings * 100)
        
        return loss_pct


class LatencyCollector:
    """
    Collect RTT and jitter metrics using an injected sampler.
    
    The sampler is a callable that returns RTT in milliseconds, or None on failure.
    This allows for testing without actual pings.
    """
    
    def __init__(
        self,
        sampler: Optional[Callable[[], Optional[float]]] = None,
        window_size: int = 100,
        spike_threshold_ms: float = 100,
    ):
        """
        Initialize latency collector.
        
        Args:
            sampler: Callable[]) -> float | None. Returns RTT in ms, or None on ping failure.
            window_size: Number of samples to keep in rolling window
            spike_threshold_ms: Threshold for spike detection
        """
        self.sampler = sampler
        self.window = LatencyWindow(max_samples=window_size)
        self.window.spike_threshold_ms = spike_threshold_ms
        self.total_pings_attempted = 0
    
    def add_sample(self, rtt_ms: float) -> None:
        """Add a measured RTT sample."""
        self.window.add_sample(rtt_ms)
        self.total_pings_attempted += 1
    
    def collect(self) -> List[Metric]:
        """
        Collect latency metrics from the current window.
        
        Returns:
            List of Metric objects
        """
        metrics = []
        
        min_rtt, max_rtt, avg_rtt = self.window.get_min_max_avg()
        
        # If no samples, all unavailable
        if min_rtt is None:
            metrics.append(Metric(
                name="latency_rtt_min_ms",
                status=MetricStatus.UNAVAILABLE,
                unit="ms",
                reason="no latency samples collected",
            ))
            metrics.append(Metric(
                name="latency_rtt_max_ms",
                status=MetricStatus.UNAVAILABLE,
                unit="ms",
                reason="no latency samples collected",
            ))
            metrics.append(Metric(
                name="latency_rtt_avg_ms",
                status=MetricStatus.UNAVAILABLE,
                unit="ms",
                reason="no latency samples collected",
            ))
            metrics.append(Metric(
                name="latency_jitter_ms",
                status=MetricStatus.UNAVAILABLE,
                unit="ms",
                reason="no latency samples collected",
            ))
            return metrics
        
        metrics.append(Metric(
            name="latency_rtt_min_ms",
            value=min_rtt,
            unit="ms",
            status=MetricStatus.OK,
        ))
        metrics.append(Metric(
            name="latency_rtt_max_ms",
            value=max_rtt,
            unit="ms",
            status=MetricStatus.OK,
        ))
        metrics.append(Metric(
            name="latency_rtt_avg_ms",
            value=avg_rtt,
            unit="ms",
            status=MetricStatus.OK,
        ))
        
        # Jitter
        jitter = self.window.get_jitter()
        if jitter is not None:
            metrics.append(Metric(
                name="latency_jitter_ms",
                value=jitter,
                unit="ms",
                status=MetricStatus.OK,
            ))
        else:
            metrics.append(Metric(
                name="latency_jitter_ms",
                status=MetricStatus.UNAVAILABLE,
                unit="ms",
                reason="less than 2 samples to compute jitter",
            ))
        
        # Spike count and loss
        spikes = self.window.detect_spikes()
        if spikes:
            metrics.append(Metric(
                name="latency_spike_count",
                value=len(spikes),
                unit="count",
                status=MetricStatus.OK,
            ))
        else:
            metrics.append(Metric(
                name="latency_spike_count",
                value=0,
                unit="count",
                status=MetricStatus.OK,
            ))
        
        loss = self.window.get_loss_percent(self.total_pings_attempted)
        if loss is not None:
            metrics.append(Metric(
                name="latency_loss_percent",
                value=loss,
                unit="%",
                status=MetricStatus.OK,
            ))
        else:
            metrics.append(Metric(
                name="latency_loss_percent",
                status=MetricStatus.UNAVAILABLE,
                unit="%",
                reason="no samples attempted",
            ))
        
        return metrics
