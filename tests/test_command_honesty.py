"""Commands must not claim success, or change displayed state, when the work failed."""

from types import SimpleNamespace

import pytest

from app import main as app_main
from app.core import display as display_mod
from app.core.service import AppService, ServiceError


class FailingController:
    display_mode = "idle"
    last_error = "kscreen-doctor missing"
    display_targets = []

    def set_display_mode(self, mode):
        return False

    def start_stream(self):
        return False

    def stop_stream(self):
        return False


def _svc(controller):
    svc = AppService.__new__(AppService)
    svc.controller = controller
    return svc


@pytest.mark.parametrize("call,args", [("_display_mode", {"mode": "only"}), ("_stream_start", {}), ("_stream_stop", {})])
def test_service_raises_when_controller_reports_failure(call, args):
    with pytest.raises(ServiceError) as err:
        getattr(_svc(FailingController()), call)(args)
    assert "kscreen-doctor missing" in str(err.value)


def test_display_mode_not_set_when_layout_command_fails(monkeypatch):
    ctl = app_main.Controller()
    plan = display_mod.DisplayPlan(display_mod.DisplayMode.EXTENDED, ["kscreen-doctor", "output.X.enable"], [])
    monkeypatch.setattr(display_mod.DisplayManager, "plan_mode", lambda self, mode, target=None: plan)
    monkeypatch.setattr(app_main, "_run_ok", lambda argv, timeout=10: False)
    assert ctl.set_display_mode("extended") is False
    assert ctl.display_mode == "idle"
    assert "layout change failed" in ctl.last_error


def test_stop_failure_does_not_relayout_the_desktop(monkeypatch):
    import app.core.sunshine as sun

    class Mgr:
        def stop(self):
            return False

    monkeypatch.setattr(sun, "SunshineManager", Mgr)
    ctl = app_main.Controller()
    called = []
    monkeypatch.setattr(ctl, "_restore_local_display", lambda: called.append(1))
    assert ctl.stop_stream() is False
    assert not called and "stop failed" in ctl.last_error
