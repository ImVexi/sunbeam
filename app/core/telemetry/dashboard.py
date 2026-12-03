"""Dashboard model: transforms collector metrics into display rows with health assessment."""

import csv
import io
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional, Dict, Any
from datetime import datetime

from .metrics import Metric, MetricStatus, Snapshot, HealthScore


class RowHealth(Enum):
    """Display health indicator for a dashboard row."""
    OK = "ok"
    WARN = "warn"
    BAD = "bad"


@dataclass
class DashboardRow:
    """A single row in the telemetry dashboard: label, value, unit, and health."""
    
    label: str                  # e.g., "WiFi Signal"
    value: Optional[Any] = None # The measurement or status text
    unit: str = ""              # e.g., "dBm", "Mbps", "%"
    health: RowHealth = RowHealth.OK
    reason: str = ""            # Plain-English reason if health is not OK
    
    def to_dict(self) -> dict:
        """Convert to dictionary for JSON serialization."""
        return {
            "label": self.label,
            "value": str(self.value) if self.value is not None else None,
            "unit": self.unit,
            "health": self.health.value,
            "reason": self.reason,
        }


@dataclass
class Dashboard:
    """Dashboard data model: a collection of rows with metrics and health assessment."""
    
    rows: List[DashboardRow] = field(default_factory=list)
    health_score: Optional[HealthScore] = None
    timestamp: datetime = field(default_factory=datetime.now)
    
    def add_row(self, row: DashboardRow) -> None:
        """Add a row to the dashboard."""
        self.rows.append(row)
    
    def to_csv_string(self) -> str:
        """Export dashboard to CSV format with deterministic ordering.
        
        Returns:
            CSV text with header and sorted rows.
        """
        output = io.StringIO()
        writer = csv.DictWriter(
            output,
            fieldnames=["label", "value", "unit", "health", "reason"],
            lineterminator="\n",
        )
        writer.writeheader()
        
        # Sort rows by label for deterministic output
        sorted_rows = sorted(self.rows, key=lambda r: r.label)
        for row in sorted_rows:
            writer.writerow({
                "label": row.label,
                "value": row.value if row.value is not None else "",
                "unit": row.unit,
                "health": row.health.value,
                "reason": row.reason,
            })
        
        return output.getvalue()
    
    def to_dict(self) -> dict:
        """Convert to dictionary for JSON serialization."""
        return {
            "timestamp": self.timestamp.isoformat(),
            "rows": [r.to_dict() for r in self.rows],
            "health_score": {
                "score": self.health_score.score,
                "bottleneck": self.health_score.bottleneck,
            } if self.health_score else None,
        }


class DashboardBuilder:
    """Build a dashboard from metrics snapshots."""
    
    # Thresholds for health assessment
    THRESHOLDS = {
        # WiFi signal (dBm): higher is better (less negative)
        "wifi_signal_dbm": {"bad": -85, "warn": -75},
        # WiFi noise (dBm): lower is better (more negative)
        "wifi_noise_dbm": {"bad": -65, "warn": -75},
        # Latency RTT (ms): lower is better
        "latency_rtt_ms": {"bad": 100, "warn": 50},
        # Jitter (ms): lower is better
        "latency_jitter_ms": {"bad": 30, "warn": 15},
        # Link speed (Mbps): higher is better
        "link_mbps": {"bad": 10, "warn": 25},
        # CPU usage (%)
        "cpu_usage_pct": {"bad": 85, "warn": 70},
        # Memory usage (%)
        "memory_usage_pct": {"bad": 90, "warn": 75},
        # Encoder CPU (%)
        "encoder_cpu_pct": {"bad": 85, "warn": 70},
        # Aliases for the names the collectors actually emit. Without these the table
        # above never matched and every row came back OK regardless of value.
        "cpu_load_percent": {"bad": 85, "warn": 70},
        "ram_used_percent": {"bad": 90, "warn": 75},
        "latency_rtt_avg_ms": {"bad": 100, "warn": 50},
        "stream_dropped_frames": {"bad": 30, "warn": 5},
    }
    
    @staticmethod
    def assess_health(metric: Metric) -> tuple[RowHealth, str]:
        """Assess health of a metric based on thresholds.
        
        Args:
            metric: The metric to assess
            
        Returns:
            Tuple of (RowHealth, reason string). Reason is empty for OK.
        """
        if metric.status == MetricStatus.UNAVAILABLE:
            # Unavailable is not healthy. Reporting OK for a metric we could not read is
            # how a dashboard lies: the row looks fine because nothing arrived.
            return RowHealth.WARN, metric.reason or "unavailable"
        
        if metric.value is None:
            return RowHealth.OK, ""
        
        thresholds = DashboardBuilder.THRESHOLDS.get(metric.name)
        if not thresholds:
            return RowHealth.OK, ""
        
        bad_threshold = thresholds.get("bad")
        warn_threshold = thresholds.get("warn")
        
        # For metrics where lower is worse (signal, noise in dBm)
        if metric.name in ["wifi_signal_dbm", "wifi_noise_dbm"]:
            if bad_threshold and metric.value <= bad_threshold:
                return RowHealth.BAD, f"{metric.name} at {metric.value} is below {bad_threshold}"
            if warn_threshold and metric.value <= warn_threshold:
                return RowHealth.WARN, f"{metric.name} at {metric.value} is below {warn_threshold}"
        
        # For metrics where higher is worse (latency, CPU)
        elif metric.name in ["latency_rtt_ms", "latency_rtt_avg_ms", "latency_jitter_ms",
                            "cpu_usage_pct", "cpu_load_percent", "memory_usage_pct",
                            "ram_used_percent", "encoder_cpu_pct", "stream_dropped_frames"]:
            if bad_threshold and metric.value >= bad_threshold:
                return RowHealth.BAD, f"{metric.name} at {metric.value} exceeds {bad_threshold}"
            if warn_threshold and metric.value >= warn_threshold:
                return RowHealth.WARN, f"{metric.name} at {metric.value} exceeds {warn_threshold}"
        
        # For metrics where higher is better (link speed)
        elif metric.name in ["link_mbps"]:
            if bad_threshold and metric.value <= bad_threshold:
                return RowHealth.BAD, f"{metric.name} at {metric.value} is below {bad_threshold}"
            if warn_threshold and metric.value <= warn_threshold:
                return RowHealth.WARN, f"{metric.name} at {metric.value} is below {warn_threshold}"
        
        return RowHealth.OK, ""
    
    @staticmethod
    def build_from_snapshot(snapshot: Snapshot, health_score: Optional[HealthScore] = None) -> Dashboard:
        """Build a dashboard from a metrics snapshot.
        
        Args:
            snapshot: The snapshot containing metrics
            health_score: Optional computed health score
            
        Returns:
            Dashboard with rows built from metrics and health assessment
        """
        dashboard = Dashboard(timestamp=snapshot.timestamp, health_score=health_score)
        
        # Create rows from metrics, sorted by name for determinism
        sorted_metrics = sorted(snapshot.metrics, key=lambda m: m.name)
        
        for metric in sorted_metrics:
            health, reason = DashboardBuilder.assess_health(metric)
            
            # Format label: convert snake_case to Title Case
            label = metric.name.replace("_", " ").title()
            
            # Format value: show "unavailable" for missing, otherwise show the value
            if metric.status == MetricStatus.UNAVAILABLE:
                display_value = "unavailable"
            elif metric.value is None:
                display_value = "N/A"
            else:
                display_value = metric.value
            
            row = DashboardRow(
                label=label,
                value=display_value,
                unit=metric.unit,
                health=health,
                reason=reason if reason else metric.reason,
            )
            dashboard.add_row(row)
        
        return dashboard


class DashboardRedactor:
    """Redact sensitive information from dashboard for safe export."""
    
    # Patterns for sensitive data (order matters: MAC must come before IPv6)
    PATTERNS = {
        "mac": r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}",
        "ipv4": r"\b(?:(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?)\.){3}(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?)\b",
        # IPv6: handles both full and compressed notation (fe80::1, 2001:db8::1, full addresses)
        # Needs at least three colon-separated groups, or a "::" form. The previous
        # pattern matched any colon-terminated word, so it redacted the label "SSID:"
        # and turned the SSID rule into a no-op.
        "ipv6": r"(?i)\b(?:[0-9a-f]{1,4}:){3,}[0-9a-f]{0,4}\b|\b[0-9a-f]{0,4}::[0-9a-f:]{0,39}\b",
        # Label-anchored, because a bare SSID is an arbitrary string and guessing at it
        # would eat ordinary words. Group 1 is the label and is preserved on replace.
        "ssid": r"(?i)(ssid[:\s=]\s*)(\S+)",
        "user": r"(?i)((?:username|user)[:=]\s*)(\S+)",
    }
    
    # Fields that may contain sensitive data
    SENSITIVE_FIELDS = {"label", "value", "reason", "unit"}
    
    @staticmethod
    def redact_text(text: str, patterns: Optional[List[str]] = None) -> str:
        """Redact sensitive patterns from text.
        
        Args:
            text: Text to redact
            patterns: List of pattern keys to redact (None = all)
            
        Returns:
            Redacted text
        """
        if not text:
            return text
        
        result = text
        patterns_to_use = patterns or list(DashboardRedactor.PATTERNS.keys())
        
        # Ensure MAC is redacted before IPv6 to avoid false matches
        ordered_patterns = []
        if "mac" in patterns_to_use:
            ordered_patterns.append("mac")
        for p in patterns_to_use:
            if p != "mac":
                ordered_patterns.append(p)
        
        for pattern_key in ordered_patterns:
            pattern = DashboardRedactor.PATTERNS.get(pattern_key)
            if pattern:
                # IPv4 addresses
                if pattern_key == "ipv4":
                    result = re.sub(pattern, "[REDACTED_IPV4]", result)
                # IPv6 addresses
                elif pattern_key == "ipv6":
                    result = re.sub(pattern, "[REDACTED_IPV6]", result)
                # MAC addresses
                elif pattern_key == "mac":
                    result = re.sub(pattern, "[REDACTED_MAC]", result)
                # SSIDs
                elif pattern_key == "ssid":
                    result = re.sub(pattern, r"\1[REDACTED_SSID]", result)
                # Usernames
                elif pattern_key == "user":
                    result = re.sub(pattern, r"\1[REDACTED_USER]", result)
        
        return result
    
    @staticmethod
    def redact_dashboard(dashboard: Dashboard) -> Dashboard:
        """Create a redacted copy of a dashboard.
        
        Redacts:
        - IPv4 and IPv6 addresses
        - MAC addresses
        - SSID names
        - Usernames (generic pattern: words containing common username patterns)
        
        Args:
            dashboard: Dashboard to redact
            
        Returns:
            New dashboard with sensitive fields redacted
        """
        redacted = Dashboard(timestamp=dashboard.timestamp, health_score=dashboard.health_score)
        
        for row in dashboard.rows:
            redacted_value = DashboardRedactor.redact_text(str(row.value)) if row.value else row.value
            redacted_reason = DashboardRedactor.redact_text(row.reason) if row.reason else row.reason
            
            redacted_row = DashboardRow(
                label=row.label,
                value=redacted_value,
                unit=row.unit,
                health=row.health,
                reason=redacted_reason,
            )
            redacted.add_row(redacted_row)
        
        return redacted
