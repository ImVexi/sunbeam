"""Unit tests for telemetry dashboard module."""

import pytest
import csv
import io
from datetime import datetime

from app.core.telemetry.dashboard import (
    Dashboard,
    DashboardRow,
    DashboardBuilder,
    DashboardRedactor,
    RowHealth,
)
from app.core.telemetry.metrics import (
    Metric,
    MetricStatus,
    Snapshot,
    HealthScore,
)


class TestDashboardRow:
    """Tests for DashboardRow dataclass."""
    
    def test_row_basic(self):
        """Create a basic dashboard row."""
        row = DashboardRow(
            label="WiFi Signal",
            value=-45,
            unit="dBm",
            health=RowHealth.OK,
        )
        assert row.label == "WiFi Signal"
        assert row.value == -45
        assert row.unit == "dBm"
        assert row.health == RowHealth.OK
        assert row.reason == ""
    
    def test_row_with_reason(self):
        """Dashboard row with health reason."""
        row = DashboardRow(
            label="Latency",
            value=120,
            unit="ms",
            health=RowHealth.WARN,
            reason="RTT exceeds 100ms threshold",
        )
        assert row.reason == "RTT exceeds 100ms threshold"
        assert row.health == RowHealth.WARN
    
    def test_row_to_dict(self):
        """Convert row to dictionary."""
        row = DashboardRow(
            label="CPU",
            value=75,
            unit="%",
            health=RowHealth.WARN,
            reason="High usage",
        )
        d = row.to_dict()
        assert d["label"] == "CPU"
        assert d["value"] == "75"
        assert d["unit"] == "%"
        assert d["health"] == "warn"
        assert d["reason"] == "High usage"
    
    def test_row_to_dict_none_value(self):
        """Convert row with None value to dictionary."""
        row = DashboardRow(
            label="Stream FPS",
            value=None,
            health=RowHealth.OK,
        )
        d = row.to_dict()
        assert d["value"] is None


class TestDashboard:
    """Tests for Dashboard model."""
    
    def test_dashboard_empty(self):
        """Create empty dashboard."""
        dashboard = Dashboard()
        assert len(dashboard.rows) == 0
        assert dashboard.health_score is None
    
    def test_dashboard_add_row(self):
        """Add rows to dashboard."""
        dashboard = Dashboard()
        row1 = DashboardRow(label="Signal", value=-45, unit="dBm")
        row2 = DashboardRow(label="Noise", value=-85, unit="dBm")
        
        dashboard.add_row(row1)
        dashboard.add_row(row2)
        
        assert len(dashboard.rows) == 2
        assert dashboard.rows[0].label == "Signal"
        assert dashboard.rows[1].label == "Noise"
    
    def test_dashboard_to_dict(self):
        """Convert dashboard to dictionary."""
        dashboard = Dashboard(
            health_score=HealthScore(
                score=85,
                bottleneck="The link is the limit",
                link_score=85,
                latency_score=85,
                encoder_score=85,
            )
        )
        dashboard.add_row(DashboardRow(label="Signal", value=-45, unit="dBm"))
        
        d = dashboard.to_dict()
        assert d["timestamp"] is not None
        assert len(d["rows"]) == 1
        assert d["health_score"]["score"] == 85
        assert d["health_score"]["bottleneck"] == "The link is the limit"
    
    def test_dashboard_csv_deterministic_order(self):
        """CSV export preserves deterministic order (sorted by label)."""
        dashboard = Dashboard()
        # Add rows in non-alphabetical order
        dashboard.add_row(DashboardRow(label="Zebra", value=1, unit="x"))
        dashboard.add_row(DashboardRow(label="Apple", value=2, unit="y"))
        dashboard.add_row(DashboardRow(label="Banana", value=3, unit="z"))
        
        csv_text = dashboard.to_csv_string()
        lines = csv_text.strip().split("\n")
        
        # Header + 3 rows
        assert len(lines) == 4
        
        # Check header
        assert lines[0] == "label,value,unit,health,reason"
        
        # Check sorted order
        assert "Apple" in lines[1]
        assert "Banana" in lines[2]
        assert "Zebra" in lines[3]
    
    def test_dashboard_csv_format(self):
        """CSV export has correct format."""
        dashboard = Dashboard()
        dashboard.add_row(DashboardRow(
            label="Signal",
            value=-45,
            unit="dBm",
            health=RowHealth.OK,
            reason="",
        ))
        dashboard.add_row(DashboardRow(
            label="Latency",
            value=50,
            unit="ms",
            health=RowHealth.WARN,
            reason="Warning threshold exceeded",
        ))
        
        csv_text = dashboard.to_csv_string()
        
        # Parse the CSV to verify format
        reader = csv.DictReader(io.StringIO(csv_text))
        rows = list(reader)
        
        assert len(rows) == 2
        assert rows[0]["label"] == "Latency"  # Sorted alphabetically
        assert rows[0]["value"] == "50"
        assert rows[0]["health"] == "warn"
        assert rows[1]["label"] == "Signal"
        assert rows[1]["value"] == "-45"
        assert rows[1]["health"] == "ok"
    
    def test_dashboard_csv_byte_identical(self):
        """CSV export is byte-identical across multiple runs."""
        dashboard = Dashboard()
        dashboard.add_row(DashboardRow(label="A", value=1, unit="x"))
        dashboard.add_row(DashboardRow(label="B", value=2, unit="y"))
        dashboard.add_row(DashboardRow(label="C", value=3, unit="z"))
        
        csv1 = dashboard.to_csv_string()
        csv2 = dashboard.to_csv_string()
        csv3 = dashboard.to_csv_string()
        
        # Byte-identical means exact string match
        assert csv1 == csv2
        assert csv2 == csv3
        
        # Also verify the bytes are stable
        assert csv1.encode('utf-8') == csv2.encode('utf-8')


class TestDashboardBuilderHealth:
    """Tests for health assessment in DashboardBuilder."""
    
    def test_assess_health_unavailable_metric(self):
        """Assess health of unavailable metric."""
        metric = Metric(
            name="test_metric",
            status=MetricStatus.UNAVAILABLE,
            reason="driver not loaded",
        )
        health, reason = DashboardBuilder.assess_health(metric)
        assert health == RowHealth.WARN
        assert reason == "driver not loaded"
    
    def test_assess_health_wifi_signal_ok(self):
        """Good WiFi signal is OK."""
        metric = Metric(
            name="wifi_signal_dbm",
            value=-50,
            status=MetricStatus.OK,
        )
        health, reason = DashboardBuilder.assess_health(metric)
        assert health == RowHealth.OK
        assert reason == ""
    
    def test_assess_health_wifi_signal_warn(self):
        """Weak WiFi signal is warning."""
        metric = Metric(
            name="wifi_signal_dbm",
            value=-76,
            status=MetricStatus.OK,
        )
        health, reason = DashboardBuilder.assess_health(metric)
        assert health == RowHealth.WARN
        assert "below" in reason
    
    def test_assess_health_wifi_signal_bad(self):
        """Very weak WiFi signal is bad."""
        metric = Metric(
            name="wifi_signal_dbm",
            value=-90,
            status=MetricStatus.OK,
        )
        health, reason = DashboardBuilder.assess_health(metric)
        assert health == RowHealth.BAD
        assert "below" in reason
    
    def test_assess_health_latency_ok(self):
        """Good latency is OK."""
        metric = Metric(
            name="latency_rtt_ms",
            value=30,
            status=MetricStatus.OK,
        )
        health, reason = DashboardBuilder.assess_health(metric)
        assert health == RowHealth.OK
        assert reason == ""
    
    def test_assess_health_latency_warn(self):
        """High latency is warning."""
        metric = Metric(
            name="latency_rtt_ms",
            value=75,
            status=MetricStatus.OK,
        )
        health, reason = DashboardBuilder.assess_health(metric)
        assert health == RowHealth.WARN
        assert "exceeds" in reason
    
    def test_assess_health_latency_bad(self):
        """Very high latency is bad."""
        metric = Metric(
            name="latency_rtt_ms",
            value=150,
            status=MetricStatus.OK,
        )
        health, reason = DashboardBuilder.assess_health(metric)
        assert health == RowHealth.BAD
        assert "exceeds" in reason
    
    def test_assess_health_jitter_ok(self):
        """Good jitter is OK."""
        metric = Metric(
            name="latency_jitter_ms",
            value=5,
            status=MetricStatus.OK,
        )
        health, reason = DashboardBuilder.assess_health(metric)
        assert health == RowHealth.OK
    
    def test_assess_health_jitter_warn(self):
        """High jitter is warning."""
        metric = Metric(
            name="latency_jitter_ms",
            value=20,
            status=MetricStatus.OK,
        )
        health, reason = DashboardBuilder.assess_health(metric)
        assert health == RowHealth.WARN
    
    def test_assess_health_jitter_bad(self):
        """Very high jitter is bad."""
        metric = Metric(
            name="latency_jitter_ms",
            value=35,
            status=MetricStatus.OK,
        )
        health, reason = DashboardBuilder.assess_health(metric)
        assert health == RowHealth.BAD
    
    def test_assess_health_cpu_ok(self):
        """Low CPU usage is OK."""
        metric = Metric(
            name="cpu_usage_pct",
            value=50,
            status=MetricStatus.OK,
        )
        health, reason = DashboardBuilder.assess_health(metric)
        assert health == RowHealth.OK
    
    def test_assess_health_cpu_warn(self):
        """Moderate CPU usage is warning."""
        metric = Metric(
            name="cpu_usage_pct",
            value=75,
            status=MetricStatus.OK,
        )
        health, reason = DashboardBuilder.assess_health(metric)
        assert health == RowHealth.WARN
    
    def test_assess_health_cpu_bad(self):
        """High CPU usage is bad."""
        metric = Metric(
            name="cpu_usage_pct",
            value=90,
            status=MetricStatus.OK,
        )
        health, reason = DashboardBuilder.assess_health(metric)
        assert health == RowHealth.BAD
    
    def test_assess_health_link_speed_ok(self):
        """Good link speed is OK."""
        metric = Metric(
            name="link_mbps",
            value=50,
            status=MetricStatus.OK,
        )
        health, reason = DashboardBuilder.assess_health(metric)
        assert health == RowHealth.OK
    
    def test_assess_health_link_speed_warn(self):
        """Moderate link speed is warning."""
        metric = Metric(
            name="link_mbps",
            value=20,
            status=MetricStatus.OK,
        )
        health, reason = DashboardBuilder.assess_health(metric)
        assert health == RowHealth.WARN
    
    def test_assess_health_link_speed_bad(self):
        """Poor link speed is bad."""
        metric = Metric(
            name="link_mbps",
            value=5,
            status=MetricStatus.OK,
        )
        health, reason = DashboardBuilder.assess_health(metric)
        assert health == RowHealth.BAD


class TestDashboardBuilderFromSnapshot:
    """Tests for building dashboard from snapshot."""
    
    def test_build_from_empty_snapshot(self):
        """Build dashboard from empty snapshot."""
        snapshot = Snapshot()
        dashboard = DashboardBuilder.build_from_snapshot(snapshot)
        
        assert len(dashboard.rows) == 0
        assert dashboard.health_score is None
    
    def test_build_from_snapshot_with_metrics(self):
        """Build dashboard from snapshot with metrics."""
        snapshot = Snapshot()
        snapshot.add_metric(Metric(
            name="wifi_signal_dbm",
            value=-50,
            unit="dBm",
            status=MetricStatus.OK,
        ))
        snapshot.add_metric(Metric(
            name="latency_rtt_ms",
            value=30,
            unit="ms",
            status=MetricStatus.OK,
        ))
        
        dashboard = DashboardBuilder.build_from_snapshot(snapshot)
        
        assert len(dashboard.rows) == 2
        # Check sorted order
        assert dashboard.rows[0].label == "Latency Rtt Ms"
        assert dashboard.rows[1].label == "Wifi Signal Dbm"
    
    def test_build_from_snapshot_unavailable_metric(self):
        """Build dashboard with unavailable metric."""
        snapshot = Snapshot()
        snapshot.add_metric(Metric(
            name="stream_fps",
            status=MetricStatus.UNAVAILABLE,
            reason="Sunshine log not available",
        ))
        
        dashboard = DashboardBuilder.build_from_snapshot(snapshot)
        
        assert len(dashboard.rows) == 1
        row = dashboard.rows[0]
        assert row.value == "unavailable"
        assert row.reason == "Sunshine log not available"
    
    def test_build_from_snapshot_with_health_score(self):
        """Build dashboard with health score."""
        snapshot = Snapshot()
        health = HealthScore(
            score=80,
            bottleneck="The link is the limit",
            link_score=75,
            latency_score=85,
            encoder_score=85,
        )
        
        dashboard = DashboardBuilder.build_from_snapshot(snapshot, health)
        
        assert dashboard.health_score is not None
        assert dashboard.health_score.score == 80
        assert dashboard.health_score.bottleneck == "The link is the limit"
    
    def test_build_snapshot_deterministic_order(self):
        """Dashboard built from snapshot has deterministic metric order."""
        snapshot = Snapshot()
        # Add metrics in random order
        snapshot.add_metric(Metric(name="zebra_metric", value=1, status=MetricStatus.OK))
        snapshot.add_metric(Metric(name="apple_metric", value=2, status=MetricStatus.OK))
        snapshot.add_metric(Metric(name="banana_metric", value=3, status=MetricStatus.OK))
        
        dashboard1 = DashboardBuilder.build_from_snapshot(snapshot)
        dashboard2 = DashboardBuilder.build_from_snapshot(snapshot)
        
        # Same order
        assert [r.label for r in dashboard1.rows] == [r.label for r in dashboard2.rows]
        
        # Sorted alphabetically
        assert dashboard1.rows[0].label == "Apple Metric"
        assert dashboard1.rows[1].label == "Banana Metric"
        assert dashboard1.rows[2].label == "Zebra Metric"


class TestDashboardRedactor:
    """Tests for redacting sensitive data."""
    
    def test_redact_ipv4_address(self):
        """Redact IPv4 addresses."""
        text = "iPad IP is 192.168.1.42"
        redacted = DashboardRedactor.redact_text(text, ["ipv4"])
        assert "192.168.1.42" not in redacted
        assert "[REDACTED_IPV4]" in redacted
    
    def test_redact_ipv6_address(self):
        """Redact IPv6 addresses."""
        text = "Link local fe80::1"
        redacted = DashboardRedactor.redact_text(text, ["ipv6"])
        assert "[REDACTED_IPV6]" in redacted
    
    def test_redact_mac_address(self):
        """Redact MAC addresses."""
        text = "BSSID is aa:bb:cc:dd:ee:ff"
        redacted = DashboardRedactor.redact_text(text, ["mac"])
        assert "aa:bb:cc:dd:ee:ff" not in redacted
        assert "[REDACTED_MAC]" in redacted
    
    def test_redact_multiple_patterns(self):
        """Redact multiple patterns in one text."""
        text = "iPad 192.168.1.42 on aa:bb:cc:dd:ee:ff"
        redacted = DashboardRedactor.redact_text(text, ["ipv4", "mac"])
        assert "192.168.1.42" not in redacted
        assert "aa:bb:cc:dd:ee:ff" not in redacted
        assert "[REDACTED_IPV4]" in redacted
        assert "[REDACTED_MAC]" in redacted
    
    def test_redact_text_none(self):
        """Redact returns empty string unchanged."""
        redacted = DashboardRedactor.redact_text("")
        assert redacted == ""
    
    def test_redact_text_no_patterns(self):
        """Redact with no matching patterns."""
        text = "No sensitive data here"
        redacted = DashboardRedactor.redact_text(text, ["ipv4"])
        assert redacted == text
    
    def test_redact_dashboard(self):
        """Redact entire dashboard."""
        dashboard = Dashboard()
        dashboard.add_row(DashboardRow(
            label="iPad IP",
            value="192.168.1.42",
            reason="Connected",
        ))
        dashboard.add_row(DashboardRow(
            label="BSSID",
            value="aa:bb:cc:dd:ee:ff",
            reason="AP MAC address",
        ))
        
        redacted = DashboardRedactor.redact_dashboard(dashboard)
        
        # Check that the original dashboard is unchanged
        assert dashboard.rows[0].value == "192.168.1.42"
        assert dashboard.rows[1].value == "aa:bb:cc:dd:ee:ff"
        
        # Check that redacted version has redacted values
        assert "[REDACTED_IPV4]" in str(redacted.rows[0].value)
        assert "[REDACTED_MAC]" in str(redacted.rows[1].value)
    
    def test_redact_dashboard_preserves_structure(self):
        """Redact preserves dashboard structure."""
        dashboard = Dashboard(
            health_score=HealthScore(
                score=85,
                bottleneck="The link is the limit",
                link_score=85,
                latency_score=85,
                encoder_score=85,
            )
        )
        dashboard.add_row(DashboardRow(
            label="Signal",
            value=-50,
            unit="dBm",
            health=RowHealth.OK,
            reason="Good signal strength",
        ))
        
        redacted = DashboardRedactor.redact_dashboard(dashboard)
        
        # Structure preserved
        assert len(redacted.rows) == 1
        assert redacted.rows[0].label == "Signal"
        assert redacted.rows[0].value == "-50"
        assert redacted.rows[0].unit == "dBm"
        assert redacted.rows[0].health == RowHealth.OK
        assert redacted.health_score.score == 85
    
    def test_redact_realistic_telemetry(self):
        """Redact realistic telemetry data with multiple sensitive fields."""
        dashboard = Dashboard()
        dashboard.add_row(DashboardRow(
            label="Connection",
            value="iPad at 192.168.1.42",
            reason="Connected via aa:bb:cc:dd:ee:ff",
        ))
        dashboard.add_row(DashboardRow(
            label="SSID",
            value="HomeNetwork",
            reason="",
        ))
        
        redacted = DashboardRedactor.redact_dashboard(dashboard)
        
        # Both value and reason should be redacted
        redacted_row0 = redacted.rows[0]
        assert "[REDACTED_IPV4]" in str(redacted_row0.value)
        assert "[REDACTED_MAC]" in redacted_row0.reason
    
    def test_redact_preserves_non_sensitive(self):
        """Redact does not change non-sensitive values."""
        dashboard = Dashboard()
        dashboard.add_row(DashboardRow(
            label="Latency",
            value=45,
            unit="ms",
            reason="Good latency",
        ))
        
        redacted = DashboardRedactor.redact_dashboard(dashboard)
        
        # Non-sensitive data preserved
        assert redacted.rows[0].value == "45"
        assert redacted.rows[0].reason == "Good latency"
        assert redacted.rows[0].unit == "ms"


class TestRedactionCoversWhatActuallyAppears:
    """Redaction has to survive the formats our own tooling prints, not a tidy sample."""

    @pytest.mark.parametrize("text", [
        "SSID: HomeNet",
        "ssid HomeNet",
        "ssid=VexWifi",
        "SSID:\tHomeNet",
    ])
    def test_ssid_is_redacted_in_every_shape_we_print(self, text):
        from app.core.telemetry.dashboard import DashboardRedactor

        out = DashboardRedactor.redact_text(text)
        assert "HomeNet" not in out and "VexWifi" not in out
        assert "[REDACTED_SSID]" in out

    def test_username_is_redacted_when_labelled(self):
        from app.core.telemetry.dashboard import DashboardRedactor

        out = DashboardRedactor.redact_text("ssh user=jayden87@10.0.0.199")
        assert "jayden87" not in out
        assert "[REDACTED_USER]" in out

    def test_ordinary_words_survive(self):
        from app.core.telemetry.dashboard import DashboardRedactor

        text = "the user reported a slow link, userland untouched"
        assert DashboardRedactor.redact_text(text) == text
