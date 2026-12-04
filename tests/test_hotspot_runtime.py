"""Hotspot lifecycle through NetworkManager, with a fake runner instead of real hardware."""

import pytest

from app.core import hotspot_runtime
from app.core.hotspot_runtime import HotspotError, HotspotRuntime


class FakeNM:
    """Stands in for nmcli/iw. Records every call so the argv shape can be asserted."""

    def __init__(self, active="", exists=False, fail_on=()):
        self.calls = []
        self.active = active
        self.exists = exists
        self.fail_on = fail_on

    def __call__(self, argv, timeout=30):
        self.calls.append(list(argv))
        joined = " ".join(argv)
        for needle in self.fail_on:
            if needle in joined:
                return 4, "", f"Error: {needle} failed"
        if "NAME" in argv and "NAME,DEVICE,TYPE,STATE" not in argv:
            return 0, ("sunbeam-hotspot\n" if self.exists else "Vextroboomin\n"), ""
        if argv[:2] == ["nmcli", "-t"]:
            return 0, self.active, ""
        if argv[:3] == ["nmcli", "connection", "add"]:
            self.exists = True
            return 0, "Connection created", ""
        if argv[:3] == ["nmcli", "connection", "delete"]:
            self.exists = False
            return 0, "", ""
        if argv[:2] == ["iw", "dev"]:
            return 0, "Interface wlan0\n\tssid Sunbeam\n\tchannel 44 (5220 MHz), width: 80 MHz\n", ""
        return 0, "", ""


def test_status_reports_active_hotspot():
    nm = FakeNM(active="sunbeam-hotspot:wlan0:wifi:activated\nVextroboomin:wlan0:wifi:activated")
    status = HotspotRuntime(runner=nm).status()
    assert status.active is True
    assert status.interface == "wlan0"
    assert status.ssid == "Sunbeam"
    assert status.channel == 44
    assert status.band == "5GHz"


def test_status_reports_idle_when_no_hotspot():
    nm = FakeNM(active="Vextroboomin:wlan0:wifi:activated")
    status = HotspotRuntime(runner=nm).status()
    assert status.active is False
    assert status.uplink == "Vextroboomin"


def test_enable_creates_connection_with_band_and_width():
    nm = FakeNM()
    HotspotRuntime(runner=nm).enable({"ssid": "Sunbeam", "password": "correct-horse",
                                      "band": "5GHz", "channel": 44, "width": 80})
    add = next(call for call in nm.calls if call[:3] == ["nmcli", "connection", "add"])
    joined = " ".join(add)
    assert "802-11-wireless.mode ap" in joined
    assert "802-11-wireless.band a" in joined
    assert "802-11-wireless.channel 44" in joined
    assert "802-11-wireless.channel-width 80" in joined
    assert "wpa-psk" in joined
    assert "ipv4.method shared" in joined


def test_enable_uses_bg_band_for_2ghz():
    nm = FakeNM()
    HotspotRuntime(runner=nm).enable({"ssid": "Sunbeam", "band": "2.4GHz",
                                      "channel": 6, "width": 20})
    add = next(call for call in nm.calls if call[:3] == ["nmcli", "connection", "add"])
    assert "802-11-wireless.band bg" in " ".join(add)


def test_enable_resolves_an_automatic_channel():
    """"Automatic" is a decision, not an omission: 5 GHz lands on 36 at 80 MHz."""
    nm = FakeNM()
    HotspotRuntime(runner=nm).enable({"ssid": "Sunbeam", "band": "5GHz", "channel": 0})
    add = next(call for call in nm.calls if call[:3] == ["nmcli", "connection", "add"])
    assert add[add.index("802-11-wireless.channel") + 1] == "36"
    assert add[add.index("802-11-wireless.channel-width") + 1] == "80"


def test_enable_rejects_short_password():
    with pytest.raises(HotspotError):
        HotspotRuntime(runner=FakeNM()).enable({"ssid": "x", "password": "short"})


def test_enable_replaces_an_existing_connection():
    nm = FakeNM(exists=True)
    HotspotRuntime(runner=nm).enable({"ssid": "Sunbeam"})
    verbs = [call[:3] for call in nm.calls if call[:2] == ["nmcli", "connection"]]
    assert ["nmcli", "connection", "delete"] in verbs


def test_enable_raises_when_nmcli_refuses():
    nm = FakeNM(fail_on=("connection up",))
    with pytest.raises(HotspotError):
        HotspotRuntime(runner=nm).enable({"ssid": "Sunbeam"})


def test_disable_drops_the_connection():
    nm = FakeNM(exists=True)
    HotspotRuntime(runner=nm).disable()
    assert ["nmcli", "connection", "down", "sunbeam-hotspot"] in nm.calls


def test_restore_uplink_returns_false_without_a_name():
    assert HotspotRuntime(runner=FakeNM()).restore_uplink("") is False


def test_band_for_channel_covers_three_bands():
    assert hotspot_runtime.band_for_channel(6) == "2.4GHz"
    assert hotspot_runtime.band_for_channel(44) == "5GHz"
    assert hotspot_runtime.band_for_channel(221) == "6GHz"


def test_parse_iw_info_reads_ssid_and_channel():
    info = hotspot_runtime.parse_iw_info("Interface wlan0\n\tssid My Net\n\tchannel 149 (5745 MHz)\n")
    assert info["ssid"] == "My Net"
    assert info["channel"] == 149


def test_auto_channel_resolves_instead_of_dropping_the_width():
    """Omitting the width left NetworkManager to choose, and it chose 20 MHz."""
    nm = FakeNM()
    HotspotRuntime(runner=nm).enable({"ssid": "Sunbeam", "band": "5GHz", "channel": 0,
                                      "width": 80})
    add = next(call for call in nm.calls if call[:3] == ["nmcli", "connection", "add"])
    assert "802-11-wireless.channel" in add
    assert add[add.index("802-11-wireless.channel") + 1] == "36"
    assert add[add.index("802-11-wireless.channel-width") + 1] == "80"


def test_fixed_channel_carries_its_width():
    nm = FakeNM()
    HotspotRuntime(runner=nm).enable({"ssid": "Sunbeam", "band": "2.4GHz", "channel": 6,
                                      "width": 20})
    add = next(call for call in nm.calls if call[:3] == ["nmcli", "connection", "add"])
    assert "802-11-wireless.channel" in add and "802-11-wireless.channel-width" in add


def test_privilege_refusal_is_retried_through_sudo():
    calls = []

    def runner(argv, timeout=30):
        calls.append(list(argv))
        if argv[:1] != ["sudo"]:
            return 4, "", "Error: Failed to add 'x' connection: Insufficient privileges"
        return 0, "Connection 'x' successfully added.", ""

    runtime = HotspotRuntime(runner=runner)
    runtime.enable({"ssid": "Sunbeam", "password": "correct-horse"})
    # Channel scanning may run first, so match the retried pair by content, not position.
    pairs = [(a, b) for a, b in zip(calls, calls[1:]) if b[:2] == ["sudo", "-n"]]
    assert any(["sudo", "-n"] + a == b for a, b in pairs)
    assert any(a[:2] == ["nmcli", "connection"] for a, _ in pairs)


def test_hard_failure_still_raises():
    def runner(argv, timeout=30):
        return 4, "", "Error: device busy"

    with pytest.raises(HotspotError):
        HotspotRuntime(runner=runner).enable({"ssid": "Sunbeam", "password": "correct-horse"})


def test_polkit_denial_on_activation_is_retried():
    calls = []

    def runner(argv, timeout=30):
        calls.append(list(argv))
        if argv[:1] != ["sudo"]:
            return 4, "", "Error: Connection activation failed: Not authorized to control networking."
        return 0, "Connection successfully activated.", ""

    HotspotRuntime(runner=runner).enable({"ssid": "Sunbeam", "password": "correct-horse"})
    assert any(call[:3] == ["sudo", "-n", "nmcli"] for call in calls)


class TestResolveAuto:
    """"Automatic" has to mean something concrete, or NetworkManager picks 20 MHz."""

    def test_5ghz_auto_is_channel_36_at_80(self):
        assert hotspot_runtime.resolve_auto("5 GHz", 0, 0) == (36, 80)

    def test_auto_channel_keeps_the_requested_width(self):
        assert hotspot_runtime.resolve_auto("5 GHz", 0, 160) == (36, 160)

    def test_fixed_channel_only_fills_in_the_width(self):
        assert hotspot_runtime.resolve_auto("5 GHz", 44, 0) == (44, 80)

    def test_2ghz_auto_stays_narrow(self):
        assert hotspot_runtime.resolve_auto("2.4 GHz", 0, 0) == (6, 20)

    def test_unknown_band_falls_back_to_5ghz_plan(self):
        assert hotspot_runtime.resolve_auto("", 0, 0) == (36, 80)


def test_failed_add_leaves_the_live_profile_in_place():
    """The old profile is retired only after the replacement has been created."""
    nm = FakeNM(exists=True, fail_on=("connection add",))
    with pytest.raises(HotspotError):
        HotspotRuntime(runner=nm).enable({"ssid": "Sunbeam", "password": "longenough"})
    assert ["nmcli", "connection", "delete", "sunbeam-hotspot"] not in nm.calls


def test_replacement_is_built_under_a_temp_name_then_swapped():
    nm = FakeNM(exists=True)
    HotspotRuntime(runner=nm).enable({"ssid": "Sunbeam", "password": "longenough"})
    add = next(c for c in nm.calls if c[:3] == ["nmcli", "connection", "add"])
    assert add[add.index("con-name") + 1] == "sunbeam-hotspot-new"
    assert ["nmcli", "connection", "modify", "sunbeam-hotspot-new", "connection.id", "sunbeam-hotspot"] in nm.calls


def test_apply_restores_uplink_when_enable_fails():
    nm = FakeNM(active="Home:wlan0:802-11-wireless:activated", fail_on=("connection up sunbeam",))
    rt = HotspotRuntime(runner=nm)
    with pytest.raises(HotspotError) as err:
        rt.apply({"ssid": "Sunbeam", "password": "longenough"})
    assert ["nmcli", "connection", "up", "Home"] in nm.calls
