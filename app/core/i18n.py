"""Localization hooks: a plain catalog with English as the source language.

The app currently hard-codes user-facing strings in QML and Python. This module is the
smallest thing that makes those strings translatable later without committing to Qt's
translation pipeline:

* catalogs are JSON ``{"key": "text"}`` files named after a locale (``de.json``);
* English is built in and is always the fallback;
* a regional locale (``pt-BR``) falls back to its base (``pt``), then English;
* a missing key returns the key itself, so a half-translated UI still renders;
* a placeholder the caller forgot to pass stays visible as ``{name}`` rather than
  raising in a paint path.

``qps`` is a pseudo-locale that brackets every English value. Running the UI under it
is the cheap way to find strings that never went through the catalog.

This module has no Qt dependency and no I/O beyond reading catalog files.
"""

from __future__ import annotations

import json
import os
from typing import Dict, Mapping, Optional

SOURCE_LOCALE = "en"
PSEUDO_LOCALE = "qps"

DEFAULT_CATALOG: Dict[str, str] = {
    "app.name": "Sunbeam",
    "status.unknown": "Unknown",
    "status.streaming": "Streaming",
    "status.idle": "Idle",
    "action.start": "Start stream",
    "action.stop": "Stop stream",
    "action.cancel": "Cancel",
    "action.apply": "Apply",
    "label.client": "Client",
    "label.host": "Host",
    "label.bitrate": "Bitrate",
    "label.fps": "Frame rate",
    "error.offline": "The host is offline.",
}


class CatalogError(ValueError):
    """A catalog file is not a flat string-to-string JSON object."""


def _validate(data, origin: str) -> Dict[str, str]:
    if not isinstance(data, dict):
        raise CatalogError(f"{origin}: catalog must be a JSON object")
    catalog: Dict[str, str] = {}
    for key, value in data.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise CatalogError(f"{origin}: keys and values must be strings")
        catalog[key] = value
    return catalog


def load_catalog(path: str) -> Dict[str, str]:
    """Read and validate one catalog file. Raises CatalogError on bad shape."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except OSError as exc:
        raise CatalogError(f"{path}: {exc}") from exc
    except ValueError as exc:
        raise CatalogError(f"{path}: invalid JSON: {exc}") from exc
    return _validate(data, path)


def load_catalogs(directory: str) -> Dict[str, Dict[str, str]]:
    """Every ``<locale>.json`` in a directory. Invalid files are skipped, not fatal."""
    catalogs: Dict[str, Dict[str, str]] = {}
    try:
        names = sorted(os.listdir(directory))
    except OSError:
        return catalogs
    for name in names:
        if not name.endswith(".json"):
            continue
        locale = name[:-5]
        try:
            catalogs[locale] = load_catalog(os.path.join(directory, name))
        except CatalogError:
            continue
    return catalogs


def resolve_locale(locale: str) -> str:
    """Normalise ``pt_BR.UTF-8`` to ``pt-BR``; empty means English."""
    text = (locale or "").strip()
    if not text:
        return SOURCE_LOCALE
    text = text.split(".", 1)[0].replace("_", "-")
    return text


def fallback_chain(locale: str) -> list:
    """Locales to try, most specific first, always ending in English."""
    locale = resolve_locale(locale)
    chain = []
    if locale and locale != SOURCE_LOCALE:
        chain.append(locale)
        base = locale.split("-", 1)[0]
        if base and base != locale:
            chain.append(base)
    chain.append(SOURCE_LOCALE)
    return chain


class _SafeDict(dict):
    def __missing__(self, key):
        return "{" + key + "}"


def pseudo(text: str) -> str:
    """Bracket a string so untranslated literals stand out in a screenshot."""
    return f"\u27e6{text}\u27e7"


class Translator:
    """Look up keys with a fallback chain. Thread-safe by virtue of being read-only."""

    def __init__(self, locale: str = SOURCE_LOCALE,
                 catalogs: Optional[Mapping[str, Mapping[str, str]]] = None,
                 catalog_dir: Optional[str] = None) -> None:
        self.locale = resolve_locale(locale)
        merged: Dict[str, Dict[str, str]] = {SOURCE_LOCALE: dict(DEFAULT_CATALOG)}
        if catalog_dir:
            for name, catalog in load_catalogs(catalog_dir).items():
                merged.setdefault(resolve_locale(name), {}).update(catalog)
        for name, catalog in (catalogs or {}).items():
            merged.setdefault(resolve_locale(name), {}).update(_validate(catalog, "catalogs"))
        if self.locale == PSEUDO_LOCALE and PSEUDO_LOCALE not in merged:
            merged[PSEUDO_LOCALE] = {key: pseudo(value)
                                     for key, value in DEFAULT_CATALOG.items()}
        self._catalogs = merged

    def available(self) -> list:
        return sorted(self._catalogs)

    def has(self, key: str) -> bool:
        return any(key in self._catalogs.get(name, {}) for name in fallback_chain(self.locale))

    def t(self, key: str, /, **values) -> str:
        """Translate ``key``; never raises for a missing key or missing placeholder."""
        text = None
        for name in fallback_chain(self.locale):
            catalog = self._catalogs.get(name) or {}
            if key in catalog:
                text = catalog[key]
                break
        if text is None:
            return key
        if not values:
            return text
        try:
            return text.format_map(_SafeDict(values))
        except (ValueError, IndexError):
            return text

    def missing(self, keys) -> list:
        return [key for key in keys if not self.has(key)]


_default: Optional[Translator] = None


def set_locale(locale: str, catalog_dir: Optional[str] = None) -> Translator:
    """Install the process-wide translator (used by `t`). Returns it."""
    global _default
    _default = Translator(locale=locale, catalog_dir=catalog_dir)
    return _default


def t(key: str, /, **values) -> str:
    """Module-level shortcut; English until :func:`set_locale` is called."""
    global _default
    if _default is None:
        _default = Translator()
    return _default.t(key, **values)
