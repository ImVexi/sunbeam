"""B31 (dead artefacts) and B36 (scoped kwin permission bypass)."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DROPIN = ROOT / "packaging" / "systemd" / "sunshine.service.d" / "10-kwin-grab.conf"
INSTALL = ROOT / "packaging" / "install.sh"
CONFIG_DOC = ROOT / "docs" / "CONFIGURATION.md"


def test_broken_legacy_pkgbuild_is_gone():
    # It packaged a nonexistent src/ tree and imported a nonexistent `main` module.
    assert not (ROOT / "packaging" / "PKGBUILD").exists()


def test_shipped_scripts_do_not_use_the_old_project_name():
    for directory in ("scripts", "packaging"):
        for path in (ROOT / directory).rglob("*"):
            if path.is_file() and path.suffix in ("", ".sh", ".py", ".conf", ".timer", ".service"):
                assert "iPad Bridge" not in path.read_text(errors="ignore"), path


def test_kwin_permission_bypass_is_scoped_to_the_sunshine_unit():
    text = DROPIN.read_text()
    assert "KWIN_WAYLAND_NO_PERMISSION_CHECKS=1" in text
    assert "[Service]" in text
    assert "[Manager]" not in text
    assert "Environment=KWIN_WAYLAND_NO_PERMISSION_CHECKS=1" in text


def test_installer_deploys_the_scoped_dropin():
    text = INSTALL.read_text()
    assert "packaging/systemd/sunshine.service.d/10-kwin-grab.conf" in text
    assert "sunshine.service.d" in text


def test_docs_explain_why_the_variable_exists_and_why_not_session_wide():
    text = CONFIG_DOC.read_text()
    assert "KWIN_WAYLAND_NO_PERMISSION_CHECKS" in text
    assert "sunshine.service.d/10-kwin-grab.conf" in text
    assert "environment.d/" in text
    assert "portal" in text
