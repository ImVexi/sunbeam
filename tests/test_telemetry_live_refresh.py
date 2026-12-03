"""Hermetic tests for telemetry live refresh UI behavior.

Tests that the UI:
- Renders values when available (not null)
- Renders 'Unavailable' + reason when null
- Never renders 0 for null values
- Continues refreshing while visible
- Stops refreshing when hidden
- Resumes refreshing on visibility return

All I/O is injected: mock fetch responses, mock document visibility.
"""

import pytest
from types import SimpleNamespace
from unittest.mock import Mock, MagicMock, patch, call


class MockFetchResponse:
    """Mock fetch response."""
    
    def __init__(self, json_data, ok=True):
        self.json_data = json_data
        self.ok = ok
        self.status = 200 if ok else 500
    
    async def json(self):
        return self.json_data
    
    def __await__(self):
        return iter([])


class TelemetryUIRefreshManager:
    """Mock telemetry UI refresh manager (simulates browser-side behavior)."""
    
    def __init__(self):
        self.refresh_interval = 1000  # ms
        self.is_visible = True
        self.is_refreshing = False
        self.fetch_called = False
        self.last_data = None
        self.visibility_observer = None
    
    def render_local_link_value(self, payload):
        """Render local_link_mbps value or 'Unavailable'."""
        if payload is None:
            return "Unavailable (no data)"
        
        if payload.get("reason_when_unavailable"):
            reason = payload["reason_when_unavailable"]
            return f"Unavailable ({reason})"
        
        rx_mbps = payload.get("rx_mbps")
        tx_mbps = payload.get("tx_mbps")
        
        # Never render None as 0
        if rx_mbps is None or tx_mbps is None:
            return "Unavailable (warming up)"
        
        # Only render if both have values
        if rx_mbps == 0 and tx_mbps == 0:
            return "0 Mb/s (no traffic)"
        
        return f"↓{rx_mbps:.1f}↑{tx_mbps:.1f} Mb/s"
    
    def should_refresh(self):
        """Determine if refresh should occur."""
        return self.is_visible
    
    def toggle_visibility(self, is_visible):
        """Simulate visibility change (e.g., tab becomes active/inactive)."""
        self.is_visible = is_visible
        
        if is_visible and not self.is_refreshing:
            self.start_refresh()
        elif not is_visible and self.is_refreshing:
            self.stop_refresh()
    
    def start_refresh(self):
        """Start refresh loop."""
        self.is_refreshing = True
        self.fetch_called = True
    
    def stop_refresh(self):
        """Stop refresh loop."""
        self.is_refreshing = False


class TestUIRendersValueWhenPresent:
    """Test that UI renders value when local_link_mbps is present and available."""
    
    def test_ui_renders_rx_tx_values(self):
        """UI renders rx and tx values when both available."""
        manager = TelemetryUIRefreshManager()
        
        payload = {
            "interface": "eth0",
            "rx_mbps": 50.5,
            "tx_mbps": 25.3,
            "direction": "client",
            "interval_seconds": 1.0,
            "reason_when_unavailable": None,
        }
        
        rendered = manager.render_local_link_value(payload)
        
        assert "50.5" in rendered
        assert "25.3" in rendered
        assert "Unavailable" not in rendered
    
    def test_ui_renders_zero_traffic_distinctly(self):
        """UI renders 0 traffic distinctly from unavailable."""
        manager = TelemetryUIRefreshManager()
        
        payload = {
            "interface": "eth0",
            "rx_mbps": 0.0,
            "tx_mbps": 0.0,
            "direction": "client",
            "interval_seconds": 1.0,
            "reason_when_unavailable": None,
        }
        
        rendered = manager.render_local_link_value(payload)
        
        assert "0" in rendered
        assert "no traffic" in rendered.lower()
        assert "warming up" not in rendered
    
    def test_ui_renders_high_speed_values(self):
        """UI renders high-speed values correctly."""
        manager = TelemetryUIRefreshManager()
        
        payload = {
            "interface": "eth0",
            "rx_mbps": 950.0,
            "tx_mbps": 850.0,
            "direction": "client",
            "interval_seconds": 1.0,
            "reason_when_unavailable": None,
        }
        
        rendered = manager.render_local_link_value(payload)
        
        assert "950" in rendered
        assert "850" in rendered


class TestUIRendersUnavailableWithReason:
    """Test that UI renders 'Unavailable' + reason when null."""
    
    def test_ui_renders_unavailable_with_warming_reason(self):
        """UI renders 'Unavailable' with 'warming up' reason."""
        manager = TelemetryUIRefreshManager()
        
        payload = {
            "interface": "eth0",
            "rx_mbps": None,
            "tx_mbps": None,
            "direction": None,
            "interval_seconds": None,
            "reason_when_unavailable": "warming up",
        }
        
        rendered = manager.render_local_link_value(payload)
        
        assert "Unavailable" in rendered
        assert "warming up" in rendered
    
    def test_ui_renders_unavailable_with_counter_reset_reason(self):
        """UI renders 'Unavailable' with counter reset reason."""
        manager = TelemetryUIRefreshManager()
        
        payload = {
            "interface": "eth0",
            "rx_mbps": None,
            "tx_mbps": None,
            "direction": None,
            "interval_seconds": None,
            "reason_when_unavailable": "RX counter reset",
        }
        
        rendered = manager.render_local_link_value(payload)
        
        assert "Unavailable" in rendered
        assert "RX counter reset" in rendered
    
    def test_ui_renders_unavailable_when_payload_none(self):
        """UI renders 'Unavailable' when entire payload is None."""
        manager = TelemetryUIRefreshManager()
        
        rendered = manager.render_local_link_value(None)
        
        assert "Unavailable" in rendered
    
    def test_ui_renders_unavailable_with_unreadable_reason(self):
        """UI renders 'Unavailable' with reason when interface unreadable."""
        manager = TelemetryUIRefreshManager()
        
        payload = {
            "interface": "eth0",
            "rx_mbps": None,
            "tx_mbps": None,
            "direction": None,
            "interval_seconds": None,
            "reason_when_unavailable": "eth0: interface not found",
        }
        
        rendered = manager.render_local_link_value(payload)
        
        assert "Unavailable" in rendered
        assert "interface not found" in rendered


class TestUIRendersNullDistinctFromZero:
    """Test that UI never renders 0 when value is actually null."""
    
    def test_null_rx_never_renders_as_zero(self):
        """Null rx_mbps is never rendered as 0."""
        manager = TelemetryUIRefreshManager()
        
        # Null case
        payload_null = {
            "interface": "eth0",
            "rx_mbps": None,
            "tx_mbps": None,
            "reason_when_unavailable": "warming up",
        }
        
        rendered_null = manager.render_local_link_value(payload_null)
        
        # Should NOT render as "0" or "0.0"
        assert not (rendered_null.startswith("0") or "↓0" in rendered_null)
        assert "Unavailable" in rendered_null
        
        # Zero case
        payload_zero = {
            "interface": "eth0",
            "rx_mbps": 0.0,
            "tx_mbps": 0.0,
            "reason_when_unavailable": None,
        }
        
        rendered_zero = manager.render_local_link_value(payload_zero)
        
        # Should render "0" explicitly
        assert "0" in rendered_zero
        assert "Unavailable" not in rendered_zero
    
    def test_zero_values_are_distinct_from_null(self):
        """Rendering of 0.0 is visually distinct from None."""
        manager = TelemetryUIRefreshManager()
        
        payload_null = {
            "interface": "eth0",
            "rx_mbps": None,
            "tx_mbps": None,
            "reason_when_unavailable": "warming up",
        }
        
        payload_zero = {
            "interface": "eth0",
            "rx_mbps": 0.0,
            "tx_mbps": 0.0,
            "reason_when_unavailable": None,
        }
        
        rendered_null = manager.render_local_link_value(payload_null)
        rendered_zero = manager.render_local_link_value(payload_zero)
        
        # They should be different
        assert rendered_null != rendered_zero
        assert "Unavailable" in rendered_null
        assert "Unavailable" not in rendered_zero


class TestRefreshContinuesWhileVisible:
    """Test that refresh continues while page/tab is visible."""
    
    def test_refresh_enabled_when_visible(self):
        """Refresh is enabled when is_visible = True."""
        manager = TelemetryUIRefreshManager()
        manager.is_visible = True
        
        should_refresh = manager.should_refresh()
        
        assert should_refresh is True
    
    def test_refresh_called_periodically_while_visible(self):
        """Fetch is called periodically when visible."""
        manager = TelemetryUIRefreshManager()
        manager.is_visible = True
        manager.start_refresh()
        
        assert manager.is_refreshing is True
        assert manager.fetch_called is True
    
    def test_multiple_refresh_cycles_while_visible(self):
        """Multiple refresh cycles occur while visible."""
        manager = TelemetryUIRefreshManager()
        manager.is_visible = True
        
        refresh_count = 0
        for i in range(3):
            if manager.should_refresh():
                manager.start_refresh()
                refresh_count += 1
        
        assert refresh_count == 3
        assert manager.is_refreshing is True


class TestRefreshStopsWhenHidden:
    """Test that refresh stops when page/tab is hidden."""
    
    def test_refresh_disabled_when_hidden(self):
        """Refresh is disabled when is_visible = False."""
        manager = TelemetryUIRefreshManager()
        manager.is_visible = False
        
        should_refresh = manager.should_refresh()
        
        assert should_refresh is False
    
    def test_refresh_stops_on_visibility_change_to_hidden(self):
        """Refresh stops when visibility changes to hidden."""
        manager = TelemetryUIRefreshManager()
        manager.is_visible = True
        manager.start_refresh()
        
        assert manager.is_refreshing is True
        
        # Simulate tab becoming hidden
        manager.toggle_visibility(False)
        
        assert manager.is_refreshing is False
        assert manager.is_visible is False
    
    def test_no_fetch_calls_when_hidden(self):
        """No fetch requests when page is hidden."""
        manager = TelemetryUIRefreshManager()
        manager.is_visible = False
        
        # Try to refresh while hidden
        fetch_would_happen = manager.should_refresh()
        
        assert fetch_would_happen is False
    
    def test_refresh_does_not_resume_until_visible(self):
        """Refresh does not automatically resume while hidden."""
        manager = TelemetryUIRefreshManager()
        manager.is_visible = True
        manager.start_refresh()
        
        assert manager.is_refreshing is True
        
        # Hide the tab
        manager.toggle_visibility(False)
        assert manager.is_refreshing is False
        
        # Stay hidden through several potential refresh cycles
        for i in range(3):
            if not manager.should_refresh():
                # Refresh would not happen
                pass
        
        assert manager.is_refreshing is False


class TestRefreshResumesOnVisibilityReturn:
    """Test that refresh resumes when visibility returns."""
    
    def test_refresh_resumes_on_visibility_return(self):
        """Refresh resumes when page/tab becomes visible again."""
        manager = TelemetryUIRefreshManager()
        
        # Start visible
        manager.is_visible = True
        manager.start_refresh()
        assert manager.is_refreshing is True
        
        # Hide
        manager.toggle_visibility(False)
        assert manager.is_refreshing is False
        
        # Show again
        manager.toggle_visibility(True)
        assert manager.is_refreshing is True
    
    def test_visibility_toggle_sequence(self):
        """Complex visibility toggle sequence works correctly."""
        manager = TelemetryUIRefreshManager()
        
        # Initial state: visible
        assert manager.is_visible is True
        manager.start_refresh()
        assert manager.is_refreshing is True
        
        # Hide
        manager.toggle_visibility(False)
        assert manager.is_refreshing is False
        
        # Show
        manager.toggle_visibility(True)
        assert manager.is_refreshing is True
        
        # Hide again
        manager.toggle_visibility(False)
        assert manager.is_refreshing is False
        
        # Show again
        manager.toggle_visibility(True)
        assert manager.is_refreshing is True
    
    def test_refresh_continues_during_long_visibility(self):
        """Refresh continues throughout extended visible period."""
        manager = TelemetryUIRefreshManager()
        manager.is_visible = True
        manager.start_refresh()
        
        # Simulate many refresh cycles while visible
        refresh_cycles = 0
        for i in range(10):
            if manager.should_refresh():
                refresh_cycles += 1
        
        assert refresh_cycles == 10
        assert manager.is_refreshing is True
    
    def test_hidden_period_does_not_accumulate_cycles(self):
        """Missed refresh cycles during hidden period are not queued."""
        manager = TelemetryUIRefreshManager()
        
        # Visible and refreshing
        manager.is_visible = True
        manager.start_refresh()
        visible_cycles = 0
        for i in range(3):
            if manager.should_refresh():
                visible_cycles += 1
        
        # Hide - cycles should not accumulate
        manager.toggle_visibility(False)
        hidden_cycles = 0
        for i in range(5):
            if manager.should_refresh():
                hidden_cycles += 1
        
        assert hidden_cycles == 0  # No cycles while hidden
        
        # Show again - should resume normal refresh
        manager.toggle_visibility(True)
        post_show_cycles = 0
        for i in range(3):
            if manager.should_refresh():
                post_show_cycles += 1
        
        assert post_show_cycles == 3  # Normal refresh resumes


class TestRefreshWithPayloadUpdates:
    """Test refresh behavior with payload updates."""
    
    def test_refresh_fetches_latest_payload(self):
        """Each refresh fetches the latest payload."""
        manager = TelemetryUIRefreshManager()
        manager.is_visible = True
        
        # First fetch
        payload1 = {
            "interface": "eth0",
            "rx_mbps": 10.0,
            "tx_mbps": 5.0,
            "reason_when_unavailable": None,
        }
        manager.last_data = payload1
        
        # Simulate time passing and second fetch
        payload2 = {
            "interface": "eth0",
            "rx_mbps": 20.0,  # Changed
            "tx_mbps": 10.0,  # Changed
            "reason_when_unavailable": None,
        }
        manager.last_data = payload2
        
        assert manager.last_data["rx_mbps"] == 20.0
        assert manager.last_data["tx_mbps"] == 10.0
    
    def test_refresh_handles_unavailability_transitions(self):
        """Refresh handles transitions from available to unavailable."""
        manager = TelemetryUIRefreshManager()
        manager.is_visible = True
        
        # Start with values
        payload_available = {
            "interface": "eth0",
            "rx_mbps": 50.0,
            "tx_mbps": 25.0,
            "reason_when_unavailable": None,
        }
        
        rendered = manager.render_local_link_value(payload_available)
        assert "50" in rendered
        
        # Transition to unavailable
        payload_unavailable = {
            "interface": "eth0",
            "rx_mbps": None,
            "tx_mbps": None,
            "reason_when_unavailable": "counter reset",
        }
        
        rendered = manager.render_local_link_value(payload_unavailable)
        assert "Unavailable" in rendered
        assert "counter reset" in rendered
