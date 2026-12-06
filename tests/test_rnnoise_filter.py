"""RNNoise filter-chain generator: syntax shape, validation, install/diagnose."""

import os

import pytest

from app.core import rnnoise_filter as rn


def settings(**fields):
    base = {"source_node": "alsa_input.usb-mic", "plugin": "/usr/lib/ladspa/librnnoise_ladspa.so"}
    base.update(fields)
    return rn.RnnoiseSettings(**base)


def test_render_has_module_nodes_and_names():
    text = rn.render(settings())
    assert "libpipewire-module-filter-chain" in text
    assert "noise_suppressor_mono" in text
    assert "capture.sunbeam-rnnoise" in text
    assert 'node.name = "sunbeam-mic"' in text
    assert 'target.object = "alsa_input.usb-mic"' in text
    assert "audio.channels = 1" in text
    assert text.count("Audio/Source") == 1


def test_braces_are_balanced():
    text = rn.render(settings())
    assert text.count("{") == text.count("}")
    assert text.count("[") == text.count("]")


def test_stereo_selects_stereo_label():
    text = rn.render(settings(channels=2))
    assert "noise_suppressor_stereo" in text
    assert "audio.channels = 2" in text


def test_parameters_are_rendered():
    text = rn.render(settings(vad_threshold=35.5, grace_ms=125, retroactive_ms=40))
    assert '"VAD Threshold (%)" = 35.5' in text
    assert '"VAD Grace Period (ms)" = 125' in text
    assert '"Retroactive VAD Grace (ms)" = 40' in text


def test_output_is_deterministic():
    assert rn.render(settings()) == rn.render(settings())


def test_names_are_escaped():
    text = rn.render(settings(output_name="safe", plugin='/tmp/a"b\\c'))
    assert 'plugin = "/tmp/a\\"b\\\\c"' in text


@pytest.mark.parametrize("fields,message", [
    ({"channels": 3}, "channels"),
    ({"output_name": "has space"}, "output_name"),
    ({"output_name": "a/b"}, "output_name"),
    ({"source_node": "bad node"}, "source_node"),
    ({"vad_threshold": -1}, "vad_threshold"),
    ({"vad_threshold": 101}, "vad_threshold"),
    ({"grace_ms": -1}, "grace_ms"),
    ({"sample_rate": 96000}, "sample_rate"),
    ({"plugin": ""}, "plugin"),
])
def test_validation_rejects(fields, message):
    with pytest.raises(rn.RnnoiseError, match=message):
        rn.render(settings(**fields))


def test_feedback_loop_is_rejected():
    with pytest.raises(rn.RnnoiseError, match="feedback"):
        rn.render(settings(source_node="sunbeam-mic", output_name="sunbeam-mic"))


def test_same_name_check_is_case_sensitive_but_exact():
    assert rn.render(settings(source_node="Sunbeam-mic", output_name="sunbeam-mic"))


def test_with_source_replaces_and_validates():
    changed = rn.with_source(settings(), "alsa_input.other")
    assert changed.source_node == "alsa_input.other"
    with pytest.raises(rn.RnnoiseError):
        rn.with_source(settings(), "bad name")


def test_default_path_uses_xdg(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    path = rn.default_config_path()
    assert path == str(tmp_path / "pipewire" / "pipewire.conf.d" / "99-sunbeam-rnnoise.conf")


def test_default_path_parameter_wins(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", "/elsewhere")
    assert rn.default_config_path(str(tmp_path)).startswith(str(tmp_path))


def test_diagnose_reports_missing_plugin_and_source():
    issues = rn.diagnose(settings(source_node="", plugin="/nope.so"), exists=lambda p: False)
    assert any("plugin not found" in issue for issue in issues)
    assert any("no source_node" in issue for issue in issues)


def test_diagnose_clean():
    assert rn.diagnose(settings(), exists=lambda p: True) == []


def test_diagnose_returns_validation_errors():
    issues = rn.diagnose(settings(channels=9), exists=lambda p: True)
    assert issues and "channels" in issues[0]


def test_dry_run_writes_nothing(tmp_path):
    result = rn.install(settings(), config_home=str(tmp_path), dry_run=True,
                        exists=lambda p: True)
    assert result["written"] is False
    assert not os.path.exists(result["path"])
    assert "filter-chain" in result["text"]


def test_install_writes_drop_in(tmp_path):
    result = rn.install(settings(), config_home=str(tmp_path), exists=lambda p: True)
    assert result["written"] is True
    path = result["path"]
    assert os.path.exists(path)
    assert os.path.basename(path) == "99-sunbeam-rnnoise.conf"
    assert "rnnoise" in open(path).read()


def test_install_refuses_when_plugin_missing(tmp_path):
    with pytest.raises(rn.RnnoiseError, match="plugin not found"):
        rn.install(settings(), config_home=str(tmp_path), exists=lambda p: False)
    assert not os.path.exists(rn.default_config_path(str(tmp_path)))


def test_uninstall(tmp_path):
    rn.install(settings(), config_home=str(tmp_path), exists=lambda p: True)
    assert rn.uninstall(str(tmp_path)) is True
    assert rn.uninstall(str(tmp_path)) is False


def test_settings_hashable():
    assert settings() == settings()
