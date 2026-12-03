"""Tests for the client-link collector. All system readers are injected."""

from pathlib import Path

import pytest

from app.core.telemetry.collectors import client_link


STATION_DUMP = """Station aa:bb:cc:dd:ee:ff (on wlan0)
\tsignal:  \t-42 [-49, -43] dBm
\ttx bitrate:\t573.5 MBit/s 40MHz HE-MCS 11 HE-NSS 2
\trx bitrate:\t1080.6 MBit/s 80MHz HE-MCS 10 HE-NSS 2
"""

TWO_STATIONS = STATION_DUMP + """
Station 11:22:33:44:55:66 (on wlan0)
\ttx bitrate:\t144.0 MBit/s 40MHz
\trx bitrate:\t144.0 MBit/s 40MHz
"""


def no_stations(_interface: str) -> str:
    return ""


def no_ethtool(_interface: str) -> str:
    return ""


def test_station_rates_are_parsed() -> None:
    parsed = client_link.parse_station_bitrates(STATION_DUMP)
    assert len(parsed) == 1
    assert parsed[0]["mac"] == "aa:bb:cc:dd:ee:ff"
    assert parsed[0]["rx_mbps"] == 1080.6
    assert parsed[0]["tx_mbps"] == 573.5


def test_multiple_stations_each_get_an_entry() -> None:
    assert len(client_link.parse_station_bitrates(TWO_STATIONS)) == 2


def test_gbit_rate_is_converted() -> None:
    text = "Station aa:bb:cc:dd:ee:ff\n\trx bitrate:\t1.2 GBit/s 160MHz\n"
    assert client_link.parse_station_bitrates(text)[0]["rx_mbps"] == 1200.0


def test_bytes_without_rate_are_ignored() -> None:
    text = "Station aa:bb:cc:dd:ee:ff\n\ttx bytes:\t12345\n"
    parsed = client_link.parse_station_bitrates(text)
    assert parsed[0]["rx_mbps"] is None


def test_wifi_with_no_station_reports_reason() -> None:
    links = client_link.build("wlan0", "wifi", station_output=no_stations,
                              ethtool_output=no_ethtool, measured={"rx_mbps": 1.0})
    assert len(links) == 1
    assert links[0].negotiated_rx_mbps is None
    assert links[0].reason == "No associated station"


def test_wifi_client_carries_both_rates() -> None:
    links = client_link.build("wlan0", "wifi", station_output=lambda _i: STATION_DUMP,
                              ethtool_output=no_ethtool,
                              measured={"rx_mbps": 240.0, "tx_mbps": 30.0})
    link = links[0]
    assert link.negotiated_rx_mbps == 1080.6
    assert link.measured_rx_mbps == 240.0
    assert "to client" in link.detail


def test_usb_link_reads_bus_speed(tmp_path: Path) -> None:
    dev = tmp_path / "usb0" / "device"
    dev.mkdir(parents=True)
    (dev / "speed").write_text("480\n")
    links = client_link.build("usb0", "usb", station_output=no_stations,
                              ethtool_output=no_ethtool, sysfs_root=tmp_path)
    assert links[0].negotiated_rx_mbps == 480.0
    assert "USB 2.0" in links[0].detail
    assert "480" in links[0].detail


def test_usb_link_without_speed_reports_reason(tmp_path: Path) -> None:
    (tmp_path / "usb0").mkdir()
    links = client_link.build("usb0", "usb", station_output=no_stations,
                              ethtool_output=no_ethtool, sysfs_root=tmp_path)
    assert links[0].negotiated_rx_mbps is None
    assert "could not be read" in links[0].reason


def test_ethernet_speed_is_parsed() -> None:
    links = client_link.build("eth0", "ethernet", station_output=no_stations,
                              ethtool_output=lambda _i: "Settings for eth0:\n\tSpeed: 1000Mb/s\n")
    assert links[0].negotiated_rx_mbps == 1000.0


def test_ethernet_unknown_speed_reports_reason() -> None:
    links = client_link.build("eth0", "ethernet", station_output=no_stations,
                              ethtool_output=no_ethtool)
    assert links[0].negotiated_rx_mbps is None
    assert links[0].reason


def test_unknown_link_type_is_named() -> None:
    links = client_link.build("tun0", "unknown", station_output=no_stations,
                              ethtool_output=no_ethtool)
    assert links[0].link_type == "unknown"
    assert links[0].reason == "This interface is not a recognised client link."


def test_measured_rates_pass_through_untouched() -> None:
    links = client_link.build("wlan0", "wifi", station_output=lambda _i: STATION_DUMP,
                              ethtool_output=no_ethtool,
                              measured={"rx_mbps": 11.5, "tx_mbps": 2.5})
    assert links[0].measured_tx_mbps == 2.5


def test_no_fabricated_rates_when_absent() -> None:
    links = client_link.build("wlan0", "wifi", station_output=no_stations,
                              ethtool_output=no_ethtool)
    assert links[0].negotiated_rx_mbps is None and links[0].measured_rx_mbps is None


def test_payload_reports_absence_explicitly() -> None:
    payload = client_link.as_payload([])
    assert payload["links"] == []
    assert payload["unavailable_reason"] == "No client link is present."


def test_collector_has_no_device_specific_literals() -> None:
    source = Path(client_link.__file__).read_text()
    for literal in ("iPad", "iPhone", "Samsung", "enp0s", "05ac"):
        assert literal not in source, f"collector hardcodes {literal!r}"


def test_usb_speed_is_read_from_the_device_not_the_interface(tmp_path: Path) -> None:
    """Real sysfs: /sys/class/net/<if>/device -> .../3-3:5.2, and speed lives on .../3-3.

    Reading the interface directory found no speed file, so every USB link reported
    "bus speed unavailable" and nothing on the panel could say which USB generation was
    in use.
    """
    device = tmp_path / "3-3"
    interface = device / "3-3:5.2"
    interface.mkdir(parents=True)
    (device / "speed").write_text("480\n")
    (device / "product").write_text("iPad\n")

    (tmp_path / "usb0").mkdir()
    (tmp_path / "usb0" / "device").symlink_to(interface)

    links = client_link.build("usb0", "usb", station_output=no_stations,
                              ethtool_output=no_ethtool, sysfs_root=tmp_path)

    assert links[0].negotiated_rx_mbps == 480.0
    assert "USB 2.0" in links[0].detail
    assert links[0].device == "iPad"


@pytest.mark.parametrize("speed,label", [
    (12, "USB 1.1"),
    (480, "USB 2.0"),
    (5000, "USB 3.2 Gen 1 (5 Gb/s)"),
    (10000, "USB 3.2 Gen 2 (10 Gb/s)"),
    (20000, "USB 3.2 Gen 2x2 (20 Gb/s)"),
])
def test_usb_generation_names_the_bus_speed(speed: int, label: str) -> None:
    assert client_link.usb_generation(speed) == label


def test_usb_generation_is_blank_without_a_speed() -> None:
    assert client_link.usb_generation(None) == ""
