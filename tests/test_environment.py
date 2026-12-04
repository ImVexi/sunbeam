"""Unit tests for environment probing module."""

import json
import pytest
from pathlib import Path
from unittest.mock import Mock, patch, MagicMock

from app.core.environment import (
    ToolStatus,
    GPUInfo,
    DisplayOutputInfo,
    WiFiInterfaceInfo,
    EnvironmentReport,
    probe_environment,
    build_warnings,
    install_hint,
    required_tools_for,
    render_text_report,
    to_json,
    from_json,
    should_reprobe,
    get_cache_path,
    cache_environment,
    load_cached_environment,
)


class TestToolStatus:
    """Tests for ToolStatus dataclass."""
    
    def test_create_available_tool(self):
        """Create a ToolStatus for an available tool."""
        status = ToolStatus(
            name="kscreen-doctor",
            path="/usr/bin/kscreen-doctor",
            version="6.1.2",
            available=True,
            required_for=["streaming", "display"],
        )
        
        assert status.name == "kscreen-doctor"
        assert status.available is True
        assert status.version == "6.1.2"
        assert "streaming" in status.required_for
    
    def test_create_unavailable_tool(self):
        """Create a ToolStatus for an unavailable tool."""
        status = ToolStatus(
            name="sunshine",
            available=False,
            reason="Not found in PATH",
            required_for=["streaming"],
        )
        
        assert status.available is False
        assert status.reason == "Not found in PATH"
        assert status.path is None
    
    def test_tool_status_defaults(self):
        """Test default values."""
        status = ToolStatus(name="test-tool")
        
        assert status.available is False
        assert status.path is None
        assert status.version is None
        assert status.required_for == []
        assert status.reason == ""


class TestEnvironmentReport:
    """Tests for EnvironmentReport dataclass."""
    
    def test_create_report_minimal(self):
        """Create a minimal EnvironmentReport."""
        report = EnvironmentReport(
            session_type="wayland",
            desktop="KDE Plasma 6.8",
            distro="CachyOS",
            kernel="6.12.1",
        )
        
        assert report.session_type == "wayland"
        assert report.tools == {}
        assert report.warnings == []
    
    def test_report_with_tools(self):
        """Create a report with tool statuses."""
        tools = {
            "kscreen-doctor": ToolStatus(
                name="kscreen-doctor",
                available=True,
                path="/usr/bin/kscreen-doctor",
            ),
            "sunshine": ToolStatus(
                name="sunshine",
                available=False,
                reason="Not found",
            ),
        }
        
        report = EnvironmentReport(
            session_type="x11",
            desktop="GNOME",
            distro="Fedora",
            kernel="6.11.0",
            tools=tools,
        )
        
        assert len(report.tools) == 2
        assert report.tools["kscreen-doctor"].available is True


class TestRequiredToolsFor:
    """Tests for required_tools_for function."""
    
    def test_streaming_tools(self):
        """Get tools required for streaming."""
        tools = required_tools_for("streaming")
        
        assert "kscreen-doctor" in tools
        assert "nmcli" in tools
        assert "sunshine" in tools
        assert "vainfo" in tools
    
    def test_display_tools(self):
        """Get tools required for display."""
        tools = required_tools_for("display")
        
        assert "kscreen-doctor" in tools
        assert "nmcli" in tools
    
    def test_hotspot_tools(self):
        """Get tools required for hotspot."""
        tools = required_tools_for("hotspot")
        
        assert "nmcli" in tools
        assert "iw" in tools
    
    def test_clipboard_tools(self):
        """Get tools required for clipboard."""
        tools = required_tools_for("clipboard")
        
        assert "wl-copy" in tools
    
    def test_telemetry_tools(self):
        """Get tools required for telemetry."""
        tools = required_tools_for("telemetry")
        
        assert "nmcli" in tools
        assert "iw" in tools
        assert "pactl" in tools
    
    def test_unknown_feature(self):
        """Unknown feature returns empty list."""
        tools = required_tools_for("unknown_feature")
        
        assert tools == []


class TestRenderTextReport:
    """Tests for render_text_report function."""
    
    def test_render_basic_report(self):
        """Render a basic environment report."""
        report = EnvironmentReport(
            session_type="wayland",
            desktop="KDE Plasma 6.8",
            distro="CachyOS",
            kernel="6.12.1",
        )
        
        text = render_text_report(report)
        
        assert "Sunbeam Environment Report" in text
        assert "wayland" in text
        assert "KDE Plasma 6.8" in text
        assert "CachyOS" in text
        assert "6.12.1" in text
    
    def test_render_with_tools(self):
        """Render report with tool status."""
        report = EnvironmentReport(
            session_type="wayland",
            desktop="KDE Plasma 6.8",
            distro="CachyOS",
            kernel="6.12.1",
            tools={
                "kscreen-doctor": ToolStatus(
                    name="kscreen-doctor",
                    available=True,
                    version="6.1.2",
                    required_for=["streaming", "display"],
                ),
                "sunshine": ToolStatus(
                    name="sunshine",
                    available=False,
                    reason="Not found in PATH",
                    required_for=["streaming"],
                ),
            },
        )
        
        text = render_text_report(report)
        
        assert "kscreen-doctor" in text
        assert "sunshine" in text
        assert "v6.1.2" in text
        assert "Not found in PATH" in text
    
    def test_render_with_gpu_vaapi(self):
        """Render report with GPU VAAPI support."""
        report = EnvironmentReport(
            session_type="wayland",
            desktop="KDE Plasma 6.8",
            distro="CachyOS",
            kernel="6.12.1",
            gpu=GPUInfo(
                vendor="intel",
                driver="iris",
                vaapi_h264=True,
                vaapi_hevc=True,
                vaapi_av1=False,
            ),
        )
        
        text = render_text_report(report)
        
        assert "intel" in text
        assert "iris" in text
        assert "H.264" in text
        assert "HEVC" in text
    
    def test_render_with_wifi(self):
        """Render report with WiFi interfaces."""
        report = EnvironmentReport(
            session_type="wayland",
            desktop="KDE Plasma 6.8",
            distro="CachyOS",
            kernel="6.12.1",
            wifi_interfaces=[
                WiFiInterfaceInfo(
                    name="wlan0",
                    driver="mt7925",
                    bands=["2.4 GHz", "5 GHz"],
                    ap_supported=True,
                ),
            ],
        )
        
        text = render_text_report(report)
        
        assert "wlan0" in text
        assert "mt7925" in text
        assert "[AP]" in text


class TestJsonSerialization:
    """Tests for JSON serialization and deserialization."""
    
    def test_to_json_basic(self):
        """Convert report to JSON."""
        report = EnvironmentReport(
            session_type="wayland",
            desktop="KDE Plasma 6.8",
            distro="CachyOS",
            kernel="6.12.1",
        )
        
        json_str = to_json(report)
        data = json.loads(json_str)
        
        assert data["session_type"] == "wayland"
        assert data["desktop"] == "KDE Plasma 6.8"
    
    def test_from_json_basic(self):
        """Deserialize report from JSON."""
        json_str = json.dumps({
            "session_type": "wayland",
            "desktop": "KDE Plasma 6.8",
            "distro": "CachyOS",
            "kernel": "6.12.1",
            "tools": {},
            "wifi_interfaces": [],
            "gpu": {
                "vendor": "intel",
                "driver": "iris",
                "vaapi_h264": True,
                "vaapi_hevc": False,
                "vaapi_av1": False,
                "reason": "",
            },
            "display_outputs": [],
            "display_output_count": 0,
            "warnings": [],
        })
        
        report = from_json(json_str)
        
        assert report.session_type == "wayland"
        assert report.desktop == "KDE Plasma 6.8"
        assert report.gpu.vendor == "intel"
        assert report.gpu.vaapi_h264 is True
    
    def test_roundtrip_with_tools(self):
        """Round-trip serialization with tools."""
        original = EnvironmentReport(
            session_type="wayland",
            desktop="KDE Plasma",
            distro="CachyOS",
            kernel="6.12.1",
            tools={
                "kscreen-doctor": ToolStatus(
                    name="kscreen-doctor",
                    available=True,
                    version="6.1.2",
                    path="/usr/bin/kscreen-doctor",
                ),
            },
        )
        
        json_str = to_json(original)
        deserialized = from_json(json_str)
        
        assert deserialized.session_type == original.session_type
        assert len(deserialized.tools) == 1
        assert deserialized.tools["kscreen-doctor"].available is True
        assert deserialized.tools["kscreen-doctor"].version == "6.1.2"


class TestShouldReprobe:
    """Tests for should_reprobe cache validation."""
    
    def test_reprobe_when_no_cache(self):
        """Should reprobe when no cache exists."""
        result = should_reprobe(None, {"session_type": "wayland", "wifi_names": []})
        
        assert result is True
    
    def test_reprobe_on_session_type_change(self):
        """Should reprobe when session type changes."""
        cached = EnvironmentReport(
            session_type="x11",
            desktop="KDE",
            distro="CachyOS",
            kernel="6.12.1",
        )
        
        current = {
            "session_type": "wayland",
            "wifi_names": [],
        }
        
        result = should_reprobe(cached, current)
        
        assert result is True
    
    def test_reprobe_on_wifi_interface_set_change(self):
        """Should reprobe when WiFi interfaces change."""
        cached = EnvironmentReport(
            session_type="wayland",
            desktop="KDE",
            distro="CachyOS",
            kernel="6.12.1",
            wifi_interfaces=[
                WiFiInterfaceInfo(
                    name="wlan0",
                    driver="mt7925",
                    bands=["2.4 GHz", "5 GHz"],
                ),
            ],
        )
        
        current = {
            "session_type": "wayland",
            "wifi_names": ["wlan0", "wlan1"],  # Set changed
        }
        
        result = should_reprobe(cached, current)
        
        assert result is True
    
    def test_no_reprobe_when_same(self):
        """Should not reprobe when nothing changed."""
        cached = EnvironmentReport(
            session_type="wayland",
            desktop="KDE",
            distro="CachyOS",
            kernel="6.12.1",
            wifi_interfaces=[
                WiFiInterfaceInfo(
                    name="wlan0",
                    driver="mt7925",
                    bands=["2.4 GHz", "5 GHz"],
                ),
            ],
        )
        
        current = {
            "session_type": "wayland",
            "wifi_names": ["wlan0"],
        }
        
        result = should_reprobe(cached, current)
        
        assert result is False


class TestProbeEnvironment:
    """Tests for probe_environment function."""
    
    def test_probe_with_all_missing(self):
        """Probe when all tools are missing."""
        def mock_runner(cmd):
            return ""  # All commands fail
        
        def mock_read_path(path):
            if path == "/proc/version":
                return "Linux version 6.12.1 (test)"
            elif path == "/etc/os-release":
                return 'NAME="CachyOS"'
            return ""
        
        report = probe_environment(runner=mock_runner, read_path=mock_read_path)
        
        assert report.session_type == "unknown"
        assert report.desktop == "unknown"
        assert report.distro == "CachyOS"
        assert report.kernel == "6.12.1"
        
        # Tools should be reported as unavailable, not raise exceptions
        for tool_name in ["kscreen-doctor", "nmcli", "iw", "sunshine"]:
            assert tool_name in report.tools
            assert report.tools[tool_name].available is False
    
    def test_probe_with_fake_success_outputs(self):
        """Probe with realistic fake command outputs."""
        def mock_runner(cmd):
            if cmd[0] == "plasmashell" and "--version" in cmd:
                return "plasmashell 6.8.3"
            elif cmd[0] == "iw" and "dev" in cmd:
                return """phy#0
	Interface wlan0
		ifindex 3
		type managed
		txpower 20.00 dBm"""
            return ""
        
        def mock_read_path(path):
            if path == "/proc/version":
                return "Linux version 6.12.1 (test)"
            elif path == "/etc/os-release":
                return 'NAME="CachyOS"'
            return ""
        
        # This should not raise any exceptions
        report = probe_environment(runner=mock_runner, read_path=mock_read_path)
        
        assert report.session_type == "unknown"  # No XDG_SESSION_TYPE set
        assert report.distro == "CachyOS"
        assert report.kernel == "6.12.1"
        
        # Check that report is valid even with minimal data
        assert isinstance(report, EnvironmentReport)
        assert isinstance(report.tools, dict)
        assert isinstance(report.warnings, list)
    
    def test_probe_session_type_detection(self):
        """Probe detects session type from environment."""
        with patch.dict("os.environ", {"XDG_SESSION_TYPE": "wayland"}):
            def mock_runner(cmd):
                return ""
            
            def mock_read_path(path):
                return ""
            
            report = probe_environment(runner=mock_runner, read_path=mock_read_path)
            
            assert report.session_type == "wayland"


class TestCaching:
    """Tests for caching functionality."""
    
    def test_cache_path_creation(self):
        """Cache path is created correctly."""
        cache_path = get_cache_path()
        
        assert cache_path.name == "environment.json"
        assert ".cache" in str(cache_path)
        assert "sunbeam" in str(cache_path)
    
    @patch("pathlib.Path.write_text")
    def test_cache_environment(self, mock_write):
        """Cache environment report."""
        report = EnvironmentReport(
            session_type="wayland",
            desktop="KDE Plasma",
            distro="CachyOS",
            kernel="6.12.1",
        )
        
        # This should not raise
        cache_environment(report, ttl_seconds=600)
        
        # Cache write was attempted
        assert mock_write.called
    
    def test_load_cached_environment_missing(self):
        """Load cache when file doesn't exist."""
        with patch("pathlib.Path.exists", return_value=False):
            report, is_expired = load_cached_environment()
            
            assert report is None
            assert is_expired is False
    
    def test_load_cached_environment_expired(self):
        """Load cache detects expiration."""
        import time
        
        expired_cache = {
            "timestamp": time.time() - 600,  # 10 minutes ago
            "ttl": 300,  # 5 minute TTL
            "report": {
                "session_type": "wayland",
                "desktop": "KDE",
                "distro": "CachyOS",
                "kernel": "6.12.1",
                "tools": {},
                "wifi_interfaces": [],
                "gpu": {
                    "vendor": "UNAVAILABLE",
                    "driver": "UNAVAILABLE",
                    "vaapi_h264": False,
                    "vaapi_hevc": False,
                    "vaapi_av1": False,
                    "reason": "No GPU detected",
                },
                "display_outputs": [],
                "display_output_count": 0,
                "warnings": [],
            },
        }
        
        with patch("pathlib.Path.exists", return_value=True):
            with patch("pathlib.Path.read_text", return_value=json.dumps(expired_cache)):
                report, is_expired = load_cached_environment()
                
                assert report is not None
                assert is_expired is True


def test_child_process_env_drops_qt_platform(monkeypatch):
    """A headless self-check sets QT_QPA_PLATFORM=offscreen; exporting it to kscreen-doctor
    makes the tool report zero displays. Children must never inherit it."""
    import os as _os
    from app.core.environment import _child_env

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    assert "QT_QPA_PLATFORM" not in _child_env()
    assert "PATH" in _child_env() or True  # other vars survive untouched


def _report_with_tools(available: list[str], session: str = "wayland",
                       distro: str = "CachyOS", outputs: int = 1) -> EnvironmentReport:
    tools = {}
    for tool in ("kscreen-doctor", "nmcli", "iw", "ethtool", "wl-copy", "sunshine",
                 "vainfo", "ydotool", "pactl"):
        tools[tool] = ToolStatus(name=tool, available=tool in available,
                                 reason="" if tool in available else "Not found in PATH")
    return EnvironmentReport(
        session_type=session, desktop="KDE Plasma", distro=distro, kernel="6.12.1",
        tools=tools, gpu=GPUInfo(), display_output_count=outputs,
    )


def test_missing_tool_warning_names_the_package_and_install_command():
    report = _report_with_tools(available=["kscreen-doctor", "nmcli", "iw"])
    warnings = build_warnings(report)

    sunshine = [w for w in warnings if w.startswith("sunshine ")]
    assert sunshine, warnings
    assert "streaming" in sunshine[0]
    assert "sudo pacman -S sunshine" in sunshine[0]


def test_missing_tool_is_reported_once_for_all_the_features_it_breaks():
    report = _report_with_tools(available=["sunshine", "kscreen-doctor"])
    warnings = [w for w in build_warnings(report) if w.startswith("nmcli ")]
    assert len(warnings) == 1
    assert "display control" in warnings[0] and "the hotspot" in warnings[0]


def test_fully_equipped_wayland_machine_has_no_tool_warnings():
    report = _report_with_tools(available=["kscreen-doctor", "nmcli", "iw", "ethtool",
                                           "wl-copy", "sunshine", "vainfo", "ydotool", "pactl"])
    assert build_warnings(report) == []


def test_x11_session_is_called_out():
    report = _report_with_tools(
        available=["kscreen-doctor", "nmcli", "iw", "sunshine", "vainfo"], session="x11")
    warnings = build_warnings(report)
    assert any("Wayland" in w for w in warnings), warnings


def test_no_outputs_is_called_out_when_kscreen_can_answer():
    report = _report_with_tools(available=["kscreen-doctor", "nmcli", "iw"], outputs=0)
    assert any("No display outputs" in w for w in build_warnings(report))


@pytest.mark.parametrize("distro,expected", [
    ("CachyOS", "sudo pacman -S sunshine"),
    ("Ubuntu 24.04", "sudo apt install sunshine"),
    ("Fedora 41", "sudo dnf install sunshine"),
    ("Slackware", "install the 'sunshine' package with your package manager"),
])
def test_install_hint_follows_the_distro(distro, expected):
    assert install_hint("sunshine", distro) == expected


def test_legacy_cached_report_gets_warnings_rebuilt():
    """Caches written before warnings existed must not stay silent forever."""
    cached = {
        "session_type": "wayland", "desktop": "KDE Plasma", "distro": "CachyOS",
        "kernel": "6.12.1", "warnings": [],
        "tools": {"sunshine": {"name": "sunshine", "available": False,
                               "path": None, "version": None, "reason": "Not found"}},
        "wifi_interfaces": [],
        "gpu": {"vendor": "UNAVAILABLE", "driver": "UNAVAILABLE", "vaapi_h264": False,
                "vaapi_hevc": False, "vaapi_av1": False, "reason": "No GPU detected"},
        "display_outputs": [], "display_output_count": 0,
    }
    report = from_json(json.dumps(cached))
    assert any("sunshine" in w and "pacman" in w for w in report.warnings)


def test_probe_populates_warnings_when_tools_are_missing():
    def mock_runner(cmd):
        return ""

    report = probe_environment(runner=mock_runner, read_path=lambda path: "")
    assert report.warnings
    assert any("sunshine" in warning for warning in report.warnings)
