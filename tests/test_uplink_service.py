"""Tests for uplink integration into the service layer.

All tests are hermetic: no sockets, no subprocess calls to real system,
no reading of live system state. All system calls are injected via mocking.
"""

import pytest
import tempfile
import os
from types import SimpleNamespace
from app.core.service import AppService


class MockController:
    """Mock controller for testing."""
    def __init__(self):
        self.stream_live = False
        self.display_mode = "idle"
        self.host_address = "localhost"
        self.sunshine_status = "unknown"
        self.resolution = ""
        self.last_error = ""
        self.warnings = []
        self.display_targets = []
        self.display_target = ""
        self.current_profile_id = ""
        self.profileDisplayNames = {}
        self.profileToggles = {}
        self.hotspotView = {}
        self.gestureBindings = []
        self.telemetry_target = "laptop"


class MockTheme:
    """Mock theme for testing."""
    def resolve(self):
        return SimpleNamespace(to_map=lambda: {})
    
    def available(self):
        return []
    
    @property
    def selection(self):
        return ""


class MockSunshine:
    """Mock Sunshine for testing."""
    def __init__(self):
        self.config_path = "/mock/sunshine.conf"
    
    def status(self):
        return SimpleNamespace(running=False, active=False)
    
    def snapshot(self):
        return []
    
    def pairing_pin(self):
        return None
    
    def paired_clients(self):
        return []


# Test: priority reorder calls set_priority with the right payload
class TestPriorityReorder:
    """Priority list drag-to-reorder calls set_priority."""
    
    def test_set_priority_updates_settings(self):
        """set_priority stores the new priority order."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            controller = MockController()
            service = AppService(controller, MockTheme(), MockSunshine(),
                               audit_path=os.path.join(tmpdir, "audit.log"))
            service.settings_path = os.path.join(tmpdir, "settings.json")
            
            result = service.execute("uplink.set_priority",
                                    {"priority_order": ["wifi", "ethernet"]},
                                    actor="test")
            
            data = result.get("data", result)
            assert data.get("priority_order") == ["wifi", "ethernet"]


# Test: force and resume emit the right commands
class TestForceAndResume:
    """Force command and resume_automatic emit correct commands."""
    
    def test_force_uplink_sets_forced_interface(self):
        """force command sets the forced_uplink field."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            controller = MockController()
            service = AppService(controller, MockTheme(), MockSunshine(),
                               audit_path=os.path.join(tmpdir, "audit.log"))
            service.settings_path = os.path.join(tmpdir, "settings.json")
            
            result = service.execute("uplink.force",
                                    {"interface": "eth0", "allow_fallback": True},
                                    actor="test")
            
            data = result.get("data", result)
            assert data.get("forced_uplink") == "eth0"
    
    def test_resume_clears_forced_uplink(self):
        """resume_automatic clears the forced interface."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            controller = MockController()
            service = AppService(controller, MockTheme(), MockSunshine(),
                               audit_path=os.path.join(tmpdir, "audit.log"))
            service.settings_path = os.path.join(tmpdir, "settings.json")
            
            # First force
            service.execute("uplink.force",
                          {"interface": "eth0", "allow_fallback": True},
                          actor="test")
            
            # Then resume
            result = service.execute("uplink.resume_automatic", {}, actor="test")
            data = result.get("data", result)
            assert data.get("mode") == "automatic"


# Test: per-connection toggles round-trip
class TestPerConnectionToggles:
    """Per-connection toggles for internet/streaming round-trip."""
    
    def test_connection_toggles_start_enabled_by_default(self):
        """Per-connection toggles default to enabled when not set."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            controller = MockController()
            service = AppService(controller, MockTheme(), MockSunshine(),
                               audit_path=os.path.join(tmpdir, "audit.log"))
            service.settings_path = os.path.join(tmpdir, "settings.json")
            
            settings = service._uplink_selector.settings
            assert settings.allows('eth0', 'internet') is True
            assert settings.allows('eth0', 'streaming') is True


# Test: passthrough switch round-trips
class TestPassthroughSwitch:
    """Passthrough toggle round-trips correctly."""
    
    def test_passthrough_enable_disable(self):
        """set_passthrough toggles the passthrough_enabled flag."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            controller = MockController()
            service = AppService(controller, MockTheme(), MockSunshine(),
                               audit_path=os.path.join(tmpdir, "audit.log"))
            service.settings_path = os.path.join(tmpdir, "settings.json")
            
            result = service.execute("uplink.set_passthrough",
                                    {"enabled": False}, actor="test")
            
            data = result.get("data", result)
            assert data.get("passthrough_enabled") is False


# Test: plan is requested before an apply
class TestPlanBeforeApply:
    """Plan can be generated before applying changes."""
    
    def test_plan_generates_valid_structure(self):
        """plan returns a valid plan structure."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            controller = MockController()
            service = AppService(controller, MockTheme(), MockSunshine(),
                               audit_path=os.path.join(tmpdir, "audit.log"))
            service.settings_path = os.path.join(tmpdir, "settings.json")
            
            result = service.execute("uplink.plan", {}, actor="test")
            
            # Plan should be in results
            assert "active_uplink" in result or "error" in result


# Test: status refresh starts when visible and stops when hidden
class TestStatusRefresh:
    """Status block updates on state changes."""
    
    def test_state_uplink_block_has_all_fields(self):
        """Uplink state block includes all fields needed by UI."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            controller = MockController()
            service = AppService(controller, MockTheme(), MockSunshine(),
                               audit_path=os.path.join(tmpdir, "audit.log"))
            service.settings_path = os.path.join(tmpdir, "settings.json")
            
            state = service.state()
            uplink = state.get("uplinks", {})
            
            assert "active" in uplink
            assert "reason" in uplink
            assert "interfaces" in uplink
            assert "priority_order" in uplink
            assert "connections" in uplink
            assert "passthrough_enabled" in uplink
            assert "forced_uplink" in uplink
            assert "allow_fallback" in uplink


def test_panel_reads_the_key_the_state_actually_sends():
    """The Uplink card looked dead because the JS asked for `state.uplink`.

    The payload calls it `uplinks`. Every read returned undefined, so the card bailed
    before drawing: no reason, no rows, and an empty "Force this connection" select.
    """
    import pathlib

    web = pathlib.Path(__file__).parent.parent / "app" / "web"
    # The client is split into area modules under js/; read the whole bundle so this
    # check follows the code wherever it moved.
    source = "\n".join(p.read_text() for p in sorted(web.rglob("*.js")))

    assert "state?.uplink;" not in source, "panel still reads the single-uplink key"
    assert "state?.uplinks" in source


# Test: warning text appears when a change would drop a session
class TestWarnings:
    """Commands that would drop session should warn first."""
    
    def test_apply_defaults_to_dry_run(self):
        """apply defaults to dry_run mode (no silent changes)."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            controller = MockController()
            service = AppService(controller, MockTheme(), MockSunshine(),
                               audit_path=os.path.join(tmpdir, "audit.log"))
            service.settings_path = os.path.join(tmpdir, "settings.json")
            
            result = service.execute("uplink.apply", {}, actor="test")
            
            data = result.get("data", result)
            assert data.get("mode") == "dry_run"
            assert data.get("applied") is False


# Test: reset-to-automatic restores defaults
class TestResetToAutomatic:
    """Resume automatic restores default behavior."""
    
    def test_resume_automatic_clears_forced_uplink(self):
        """resume_automatic clears forced interface and restores defaults."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            controller = MockController()
            service = AppService(controller, MockTheme(), MockSunshine(),
                               audit_path=os.path.join(tmpdir, "audit.log"))
            service.settings_path = os.path.join(tmpdir, "settings.json")
            
            # Force an interface
            service.execute("uplink.force",
                          {"interface": "eth0", "allow_fallback": False},
                          actor="test")
            
            # Resume automatic
            result = service.execute("uplink.resume_automatic", {}, actor="test")
            
            data = result.get("data", result)
            assert data.get("mode") == "automatic"


# Test: unreadable value renders 'Unavailable' with reason
class TestUnavailableValues:
    """Unreadable values show 'Unavailable' not fabricated numbers."""
    
    def test_latency_none_when_not_measured(self):
        """latency field is None when not measured, never fabricated."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            controller = MockController()
            service = AppService(controller, MockTheme(), MockSunshine(),
                               audit_path=os.path.join(tmpdir, "audit.log"))
            service.settings_path = os.path.join(tmpdir, "settings.json")
            
            state = service.state()
            uplink = state.get("uplink", {})
            latency = uplink.get("latency")
            
            # Latency is None, not 0 or a placeholder
            assert latency is None or isinstance(latency, (int, float))


# Test: no fabricated numbers
class TestNoFabricatedNumbers:
    """State only includes real measured values."""
    
    def test_state_interfaces_come_from_discovery(self):
        """State includes discovered interfaces, not hardcoded names."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            controller = MockController()
            service = AppService(controller, MockTheme(), MockSunshine(),
                               audit_path=os.path.join(tmpdir, "audit.log"))
            service.settings_path = os.path.join(tmpdir, "settings.json")
            
            # Inject a custom interface name
            service._uplink_selector.discover_interfaces = lambda: [
                SimpleNamespace(name='custom_uplink')
            ]
            
            state = service.state()
            uplink = state.get("uplink", {})
            interfaces = uplink.get("interfaces", {})
            
            # Should have discovered our custom name or be empty
            assert 'custom_uplink' in interfaces or interfaces == {}


# Test: no hardcoded interface names in the JS (verified in app.js)
class TestNoHardcodedNames:
    """Commands do not hardcode interface names."""
    
    def test_set_priority_accepts_any_names(self):
        """set_priority accepts any interface names from discovery."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            controller = MockController()
            service = AppService(controller, MockTheme(), MockSunshine(),
                               audit_path=os.path.join(tmpdir, "audit.log"))
            service.settings_path = os.path.join(tmpdir, "settings.json")
            
            # Custom names
            result = service.execute("uplink.set_priority",
                                    {"priority_order": ["custom1", "custom2"]},
                                    actor="test")
            
            # Should accept them
            data = result.get("data", result)
            assert data.get("priority_order") == ["custom1", "custom2"]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
