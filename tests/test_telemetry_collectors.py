"""Unit tests for telemetry collectors."""

import pytest
from app.core.telemetry.collectors.link import (
    parse_iw_link,
    parse_iw_station_dump,
    parse_iw_info,
)
from app.core.telemetry.collectors.traffic import (
    TrafficCollector,
    parse_proc_net_dev,
)
from app.core.telemetry.collectors.latency import LatencyCollector
from app.core.telemetry.collectors.laptop import (
    LaptopCollector,
    parse_proc_stat,
    parse_proc_meminfo,
)
from app.core.telemetry.collectors.stream import (
    StreamCollector,
    parse_sunshine_log_line,
)
from app.core.telemetry.metrics import MetricStatus


class TestLinkParsers:
    """Tests for link parsing functions."""
    
    def test_parse_iw_link_connected(self):
        """Parse connected WiFi link."""
        output = """Connected to aa:bb:cc:dd:ee:ff (on wlan0)
	SSID: TestNetwork
	freq: 5000
	signal: -45 dBm
	tx bitrate: 72.2 MBit/s
"""
        result = parse_iw_link(output, "wlan0")
        
        assert result["connected"] is True
        assert result["ssid"] == "TestNetwork"
        assert result["signal_dbm"] == -45
        assert result["bssid"] == "aa:bb:cc:dd:ee:ff"
    
    def test_parse_iw_link_not_connected(self):
        """Parse disconnected WiFi link."""
        output = "Not connected."
        result = parse_iw_link(output, "wlan0")
        
        assert result["connected"] is False
        assert result["ssid"] is None
    
    def test_parse_iw_station_dump(self):
        """Parse station dump output."""
        output = """Station aa:bb:cc:dd:ee:ff (on wlan0)
	inactive time:	1234 ms
	rx bytes:	1024000
	rx packets:	5000
	tx bytes:	512000
	tx packets:	3000
	tx retries:	42
	tx failed:	2
	signal:	-45 dBm
	noise:	-85 dBm [-85] dBm
	tx bitrate:	72.2 Mbit/s
	rx bitrate:	58.5 Mbit/s
	retries:	120
"""
        result = parse_iw_station_dump(output)
        
        assert result["signal_dbm"] == -45
        assert result["noise_dbm"] == -85
        assert result["tx_bitrate_mbps"] == 72.2
        assert result["rx_bitrate_mbps"] == 58.5
        assert result["retries"] == 120
    
    def test_parse_iw_info(self):
        """Parse iw info output."""
        output = """phy#0
	name	wlan0
	type	managed
	channel 36 (5180 MHz), width: 80 MHz
	txpower 20.00 dBm
"""
        result = parse_iw_info(output)
        
        assert result["channel"] == 36
        assert result["band"] == "5 GHz"
        assert result["width"] == 80
    
    def test_parse_iw_info_24ghz(self):
        """Parse 2.4 GHz channel info."""
        output = "channel 1 (2412 MHz), width: 20 MHz"
        result = parse_iw_info(output)
        
        assert result["channel"] == 1
        assert result["band"] == "2.4 GHz"


class TestTrafficParsers:
    """Tests for traffic parsing."""
    
    def test_parse_proc_net_dev_valid(self):
        """Parse /proc/net/dev with valid interface."""
        output = """Inter-|   Receive                                                |  Transmit
 face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls carrier compressed
    lo: 1024000  10000    0    0    0     0          0         0  1024000  10000    0    0    0     0       0          0
  wlan0: 5000000  25000    0   10    0     0          0         0  2000000  15000    5    0    0     0       0          0
"""
        result = parse_proc_net_dev(output, "wlan0")
        
        assert result is not None
        assert result.rx_bytes == 5000000
        assert result.tx_bytes == 2000000
        assert result.rx_errors == 0
        assert result.tx_errors == 5
        assert result.rx_dropped == 10
        assert result.tx_dropped == 0
    
    def test_parse_proc_net_dev_not_found(self):
        """Parse /proc/net/dev with missing interface."""
        output = "lo: 1024 10000 0 0"
        result = parse_proc_net_dev(output, "eth0")
        
        assert result is None
    
    def test_parse_proc_net_dev_malformed(self):
        """Parse malformed /proc/net/dev."""
        output = "wlan0: not_a_number"
        result = parse_proc_net_dev(output, "wlan0")
        
        assert result is None


class TestLatencyCollector:
    """Tests for latency collector."""
    
    def test_latency_collector_add_samples(self):
        """Latency collector accumulates samples."""
        collector = LatencyCollector()
        
        collector.add_sample(10.0)
        collector.add_sample(12.0)
        collector.add_sample(11.0)
        
        metrics = collector.collect()
        
        # Should have metrics for min, max, avg
        min_metric = next((m for m in metrics if m.name == "latency_rtt_min_ms"), None)
        max_metric = next((m for m in metrics if m.name == "latency_rtt_max_ms"), None)
        avg_metric = next((m for m in metrics if m.name == "latency_rtt_avg_ms"), None)
        
        assert min_metric is not None
        assert min_metric.value == 10.0
        assert max_metric is not None
        assert max_metric.value == 12.0
        assert avg_metric is not None
    
    def test_latency_collector_jitter(self):
        """Latency collector computes jitter."""
        collector = LatencyCollector()
        
        collector.add_sample(10.0)
        collector.add_sample(20.0)
        collector.add_sample(15.0)
        
        metrics = collector.collect()
        jitter_metric = next((m for m in metrics if m.name == "latency_jitter_ms"), None)
        
        assert jitter_metric is not None
        assert jitter_metric.status == MetricStatus.OK
        # Jitter should be (10 + 5) / 2 = 7.5
        assert jitter_metric.value == pytest.approx(7.5)
    
    def test_latency_collector_spike_detection(self):
        """Latency collector detects spikes."""
        collector = LatencyCollector(spike_threshold_ms=50)
        
        collector.add_sample(10.0)
        collector.add_sample(20.0)
        collector.add_sample(100.0)  # Spike
        collector.add_sample(15.0)
        
        metrics = collector.collect()
        spike_metric = next((m for m in metrics if m.name == "latency_spike_count"), None)
        
        assert spike_metric is not None
        assert spike_metric.value == 1
    
    def test_latency_collector_no_samples(self):
        """Latency collector with no samples returns unavailable."""
        collector = LatencyCollector()
        metrics = collector.collect()
        
        min_metric = next((m for m in metrics if m.name == "latency_rtt_min_ms"), None)
        assert min_metric is not None
        assert min_metric.status == MetricStatus.UNAVAILABLE


class TestLaptopParsers:
    """Tests for laptop system parsers."""
    
    def test_parse_proc_stat(self):
        """Parse /proc/stat for CPU times."""
        output = """cpu  1234 56 7890 1234567 100 0 0 0
cpu0 1234 56 7890 1234567 100 0 0 0
intr 123456 100 50 0
"""
        result = parse_proc_stat(output)
        
        assert result is not None
        assert result[0] == 1234  # user
        assert result[1] == 56    # nice
        assert result[2] == 7890  # system
        assert result[3] == 1234567  # idle
    
    def test_parse_proc_stat_invalid(self):
        """Parse invalid /proc/stat."""
        output = "cpu invalid data"
        result = parse_proc_stat(output)
        
        assert result is None
    
    def test_parse_proc_meminfo(self):
        """Parse /proc/meminfo."""
        output = """MemTotal:        8192000 kB
MemFree:         4096000 kB
MemAvailable:    5120000 kB
Buffers:         512000 kB
Cached:          1024000 kB
SwapTotal:       2097152 kB
SwapFree:        2097152 kB
"""
        result = parse_proc_meminfo(output)
        
        assert result["MemTotal"] == 8192000
        assert result["MemFree"] == 4096000
        assert result["MemAvailable"] == 5120000
        assert result["Buffers"] == 512000
        assert result["Cached"] == 1024000


class TestStreamCollector:
    """Tests for stream metric collection."""
    
    def test_parse_sunshine_log_encoder(self):
        """Parse encoder from a real session-start line."""
        result = parse_sunshine_log_line("Info: Creating encoder [hevc_vaapi]")

        assert result["encoder"] == "hevc_vaapi"

    def test_parse_sunshine_log_probe_encoder(self):
        result = parse_sunshine_log_line("Info: Found HEVC encoder: hevc_vaapi [vaapi]")

        assert result["encoder"] == "hevc_vaapi"

    def test_parse_sunshine_log_resolution(self):
        """Resolution is logged without an @fps suffix on this build."""
        result = parse_sunshine_log_line("[2026-12-06 04:15:53.786]: Info: [wayland] Resolution: 2360x1640")

        assert result["resolution"] == "2360x1640"
        assert result["fps_target"] is None

    def test_parse_pipewire_negotiated_resolution(self):
        result = parse_sunshine_log_line("Info: [pipewire] Using negotiated Resolution: 1920x1200")

        assert result["resolution"] == "1920x1200"

    def test_parse_sunshine_log_streaming_bitrate_is_bits_per_second(self):
        result = parse_sunshine_log_line("Info: Streaming bitrate is 1000000")

        assert result["bitrate_kbps"] == 1000

    def test_parse_client_configured_bitrate(self):
        result = parse_sunshine_log_line("Debug: Client configured bitrate is 20000 Kbps")

        assert result["bitrate_kbps"] == 20000

    def test_parse_requested_frame_rate(self):
        assert parse_sunshine_log_line(
            "Info: [pipewire] Requested frame rate: 60fps")["fps_target"] == 60
        assert parse_sunshine_log_line(
            "Info: [pipewire] Requested frame rate: 60/1, approx. 60 fps")["fps_target"] == 60
        assert parse_sunshine_log_line(
            "Info: [wlgrab] Requested frame rate [60/1, approx. 59.94 fps]")["fps_target"] == 59.94

    def test_variable_negotiated_rate_reports_no_actual_fps(self):
        result = parse_sunshine_log_line(
            "Info: [pipewire] Compositor negotiated frame rate: 0/1, max: 60/1")

        assert result["fps_actual"] is None

    def test_unimplemented_stats_stay_unavailable(self):
        """No line this build writes carries dropped frames or capture/encode times."""
        for line in ("Dropped frames: 5", "Capture time: 2.5 ms", "Encode time: 8.3 ms"):
            result = parse_sunshine_log_line(line)
            assert result["dropped_frames"] is None
            assert result["capture_time_ms"] is None
            assert result["encode_time_ms"] is None

    def test_collector_reads_the_committed_real_log(self):
        """The fixture is a real Sunshine log tail; a missing fixture must fail, not skip."""
        from pathlib import Path

        fixture = Path(__file__).parent / "fixtures" / "sunshine-log-real.txt"
        text = fixture.read_text(encoding="utf-8")
        collector = StreamCollector(read_path=lambda _path: text)

        metrics = {metric.name: metric for metric in collector.collect()}

        assert metrics["stream_encoder"].value == "av1_vaapi"
        assert metrics["stream_resolution"].value == "2360x1640"
        assert metrics["stream_fps_target"].value == 60
        assert metrics["stream_bitrate_kbps"].value == 1000
        assert metrics["stream_dropped_frames"].status == MetricStatus.UNAVAILABLE
        assert metrics["stream_capture_time_ms"].status == MetricStatus.UNAVAILABLE
        assert metrics["stream_encode_time_ms"].status == MetricStatus.UNAVAILABLE


class TestCollectorFirstSample:
    """Tests for first-sample behavior (should return UNAVAILABLE)."""
    
    def test_traffic_collector_first_sample_rate_unavailable(self):
        """Traffic collector returns UNAVAILABLE for rate on first sample."""
        collector = TrafficCollector()
        
        def mock_read_path(path):
            if path == "/proc/net/dev":
                return """Inter-|   Receive                                                |  Transmit
 face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls carrier compressed
  wlan0: 1000 100 0 0 0 0 0 0 1000 100 0 0 0 0 0 0
"""
            return None
        
        collector.read_path = mock_read_path
        metrics = collector.collect()
        
        # First sample should have rate as UNAVAILABLE
        rate_metric = next((m for m in metrics if m.name == "traffic_rx_bytes_per_sec"), None)
        assert rate_metric is not None
        assert rate_metric.status == MetricStatus.UNAVAILABLE
        assert rate_metric.reason == "first sample"
    
    def test_laptop_cpu_first_sample_unavailable(self):
        """Laptop CPU collector returns UNAVAILABLE for first sample."""
        collector = LaptopCollector()
        
        def mock_read_path(path):
            if path == "/proc/stat":
                return "cpu  1000 100 1000 10000000 100 0 0 0"
            return None
        
        collector.read_path = mock_read_path
        metrics = collector.collect()
        
        # First CPU sample should be UNAVAILABLE
        cpu_metric = next((m for m in metrics if m.name == "cpu_load_percent"), None)
        assert cpu_metric is not None
        assert cpu_metric.status == MetricStatus.UNAVAILABLE


class TestCollectorMissingPaths:
    """Tests for missing system paths."""
    
    def test_traffic_collector_missing_proc(self):
        """Traffic collector handles missing /proc/net/dev."""
        collector = TrafficCollector()
        collector.read_path = lambda p: None  # All paths return None
        
        metrics = collector.collect()
        
        rate_metric = next((m for m in metrics if m.name == "traffic_rx_bytes_per_sec"), None)
        assert rate_metric is not None
        assert rate_metric.status == MetricStatus.UNAVAILABLE
        assert "/proc/net/dev" in rate_metric.reason
    
    def test_laptop_collector_missing_meminfo(self):
        """Laptop collector handles missing /proc/meminfo."""
        collector = LaptopCollector()
        collector.read_path = lambda p: None
        
        metrics = collector.collect()
        
        # Should have unavailable metrics
        unavailable = [m for m in metrics if m.status == MetricStatus.UNAVAILABLE]
        assert len(unavailable) > 0
    
    def test_stream_collector_missing_log(self):
        """Stream collector handles missing Sunshine log."""
        collector = StreamCollector()
        collector.read_path = lambda p: None
        
        metrics = collector.collect()
        
        encoder_metric = next((m for m in metrics if m.name == "stream_encoder"), None)
        assert encoder_metric is not None
        assert encoder_metric.status == MetricStatus.UNAVAILABLE


def test_link_collector_reads_client_signal_in_hotspot_mode(monkeypatch):
    """While hosting a hotspot `iw link` says "Not connected"; the client's station
    entry still carries the signal and must be used instead of falling back to wired."""
    from app.core.telemetry.collectors.link import LinkCollector

    outputs = {
        ("iw", "dev", "wlan0", "link"): "Not connected.\n",
        ("iw", "dev", "wlan0", "station", "dump"): (
            "Station 62:12:40:86:d7:cb (on wlan0)\n"
            "\tsignal:  -45 [-47] dBm\n"
            "\ttx bitrate:\t286.7 MBit/s\n"
            "\trx bitrate:\t286.7 MBit/s\n"
        ),
    }

    class Result:
        def __init__(self, stdout):
            self.stdout = stdout
            self.returncode = 0

    collector = LinkCollector(
        interface="wlan0",
        command_runner=lambda argv, **kw: Result(outputs.get(tuple(argv), "")),
        wireless_check=lambda iface: True,
    )
    metrics = {m.name: m for m in collector.collect()}
    assert metrics["wifi_signal_dbm"].value == -45
    assert metrics["wifi_signal_dbm"].status.name == "OK"


def test_link_collector_never_reports_wired_speed_for_a_radio():
    from app.core.telemetry.collectors.link import LinkCollector

    class Result:
        def __init__(self, stdout=""):
            self.stdout = stdout
            self.returncode = 0

    collector = LinkCollector(
        interface="wlan0",
        command_runner=lambda argv, **kw: Result("Not connected.\n"),
        wireless_check=lambda iface: True,
    )
    names = [m.name for m in collector.collect()]
    assert "wired_speed_mbps" not in names
