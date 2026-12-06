"""Localization hook: catalogs, fallbacks, pseudo-locale, no crashes on bad input."""

import json

import pytest

from app.core import i18n


def test_english_is_built_in():
    tr = i18n.Translator()
    assert tr.t("app.name") == "Sunbeam"
    assert tr.t("status.streaming") == "Streaming"


def test_missing_key_returns_the_key():
    tr = i18n.Translator()
    assert tr.t("nope.not.here") == "nope.not.here"


def test_catalog_overrides_english():
    tr = i18n.Translator("de", catalogs={"de": {"action.start": "Stream starten"}})
    assert tr.t("action.start") == "Stream starten"
    assert tr.t("action.stop") == "Stop stream"  # English fallback, not a blank


def test_regional_locale_falls_back_to_base():
    tr = i18n.Translator("pt-BR", catalogs={"pt": {"action.start": "Iniciar"}})
    assert tr.t("action.start") == "Iniciar"


def test_region_normalisation():
    assert i18n.resolve_locale("pt_BR.UTF-8") == "pt-BR"
    assert i18n.resolve_locale("") == "en"
    assert i18n.resolve_locale("C") == "C"


def test_fallback_chain_order():
    assert i18n.fallback_chain("pt-BR") == ["pt-BR", "pt", "en"]
    assert i18n.fallback_chain("de") == ["de", "en"]
    assert i18n.fallback_chain("en") == ["en"]


def test_placeholders():
    tr = i18n.Translator("en", catalogs={"en": {"hello": "Hello {name}, {n} new"}})
    assert tr.t("hello", name="Vex", n=2) == "Hello Vex, 2 new"


def test_missing_placeholder_stays_visible():
    tr = i18n.Translator("en", catalogs={"en": {"hello": "Hello {name}"}})
    assert tr.t("hello") == "Hello {name}"


def test_malformed_braces_do_not_raise():
    tr = i18n.Translator("en", catalogs={"en": {"bad": "100% {broken"}})
    assert tr.t("bad", x=1) == "100% {broken"


def test_no_placeholders_means_no_formatting():
    tr = i18n.Translator("en", catalogs={"en": {"literal": "Use {x} literally"}})
    assert tr.t("literal") == "Use {x} literally"


def test_has_and_missing():
    tr = i18n.Translator("de", catalogs={"de": {"a": "A"}})
    assert tr.has("a") and tr.has("app.name") and not tr.has("b")
    assert tr.missing(["a", "b", "app.name"]) == ["b"]


def test_pseudo_locale_brackets_english():
    tr = i18n.Translator(i18n.PSEUDO_LOCALE)
    assert tr.t("status.idle") == "\u27e6Idle\u27e7"


def test_explicit_pseudo_catalog_wins():
    tr = i18n.Translator(i18n.PSEUDO_LOCALE, catalogs={i18n.PSEUDO_LOCALE: {"status.idle": "ZZ"}})
    assert tr.t("status.idle") == "ZZ"


def test_load_catalog_and_dir(tmp_path):
    (tmp_path / "fr.json").write_text(json.dumps({"action.start": "Démarrer"}))
    (tmp_path / "broken.json").write_text("{not json")
    tr = i18n.Translator("fr", catalog_dir=str(tmp_path))
    assert tr.t("action.start") == "Démarrer"
    assert "fr" in tr.available()
    assert tr.t("action.stop") == "Stop stream"


def test_load_catalog_rejects_non_object(tmp_path):
    path = tmp_path / "x.json"
    path.write_text('["not", "a", "catalog"]')
    with pytest.raises(i18n.CatalogError):
        i18n.load_catalog(str(path))


def test_load_catalog_rejects_non_string_values(tmp_path):
    path = tmp_path / "x.json"
    path.write_text('{"k": 3}')
    with pytest.raises(i18n.CatalogError):
        i18n.load_catalog(str(path))


def test_load_catalog_missing_file():
    with pytest.raises(i18n.CatalogError):
        i18n.load_catalog("/nonexistent/catalog.json")


def test_missing_dir_is_empty_not_fatal():
    assert i18n.load_catalogs("/nonexistent/catalogs") == {}


def test_module_level_t_and_set_locale():
    assert i18n.t("app.name") == "Sunbeam"
    i18n.set_locale("de", catalog_dir=None)
    try:
        assert i18n.t("app.name") == "Sunbeam"
    finally:
        i18n._default = None


def test_catalog_copy_is_not_mutated():
    source = {"de": {"a": "A"}}
    tr = i18n.Translator("de", catalogs=source)
    tr._catalogs["de"]["a"] = "changed"
    assert source["de"]["a"] == "A"


def test_bad_catalog_mapping_is_reported():
    with pytest.raises(i18n.CatalogError):
        i18n.Translator("en", catalogs={"en": ["no"]})
