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
        "fps = 60\n"
        "\n"
        "# keep me\n"
        "gamepad = auto\n"
    )
    return SunshineSettings(config_path=str(config), log_path=str(tmp_path / "sunshine.log"))


def test_read_all_parses_key_values(settings):
    values = settings.read_all()
    assert values["encoder"] == "vaapi"
    assert values["fps"] == "60"
    assert "keep me" not in values


def test_set_rewrites_existing_line_in_place(settings):
    settings.set("encoder", "nvenc")
    text = open(settings.config_path).read()
    assert "encoder = nvenc" in text
    assert text.index("capture = kwin") < text.index("encoder = nvenc") < text.index("fps = 60")


def test_set_preserves_comments_and_unrelated_keys(settings):
    settings.set("fps", "90")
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
        settings.set("fps", "5")
    with pytest.raises(SunshineSettingsError):
        settings.set("qp", "99")


def test_number_validation_bounds():
    assert validate(BY_KEY["fps"], "60") == "60"
    with pytest.raises(SunshineSettingsError):
        validate(BY_KEY["fps"], "thirty")


def test_reset_removes_key(settings):
    assert settings.reset("gamepad") is True
    assert "gamepad" not in settings.read_all()
    assert settings.reset("gamepad") is False


def test_snapshot_reports_value_and_group(settings):
    rows = {row["key"]: row for row in settings.snapshot()}
    assert rows["encoder"]["value"] == "vaapi"
    assert rows["encoder"]["group"] == "encoder"
    assert rows["gamepad"]["options"] == ["auto", "x360", "ds4", "switch", "disabled"]
    assert rows["fps"]["min"] == 30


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
    empty.set("fps", "120")
    assert "fps = 120" in target.read_text()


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
