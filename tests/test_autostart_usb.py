"""USB link watcher: `ip monitor link` parsing, candidate names, de-duplication."""

import pytest

from app.core import autostart_usb as au

ADD = ("3: enp0s20f0u1: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc fq_codel "
       "state UP group default qlen 1000")
DOWN = "3: enp0s20f0u1: <BROADCAST,MULTICAST> mtu 1500 qdisc noop state DOWN group default qlen 1000"
DELETED = ("Deleted 3: enp0s20f0u1: <BROADCAST,MULTICAST> mtu 1500 qdisc noop "
           "state DOWN group default qlen 1000")
DETAIL = "    link/ether 1a:2b:3c:4d:5e:6f brd ff:ff:ff:ff:ff:ff"


def test_parse_up_event():
    event = au.parse_line(ADD)
    assert event == au.LinkEvent("changed", "enp0s20f0u1", 3, True, True)
    assert event.to_dict()["ifname"] == "enp0s20f0u1"


def test_parse_deleted_and_down():
    deleted = au.parse_line(DELETED)
    assert deleted.action == "deleted" and deleted.ifname == "enp0s20f0u1"
    down = au.parse_line(DOWN)
    assert not down.up and not down.lower_up


def test_parse_explicit_added():
    assert au.parse_line("Added 7: usb0: <UP,LOWER_UP> mtu 1500").action == "added"


def test_parse_interface_alias_suffix():
    event = au.parse_line("5: eth0@if12: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500")
    assert event.ifname == "eth0"


def test_detail_lines_and_junk_are_ignored():
    for line in (DETAIL, "", "garbage", "3: missing-flags", "   "):
        assert au.parse_line(line) is None


def test_iter_events_skips_details():
    events = list(au.iter_events([ADD, DETAIL, DELETED, DETAIL]))
    assert [event.action for event in events] == ["changed", "deleted"]


@pytest.mark.parametrize("name", [
    "enp0s20f0u1", "enp0s20f0u1c2", "enp0s20f0u2i3", "usb0", "usb1",
    "enx1a2b3c4d5e6f", "enp1s0f1u4",
])
def test_usb_candidates(name):
    assert au.is_usb_link(name)


@pytest.mark.parametrize("name", [
    "lo", "wlan0", "wlp2s0", "eth0", "enp3s0", "docker0", "veth123", "br-abc",
    "virbr0", "", "enp0s20f0",
])
def test_non_usb_names(name):
    assert not au.is_usb_link(name)


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def make_watcher(clock=None, ready=None, debounce=2.0):
    fired = []
    watcher = au.LinkWatcher(fired.append, clock=clock or Clock(), ready=ready,
                             debounce_s=debounce)
    return watcher, fired


def test_fires_once_while_link_stays_up():
    watcher, fired = make_watcher()
    assert watcher.feed(au.parse_line(ADD)) is True
    assert watcher.feed(au.parse_line(ADD)) is False
    assert len(fired) == 1


def test_rearms_after_down_and_debounces():
    clock = Clock()
    watcher, fired = make_watcher(clock)
    watcher.feed(au.parse_line(ADD))
    clock.now += 0.5
    watcher.feed(au.parse_line(DOWN))
    assert watcher.feed(au.parse_line(ADD)) is False  # inside debounce window
    clock.now += 5
    assert watcher.feed(au.parse_line(ADD)) is True
    assert len(fired) == 2


def test_deleted_rearms():
    clock = Clock()
    watcher, fired = make_watcher(clock)
    watcher.feed(au.parse_line(ADD))
    clock.now += 10
    watcher.feed(au.parse_line(DELETED))
    assert watcher.feed(au.parse_line(ADD)) is True


def test_ignores_wifi_and_loopback():
    watcher, fired = make_watcher()
    assert watcher.feed(au.parse_line("2: wlan0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500")) is False
    assert watcher.feed(au.parse_line("1: lo: <LOOPBACK,UP,LOWER_UP> mtu 65536")) is False
    assert fired == []


def test_lower_up_required():
    watcher, fired = make_watcher()
    event = au.LinkEvent("changed", "enp0s20f0u1", 3, True, False)
    assert watcher.feed(event) is False
    assert fired == []


def test_ready_hook_blocks_until_sunshine_listens():
    state = {"ready": False}
    watcher, fired = make_watcher(ready=lambda: state["ready"])
    assert watcher.feed(au.parse_line(ADD)) is False
    state["ready"] = True
    assert watcher.feed(au.parse_line(ADD)) is True
    assert len(fired) == 1


def test_ready_hook_exception_is_not_fatal():
    def boom():
        raise RuntimeError("no")
    watcher, fired = make_watcher(ready=boom)
    assert watcher.feed(au.parse_line(ADD)) is False


def test_callback_exception_is_swallowed():
    watcher = au.LinkWatcher(lambda event: 1 / 0, clock=Clock())
    assert watcher.feed(au.parse_line(ADD)) is True


def test_custom_candidate():
    watcher = au.LinkWatcher(lambda event: None, candidate=lambda name: True, clock=Clock())
    assert watcher.feed(au.parse_line("4: eth9: <UP,LOWER_UP> mtu 1500")) is True


def test_stop_without_start_is_safe():
    watcher, fired = make_watcher()
    watcher.stop()
    assert fired == []


def test_event_is_hashable_and_comparable():
    assert au.LinkEvent("changed", "usb0", 1, True, True) == au.LinkEvent(
        "changed", "usb0", 1, True, True)
