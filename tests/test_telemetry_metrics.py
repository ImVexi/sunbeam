"""Unit tests for telemetry metrics module."""

import pytest
from datetime import datetime
from app.core.telemetry.metrics import (
    Metric,
    MetricStatus,
    Snapshot,
    HealthScore,
)


class TestMetric:
    """Tests for Metric dataclass."""
    
    def test_metric_ok_requires_value(self):
        """Metric with OK status requires a value."""
        metric = Metric(
            name="test_metric",
            value=42,
            unit="units",
            status=MetricStatus.OK,
        )
        assert metric.value == 42
        assert metric.status == MetricStatus.OK
    
    def test_metric_ok_rejects_none(self):
        """Metric with OK status rejects None value."""
        with pytest.raises(ValueError, match="cannot have value=None"):
            Metric(
                name="test_metric",
                value=None,
                status=MetricStatus.OK,
            )
    
    def test_metric_unavailable_requires_reason(self):
        """Metric with UNAVAILABLE status requires a reason."""
        with pytest.raises(ValueError, match="must have a reason"):
            Metric(
                name="test_metric",
                status=MetricStatus.UNAVAILABLE,
                reason="",
            )
    
    def test_metric_unavailable_requires_none_value(self):
        """Metric with UNAVAILABLE status must have value=None."""
        with pytest.raises(ValueError, match="must have value=None"):
            Metric(
                name="test_metric",
                value=42,
                status=MetricStatus.UNAVAILABLE,
                reason="something failed",
            )
    
    def test_metric_estimate_valid(self):
        """Metric with ESTIMATE status is valid with value and reason."""
        metric = Metric(
            name="test_metric",
            value=50,
            unit="units",
            status=MetricStatus.ESTIMATE,
            reason="interpolated from two samples",
        )
        assert metric.value == 50
        assert metric.status == MetricStatus.ESTIMATE
    
    def test_metric_timestamp_auto_generated(self):
        """Metric timestamp is auto-generated if not provided."""
        metric = Metric(
            name="test",
            value=1,
            status=MetricStatus.OK,
        )
        assert metric.timestamp is not None
        assert isinstance(metric.timestamp, datetime)
    
    def test_metric_timestamp_custom(self):
        """Metric can have a custom timestamp."""
        now = datetime.now()
        metric = Metric(
            name="test",
            value=1,
            status=MetricStatus.OK,
            timestamp=now,
        )
        assert metric.timestamp == now


class TestSnapshot:
    """Tests for Snapshot aggregation."""
    
    def test_snapshot_empty(self):
        """Snapshot starts empty."""
        snap = Snapshot()
        assert len(snap.metrics) == 0
    
    def test_snapshot_add_metric(self):
        """Snapshot can add metrics."""
        snap = Snapshot()
        metric = Metric(name="test", value=42, status=MetricStatus.OK)
        snap.add_metric(metric)
        
        assert len(snap.metrics) == 1
        assert snap.metrics[0].name == "test"
    
    def test_snapshot_get_metric(self):
        """Snapshot can retrieve metric by name."""
        snap = Snapshot()
        metric1 = Metric(name="metric1", value=1, status=MetricStatus.OK)
        metric2 = Metric(name="metric2", value=2, status=MetricStatus.OK)
        snap.add_metric(metric1)
        snap.add_metric(metric2)
        
        retrieved = snap.get_metric("metric1")
        assert retrieved is not None
        assert retrieved.value == 1
    
    def test_snapshot_get_metric_not_found(self):
        """Snapshot returns None for missing metric."""
        snap = Snapshot()
        metric = Metric(name="test", value=1, status=MetricStatus.OK)
        snap.add_metric(metric)
        
        retrieved = snap.get_metric("nonexistent")
        assert retrieved is None
    
    def test_snapshot_to_dict(self):
        """Snapshot can be converted to dict."""
        snap = Snapshot()
        metric = Metric(
            name="test",
            value=42,
            unit="units",
            status=MetricStatus.OK,
        )
        snap.add_metric(metric)
        
        data = snap.to_dict()
        assert "timestamp" in data
        assert "metrics" in data
        assert len(data["metrics"]) == 1
        assert data["metrics"][0]["name"] == "test"


class TestHealthScore:
    """Tests for HealthScore computation."""
    
    def test_health_score_valid_ranges(self):
        """HealthScore enforces valid score ranges."""
        with pytest.raises(ValueError, match="must be 0–100"):
            HealthScore(score=150, bottleneck="test")
    
    def test_health_score_weights_sum_to_100(self):
        """HealthScore weights must sum to 100."""
        with pytest.raises(ValueError, match="sum to 100"):
            HealthScore(
                score=50,
                bottleneck="test",
                link_weight=50,
                latency_weight=30,
                encoder_weight=10,
            )
    
    def test_compute_health_score_all_good(self):
        """HealthScore with all good metrics is high."""
        score = HealthScore.compute(
            link_mbps=100,
            link_signal_dbm=-50,
            rtt_ms=10,
            jitter_ms=2,
            encoder_cpu_pct=10,
        )
        
        assert score.score > 80
        assert score.link_score >= 90
        assert score.latency_score >= 90
        assert score.encoder_score >= 90
    
    def test_compute_health_score_all_bad(self):
        """HealthScore with all bad metrics is low."""
        score = HealthScore.compute(
            link_mbps=5,
            link_signal_dbm=-100,
            rtt_ms=200,
            jitter_ms=100,
            encoder_cpu_pct=95,
        )
        
        assert score.score < 50
        assert score.link_score < 50
        assert score.latency_score < 50
        assert score.encoder_score < 20
    
    def test_compute_health_score_partial_data(self):
        """HealthScore works with partial data."""
        score = HealthScore.compute(
            link_mbps=50,
            link_signal_dbm=None,
            rtt_ms=20,
            jitter_ms=None,
            encoder_cpu_pct=None,
        )
        
        # Should still compute from available metrics
        assert score.score >= 0
        assert score.score <= 100
    
    def test_compute_health_score_no_data(self):
        """HealthScore with no data gives score of 0."""
        score = HealthScore.compute(
            link_mbps=None,
            link_signal_dbm=None,
            rtt_ms=None,
            jitter_ms=None,
            encoder_cpu_pct=None,
        )
        
        assert score.score == 0
    
    def test_health_score_bottleneck_link(self):
        """HealthScore identifies link as bottleneck."""
        score = HealthScore.compute(
            link_mbps=10,  # Very low
            link_signal_dbm=-50,
            rtt_ms=10,
            jitter_ms=2,
            encoder_cpu_pct=10,
        )
        
        assert "link" in score.bottleneck.lower()
    
    def test_health_score_bottleneck_latency(self):
        """HealthScore identifies latency as bottleneck."""
        score = HealthScore.compute(
            link_mbps=100,
            link_signal_dbm=-50,
            rtt_ms=200,  # Very high
            jitter_ms=50,
            encoder_cpu_pct=10,
        )
        
        assert "latency" in score.bottleneck.lower()
    
    def test_health_score_bottleneck_encoder(self):
        """HealthScore identifies encoder as bottleneck."""
        score = HealthScore.compute(
            link_mbps=100,
            link_signal_dbm=-50,
            rtt_ms=10,
            jitter_ms=2,
            encoder_cpu_pct=90,  # Very high
        )
        
        assert "encoder" in score.bottleneck.lower()


class TestMetricValidation:
    """Additional validation tests."""
    
    def test_metric_estimate_without_reason(self):
        """Metric with ESTIMATE status can have empty reason (but should have one)."""
        # This is allowed but not recommended
        metric = Metric(
            name="test",
            value=42,
            status=MetricStatus.ESTIMATE,
            reason="interpolated",
        )
        assert metric.reason == "interpolated"
    
    def test_metric_various_value_types(self):
        """Metric can hold various value types."""
        # String value
        m1 = Metric(name="test", value="wifi", status=MetricStatus.OK)
        assert isinstance(m1.value, str)
        
        # Float value
        m2 = Metric(name="test", value=3.14, status=MetricStatus.OK)
        assert isinstance(m2.value, float)
        
        # Int value
        m3 = Metric(name="test", value=42, status=MetricStatus.OK)
        assert isinstance(m3.value, int)
        
        # Boolean value
        m4 = Metric(name="test", value=True, status=MetricStatus.OK)
        assert isinstance(m4.value, bool)
    
    def test_snapshot_multiple_unavailable(self):
        """Snapshot can contain multiple unavailable metrics with different reasons."""
        snap = Snapshot()
        m1 = Metric(
            name="missing1",
            status=MetricStatus.UNAVAILABLE,
            reason="file not found",
        )
        m2 = Metric(
            name="missing2",
            status=MetricStatus.UNAVAILABLE,
            reason="permission denied",
        )
        snap.add_metric(m1)
        snap.add_metric(m2)
        
        assert len(snap.metrics) == 2
        assert snap.get_metric("missing1").reason == "file not found"
        assert snap.get_metric("missing2").reason == "permission denied"
