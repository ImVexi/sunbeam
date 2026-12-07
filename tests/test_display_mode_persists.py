"""Choosing Extended/Solo in the app must survive the next stream connect."""
from types import SimpleNamespace

import app.core.vdisplay as vd
from app.main import Controller


def test_set_display_mode_saves_choice_for_vdisplay(monkeypatch):
    calls = []

    class FakeVD:
        def mode(self, name):
            calls.append(name)
            raise vd.VDisplayError("no virtual output")

    monkeypatch.setattr(vd, "VDisplay", FakeVD)
    import app.core.display as display
    monkeypatch.setattr(display.DisplayManager, "plan_mode",
                        lambda self, mode, target=None: SimpleNamespace(panel_ops=[], argv=[]))
    c = Controller.__new__(Controller)
    c.runner = None
    c._display_target = ""
    c._display_mode = "idle"
    c.last_error = ""
    c.set_display_mode("extended")
    assert calls == ["extended"]
    assert c.last_error == ""


def test_mode_is_saved_even_when_the_layout_plan_fails(monkeypatch):
    """An early return in the KScreen plan must not leave Solo saved and the panel dark."""
    calls = []

    class FakeVD:
        def mode(self, name):
            calls.append(name)
            return "mode=" + name

    monkeypatch.setattr(vd, "VDisplay", FakeVD)
    import app.core.display as display

    def boom(self, mode, target=None):
        raise RuntimeError("kscreen busy")

    monkeypatch.setattr(display.DisplayManager, "plan_mode", boom)
    c = Controller.__new__(Controller)
    c.runner = None
    c._display_target = ""
    c._display_mode = "only"
    c.last_error = ""
    c.set_display_mode("extended")
    assert calls == ["extended"]
