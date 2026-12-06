"""Unit tests for Sunshine module."""

from app.core.sunshine import (
    parse_sunshine_config, SunshineConfig, SunshineManager, SunshineStatus
)


class TestParseSunshineConfig:
    """Tests for Sunshine config parsing."""
    
    def test_parse_basic_config(self):
        """Parse basic Sunshine config."""
        config_text = """
bitrate=8000
resolution=1920x1080
fps=60
encoder=h264
port=48010
"""
        config = parse_sunshine_config(config_text)
        
        assert config.bitrate == 8000
        assert config.resolution == "1920x1080"
        assert config.fps == 60
        assert config.encoder == "h264"
        assert config.port == 48010
    
    def test_parse_config_with_comments(self):
        """Parse config with comments."""
        config_text = """# Sunshine streaming configuration
bitrate=12000
# Video settings
resolution=2560x1440
fps=120
"""
        config = parse_sunshine_config(config_text)
        
        assert config.bitrate == 12000
        assert config.resolution == "2560x1440"
        assert config.fps == 120
    
    def test_parse_config_with_upnp(self):
        """Parse config with UPnP settings."""
        config_text = """
bitrate=8000
upnp_enabled=true
"""
        config = parse_sunshine_config(config_text)
        
        assert config.bitrate == 8000
        assert config.upnp_enabled is True
    
    def test_parse_config_upnp_false(self):
        """Parse config with UPnP disabled."""
        config_text = """
upnp=false
"""
        config = parse_sunshine_config(config_text)
        
        assert config.upnp_enabled is False
    
    def test_parse_incomplete_config(self):
        """Parse incomplete config returns partial data."""
        config_text = """
bitrate=5000
# fps line is missing
"""
        config = parse_sunshine_config(config_text)
        
        assert config.bitrate == 5000
        assert config.fps is None
        assert config.resolution is None
    
    def test_parse_config_with_whitespace(self):
        """Parse config with extra whitespace."""
        config_text = """
  bitrate = 8000  
  fps = 60  
  encoder = h265
"""
        config = parse_sunshine_config(config_text)
        
        assert config.bitrate == 8000
        assert config.fps == 60
        assert config.encoder == "h265"
    
    def test_parse_config_invalid_values(self):
        """Parse config with invalid numeric values."""
        config_text = """
bitrate=abc
fps=not_a_number
port=12345
"""
        config = parse_sunshine_config(config_text)
        
        assert config.bitrate is None  # Failed to parse
        assert config.fps is None      # Failed to parse
        assert config.port == 12345    # Successful parse
    
    def test_parse_config_capture_and_touch(self):
        """Parse config with capture and touch settings."""
        config_text = """
capture=x11
native_pen_touch=true
gamepad=false
qp=28
"""
        config = parse_sunshine_config(config_text)
        
        assert config.capture == "x11"
        assert config.native_pen_touch is True
        assert config.gamepad is False
        assert config.qp == 28


class TestSunshineConfig:
    """Tests for SunshineConfig dataclass."""
    
    def test_config_defaults(self):
        """Test default values in SunshineConfig."""
        config = SunshineConfig()
        
        assert config.bitrate is None
        assert config.resolution is None
        assert config.fps is None
        assert config.encoder is None
        assert config.port is None
        assert config.upnp_enabled is False
    
    def test_config_creation(self):
        """Create a SunshineConfig."""
        config = SunshineConfig(
            bitrate=10000,
            resolution="1920x1080",
            fps=60,
            encoder="h264",
            port=48010,
            upnp_enabled=True
        )
        
        assert config.bitrate == 10000
        assert config.resolution == "1920x1080"
        assert config.fps == 60
        assert config.encoder == "h264"
        assert config.port == 48010
        assert config.upnp_enabled is True


class TestSunshineManager:
    """Tests for SunshineManager."""
    
    def test_build_start_argv(self):
        """Build systemctl start argv."""
        manager = SunshineManager()
        argv = manager.build_start_argv()
        
        assert argv == ["systemctl", "--user", "start", "sunshine"]
    
    def test_build_stop_argv(self):
        """Build systemctl stop argv."""
        manager = SunshineManager()
        argv = manager.build_stop_argv()
        
        assert argv == ["systemctl", "--user", "stop", "sunshine"]
    
    def test_build_restart_argv(self):
        """Build systemctl restart argv."""
        manager = SunshineManager()
        argv = manager.build_restart_argv()
        
        assert argv == ["systemctl", "--user", "restart", "sunshine"]
    
    def test_build_status_argv(self):
        """Build systemctl status argv."""
        manager = SunshineManager()
        argv = manager.build_status_argv()
        
        assert argv == ["systemctl", "--user", "is-active", "sunshine"]
    
    def test_start_success(self):
        """Test successful start."""
        def mock_runner(argv, **kwargs):
            class Result:
                returncode = 0
            return Result()
        
        manager = SunshineManager(command_runner=mock_runner)
        assert manager.start() is True
    
    def test_start_failure(self):
        """Test failed start."""
        def mock_runner(argv, **kwargs):
            class Result:
                returncode = 1
            return Result()
        
        manager = SunshineManager(command_runner=mock_runner)
        assert manager.start() is False
    
    def test_recommend_settings_with_phy_rate(self):
        """Recommend settings with PHY rate."""
        manager = SunshineManager()
        bitrate, res, fps = manager.recommend_settings(1920, 1080, phy_rate_mbps=100)
        
        # 60% of 100 Mbps = 60 Mbps = 60000 kbps
        assert bitrate == 60000
        assert res == "1920x1080"
        assert fps == 60
    
    def test_recommend_settings_capped_at_sunshine_ceiling(self):
        """The cap is Sunshine's own ceiling, not a number this app invents.

        500 Mbps is reachable with the experimental high-bitrate client option; the
        old hard-coded 150 throttled every suggestion long before the link mattered.
        """
        manager = SunshineManager()
        bitrate, res, fps = manager.recommend_settings(1920, 1080, phy_rate_mbps=3800)

        assert bitrate == 500000

    def test_recommend_settings_honours_an_explicit_cap(self):
        manager = SunshineManager()
        bitrate, _, _ = manager.recommend_settings(1920, 1080, phy_rate_mbps=3800,
                                                   max_bitrate_mbps=150)

        assert bitrate == 150000

    def test_recommend_settings_floor_20mbps(self):
        """Recommend settings with floor at 20 Mbps."""
        manager = SunshineManager()
        bitrate, res, fps = manager.recommend_settings(1920, 1080, phy_rate_mbps=10)
        
        # 60% of 10 = 6, floored at 20 = 20000 kbps
        assert bitrate == 20000
        assert res == "1920x1080"
        assert fps == 60
    
    def test_recommend_settings_no_phy_rate(self):
        """Recommend settings without PHY rate (heuristic)."""
        manager = SunshineManager()
        bitrate, res, fps = manager.recommend_settings(1024, 768)
        
        # iPad-sized resolution should get 8000 kbps
        assert bitrate == 8000
        assert res == "1024x768"
        assert fps == 60
    
    def test_parse_log_empty(self, tmp_path):
        """Parse empty log file."""
        log_file = tmp_path / "sunshine.log"
        log_file.write_text("")
        
        manager = SunshineManager(log_path=str(log_file))
        entry = manager.parse_log()
        
        assert entry.encoder is None
        assert entry.stream_resolution is None
    
    def test_parse_log_with_encoder(self, tmp_path):
        """Parse log containing encoder info."""
        log_file = tmp_path / "sunshine.log"
        log_file.write_text("""Starting Sunshine
Using encoder: hevc_vaapi
Stream resolution: 1920x1080@60Hz
Client connected
""")
        
        manager = SunshineManager(log_path=str(log_file))
        entry = manager.parse_log()
        
        assert entry.encoder == "hevc_vaapi"
        assert entry.stream_resolution == "1920x1080"
    
    def test_parse_log_client_events(self, tmp_path):
        """Parse log client connection events."""
        log_file = tmp_path / "sunshine.log"
        log_file.write_text("""Client connected
Stream started
Client disconnected
""")
        
        manager = SunshineManager(log_path=str(log_file))
        entry = manager.parse_log()
        
        # Last relevant event is disconnected (scanned from end)
        assert entry.client_disconnected is True

    def test_parse_log_returns_the_newest_encoder(self, tmp_path):
        """The scan is newest-first; an older session must not overwrite the encoder."""
        log_file = tmp_path / "sunshine.log"
        log_file.write_text(
            "Info: Creating encoder [hevc_vaapi]\n"
            "Info: CLIENT DISCONNECTED\n"
            "Info: Creating encoder [av1_vaapi]\n"
        )

        entry = SunshineManager(log_path=str(log_file)).parse_log()

        assert entry.encoder == "av1_vaapi"

    def test_parse_log_client_state_follows_the_newest_event(self, tmp_path):
        """A disconnect followed by a connect means connected, not both."""
        log_file = tmp_path / "sunshine.log"
        log_file.write_text(
            "Info: CLIENT CONNECTED\n"
            "Info: CLIENT DISCONNECTED\n"
            "Info: CLIENT CONNECTED\n"
        )

        entry = SunshineManager(log_path=str(log_file)).parse_log()

        assert entry.client_connected is True
        assert entry.client_disconnected is False


class TestSunshineStatus:
    """Tests for SunshineStatus dataclass."""
    
    def test_status_creation(self):
        """Create a SunshineStatus."""
        config = SunshineConfig(bitrate=8000)
        status = SunshineStatus(running=True, config=config, clients_connected=1)
        
        assert status.running is True
        assert status.config is not None
        assert status.config.bitrate == 8000
        assert status.clients_connected == 1
    
    def test_status_defaults(self):
        """Check default values in SunshineStatus."""
        status = SunshineStatus(running=False)
        
        assert status.running is False
        assert status.pin is None
        assert status.clients_connected == 0
        assert status.config is None
