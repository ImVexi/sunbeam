"""Resolution handling for the KWin virtual monitor.

These tests pin the rules that hardware taught us: the size is whatever the caller asks
for, nothing silently substitutes a "supported" preset, and a refresh rate KWin cannot
provide is reported as unhonoured instead of pretended.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.core.vdisplay import (
    PRESETS,
    SUPPORTED_REFRESH_HZ,
    VDisplay,
    VDisplayError,
    VirtualDisplayRequest,
)


class FakeRunner:
    def __init__(self, returncode=0, stdout="ok", stderr=""):
        self.calls = []
        self._result = SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)

    def __call__(self, argv, **kwargs):
        self.calls.append(list(argv))
        return self._result


def test_parse_plain_size():
    assert VirtualDisplayRequest.parse("2360x1640").size == "2360x1640"


def test_parse_odd_sizes_are_allowed():
    for spec in ("1640x2360", "3440x1440", "3840x2160", "777x333"):
        req = VirtualDisplayRequest.parse(spec)
        assert req.size == spec


def test_parse_with_refresh_keeps_value_but_flags_non_native():
    req = VirtualDisplayRequest.parse("2360x1640@120")
    assert req.refresh_hz == 120
    assert req.refresh_is_native is False


def test_native_refresh_is_recognised():
    assert VirtualDisplayRequest.parse("2360x1640@60").refresh_is_native is True
    assert SUPPORTED_REFRESH_HZ == (60,)


@pytest.mark.parametrize("spec", ["", "abc", "1920", "x1080", "1920x@60", "1920x1080@x"])
def test_bad_specs_raise(spec):
    with pytest.raises(VDisplayError):
        VirtualDisplayRequest.parse(spec)


def test_zero_or_negative_dimensions_rejected():
    with pytest.raises(VDisplayError):
        VirtualDisplayRequest(0, 1080)
    with pytest.raises(VDisplayError):
        VirtualDisplayRequest(1920, -1)


def test_presets_cover_ipad_and_common_sizes():
    assert PRESETS["ipad"] == (2360, 1640)
    assert PRESETS["1080p"] == (1920, 1080)
    assert PRESETS["1440p"] == (2560, 1440)
    assert PRESETS["4k"] == (3840, 2160)


def test_unknown_preset_raises():
    with pytest.raises(VDisplayError):
        VirtualDisplayRequest.from_preset("8k")


def test_client_env_is_read():
    req = VirtualDisplayRequest.from_client_env(
        {"SUNSHINE_CLIENT_WIDTH": "1640", "SUNSHINE_CLIENT_HEIGHT": "2360", "SUNSHINE_CLIENT_FPS": "90"}
    )
    assert req is not None
    assert req.size == "1640x2360"
    assert req.refresh_hz == 90


def test_client_env_absent_returns_none():
    assert VirtualDisplayRequest.from_client_env({}) is None
    assert VirtualDisplayRequest.from_client_env({"SUNSHINE_CLIENT_WIDTH": "nope",
                                                  "SUNSHINE_CLIENT_HEIGHT": "1640"}) is None


def test_apply_passes_size_to_script():
    runner = FakeRunner()
    vd = VDisplay(script="/usr/local/bin/vdisplay", runner=runner)
    vd.apply(VirtualDisplayRequest(2360, 1640))
    assert runner.calls == [["/usr/local/bin/vdisplay", "res", "2360x1640"]]


def test_apply_passes_scale_when_not_one():
    runner = FakeRunner()
    vd = VDisplay(script="vdisplay", runner=runner)
    vd.apply(VirtualDisplayRequest(2360, 1640, scale=1.5))
    assert runner.calls[0][-2:] == ["--scale", "1.5"]


def test_apply_reports_failure_reason():
    runner = FakeRunner(returncode=2, stdout="", stderr="virtual monitor did not appear")
    vd = VDisplay(script="vdisplay", runner=runner)
    with pytest.raises(VDisplayError, match="did not appear"):
        vd.apply(VirtualDisplayRequest(2360, 1640))


def test_match_client_uses_env_and_not_a_preset():
    runner = FakeRunner()
    vd = VDisplay(script="vdisplay", runner=runner)
    vd.match_client({"SUNSHINE_CLIENT_WIDTH": "2732", "SUNSHINE_CLIENT_HEIGHT": "2048"})
    assert runner.calls[0][-1] == "2732x2048"


def test_match_client_without_env_raises():
    vd = VDisplay(script="vdisplay", runner=FakeRunner())
    with pytest.raises(VDisplayError):
        vd.match_client({})


def test_unknown_mode_rejected():
    vd = VDisplay(script="vdisplay", runner=FakeRunner())
    with pytest.raises(VDisplayError):
        vd.mode("spanning")


# ---- size catalogue and persisted geometry ---------------------------------

def test_current_size_reads_the_saved_geometry(tmp_path):
    conf = tmp_path / "vdisplay.conf"
    conf.write_text("mode=extended\nwidth=2360\nheight=1640\nscale=1\n")
    assert VDisplay(script="vdisplay", conf_path=str(conf)).current_size() == "2360x1640"


def test_current_size_is_empty_without_a_config(tmp_path):
    assert VDisplay(script="vdisplay", conf_path=str(tmp_path / "missing.conf")).current_size() == ""


def test_catalogue_leads_with_the_client_option():
    entries = VDisplay(script="vdisplay").catalogue()
    assert entries[0]["name"] == "client"
    assert entries[0]["size"] == ""
    assert any(e["name"] == "1080p" and e["size"] == "1920x1080" for e in entries)


def test_catalogue_offers_every_preset():
    names = {e["name"] for e in VDisplay(script="vdisplay").catalogue()}
    assert names == {"client", *PRESETS.keys()}


def test_set_manual_writes_the_flag_without_losing_other_keys(tmp_path):
    conf = tmp_path / "vdisplay.conf"
    conf.write_text("mode=only\nwidth=2360\nheight=1640\nscale=1\n")
    VDisplay(script="vdisplay", conf_path=str(conf)).set_manual(False)

    values = dict(
        line.split("=", 1) for line in conf.read_text().splitlines() if "=" in line
    )
    assert values["manual"] == "0"
    assert values["mode"] == "only"
    assert values["width"] == "2360"


def test_live_reports_the_output_name():
    runner = FakeRunner(stdout="Virtual-Monitor\n")
    display = VDisplay(script="/usr/bin/vdisplay", runner=runner)

    assert display.live() == "Virtual-Monitor"
    assert runner.calls[0][-1] == "live"


def test_live_without_an_output_is_an_empty_answer_not_an_error():
    """No virtual monitor is a valid answer, not a failure to report."""
    runner = FakeRunner(stdout="")
    display = VDisplay(script="/usr/bin/vdisplay", runner=runner)

    assert display.live() == ""


def test_stop_runs_the_undo_command():
    runner = FakeRunner(stdout="virtual display removed; panel restored")
    display = VDisplay(script="/usr/bin/vdisplay", runner=runner)

    display.stop()

    assert runner.calls[0][-1] == "stop"


def test_forced_stop_passes_flag_per_call_and_leaves_os_environ_alone(monkeypatch):
    import os

    monkeypatch.delenv("VD_FORCE_TEARDOWN", raising=False)
    seen = {}

    def runner(argv, **kwargs):
        seen["env"] = kwargs.get("env")
        seen["process_env"] = os.environ.get("VD_FORCE_TEARDOWN")
        return SimpleNamespace(returncode=0, stdout="ok", stderr="")

    display = VDisplay(runner=runner, script="/bin/true") if "script" in VDisplay.__init__.__code__.co_varnames else None
    if display is None:
        display = VDisplay(runner=runner)
        display._script = "/bin/true"
    display.stop(force=True)
    assert seen["env"]["VD_FORCE_TEARDOWN"] == "1"
    assert seen["process_env"] is None
    assert "VD_FORCE_TEARDOWN" not in os.environ
