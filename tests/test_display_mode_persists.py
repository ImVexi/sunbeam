"""The Python side only asks vdisplay for a mode; it never lays the desktop out itself."""
import app.core.vdisplay as vd
from app.main import Controller


def _controller():
    c = Controller.__new__(Controller)
    c.runner = None
    c._display_target = ""
    c._display_mode = "idle"
    c._stream_live = False
    c.last_error = ""
    return c


def _fake(calls, fail=None):
    class FakeVD:
        def mode(self, name):
            calls.append(name)
            if fail:
                raise vd.VDisplayError(fail)
            return "mode=" + name

        def saved_mode(self):
            return calls[-1] if calls else "extended"

    return FakeVD


def test_each_mode_calls_vdisplay_mode_once(monkeypatch):
    for name in ("extended", "only", "idle"):
        calls = []
        monkeypatch.setattr(vd, "VDisplay", _fake(calls))
        c = _controller()
        c.set_display_mode(name)
        assert calls == [name]
        assert c.last_error == ""


def test_no_kscreen_plan_or_panel_ops_run_from_python(monkeypatch):
    import app.main as main
    calls = []
    monkeypatch.setattr(vd, "VDisplay", _fake(calls))
    ran = []
    monkeypatch.setattr(main, "_run_quiet", lambda *a, **k: ran.append(a) or "")
    c = _controller()
    c.set_display_mode("only")
    assert ran == []


def test_vdisplay_failure_is_reported_not_swallowed(monkeypatch):
    monkeypatch.setattr(vd, "VDisplay", _fake([], fail="panel still enabled after only"))
    c = _controller()
    c.set_display_mode("only")
    assert "panel still enabled" in c.last_error


def test_invalid_mode_is_rejected(monkeypatch):
    calls = []
    monkeypatch.setattr(vd, "VDisplay", _fake(calls))
    c = _controller()
    c.set_display_mode("sideways")
    assert calls == [] and "Invalid" in c.last_error


def test_reported_mode_is_the_conf_mode_while_streaming(monkeypatch, tmp_path):
    conf = tmp_path / "vdisplay.conf"
    conf.write_text("width=1536\nmode=only\n")
    real = vd.VDisplay
    monkeypatch.setattr(vd, "VDisplay", lambda: real(script="/bin/true", conf_path=str(conf)))
    c = _controller()
    c._display_mode = "extended"          # stale memory
    c._stream_live = True
    assert c.display_mode == "only"
    conf.write_text("width=1536\nmode=extended\n")
    assert c.display_mode == "extended"
    c._stream_live = False
    assert c.display_mode == "extended"   # falls back to memory, not asserted as a session


def test_restore_after_stream_asks_for_idle(monkeypatch):
    calls = []
    monkeypatch.setattr(vd, "VDisplay", _fake(calls))
    c = _controller()
    c._restore_local_display()
    assert calls == ["idle"] and c._display_mode == "idle"


def test_vdisplay_saved_mode_defaults_to_extended(tmp_path):
    v = vd.VDisplay(script="/bin/true", conf_path=str(tmp_path / "none.conf"))
    assert v.saved_mode() == "extended"
