import tempfile

import pytest

from app.core import shared_ap
from app.core.shared_ap import SharedAp, SharedApError, is_dfs, parse_channel

INFO_5GHZ_DFS = "Interface wlan0\n\tifindex 3\n\ttype managed\n\tchannel 64 (5320 MHz), width: 160 MHz, center1: 5250 MHz\n"
INFO_5GHZ_CLEAN = "Interface wlan0\n\tchannel 44 (5220 MHz), width: 80 MHz, center1: 5210 MHz\n"
INFO_24GHZ = "Interface wlan0\n\tchannel 6 (2437 MHz), width: 20 MHz\n"


class FakeRunner:
    def __init__(self, channel_output=INFO_5GHZ_CLEAN, fail_on=()):
        self.calls = []
        self.channel_output = channel_output
        self.fail_on = fail_on

    def __call__(self, argv, timeout=30):
        self.calls.append(list(argv))
        joined = " ".join(argv)
        for marker in self.fail_on:
            if marker in joined:
                return 1, "", "Error: " + marker
        if argv[-1] == "info" and "iw" in argv:
            return 0, self.channel_output, ""
        return 0, "", ""


@pytest.fixture(autouse=True)
def confined_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(shared_ap, "CONFIG_PATH", str(tmp_path / "hostapd.conf"))
    monkeypatch.setattr(shared_ap, "DNSMASQ_PATH", str(tmp_path / "dnsmasq.conf"))
    monkeypatch.setattr(shared_ap.subprocess, "run", lambda *a, **k: None)
    yield


# -- parsing ------------------------------------------------------------------


def test_parse_channel_reads_five_ghz():
    assert parse_channel(INFO_5GHZ_DFS) == (64, "5GHz")


def test_parse_channel_reads_two_ghz():
    assert parse_channel(INFO_24GHZ) == (6, "2.4GHz")


def test_parse_channel_rejects_garbage():
    with pytest.raises(SharedApError):
        parse_channel("nothing useful here")


@pytest.mark.parametrize("channel,expected", [
    (36, False), (48, False), (52, True), (64, True), (100, True), (144, True),
    (149, False), (165, False), (6, False),
])
def test_dfs_classification(channel, expected):
    assert is_dfs(channel) is expected


# -- start --------------------------------------------------------------------


def test_dfs_uplink_is_refused_with_a_reason():
    runner = FakeRunner(channel_output=INFO_5GHZ_DFS)
    with pytest.raises(SharedApError) as error:
        SharedAp(runner=runner).start("Sunbeam", "correct-horse")
    assert "radar-protected" in str(error.value)
    assert not any("hostapd" in " ".join(call) for call in runner.calls)


def test_start_creates_ap_interface_and_configures_hostapd():
    runner = FakeRunner()
    status = SharedAp(runner=runner).start("Sunbeam", "correct-horse")

    joined = [" ".join(call) for call in runner.calls]
    assert any("iw dev wlan0 interface add ap0 type __ap" in c for c in joined)
    assert any("nmcli device set ap0 managed no" in c for c in joined)
    assert any("hostapd -B" in c for c in joined)
    assert any("dnsmasq --conf-file=" in c for c in joined)
    assert any("POSTROUTING" in c and "MASQUERADE" in c for c in joined)

    assert status.active is True
    assert status.channel == 44
    assert status.band == "5GHz"
    assert status.address == "10.42.0.1"
    assert status.password == "correct-horse"


def test_hostapd_config_pins_the_uplink_channel(monkeypatch):
    runner = FakeRunner(channel_output=INFO_24GHZ)
    captured = {}
    monkeypatch.setattr(SharedAp, "_write", lambda self, path, content: captured.setdefault(path, content))
    SharedAp(runner=runner).start("Sunbeam", "correct-horse")
    config = captured[shared_ap.CONFIG_PATH]
    assert "channel=6" in config
    assert "hw_mode=g" in config
    assert "wpa_passphrase=correct-horse" in config
    assert "interface=ap0" in config


def test_start_refuses_short_password():
    with pytest.raises(SharedApError):
        SharedAp(runner=FakeRunner()).start("Sunbeam", "short")


def test_start_refuses_empty_ssid():
    with pytest.raises(SharedApError):
        SharedAp(runner=FakeRunner()).start("   ", "correct-horse")


def test_start_reports_hostapd_failure():
    runner = FakeRunner(fail_on=("hostapd",))
    with pytest.raises(SharedApError):
        SharedAp(runner=runner).start("Sunbeam", "correct-horse")


# -- stop ---------------------------------------------------------------------


def test_stop_removes_rules_and_interface():
    runner = FakeRunner()
    runtime = SharedAp(runner=runner)
    runtime.start("Sunbeam", "correct-horse")
    runtime.stop()

    joined = [" ".join(call) for call in runner.calls]
    assert any("pkill -f" in c and "hostapd.conf" in c for c in joined)
    assert any("iw dev ap0 del" in c for c in joined)
    assert any("FORWARD -D" in c or "-D POSTROUTING" in c.replace("iptables -D ", "-D ") for c in joined)
    assert runtime.status().active is False


def test_stop_is_tolerant_when_nothing_is_running():
    runner = FakeRunner(fail_on=("pkill", "ap0 del"))
    SharedAp(runner=runner).stop()


def test_access_point_does_not_assume_wlan0_or_a_free_ap0(monkeypatch):
    """Hardcoded names fail on machines whose wireless interface is called something else,
    and a leftover ap0 blocks the next access point."""
    from app.core import shared_ap

    monkeypatch.setattr(shared_ap.os.path, "exists", lambda path: path in {
        "/sys/class/net/wlp3s0/wireless", "/sys/class/net/ap0",
    })
    monkeypatch.setattr(shared_ap.os, "listdir", lambda path: ["ap0", "lo", "wlp3s0"])

    assert shared_ap.default_uplink() == "wlp3s0"
    assert shared_ap.free_ap_interface() == "ap1"


# -- config injection / staging ----------------------------------------------


@pytest.mark.parametrize("ssid,password", [
    ("x\nctrl_interface=/tmp/x", "correct-horse"),
    ("ok", "correct-horse\nbss=evil"),
    ("ok", "correct\rhorse"),
    ("a" * 33, "correct-horse"),
    ("ok", "p" * 64),
    ("ok", "pass\x00word1"),
    ("ok", "pässwörd-long"),
])
def test_start_rejects_injection_and_bad_lengths(ssid, password):
    runner = FakeRunner()
    with pytest.raises(SharedApError):
        SharedAp(runner=runner).start(ssid, password)
    assert not any("hostapd" in c for c in runner.calls)


def test_start_accepts_64_hex_psk_and_unicode_ssid():
    runner = FakeRunner()
    SharedAp(runner=runner).start("Café", "ab" * 32)


def test_staged_config_is_private_and_removed(monkeypatch, tmp_path):
    import os, stat
    seen = {}

    def runner(argv, timeout=30):
        if argv[:3] == ["sudo", "-n", "install"]:
            st = os.stat(argv[-2])
            seen.setdefault("mode", stat.S_IMODE(st.st_mode))
            seen.setdefault("dirmode", stat.S_IMODE(os.stat(os.path.dirname(argv[-2])).st_mode))
            seen.setdefault("paths", []).append(argv[-2])
        if argv[-1] == "info" and "iw" in argv:
            return 0, INFO_5GHZ_CLEAN, ""
        return 0, "", ""

    SharedAp(runner=runner).start("Sunbeam", "correct-horse")
    assert seen["mode"] == 0o600
    assert seen["dirmode"] == 0o700
    assert not any(os.path.exists(p) for p in seen["paths"])


# -- stale state reconciliation ----------------------------------------------


def test_start_persists_state_and_stop_clears_it(tmp_path, monkeypatch):
    import json
    state = tmp_path / "ap-state.json"
    monkeypatch.setattr(shared_ap, "STATE_PATH", str(state))
    monkeypatch.setattr(shared_ap, "_read_ip_forward", lambda: "0")
    ap = SharedAp(runner=FakeRunner())
    ap.start("Sunbeam", "correct-horse")
    data = json.loads(state.read_text())
    assert data["ip_forward_previous"] == "0"
    assert data["ap"] == ap.ap and data["uplink"] == ap.uplink
    assert len(data["iptables"]) == 3
    assert (state.stat().st_mode & 0o777) == 0o600
    ap.stop()
    assert not state.exists()


def test_reconcile_stale_undoes_leftovers(tmp_path, monkeypatch):
    import json
    state = tmp_path / "ap-state.json"
    monkeypatch.setattr(shared_ap, "STATE_PATH", str(state))
    monkeypatch.setattr(shared_ap, "_read_ip_forward", lambda: "0")
    SharedAp(runner=FakeRunner()).start("Sunbeam", "correct-horse")  # "crash": no stop
    runner = FakeRunner()
    assert shared_ap.reconcile_stale(runner=runner) is True
    flat = [" ".join(c) for c in runner.calls]
    assert sum("iptables -D" in c for c in flat) == 3
    assert any("net.ipv4.ip_forward=0" in c for c in flat)
    assert any("iw dev" in c and "del" in c for c in flat)
    assert not state.exists()
    assert shared_ap.reconcile_stale(runner=FakeRunner()) is False
