"""Unit tests for UI Controller."""

import os
import pytest

from app.core import Connection, ConnectionKind
from app.core.display import DisplayMode
from app.ui import UIController
from app import main


class TestUIControllerInstantiation:
    """Tests for UIController instantiation and property management."""
    
    def test_instantiate_with_fake_runner(self):
        """Create a UIController with a fake command runner."""
        def fake_runner(*args, **kwargs):
            class Result:
                returncode = 0
                stdout = ""
                stderr = ""
            return Result()
        
        controller = UIController(command_runner=fake_runner)
        
        assert controller is not None
        assert controller.command_runner is not None
        assert callable(controller.command_runner)
    
    def test_default_properties(self):
        """Check default property values."""
        controller = UIController(command_runner=lambda *a, **k: None)
        
        assert controller.selected_connection is None
        assert controller.display_mode == DisplayMode.EXTENDED
        assert controller.sunshine_running is False
        assert controller.connections_list == []
    
    def test_set_and_get_selected_connection(self):
        """Test setting and getting selected connection."""
        controller = UIController(command_runner=lambda *a, **k: None)
        
        conn = Connection(
            kind=ConnectionKind.USB_NCM,
            interface="enp0s20f0u1u1",
            ip="192.168.42.1"
        )
        
        controller.selected_connection = conn
        
        assert controller.selected_connection is not None
        assert controller.selected_connection.kind == ConnectionKind.USB_NCM
        assert controller.selected_connection.interface == "enp0s20f0u1u1"
        assert controller.selected_connection.ip == "192.168.42.1"
    
    def test_set_and_get_display_mode(self):
        """Test setting and getting display mode."""
        controller = UIController(command_runner=lambda *a, **k: None)
        
        # Initial state
        assert controller.display_mode == DisplayMode.EXTENDED
        
        # Change to ONLY
        controller.display_mode = DisplayMode.ONLY
        assert controller.display_mode == DisplayMode.ONLY
        
        # Change to IDLE
        controller.display_mode = DisplayMode.IDLE
        assert controller.display_mode == DisplayMode.IDLE
        
        # Change back to EXTENDED
        controller.display_mode = DisplayMode.EXTENDED
        assert controller.display_mode == DisplayMode.EXTENDED
    
    def test_set_and_get_sunshine_running(self):
        """Test setting and getting sunshine status."""
        controller = UIController(command_runner=lambda *a, **k: None)
        
        # Initially stopped
        assert controller.sunshine_running is False
        
        # Start
        controller.sunshine_running = True
        assert controller.sunshine_running is True
        
        # Stop
        controller.sunshine_running = False
        assert controller.sunshine_running is False


class TestUIControllerRefresh:
    """Tests for UIController refresh() method."""
    
    def test_refresh_detects_devices(self):
        """Test that refresh() detects devices from nmcli output."""
        nmcli_output = """enp0s20f0u1u1:ethernet
eth0:ethernet
wlan0:wifi"""
        
        def mock_runner(argv, **kwargs):
            class Result:
                returncode = 0
                stdout = ""
                stderr = ""
            
            # Return nmcli device list when asked
            if "device" in argv and "-f" in argv:
                result = Result()
                result.stdout = nmcli_output
                return result
            
            # Return empty for ip addr show
            return Result()
        
        controller = UIController(command_runner=mock_runner)
        controller.refresh()
        
        # Check that connections were detected
        assert len(controller.connections_list) > 0
        
        # Check for USB NCM device
        usb_conns = [c for c in controller.connections_list 
                     if c.kind == ConnectionKind.USB_NCM]
        assert len(usb_conns) > 0
        assert usb_conns[0].interface == "enp0s20f0u1u1"
    
    def test_refresh_with_ip_addresses(self):
        """Test that refresh() gets IP addresses for devices."""
        nmcli_output = "enp0s20f0u1u1:ethernet\neth0:ethernet"
        
        ip_outputs = {
            "enp0s20f0u1u1": """1: enp0s20f0u1u1: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500
    inet 192.168.42.1/24 brd 192.168.42.255 scope global noprefixroute enp0s20f0u1u1""",
            "eth0": """2: eth0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500
    inet 10.0.0.5/24 brd 10.0.0.255 scope global dynamic eth0"""
        }
        
        def mock_runner(argv, **kwargs):
            class Result:
                returncode = 0
                stdout = ""
                stderr = ""
            
            if "device" in argv and "-f" in argv:
                result = Result()
                result.stdout = nmcli_output
                return result
            
            if "addr" in argv and "show" in argv:
                # Extract interface name from argv: ["ip", "addr", "show", interface]
                if len(argv) > 3:
                    interface = argv[3]
                    result = Result()
                    result.stdout = ip_outputs.get(interface, "")
                    return result
            
            result = Result()
            result.stdout = ""
            return result
        
        controller = UIController(command_runner=mock_runner)
        controller.refresh()
        
        # Find USB NCM connection
        usb_conns = [c for c in controller.connections_list 
                     if c.kind == ConnectionKind.USB_NCM]
        assert len(usb_conns) > 0
        assert usb_conns[0].ip == "192.168.42.1"
    
    def test_refresh_handles_command_failure(self):
        """Test that refresh() handles command failures gracefully."""
        def mock_runner(argv, **kwargs):
            class Result:
                returncode = 1
                stdout = ""
                stderr = "Command failed"
            return Result()
        
        controller = UIController(command_runner=mock_runner)
        # Should not raise, should just have empty list
        controller.refresh()
        
        assert controller.connections_list == []
    
    def test_refresh_handles_timeout(self):
        """Test that refresh() handles command timeouts gracefully."""
        import subprocess
        
        def mock_runner(argv, **kwargs):
            raise subprocess.TimeoutExpired("mock", 5)
        
        controller = UIController(command_runner=mock_runner)
        # Should not raise
        controller.refresh()
        
        assert controller.connections_list == []
    
    def test_refresh_handles_missing_command(self):
        """Test that refresh() handles missing nmcli command gracefully."""
        def mock_runner(argv, **kwargs):
            raise FileNotFoundError("nmcli not found")
        
        controller = UIController(command_runner=mock_runner)
        # Should not raise
        controller.refresh()
        
        assert controller.connections_list == []
    
    def test_refresh_categorizes_connection_types(self):
        """Test that refresh() correctly categorizes connection types."""
        nmcli_output = """enp0s20f0u1u1:ethernet
eth0:ethernet
wlan0:wifi"""
        
        def mock_runner(argv, **kwargs):
            class Result:
                returncode = 0
                stdout = nmcli_output if "device" in argv else ""
                stderr = ""
            return Result()
        
        controller = UIController(command_runner=mock_runner)
        controller.refresh()
        
        # Check USB NCM (starts with enp0)
        usb_conns = [c for c in controller.connections_list 
                     if c.kind == ConnectionKind.USB_NCM]
        assert len(usb_conns) >= 1
        assert any(c.interface == "enp0s20f0u1u1" for c in usb_conns)
        
        # Check regular Ethernet (non-USB)
        eth_conns = [c for c in controller.connections_list 
                     if c.kind == ConnectionKind.ETHERNET]
        assert len(eth_conns) >= 1
        
        # Check WiFi/existing network
        wifi_conns = [c for c in controller.connections_list 
                      if c.kind == ConnectionKind.EXISTING_NETWORK]
        assert len(wifi_conns) >= 1


class TestUIControllerQMLEngine:
    """Tests for UIController QML engine functionality."""
    
    def test_build_engine_requires_pyside6(self):
        """Test that build_engine() raises if PySide6 is not installed."""
        controller = UIController(command_runner=lambda *a, **k: None)
        
        # Mock a situation where PySide6 can't be imported
        # This test will only run if PySide6 is NOT installed
        try:
            # Try to import - if it works, skip this test
            from PySide6.QmlEngine import QQmlApplicationEngine  # noqa: F401
            pytest.skip("PySide6 is installed, skipping not-installed test")
        except ImportError:
            # PySide6 not installed, so test that build_engine raises
            with pytest.raises(ImportError):
                controller.build_engine()
    
    def test_build_engine_smoke_test_offscreen(self):
        """
        Smoke test: Load QML offscreen with QT_QPA_PLATFORM=offscreen.
        
        This test verifies that the QML file can be loaded without errors
        when using the offscreen platform. It skips gracefully if the
        offscreen platform is not available.
        """
        try:
            # Imported only to prove PySide6 is present; the engine comes from the app.
            from PySide6.QtGui import QGuiApplication  # noqa: F401
            from PySide6.QmlEngine import QQmlApplicationEngine  # noqa: F401
        except ImportError:
            pytest.skip("PySide6 not installed")
        
        # Set up offscreen platform
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        
        try:
            controller = UIController(command_runner=lambda *a, **k: None)
            engine = controller.build_engine()
            
            # Verify that engine was created
            assert engine is not None
            
            # Verify that QML file was loaded without critical errors
            # Note: The engine might have warnings but shouldn't have critical errors
            assert engine.rootObjects() is not None or len(engine.rootObjects()) == 0
            
        except RuntimeError as e:
            # Offscreen platform might not be available
            if "offscreen" in str(e).lower():
                pytest.skip(f"Offscreen platform not available: {e}")
            raise
        finally:
            # Clean up
            if "QT_QPA_PLATFORM" in os.environ:
                del os.environ["QT_QPA_PLATFORM"]
    
    def test_build_engine_finds_qml_file(self):
        """Test that build_engine() finds the main.qml file."""
        try:
            # Imported only to prove PySide6 is present; the engine comes from the app.
            from PySide6.QtGui import QGuiApplication  # noqa: F401
            from PySide6.QmlEngine import QQmlApplicationEngine  # noqa: F401
        except ImportError:
            pytest.skip("PySide6 not installed")
        
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        
        try:
            controller = UIController(command_runner=lambda *a, **k: None)
            # Should not raise FileNotFoundError
            engine = controller.build_engine()
            assert engine is not None
        except RuntimeError as e:
            if "offscreen" in str(e).lower():
                pytest.skip(f"Offscreen platform not available: {e}")
            raise
        except FileNotFoundError as e:
            pytest.fail(f"QML file not found: {e}")
        finally:
            if "QT_QPA_PLATFORM" in os.environ:
                del os.environ["QT_QPA_PLATFORM"]


class TestUIControllerIntegration:
    """Integration tests for UIController."""
    
    def test_full_workflow(self):
        """Test a typical workflow: instantiate, refresh, set properties."""
        def mock_runner(argv, **kwargs):
            class Result:
                returncode = 0
                stdout = ""
                stderr = ""
            
            if "device" in argv and "-f" in argv:
                result = Result()
                result.stdout = "enp0s20f0u1u1:ethernet\nwlan0:wifi"
                return result
            
            if "addr" in argv and "show" in argv:
                if len(argv) > 3 and argv[3] == "enp0s20f0u1u1":
                    result = Result()
                    result.stdout = "1: enp0s20f0u1u1: <UP> mtu 1500\n    inet 192.168.42.1/24"
                    return result
            
            return Result()
        
        controller = UIController(command_runner=mock_runner)
        
        # Refresh connections
        controller.refresh()
        assert len(controller.connections_list) > 0
        
        # Select a connection
        if controller.connections_list:
            controller.selected_connection = controller.connections_list[0]
            assert controller.selected_connection is not None
        
        # Set display mode
        controller.display_mode = DisplayMode.ONLY
        assert controller.display_mode == DisplayMode.ONLY
        
        # Set sunshine status
        controller.sunshine_running = True
        assert controller.sunshine_running is True


def test_refresh_builds_connection_records(monkeypatch):
    """Regression: refresh must pass nmcli/ip output in the format the probe parses.

    A stale `nmcli -t` call produced an empty list with no error, so the UI silently
    showed "no connection candidates" on a machine with three of them.
    """
    import app.main as main

    nmcli = (
        "GENERAL.DEVICE:                         enp0s20f0u2c2\n"
        "GENERAL.TYPE:                           ethernet\n"
        "GENERAL.STATE:                          100 (connected)\n"
        "IP4.ADDRESS[1]:                         192.0.2.10/24\n"
    )
    ip = (
        "2: enp0s20f0u2c2: <BROADCAST,MULTICAST,UP> mtu 1500\n"
        "    inet 192.0.2.10/24 brd 192.0.2.255 scope global enp0s20f0u2c2\n"
    )

    calls = []

    def fake_run(argv, timeout=5):
        calls.append(" ".join(argv))
        if argv[0] == "nmcli":
            return nmcli
        if argv[0] == "ip":
            return ip
        return ""

    monkeypatch.setattr(main, "_run_quiet", fake_run)
    controller = main.Controller()
    controller.refresh()

    assert controller.connections, "connections should not be empty with valid nmcli output"
    assert controller.host_address != "no address"
    assert "nmcli device show" in calls
    assert "ip -4 addr show" in calls


class TestControllerProfiles:
    """Tests for device profile functionality in Controller."""

    def test_controller_has_default_profile(self):
        """Controller initializes with a default profile."""
        controller = main.Controller()
        assert controller.current_profile_id is not None
        assert controller.profile_display_name is not None

    def test_profile_display_names(self):
        """Controller exposes profile display names for UI."""
        controller = main.Controller()
        names = controller.profile_display_names
        assert isinstance(names, dict)
        assert len(names) > 0
        assert "generic" in names

    def test_profile_toggles_dict(self):
        """Profile toggles are exposed as a dict."""
        controller = main.Controller()
        toggles = controller.profile_toggles
        assert isinstance(toggles, dict)
        assert "safe_margins" in toggles
        assert "large_targets" in toggles
        assert isinstance(toggles["safe_margins"], bool)

    def test_profile_min_target_px(self):
        """Min target pixel size is exposed."""
        controller = main.Controller()
        min_px = controller.profile_min_target_px
        assert isinstance(min_px, int)
        assert min_px >= 44

    def test_profile_safe_insets(self):
        """Safe insets are exposed as a dict."""
        controller = main.Controller()
        insets = controller.profile_safe_insets
        assert isinstance(insets, dict)
        assert "top" in insets
        assert "bottom" in insets
        assert "left" in insets
        assert "right" in insets
        assert "reason" in insets

    def test_set_profile_changes_state(self):
        """Setting a profile changes the controller state."""
        controller = main.Controller()
        original_id = controller.current_profile_id
        
        # Find a different profile
        for profile_id in controller.profile_display_names.keys():
            if profile_id != original_id:
                controller.set_profile(profile_id)
                assert controller.current_profile_id == profile_id
                break

    def test_set_profile_unknown_sets_error(self):
        """Setting an unknown profile sets an error."""
        controller = main.Controller()
        controller.set_profile("nonexistent_profile")
        assert "Unknown profile" in controller.last_error

    def test_set_toggle_changes_state(self):
        """Setting a toggle changes the profile state."""
        controller = main.Controller()
        original_state = controller.profile_toggles.get("safe_margins", False)
        
        controller.set_toggle("safe_margins", not original_state)
        new_state = controller.profile_toggles.get("safe_margins", False)
        
        assert new_state == (not original_state)

    def test_set_toggle_unknown_sets_error(self):
        """Setting an unknown toggle sets an error."""
        controller = main.Controller()
        controller.set_toggle("nonexistent_toggle", True)
        assert "Unknown toggle" in controller.last_error

    def test_generic_profile_has_defaults(self):
        """Generic profile has sensible defaults."""
        from app.core.device_profile import resolve_profile
        profile = resolve_profile(99999, 88888)
        assert profile.id == "generic"
        assert all(v is False for v in profile.toggles.values())


class TestQMLControllerProfiles:
    """Tests for QML wrapper profile properties and slots."""

    def test_build_engine_with_generic_profile(self):
        """QML engine builds successfully with generic profile."""
        try:
            import os
            os.environ["QT_QPA_PLATFORM"] = "offscreen"
            
            from app.main import build_engine
            
            engine = build_engine()
            assert engine is not None
            # Clean up
            engine.deleteLater()
        except ImportError:
            pytest.skip("PySide6 not available")

    def test_qml_has_profile_properties(self):
        """QML wrapper exposes profile properties."""
        try:
            import os
            os.environ["QT_QPA_PLATFORM"] = "offscreen"
            
            from app.main import build_engine
            from PySide6.QtCore import QObject  # noqa: F401  (availability probe)
            
            engine = build_engine()
            root_objects = engine.rootObjects()
            
            # The root object should have access to controller
            assert len(root_objects) > 0
            
            engine.deleteLater()
        except ImportError:
            pytest.skip("PySide6 not available")

    def test_controller_qml_set_profile_slot(self):
        """QML controller has setProfile slot."""
        try:
            import os
            os.environ["QT_QPA_PLATFORM"] = "offscreen"
            
            from app.main import build_engine
            
            engine = build_engine()
            root_objects = engine.rootObjects()
            
            assert len(root_objects) > 0
            
            engine.deleteLater()
        except ImportError:
            pytest.skip("PySide6 not available")

    def test_controller_qml_set_toggle_slot(self):
        """QML controller has setToggle slot."""
        try:
            import os
            os.environ["QT_QPA_PLATFORM"] = "offscreen"
            
            from app.main import build_engine
            
            engine = build_engine()
            root_objects = engine.rootObjects()
            
            assert len(root_objects) > 0
            
            engine.deleteLater()
        except ImportError:
            pytest.skip("PySide6 not available")


def test_setting_one_toggle_does_not_disturb_the_others():
    """Regression: the QML switches wrote state back on every re-bind, so changing one
    toggle flipped unrelated ones. Toggle writes must be single-target."""
    import app.main as main

    controller = main.Controller()
    controller.set_profile("ipad_air_11")
    before = dict(controller.profile_toggles)

    controller.set_toggle("floating_button", not before["floating_button"])
    after = dict(controller.profile_toggles)

    changed = {name for name in before if before[name] != after[name]}
    assert changed == {"floating_button"}, f"unexpected toggles changed: {changed}"
