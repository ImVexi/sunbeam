"""B20: Sunshine's prep hooks are validated and can be repaired in one call."""

import json

from app.core.sunshine_hooks import (
    check_hooks,
    doctor_lines,
    ensure_global_prep,
    repair_apps,
    write_json_atomic,
)

CONF = (
    "output_name = Virtual-Monitor\n"
    'global_prep_cmd = [{"do": "/home/old/.local/bin/vdisplay start",'
    ' "undo": "/home/old/.local/bin/vdisplay stop"}]\n'
)

APPS = [
    {
        "name": "Solo Desktop",
        "elevated": "false",
        "prep-cmd": [
            {
                "do": "/home/old/.local/bin/vdisplay start && /home/old/.local/bin/vdisplay mode only",
                "undo": "/home/old/.local/bin/vdisplay stop",
            }
        ],
    },
    {
        "name": "Steam Big Picture",
        "elevated": "true",
        "detached": ["setsid", "steam", "steam://open/bigpicture"],
        "prep-cmd": [{"do": "/home/old/.local/bin/vdisplay start", "undo": "/home/old/.local/bin/vdisplay stop"}],
    },
]


def _vdisplay(tmp_path):
    path = tmp_path / "bin" / "vdisplay"
    path.parent.mkdir()
    path.write_text("#!/bin/sh\n")
    path.chmod(0o755)
    return path


def test_field_install_is_reported_broken(tmp_path):
    vdisplay = _vdisplay(tmp_path)
    report = check_hooks(CONF, APPS, vdisplay)
    assert not report.ok
    assert any("elevated" in problem for problem in report.problems)
    assert any("/home/old" in problem for problem in report.problems)
    assert doctor_lines(report)[0].endswith("broken")


def test_repair_makes_the_report_clean(tmp_path):
    vdisplay = _vdisplay(tmp_path)
    fixed, changes = repair_apps(APPS, vdisplay)
    assert changes
    assert all(isinstance(app["elevated"], bool) for app in fixed)
    conf, changed = ensure_global_prep(
        'output_name = Virtual-Monitor\n'
        'global_prep_cmd = [{"do": "%s start", "undo": "%s stop"}]\n' % (vdisplay, vdisplay),
        vdisplay,
    )
    assert changed is False
    report = check_hooks(conf, fixed, vdisplay)
    assert report.ok, report.problems


def test_repair_preserves_shell_chains_and_unrelated_commands():
    fixed, _ = repair_apps(
        [
            {
                "name": "Solo",
                "prep-cmd": [
                    {"do": "vdisplay start && vdisplay mode only", "undo": "vdisplay stop"}
                ],
            },
            {
                "name": "Other",
                "prep-cmd": [{"do": "/usr/bin/true", "undo": ""}],
            },
        ],
        "/opt/sunbeam/vdisplay",
    )
    assert fixed[0]["prep-cmd"][0]["do"] == (
        "/opt/sunbeam/vdisplay start && /opt/sunbeam/vdisplay mode only"
    )
    assert fixed[1]["prep-cmd"][0]["do"] == "/usr/bin/true"


def test_missing_global_prep_is_added(tmp_path):
    vdisplay = _vdisplay(tmp_path)
    text, changed = ensure_global_prep("output_name = Virtual-Monitor\n", vdisplay)
    assert changed and "global_prep_cmd" in text
    report = check_hooks(text, [], vdisplay)
    assert report.ok, report.problems


def test_missing_apps_file_is_reported(tmp_path):
    report = check_hooks(CONF, None, _vdisplay(tmp_path))
    assert not report.ok
    assert any("apps.json is missing" in problem for problem in report.problems)


def test_write_json_atomic_leaves_valid_json(tmp_path):
    target = tmp_path / "apps.json"
    write_json_atomic(target, APPS)
    assert json.loads(target.read_text()) == APPS
    assert not (tmp_path / "apps.json.tmp").exists()
