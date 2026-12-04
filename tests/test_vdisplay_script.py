"""scripts/vdisplay driven end-to-end against fake binaries and a fake sysfs.

No real compositor, sudo or sysfs is touched: every external command is a stub on PATH
and the DRM/backlight roots are redirected into a temp tree.
"""

import os
import shutil
import socket
import stat
import subprocess
import tempfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "vdisplay"

KSCREEN_NO_VIRTUAL = """#!/bin/sh
if [ "$1" = "-o" ]; then
if [ "$(cat "$VD_DRM_ROOT/card0-eDP-1/status")" = connected ]; then
cat <<'EOT'
Output: 1 eDP-1 enabled connected
	enabled
	Geometry: 0,0 1920x1080
	Modes: 0:1920x1080@60*
EOT
fi
if [ -f "$FAKE_LOG/virtual" ]; then
cat <<'EOT'
Output: 2 Virtual-Monitor enabled connected
	enabled
	Geometry: 0,0 2360x1640
	Modes: 0:2360x1640@60*
EOT
fi
fi
exit 0
"""

FAKE_SUDO = """#!/bin/sh
# Stand-in for `sudo -n`: runs the command as the current user, recording the call.
echo "$@" >> "$FAKE_LOG/sudo.log"
[ "$1" = "-n" ] && shift
[ -n "$FAKE_SUDO_FAIL" ] && { echo "sudo: a password is required" >&2; exit 1; }
exec "$@"
"""

FAKE_HELPER = """#!/bin/sh
# Fake display-priv: panel|connector NAME on|off, backlight [NAME] VALUE
echo "$@" >> "$FAKE_LOG/helper.log"
case "$1" in
  panel|connector)
    case "$2" in card*-*) d="$VD_DRM_ROOT/$2" ;; *) d="$VD_DRM_ROOT/card0-$2" ;; esac
    [ -f "$d/status" ] || exit 1
    if [ "$3" = on ]; then echo connected > "$d/status"; else echo disconnected > "$d/status"; fi ;;
  backlight)
    if [ $# -eq 3 ]; then echo "$3" > "$VD_BACKLIGHT_ROOT/$2/bl_power"; else echo "$2" > "$VD_BACKLIGHT_ROOT/intel_backlight/bl_power"; fi ;;
  *) exit 2 ;;
esac
"""


def _exe(path: Path, body: str):
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


class Env:
    def __init__(self):
        self.root = Path(tempfile.mkdtemp(prefix="vd"))
        self.home = self.root / "home"
        self.bin = self.root / "bin"
        self.run = self.root / "run"
        self.log = self.root / "log"
        self.drm = self.root / "drm"
        self.bl = self.root / "bl"
        for d in (self.home, self.bin, self.run, self.log, self.drm, self.bl):
            d.mkdir()
        self.edp = self.drm / "card0-eDP-1"
        self.edp.mkdir()
        (self.edp / "status").write_text("disconnected\n")
        (self.bl / "intel_backlight").mkdir()
        (self.bl / "intel_backlight" / "bl_power").write_text("4\n")
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.bind(str(self.run / "wayland-1"))
        _exe(self.bin / "kscreen-doctor", KSCREEN_NO_VIRTUAL)
        _exe(self.bin / "sudo", FAKE_SUDO)
        self.helper = self.bin / "fake-display-priv"
        _exe(self.helper, FAKE_HELPER)
        _exe(self.bin / "systemd-run", '#!/bin/sh\necho "$@" >> "$FAKE_LOG/systemd-run.log"\nexit 0\n')
        _exe(self.bin / "pgrep", '#!/bin/sh\ncase "$*" in *sunshine*) exit 0 ;; esac\nexit 1\n')
        _exe(self.bin / "ip", '#!/bin/sh\ncase "$*" in\n *"route show default"*) echo "default via 10.0.0.1 dev wlan0" ;;\n *neigh*) [ -f "$FAKE_LOG/neigh" ] && cat "$FAKE_LOG/neigh" ;;\nesac\nexit 0\n')
        for name in ("systemctl", "pkill", "ss", "iw", "pw-dump", "notify-send"):
            _exe(self.bin / name, "#!/bin/sh\nexit 1\n" if name in ("pgrep", "pw-dump") else "#!/bin/sh\nexit 0\n")
        self.state = self.home / ".config" / "sunshine" / "vd-panel.state"
        self.state.parent.mkdir(parents=True)

    def env(self, **extra):
        env = dict(os.environ)
        env.update(
            HOME=str(self.home), XDG_CONFIG_HOME=str(self.home / ".config"),
            XDG_RUNTIME_DIR=str(self.run), VD_DRM_ROOT=str(self.drm),
            VD_BACKLIGHT_ROOT=str(self.bl), FAKE_LOG=str(self.log),
            SUNBEAM_DISPLAY_PRIV=str(self.helper),
            PATH=f"{self.bin}:{env['PATH']}",
        )
        env.pop("WAYLAND_DISPLAY", None)
        env.update(extra)
        return env

    def call(self, *args, **extra):
        return subprocess.run(["bash", str(SCRIPT), *args], env=self.env(**extra),
                              capture_output=True, text=True, timeout=60)

    def status(self):
        return (self.edp / "status").read_text().strip()

    def bl_power(self):
        return (self.bl / "intel_backlight" / "bl_power").read_text().strip()

    def close(self):
        self.sock.close()
        shutil.rmtree(self.root, ignore_errors=True)


@pytest.fixture
def vd():
    e = Env()
    yield e
    e.close()


def _dead_pid():
    p = subprocess.Popen(["true"])
    p.wait()
    return p.pid


# --- 1: app died after switching the panel off --------------------------------

def test_reconcile_restores_panel_when_app_that_darkened_it_is_dead(vd):
    vd.state.write_text(f"drm=card0-eDP-1\nbl=intel_backlight\npid={_dead_pid()}\n")
    r = vd.call("reconcile")
    assert r.returncode == 0, r.stderr
    assert vd.status() == "connected" and vd.bl_power() == "0"
    assert not vd.state.exists()


# --- 2: record survives a failed restore --------------------------------------

def test_failed_restore_keeps_record_and_reports(vd):
    vd.state.write_text(f"drm=card0-eDP-1\nbl=intel_backlight\npid={_dead_pid()}\n")
    r = vd.call("stop", VD_FORCE_TEARDOWN="1", FAKE_SUDO_FAIL="1")
    assert r.returncode != 0
    assert "FAILED" in r.stderr
    assert vd.state.exists()  # still there so the guard can retry
    assert vd.status() == "disconnected"


def test_successful_restore_clears_record(vd):
    vd.state.write_text(f"drm=card0-eDP-1\nbl=intel_backlight\npid={_dead_pid()}\n")
    r = vd.call("stop", VD_FORCE_TEARDOWN="1")
    assert r.returncode == 0, r.stderr
    assert not vd.state.exists()
    assert vd.status() == "connected" and vd.bl_power() == "0"


# --- 3: privileged writes go through the helper, never sudo sh -c ---------------

def test_panel_off_uses_helper_not_sh_c(vd):
    (vd.edp / "status").write_text("connected\n")
    (vd.log / "virtual").write_text("")
    r = vd.call("mode", "only")
    assert r.returncode == 0, r.stderr
    assert vd.status() == "disconnected" and vd.bl_power() == "4"
    sudo_log = (vd.log / "sudo.log").read_text()
    assert "sh -c" not in sudo_log
    assert str(vd.helper) in sudo_log
    log = (vd.log / "helper.log").read_text()
    assert "connector card0-eDP-1 off" in log and "panel" not in log


def test_panel_off_reports_failure_when_sudo_refuses(vd):
    (vd.edp / "status").write_text("connected\n")
    (vd.log / "virtual").write_text("")
    r = vd.call("mode", "only", FAKE_SUDO_FAIL="1")
    assert r.returncode != 0
    assert "panel off failed" in r.stderr
    assert vd.status() == "connected"


# --- 4: documented safety nets exist -------------------------------------------

def test_panel_off_refused_without_allow_flag(vd):
    (vd.edp / "status").write_text("connected\n")
    r = vd.call("panel-off")
    assert r.returncode != 0
    assert "VDISPLAY_ALLOW_PANEL_OFF" in r.stderr
    assert vd.status() == "connected"
    assert not (vd.log / "helper.log").exists()


def test_solo_arms_the_guard_timer(vd):
    (vd.edp / "status").write_text("connected\n")
    (vd.log / "virtual").write_text("")
    r = vd.call("mode", "only")
    assert r.returncode == 0, r.stderr
    armed = (vd.log / "systemd-run.log").read_text()
    assert "--on-active=120" in armed and "panel-restore" in armed


def test_panel_restore_command_brings_panel_back(vd):
    vd.state.write_text("drm=card0-eDP-1\nbl=intel_backlight\n")
    r = vd.call("panel-restore")
    assert r.returncode == 0, r.stderr
    assert vd.status() == "connected" and not vd.state.exists()


# --- 5: client detection is not tied to wlan0/usb0 ------------------------------

def _idle_reconcile(vd, neigh=None):
    (vd.log / "virtual").write_text("")
    (vd.edp / "status").write_text("connected\n")
    if neigh:
        (vd.log / "neigh").write_text(neigh)
    first = vd.call("reconcile", VD_CLIENT_GONE="0")
    second = vd.call("reconcile", VD_CLIENT_GONE="0")
    log = vd.home / ".config" / "sunshine" / "vdisplay.log"
    return first, second, log.read_text() if log.exists() else ""


def test_idle_client_on_ap0_keeps_the_display(vd):
    _, _, log = _idle_reconcile(vd, "192.168.4.23 dev ap0 lladdr aa:bb:cc:dd:ee:ff REACHABLE\n")
    assert "tearing down" not in log
    assert "no client" not in log


def test_no_client_anywhere_still_tears_down(vd):
    _, _, log = _idle_reconcile(vd)
    assert "tearing down" in log


def test_uplink_neighbours_do_not_count_as_clients(vd):
    # The router on the default-route interface is not a Moonlight client.
    _, _, log = _idle_reconcile(vd, "10.0.0.1 dev wlan0 lladdr aa:bb:cc:dd:ee:00 REACHABLE\n")
    assert "tearing down" in log


def test_wayland_socket_is_discovered_not_hardcoded(vd, tmp_path):
    # Move the socket to wayland-0: the script must still find the compositor.
    vd.sock.close()
    (vd.run / "wayland-1").unlink()
    vd.sock = socket.socket(socket.AF_UNIX)
    vd.sock.bind(str(vd.run / "wayland-0"))
    (vd.log / "virtual").write_text("")
    r = vd.call("reconcile")
    log = vd.home / ".config" / "sunshine" / "vdisplay.log"
    assert "no wayland socket" not in (log.read_text() if log.exists() else "")


def test_no_socket_is_reported_not_silent(vd):
    vd.sock.close()
    (vd.run / "wayland-1").unlink()
    r = vd.call("reconcile")
    assert "no wayland socket" in r.stderr
    log = (vd.home / ".config" / "sunshine" / "vdisplay.log").read_text()
    assert "no wayland socket" in log


def test_no_socket_still_restores_a_dark_panel(vd):
    vd.sock.close()
    (vd.run / "wayland-1").unlink()
    vd.state.write_text("drm=card0-eDP-1\nbl=intel_backlight\n")
    r = vd.call("reconcile")
    assert vd.status() == "connected" and not vd.state.exists()


# --- lock timeout must not be ignored ------------------------------------------

def _hold_lock(vd):
    lockf = vd.home / ".config" / "sunshine" / "vdisplay.lock"
    return subprocess.Popen(["flock", str(lockf), "sleep", "30"])


def test_mutating_command_refuses_when_lock_is_held(vd):
    holder = _hold_lock(vd)
    try:
        import time
        time.sleep(0.3)
        r = vd.call("mode", "extended", VD_LOCK_WAIT="1")
        assert r.returncode != 0 and "lock" in r.stderr
    finally:
        holder.kill()
        holder.wait()


def test_stop_without_lock_still_lights_the_panel_but_does_not_tear_down(vd):
    vd.state.write_text("drm=card0-eDP-1\nbl=intel_backlight\n")
    holder = _hold_lock(vd)
    try:
        import time
        time.sleep(0.3)
        r = vd.call("stop", VD_LOCK_WAIT="1")
        assert r.returncode != 0
        assert vd.status() == "connected" and not vd.state.exists()
    finally:
        holder.kill()
        holder.wait()


# --- helper candidates: only the sudoers-granted path is guaranteed ------------

def test_stale_env_helper_does_not_block_granted_helper(vd, tmp_path):
    stale = vd.bin / "stale-priv"
    _exe(stale, "#!/bin/sh\nexit 1\n")
    vd.state.write_text(f"drm=card0-eDP-1\nbl=intel_backlight\npid={_dead_pid()}\n")
    r = vd.call("panel-restore", SUNBEAM_DISPLAY_PRIV=str(stale),
                VD_PRIV_DEFAULTS=str(vd.helper))
    assert r.returncode == 0, r.stderr
    assert vd.status() == "connected" and vd.bl_power() == "0"


def test_granted_helper_is_tried_before_env_override(vd):
    vd.state.write_text(f"drm=card0-eDP-1\nbl=intel_backlight\npid={_dead_pid()}\n")
    other = vd.bin / "other-priv"
    _exe(other, "#!/bin/sh\necho other >> \"$FAKE_LOG/other.log\"\nexit 1\n")
    r = vd.call("panel-restore", SUNBEAM_DISPLAY_PRIV=str(other),
                VD_PRIV_DEFAULTS=str(vd.helper))
    assert r.returncode == 0, r.stderr
    assert not (vd.log / "other.log").exists()


def test_card_qualified_name_is_tried_first(vd):
    vd.state.write_text(f"drm=card0-eDP-1\nbl=intel_backlight\npid={_dead_pid()}\n")
    r = vd.call("panel-restore")
    assert r.returncode == 0, r.stderr
    first = (vd.log / "helper.log").read_text().splitlines()[0]
    assert first == "connector card0-eDP-1 on"


def test_falls_back_to_plain_name_and_named_backlight_first(vd):
    # helper that only knows the plain spelling
    _exe(vd.helper, FAKE_HELPER.replace('case "$2" in card*-*) d="$VD_DRM_ROOT/$2" ;;', 'case "$2" in card*-*) exit 1 ;;'))
    vd.state.write_text(f"drm=card0-eDP-1\nbl=intel_backlight\npid={_dead_pid()}\n")
    r = vd.call("panel-restore")
    assert r.returncode == 0, r.stderr
    lines = (vd.log / "helper.log").read_text().splitlines()
    assert lines[:2] == ["connector card0-eDP-1 on", "connector eDP-1 on"]
    assert "backlight intel_backlight 0" in lines
