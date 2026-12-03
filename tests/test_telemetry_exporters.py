"""Unit tests for telemetry exporters."""

import pytest
from app.core.telemetry.metrics import Metric, MetricStatus, Snapshot
from app.core.telemetry.exporters import SnapshotExporter


class TestRedaction:
    """Tests for redaction functionality."""
    
    def test_redact_ipv4(self):
        """IPv4 addresses are redacted."""
        text = "Connected to 192.168.1.1"
        redacted = SnapshotExporter._redact_ipv4(text)
        assert "192.168.1.1" not in redacted
        assert "X.X.X.X" in redacted
    
    def test_redact_ipv6(self):
        """IPv6 addresses are redacted."""
        text = "IPv6: 2001:db8::1"
        redacted = SnapshotExporter._redact_ipv6(text)
        assert "2001:db8::1" not in redacted
        assert "X:X:X:X:X:X:X:X" in redacted
    
    def test_redact_mac(self):
        """MAC addresses are redacted."""
        text = "MAC: aa:bb:cc:dd:ee:ff"
        redacted = SnapshotExporter._redact_mac(text)
        assert "aa:bb:cc:dd:ee:ff" not in redacted
        assert "XX:XX:XX:XX:XX:XX" in redacted
    
    def test_redact_multiple_ips(self):
        """Multiple IPv4 addresses are all redacted."""
        text = "From 10.0.0.1 to 10.0.0.2"
        redacted = SnapshotExporter._redact_ipv4(text)
        assert "10.0.0.1" not in redacted
        assert "10.0.0.2" not in redacted
        assert redacted.count("X.X.X.X") == 2
    
    def test_redact_value_with_keep_sensitive(self):
        """Redaction is skipped when keep_sensitive=True."""
        text = "IP: 192.168.1.1"
        redacted = SnapshotExporter._redact_value(text, keep_sensitive=True)
        assert redacted == text
        assert "192.168.1.1" in redacted
    
    def test_redact_value_non_string(self):
        """Non-string values pass through redaction unchanged."""
        value = 42
        redacted = SnapshotExporter._redact_value(value, keep_sensitive=False)
        assert redacted == value
    
    def test_redact_value_string_default(self):
        """String values are redacted by default."""
        text = "Connected to 192.168.1.1"
        redacted = SnapshotExporter._redact_value(text, keep_sensitive=False)
        assert "X.X.X.X" in redacted


class TestCSVExport:
    """Tests for CSV export."""
    
    def test_csv_export_empty(self):
        """CSV export of empty snapshot works."""
        snap = Snapshot()
        csv_text = SnapshotExporter.to_csv([snap])
        
        lines = csv_text.strip().split("\n")
        assert len(lines) == 1  # Just header
        assert "timestamp" in lines[0]
    
    def test_csv_export_single_metric(self):
        """CSV export includes metrics."""
        snap = Snapshot()
        metric = Metric(
            name="test_metric",
            value=42,
            unit="units",
            status=MetricStatus.OK,
        )
        snap.add_metric(metric)
        
        csv_text = SnapshotExporter.to_csv([snap])
        
        lines = csv_text.strip().split("\n")
        assert len(lines) == 2  # Header + 1 metric
        assert "test_metric" in csv_text
        assert "42" in csv_text
        assert "units" in csv_text
    
    def test_csv_export_multiple_metrics(self):
        """CSV export handles multiple metrics."""
        snap = Snapshot()
        snap.add_metric(Metric(name="m1", value=1, status=MetricStatus.OK))
        snap.add_metric(Metric(name="m2", value=2, status=MetricStatus.OK))
        
        csv_text = SnapshotExporter.to_csv([snap])
        
        lines = csv_text.strip().split("\n")
        assert len(lines) == 3  # Header + 2 metrics
    
    def test_csv_export_unavailable_metric(self):
        """CSV export includes unavailable metrics with reasons."""
        snap = Snapshot()
        metric = Metric(
            name="missing",
            status=MetricStatus.UNAVAILABLE,
            reason="file not found",
        )
        snap.add_metric(metric)
        
        csv_text = SnapshotExporter.to_csv([snap])
        
        assert "unavailable" in csv_text
        assert "file not found" in csv_text
    
    def test_csv_export_redaction_default(self):
        """CSV export redacts IPs by default."""
        snap = Snapshot()
        metric = Metric(
            name="ip",
            value="192.168.1.1",
            status=MetricStatus.OK,
        )
        snap.add_metric(metric)
        
        csv_text = SnapshotExporter.to_csv([snap], keep_sensitive=False)
        
        assert "192.168.1.1" not in csv_text
        assert "X.X.X.X" in csv_text
    
    def test_csv_export_keep_sensitive(self):
        """CSV export preserves IPs with keep_sensitive=True."""
        snap = Snapshot()
        metric = Metric(
            name="ip",
            value="192.168.1.1",
            status=MetricStatus.OK,
        )
        snap.add_metric(metric)
        
        csv_text = SnapshotExporter.to_csv([snap], keep_sensitive=True)
        
        assert "192.168.1.1" in csv_text


class TestJSONExport:
    """Tests for JSON export."""
    
    def test_json_export_empty(self):
        """JSON export of empty snapshot works."""
        snap = Snapshot()
        json_text = SnapshotExporter.to_json(snap)
        
        import json
        data = json.loads(json_text)
        assert "timestamp" in data
        assert "metrics" in data
        assert len(data["metrics"]) == 0
    
    def test_json_export_single_metric(self):
        """JSON export includes metrics."""
        snap = Snapshot()
        metric = Metric(
            name="test",
            value=42,
            unit="units",
            status=MetricStatus.OK,
        )
        snap.add_metric(metric)
        
        json_text = SnapshotExporter.to_json(snap)
        
        import json
        data = json.loads(json_text)
        assert len(data["metrics"]) == 1
        assert data["metrics"][0]["name"] == "test"
        assert data["metrics"][0]["value"] == 42
    
    def test_json_export_unavailable_metric(self):
        """JSON export includes unavailable metrics."""
        snap = Snapshot()
        metric = Metric(
            name="missing",
            status=MetricStatus.UNAVAILABLE,
            reason="not available",
        )
        snap.add_metric(metric)
        
        json_text = SnapshotExporter.to_json(snap)
        
        import json
        data = json.loads(json_text)
        assert data["metrics"][0]["status"] == "unavailable"
        assert data["metrics"][0]["reason"] == "not available"
    
    def test_json_export_redaction_default(self):
        """JSON export redacts IPs by default."""
        snap = Snapshot()
        metric = Metric(
            name="ip",
            value="192.168.1.1",
            status=MetricStatus.OK,
        )
        snap.add_metric(metric)
        
        json_text = SnapshotExporter.to_json(snap, keep_sensitive=False)
        
        assert "192.168.1.1" not in json_text
        assert "X.X.X.X" in json_text
    
    def test_json_export_keep_sensitive(self):
        """JSON export preserves IPs with keep_sensitive=True."""
        snap = Snapshot()
        metric = Metric(
            name="ip",
            value="192.168.1.1",
            status=MetricStatus.OK,
        )
        snap.add_metric(metric)
        
        json_text = SnapshotExporter.to_json(snap, keep_sensitive=True)
        
        assert "192.168.1.1" in json_text
    
    def test_json_export_pretty_format(self):
        """JSON export can be formatted pretty."""
        snap = Snapshot()
        metric = Metric(name="test", value=1, status=MetricStatus.OK)
        snap.add_metric(metric)
        
        pretty_json = SnapshotExporter.to_json(snap, pretty=True)
        compact_json = SnapshotExporter.to_json(snap, pretty=False)
        
        # Pretty version should have newlines
        assert "\n" in pretty_json
        # Compact version might not (depending on content)
        assert len(pretty_json) >= len(compact_json)


class TestDictExport:
    """Tests for dictionary export."""
    
    def test_dict_export_empty(self):
        """Dict export of empty snapshot works."""
        snap = Snapshot()
        data = SnapshotExporter.to_dict(snap)
        
        assert "timestamp" in data
        assert "metrics" in data
        assert len(data["metrics"]) == 0
    
    def test_dict_export_with_metrics(self):
        """Dict export includes metrics."""
        snap = Snapshot()
        metric = Metric(name="test", value=42, unit="u", status=MetricStatus.OK)
        snap.add_metric(metric)
        
        data = SnapshotExporter.to_dict(snap)
        
        assert len(data["metrics"]) == 1
        assert data["metrics"][0]["name"] == "test"
        assert data["metrics"][0]["value"] == 42
    
    def test_dict_export_redaction(self):
        """Dict export redacts by default."""
        snap = Snapshot()
        metric = Metric(
            name="ip",
            value="192.168.1.1",
            status=MetricStatus.OK,
        )
        snap.add_metric(metric)
        
        data = SnapshotExporter.to_dict(snap, keep_sensitive=False)
        
        assert data["metrics"][0]["value"] == "X.X.X.X"
    
    def test_dict_export_keep_sensitive(self):
        """Dict export preserves data with keep_sensitive=True."""
        snap = Snapshot()
        metric = Metric(
            name="ip",
            value="192.168.1.1",
            status=MetricStatus.OK,
        )
        snap.add_metric(metric)
        
        data = SnapshotExporter.to_dict(snap, keep_sensitive=True)
        
        assert data["metrics"][0]["value"] == "192.168.1.1"
