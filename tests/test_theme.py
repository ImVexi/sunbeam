"""Tests for the theme system: loading, merging, validation, import, selection."""

import json

import pytest

from app.core.theme import (
    BUILTIN,
    DARK,
    LIGHT,
    REQUIRED_COLORS,
    ThemeError,
    ThemeManager,
)


def _luminance(colour: str) -> float:
    value = colour.lstrip("#")[:6]
    channels = [int(value[i:i + 2], 16) / 255 for i in (0, 2, 4)]

    def linear(channel: float) -> float:
        return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(channel) for channel in channels)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(first: str, second: str) -> float:
    a, b = _luminance(first), _luminance(second)
    lighter, darker = max(a, b), min(a, b)
    return (lighter + 0.05) / (darker + 0.05)


@pytest.mark.parametrize("palette", [DARK, LIGHT], ids=["dark", "light"])
@pytest.mark.parametrize("token", ["text", "textDim", "textFaint"])
def test_body_text_tokens_reach_wcag_aa(palette, token):
    """Normal-size labels are used down to 11 px, so they need the 4.5:1 threshold."""
    for background in ("bg", "surface", "surfaceAlt"):
        ratio = contrast(palette[token], palette[background])
        assert ratio >= 4.5, f"{token} on {background}: {ratio:.2f}:1"


@pytest.mark.parametrize("palette", [DARK, LIGHT], ids=["dark", "light"])
@pytest.mark.parametrize("token", ["good", "warn", "bad"])
def test_status_text_is_readable_on_surfaces(palette, token):
    ratio = contrast(palette[token], palette["surface"])
    assert ratio >= 4.5, f"{token} on surface: {ratio:.2f}:1"


@pytest.mark.parametrize("palette", [DARK, LIGHT], ids=["dark", "light"])
def test_accent_text_contrasts_with_accent(palette):
    assert contrast(palette["accentText"], palette["accent"]) >= 4.5


def test_foreground_for_filled_status_buttons_reaches_aa():
    """The web client picks black or white for warn/good/bad fills; both must pass."""
    for palette in (DARK, LIGHT):
        for token in ("good", "warn", "bad"):
            best = max(contrast("#ffffff", palette[token]),
                       contrast("#0f1115", palette[token]))
            assert best >= 4.5, f"{token}: best foreground only {best:.2f}:1"


@pytest.fixture
def manager(tmp_path):
    return ThemeManager(theme_dir=str(tmp_path / "themes"), state_path=str(tmp_path / "theme.conf"))


def write_theme(tmp_path, name, data):
    path = tmp_path / name
    path.write_text(json.dumps(data))
    return str(path)


def test_default_selection_follows_system(manager):
    assert manager.selection == "system"
    theme = manager.resolve()
    assert theme.id in ("graphite", "paper")


def test_builtin_dark_has_every_required_colour(manager):
    theme = manager.resolve()
    for key in REQUIRED_COLORS:
        assert key in theme.colors
        assert theme.colors[key].startswith("#")


def test_available_lists_builtins_and_system(manager):
    ids = [item["id"] for item in manager.available()]
    assert "system" in ids
    assert "graphite" in ids
    assert "paper" in ids


def test_select_unknown_theme_is_refused(manager):
    assert manager.select("does-not-exist") is False
    assert manager.selection == "system"


def test_select_persists_to_disk(tmp_path, manager):
    assert manager.select("paper") is True
    reloaded = ThemeManager(theme_dir=str(tmp_path / "themes"),
                            state_path=str(tmp_path / "theme.conf"))
    assert reloaded.selection == "paper"
    assert reloaded.resolve().id == "paper"


def test_partial_theme_inherits_the_rest(tmp_path, manager):
    path = write_theme(tmp_path, "nord.json",
                       {"name": "Nord", "base": "dark", "colors": {"accent": "#88c0d0"}})
    theme = manager.load_file(path)
    assert theme.colors["accent"] == "#88c0d0"
    assert theme.colors["bg"] == DARK["bg"]


def test_import_copies_theme_and_makes_it_selectable(tmp_path, manager):
    path = write_theme(tmp_path, "ocean.json",
                       {"name": "Ocean", "base": "dark", "colors": {"bg": "#001122"}})
    result = manager.import_file(path)
    assert result["id"] == "ocean"
    assert any(item["id"] == "ocean" for item in manager.available())
    assert manager.select("ocean") is True
    assert manager.resolve().colors["bg"] == "#001122"


def test_import_rejects_bad_colour(tmp_path, manager):
    path = write_theme(tmp_path, "broken.json",
                       {"name": "Broken", "base": "dark", "colors": {"bg": "not-a-colour"}})
    with pytest.raises(ThemeError):
        manager.import_file(path)


def test_import_rejects_unknown_base(tmp_path, manager):
    path = write_theme(tmp_path, "weird.json", {"name": "Weird", "base": "neon"})
    with pytest.raises(ThemeError):
        manager.import_file(path)


def test_import_rejects_radius_out_of_range(tmp_path, manager):
    path = write_theme(tmp_path, "huge.json", {"name": "Huge", "base": "dark", "radius": 90})
    with pytest.raises(ThemeError):
        manager.import_file(path)


def test_delete_removes_custom_theme_and_resets_selection(tmp_path, manager):
    path = write_theme(tmp_path, "temp.json", {"name": "Temp", "base": "dark"})
    manager.import_file(path)
    manager.select("temp")
    assert manager.delete("temp") is True
    assert manager.selection == "system"
    assert not any(item["id"] == "temp" for item in manager.available())


def test_delete_refuses_builtin(manager):
    assert manager.delete("graphite") is False


def test_corrupt_theme_file_is_skipped(tmp_path):
    themes = tmp_path / "themes"
    themes.mkdir()
    (themes / "bad.json").write_text("{not json")
    manager = ThemeManager(theme_dir=str(themes), state_path=str(tmp_path / "theme.conf"))
    assert not any(item["id"] == "bad" for item in manager.available())


def test_system_selection_resolves_by_scheme(tmp_path):
    dark = ThemeManager(theme_dir=str(tmp_path / "t"), state_path=str(tmp_path / "c"),
                        preferred_scheme="dark")
    light = ThemeManager(theme_dir=str(tmp_path / "t2"), state_path=str(tmp_path / "c2"),
                         preferred_scheme="light")
    assert dark.resolve().dark is True
    assert light.resolve().dark is False


def test_theme_map_exposes_colours_for_qml(manager):
    data = manager.resolve().to_map()
    for key in REQUIRED_COLORS:
        assert key in data
    assert data["id"] == manager.resolve().id


def test_the_builtin_glass_theme_exists_and_is_flagged_for_the_web_layer():
    ids = set(BUILTIN)
    assert "glass" in ids
    glass = BUILTIN["glass"]
    assert glass["glass"] is True
    # Surfaces must be translucent or the blur has nothing to do.
    assert len(glass["colors"]["surface"]) == 9, "surface must be #RRGGBBAA"
    assert len(glass["colors"]["border"]) == 9


def test_selecting_glass_survives_a_reload(tmp_path):
    manager = ThemeManager(tmp_path)
    assert manager.select("glass") is True
    reloaded = ThemeManager(tmp_path)
    active = reloaded.resolve()
    assert active.id == "glass" and active.glass is True
    assert active.to_map()["glass"] is True


def test_qt_gets_translucent_colours_alpha_first():
    """Qt reads #AARRGGBB. Passing CSS #RRGGBBAA through turned translucent white into
    solid yellow in the desktop app."""
    from app.core.theme import qml_color
    assert qml_color("#ffffff20") == "#20ffffff"
    assert qml_color("#4f7cff") == "#4f7cff"
    manager = ThemeManager.__new__(ThemeManager)
    glass = BUILTIN["glass"]
    from app.core.theme import Theme
    t = Theme(id="glass", name="Glass", colors=dict(glass["colors"]), glass=True)
    qml = t.to_qml_map()
    assert qml["surface"] == "#1fffffff"
    assert t.to_map()["surface"] == "#ffffff1f", "the web keeps CSS order"


def test_qml_files_do_not_hardcode_css_order_translucent_colours():
    """Every 8-digit literal in QML is Qt order. A white tint must start with its alpha,
    so '#ffffffNN' (CSS order, renders yellow) is a bug unless NN is ff."""
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "app"
    bad = []
    for path in list(root.rglob("*.qml")):
        for m in re.finditer(r'"#([0-9a-fA-F]{8})"', path.read_text()):
            hexv = m.group(1).lower()
            if hexv.startswith("ffffff") and hexv != "ffffffff":
                bad.append(f"{path.name}: #{hexv}")
    assert not bad, bad
