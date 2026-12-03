"""Hermetic tests for per-interface local-link throughput measurement.

Tests the ThroughputCollector which measures actual data rates flowing through
the active link by reading /sys/class/net interface byte counters over measured
intervals, using monotonic clock.
"""

import pytest
from types import SimpleNamespace
from app.core.telemetry.collectors.throughput import (
    ThroughputCollector,
)
from app.core.telemetry.metrics import MetricStatus


class MockReadPath:
    """Helper to mock /sys/class/net reads with controlled state."""
    
    def __init__(self):
        self.call_count = 0
        self.rx_bytes = "0"
        self.tx_bytes = "0"
    
    def __call__(self, path):
        self.call_count += 1
        if "rx_bytes" in path:
            return self.rx_bytes
        if "tx_bytes" in path:
            return self.tx_bytes
        return ""


class MockTime:
    """Helper to mock time.monotonic() with controlled progression."""
    
    def __init__(self):
        self.call_count = 0
        self.times = [0.0]
    
    def __call__(self):
        result = self.times[min(self.call_count, len(self.times) - 1)]
        self.call_count += 1
        return result
    
    def set_times(self, times):
        """Set the sequence of time values to return."""
        self.times = times


class TestThroughputCollectorBasics:
    """Test basic initialization and behavior."""
    
    def test_collector_initializes_with_interface_name(self):
        """Collector stores interface name and can be queried."""
        collector = ThroughputCollector("eth0")
        assert collector.interface == "eth0"
    
    def test_collector_accepts_injected_read_path(self):
        """Collector uses injected file reader."""
        read_path = MockReadPath()
        read_path.rx_bytes = "1000"
        read_path.tx_bytes = "2000"
        
        collector = ThroughputCollector("eth0", read_path=read_path)
        metrics = collector.collect()
        
        # First collection should return warming up
        assert len(metrics) == 3
        assert all(m.status == MetricStatus.UNAVAILABLE for m in metrics)
        assert all("warming up" in m.reason for m in metrics)
    
    def test_collector_accepts_injected_time(self):
        """Collector uses injected clock."""
        read_path = MockReadPath()
        read_path.rx_bytes = "1000"
        read_path.tx_bytes = "2000"
        
        time_now = MockTime()
        time_now.set_times([0.0, 1.5])
        
        collector = ThroughputCollector("eth0", read_path=read_path, time_now=time_now)
        
        # First collection: warming up
        metrics1 = collector.collect()
        assert all(m.status == MetricStatus.UNAVAILABLE for m in metrics1)
        
        # Second collection: should compute rate
        metrics2 = collector.collect()
        assert len(metrics2) == 3
        rx_metric = next(m for m in metrics2 if "rx_bps" in m.name)
        assert rx_metric.status == MetricStatus.OK
        assert rx_metric.value is not None


class TestFirstCollection:
    """Test warming up behavior on first sample."""
    
    def test_first_collection_rx_unavailable_with_reason(self):
        """First RX collection returns unavailable with 'warming up' reason."""
        read_path = MockReadPath()
        read_path.rx_bytes = "1000"
        read_path.tx_bytes = "2000"
        
        collector = ThroughputCollector("eth0", read_path=read_path)
        metrics = collector.collect()
        
        rx_metric = next(m for m in metrics if m.name == "local_link_rx_bps")
        assert rx_metric.status == MetricStatus.UNAVAILABLE
        assert rx_metric.reason == "warming up"
        assert rx_metric.value is None
    
    def test_first_collection_tx_unavailable_with_reason(self):
        """First TX collection returns unavailable with 'warming up' reason."""
        read_path = MockReadPath()
        read_path.rx_bytes = "1000"
        read_path.tx_bytes = "2000"
        
        collector = ThroughputCollector("eth0", read_path=read_path)
        metrics = collector.collect()
        
        tx_metric = next(m for m in metrics if m.name == "local_link_tx_bps")
        assert tx_metric.status == MetricStatus.UNAVAILABLE
        assert tx_metric.reason == "warming up"
        assert tx_metric.value is None
    
    def test_first_collection_never_returns_zero(self):
        """First collection never returns 0 bps; always null with reason."""
        read_path = MockReadPath()
        read_path.rx_bytes = "0"
        read_path.tx_bytes = "0"
        
        collector = ThroughputCollector("eth0", read_path=read_path)
        metrics = collector.collect()
        
        for metric in metrics:
            assert metric.value is None, f"{metric.name} should be None on first collection"
            assert metric.status == MetricStatus.UNAVAILABLE


class TestRateComputation:
    """Test that rates are computed correctly from counter deltas."""
    
    def test_rate_computed_from_rx_delta_over_interval(self):
        """RX rate = (byte_delta * 8) / elapsed_seconds."""
        read_path = MockReadPath()
        time_now = MockTime()
        time_now.set_times([0.0, 2.0, 2.0])  # First two calls for first collect, next for second
        
        collector = ThroughputCollector("eth0", read_path=read_path, time_now=time_now)
        
        # First collection: warming up
        read_path.rx_bytes = "1000"
        read_path.tx_bytes = "0"
        metrics1 = collector.collect()
        assert all(m.status == MetricStatus.UNAVAILABLE for m in metrics1)
        
        # Second collection: should compute rate
        read_path.rx_bytes = "9000"  # Delta: 8000 bytes
        read_path.tx_bytes = "0"
        metrics2 = collector.collect()
        
        rx_metric = next(m for m in metrics2 if m.name == "local_link_rx_bps")
        # Expected: (8000 bytes * 8) / 2 seconds = 32000 bps
        assert rx_metric.status == MetricStatus.OK
        assert rx_metric.value == round(32000.0, 2)
    
    def test_rate_computed_from_tx_delta_over_interval(self):
        """TX rate = (byte_delta * 8) / elapsed_seconds."""
        read_path = MockReadPath()
        time_now = MockTime()
        time_now.set_times([0.0, 0.5, 0.5])  # 0.5 second interval
        
        collector = ThroughputCollector("eth0", read_path=read_path, time_now=time_now)
        
        # First collection: warming up
        read_path.rx_bytes = "0"
        read_path.tx_bytes = "2000"
        metrics1 = collector.collect()
        
        # Second collection: should compute rate
        read_path.rx_bytes = "0"
        read_path.tx_bytes = "2500"  # Delta: 500 bytes
        metrics2 = collector.collect()
        
        tx_metric = next(m for m in metrics2 if m.name == "local_link_tx_bps")
        # Expected: (500 bytes * 8) / 0.5 seconds = 8000 bps
        assert tx_metric.status == MetricStatus.OK
        assert tx_metric.value == round(8000.0, 2)
    
    def test_zero_rate_when_no_traffic(self):
        """When counters don't change, rate is 0, not null."""
        read_path = MockReadPath()
        time_now = MockTime()
        time_now.set_times([0.0, 1.0, 1.0])
        
        collector = ThroughputCollector("eth0", read_path=read_path, time_now=time_now)
        
        # First collection: warming up
        read_path.rx_bytes = "5000"
        read_path.tx_bytes = "10000"
        metrics1 = collector.collect()
        
        # Second collection with same counters (no traffic)
        read_path.rx_bytes = "5000"
        read_path.tx_bytes = "10000"
        metrics2 = collector.collect()
        
        rx_metric = next(m for m in metrics2 if m.name == "local_link_rx_bps")
        tx_metric = next(m for m in metrics2 if m.name == "local_link_tx_bps")
        
        # Zero traffic should give 0, not null
        assert rx_metric.status == MetricStatus.OK
        assert rx_metric.value == 0.0
        assert tx_metric.status == MetricStatus.OK
        assert tx_metric.value == 0.0


class TestCounterReset:
    """Test detection and handling of interface counter resets."""
    
    def test_rx_counter_reset_detected(self):
        """When RX bytes decrease, counter reset is detected."""
        read_path = MockReadPath()
        time_now = MockTime()
        time_now.set_times([0.0, 1.0, 1.0])
        
        collector = ThroughputCollector("eth0", read_path=read_path, time_now=time_now)
        
        # First collection: warming up
        read_path.rx_bytes = "5000"
        read_path.tx_bytes = "0"
        metrics1 = collector.collect()
        
        # Second collection: RX decreased (reset!)
        read_path.rx_bytes = "4000"
        read_path.tx_bytes = "0"
        metrics2 = collector.collect()
        
        rx_metric = next(m for m in metrics2 if m.name == "local_link_rx_bps")
        assert rx_metric.status == MetricStatus.UNAVAILABLE
        assert "counter reset" in rx_metric.reason
        assert rx_metric.value is None
    
    def test_tx_counter_reset_detected(self):
        """When TX bytes decrease, counter reset is detected."""
        read_path = MockReadPath()
        time_now = MockTime()
        time_now.set_times([0.0, 1.0, 1.0])
        
        collector = ThroughputCollector("eth0", read_path=read_path, time_now=time_now)
        
        # First collection: warming up
        read_path.rx_bytes = "0"
        read_path.tx_bytes = "10000"
        metrics1 = collector.collect()
        
        # Second collection: TX decreased (reset!)
        read_path.rx_bytes = "0"
        read_path.tx_bytes = "9000"
        metrics2 = collector.collect()
        
        tx_metric = next(m for m in metrics2 if m.name == "local_link_tx_bps")
        assert tx_metric.status == MetricStatus.UNAVAILABLE
        assert "counter reset" in tx_metric.reason
        assert tx_metric.value is None
    
    def test_both_counters_reset_detected(self):
        """When both RX and TX decrease, both resets are detected."""
        read_path = MockReadPath()
        time_now = MockTime()
        time_now.set_times([0.0, 1.0, 1.0])
        
        collector = ThroughputCollector("eth0", read_path=read_path, time_now=time_now)
        
        # First collection: warming up
        read_path.rx_bytes = "1000"
        read_path.tx_bytes = "2000"
        metrics1 = collector.collect()
        
        # Second collection: both decreased (reset!)
        read_path.rx_bytes = "500"
        read_path.tx_bytes = "1500"
        metrics2 = collector.collect()
        
        rx_metric = next(m for m in metrics2 if m.name == "local_link_rx_bps")
        tx_metric = next(m for m in metrics2 if m.name == "local_link_tx_bps")
        
        assert rx_metric.status == MetricStatus.UNAVAILABLE
        assert tx_metric.status == MetricStatus.UNAVAILABLE
        assert "reset" in rx_metric.reason.lower()


class TestUnreadableCounters:
    """Test handling of missing or unreadable interface counters."""
    
    def test_missing_rx_bytes_file_returns_unavailable(self):
        """When /sys/class/net/.../rx_bytes is missing, return unavailable."""
        read_path = MockReadPath()
        read_path.rx_bytes = ""  # Unreadable
        read_path.tx_bytes = "1000"
        
        collector = ThroughputCollector("eth0", read_path=read_path)
        metrics = collector.collect()
        
        rx_metric = next(m for m in metrics if m.name == "local_link_rx_bps")
        assert rx_metric.status == MetricStatus.UNAVAILABLE
        assert rx_metric.value is None
    
    def test_missing_tx_bytes_file_returns_unavailable(self):
        """When /sys/class/net/.../tx_bytes is missing, return unavailable."""
        read_path = MockReadPath()
        read_path.rx_bytes = "1000"
        read_path.tx_bytes = ""  # Unreadable
        
        collector = ThroughputCollector("eth0", read_path=read_path)
        metrics = collector.collect()
        
        tx_metric = next(m for m in metrics if m.name == "local_link_tx_bps")
        assert tx_metric.status == MetricStatus.UNAVAILABLE
        assert tx_metric.value is None
    
    def test_malformed_counter_value_returns_unavailable(self):
        """When counter file contains non-numeric data, return unavailable."""
        read_path = MockReadPath()
        read_path.rx_bytes = "not-a-number"
        read_path.tx_bytes = "2000"
        
        collector = ThroughputCollector("eth0", read_path=read_path)
        metrics = collector.collect()
        
        rx_metric = next(m for m in metrics if m.name == "local_link_rx_bps")
        assert rx_metric.status == MetricStatus.UNAVAILABLE
        assert rx_metric.value is None


class TestMultipleInterfaces:
    """Test that multiple interfaces can be tracked independently."""
    
    def test_two_collectors_track_independently(self):
        """Two collectors on different interfaces don't interfere."""
        time_now = MockTime()
        time_now.set_times([0.0, 0.0, 1.0, 1.0])
        
        read_path_eth0 = MockReadPath()
        read_path_eth0.rx_bytes = "1000"
        read_path_eth0.tx_bytes = "2000"
        
        read_path_eth1 = MockReadPath()
        read_path_eth1.rx_bytes = "3000"
        read_path_eth1.tx_bytes = "4000"
        
        collector_eth0 = ThroughputCollector("eth0", read_path=read_path_eth0, time_now=time_now)
        collector_eth1 = ThroughputCollector("eth1", read_path=read_path_eth1, time_now=time_now)
        
        # First collections (warming up)
        metrics_eth0_1 = collector_eth0.collect()
        metrics_eth1_1 = collector_eth1.collect()
        
        # Verify they're independent (warming up for both)
        assert all(m.status == MetricStatus.UNAVAILABLE for m in metrics_eth0_1)
        assert all(m.status == MetricStatus.UNAVAILABLE for m in metrics_eth1_1)


class TestIntervalMeasurement:
    """Test that intervals are correctly measured and reported."""
    
    def test_interval_returned_in_metrics(self):
        """Interval in ms is returned as a metric."""
        read_path = MockReadPath()
        read_path.rx_bytes = "1000"
        read_path.tx_bytes = "2000"
        
        time_now = MockTime()
        time_now.set_times([0.0, 1.5, 1.5])  # 1.5 seconds
        
        collector = ThroughputCollector("eth0", read_path=read_path, time_now=time_now)
        
        metrics1 = collector.collect()  # Warming up
        
        read_path.rx_bytes = "5000"
        read_path.tx_bytes = "6000"
        metrics2 = collector.collect()  # Should have interval
        
        interval_metric = next(m for m in metrics2 if m.name == "local_link_interval_ms")
        assert interval_metric.status == MetricStatus.OK
        assert interval_metric.value == round(1500.0, 1)  # 1.5 seconds = 1500 ms
    
    def test_very_short_interval_returns_unavailable(self):
        """When interval <= 0, return unavailable."""
        read_path = MockReadPath()
        read_path.rx_bytes = "1000"
        read_path.tx_bytes = "2000"
        
        time_now = MockTime()
        time_now.set_times([1.0, 1.0, 1.0])  # Same time!
        
        collector = ThroughputCollector("eth0", read_path=read_path, time_now=time_now)
        
        metrics1 = collector.collect()  # Warming up
        
        read_path.rx_bytes = "5000"
        read_path.tx_bytes = "6000"
        metrics2 = collector.collect()  # Should have no interval
        
        interval_metric = next(m for m in metrics2 if m.name == "local_link_interval_ms")
        assert interval_metric.status == MetricStatus.UNAVAILABLE
        assert "interval too short" in interval_metric.reason


class TestResume:
    """Test that collectors can recover and continue after reset."""
    
    def test_collection_resumes_after_counter_reset(self):
        """After a counter reset, next collection should resume normally."""
        read_path = MockReadPath()
        time_now = MockTime()
        time_now.set_times([0.0, 1.0, 1.0, 2.0, 2.0])
        
        collector = ThroughputCollector("eth0", read_path=read_path, time_now=time_now)
        
        # Collection 1: warming up
        read_path.rx_bytes = "1000"
        read_path.tx_bytes = "0"
        metrics1 = collector.collect()
        assert all(m.status == MetricStatus.UNAVAILABLE for m in metrics1)
        
        # Collection 2: normal rate
        read_path.rx_bytes = "5000"
        read_path.tx_bytes = "0"
        metrics2 = collector.collect()
        rx_metric = next(m for m in metrics2 if m.name == "local_link_rx_bps")
        assert rx_metric.status == MetricStatus.OK  # Rate computed
        
        # Collection 3: counter reset (5000 -> 100)
        read_path.rx_bytes = "100"
        read_path.tx_bytes = "0"
        metrics3 = collector.collect()
        rx_metric = next(m for m in metrics3 if m.name == "local_link_rx_bps")
        assert rx_metric.status == MetricStatus.UNAVAILABLE
        assert "counter reset" in rx_metric.reason
        
        # Collection 4: recovery (100 -> 600)
        read_path.rx_bytes = "600"
        read_path.tx_bytes = "0"
        metrics4 = collector.collect()
        rx_metric = next(m for m in metrics4 if m.name == "local_link_rx_bps")
        # (500 * 8) / 1.0 = 4000 bps
        assert rx_metric.status == MetricStatus.OK
        assert rx_metric.value == round(4000.0, 2)


class TestPayloadStructure:
    """Test that returned metrics have correct structure."""
    
    def test_payload_includes_rx_tx_interval_metrics(self):
        """Payload always includes rx, tx, and interval metrics."""
        read_path = MockReadPath()
        read_path.rx_bytes = "0"
        read_path.tx_bytes = "0"
        
        collector = ThroughputCollector("eth0", read_path=read_path)
        metrics = collector.collect()
        
        metric_names = {m.name for m in metrics}
        assert "local_link_rx_bps" in metric_names
        assert "local_link_tx_bps" in metric_names
        assert "local_link_interval_ms" in metric_names
    
    def test_metrics_have_correct_units(self):
        """Metrics report correct units (bps for rates, ms for interval)."""
        read_path = MockReadPath()
        read_path.rx_bytes = "0"
        read_path.tx_bytes = "0"
        
        collector = ThroughputCollector("eth0", read_path=read_path)
        metrics = collector.collect()
        
        for metric in metrics:
            if "bps" in metric.name:
                assert metric.unit == "bps"
            elif "interval" in metric.name:
                assert metric.unit == "ms"
    
    def test_unavailable_metrics_include_reason(self):
        """Unavailable metrics always include a reason string."""
        read_path = MockReadPath()
        read_path.rx_bytes = ""  # Unreadable
        read_path.tx_bytes = ""
        
        collector = ThroughputCollector("eth0", read_path=read_path)
        metrics = collector.collect()
        
        for metric in metrics:
            if metric.status == MetricStatus.UNAVAILABLE:
                assert len(metric.reason) > 0, f"{metric.name} has no reason"
                assert metric.value is None, f"{metric.name} should have value=None"
