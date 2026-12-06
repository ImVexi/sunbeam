"""Config bundle: allowlist, redaction, schema validation, atomic import."""

import json
import os
import stat

import pytest

from app.core import config_bundle as cb


def write(root, name, data):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))
    return path


@pytest.fixture
def cfg(tmp_path):
    root = tmp_path / "sunbeam"
    write(root, "settings.json", {"auto_pair": True, "wifi_password": "hunter2",
                                  "nested": {"token": "abc", "keep": 1}})
    write(root, "devices.json", {"version": 1, "devices": {"uuid:U1": {"name": "iPad"}}})
    (root / "themes").mkdir()
    (root / "themes" / "dark.json").write_text(json.dumps({"id": "dark", "bg": "#000"}))
    (root / "audit.log").write_text("private\n")
    return root


def test_export_includes_allowlist_and_skips_audit(cfg, tmp_path):
    bundle = cb.build_bundle(str(cfg), app_version="0.2.0")
    assert set(bundle["sections"]) == {"settings", "devices", "themes"}
    assert "audit.log" not in json.dumps(bundle)
    assert bundle["schema"] == cb.SCHEMA and bundle["version"] == cb.VERSION
    assert bundle["app_version"] == "0.2.0"


def test_export_redacts_secrets_and_reports_paths(cfg):
    bundle = cb.build_bundle(str(cfg))
    settings = bundle["sections"]["settings"]
    assert settings["auto_pair"] is True
    assert "wifi_password" not in settings
    assert "token" not in settings["nested"] and settings["nested"]["keep"] == 1
    assert "settings.wifi_password" in bundle["redacted"]
    assert "settings.nested.token" in bundle["redacted"]
    assert "hunter2" not in json.dumps(bundle) and "abc" not in json.dumps(bundle)


def test_export_keeps_existing_values_untouched(cfg):
    before = (cfg / "settings.json").read_text()
    cb.build_bundle(str(cfg))
    assert (cfg / "settings.json").read_text() == before


def test_export_to_file_roundtrip(cfg, tmp_path):
    target = tmp_path / "out" / "bundle.json"
    cb.export_bundle(str(target), str(cfg))
    assert target.exists()
    assert stat.S_IMODE(os.stat(target).st_mode) == 0o600
    loaded = cb.read_bundle(str(target))
    assert loaded["devices"]["devices"]["uuid:U1"]["name"] == "iPad"


def test_empty_config_dir_refuses_to_make_an_empty_bundle(tmp_path):
    with pytest.raises(cb.BundleError, match="nothing to export"):
        cb.build_bundle(str(tmp_path))


def test_invalid_json_file_is_excluded_not_fatal(cfg):
    (cfg / "network.json").write_text("{broken")
    bundle = cb.build_bundle(str(cfg))
    assert "network" not in bundle["sections"]
    assert "network.json" in bundle["excluded"]


def test_themes_are_namespaced_and_secret_scrubbed(cfg):
    (cfg / "themes" / "x.json").write_text(json.dumps({"api_key": "leak", "bg": "#fff"}))
    bundle = cb.build_bundle(str(cfg))
    assert bundle["sections"]["themes"]["x.json"] == {"bg": "#fff"}
    assert "themes.x.json.api_key" in bundle["redacted"]


def test_validate_rejects_wrong_schema():
    with pytest.raises(cb.BundleError, match="schema"):
        cb.validate_bundle({"schema": "other", "version": 1, "sections": {}})


@pytest.mark.parametrize("version", [0, 2, "1", None, True])
def test_validate_rejects_other_versions(version):
    with pytest.raises(cb.BundleError, match="version"):
        cb.validate_bundle({"schema": cb.SCHEMA, "version": version,
                            "sections": {"settings": {}}})


def test_validate_rejects_unknown_section():
    with pytest.raises(cb.BundleError, match="unknown section"):
        cb.validate_bundle({"schema": cb.SCHEMA, "version": 1,
                            "sections": {"remote_clients": {}}})


def test_validate_rejects_non_object_section():
    with pytest.raises(cb.BundleError, match="must be an object"):
        cb.validate_bundle({"schema": cb.SCHEMA, "version": 1,
                            "sections": {"settings": []}})


@pytest.mark.parametrize("name", ["../evil.json", "a/b.json", ".hidden.json", "x.txt", ""])
def test_validate_rejects_unsafe_theme_names(name):
    with pytest.raises(cb.BundleError, match="theme"):
        cb.validate_bundle({"schema": cb.SCHEMA, "version": 1,
                            "sections": {"themes": {name: {}}}})


def test_validate_accepts_empty_object_section():
    result = cb.validate_bundle({"schema": cb.SCHEMA, "version": 1,
                                 "sections": {"settings": {}}})
    assert result == {"settings": {}}


def test_preview_reports_changes_without_writing(cfg, tmp_path):
    source = tmp_path / "b.json"
    source.write_text(json.dumps({
        "schema": cb.SCHEMA, "version": 1,
        "sections": {"settings": {"auto_pair": False, "new_key": 1},
                     "themes": {"new.json": {"bg": "#123"}}},
    }))
    before = (cfg / "settings.json").read_text()
    report = cb.preview_bundle(str(source), str(cfg))
    assert report["settings"]["keys_added"] == ["new_key"]
    assert report["settings"]["keys_changed"] == ["auto_pair"]
    assert report["settings"]["keys_kept"] == ["nested", "wifi_password"]
    assert report["themes"]["new"] == ["new.json"]
    assert (cfg / "settings.json").read_text() == before


def test_import_dry_run_writes_nothing(tmp_path, cfg):
    source = tmp_path / "b.json"
    source.write_text(json.dumps({"schema": cb.SCHEMA, "version": 1,
                                  "sections": {"settings": {"auto_pair": False}}}))
    result = cb.import_bundle(str(source), str(cfg), dry_run=True)
    assert result["dry_run"] and result["applied"] == []
    assert json.loads((cfg / "settings.json").read_text())["auto_pair"] is True


def test_import_applies_and_backs_up(tmp_path, cfg):
    source = tmp_path / "b.json"
    source.write_text(json.dumps({"schema": cb.SCHEMA, "version": 1,
                                  "sections": {"settings": {"auto_pair": False},
                                               "themes": {"new.json": {"bg": "#123"}}}}))
    result = cb.import_bundle(str(source), str(cfg))
    assert result["applied"] == ["settings", "themes"]
    merged = json.loads((cfg / "settings.json").read_text())
    assert merged["auto_pair"] is False
    assert merged["wifi_password"] == "hunter2"  # import never deletes a local secret
    assert (cfg / "settings.json.bak").exists()
    assert (cfg / "themes" / "new.json").exists()
    assert stat.S_IMODE(os.stat(cfg / "themes" / "new.json").st_mode) == 0o600


def test_import_can_skip_backup(tmp_path, cfg):
    source = tmp_path / "b.json"
    source.write_text(json.dumps({"schema": cb.SCHEMA, "version": 1,
                                  "sections": {"settings": {"a": 1}}}))
    cb.import_bundle(str(source), str(cfg), backup=False)
    assert not (cfg / "settings.json.bak").exists()


def test_import_rejects_bad_bundle_before_writing(tmp_path, cfg):
    source = tmp_path / "b.json"
    source.write_text(json.dumps({"schema": cb.SCHEMA, "version": 1,
                                  "sections": {"settings": {"a": 1},
                                               "themes": {"../x.json": {}}}}))
    before = (cfg / "settings.json").read_text()
    with pytest.raises(cb.BundleError):
        cb.import_bundle(str(source), str(cfg))
    assert (cfg / "settings.json").read_text() == before


def test_import_missing_file():
    with pytest.raises(cb.BundleError):
        cb.import_bundle("/nonexistent/bundle.json")


def test_bad_json_source():
    with pytest.raises(cb.BundleError, match="invalid JSON"):
        cb.import_bundle("/etc/hostname")


def test_redact_handles_lists_and_non_mappings():
    clean, removed = cb.redact({"items": [{"password": "x"}], "name": "ok"})
    # Lists are copied verbatim: index paths are not meaningful, and no list item is
    # expected to hold credentials in Sunbeam's configs.
    assert clean["items"] == [{"password": "x"}]
    assert removed == []
    assert cb.redact("plain") == ("plain", [])


@pytest.mark.parametrize("key", ["password", "wifi_passphrase", "psk", "api_key",
                                 "client_secret", "AuthToken", "private_key"])
def test_secret_key_matcher(key):
    assert cb.SECRET_KEY.search(key)


def test_non_secret_keys_survive():
    clean, removed = cb.redact({"author": "x", "tokenizer": 1, "keyboard": "us"})
    assert clean == {"author": "x", "tokenizer": 1, "keyboard": "us"}
    assert removed == []
