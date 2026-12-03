"""Metric models and snapshot aggregation."""

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, Any, List
from datetime import datetime


class MetricStatus(Enum):
    """Status of a metric measurement."""
    OK = "ok"                          # Measured directly
    ESTIMATE = "estimate"              # Derived or approximate
    UNAVAILABLE = "unavailable"        # Cannot measure, source missing


@dataclass
class Metric:
    """A single measurement with provenance and honesty."""
    
    name: str                           # e.g., "wifi_signal_dbm"
    value: Optional[Any] = None         # The measurement, or None if unavailable
    unit: str = ""                      # e.g., "dBm", "Mbps", "%", "ms"
    status: MetricStatus = MetricStatus.OK
    reason: str = ""                    # Why unavailable, or how estimated
    timestamp: Optional[datetime] = None
    
    def __post_init__(self):
        """Validate internal consistency."""
        if self.timestamp is None:
            self.timestamp = datetime.now()
        
        # If status is unavailable, value must be None
        if self.status == MetricStatus.UNAVAILABLE:
            if self.value is not None:
                raise ValueError(f"Metric {self.name} with status UNAVAILABLE must have value=None")
            if not self.reason:
                raise ValueError(f"Metric {self.name} with status UNAVAILABLE must have a reason")
        
        # If status is OK or ESTIMATE, value must not be None
        if self.status in (MetricStatus.OK, MetricStatus.ESTIMATE):
            if self.value is None:
                raise ValueError(
                    f"Metric {self.name} with status {self.status.value} cannot have value=None"
                )


@dataclass
class Snapshot:
    """A collection of metrics captured at approximately the same time."""
    
    timestamp: datetime = field(default_factory=datetime.now)
    metrics: List[Metric] = field(default_factory=list)
    
    def add_metric(self, metric: Metric) -> None:
        """Add a metric to the snapshot."""
        self.metrics.append(metric)
    
    def get_metric(self, name: str) -> Optional[Metric]:
        """Retrieve a metric by name, or None if not found."""
        for m in self.metrics:
            if m.name == name:
                return m
        return None
    
    def to_dict(self) -> dict:
        """Convert to a dictionary for serialization."""
        return {
            "timestamp": self.timestamp.isoformat(),
            "metrics": [
                {
                    "name": m.name,
                    "value": m.value,
                    "unit": m.unit,
                    "status": m.status.value,
                    "reason": m.reason,
                    "timestamp": m.timestamp.isoformat() if m.timestamp else None,
                }
                for m in self.metrics
            ],
        }


@dataclass
class HealthScore:
    """
    Overall system health derived from link, latency, and encoder metrics.
    
    Score is 0–100; bottleneck is a plain-English sentence naming the limiting factor.
    """
    
    score: int                          # 0–100
    bottleneck: str                     # e.g., "The link is the limit: 45 ms jitter at 39 Mbps"
    link_score: int = 0                 # 0–100
    latency_score: int = 0              # 0–100
    encoder_score: int = 0              # 0–100
    
    # Weights for aggregation (must sum to 100)
    link_weight: int = 40               # Link quality is 40% of score
    latency_weight: int = 40            # Latency is 40% of score
    encoder_weight: int = 20            # Encoder headroom is 20% of score
    
    def __post_init__(self):
        """Validate score range and weights."""
        if not 0 <= self.score <= 100:
            raise ValueError(f"Score must be 0–100, got {self.score}")
        for component in [self.link_score, self.latency_score, self.encoder_score]:
            if not 0 <= component <= 100:
                raise ValueError(f"Component scores must be 0–100, got {component}")
        
        total_weight = self.link_weight + self.latency_weight + self.encoder_weight
        if total_weight != 100:
            raise ValueError(f"Weights must sum to 100, got {total_weight}")
    
    @staticmethod
    def compute(
        link_mbps: Optional[float],
        link_signal_dbm: Optional[int],
        rtt_ms: Optional[float],
        jitter_ms: Optional[float],
        encoder_cpu_pct: Optional[float],
    ) -> "HealthScore":
        """
        Compute HealthScore from raw metrics.
        
        Args:
            link_mbps: Measured link speed in Mbps, or None
            link_signal_dbm: WiFi signal strength in dBm, or None
            rtt_ms: Round-trip time in ms, or None
            jitter_ms: RTT jitter (mean absolute deviation) in ms, or None
            encoder_cpu_pct: Encoder CPU load as 0–100, or None
        
        Returns:
            HealthScore object with computed score and bottleneck sentence.
        """
        link_score = 0
        latency_score = 0
        encoder_score = 0
        bottleneck = "Unknown"
        
        # Link score: 0 Mbps=0, >50 Mbps=100, linear in between
        if link_mbps is not None:
            link_score = max(0, min(100, int((link_mbps / 50.0) * 100)))
        
        # Signal quality: -50 dBm=100, -100 dBm=0, linear
        if link_signal_dbm is not None:
            # dBm range -50 (excellent) to -100 (poor)
            signal_score = max(0, min(100, int(((link_signal_dbm + 100) / 50.0) * 100)))
            link_score = (link_score + signal_score) // 2 if link_mbps is not None else signal_score
        
        # Latency score: 0 ms=100, 150 ms=0, linear
        if rtt_ms is not None:
            latency_score = max(0, min(100, int((1 - (rtt_ms / 150.0)) * 100)))
        
        # Jitter penalty: 50 ms jitter on top of RTT is bad
        if jitter_ms is not None and jitter_ms > 20:
            jitter_penalty = int(min(50, (jitter_ms - 20) / 2))
            latency_score = max(0, latency_score - jitter_penalty)
        
        # Encoder score: 100% CPU=0, 0% CPU=100, inverse
        if encoder_cpu_pct is not None:
            encoder_score = max(0, min(100, 100 - int(encoder_cpu_pct)))
        
        # Determine bottleneck: the lowest-scoring component
        scores = {
            "link": link_score,
            "latency": latency_score,
            "encoder": encoder_score,
        }
        
        lowest = min(scores.items(), key=lambda x: x[1])[0]
        
        if lowest == "link":
            if link_mbps is not None and link_signal_dbm is not None:
                bottleneck = f"The link is the limit: {link_signal_dbm} dBm at {link_mbps:.1f} Mbps"
            elif link_mbps is not None:
                bottleneck = f"The link is the limit: {link_mbps:.1f} Mbps"
            else:
                bottleneck = "The link is the limit"
        elif lowest == "latency":
            if rtt_ms is not None and jitter_ms is not None:
                bottleneck = f"Latency is the limit: {rtt_ms:.1f} ms RTT, {jitter_ms:.1f} ms jitter"
            elif rtt_ms is not None:
                bottleneck = f"Latency is the limit: {rtt_ms:.1f} ms RTT"
            else:
                bottleneck = "Latency is the limit"
        else:  # encoder
            if encoder_cpu_pct is not None:
                bottleneck = f"The encoder is the limit: {encoder_cpu_pct:.1f}% CPU"
            else:
                bottleneck = "The encoder is the limit"
        
        # Compute weighted score
        score = HealthScore(
            link_score=link_score,
            latency_score=latency_score,
            encoder_score=encoder_score,
            bottleneck=bottleneck,
            score=0,  # Will be computed below
        )
        
        # Weighted average
        score.score = (
            (link_score * score.link_weight +
             latency_score * score.latency_weight +
             encoder_score * score.encoder_weight) // 100
        )
        
        return score
