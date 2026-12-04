"""Tests for the installer, uninstaller, PKGBUILD, display helper and firewall.

These never touch the real system paths. The installer/uninstaller support
SUNBEAM_SYSTEM_ROOT (a throwaway tree) and the scripts under test are exercised with
stub sudo/systemctl/ufw/visudo binaries on PATH.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "packaging" / "install.sh"
UNINSTALL = ROOT / "packaging" / "uninstall.sh"
PKGBUILD = ROOT / "packaging" / "PKGBUILD"
DISPLAY_PRIV = ROOT / "packaging" / "display-priv"
FIREWALL = ROOT / "scripts" / "sunbeam-firewall"
FIREWALL_HOOK = ROOT / "scripts" / "90-sunbeam-firewall"


def _write(path: Path, text: str, mode: int = 0o755) -> Path:
    path.write_text(text, encoding="utf-8")
    path.chmod(mode)
    return path


def _sudo_stub(bin_dir: Path) -> Path:
    return _write(
        bin_dir / "sudo",
        """#!/bin/bash
# Minimal sudo stand-in: drop the sudo options, execute the rest.
while (($#)); do
    case "$1" in
        -n|-v|-k|--non-interactive) shift ;;
        --) shift; break ;;
        -*) shift ;;
        *) break ;;
    esac
done
exec "$@"
""",
    )


def _systemctl_stub(bin_dir: Path, log: Path) -> Path:
    return _write(
        bin_dir / "systemctl",
        f"""#!/bin/bash
printf '%s\\n' "$*" >> "{log}"
exit 0
""",
    )


def _visudo_stub(bin_dir: Path, rc: int = 0, log: Path | None = None) -> Path:
    body = "#!/bin/bash\n"
    if log is not None:
        body += f'printf "%s\\n" "$*" >> "{log}"\n'
    body += f"exit {rc}\n"
    return _write(bin_dir / "visudo", body)


def _ufw_stub(bin_dir: Path, status: Path, numbered: Path, log: Path) -> Path:
    return _write(
        bin_dir / "ufw",
        f"""#!/bin/bash
case "$*" in
    "status") cat "{status}" ;;
    "status numbered") cat "{numbered}" ;;
    *) printf '%s\\n' "$*" >> "{log}" ;;
esac
exit 0
""",
    )


def _base_env(tmp_path: Path, bin_dir: Path, home: Path | None = None) -> dict:
    env = os.environ.copy()
    env["HOME"] = str(home if home is not None else tmp_path / "home")
    env["PATH"] = f"{bin_dir}:/usr/local/bin:/usr/bin:/bin"
    env.pop("SUNBEAM_ALLOW_ROOT", None)
    env.pop("SUNBEAM_SYSTEM_ROOT", None)
    env.pop("SUNBEAM_DRM_ROOT", None)
    env.pop("SUNBEAM_BACKLIGHT_ROOT", None)
    return env


def _run(argv, env, cwd=ROOT, timeout=90):
    return subprocess.run(
        [str(a) for a in argv],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def _source(script: Path, body: str, env) -> subprocess.CompletedProcess:
    return _run(["bash", "-c", f'source "{script}"\n{body}'], env)


def _make_drm(root: Path, *names: str) -> Path:
    for name in names:
        directory = root / f"card0-{name}"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "status").write_text("connected\n", encoding="utf-8")
    return root


def _make_backlight(root: Path, name: str = "amdgpu_bl0", max_brightness: str = "255") -> Path:
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "bl_power").write_text("0\n", encoding="utf-8")
    (directory / "max_brightness").write_text(f"{max_brightness}\n", encoding="utf-8")
    return directory


def _emulate_sysfs(module: ModuleType) -> None:
    """Kernel writes update the readable attribute; a plain file would keep 'off'."""
    def fake_write(path: str, value: str) -> None:
        target = Path(path)
        if target.name == "status":
            target.write_text("connected\n" if value == "on" else "disconnected\n", encoding="utf-8")
        else:
            target.write_text(f"{value}\n", encoding="utf-8")

    module.write_attr = fake_write


@pytest.fixture(scope="module")
def display_priv_module() -> ModuleType:
    loader = importlib.machinery.SourceFileLoader("sunbeam_display_priv", str(DISPLAY_PRIV))
    spec = importlib.util.spec_from_file_location("sunbeam_display_priv", DISPLAY_PRIV, loader=loader)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# Syntax / static checks
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "script",
    [INSTALL, UNINSTALL, PKGBUILD, FIREWALL, FIREWALL_HOOK],
    ids=lambda p: p.name,
)
def test_bash_syntax(script: Path) -> None:
    result = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_display_priv_compiles() -> None:
    result = subprocess.run(
        ["python3", "-m", "py_compile", str(DISPLAY_PRIV)], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr


def test_shellcheck_errors_if_available() -> None:
    shellcheck = None
    for candidate in ("shellcheck", str(Path(os.sys.executable).parent / "shellcheck")):
        try:
            probe = subprocess.run([candidate, "--version"], capture_output=True, text=True)
        except OSError:
            continue
        if probe.returncode == 0:
            shellcheck = candidate
            break
    if shellcheck is None:
        pytest.skip("shellcheck not installed")
    result = subprocess.run(
        [shellcheck, "-S", "error", str(INSTALL), str(UNINSTALL), str(FIREWALL), str(FIREWALL_HOOK)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_pkgbuild_is_buildable_from_git_source() -> None:
    text = PKGBUILD.read_text(encoding="utf-8")
    assert "source=(" in text
    assert "git+https://github.com/ImVexi/sunbeam.git#branch=host-app" in text
    assert "sha256sums=('SKIP')" in text
    assert re.search(r"pkgver\(\)\s*\{", text)
    assert "from main import main" not in text
    assert "python -m installer" in text
    # Runtime deps the code actually invokes.
    for dep in ("python-aiohttp", "networkmanager", "iw", "kscreen", "pyside6"):
        assert dep in text
    # Sunshine is not in the Arch repos and ufw is optional per feature.
    assert "sunshine: Moonlight streaming server (AUR)" in text
    assert "'ufw'" not in text.split("optdepends=(", 1)[0]
    # The helper must be where app/core/connectors.py looks for it, not a
    # conventional /usr path the app never consults.
    assert "/usr/local/lib/sunbeam/display-priv" in text


def test_help_documents_purge_and_python_minimum() -> None:
    env = os.environ.copy()
    env["HOME"] = "/tmp/sunbeam-help-home"
    result = _run(["bash", INSTALL, "help"], env)
    assert result.returncode == 0
    assert "--purge" in result.stdout
    assert "--autostart" in result.stdout
    assert "3.10+" in result.stdout
    assert "not with sudo" in result.stdout


# ---------------------------------------------------------------------------
# Root refusal
# ---------------------------------------------------------------------------

@pytest.mark.skipif(os.geteuid() != 0, reason="root-only assertion")
def test_installer_refuses_root_and_creates_nothing(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    home = tmp_path / "home"
    env = _base_env(tmp_path, bin_dir, home)
    result = _run(["bash", INSTALL, "install"], env)
    assert result.returncode != 0
    assert "Do not run this installer" in result.stdout + result.stderr
    assert not (home / ".local").exists()


@pytest.mark.skipif(os.geteuid() != 0, reason="root-only assertion")
def test_uninstaller_refuses_root(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    env = _base_env(tmp_path, bin_dir)
    result = _run(["bash", UNINSTALL], env)
    assert result.returncode != 0
    assert "Do not run this uninstaller" in result.stdout + result.stderr


# ---------------------------------------------------------------------------
# Python minimum enforcement
# ---------------------------------------------------------------------------

def _python_stub(bin_dir: Path, version: tuple[int, int]) -> None:
    numeric_rc = 0 if version >= (3, 10) else 1
    text = f"""#!/bin/bash
if [[ "$1" == "-c" ]]; then
    case "$2" in
        *raise\\ SystemExit*) exit {numeric_rc} ;;
        *version_info*) echo "{version[0]}.{version[1]}"; exit 0 ;;
    esac
fi
exit 1
"""
    _write(bin_dir / "python3", text)


def test_check_python_rejects_old_version(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _python_stub(bin_dir, (3, 9))
    env = _base_env(tmp_path, bin_dir)
    result = _source(INSTALL, "check_python", env)
    assert result.returncode != 0
    assert "too old" in result.stdout + result.stderr
    assert "3.10" in result.stdout + result.stderr


def test_check_python_accepts_modern_version(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _python_stub(bin_dir, (3, 12))
    env = _base_env(tmp_path, bin_dir)
    result = _source(INSTALL, "check_python", env)
    assert result.returncode == 0, result.stdout + result.stderr


# ---------------------------------------------------------------------------
# display-priv
# ---------------------------------------------------------------------------

def test_display_priv_accepts_amd_backlight(tmp_path: Path, display_priv_module: ModuleType) -> None:
    drm = _make_drm(tmp_path / "drm", "eDP-1")
    bl = _make_backlight(tmp_path / "backlight", "amdgpu_bl0")
    display_priv_module.DRM_ROOT = str(drm)
    display_priv_module.BACKLIGHT_ROOT = str(tmp_path / "backlight")
    _emulate_sysfs(display_priv_module)

    assert display_priv_module.cmd_connector(["eDP-1", "off"]) == 0
    assert (drm / "card0-eDP-1" / "status").read_text().strip() == "disconnected"
    assert display_priv_module.cmd_connector(["eDP-1", "on"]) == 0
    assert (drm / "card0-eDP-1" / "status").read_text().strip() == "connected"

    # Bare form used by app/core/connectors.py picks the valid device, not Intel.
    assert display_priv_module.cmd_backlight(["4"]) == 0
    assert (bl / "bl_power").read_text().strip() == "4"
    assert display_priv_module.cmd_backlight(["amdgpu_bl0", "0"]) == 0
    assert (bl / "bl_power").read_text().strip() == "0"


@pytest.mark.parametrize(
    "argv",
    [
        ["../etc", "4"],
        ["amdgpu_bl0", "../4"],
        ["amdgpu_bl0", "-1"],
        ["amdgpu_bl0", "999"],
        ["nope", "4"],
        ["amdgpu_bl0", "4", "extra"],
    ],
)
def test_display_priv_rejects_bad_backlight(argv, tmp_path: Path, display_priv_module: ModuleType) -> None:
    _make_backlight(tmp_path / "backlight", "amdgpu_bl0")
    display_priv_module.BACKLIGHT_ROOT = str(tmp_path / "backlight")
    assert display_priv_module.cmd_backlight(argv) == 1


@pytest.mark.parametrize("name", ["../../etc", "eDP-1/../x", "", ".", "eDP-1 extra"])
def test_display_priv_rejects_bad_connector(name, tmp_path: Path, display_priv_module: ModuleType) -> None:
    drm = _make_drm(tmp_path / "drm", "eDP-1")
    display_priv_module.DRM_ROOT = str(drm)
    assert display_priv_module.cmd_connector([name, "off"]) == 1


def test_display_priv_refuses_unknown_device(tmp_path: Path, display_priv_module: ModuleType) -> None:
    _make_backlight(tmp_path / "backlight", "amdgpu_bl0")
    display_priv_module.BACKLIGHT_ROOT = str(tmp_path / "backlight")
    assert display_priv_module.cmd_backlight(["intel_backlight", "4"]) == 1


def _hybrid_drm(root: Path) -> Path:
    for card in ("card0", "card1"):
        d = root / f"{card}-eDP-1"
        d.mkdir(parents=True)
        (d / "status").write_text("connected\n", encoding="utf-8")
    return root


def test_display_priv_hybrid_plain_name_is_ambiguous_qualified_is_not(
    tmp_path: Path, display_priv_module: ModuleType
) -> None:
    drm = _hybrid_drm(tmp_path / "drm")
    display_priv_module.DRM_ROOT = str(drm)
    _emulate_sysfs(display_priv_module)
    assert display_priv_module.cmd_connector(["eDP-1", "off"]) == 1
    assert display_priv_module.cmd_connector(["card1-eDP-1", "off"]) == 0
    assert (drm / "card1-eDP-1" / "status").read_text().strip() == "disconnected"
    assert (drm / "card0-eDP-1" / "status").read_text().strip() == "connected"
    assert display_priv_module.cmd_connector(["card1-eDP-1", "on"]) == 0


@pytest.mark.parametrize("name", ["card9-eDP-1", "card1-", "cardx-eDP-1", "card1-../x", "card1-eDP-1/x"])
def test_display_priv_rejects_bad_qualified_names(name, tmp_path: Path, display_priv_module: ModuleType) -> None:
    display_priv_module.DRM_ROOT = str(_hybrid_drm(tmp_path / "drm"))
    assert display_priv_module.cmd_connector([name, "off"]) == 1


# ---------------------------------------------------------------------------
# Sudoers generation
# ---------------------------------------------------------------------------

def _privilege_env(tmp_path: Path) -> tuple[dict, Path, Path]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _sudo_stub(bin_dir)
    _visudo_stub(bin_dir)
    home = tmp_path / "home"
    home.mkdir()
    system = tmp_path / "system"
    (system / "etc/sudoers.d").mkdir(parents=True)
    drm = _make_drm(tmp_path / "drm", "eDP-1", "DP-1")
    backlight = tmp_path / "backlight"
    _make_backlight(backlight, "amdgpu_bl0")
    env = _base_env(tmp_path, bin_dir, home)
    env["SUNBEAM_SYSTEM_ROOT"] = str(system)
    env["SUNBEAM_DRM_ROOT"] = str(drm)
    env["SUNBEAM_BACKLIGHT_ROOT"] = str(backlight)
    env["SUNBEAM_ALLOW_ROOT"] = "1"
    return env, system, bin_dir


@pytest.mark.skipif(os.geteuid() != 0, reason="installs a root-owned 0440 file")
def test_install_generates_exact_sudoers_for_detected_hardware(tmp_path: Path) -> None:
    env, system, bin_dir = _privilege_env(tmp_path)
    visudo_log = tmp_path / "visudo.log"
    _visudo_stub(bin_dir, log=visudo_log)

    result = _source(INSTALL, "install_display_privilege", env)
    assert result.returncode == 0, result.stdout + result.stderr

    sudoers = system / "etc" / "sudoers.d" / "sunbeam-display"
    text = sudoers.read_text(encoding="utf-8")
    helper = str(system / "usr/local/lib/sunbeam/display-priv")
    assert f"{helper} connector eDP-1 on" in text
    assert f"{helper} connector DP-1 off" in text
    assert f"{helper} backlight amdgpu_bl0 4" in text
    assert "intel_backlight" not in text
    assert "*" not in text
    assert "NOPASSWD:" in text
    assert stat.S_IMODE(sudoers.stat().st_mode) == 0o440
    # visudo must see the file before it is installed at the final path.
    assert visudo_log.exists()
    assert "-cf" in visudo_log.read_text()


@pytest.mark.skipif(os.geteuid() != 0, reason="installs a root-owned 0440 file")
def test_install_grants_card_qualified_lines_too(tmp_path: Path) -> None:
    env, system, bin_dir = _privilege_env(tmp_path)
    (tmp_path / "drm" / "card1-eDP-1").mkdir()
    (tmp_path / "drm" / "card1-eDP-1" / "status").write_text("connected\n")
    result = _source(INSTALL, "install_display_privilege", env)
    assert result.returncode == 0, result.stdout + result.stderr
    text = (system / "etc" / "sudoers.d" / "sunbeam-display").read_text(encoding="utf-8")
    helper = str(system / "usr/local/lib/sunbeam/display-priv")
    for line in ("card0-eDP-1 on", "card1-eDP-1 off", "card0-DP-1 on", "eDP-1 on"):
        assert f"{helper} connector {line}" in text


@pytest.mark.skipif(os.geteuid() != 0, reason="installs a root-owned file")
def test_invalid_sudoers_is_never_installed(tmp_path: Path) -> None:
    env, system, bin_dir = _privilege_env(tmp_path)
    _visudo_stub(bin_dir, rc=1)

    result = _source(INSTALL, "install_display_privilege", env)
    assert result.returncode != 0
    assert not (system / "etc" / "sudoers.d" / "sunbeam-display").exists()


@pytest.mark.skipif(os.geteuid() != 0, reason="writes into a test system root")
def test_rollback_removes_only_artifacts_created_by_this_run(tmp_path: Path) -> None:
    env, system, bin_dir = _privilege_env(tmp_path)
    helper_dir = system / "usr/local/lib/sunbeam"
    helper_dir.mkdir(parents=True)
    helper = helper_dir / "display-priv"
    helper.write_text("#!/bin/sh\nexit 0\n")
    sudoers = system / "etc/sudoers.d/sunbeam-display"
    sudoers.parent.mkdir(parents=True, exist_ok=True)
    sudoers.write_text("# new\n")
    firewall = system / "usr/local/sbin/sunbeam-firewall"
    firewall.parent.mkdir(parents=True)
    firewall.write_text("#!/bin/sh\necho \"$@\" > \"%s\"\n" % (tmp_path / "fw.log"))
    firewall.chmod(0o755)

    body = f"""
CREATE_ONLY=1
SYSTEM_PHASE=true
CREATED_SUDOERS=true
CREATED_HELPER=true
CREATED_HELPER_DIR=true
CREATED_FIREWALL_SCRIPT=true
rollback_system_changes
"""
    result = _source(INSTALL, body, env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert not sudoers.exists()
    assert not helper.exists()
    assert not firewall.exists()
    assert (tmp_path / "fw.log").read_text().strip() == "--remove"


@pytest.mark.skipif(os.geteuid() != 0, reason="installs a root-owned file")
def test_existing_sudoers_is_backed_up_and_restored_on_rollback(tmp_path: Path) -> None:
    env, system, bin_dir = _privilege_env(tmp_path)
    sudoers = system / "etc/sudoers.d/sunbeam-display"
    sudoers.write_text("# operator's original\n", encoding="utf-8")
    body = """
install_display_privilege || exit 9
grep -q NOPASSWD "$SUDOERS_FILE" || exit 8
SYSTEM_PHASE=true
rollback_system_changes
"""
    result = _source(INSTALL, body, env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert sudoers.read_text(encoding="utf-8") == "# operator's original\n"
    assert not list(sudoers.parent.glob("sunbeam-display.*"))


@pytest.mark.skipif(os.geteuid() != 0, reason="installs a root-owned file")
def test_sudoers_backup_removed_after_successful_install(tmp_path: Path) -> None:
    env, system, bin_dir = _privilege_env(tmp_path)
    sudoers = system / "etc/sudoers.d/sunbeam-display"
    sudoers.write_text("# old\n", encoding="utf-8")
    result = _source(INSTALL, "install_display_privilege\nSYSTEM_PHASE=true\nend_system_phase", env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "NOPASSWD" in sudoers.read_text(encoding="utf-8")
    assert not list(sudoers.parent.glob("sunbeam-display.*"))


# ---------------------------------------------------------------------------
# Autostart
# ---------------------------------------------------------------------------

def test_vdisplay_guard_not_installed_without_autostart(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    env = _base_env(tmp_path, bin_dir)
    body = "AUTOSTART_MODE=false\ninstall_vdisplay"
    result = _source(INSTALL, body, env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert not (tmp_path / "home/.config/systemd/user/sunbeam-guard.timer").exists()


def test_autostart_unit_targets_graphical_session(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "systemctl.log"
    _systemctl_stub(bin_dir, log)
    env = _base_env(tmp_path, bin_dir)
    body = "AUTOSTART_MODE=true\ninstall_systemd_user_unit"
    result = _source(INSTALL, body, env)
    assert result.returncode == 0, result.stdout + result.stderr
    unit = tmp_path / "home/.config/systemd/user/sunbeam.service"
    text = unit.read_text(encoding="utf-8")
    assert "After=graphical-session.target" in text
    assert "PartOf=graphical-session.target" in text
    assert "WantedBy=graphical-session.target" in text
    assert "network.target" not in text
    assert "ExecStart=" in text and ".local/bin/sunbeam" in text


# ---------------------------------------------------------------------------
# Uninstall
# ---------------------------------------------------------------------------

def _make_uninstall_layout(tmp_path: Path) -> tuple[dict, Path, Path, Path]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _sudo_stub(bin_dir)
    log = tmp_path / "systemctl.log"
    _systemctl_stub(bin_dir, log)
    home = tmp_path / "home with space"
    (home / ".local/bin").mkdir(parents=True)
    (home / ".local/share/applications").mkdir(parents=True)
    (home / ".local/share/sunbeam/venv").mkdir(parents=True)
    (home / ".config/systemd/user").mkdir(parents=True)
    (home / ".config/sunbeam").mkdir(parents=True)
    (home / ".cache/sunbeam").mkdir(parents=True)
    for path in (
        home / ".local/bin/sunbeam",
        home / ".local/bin/vdisplay",
        home / ".local/share/applications/sunbeam.desktop",
        home / ".local/share/sunbeam/venv/pyvenv.cfg",
        home / ".config/systemd/user/sunbeam.service",
        home / ".config/systemd/user/sunbeam-guard.timer",
        home / ".config/systemd/user/sunbeam-guard.service",
        home / ".config/sunbeam/remote.json",
        home / ".cache/sunbeam/blob",
    ):
        path.write_text("x", encoding="utf-8")

    system = tmp_path / "system"
    (system / "etc/sudoers.d").mkdir(parents=True)
    (system / "etc/sudoers.d/sunbeam-display").write_text("# rule\n")
    (system / "usr/local/lib/sunbeam").mkdir(parents=True)
    (system / "usr/local/lib/sunbeam/display-priv").write_text("x")
    (system / "usr/local/sbin").mkdir(parents=True)
    fw = system / "usr/local/sbin/sunbeam-firewall"
    fw.write_text("#!/bin/sh\necho \"$@\" > \"%s\"\n" % (tmp_path / "fw.log"))
    fw.chmod(0o755)
    (system / "etc/NetworkManager/dispatcher.d").mkdir(parents=True)
    (system / "etc/NetworkManager/dispatcher.d/90-sunbeam-firewall").write_text("x")

    env = _base_env(tmp_path, bin_dir, home)
    env["SUNBEAM_SYSTEM_ROOT"] = str(system)
    env["SUNBEAM_ALLOW_ROOT"] = "1"
    return env, home, system, log


@pytest.mark.skipif(os.geteuid() != 0, reason="removes a test root-owned layout")
def test_uninstall_reverts_everything_and_keeps_sunshine(tmp_path: Path) -> None:
    env, home, system, log = _make_uninstall_layout(tmp_path)
    result = _run(["bash", UNINSTALL, "--purge"], env)
    assert result.returncode == 0, result.stdout + result.stderr

    assert not (home / ".local/share/sunbeam").exists()
    assert not (home / ".local/bin/sunbeam").exists()
    assert not (home / ".local/bin/vdisplay").exists()
    assert not (home / ".local/share/applications/sunbeam.desktop").exists()
    assert not (home / ".config/systemd/user/sunbeam.service").exists()
    assert not (home / ".config/sunbeam").exists()
    assert not (home / ".cache/sunbeam").exists()
    assert not (system / "etc/sudoers.d/sunbeam-display").exists()
    assert not (system / "usr/local/lib/sunbeam").exists()
    assert not (system / "usr/local/sbin/sunbeam-firewall").exists()
    assert not (system / "etc/NetworkManager/dispatcher.d/90-sunbeam-firewall").exists()
    assert (tmp_path / "fw.log").read_text().strip() == "--remove"

    calls = log.read_text().splitlines()
    assert not any("sunshine" in call for call in calls), calls


def _fake_vdisplay(home: Path, tmp_path: Path, rc: int) -> Path:
    vd = home / ".local/bin/vdisplay"
    vd.parent.mkdir(parents=True, exist_ok=True)
    # Record whether the sudoers grant still existed when it ran.
    vd.write_text(
        "#!/bin/sh\necho \"$@\" >> \"%s\"\n"
        "[ -e \"%s\" ] && echo granted >> \"%s\"\nexit %d\n"
        % (tmp_path / "vd.log", tmp_path / "system/etc/sudoers.d/sunbeam-display", tmp_path / "vd.log", rc)
    )
    vd.chmod(0o755)
    return vd


@pytest.mark.skipif(os.geteuid() != 0, reason="removes a test root-owned layout")
def test_uninstall_restores_panel_before_removing_grant(tmp_path: Path) -> None:
    env, home, system, log = _make_uninstall_layout(tmp_path)
    _fake_vdisplay(home, tmp_path, 0)
    state = home / ".config/sunshine/vd-panel.state"
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text("drm=card0-eDP-1\n")
    result = _run(["bash", UNINSTALL], env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (tmp_path / "vd.log").read_text().split() == ["panel-restore", "granted"]
    assert not (system / "etc/sudoers.d/sunbeam-display").exists()


@pytest.mark.skipif(os.geteuid() != 0, reason="removes a test root-owned layout")
def test_uninstall_warns_when_panel_restore_fails(tmp_path: Path) -> None:
    env, home, system, log = _make_uninstall_layout(tmp_path)
    _fake_vdisplay(home, tmp_path, 1)
    state = home / ".config/sunshine/vd-panel.state"
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text("drm=card0-eDP-1\n")
    result = _run(["bash", UNINSTALL], env)
    assert "panel may still be dark" in result.stdout + result.stderr


@pytest.mark.skipif(os.geteuid() != 0, reason="removes a test root-owned layout")
def test_uninstall_skips_restore_without_record(tmp_path: Path) -> None:
    env, home, system, log = _make_uninstall_layout(tmp_path)
    _fake_vdisplay(home, tmp_path, 0)
    result = _run(["bash", UNINSTALL], env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert not (tmp_path / "vd.log").exists()


@pytest.mark.skipif(os.geteuid() != 0, reason="removes a test root-owned layout")
def test_uninstall_uses_noninteractive_sudo_for_root_paths(tmp_path: Path) -> None:
    # Root can stat everything, so the failure mode (sudo cannot prompt, so `test -e`
    # is read as "absent") cannot be reproduced as root. Assert the code path instead:
    # every privileged lookup is non-interactive and an ambiguous result is an error.
    text = UNINSTALL.read_text(encoding="utf-8")
    assert 'sudo -n test -e "$path"' in text
    assert "Could not determine" in text
    assert "FAILED_COUNT" in text


# ---------------------------------------------------------------------------
# Firewall script
# ---------------------------------------------------------------------------

def _firewall_env(tmp_path: Path, status_lines: str, numbered_lines: str) -> tuple[dict, Path]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    status = tmp_path / "status.txt"
    numbered = tmp_path / "numbered.txt"
    log = tmp_path / "ufw.log"
    status.write_text(status_lines)
    numbered.write_text(numbered_lines)
    _ufw_stub(bin_dir, status, numbered, log)
    env = _base_env(tmp_path, bin_dir)
    env["SUNBEAM_FW_LOCK"] = str(tmp_path / "run/lock")
    env["SUNBEAM_FW_CONF"] = str(tmp_path / "no-such.conf")
    return env, log


def test_firewall_apply_tags_rules_and_scopes_multicast(tmp_path: Path) -> None:
    env, log = _firewall_env(tmp_path, "Status: active\n", "Status: active\n")
    result = _run(["bash", FIREWALL], env)
    assert result.returncode == 0, result.stdout + result.stderr

    calls = log.read_text()
    assert "allow from 10.42.0.0/24 to any port 8787 proto tcp comment sunbeam" in calls
    assert "allow from 10.42.1.0/24 to any port 5353 proto udp comment sunbeam" in calls
    assert "route allow from 10.42.0.0/24 comment sunbeam" in calls
    # DNS/mDNS/LLMNR must not be opened to every link-local neighbour.
    assert "fe80::/10 to any port 5353" not in calls
    assert "fe80::/10 to any port 5355" not in calls
    assert "fe80::/10 to any port 53 " not in calls
    # Panel and Sunshine still reachable over link-local.
    assert "allow from fe80::/10 to any port 8787 proto tcp comment sunbeam" in calls


def test_firewall_remove_deletes_only_tagged_rules(tmp_path: Path) -> None:
    status = "Status: active\n"
    numbered = (
        "Status: active\n"
        "[ 1] 22/tcp                     ALLOW IN    10.0.0.5\n"
        "[ 2] 8787/tcp                   ALLOW IN    10.42.1.0/24   # sunbeam\n"
        "[ 3] 53/udp                     ALLOW IN    10.42.0.0/24   # sunbeam\n"
        "[ 4] 47984:48010/tcp            ALLOW IN    10.42.0.0/24   # sunbeam\n"
        "[ 5] 5355/udp                   ALLOW IN    fe80::/10\n"
    )
    env, log = _firewall_env(tmp_path, status, numbered)
    result = _run(["bash", FIREWALL, "--remove"], env)
    assert result.returncode == 0, result.stdout + result.stderr

    calls = log.read_text().splitlines()
    assert calls == ["--force delete 4", "--force delete 3", "--force delete 2"]
    assert not any("allow " in call for call in calls)


def test_firewall_remove_ignores_prefix_matching_tags(tmp_path: Path) -> None:
    numbered = (
        "Status: active\n"
        "[ 1] 8787/tcp                   ALLOW IN    10.0.0.0/24   # sunbeam-admin\n"
        "[ 2] 8787/tcp                   ALLOW IN    10.42.1.0/24   # sunbeam\n"
        "[ 3] 22/tcp                     ALLOW IN    10.0.0.9   # sunbeamX\n"
    )
    env, log = _firewall_env(tmp_path, "Status: active\n", numbered)
    result = _run(["bash", FIREWALL, "--remove"], env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert log.read_text().splitlines() == ["--force delete 2"]


def test_firewall_waits_for_lock_instead_of_dropping_event(tmp_path: Path) -> None:
    env, log = _firewall_env(tmp_path, "Status: active\n", "Status: active\n")
    lock = tmp_path / "run" / "lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    holder = subprocess.Popen(["flock", str(lock), "sleep", "1.5"])
    try:
        time.sleep(0.3)
        result = _run(["bash", FIREWALL], env)
    finally:
        holder.wait()
    assert result.returncode == 0, result.stdout + result.stderr
    assert "allow from" in log.read_text()


def test_firewall_firewalld_skips_with_message(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write(bin_dir / "firewall-cmd", "#!/bin/sh\nexit 0\n")
    env = _base_env(tmp_path, bin_dir)
    env["SUNBEAM_FW_LOCK"] = str(tmp_path / "run/lock")
    result = _run(["bash", FIREWALL], env)
    assert result.returncode == 2  # skipped: nothing applied
    assert "firewalld" in result.stdout + result.stderr
    assert "does not manage" in result.stdout + result.stderr


# ---------------------------------------------------------------------------
# venv must be built at its final path (venvs are not relocatable)
# ---------------------------------------------------------------------------

def _fake_venv_install(home: Path) -> Path:
    """Create a real venv at the installer's final path with a stub `app.main`."""
    venv = home / ".local/share/sunbeam/venv"
    venv.parent.mkdir(parents=True)
    subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
    site = next((venv / "lib").glob("python*/site-packages"))
    (site / "app").mkdir()
    (site / "app" / "__init__.py").write_text("")
    (site / "app" / "main.py").write_text("")
    entry = venv / "bin" / "sunbeam"
    entry.write_text(f"#!{venv}/bin/python\nprint('ok')\n")
    entry.chmod(0o755)
    return venv


def test_build_venv_does_not_relocate_a_staged_venv() -> None:
    text = INSTALL.read_text(encoding="utf-8")
    body = text.split("build_venv() {", 1)[1].split("\n}\n", 1)[0]
    assert "venv.new" not in body
    assert 'mv "${stage}"' not in body
    assert 'python3 -m venv "${VENV_DIR}"' in body


def test_verify_venv_accepts_final_path_and_checks_shebang(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    venv = _fake_venv_install(home)
    env = _base_env(tmp_path, bin_dir, home)
    first = venv.joinpath("bin/sunbeam").read_text(encoding="utf-8", errors="replace").splitlines()[0]
    assert first == f"#!{venv}/bin/python"
    result = _source(INSTALL, "verify_venv", env)
    assert result.returncode == 0, result.stdout + result.stderr


def test_verify_venv_rejects_relocated_venv(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    venv = _fake_venv_install(home)
    staging = home / ".local/share/sunbeam/venv.new.1"
    venv.rename(staging)
    staging.rename(venv)  # moved away and back is fine ...
    # ... but a venv created elsewhere and renamed into place is not.
    other = tmp_path / "elsewhere"
    subprocess.run([sys.executable, "-m", "venv", str(other)], check=True)
    shutil.rmtree(venv)
    other.rename(venv)
    result = _source(INSTALL, "verify_venv", _base_env(tmp_path, bin_dir, home))
    assert result.returncode != 0


# ---------------------------------------------------------------------------
# Post-install self-check
# ---------------------------------------------------------------------------

def _selfcheck_env(tmp_path: Path, launcher_body: str | None) -> tuple[dict, Path]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    venv = _fake_venv_install(home)
    if launcher_body is not None:
        (home / ".local/bin").mkdir(parents=True, exist_ok=True)
        _write(home / ".local/bin/sunbeam", launcher_body)
    return _base_env(tmp_path, bin_dir, home), venv


def test_self_check_uses_venv_python_and_launcher_not_path_python() -> None:
    body = INSTALL.read_text(encoding="utf-8").split("run_self_check() {", 1)[1].split("\n}\n", 1)[0]
    assert '"${VENV_DIR}/bin/python"' in body
    assert "source " not in body
    assert not re.search(r"^\s*(QT_QPA_PLATFORM=\S+ )?python ", body, re.M)


def test_self_check_passes_with_working_launcher(tmp_path: Path) -> None:
    env, _ = _selfcheck_env(tmp_path, "#!/bin/sh\necho report\necho 'Missing required tools: x' >&2\nexit 1\n")
    result = _source(INSTALL, "run_self_check", env)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("body", [None, "#!/nonexistent/python\n", "#!/bin/sh\necho Traceback >&2\nexit 1\n"])
def test_self_check_failure_fails(tmp_path: Path, body) -> None:
    env, _ = _selfcheck_env(tmp_path, body)
    result = _source(INSTALL, "run_self_check", env)
    assert result.returncode != 0
    assert "Self-check failed" in result.stdout + result.stderr


def test_self_check_fails_when_app_not_importable(tmp_path: Path) -> None:
    env, venv = _selfcheck_env(tmp_path, "#!/bin/sh\nexit 0\n")
    shutil.rmtree(next((venv / "lib").glob("python*/site-packages/app")))
    result = _source(INSTALL, "run_self_check", env)
    assert result.returncode != 0


# ---------------------------------------------------------------------------
# User-level rollback
# ---------------------------------------------------------------------------

def _user_env(tmp_path: Path) -> tuple[dict, Path]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _systemctl_stub(bin_dir, tmp_path / "systemctl.log")
    home = tmp_path / "home"
    home.mkdir()
    return _base_env(tmp_path, bin_dir, home), home


def test_fresh_install_failure_leaves_no_user_level_files(tmp_path: Path) -> None:
    env, home = _user_env(tmp_path)
    body = """
USER_PHASE=true
create_directories || exit 11
mkdir -p "$VENV_DIR/bin"; VENV_TOUCHED=true; echo x > "$VENV_DIR/bin/python"
AUTOSTART_MODE=true
create_desktop_entry || exit 12
install_vdisplay
install_systemd_user_unit || exit 13
test -e "$BIN_DIR/sunbeam" || exit 14
rollback_user_changes
"""
    result = _source(INSTALL, body, env)
    assert result.returncode == 0, result.stdout + result.stderr
    leftovers = sorted(str(p.relative_to(home)) for p in home.rglob("*"))
    assert leftovers == [], leftovers


def test_failed_reinstall_restores_previous_files_and_venv(tmp_path: Path) -> None:
    env, home = _user_env(tmp_path)
    launcher = home / ".local/bin/sunbeam"
    desktop = home / ".local/share/applications/sunbeam.desktop"
    venv = home / ".local/share/sunbeam/venv"
    for path, text in ((launcher, "old-launcher"), (desktop, "old-desktop"), (venv / "bin/python", "old-venv")):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    body = """
USER_PHASE=true
create_directories || exit 11
# emulate build_venv's move-aside and a half-built replacement
VENV_BACKUP="$APP_DIR/venv.bak.$$"; mv "$VENV_DIR" "$VENV_BACKUP"; VENV_TOUCHED=true
mkdir -p "$VENV_DIR/bin"; echo new > "$VENV_DIR/bin/python"
create_desktop_entry || exit 12
rollback_user_changes
"""
    result = _source(INSTALL, body, env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert launcher.read_text() == "old-launcher"
    assert desktop.read_text() == "old-desktop"
    assert (venv / "bin/python").read_text() == "old-venv"
    assert not list((home / ".local/share/sunbeam").glob("venv.bak*"))


def test_successful_install_keeps_user_files(tmp_path: Path) -> None:
    env, home = _user_env(tmp_path)
    body = """
USER_PHASE=true
create_directories && create_desktop_entry || exit 12
end_user_phase
rollback_user_changes
"""
    result = _source(INSTALL, body, env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (home / ".local/bin/sunbeam").exists()


def test_do_install_wires_user_rollback() -> None:
    text = INSTALL.read_text(encoding="utf-8")
    assert "rollback_user_changes" in text.split("do_install() {", 1)[1].split("_do_install() {", 1)[0]


# ---------------------------------------------------------------------------
# Optional firewall step
# ---------------------------------------------------------------------------

def _fw_install_env(tmp_path: Path, ufw_rc: int | None, with_nm: bool) -> tuple[dict, Path]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _sudo_stub(bin_dir)
    if ufw_rc is not None:
        _write(bin_dir / "ufw", f"#!/bin/sh\n[ \"$1\" = status ] && exit {ufw_rc}\nexit 0\n")
    home = tmp_path / "home"
    home.mkdir()
    system = tmp_path / "system"  # deliberately empty: no usr/local/sbin
    system.mkdir()
    if with_nm:
        (system / "etc/NetworkManager/dispatcher.d").mkdir(parents=True)
    env = _base_env(tmp_path, bin_dir, home)
    env["SUNBEAM_SYSTEM_ROOT"] = str(system)
    env["SUNBEAM_ALLOW_ROOT"] = "1"
    env["SUNBEAM_FW_LOCK"] = str(tmp_path / "run/lock")
    return env, system


@pytest.mark.skipif(os.geteuid() != 0, reason="installs root-owned files")
def test_firewall_install_creates_sbin_and_skips_hook_without_networkmanager(tmp_path: Path) -> None:
    env, system = _fw_install_env(tmp_path, ufw_rc=0, with_nm=False)
    result = _source(INSTALL, "install_firewall_rules", env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (system / "usr/local/sbin/sunbeam-firewall").is_file()
    assert not (system / "etc/NetworkManager").exists()
    assert "Firewall rules installed" in result.stdout
    assert "skipping the link-change hook" in result.stdout + result.stderr


@pytest.mark.skipif(os.geteuid() != 0, reason="installs root-owned files")
def test_firewall_install_installs_hook_when_networkmanager_present(tmp_path: Path) -> None:
    env, system = _fw_install_env(tmp_path, ufw_rc=0, with_nm=True)
    result = _source(INSTALL, "install_firewall_rules", env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (system / "etc/NetworkManager/dispatcher.d/90-sunbeam-firewall").is_file()


@pytest.mark.skipif(os.geteuid() != 0, reason="installs root-owned files")
def test_firewall_not_claimed_installed_when_ufw_unusable(tmp_path: Path) -> None:
    env, system = _fw_install_env(tmp_path, ufw_rc=1, with_nm=True)
    result = _source(INSTALL, "install_firewall_rules", env)
    assert result.returncode == 0, result.stdout + result.stderr  # optional step
    out = result.stdout + result.stderr
    assert "Firewall rules installed" not in out
    assert "NOT applied" in out
    # nothing left behind by a skipped step
    assert not (system / "usr/local/sbin/sunbeam-firewall").exists()
    assert not (system / "etc/NetworkManager/dispatcher.d/90-sunbeam-firewall").exists()


def test_firewall_script_exit_codes(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write(bin_dir / "ufw", "#!/bin/sh\nexit 1\n")
    env = _base_env(tmp_path, bin_dir)
    env["SUNBEAM_FW_LOCK"] = str(tmp_path / "run/lock")
    assert _run(["bash", FIREWALL], env).returncode == 2


def test_firewall_failure_never_aborts_install() -> None:
    text = INSTALL.read_text(encoding="utf-8")
    body = text.split("begin_system_phase\n", 2)[-1]
    assert "Firewall installation failed" not in text
    assert "install_firewall_rules ||" in body


@pytest.mark.skipif(os.geteuid() != 0, reason="removes a test root-owned layout")
def test_uninstall_removes_empty_sunshine_dropin_dir_but_keeps_foreign_files(tmp_path: Path) -> None:
    env, home, system, log = _make_uninstall_layout(tmp_path)
    dropin = home / ".config/systemd/user/sunshine.service.d"
    dropin.mkdir()
    (dropin / "sunbeam-recover.conf").write_text("x")
    result = _run(["bash", UNINSTALL], env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert not dropin.exists()

    (tmp_path / "second").mkdir()
    env, home, system, log = _make_uninstall_layout(tmp_path / "second")
    dropin = home / ".config/systemd/user/sunshine.service.d"
    dropin.mkdir()
    (dropin / "sunbeam-recover.conf").write_text("x")
    (dropin / "mine.conf").write_text("keep")
    result = _run(["bash", UNINSTALL], env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (dropin / "mine.conf").read_text() == "keep"
