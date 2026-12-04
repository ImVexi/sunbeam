"""Fixture tests for `sunbeam doctor`.

Each test stands in for one machine: a fake runner returns captured command output,
a temporary directory supplies the sysfs tree, and the report is checked as a user
would read it.  No test touches the host's hardware.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core import doctor

FIXTURES = Path(__file__).parent / "fixtures" / "portability"

BASE_TOOLS = tuple(doctor.CORE_TOOLS) + tuple(doctor.FEATURE_TOOLS)
EXTRA_TOOLS = ("plasmashell", "systemctl", "lspci", "vainfo")


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text()


def get_check(report: dict, check_id: str) -> dict:
    for check in report["checks"]:
        if check["id"] == check_id:
            return check
    raise AssertionError(f"no check {check_id!r} in {[c['id'] for c in report['checks']]}")


def status(report: dict, check_id: str) -> str:
    return get_check(report, check_id)["status"]


class FakeRunner:
    """Command output keyed by the argv joined with spaces."""

    def __init__(self, responses: dict | None = None):
        self.responses = dict(responses or {})
        self.calls: list[tuple[list[str], int]] = []

    def __call__(self, argv, timeout=5):
        argv = [str(part) for part in argv]
        self.calls.append((argv, timeout))
        key = " ".join(argv)
        value = self.responses.get(key)
        if value is None:
            return 127, "", f"{argv[0]}: not found"
        if isinstance(value, tuple):
            return value
        return 0, value, ""


def default_which(extra=(), absent=()):
    installed = set(BASE_TOOLS) | set(EXTRA_TOOLS) | set(extra)
    installed -= set(absent)

    def which(name):
        return f"/usr/bin/{name}" if name in installed else None

    return which


def make_sysroot(
    root: Path,
    *,
    gpus=("i915",),
    connectors=(("eDP-1", "connected", "enabled"),),
    drivers=None,
    wireless=("wlp0s20f3",),
    usb=True,
):
    drivers = drivers or {}
    drm = root / "class" / "drm"
    drm.mkdir(parents=True, exist_ok=True)
    for index, driver in enumerate(gpus):
        card = drm / f"card{index}"
        (card / "device").mkdir(parents=True, exist_ok=True)
        target = root / "drivers" / driver
        target.mkdir(parents=True, exist_ok=True)
        (card / "device" / "driver").symlink_to(target)
    for name, state, enabled in connectors:
        connector = drm / f"card0-{name}"
        connector.mkdir(parents=True, exist_ok=True)
        (connector / "status").write_text(state + "\n")
        (connector / "enabled").write_text(enabled + "\n")

    net = root / "class" / "net"
    net.mkdir(parents=True, exist_ok=True)
    for interface in set(wireless) | set(drivers):
        (net / interface).mkdir(parents=True, exist_ok=True)
    for interface in wireless:
        (net / interface / "wireless").mkdir(exist_ok=True)
    for interface, driver in drivers.items():
        device = net / interface / "device"
        device.mkdir(parents=True, exist_ok=True)
        target = root / "drivers" / driver
        target.mkdir(parents=True, exist_ok=True)
        (device / "driver").symlink_to(target)

    usb_root = root / "bus" / "usb" / "devices" / "1-1"
    usb_root.mkdir(parents=True, exist_ok=True)
    if usb:
        (usb_root / "idVendor").write_text("05ac\n")
        (usb_root / "idProduct").write_text("12ab\n")
        (usb_root / "product").write_text("iPad Pro\n")
        (usb_root / "manufacturer").write_text("Apple Inc.\n")
        (usb_root / "serial").write_text("C02XK2ABCDEF\n")
    else:
        (usb_root / "idVendor").write_text("1d6b\n")
        (usb_root / "product").write_text("xHCI Host Controller\n")
    return root


def base_responses(**overrides):
    responses = {
        "plasmashell --version": fixture("plasmashell_6.txt"),
        "iw dev": "phy#0\n\tInterface wlp0s20f3\n\t\ttype managed\n",
        "iw phy phy0 info": fixture("iw_phy_iwlwifi_ax210.txt"),
        "iw reg get": fixture("iw_reg_US.txt"),
        "ip -j addr show": fixture("ip_addr_usb_tether.json"),
        "nmcli -t -f RUNNING general": "running\n",
        "kscreen-doctor -o": fixture("kscreen_edp1.txt"),
        "sunshine --version": fixture("sunshine_version.txt"),
        "systemctl --user is-active sunshine": "active\n",
        "vainfo": fixture("vainfo_intel.txt"),
        "ufw status": fixture("ufw_status_active.txt"),
        "lspci -nn": fixture("lspci_intel.txt"),
    }
    responses.update(overrides)
    return responses


def base_env(**overrides):
    env = {
        "HOME": "/home/vex",
        "USER": "vex",
        "HOSTNAME": "vex-laptop",
        "XDG_SESSION_TYPE": "wayland",
        "XDG_CURRENT_DESKTOP": "KDE",
        "LANG": "en_US.UTF-8",
    }
    env.update(overrides)
    return env


def run_machine(
    tmp_path,
    monkeypatch,
    *,
    responses=None,
    files=None,
    env=None,
    which=None,
    gpus=("i915",),
    connectors=(("eDP-1", "connected", "enabled"),),
    drivers=None,
    wireless=("wlp0s20f3",),
    usb=True,
    helper=True,
    os_release="os_release_arch",
):
    sysroot = make_sysroot(
        tmp_path / "sysroot",
        gpus=gpus,
        connectors=connectors,
        drivers=drivers,
        wireless=wireless,
        usb=usb,
    )
    monkeypatch.setattr(doctor, "HELPER_PATH", str(tmp_path / "display-priv"))
    monkeypatch.setattr(doctor, "SUDOERS_PATH", str(tmp_path / "sudoers.d-sunbeam"))
    if helper:
        (tmp_path / "display-priv").write_text("#!/bin/sh\n")
        (tmp_path / "display-priv").chmod(0o755)
        (tmp_path / "sudoers.d-sunbeam").write_text("vex ALL=(root) NOPASSWD: x\n")

    file_map = {doctor.OS_RELEASE_PATH: fixture(os_release)}
    file_map.update(files or {})

    def read_text(path):
        if path in file_map:
            return file_map[path]
        try:
            return Path(path).read_text()
        except OSError:
            return ""

    runner = FakeRunner(base_responses() if responses is None else responses)
    report = doctor.run_doctor(
        runner,
        read_text=read_text,
        which=which or default_which(),
        sys_root=str(sysroot),
        env=env or base_env(),
    )
    return report, runner


# ---------------------------------------------------------------------------
# Report shape and CLI
# ---------------------------------------------------------------------------


def test_report_has_every_check_and_valid_status(tmp_path, monkeypatch):
    report, _runner = run_machine(tmp_path, monkeypatch)
    ids = [check["id"] for check in report["checks"]]
    assert ids == [
        "distro", "python", "session", "desktop", "tools", "networkmanager",
        "wifi", "interfaces", "ipad-usb", "gpu", "displays", "sunshine",
        "sudoers", "firewall",
    ]
    for check in report["checks"]:
        assert check["status"] in doctor.STATUSES
        assert isinstance(check["hint"], str)
        assert isinstance(check["data"], dict)
        if check["status"] != "ok":
            assert check["hint"], f"{check['id']} needs an actionable hint"
    assert report["schema"] == 1
    assert report["summary"]["total"] == len(ids)
    json.dumps(report)  # must be JSON-serialisable


def test_healthy_laptop_is_all_ok(tmp_path, monkeypatch):
    report, _runner = run_machine(tmp_path, monkeypatch)
    bad = {check["id"]: (check["status"], check["detail"], check["hint"])
           for check in report["checks"] if check["status"] != "ok"}
    assert bad == {}
    assert report["summary"]["status"] == "ok"


def test_format_report_contains_every_line(tmp_path, monkeypatch):
    report, _runner = run_machine(tmp_path, monkeypatch)
    text = doctor.format_report(report)
    assert "Sunbeam doctor" in text
    for check in report["checks"]:
        assert check["id"] in text
        assert check["status"] in text
    assert "Summary: 14 ok, 0 warn, 0 fail, 0 unknown" in text


def test_main_json_exit_zero_on_warn(monkeypatch, capsys):
    report = {
        "schema": 1,
        "checks": [{"id": "distro", "title": "Distribution", "status": "warn",
                    "detail": "x", "hint": "y", "data": {}}],
        "summary": {"status": "warn", "ok": 0, "warn": 1, "fail": 0, "unknown": 0, "total": 1},
        "redactions": 0,
    }
    monkeypatch.setattr(doctor, "run_doctor", lambda: report)
    assert doctor.main(["--json"]) == 0
    assert json.loads(capsys.readouterr().out)["summary"]["status"] == "warn"


def test_main_exit_one_only_on_fail(monkeypatch, capsys):
    report = {
        "schema": 1,
        "checks": [{"id": "sunshine", "title": "Sunshine", "status": "fail",
                    "detail": "missing", "hint": "install", "data": {}}],
        "summary": {"status": "fail", "ok": 0, "warn": 0, "fail": 1, "unknown": 0, "total": 1},
        "redactions": 0,
    }
    monkeypatch.setattr(doctor, "run_doctor", lambda: report)
    assert doctor.main([]) == 1


# ---------------------------------------------------------------------------
# Host: distro, Python, session, desktop, tools, NetworkManager
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("os_release,family", [
    ("os_release_arch", "arch"),
    ("os_release_fedora", "fedora"),
    ("os_release_debian", "debian"),
    ("os_release_ubuntu", "debian"),
])
def test_distro_families(tmp_path, monkeypatch, os_release, family):
    report, _ = run_machine(tmp_path, monkeypatch, os_release=os_release)
    check = get_check(report, "distro")
    assert check["status"] == "ok"
    assert check["data"]["family"] == family


def test_missing_os_release_is_unknown(tmp_path, monkeypatch):
    report, _ = run_machine(tmp_path, monkeypatch, files={doctor.OS_RELEASE_PATH: ""})
    assert status(report, "distro") == "unknown"


def test_python_too_old_fails(tmp_path, monkeypatch):
    import types
    monkeypatch.setattr(
        doctor, "sys",
        types.SimpleNamespace(version_info=types.SimpleNamespace(major=3, minor=9, micro=4)),
    )
    report, _ = run_machine(tmp_path, monkeypatch)
    assert status(report, "python") == "fail"
    assert "3.10" in get_check(report, "python")["hint"]


def test_python_current_ok(tmp_path, monkeypatch):
    report, _ = run_machine(tmp_path, monkeypatch)
    assert status(report, "python") == "ok"


def test_x11_session_warns(tmp_path, monkeypatch):
    report, _ = run_machine(tmp_path, monkeypatch, env=base_env(XDG_SESSION_TYPE="x11"))
    assert status(report, "session") == "warn"
    assert "Wayland" in get_check(report, "session")["hint"]


def test_unknown_session_warns_unknown(tmp_path, monkeypatch):
    report, _ = run_machine(tmp_path, monkeypatch, env=base_env(XDG_SESSION_TYPE=""))
    assert status(report, "session") == "unknown"


def test_wayland_inferred_from_wayland_display(tmp_path, monkeypatch):
    env = base_env(XDG_SESSION_TYPE="")
    env["WAYLAND_DISPLAY"] = "wayland-0"
    report, _ = run_machine(tmp_path, monkeypatch, env=env)
    assert status(report, "session") == "ok"


def test_plasma_6_ok_and_plasma_5_warns(tmp_path, monkeypatch):
    report, _ = run_machine(tmp_path, monkeypatch)
    assert status(report, "desktop") == "ok"
    report5, _ = run_machine(
        tmp_path / "p5", monkeypatch,
        responses=base_responses(**{"plasmashell --version": fixture("plasmashell_5.txt")}),
        env=base_env(XDG_CURRENT_DESKTOP="KDE"),
    )
    assert status(report5, "desktop") == "warn"


def test_missing_plasmashell_warns(tmp_path, monkeypatch):
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**{"plasmashell --version": ("127", "", "not found")}),
    )
    assert status(report, "desktop") == "warn"


def test_missing_core_tool_fails(tmp_path, monkeypatch):
    report, _ = run_machine(tmp_path, monkeypatch, which=default_which(absent=("sunshine",)))
    check = get_check(report, "tools")
    assert check["status"] == "fail"
    assert "sunshine" in check["data"]["missing_core"]


def test_missing_optional_tool_warns(tmp_path, monkeypatch):
    report, _ = run_machine(tmp_path, monkeypatch, which=default_which(absent=("hostapd",)))
    check = get_check(report, "tools")
    assert check["status"] == "warn"
    assert check["data"]["missing_optional"] == ["hostapd"]


def test_tool_hint_uses_distro_package_manager(tmp_path, monkeypatch):
    report, _ = run_machine(
        tmp_path, monkeypatch, which=default_which(absent=("sunshine",)),
        os_release="os_release_fedora",
    )
    assert "dnf" in get_check(report, "tools")["hint"]


def test_networkmanager_not_running_fails(tmp_path, monkeypatch):
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**{"nmcli -t -f RUNNING general": "asleep\n"}),
    )
    assert status(report, "networkmanager") == "fail"


def test_networkmanager_missing_is_unknown(tmp_path, monkeypatch):
    report, _ = run_machine(tmp_path, monkeypatch, which=default_which(absent=("nmcli",)))
    assert status(report, "networkmanager") == "unknown"


# ---------------------------------------------------------------------------
# Wi-Fi cards and regulatory domains
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("phy_fixture,driver", [
    ("iw_phy_iwlwifi_ax210.txt", "iwlwifi"),
    ("iw_phy_mt7921e.txt", "mt7921e"),
    ("iw_phy_rtw89.txt", "rtw89"),
    ("iw_phy_ath11k.txt", "ath11k"),
])
def test_wifi_vendors(tmp_path, monkeypatch, phy_fixture, driver):
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**{"iw phy phy0 info": fixture(phy_fixture)}),
        drivers={"wlp0s20f3": driver},
    )
    check = get_check(report, "wifi")
    card = check["data"]["cards"][0]
    assert check["status"] == "ok"
    assert card["driver"] == driver
    assert card["ap_mode"] is True
    assert "2.4 GHz" in card["bands"] and "5 GHz" in card["bands"]


def test_card_without_ap_mode_warns(tmp_path, monkeypatch):
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**{"iw phy phy0 info": fixture("iw_phy_managed_only.txt")}),
        drivers={"wlp0s20f3": "rtw88"},
    )
    check = get_check(report, "wifi")
    assert check["status"] == "warn"
    assert check["data"]["cards"][0]["ap_mode"] is False
    assert "AP mode" in check["hint"]


def test_six_ghz_band_detected(tmp_path, monkeypatch):
    report, _ = run_machine(tmp_path, monkeypatch)
    card = get_check(report, "wifi")["data"]["cards"][0]
    assert card["six_ghz"] is True
    assert "6 GHz" in card["bands"]
    assert 320 in card["widths"]


def test_dfs_channels_reported(tmp_path, monkeypatch):
    report, _ = run_machine(tmp_path, monkeypatch)
    card = get_check(report, "wifi")["data"]["cards"][0]
    assert card["dfs_channels"]["5 GHz"] > 0
    assert "DFS" in get_check(report, "wifi")["detail"]


@pytest.mark.parametrize("reg,country,expected", [
    ("iw_reg_US.txt", "US", "ok"),
    ("iw_reg_DE.txt", "DE", "ok"),
    ("iw_reg_JP.txt", "JP", "ok"),
    ("iw_reg_00.txt", "00", "warn"),
])
def test_regulatory_domains(tmp_path, monkeypatch, reg, country, expected):
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**{"iw reg get": fixture(reg)}),
    )
    check = get_check(report, "wifi")
    assert check["data"]["reg_domain"] == country
    assert check["status"] == expected


def test_no_wifi_card_is_unknown(tmp_path, monkeypatch):
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**{"iw dev": ""}), wireless=(), drivers={},
    )
    check = get_check(report, "wifi")
    assert check["status"] == "unknown"
    assert check["data"]["cards"] == []


def test_two_wifi_cards_reported_separately(tmp_path, monkeypatch):
    dev = (
        "phy#0\n\tInterface wlp0s20f3\n\t\ttype managed\n"
        "phy#1\n\tInterface wlp3s0\n\t\ttype managed\n"
    )
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**{
            "iw dev": dev,
            "iw phy phy1 info": fixture("iw_phy_rtw89.txt"),
            "ip -j addr show": fixture("ip_addr_two_cards.json"),
        }),
        drivers={"wlp0s20f3": "iwlwifi", "wlp3s0": "rtw89"},
        wireless=("wlp0s20f3", "wlp3s0"),
    )
    cards = get_check(report, "wifi")["data"]["cards"]
    assert len(cards) == 2
    assert {card["driver"] for card in cards} == {"iwlwifi", "rtw89"}


def test_iw_missing_marks_wifi_unknown(tmp_path, monkeypatch):
    report, _ = run_machine(tmp_path, monkeypatch, which=default_which(absent=("iw",)))
    assert status(report, "wifi") == "unknown"


# ---------------------------------------------------------------------------
# Network interfaces
# ---------------------------------------------------------------------------


def _ip_json(entries):
    return json.dumps(entries)


def test_odd_interface_names_are_classified(tmp_path, monkeypatch):
    entries = [
        {"ifindex": 1, "ifname": "lo", "flags": ["LOOPBACK", "UP"], "link_type": "loopback",
         "addr_info": [{"family": "inet", "local": "127.0.0.1", "prefixlen": 8}]},
        {"ifindex": 3, "ifname": "wlp0s20f3", "flags": ["UP"], "link_type": "ether",
         "addr_info": [{"family": "inet", "local": "192.168.1.21", "prefixlen": 24}]},
        {"ifindex": 4, "ifname": "wlx001122334455", "flags": ["UP"], "link_type": "ether",
         "addr_info": []},
        {"ifindex": 5, "ifname": "enx0a1b2c3d4e5f", "flags": ["UP"], "link_type": "ether",
         "addr_info": [{"family": "inet", "local": "10.42.1.1", "prefixlen": 24}]},
    ]
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**{"ip -j addr show": _ip_json(entries)}),
        drivers={"wlx001122334455": "rtw89", "enx0a1b2c3d4e5f": "cdc_ncm"},
        wireless=("wlp0s20f3", "wlx001122334455"),
    )
    kinds = {item["name"]: item["type"] for item in get_check(report, "interfaces")["data"]["interfaces"]}
    assert kinds["wlp0s20f3"] == "wifi"
    assert kinds["wlx<mac>"] == "wifi"
    assert kinds["enx<mac>"] == "usb"


def test_ethernet_only(tmp_path, monkeypatch):
    entries = [
        {"ifindex": 1, "ifname": "lo", "flags": ["LOOPBACK"], "link_type": "loopback",
         "addr_info": [{"family": "inet", "local": "127.0.0.1", "prefixlen": 8}]},
        {"ifindex": 2, "ifname": "enp5s0", "flags": ["UP"], "link_type": "ether",
         "addr_info": [{"family": "inet", "local": "192.168.1.20", "prefixlen": 24}]},
    ]
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**{"ip -j addr show": _ip_json(entries)}),
        wireless=(), drivers={},
    )
    check = get_check(report, "interfaces")
    kinds = {item["name"]: item["type"] for item in check["data"]["interfaces"]}
    assert kinds["enp5s0"] == "ethernet"
    assert check["data"]["client_links"] == []
    assert check["status"] == "ok"


def test_usb_tethering_is_client_link(tmp_path, monkeypatch):
    report, _ = run_machine(tmp_path, monkeypatch)
    check = get_check(report, "interfaces")
    usb = next(item for item in check["data"]["interfaces"] if item["name"].startswith("enx"))
    assert usb["type"] == "usb"
    assert usb["ipv4"] == ["10.42.1.1/24"]
    assert "enx<mac>" in check["data"]["client_links"]
    assert check["status"] == "ok"


def test_vpn_interfaces_are_vpn(tmp_path, monkeypatch):
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**{"ip -j addr show": fixture("ip_addr_vpn.json")}),
        wireless=(), drivers={},
    )
    kinds = {item["name"]: item["type"] for item in get_check(report, "interfaces")["data"]["interfaces"]}
    assert kinds["wg0"] == "vpn"
    assert kinds["tun0"] == "vpn"


def test_docker_and_bridges_are_not_conflicts(tmp_path, monkeypatch):
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**{"ip -j addr show": fixture("ip_addr_docker.json")}),
        wireless=(), drivers={},
    )
    check = get_check(report, "interfaces")
    kinds = {item["name"]: item["type"] for item in check["data"]["interfaces"]}
    assert kinds["docker0"] == "docker"
    assert kinds["br-1a2b3c4d5e6f"] == "bridge"
    assert kinds["veth9c1d2e3f"] == "docker"
    assert check["status"] == "ok"


def test_ipv6_only_client_link_warns(tmp_path, monkeypatch):
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**{"ip -j addr show": fixture("ip_addr_ipv6_only.json")}),
        drivers={"enx0a1b2c3d4e5f": "cdc_ncm"}, wireless=(),
    )
    check = get_check(report, "interfaces")
    assert check["status"] == "warn"
    assert check["data"]["ipv6_only"] == ["enx<mac>"]


def test_subnet_conflict_with_client_range_warns(tmp_path, monkeypatch):
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**{"ip -j addr show": fixture("ip_addr_subnet_conflict.json")}),
        drivers={"wlp0s20f3": "iwlwifi"},
    )
    check = get_check(report, "interfaces")
    assert check["status"] == "warn"
    assert any("10.42.0.0/24" in item for item in check["data"]["conflicts"])


def test_hotspot_address_is_not_a_conflict(tmp_path, monkeypatch):
    entries = [
        {"ifindex": 1, "ifname": "lo", "flags": ["LOOPBACK"], "link_type": "loopback", "addr_info": []},
        {"ifindex": 2, "ifname": "wlan0", "flags": ["UP"], "link_type": "ether",
         "addr_info": [{"family": "inet", "local": "10.42.0.1", "prefixlen": 24}]},
    ]
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**{"ip -j addr show": _ip_json(entries)}),
        drivers={"wlan0": "iwlwifi"}, wireless=("wlan0",),
    )
    assert get_check(report, "interfaces")["data"]["conflicts"] == []


def test_ip_command_failure_is_unknown(tmp_path, monkeypatch):
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**{"ip -j addr show": ("1", "", "ip: invalid option")}),
    )
    assert status(report, "interfaces") == "unknown"


# ---------------------------------------------------------------------------
# iPad USB, GPU, displays, Sunshine, helper, firewall
# ---------------------------------------------------------------------------


def test_ipad_usb_presence(tmp_path, monkeypatch):
    report, _ = run_machine(tmp_path, monkeypatch)
    check = get_check(report, "ipad-usb")
    assert check["status"] == "ok"
    assert check["data"]["devices"][0]["id_product"] == "12ab"
    assert check["data"]["devices"][0]["serial"] == "<serial>"


def test_ipad_absent_is_unknown_not_failure(tmp_path, monkeypatch):
    report, _ = run_machine(tmp_path, monkeypatch, usb=False)
    assert status(report, "ipad-usb") == "unknown"


@pytest.mark.parametrize("gpus,responses,which_extra,expected_encoder", [
    (("i915",), {}, (), "vaapi"),
    (("amdgpu",), {}, (), "vaapi"),
    (("nvidia",), {"nvidia-smi --query-gpu=name --format=csv,noheader": "NVIDIA GeForce RTX 4070\n"},
     ("nvidia-smi",), "nvenc"),
    (("i915", "nvidia"),
     {"nvidia-smi --query-gpu=name --format=csv,noheader": "NVIDIA GeForce RTX 3050\n"},
     ("nvidia-smi",), "nvenc"),
])
def test_gpu_variants(tmp_path, monkeypatch, gpus, responses, which_extra, expected_encoder):
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**responses),
        gpus=gpus,
        which=default_which(extra=which_extra),
    )
    check = get_check(report, "gpu")
    assert check["status"] == "ok"
    assert check["data"]["encoder"] == expected_encoder
    assert len(check["data"]["cards"]) == len(gpus)


def test_no_gpu_is_unknown(tmp_path, monkeypatch):
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**{"lspci -nn": ""}),
        gpus=(),
        which=default_which(absent=("vainfo",)),
    )
    assert status(report, "gpu") == "unknown"


def test_gpu_without_vainfo_warns(tmp_path, monkeypatch):
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**{"vainfo": ""}),
        which=default_which(absent=("vainfo",)),
    )
    check = get_check(report, "gpu")
    assert check["status"] == "warn"
    assert "vainfo" in check["hint"]


def test_decode_only_vainfo_is_not_an_encoder(tmp_path, monkeypatch):
    decode_only = "\n".join([
        "vainfo: Driver version: Intel iHD driver for Intel(R) Gen Graphics - 24.3.4",
        "      VAProfileH264High               :\tVAEntrypointVLD",
        "      VAProfileHEVCMain               :\tVAEntrypointVLD",
    ])
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**{"vainfo": decode_only}),
    )
    check = get_check(report, "gpu")
    assert check["status"] == "warn"
    assert check["data"]["encoder"] == "none"


@pytest.mark.parametrize("panel,kscreen_file", [
    ("eDP-1", "kscreen_edp1.txt"),
    ("eDP-2", "kscreen_edp2.txt"),
    ("LVDS-1", "kscreen_lvds1.txt"),
    ("DSI-1", "kscreen_dsi1.txt"),
])
def test_internal_panel_connector_names(tmp_path, monkeypatch, panel, kscreen_file):
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**{"kscreen-doctor -o": fixture(kscreen_file)}),
        connectors=((panel, "connected", "enabled"),),
    )
    check = get_check(report, "displays")
    assert check["status"] == "ok"
    assert check["data"]["internal_panel"] is True


def test_desktop_without_internal_panel_warns(tmp_path, monkeypatch):
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**{"kscreen-doctor -o": fixture("kscreen_desktop_dp_hdmi.txt")}),
        connectors=(("DP-1", "connected", "enabled"), ("HDMI-A-1", "connected", "enabled")),
    )
    check = get_check(report, "displays")
    assert check["status"] == "warn"
    assert check["data"]["internal_panel"] is False
    assert "solo mode" in check["hint"]


def test_multiple_monitors_all_listed(tmp_path, monkeypatch):
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**{"kscreen-doctor -o": fixture("kscreen_multi_monitor.txt")}),
        connectors=(("eDP-1", "connected", "enabled"), ("DP-1", "connected", "enabled"),
                    ("HDMI-A-1", "connected", "disabled")),
    )
    check = get_check(report, "displays")
    assert len(check["data"]["outputs"]) == 3
    assert check["status"] == "ok"


def test_displays_fall_back_to_sysfs_when_kscreen_missing(tmp_path, monkeypatch):
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**{"kscreen-doctor -o": ("127", "", "not found")}),
        connectors=(("eDP-1", "connected", "enabled"), ("DP-1", "disconnected", "disabled")),
    )
    check = get_check(report, "displays")
    assert check["status"] == "ok"
    assert {item["source"] for item in check["data"]["outputs"]} == {"sysfs"}


def test_sunshine_missing_fails(tmp_path, monkeypatch):
    report, _ = run_machine(tmp_path, monkeypatch, which=default_which(absent=("sunshine",)))
    assert status(report, "sunshine") == "fail"


def test_sunshine_inactive_warns(tmp_path, monkeypatch):
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**{"systemctl --user is-active sunshine": "inactive\n"}),
    )
    check = get_check(report, "sunshine")
    assert check["status"] == "warn"
    assert check["data"]["version"] == "0.23.1"


def test_privileged_helper_missing_warns(tmp_path, monkeypatch):
    report, _ = run_machine(tmp_path, monkeypatch, helper=False)
    check = get_check(report, "sudoers")
    assert check["status"] == "warn"
    assert "install.sh" in check["hint"]


def test_firewall_ufw_active_with_ports_ok(tmp_path, monkeypatch):
    report, _ = run_machine(tmp_path, monkeypatch)
    assert status(report, "firewall") == "ok"


def test_firewall_ufw_inactive_warns(tmp_path, monkeypatch):
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**{"ufw status": fixture("ufw_status_inactive.txt")}),
    )
    assert status(report, "firewall") == "warn"


def test_firewall_ufw_needs_root_is_unknown(tmp_path, monkeypatch):
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**{"ufw status": ("1", "", "ERROR: You need to be root to run this script\n")}),
    )
    assert status(report, "firewall") == "unknown"


def test_firewall_firewalld_without_ufw(tmp_path, monkeypatch):
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**{
            "firewall-cmd --state": "running\n",
            "firewall-cmd --list-ports": fixture("firewall_cmd_ports.txt"),
        }),
        which=default_which(absent=("ufw",)),
    )
    check = get_check(report, "firewall")
    assert check["status"] == "ok"
    assert check["data"]["backend"] == "firewalld"


def test_firewall_firewalld_missing_ports_warns(tmp_path, monkeypatch):
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses=base_responses(**{
            "firewall-cmd --state": "running\n",
            "firewall-cmd --list-ports": "5353/udp\n",
        }),
        which=default_which(absent=("ufw",)),
    )
    check = get_check(report, "firewall")
    assert check["status"] == "warn"
    assert "47984/tcp" in check["data"]["missing"]


def test_firewall_none_installed_warns(tmp_path, monkeypatch):
    report, _ = run_machine(tmp_path, monkeypatch, which=default_which(absent=("ufw", "firewall-cmd")))
    assert status(report, "firewall") == "warn"


# ---------------------------------------------------------------------------
# Redaction, locale, robustness
# ---------------------------------------------------------------------------


def test_redactor_scrubs_identifiers_but_keeps_private_ips():
    redactor = doctor._Redactor({"HOME": "/home/jane doe", "USER": "jane", "HOSTNAME": "secret-host"})
    text = "\n".join([
        "mac aa:bb:cc:dd:ee:ff",
        "Serial Number: C02XK2ABCDEF",
        "ssid HomeNet",
        "token=abc123",
        "public 203.0.113.9",
        "public6 2001:4860:4860::8888",
        "host secret-host",
        "home /home/jane doe/sunbeam",
        "user jane",
        "private 10.42.0.1",
        "linklocal fe80::1",
    ])
    out = redactor.text(text)
    assert "aa:bb:cc:dd:ee:ff" not in out and "<mac>" in out
    assert "C02XK2ABCDEF" not in out and "<serial>" in out
    assert "HomeNet" not in out and "<ssid>" in out
    assert "abc123" not in out and "<redacted>" in out
    assert "203.0.113.9" not in out and "<public-ip>" in out
    assert "2001:4860:4860::8888" not in out and "<public-ipv6>" in out
    assert "secret-host" not in out and "<host>" in out
    assert "/home/jane doe" not in out and "~/sunbeam" in out
    assert "jane" not in out.replace("<user>", "")
    assert "10.42.0.1" in out
    assert "fe80::1" in out


def test_report_redacts_usb_serial_and_home(tmp_path, monkeypatch):
    report, _ = run_machine(tmp_path, monkeypatch, env=base_env(HOME="/home/jane doe"))
    payload = json.dumps(report)
    assert "C02XK2ABCDEF" not in payload
    assert "/home/jane doe" not in payload
    device = get_check(report, "ipad-usb")["data"]["devices"][0]
    assert device["serial"] == "<serial>"


def test_subprocesses_get_c_locale_and_bounded_timeout(monkeypatch):
    captured = {}

    class Done:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_run(argv, **kwargs):
        captured["argv"] = argv
        captured.update(kwargs)
        return Done()

    monkeypatch.setattr(doctor.subprocess, "run", fake_run)
    monkeypatch.setenv("LANG", "de_DE.UTF-8")
    monkeypatch.setenv("LC_ALL", "de_DE.UTF-8")
    code, out, err = doctor._default_runner(["plasmashell", "--version"], 30)
    assert (code, out, err) == (0, "", "")
    assert captured["env"]["LC_ALL"] == "C"
    assert captured["env"]["LANG"] == "C"
    assert captured["timeout"] <= 5


def test_every_probe_uses_timeout_at_most_five(tmp_path, monkeypatch):
    _report, runner = run_machine(tmp_path, monkeypatch)
    assert runner.calls
    assert all(0 < timeout <= 5 for _argv, timeout in runner.calls)


def test_one_broken_probe_does_not_destroy_report(tmp_path, monkeypatch):
    def boom(_probe):
        raise RuntimeError("synthetic failure")

    patched = tuple(
        (check_id, title, boom if check_id == "wifi" else fn)
        for check_id, title, fn in doctor.CHECKS
    )
    monkeypatch.setattr(doctor, "CHECKS", patched)
    report, _ = run_machine(tmp_path, monkeypatch)
    check = get_check(report, "wifi")
    assert check["status"] == "unknown"
    assert "synthetic failure" in check["detail"]
    assert len(report["checks"]) == len(patched)
    assert status(report, "distro") == "ok"


def test_missing_runner_binary_is_not_an_exception(tmp_path, monkeypatch):
    report, _ = run_machine(
        tmp_path, monkeypatch,
        responses={},  # every command exits 127
        wireless=(), drivers={}, gpus=(), usb=False,
    )
    assert len(report["checks"]) == len(doctor.CHECKS)
    assert report["summary"]["status"] in ("warn", "fail")


def _redact(text, env=None):
    from app.core import doctor
    return doctor._Redactor(env or {"HOME": "/home/zed", "USER": "zed1", "HOSTNAME": "box"}).text(text)


def test_redacts_hyphenated_mac():
    assert "aa-bb-cc-dd-ee-ff" not in _redact("link aa-bb-cc-dd-ee-ff up")


def test_redacts_mac_embedded_in_interface_names():
    out = _redact("enx0a1b2c3d4e5f wlx001122334455")
    assert "0a1b2c3d4e5f" not in out and "001122334455" not in out
    assert "enx<mac>" in out and "wlx<mac>" in out


def test_redacts_ssid_equals_form():
    out = _redact("SSID=HomeNet5G\nssid: Other Net")
    assert "HomeNet5G" not in out and "Other Net" not in out


def test_short_user_and_host_literals_are_redacted():
    out = _redact("login zed1 on box", {"USER": "zed1", "HOSTNAME": "box"})
    assert "zed1" not in out and "box" not in out
    assert _redact("toolbox", {"HOSTNAME": "box"}) == "toolbox"
