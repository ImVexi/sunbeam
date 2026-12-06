"""B06: the guard timer must not poll every 5 s."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UNITS = ROOT / "packaging" / "systemd"


def _seconds(text):
    m = re.search(r"OnUnitInactiveSec=(\d+)s", text)
    assert m, "timer must use OnUnitInactiveSec (backs off while a run is slow)"
    return int(m.group(1))


def test_timer_interval_at_least_30s():
    text = (UNITS / "sunbeam-guard.timer").read_text()
    assert _seconds(text) >= 30
    assert "OnUnitActiveSec=5s" not in text


def test_service_runs_reconcile():
    assert "vdisplay reconcile" in (UNITS / "sunbeam-guard.service").read_text()


def test_installer_deploys_tracked_units():
    assert "packaging/systemd/sunbeam-guard.timer" in (ROOT / "packaging" / "install.sh").read_text()
