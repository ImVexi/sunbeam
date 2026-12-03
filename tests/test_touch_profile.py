"""The touch profile borrows the desktop and must give it back exactly."""
import json
import os
from pathlib import Path

from app.core.touch_profile import TOUCH_KEYS, TouchProfile


class FakeKde:
    """Stands in for kreadconfig6/kwriteconfig6 with a dict of settings."""

    def __init__(self, initial=None):
        self.values = dict(initial or {})
        self.calls = []

    def __call__(self, args):
        self.calls.append(list(args))
        if args[0] == "which":
            return 0, "/usr/bin/" + args[1], ""
        if args[0] == "kreadconfig6":
            key = (args[args.index("--file") + 1], args[args.index("--group") + 1],
                   args[args.index("--key") + 1])
            return 0, self.values.get(key, ""), ""
        if args[0] == "kwriteconfig6":
            key = (args[args.index("--file") + 1], args[args.index("--group") + 1],
                   args[args.index("--key") + 1])
            if "--delete" in args:
                self.values.pop(key, None)
            else:
                self.values[key] = args[-1]
            return 0, "", ""
        return 0, "", ""


def make(tmp_path, kde):
    return TouchProfile(data_dir=tmp_path, runner=kde)


def test_apply_changes_only_whitelisted_keys(tmp_path):
    kde = FakeKde({("kdeglobals", "General", "font"): "Inter Variable,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1"})
    profile = make(tmp_path, kde)
    result = profile.apply()

    assert result["ok"] is True
    assert profile.active is True
    assert kde.values[("kwinrc", "Input", "TabletMode")] == "on"
    assert kde.values[("kdeglobals", "KDE", "SingleClick")] == "true"
    # Nothing outside the whitelist may appear.
    from app.core.touch_profile import DECOR_KEYS

    touched = {f"{f}/{g}/{k}" for f, g, k, _v in TOUCH_KEYS}
    touched |= {f"{f}/{g}/{k}" for f, g, k in DECOR_KEYS}
    for key in kde.values:
        assert f"{key[0]}/{key[1]}/{key[2]}" in touched


def test_restore_puts_original_values_back(tmp_path):
    original_font = "Inter Variable,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1"
    kde = FakeKde({("kdeglobals", "General", "font"): original_font})
    profile = make(tmp_path, kde)
    profile.apply()
    profile.restore()

    assert profile.active is False
    assert kde.values[("kdeglobals", "General", "font")] == original_font
    # A key that was absent before must be deleted, not left as an empty string.
    assert ("kwinrc", "Input", "TabletMode") not in kde.values


def test_backup_directory_is_written_before_the_change(tmp_path):
    kde = FakeKde()
    profile = make(tmp_path, kde)
    result = profile.apply()
    backup = Path(result["backup"])
    assert backup.is_dir()


def test_state_survives_a_restart_and_restores(tmp_path):
    kde = FakeKde({("kwinrc", "Input", "TabletMode"): "off"})
    make(tmp_path, kde).apply()

    restored = TouchProfile(data_dir=tmp_path, runner=kde)
    assert restored.active is True
    assert restored.restore_if_stale() is True
    assert kde.values[("kwinrc", "Input", "TabletMode")] == "off"


def test_missing_kwriteconfig_is_reported_not_guessed(tmp_path):
    def broken(args):
        return 127, "", "not found"

    profile = TouchProfile(data_dir=tmp_path, runner=broken)
    result = profile.apply()
    assert result["ok"] is False
    assert "kwriteconfig6" in result["error"]


def test_drift_names_the_keys_that_were_changed_by_hand(tmp_path):
    kde = FakeKde()
    profile = make(tmp_path, kde)
    profile.apply()
    kde.values[("kwinrc", "Input", "TabletMode")] = "off"
    assert profile.drift() == ["kwinrc/Input/TabletMode"]


def test_status_reports_whitelist(tmp_path):
    profile = make(tmp_path, FakeKde())
    status = profile.status()
    assert status["supported"] is True
    assert "kwinrc/Input/TabletMode" in status["changes"]
    json.dumps(status)  # must be serialisable for the web page


def test_standalone_restore_script_is_written(tmp_path):
    kde = FakeKde({("kdeglobals", "General", "font"): "Inter Variable,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1"})
    profile = make(tmp_path, kde)
    profile.apply()
    script = tmp_path / "restore-touch-profile.sh"
    assert script.exists()
    body = script.read_text()
    assert "kwriteconfig6" in body and "--delete" in body
    assert "TabletMode" in body or "Input" in body


def test_scale_is_derived_from_the_streamed_width():
    """A 2360 px output on a tablet needs 2x; a small one needs none."""
    from app.core.touch_profile import touch_scale_for

    assert touch_scale_for(2360) == 2.0
    assert touch_scale_for(1280) == 1.0
    assert touch_scale_for(2560) == 2.0
    assert touch_scale_for(0) == 1.0


def test_font_bump_keeps_the_family_it_found():
    """The whitelist must not impose a font: other laptops have other fonts."""
    from app.core.touch_profile import bump_font

    assert bump_font("Noto Sans,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1", 2).startswith("Noto Sans,12,")
    assert bump_font("", 2) == ""
    assert bump_font("garbage", 2) == "garbage"


def test_outputs_are_parsed_through_kscreens_colour_codes(tmp_path):
    """kscreen-doctor colourises its output; the parser must not depend on that."""
    coloured = (
        "\x1b[01;32mOutput: \x1b[0;0m1 Virtual-Monitor abc\n"
        "\t\x1b[01;32mconnected\x1b[0;0m\n"
        "\t\x1b[01;33mGeometry: \x1b[0;0m0,0 2360x1640\n"
        "\t\x1b[01;33mScale: \x1b[0;0m1\n"
    )

    def runner(args):
        if args[0] == "which":
            return 0, "/usr/bin/" + args[1], ""
        if args[0] == "kscreen-doctor":
            return 0, coloured, ""
        return 0, "", ""

    profile = TouchProfile(data_dir=tmp_path, runner=runner)
    rows = profile.outputs()
    assert [row["name"] for row in rows] == ["Virtual-Monitor"]
    assert rows[0]["size"] == "2360x1640"
    assert rows[0]["scale"] == 1.0
    assert profile.streamed_output()["name"] == "Virtual-Monitor"


def test_real_physical_outputs_are_never_the_streamed_one(tmp_path):
    """Scaling the internal panel would wreck the desktop; only Virtual-* qualifies."""
    text = (
        "Output: 1 eDP-1 abc\n\tenabled\n\tGeometry: 0,0 1920x1080\n\tScale: 1.5\n"
        "Output: 2 Virtual-1 def\n\tenabled\n\tGeometry: 1920,0 1280x720\n\tScale: 1\n"
    )

    def runner(args):
        if args[0] == "which":
            return 0, "/usr/bin/" + args[1], ""
        if args[0] == "kscreen-doctor":
            return 0, text, ""
        return 0, "", ""

    profile = TouchProfile(data_dir=tmp_path, runner=runner)
    assert profile.streamed_output() is None


def test_scale_uses_the_mode_not_the_already_scaled_geometry(tmp_path):
    """KWin reports Geometry in logical pixels; deriving the scale from it would halve
    it again on every apply."""
    text = (
        "Output: 1 Virtual-Monitor abc\n\tconnected\n"
        "\tModes:  1:2360x1640@60.00*! \n"
        "\tGeometry: 0,0 1180x820\n\tScale: 2\n"
    )

    def runner(args):
        if args[0] == "which":
            return 0, "/usr/bin/" + args[1], ""
        if args[0] == "kscreen-doctor":
            return 0, text, ""
        return 0, "", ""

    profile = TouchProfile(data_dir=tmp_path, runner=runner)
    row = profile.streamed_output()
    assert row["mode_size"] == "2360x1640"
    assert row["size"] == "1180x820"
    assert row["scale"] == 2.0
    from app.core.touch_profile import touch_scale_for
    assert touch_scale_for(int(row["mode_size"].split("x")[0])) == 2.0


def test_scaled_decoration_variant_is_preferred_over_a_theme_swap(tmp_path):
    """Aurorae themes ignore ButtonSize, so the same look at 2x is the only way to get
    bigger window controls without changing the user's desktop."""
    kde = FakeKde({
        ("kwinrc", "org.kde.kdecoration2", "library"): "org.kde.kwin.aurorae.v2",
        ("kwinrc", "org.kde.kdecoration2", "theme"): "__aurorae__svg__WhiteSur-dark",
    })
    profile = TouchProfile(data_dir=tmp_path, runner=kde)
    profile._aurorae_exists = lambda name, library: name == "WhiteSur-dark_x2.0"

    info = profile.decoration()

    assert info["touch_theme"] == "__aurorae__svg__WhiteSur-dark_x2.0"
    assert info["button_size"] == ""


def test_native_decorations_get_the_largest_button_size(tmp_path):
    kde = FakeKde({("kwinrc", "org.kde.kdecoration2", "theme"): "Breeze"})
    profile = TouchProfile(data_dir=tmp_path, runner=kde)

    info = profile.decoration()

    assert info["touch_theme"] == ""
    assert info["button_size"] == "Huge"


def test_already_scaled_theme_is_left_alone(tmp_path):
    kde = FakeKde({
        ("kwinrc", "org.kde.kdecoration2", "theme"): "__aurorae__svg__WhiteSur-dark_x2.0",
    })
    profile = TouchProfile(data_dir=tmp_path, runner=kde)

    assert profile.decoration()["touch_theme"] == ""


def test_restore_puts_the_decoration_theme_back(tmp_path):
    kde = FakeKde({
        ("kwinrc", "org.kde.kdecoration2", "library"): "org.kde.kwin.aurorae.v2",
        ("kwinrc", "org.kde.kdecoration2", "theme"): "__aurorae__svg__WhiteSur-dark",
        ("kdeglobals", "General", "font"): "Inter Variable,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1",
    })
    profile = TouchProfile(data_dir=tmp_path, runner=kde)
    profile._aurorae_exists = lambda name, library: name == "WhiteSur-dark_x2.0"
    # A small mode stays at scale 1, so the decoration is the only lever available.
    profile.streamed_output = lambda: {"name": "Virtual-Monitor",
                                       "mode_size": "1280x720", "scale": 1.0}

    profile.apply()
    assert kde.values[("kwinrc", "org.kde.kdecoration2", "theme")] == \
        "__aurorae__svg__WhiteSur-dark_x2.0"

    profile.restore()
    assert kde.values[("kwinrc", "org.kde.kdecoration2", "theme")] == \
        "__aurorae__svg__WhiteSur-dark"


def test_decoration_does_not_compound_with_the_output_scale(tmp_path):
    """At output scale 2 the buttons are already twice their size. Scaling the artwork as
    well produced four-times-size controls, which is worse than small ones."""
    kde = FakeKde({
        ("kwinrc", "org.kde.kdecoration2", "library"): "org.kde.kwin.aurorae.v2",
        ("kwinrc", "org.kde.kdecoration2", "theme"): "__aurorae__svg__WhiteSur-dark",
    })
    profile = TouchProfile(data_dir=tmp_path, runner=kde)
    profile._aurorae_exists = lambda name, library: True

    info = profile.decoration(output_scale=2.0)

    assert info["touch_theme"] == ""
    assert info["button_size"] == ""


def test_decoration_makes_up_the_difference_at_scale_one(tmp_path):
    kde = FakeKde({
        ("kwinrc", "org.kde.kdecoration2", "library"): "org.kde.kwin.aurorae.v2",
        ("kwinrc", "org.kde.kdecoration2", "theme"): "__aurorae__svg__WhiteSur-dark",
    })
    profile = TouchProfile(data_dir=tmp_path, runner=kde)
    profile._aurorae_exists = lambda name, library: True

    assert profile.decoration(output_scale=1.0)["touch_theme"] == \
        "__aurorae__svg__WhiteSur-dark_x2.0"


def test_decoration_is_left_alone_when_the_streamed_scale_is_unknown(tmp_path):
    """With no client attached there is no output scale to reason about; scaling the
    artwork anyway doubles it as soon as the real session arrives."""
    kde = FakeKde({
        ("kwinrc", "org.kde.kdecoration2", "library"): "org.kde.kwin.aurorae.v2",
        ("kwinrc", "org.kde.kdecoration2", "theme"): "__aurorae__svg__WhiteSur-dark",
    })
    profile = TouchProfile(data_dir=tmp_path, runner=kde)
    profile._aurorae_exists = lambda name, library: True

    info = profile.decoration(output_scale=0.0)

    assert info["touch_theme"] == ""
    assert info["button_size"] == ""


def test_font_bump_does_not_compound_across_applies(tmp_path):
    """Ten applies that never got restored must still leave the font ten points up, not
    twenty. The pristine value is remembered once."""
    kde = FakeKde({
        ("kdeglobals", "General", "font"): "Inter Variable,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1",
        ("kdeglobals", "General", "menuFont"): "Inter Variable,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1",
        ("kdeglobals", "General", "toolBarFont"): "Inter Variable,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1",
        ("kdeglobals", "General", "smallestReadableFont"): "Inter Variable,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1",
    })
    for _ in range(3):
        profile = TouchProfile(data_dir=tmp_path, runner=kde)
        profile.apply()
        os.remove(tmp_path / "touch-profile.json")  # simulate a crash with no restore

    assert kde.values[("kdeglobals", "General", "font")].startswith("Inter Variable,12,")


def test_restore_returns_the_pristine_font_after_repeated_applies(tmp_path):
    kde = FakeKde({
        ("kdeglobals", "General", "font"): "Inter Variable,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1",
        ("kdeglobals", "General", "menuFont"): "Inter Variable,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1",
        ("kdeglobals", "General", "toolBarFont"): "Inter Variable,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1",
        ("kdeglobals", "General", "smallestReadableFont"): "Inter Variable,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1",
    })
    first = TouchProfile(data_dir=tmp_path, runner=kde)
    first.apply()
    os.remove(tmp_path / "touch-profile.json")
    second = TouchProfile(data_dir=tmp_path, runner=kde)
    second.apply()
    second.restore()

    assert kde.values[("kdeglobals", "General", "font")].startswith("Inter Variable,10,")
