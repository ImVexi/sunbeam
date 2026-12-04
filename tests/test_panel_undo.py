"""Solo mode must leave a way back on disk before the panel goes dark."""

from types import SimpleNamespace

import pytest

from app import main as app_main
from app.core import connectors


@pytest.fixture
def sysfs(tmp_path, monkeypatch):
    drm = tmp_path / "drm" / "card0-eDP-1"
    drm.mkdir(parents=True)
    (drm / "status").write_text("connected\n")
    (drm / "enabled").write_text("enabled\n")
    bl = tmp_path / "bl" / "intel_backlight"
    bl.mkdir(parents=True)
    (bl / "bl_power").write_text("0\n")
    state = tmp_path / "cfg" / "vd-panel.state"
    monkeypatch.setenv("SUNBEAM_PANEL_STATE", str(state))
    drm_root, bl_root = str(tmp_path / "drm"), str(tmp_path / "bl")
    real_scan, real_verify = connectors.scan_connectors, connectors.verify_state
    real_first, real_restore = connectors.first_backlight, connectors.restore_panel
    monkeypatch.setattr(connectors, "scan_connectors", lambda root=drm_root: real_scan(root))
    monkeypatch.setattr(connectors, "first_backlight", lambda root=bl_root: real_first(bl_root))
    monkeypatch.setattr(
        connectors, "verify_state",
        lambda name, want, conns=None, backlight_root=bl_root: real_verify(name, want, conns, bl_root),
    )
    monkeypatch.setattr(
        connectors, "restore_panel",
        lambda runner=None, **kw: real_restore(
            runner=runner, drm_root=drm_root, backlight_root=bl_root, **kw),
    )
    return SimpleNamespace(drm=drm, bl=bl, state=state, root=tmp_path)


def fake_run(sysfs, works=True, log=None):
    def run(argv, **kw):
        if log is not None:
            log.append(sysfs.state.exists())
        if works:
            if "connector" in argv:
                st = argv[argv.index("connector") + 2]
                (sysfs.drm / "status").write_text(("connected" if st == "on" else "disconnected") + "\n")
            elif "backlight" in argv:
                (sysfs.bl / "bl_power").write_text(argv[-1] + "\n")
        return SimpleNamespace(returncode=0 if works else 1, stdout="", stderr="")

    return run


def test_record_undo_contents(sysfs):
    connectors.record_undo("eDP-1")
    rec = connectors.read_undo()
    assert rec["drm"] == "card0-eDP-1" and rec["bl"] == "intel_backlight"


def test_restore_keeps_record_when_panel_stays_dark(sysfs):
    connectors.record_undo("eDP-1")
    (sysfs.drm / "status").write_text("disconnected\n")
    ok, _ = connectors.restore_panel(runner=fake_run(sysfs, works=False))
    assert not ok and sysfs.state.exists()
    ok, _ = connectors.restore_panel(runner=fake_run(sysfs))
    assert ok and not sysfs.state.exists()
    assert (sysfs.drm / "status").read_text().strip() == "connected"


def test_controller_records_undo_before_first_write(sysfs, monkeypatch):
    seen = []
    monkeypatch.setattr(connectors.subprocess, "run", fake_run(sysfs, log=seen))
    ctl = app_main.Controller()
    assert ctl._apply_panel_ops(connectors.plan_solo("eDP-1"))
    assert seen and all(seen)
    assert sysfs.state.exists()
    # "crash", then next startup: the panel comes back and the record goes away
    assert (sysfs.drm / "status").read_text().strip() == "disconnected"
    assert ctl.recover_panel()
    assert (sysfs.drm / "status").read_text().strip() == "connected"
    assert not sysfs.state.exists()


def test_failed_solo_write_reports_and_keeps_panel_recoverable(sysfs, monkeypatch):
    monkeypatch.setattr(connectors.subprocess, "run", fake_run(sysfs, works=False))
    ctl = app_main.Controller()
    assert not ctl._apply_panel_ops(connectors.plan_solo("eDP-1"))
    assert "did not change" in ctl.last_error
    assert (sysfs.drm / "status").read_text().strip() == "connected"


def test_restore_tries_card_qualified_name_first(sysfs):
    connectors.record_undo("eDP-1")
    calls = []

    def run(argv, **kw):
        calls.append(list(argv))
        return fake_run(sysfs)(argv, **kw)

    ok, _ = connectors.restore_panel(runner=run)
    assert ok and calls[0][-2:] == ["card0-eDP-1", "on"]
