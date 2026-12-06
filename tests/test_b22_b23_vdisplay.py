"""B22/B23 and the guard-timer text embedded in scripts/vdisplay."""

from pathlib import Path

from app.core.connectors import Connector
from app.core.display import write_panel_state

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "vdisplay"
UNIT = ROOT / "packaging" / "systemd" / "sunbeam-guard.timer"


def _script() -> str:
    return SCRIPT.read_text()


def test_embedded_timer_matches_the_tracked_unit():
    text = _script()
    marker = 'cat > "$UNIT_DIR/sunbeam-guard.timer" <<UNIT2\n'
    assert marker in text
    embedded = text.split(marker, 1)[1].split("\nUNIT2", 1)[0].strip().splitlines()
    tracked = [
        line for line in UNIT.read_text().splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    assert [line for line in embedded if line.strip()] == tracked


def test_embedded_timer_is_not_the_old_five_second_poll():
    text = _script()
    assert "OnUnitActiveSec=5s" not in text
    assert "OnUnitInactiveSec=30s" in text
    assert "AccuracySec=1s" not in text


def test_app_and_script_share_the_panel_state_format(tmp_path):
    connector = Connector("eDP-1", "/sys/class/drm/card0-eDP-1", "disconnected", "disabled")
    backlights = tmp_path / "backlight" / "intel_backlight"
    backlights.mkdir(parents=True)
    target = tmp_path / "sunshine" / "vd-panel.state"

    written = write_panel_state(
        [["sudo", "-n", "/usr/local/lib/sunbeam/display-priv", "connector", "eDP-1", "off"],
         ["sudo", "-n", "/usr/local/lib/sunbeam/display-priv", "backlight", "4"]],
        connectors=[connector],
        path=str(target),
        backlight_root=str(tmp_path / "backlight"),
    )

    assert written is True
    assert target.read_text() == "drm=card0-eDP-1\nbl=intel_backlight\n"
    # vdisplay reads the same two keys.
    text = _script()
    assert "sed -n 's/^drm=//p'" in text
    assert "sed -n 's/^bl=//p'" in text


def test_no_panel_state_is_written_for_a_restore_plan(tmp_path):
    connector = Connector("eDP-1", "/sys/class/drm/card0-eDP-1", "connected", "enabled")
    assert not write_panel_state(
        [["sudo", "-n", "display-priv", "connector", "eDP-1", "on"]],
        connectors=[connector],
        path=str(tmp_path / "state"),
        backlight_root=str(tmp_path),
    )


def test_sunshine_liveness_does_not_use_a_command_line_substring():
    text = _script()
    assert 'pgrep -f "/sunshine( |\\$)"' not in text
    assert "pgrep -x sunshine" in text
    assert "sunshine_running" in text


def test_station_count_only_looks_at_access_point_interfaces():
    text = _script()
    client_present = text.split("client_present() {", 1)[1].split("\n}", 1)[0]
    assert "type AP" in client_present
    assert "/sys/class/net/*" in client_present
