"""Tests for the USB speed collector, using fake sysfs trees."""

from pathlib import Path

import pytest

from app.core.telemetry.collectors import usb


def make_device(root: Path, bus_id: str, **fields) -> Path:
    device = root / bus_id
    device.mkdir(parents=True)
    for key, value in fields.items():
        (device / key).write_text(f"{value}\n")
    return device


@pytest.fixture()
def sysfs(tmp_path: Path) -> Path:
    root = tmp_path / "usb"
    root.mkdir()
    return root


def test_ipad_on_usb2_reports_slower_than_device(sysfs: Path) -> None:
    make_device(sysfs, "1-1", idVendor="05ac", idProduct="12ab",
                product="iPad", speed="480", version="3.10", bMaxPower="500")
    device = usb.scan(sysfs)[0]
    assert device.speed_mbps == 480
    assert device.usb_version == "3.10"
    assert device.verdict == "slower_than_device"
    assert "cable or a USB 2 port" in device.reason


def test_reason_never_names_a_single_cause(sysfs: Path) -> None:
    make_device(sysfs, "1-1", idVendor="05ac", speed="480", version="3.00")
    reason = usb.scan(sysfs)[0].reason.lower()
    assert "cannot tell" in reason
    assert "replace the cable" not in reason


def test_full_usb3_device(sysfs: Path) -> None:
    make_device(sysfs, "2-1", idVendor="0b95", speed="5000", version="3.20")
    device = usb.scan(sysfs)[0]
    assert device.verdict == "full"
    assert "USB 3" in device.reason


def test_usb2_device_at_usb2_speed_is_expected(sysfs: Path) -> None:
    make_device(sysfs, "1-2", idVendor="1234", speed="480", version="2.00")
    assert usb.scan(sysfs)[0].verdict == "full"


def test_hubs_are_skipped(sysfs: Path) -> None:
    make_device(sysfs, "1-0", idVendor="1d6b", bDeviceClass="09", speed="480")
    make_device(sysfs, "1-1", idVendor="05ac", speed="480", version="3.00")
    devices = usb.scan(sysfs)
    assert len(devices) == 1
    assert devices[0].bus_id == "1-1"


def test_device_without_vendor_is_skipped(sysfs: Path) -> None:
    make_device(sysfs, "1-9", speed="480", version="3.00")
    assert usb.scan(sysfs) == []


def test_missing_speed_reports_unknown_not_zero(sysfs: Path) -> None:
    make_device(sysfs, "1-1", idVendor="05ac", version="3.00")
    device = usb.scan(sysfs)[0]
    assert device.speed_mbps is None
    assert device.verdict == "unknown"
    assert "did not report" in device.reason


def test_missing_version_reports_unknown(sysfs: Path) -> None:
    make_device(sysfs, "1-1", idVendor="05ac", speed="480")
    device = usb.scan(sysfs)[0]
    assert device.usb_version is None
    assert device.verdict == "unknown"


def test_unrecognised_version_string_does_not_crash(sysfs: Path) -> None:
    make_device(sysfs, "1-1", idVendor="05ac", speed="480", version="beta")
    device = usb.scan(sysfs)[0]
    assert device.verdict == "unknown"
    assert "Unrecognised" in device.reason


def test_payload_with_no_devices_has_reason(sysfs: Path) -> None:
    payload = usb.as_payload(sysfs)
    assert payload["devices"] == []
    assert payload["unavailable_reason"] == "No USB device is attached."


def test_payload_includes_device_fields(sysfs: Path) -> None:
    make_device(sysfs, "1-1", idVendor="05ac", idProduct="12ab",
                product="iPad", speed="480", version="3.10", bMaxPower="500")
    payload = usb.as_payload(sysfs)
    device = payload["devices"][0]
    assert payload["unavailable_reason"] is None
    assert device["name"] == "iPad"
    assert device["vendor_id"] == "05ac"
    assert device["speed_mbps"] == 480
    assert device["verdict"] == "slower_than_device"


def test_missing_sysfs_root_returns_empty_not_error(tmp_path: Path) -> None:
    assert usb.scan(tmp_path / "nope") == []


def test_speed_written_as_float_is_parsed(tmp_path: Path) -> None:
    root = tmp_path / "usb"
    root.mkdir()
    make_device(root, "1-1", idVendor="05ac", speed="480.0", version="3.00")
    assert usb.scan(root)[0].speed_mbps == 480


def test_no_hardcoded_device_names_in_collector() -> None:
    source = Path(usb.__file__).read_text()
    for literal in ("iPad", "iPhone", "enp0s", "05ac:12ab"):
        assert literal not in source, f"collector hardcodes {literal!r}"
