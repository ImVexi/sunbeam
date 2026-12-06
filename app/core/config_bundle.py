"""Export and import Sunbeam's local configuration as one JSON file.

Purpose: move a working setup to a new laptop, attach it to a bug report, or roll back
after a bad experiment — without a cloud account and without hand-copying five files
from three directories.

The bundle is a single JSON document with an explicit schema and version. It contains
only an allowlist of Sunbeam's own files under ``~/.config/sunbeam``:

    settings.json, network.json, devices.json, profiles.json, hotspot.json,
    themes/*.json

Never included: the audit log, pairing/remote-client stores, certificates, caches, and
anything outside that directory. Values whose key looks secret (password, passphrase,
PSK, token, secret, credential, API/private key, auth) are removed recursively and the
removed *paths* are listed in ``redacted`` — names only, never values. That makes the
policy inspectable instead of silent.

Import is strict: unknown schema/version/section, non-object data or an unsafe theme
filename rejects the whole bundle before anything is written. Files are written
atomically and the previous version is kept as ``<name>.bak``. ``dry_run`` (or
:func:`preview_bundle`) reports what would change without touching disk.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from typing import Dict, Mapping, Optional, Tuple

SCHEMA = "sunbeam.config-bundle"
VERSION = 1
MAX_FILE_BYTES = 1024 * 1024

# section name -> file relative to the config dir; "themes" is a directory of files.
SECTIONS: Dict[str, str] = {
    "settings": "settings.json",
    "network": "network.json",
    "devices": "devices.json",
    "profiles": "profiles.json",
    "hotspot": "hotspot.json",
}
THEMES_SECTION = "themes"
THEMES_DIR = "themes"

SECRET_KEY = re.compile(
    r"(?:^|[_-])(?:pass(?:word|phrase|wd)?|psk|secret|token|credential|api[_-]?key|private[_-]?key)(?:$|[_-])"
    r"|^auth(?:token|key|code)?$",
    re.IGNORECASE,
)
THEME_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\.json$")


class BundleError(ValueError):
    """The bundle is malformed, unsupported, or unsafe to apply."""


def default_config_dir() -> str:
    return os.path.expanduser("~/.config/sunbeam")


def _read_json_object(path: str, origin: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except OSError as exc:
        raise BundleError(f"{origin}: {exc}") from exc
    except ValueError as exc:
        raise BundleError(f"{origin}: invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise BundleError(f"{origin}: expected a JSON object")
    return data


def redact(data, prefix: str = "") -> Tuple[dict, list]:
    """Return a copy with secret-looking keys removed, and the dotted paths removed.

    Only dictionaries are traversed; lists are copied as-is because their indices are
    not meaningful in a report. A secret key's value is never retained anywhere.
    """
    if not isinstance(data, Mapping):
        return data, []
    clean: Dict[str, object] = {}
    removed: list = []
    for key, value in data.items():
        path = f"{prefix}.{key}" if prefix else str(key)
        if SECRET_KEY.search(str(key)):
            removed.append(path)
            continue
        if isinstance(value, Mapping):
            child, child_removed = redact(value, path)
            clean[str(key)] = child
            removed.extend(child_removed)
        else:
            clean[str(key)] = value
    return clean, removed


def _collect_themes(config_dir: str) -> Tuple[dict, list]:
    themes: Dict[str, dict] = {}
    skipped: list = []
    directory = os.path.join(config_dir, THEMES_DIR)
    try:
        names = sorted(os.listdir(directory))
    except OSError:
        return themes, skipped
    for name in names:
        path = os.path.join(directory, name)
        if not name.endswith(".json") or not os.path.isfile(path):
            continue
        try:
            themes[name] = _read_json_object(path, f"theme {name}")
        except BundleError:
            skipped.append(f"themes/{name}")
    return themes, skipped


def build_bundle(config_dir: Optional[str] = None, app_version: str = "") -> dict:
    """Read the allowlisted files and return the bundle document."""
    root = config_dir or default_config_dir()
    sections: Dict[str, dict] = {}
    redacted: list = []
    excluded: list = []

    for name, filename in SECTIONS.items():
        path = os.path.join(root, filename)
        if not os.path.isfile(path):
            continue
        try:
            data = _read_json_object(path, filename)
        except BundleError:
            excluded.append(filename)
            continue
        clean, removed = redact(data)
        sections[name] = clean
        redacted.extend(f"{name}.{item}" for item in removed)

    themes, skipped = _collect_themes(root)
    excluded.extend(skipped)
    if themes:
        clean_themes = {}
        for theme_name, theme in themes.items():
            clean, removed = redact(theme, f"themes.{theme_name}")
            clean_themes[theme_name] = clean
            redacted.extend(removed)
        sections[THEMES_SECTION] = clean_themes

    if not sections:
        raise BundleError(f"nothing to export under {root}")

    return {
        "schema": SCHEMA,
        "version": VERSION,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "app_version": app_version,
        "sections": sections,
        "redacted": sorted(set(redacted)),
        "excluded": sorted(set(excluded)),
    }


def _atomic_write(path: str, text: str) -> None:
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".bundle.", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def export_bundle(destination: str, config_dir: Optional[str] = None,
                  app_version: str = "") -> dict:
    """Write a bundle to ``destination``. Returns the bundle document."""
    document = build_bundle(config_dir=config_dir, app_version=app_version)
    for name, data in document["sections"].items():
        encoded = json.dumps(data)
        if len(encoded.encode("utf-8")) > MAX_FILE_BYTES:
            raise BundleError(f"section {name} exceeds {MAX_FILE_BYTES} bytes")
    _atomic_write(destination, json.dumps(document, indent=2, sort_keys=True) + "\n")
    return document


def validate_bundle(document: object) -> dict:
    """Return a normalised copy or raise BundleError. Never writes anything."""
    if not isinstance(document, dict):
        raise BundleError("bundle must be a JSON object")
    if document.get("schema") != SCHEMA:
        raise BundleError(f"unsupported schema: {document.get('schema')!r}")
    version = document.get("version")
    if isinstance(version, bool) or version != VERSION:
        raise BundleError(f"unsupported version: {version!r} (this build reads {VERSION})")
    sections = document.get("sections")
    if not isinstance(sections, dict) or not sections:
        raise BundleError("bundle has no sections")

    allowed = set(SECTIONS) | {THEMES_SECTION}
    unknown = sorted(set(sections) - allowed)
    if unknown:
        raise BundleError(f"unknown section(s): {', '.join(unknown)}")

    normalised: Dict[str, dict] = {}
    for name, data in sections.items():
        if not isinstance(data, dict):
            raise BundleError(f"section {name} must be an object")
        if name == THEMES_SECTION:
            themes: Dict[str, dict] = {}
            for filename, theme in data.items():
                if not isinstance(filename, str) or not THEME_NAME.match(filename):
                    raise BundleError(f"unsafe theme filename: {filename!r}")
                if not isinstance(theme, dict):
                    raise BundleError(f"theme {filename} must be an object")
                themes[filename] = theme
            normalised[name] = themes
        else:
            normalised[name] = dict(data)
    return normalised


def _load_bundle(path: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8", errors="strict") as handle:
            document = json.load(handle)
    except OSError as exc:
        raise BundleError(f"{path}: {exc}") from exc
    except ValueError as exc:
        raise BundleError(f"{path}: invalid JSON: {exc}") from exc
    return validate_bundle(document)


def _existing(config_dir: str, section: str) -> dict:
    if section == THEMES_SECTION:
        themes, _ = _collect_themes(config_dir)
        return themes
    path = os.path.join(config_dir, SECTIONS[section])
    try:
        return _read_json_object(path, SECTIONS[section])
    except BundleError:
        return {}


def preview_bundle(source: str, config_dir: Optional[str] = None) -> dict:
    """What import would change, section by section, without writing."""
    root = config_dir or default_config_dir()
    sections = _load_bundle(source)
    report: Dict[str, dict] = {}
    for name, incoming in sections.items():
        current = _existing(root, name)
        if name == THEMES_SECTION:
            report[name] = {
                "files": sorted(incoming),
                "new": sorted(set(incoming) - set(current)),
                "replaced": sorted(set(incoming) & set(current)),
                "kept": sorted(set(current) - set(incoming)),
            }
        else:
            report[name] = {
                "keys_added": sorted(set(incoming) - set(current)),
                "keys_changed": sorted(key for key in incoming
                                       if key in current and current[key] != incoming[key]),
                "keys_kept": sorted(set(current) - set(incoming)),
            }
    return report


def import_bundle(source: str, config_dir: Optional[str] = None, dry_run: bool = False,
                  backup: bool = True) -> dict:
    """Validate and apply a bundle. Returns ``{"applied": [...], "report": {...}}``."""
    root = config_dir or default_config_dir()
    sections = _load_bundle(source)
    report = preview_bundle(source, root)
    if dry_run:
        return {"applied": [], "report": report, "dry_run": True}

    applied = []
    for name, data in sections.items():
        if name == THEMES_SECTION:
            directory = os.path.join(root, THEMES_DIR)
            os.makedirs(directory, exist_ok=True)
            for filename, theme in data.items():
                target = os.path.join(directory, filename)
                if backup and os.path.exists(target):
                    os.replace(target, target + ".bak")
                _atomic_write(target, json.dumps(theme, indent=2, sort_keys=True) + "\n")
            applied.append(name)
        else:
            target = os.path.join(root, SECTIONS[name])
            merged = _existing(root, name)
            merged.update(data)
            if backup and os.path.exists(target):
                os.replace(target, target + ".bak")
            _atomic_write(target, json.dumps(merged, indent=2, sort_keys=True) + "\n")
            applied.append(name)
    return {"applied": applied, "report": report, "dry_run": False}


def read_bundle(path: str) -> dict:
    """Validated bundle contents (sections only), for tests and callers."""
    return _load_bundle(path)
