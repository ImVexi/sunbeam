"""vdisplay --name: several named outputs, one never touches another (dry-run only)."""
from __future__ import annotations

import subprocess
from pathlib import Path

SCRIPT = str(Path(__file__).resolve().parent.parent / "scripts" / "vdisplay")


def run(*args):
    r = subprocess.run(["bash", SCRIPT, *args, "--dry-run"], capture_output=True, text=True,
                       env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent"}, timeout=20)
    return r.returncode, r.stdout, r.stderr


def test_two_names_get_distinct_krfb_commands():
    _, a, _ = run("start", "--name", "Sunbeam-1", "--width", "1920", "--height", "1080", "--at", "-1920,0")
    _, b, _ = run("start", "--name", "Sunbeam-2", "--width", "2360", "--height", "1640", "--at", "1280,0")
    assert "krfb-virtualmonitor --name Sunbeam-1 --resolution 1920x1080" in a
    assert "output.Sunbeam-1.position.-1920,0" in a
    assert "krfb-virtualmonitor --name Sunbeam-2 --resolution 2360x1640" in b
    assert "Sunbeam-1" not in b and "Sunbeam-2" not in a


def test_stop_names_only_its_own_unit():
    rc, out, _ = run("stop", "--name", "Sunbeam-2")
    assert rc == 0
    assert "krfb-vm-Sunbeam-2.service" in out
    assert "Sunbeam-1" not in out
    assert "leaves untouched" in out


def test_unnamed_start_keeps_legacy_command():
    _, out, _ = run("start", "--width", "800", "--height", "600")
    assert "krfb-virtualmonitor --resolution 800x600" in out
    assert "--name" not in out


def test_bad_name_and_at_rejected():
    assert run("start", "--name", "a b;rm", "--width", "1", "--height", "2")[0] == 2
    assert run("start", "--name", "ok", "--at", "x,y", "--width", "2", "--height", "2")[0] == 2


def test_script_keeps_named_outputs_out_of_unnamed_lookup():
    text = Path(SCRIPT).read_text()
    assert "skip[" in text and "vd-named" in text
    # unnamed teardown only kills the unnamed krfb pattern
    assert "pkill -f 'krfb-virtualmonitor --resolution'" in text
