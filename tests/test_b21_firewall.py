"""B21: firewall rules come from the machine, and open only streaming ports."""

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "sunbeam-firewall"


def _exec(path: Path, body: str) -> None:
    path.write_text("#!/bin/bash\n" + body)
    path.chmod(0o755)


def _machine(tmp_path: Path, *, usb_prefix="10.42.1.0/24", ap_prefix="10.42.0.0/24"):
    sysfs = tmp_path / "sys"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (tmp_path / "usbdev" / "usb1" / "1-1").mkdir(parents=True)
    (sysfs / "usb0").mkdir(parents=True)
    (sysfs / "usb0" / "device").symlink_to(tmp_path / "usbdev" / "usb1" / "1-1")
    (sysfs / "wlan0").mkdir()
    (sysfs / "eth0").mkdir()
    (sysfs / "lo").mkdir()

    calls = tmp_path / "ufw.calls"
    _exec(
        bin_dir / "ufw",
        'case "$1" in\n'
        '  status) echo "Status: active" ;;\n'
        '  *) echo "$@" >> "%s" ;;\n'
        "esac\n" % calls,
    )
    _exec(
        bin_dir / "iw",
        'if [ "$1" = dev ] && [ "$3" = info ]; then\n'
        '  [ "$2" = wlan0 ] && echo "        type AP"\n'
        '  [ "$2" = usb0 ] && echo "        type managed"\n'
        "fi\n",
    )
    _exec(
        bin_dir / "ip",
        'if [ "$1" = -4 ]; then\n'
        '  case "$5" in\n'
        '    usb0) echo "%s proto kernel scope link src 10.42.1.1" ;;\n'
        '    wlan0) echo "%s proto kernel scope link src 10.42.0.1" ;;\n'
        "  esac\n"
        "fi\n" % (usb_prefix, ap_prefix),
    )
    return sysfs, bin_dir, calls


def _run(tmp_path, sysfs, bin_dir, **extra):
    env = dict(os.environ)
    env.update(
        {
            "PATH": str(bin_dir) + os.pathsep + env["PATH"],
            "SYSFS_NET": str(sysfs),
            "FW_CONF": str(tmp_path / "firewall.conf"),
            "LOCK_FILE": str(tmp_path / "lock"),
        }
    )
    env.update(extra)
    return subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True)


def test_no_lan_addresses_are_baked_into_the_shipped_script():
    text = SCRIPT.read_text()
    for literal in ('"10.42.1.0/24"', '"10.42.0.0/24"', "10.0.0.117", "192.168.2.0/24"):
        assert literal not in text


def test_subnets_are_derived_from_usb_and_ap_interfaces(tmp_path):
    sysfs, bin_dir, calls = _machine(tmp_path)
    result = _run(tmp_path, sysfs, bin_dir)
    assert result.returncode == 0, result.stderr
    text = calls.read_text()
    assert "10.42.1.0/24" in text and "10.42.0.0/24" in text
    assert "eth0" not in text


def test_admin_ui_port_47990_is_not_opened(tmp_path):
    sysfs, bin_dir, calls = _machine(tmp_path)
    assert _run(tmp_path, sysfs, bin_dir).returncode == 0
    text = calls.read_text()
    assert "47990" not in text
    assert "47984:48010" not in text
    for port in ("47984", "47989", "48010"):
        assert "any port %s proto tcp" % port in text
    assert "any port 47998:48000 proto udp" in text
    assert "any port 48002 proto udp" in text


def test_config_file_can_supply_client_nets(tmp_path):
    sysfs, bin_dir, calls = _machine(tmp_path)
    (tmp_path / "firewall.conf").write_text('CLIENT_NETS="192.0.2.0/24"\n')
    result = _run(tmp_path, sysfs, bin_dir)
    assert result.returncode == 0, result.stderr
    text = calls.read_text()
    assert "192.0.2.0/24" in text
    assert "10.42.1.0/24" not in text


def test_no_interfaces_means_only_link_local_rules(tmp_path):
    sysfs, bin_dir, calls = _machine(tmp_path, usb_prefix="", ap_prefix="")
    result = _run(tmp_path, sysfs, bin_dir)
    assert result.returncode == 0, result.stderr
    text = calls.read_text()
    assert "fe80::/10" in text
    assert "10.42" not in text
