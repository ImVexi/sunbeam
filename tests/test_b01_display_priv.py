"""B01: privileged panel writes go through display-priv, never `sudo sh -c`.

The old script passed connector paths into a root shell string, which the exact-argv
sudoers rule cannot authorise (and which is command injection if a broad rule exists).
These tests pin the script shape and exercise the installer/reverter in a fake root.
"""

import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "vdisplay"
APPLY = ROOT / "packaging" / "apply-b01.sh"
REVERT = ROOT / "packaging" / "revert-b01.sh"
SUDOERS_TEMPLATE = ROOT / "packaging" / "sudoers.d" / "sunbeam"


def _script() -> str:
    return SCRIPT.read_text()


def test_vdisplay_never_uses_a_root_shell():
    text = _script()
    assert "sudo -n sh -c" not in text
    assert "sudo -n bash -c" not in text
    assert not re.search(r"sudo\s+-n\s+sh\b", text)


def test_vdisplay_calls_the_narrow_helper_with_connector_and_backlight():
    text = _script()
    assert "display-priv" in text
    assert 'display_priv connector "$conn" off' in text
    assert 'display_priv connector "$conn" on' in text
    assert 'display_priv backlight 4' in text
    assert 'display_priv backlight 0' in text


def test_connector_names_are_validated_before_sudo():
    text = _script()
    assert "valid_connector_name" in text
    assert "^[A-Za-z][A-Za-z0-9_-]{0,63}$" in text


def test_panel_state_survives_without_a_state_file():
    """B22: the app switches the panel too and never wrote vd-panel.state."""
    text = _script()
    panel_on = text.split("panel_on() {", 1)[1].split("\n}", 1)[0]
    assert '[ -f "$st" ] || { return 0; }' not in panel_on
    assert "panel_paths" in panel_on


def test_sudoers_template_has_exact_commands_only():
    text = SUDOERS_TEMPLATE.read_text()
    active = [line for line in text.splitlines() if line.strip() and not line.startswith("#")]
    assert active
    for line in active:
        assert "NOPASSWD:" in line
        assert "ALL" not in line.split("NOPASSWD:", 1)[1]
        assert "display-priv" in line
        assert "*" not in line
        assert "sh -c" not in line
        assert re.search(r"display-priv (connector [A-Za-z][A-Za-z0-9_-]* (on|off)|backlight (0|4))", line)


def _fake_root(tmp_path: Path) -> dict:
    root = tmp_path / "root"
    home = tmp_path / "home"
    (root / "etc" / "sudoers.d").mkdir(parents=True)
    (root / "sys" / "class" / "drm" / "card0-eDP-1").mkdir(parents=True)
    (root / "sys" / "class" / "drm" / "card0-eDP-1" / "status").write_text("connected\n")
    (home / ".config" / "sunshine").mkdir(parents=True)
    (root / "etc" / "sudoers.d" / "sunbeam-display").write_text("# previous rule\n")
    (home / ".config" / "sunshine" / "sunshine.conf").write_text(
        'output_name = Virtual-Monitor\n'
        'global_prep_cmd = [{"do": "/home/old/.local/bin/vdisplay start",'
        ' "undo": "/home/old/.local/bin/vdisplay stop"}]\n'
    )
    (home / ".config" / "sunshine" / "apps.json").write_text(
        '[{"name": "Solo Desktop", "elevated": "false",'
        ' "prep-cmd": [{"do": "/home/old/.local/bin/vdisplay start &&'
        ' /home/old/.local/bin/vdisplay mode only",'
        ' "undo": "/home/old/.local/bin/vdisplay stop"}]}]\n'
    )
    return {"root": root, "home": home}


def _run(script: Path, env: dict, extra: dict | None = None):
    full = dict(os.environ)
    full.update(
        {
            "DESTDIR": str(env["root"]),
            "HOME": str(env["home"]),
            "SUNSHINE_DIR": str(env["home"] / ".config" / "sunshine"),
            "SUDO_BIN": "",
            "SUDO_USER": "tester",
            "SUNBEAM_USER": "tester",
            "VISUDO": "visudo",
        }
    )
    full.update(extra or {})
    return subprocess.run(["bash", str(script)], env=full, capture_output=True, text=True)


def test_apply_writes_exact_argv_and_rewrites_prep_commands(tmp_path):
    env = _fake_root(tmp_path)
    result = _run(APPLY, env)
    assert result.returncode == 0, result.stderr

    sudoers = (env["root"] / "etc" / "sudoers.d" / "sunbeam-display").read_text()
    active = [line for line in sudoers.splitlines() if line.strip() and not line.startswith("#")]
    assert active
    assert all(line.startswith("tester ALL=(root) NOPASSWD: ") for line in active)
    assert "connector eDP-1 on" in sudoers and "connector eDP-1 off" in sudoers
    assert "backlight 0" in sudoers and "backlight 4" in sudoers
    assert "*" not in sudoers and "sh -c" not in sudoers

    apps = (env["home"] / ".config" / "sunshine" / "apps.json").read_text()
    assert '"elevated": false' in apps
    assert "&&" in apps  # a chained prep stays chained
    assert "/home/old" not in apps

    conf = (env["home"] / ".config" / "sunshine" / "sunshine.conf").read_text()
    assert "/home/old" not in conf
    assert conf.count("vdisplay") == 2

    backup = env["root"] / "var" / "backups" / "sunbeam"
    assert list(backup.glob("b01-*/sudoers-display"))
    assert (env["root"] / "usr" / "local" / "lib" / "sunbeam" / "display-priv").exists()


def test_revert_restores_every_backed_up_file(tmp_path):
    env = _fake_root(tmp_path)
    assert _run(APPLY, env).returncode == 0
    result = _run(REVERT, env)
    assert result.returncode == 0, result.stderr
    assert (env["root"] / "etc" / "sudoers.d" / "sunbeam-display").read_text() == "# previous rule\n"
    assert '"elevated": "false"' in (
        env["home"] / ".config" / "sunshine" / "apps.json"
    ).read_text()
    # The helper did not exist before apply, so revert removes it.
    assert not (env["root"] / "usr" / "local" / "lib" / "sunbeam" / "display-priv").exists()


def test_apply_rolls_back_when_validation_fails(tmp_path):
    env = _fake_root(tmp_path)
    result = _run(APPLY, env, {"VISUDO": "/bin/false"})
    assert result.returncode != 0
    assert (env["root"] / "etc" / "sudoers.d" / "sunbeam-display").read_text() == "# previous rule\n"
    assert not (env["root"] / "usr" / "local" / "lib" / "sunbeam" / "display-priv").exists()


def test_scripts_are_syntactically_valid():
    for script in (APPLY, REVERT):
        result = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
