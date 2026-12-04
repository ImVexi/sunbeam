"""Portability tests for interface classification, NetworkManager parsing and ufw.

These cover the awkward names a real laptop produces: USB WWAN-style names, predictable
names for USB Ethernet gadgets, Docker bridges, VPN tunnels, and ufw port ranges.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core import netcaps, net, uplinks

FIXTURES = Path(__file__).parent / "fixtures" / "portability"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text()


def classify(name: str):
    return uplinks.UplinkSelector()._classify_interface(name).type


def test_enx_mac_name_without_sysfs_is_an_ethernet_uplink():
    # Name alone never proves a phone tether; only Apple's vendor id does.
    assert classify("enx0a1b2c3d4e5f") == uplinks.InterfaceType.INTERNET_UPLINK_ETHERNET


def _identity(monkeypatch, driver, vendor):
    monkeypatch.setattr(uplinks, "_usb_identity", lambda name: (driver, vendor))


def test_non_apple_cdc_ncm_is_an_uplink(monkeypatch):
    _identity(monkeypatch, "cdc_ncm", "2c7c")  # LTE/5G modem
    assert classify("enx0a1b2c3d4e5f") == uplinks.InterfaceType.INTERNET_UPLINK_ETHERNET


def test_android_rndis_tether_is_an_uplink(monkeypatch):
    _identity(monkeypatch, "rndis_host", "18d1")
    assert classify("enp0s20f0u2") == uplinks.InterfaceType.INTERNET_UPLINK_ETHERNET


def test_apple_cdc_ncm_is_a_client_link(monkeypatch):
    _identity(monkeypatch, "cdc_ncm", "05ac")
    assert classify("enx0a1b2c3d4e5f") == uplinks.InterfaceType.CLIENT_LINK_USB


def test_enx_with_a_real_nic_driver_stays_an_uplink(monkeypatch):
    # The same udev name is a USB Ethernet dongle when a NIC driver binds it;
    # only the driver tells a dongle with internet from a phone tether.
    monkeypatch.setattr(uplinks, "_usb_identity", lambda name: ("r8152", "0bda"))
    assert classify("enx0a1b2c3d4e5f") == uplinks.InterfaceType.INTERNET_UPLINK_ETHERNET


def test_predictable_wifi_name_is_an_uplink():
    assert classify("wlp0s20f3") == uplinks.InterfaceType.INTERNET_UPLINK_WIFI


def test_docker_bridge_and_veth_are_ignored():
    assert classify("docker0") == uplinks.InterfaceType.IGNORED
    assert classify("br-1a2b3c4d5e6f") == uplinks.InterfaceType.IGNORED
    assert classify("veth9c1d2e3f") == uplinks.InterfaceType.IGNORED


def test_wlx_mac_wifi_name_is_wifi():
    assert classify("wlx001122334455") == uplinks.InterfaceType.INTERNET_UPLINK_WIFI


def test_authors_ipad_interface_is_a_client_link(monkeypatch):
    _identity(monkeypatch, "cdc_ncm", "05ac")
    assert classify("enp0s20f0u3c5i2") == uplinks.InterfaceType.CLIENT_LINK_USB


def test_authors_ipad_name_without_sysfs_keeps_original_ethernet_class():
    assert classify("enp0s20f0u3c5i2") == uplinks.InterfaceType.INTERNET_UPLINK_ETHERNET


def test_usb_port_path_with_a_nic_driver_stays_an_uplink(monkeypatch):
    monkeypatch.setattr(uplinks, "_usb_identity", lambda name: ("ax88179_178a", "0b95"))
    assert classify("enp0s20f0u3c5i2") == uplinks.InterfaceType.INTERNET_UPLINK_ETHERNET


def test_nmcli_device_rows_parse_with_tether():
    rows = netcaps.parse_nm_devices(fixture("nmcli_devices.txt"))
    assert len(rows) == 4
    by_name = {row["interface"]: row for row in rows}
    assert by_name["wlp0s20f3"]["kind"] == "wifi"
    assert by_name["enx0a1b2c3d4e5f"]["kind"] == "ethernet"
    assert by_name["enx0a1b2c3d4e5f"]["connection"] == "iPad USB"


def test_ufw_single_port_rules_parse():
    rules = net.parse_ufw_status(fixture("ufw_status_active.txt"))
    ports = {(rule.port, rule.protocol) for rule in rules}
    assert (47984, "tcp") in ports
    assert (48010, "tcp") in ports


def test_ufw_port_range_rule_parses():
    rules = net.parse_ufw_status(fixture("ufw_status_active.txt"))
    assert any(rule.protocol == "udp" for rule in rules)
    assert any((rule.port, rule.port_end, rule.protocol) == (47998, 48000, "udp")
               for rule in rules)
