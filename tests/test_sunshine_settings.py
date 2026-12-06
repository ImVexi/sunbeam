"""Tests for Sunshine config editing: validation, comment preservation, PIN parsing."""

import pytest

from app.core.sunshine_settings import (
    SunshineSettings,
    SunshineSettingsError,
    validate,
    BY_KEY,
)


@pytest.fixture
def settings(tmp_path):
    config = tmp_path / "sunshine.conf"
    config.write_text(
        "# Sunshine config\n"
        "capture = kwin\n"
        "encoder = vaapi\n"
        "qp = 22\n"
        "\n"
        "# keep me\n"
        "gamepad = auto\n"
    )
    return SunshineSettings(config_path=str(config), log_path=str(tmp_path / "sunshine.log"))


def test_read_all_parses_key_values(settings):
    values = settings.read_all()
    assert values["encoder"] == "vaapi"
    assert values["qp"] == "22"
    assert "keep me" not in values


def test_set_rewrites_existing_line_in_place(settings):
    settings.set("encoder", "nvenc")
    text = open(settings.config_path).read()
    assert "encoder = nvenc" in text
    assert text.index("capture = kwin") < text.index("encoder = nvenc") < text.index("qp = 22")


def test_set_preserves_comments_and_unrelated_keys(settings):
    settings.set("qp", "30")
    text = open(settings.config_path).read()
    assert "# Sunshine config" in text
    assert "# keep me" in text
    assert "capture = kwin" in text


def test_set_appends_missing_key_under_header(settings):
    settings.set("native_pen_touch", "true")
    text = open(settings.config_path).read()
    assert "# Added by Sunbeam" in text
    assert "native_pen_touch = true" in text


def test_set_normalises_toggle_words(settings):
    assert settings.set("native_pen_touch", "yes") == "true"
    assert settings.set("upnp", "off") == "false"


def test_set_rejects_unknown_key(settings):
    with pytest.raises(SunshineSettingsError):
        settings.set("rm -rf", "x")


def test_set_rejects_bad_choice(settings):
    with pytest.raises(SunshineSettingsError):
        settings.set("encoder", "quantum")


def test_set_rejects_out_of_range_number(settings):
    with pytest.raises(SunshineSettingsError):
        settings.set("minimum_fps_target", "-1")
    with pytest.raises(SunshineSettingsError):
        settings.set("qp", "99")


def test_number_validation_bounds():
    assert validate(BY_KEY["minimum_fps_target"], "60") == "60"
    with pytest.raises(SunshineSettingsError):
        validate(BY_KEY["minimum_fps_target"], "thirty")


def test_reset_removes_key(settings):
    assert settings.reset("gamepad") is True
    assert "gamepad" not in settings.read_all()
    assert settings.reset("gamepad") is False


def test_snapshot_reports_value_and_group(settings):
    rows = {row["key"]: row for row in settings.snapshot()}
    assert rows["encoder"]["value"] == "vaapi"
    assert rows["encoder"]["group"] == "encoder"
    assert rows["gamepad"]["options"] == ["auto", "x360", "ds4", "switch", "disabled"]
    assert rows["minimum_fps_target"]["min"] == 0


def test_snapshot_marks_missing_keys(settings):
    rows = {row["key"]: row for row in settings.snapshot()}
    assert rows["hevc_mode"]["present"] is False
    assert rows["encoder"]["present"] is True


def test_snapshot_normalises_toggle(settings):
    settings.set("native_pen_touch", "on")
    rows = {row["key"]: row for row in settings.snapshot()}
    assert rows["native_pen_touch"]["value"] == "true"


def test_pairing_pin_reads_most_recent(tmp_path, settings):
    log = tmp_path / "sunshine.log"
    log.write_text("starting\nPin: 1234\nwaiting\nPin: 9876\n")
    assert settings.pairing_pin() == "9876"


def test_pairing_pin_absent_returns_none(tmp_path, settings):
    (tmp_path / "sunshine.log").write_text("nothing here\n")
    assert settings.pairing_pin() is None


def test_missing_config_reads_empty(tmp_path):
    empty = SunshineSettings(config_path=str(tmp_path / "nope.conf"),
                             log_path=str(tmp_path / "nope.log"))
    assert empty.read_all() == {}
    assert empty.pairing_pin() is None


def test_write_creates_file_when_missing(tmp_path):
    target = tmp_path / "new" / "sunshine.conf"
    empty = SunshineSettings(config_path=str(target), log_path=str(tmp_path / "l.log"))
    empty.set("minimum_fps_target", "60")
    assert "minimum_fps_target = 60" in target.read_text()


# --- B04: config-file injection -------------------------------------------------
import pytest as _pytest


@_pytest.mark.parametrize("value", ["Virtual-Monitor\nglobal_prep_cmd = [{}]", "a\rb", "a\x00b",
                                    "x\n", "a;b", "$(touch /tmp/pwn)"])
def test_set_rejects_injection(tmp_path, value):
    from app.core.sunshine_settings import SunshineSettings, SunshineSettingsError
    conf = tmp_path / "sunshine.conf"
    conf.write_text("fps = 60\n")
    s = SunshineSettings(str(conf), str(tmp_path / "log"))
    with _pytest.raises(SunshineSettingsError):
        s.set("output_name", value)
    assert conf.read_text() == "fps = 60\n"
    assert "global_prep_cmd" not in s.read_all()


@_pytest.mark.parametrize("key", ["global_prep_cmd", "GLOBAL_PREP_CMD", "global_undo_cmd", "foo_cmd"])
def test_set_rejects_command_keys(tmp_path, key):
    from app.core.sunshine_settings import SunshineSettings, SunshineSettingsError
    s = SunshineSettings(str(tmp_path / "sunshine.conf"), str(tmp_path / "log"))
    with _pytest.raises(SunshineSettingsError):
        s.set(key, "touch /tmp/pwn")


def test_set_still_accepts_normal_names(tmp_path):
    from app.core.sunshine_settings import SunshineSettings
    s = SunshineSettings(str(tmp_path / "sunshine.conf"), str(tmp_path / "log"))
    assert s.set("output_name", "Virtual-Monitor") == "Virtual-Monitor"
    assert s.set("adapter_name", "/dev/dri/renderD128") == "/dev/dri/renderD128"


# --- B07: keys this Sunshine build rejects -------------------------------------


def test_unsupported_framerate_keys_are_not_offered():
    """This build accepts minimum_fps_target, not fps/min_fps_factor."""
    from app.core.sunshine_settings import BY_KEY, FIELDS

    keys = {field.key for field in FIELDS}
    assert "fps" not in keys
    assert "min_fps_factor" not in keys
    assert "minimum_fps_target" in BY_KEY


@pytest.mark.parametrize("key", ["fps", "min_fps_factor"])
def test_unsupported_framerate_keys_cannot_be_written(tmp_path, key):
    from app.core.sunshine_settings import SunshineSettings, SunshineSettingsError

    s = SunshineSettings(str(tmp_path / "sunshine.conf"), str(tmp_path / "log"))
    with pytest.raises(SunshineSettingsError):
        s.set(key, "60")



def test_log_reads_are_cached_and_incremental(tmp_path, monkeypatch):
    from app.core.sunshine_settings import SunshineSettings
    log = tmp_path / "sunshine.log"
    log.write_text("Info: client alpha paired\nInfo: Pin: 1234\n")
    s = SunshineSettings(config_path=str(tmp_path / "c.conf"), log_path=str(log))
    assert s.pairing_pin() == "1234"
    assert s.paired_clients() == ["alpha paired"]

    import builtins
    opened = []
    real_open = builtins.open
    monkeypatch.setattr(builtins, "open", lambda *a, **k: (opened.append(a), real_open(*a, **k))[1])
    s.pairing_pin(); s.paired_clients()
    assert opened == []  # unchanged file: no read at all

    with real_open(log, "a") as h:
        h.write("Info: client beta connected\nInfo: Pin: 5678\n")
    assert s.pairing_pin() == "5678"
    assert s.paired_clients() == ["alpha paired", "beta connected"]
    # only the appended bytes were read
    assert s._log_state["offset"] == log.stat().st_size


def test_log_cache_resets_on_rotation_and_handles_partial_line(tmp_path):
    import os
    from app.core.sunshine_settings import SunshineSettings
    log = tmp_path / "sunshine.log"
    log.write_text("Info: Pin: 1111\nInfo: Pi")
    s = SunshineSettings(config_path=str(tmp_path / "c.conf"), log_path=str(log))
    assert s.pairing_pin() == "1111"
    with open(log, "a") as h:
        h.write("n: 2222\n")
    assert s.pairing_pin() == "2222"
    os.replace(log, tmp_path / "old.log")
    log.write_text("nothing\n")
    assert s.pairing_pin() is None
    assert s.paired_clients() == []
