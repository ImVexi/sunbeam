"""Second device: summary words, slot web login, re-adoption, slot pairing, layout upkeep."""
from __future__ import annotations

import hashlib
import json
import os
import stat
from types import SimpleNamespace

import pytest

from app.core import instances as I
from app.core import second_device
from app.core.sunshine_pair import SunshinePairing
from tests.test_instances import FakeSystemctl, make

LISTEN = "tcp LISTEN 0 4096 127.0.0.1:48090 0.0.0.0:*\n"
IP_OUT = ("2: enp0s13f0u3c2    inet 10.0.0.121/24 brd 10.0.0.255 scope global enp0s13\n"
          "3: wlan0    inet 10.42.0.1/24 brd 10.42.0.255 scope global wlan0\n"
          "4: usb0    inet 10.42.1.1/24 brd 10.42.1.255 scope global usb0\n"
          "5: lo    inet 127.0.0.1/8 scope host lo\n")


# -- summary words -------------------------------------------------------------------
def snap(**row):
    base = {"slot": 1, "name": "box-1", "active": True, "state": "waiting", "client": "", "mode": "",
            "position": "right", "addresses": [{"text": "10.0.0.121:48089", "label": "Home network"}]}
    base.update(row)
    return {"instances": [base]}


def test_summary_off_and_busy_states():
    off = second_device.summarize({"instances": []})
    assert off["state"] == "off" and not off["on"] and "same screen" in off["status"]
    assert second_device.summarize({"instances": []}, busy="adding")["state"] == "starting"
    assert second_device.summarize(snap(), busy="removing")["state"] == "stopping"
    failed = second_device.summarize({"instances": []}, error="ports in use: [48089]")
    assert failed["state"] == "error-off" and "ports in use" in failed["status"] and not failed["on"]


def test_summary_waiting_connected_error_and_pairing():
    w = second_device.summarize(snap())
    assert w["on"] and w["state"] == "waiting" and w["name"] == "box-1"
    assert w["addresses"] == ["10.0.0.121:48089 (Home network)"]
    c = second_device.summarize(snap(state="connected", client="Pixel", mode="1280x720@60"))
    assert c["state"] == "connected" and "Pixel is connected (1280x720@60)" in c["status"]
    e = second_device.summarize(snap(active=False, state="error", reason="Unable to find display"))
    assert e["state"] == "error" and e["reason"] == "Unable to find display" and "Unable to find" in e["status"]
    s = snap()
    s["pairing"] = {"slots": [{"slot": 1, "pending": [{"name": "roth", "address": "10.0.0.5"}],
                               "pin_known": False}]}
    p = second_device.summarize(s)
    assert p["pair_waiting"] and "Type the digits" in p["pair_text"]
    s["pairing"]["slots"][0]["pin_known"] = True
    assert "Type the digits" not in second_device.summarize(s)["pair_text"]


# -- instance manager ---------------------------------------------------------------------
def test_add_gives_the_slot_a_web_login_sunbeam_knows(tmp_path):
    mgr, _ = make(tmp_path, creds_dir=str(tmp_path / "cfg"))
    mgr.add(slot=1)
    st = json.loads(mgr.state_path(1).read_text())
    creds = json.loads(mgr.creds_path(1).read_text())
    assert creds["username"] == "admin" and len(creds["password"]) >= 16
    assert st["username"] == "admin"
    assert st["password"] == I.sunshine_password_hash(creds["password"], st["salt"])
    assert stat.S_IMODE(os.stat(mgr.creds_path(1)).st_mode) == 0o600


def test_add_reuses_main_web_login_when_known(tmp_path):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "sunshine-web.json").write_text(json.dumps({"username": "owner", "password": "s3cret-pass"}))
    mgr, _ = make(tmp_path, creds_dir=str(cfg))
    mgr.add(slot=1)
    creds = json.loads(mgr.creds_path(1).read_text())
    st = json.loads(mgr.state_path(1).read_text())
    assert creds == {"username": "owner", "password": "s3cret-pass"}
    assert st["password"] == I.sunshine_password_hash("s3cret-pass", st["salt"])


def test_remove_purge_forgets_the_slot_login(tmp_path):
    mgr, _ = make(tmp_path, creds_dir=str(tmp_path / "cfg"))
    mgr.add(slot=1)
    mgr.remove(1, purge=True)
    assert not mgr.creds_path(1).exists()


def test_row_state_starting_waiting_connected_error(tmp_path):
    box = {"client": ""}
    ev = SimpleNamespace(snapshot=lambda: {"session": ({"client": box["client"], "width": 1280,
                                                         "height": 720, "fps": 60}
                                                        if box["client"] else None)}, stop=lambda: None)
    ss = {"v": ""}
    mgr, fake = make(tmp_path, events_factory=lambda path: ev, creds_dir=str(tmp_path / "cfg"))
    mgr._ss = lambda: ss["v"]
    mgr.add(slot=1)
    assert mgr.list()[0]["state"] == "starting"            # active, web port not listening yet
    ss["v"] = LISTEN
    assert mgr.list()[0]["state"] == "waiting"
    box["client"] = "Pixel 8"
    row = mgr.list()[0]
    assert row["state"] == "connected" and row["client"] == "Pixel 8"
    assert row["name"] == mgr.sunshine_name(1) == "box-second-screen-1"
    fake.active.clear()
    row = mgr.list()[0]
    assert row["state"] == "error" and row["reason"]


def test_row_error_reason_comes_from_the_unit_journal(tmp_path):
    fake = FakeSystemctl()

    def run(argv):
        if argv[0] == "journalctl":
            return 0, "[2026-12-06 08:45:30]: Info: starting\n[2026-12-06 08:45:30]: Fatal: Unable to find display or encoder\n"
        return fake(argv)

    mgr, _ = make(tmp_path, creds_dir=str(tmp_path / "cfg"))
    mgr._run = run
    mgr.add(slot=1)
    fake.active.clear()
    row = mgr.list()[0]
    assert row["state"] == "error" and "Unable to find display" in row["reason"]


def test_row_lists_addresses_with_port_and_labels(tmp_path):
    mgr, fake = make(tmp_path, creds_dir=str(tmp_path / "cfg"))
    base = mgr._run

    def run(argv):
        if argv[:2] == ["ip", "-4"]:
            return 0, IP_OUT
        return base(argv)

    mgr._run = run
    mgr.add(slot=1)
    texts = {a["text"]: a["label"] for a in mgr.list()[0]["addresses"]}
    assert texts == {"10.0.0.121:48089": "Home network", "10.42.0.1:48089": "Hotspot",
                     "10.42.1.1:48089": "USB cable"}


def test_reconcile_restores_a_slot_that_is_not_running(tmp_path):
    mgr, fake = make(tmp_path, creds_dir=str(tmp_path / "cfg"))
    mgr.add(slot=1)
    fake.active.clear()                       # reboot: unit not running
    mgr.conf_path(1).unlink()                 # and the config was lost
    fake.calls.clear()
    rows = mgr.reconcile()
    assert rows == [{"slot": 1, "was_active": False}]
    assert mgr.conf_path(1).exists()
    assert ["systemctl", "--user", "enable", "--now", "sunshine-sunbeam@1.service"] in fake.calls


def test_reconcile_leaves_a_running_slot_alone(tmp_path):
    mgr, fake = make(tmp_path, creds_dir=str(tmp_path / "cfg"))
    mgr.add(slot=1)
    fake.calls.clear()
    assert mgr.reconcile() == [{"slot": 1, "was_active": True}]
    assert not any(c[2:3] in (["enable"], ["restart"], ["stop"]) for c in fake.calls)


def test_reconcile_is_inert_without_slots(tmp_path):
    mgr, fake = make(tmp_path)
    assert mgr.reconcile() == [] and fake.calls == []


def test_add_persists_the_choice_and_enables_the_unit(tmp_path):
    mgr, fake = make(tmp_path, creds_dir=str(tmp_path / "cfg"))
    mgr.add(slot=1, position="right", copy_pairing=True)
    assert ["systemctl", "--user", "enable", "--now", "sunshine-sunbeam@1.service"] in fake.calls
    assert json.loads(mgr.registry_path.read_text())["slots"]["1"]["position"] == "right"


# -- layout: both virtual displays beside the panel -------------------------------------------
KSCREEN = """Output: 1 eDP-1 aaaa
\tenabled
\tGeometry: 0,0 1536x960
Output: 2 Virtual-Monitor bbbb
\tenabled
\tGeometry: 1536,0 1098x618
Output: 3 Virtual-Sunbeam-1 cccc
\tenabled
\tGeometry: 1536,0 1280x720
"""


def test_plan_puts_slot_after_the_main_virtual_display_without_overlap(tmp_path):
    mgr, fake = make(tmp_path, creds_dir=str(tmp_path / "cfg"))
    base = mgr._run
    mgr._run = lambda argv: (0, KSCREEN) if argv[:2] == ["kscreen-doctor", "-o"] else base(argv)
    mgr.add(slot=1)
    res = mgr.set_layout({1: "right"})
    boxes = {p["name"]: p for p in res["layout"]}
    assert boxes["Virtual-Monitor"]["x"] == 1536
    assert boxes["Sunbeam-1"]["x"] == 1536 + 1098 and boxes["Sunbeam-1"]["width"] == 1280
    assert "output.Virtual-Monitor.position.1536,0" in res["argv"]
    assert "output.Virtual-Sunbeam-1.position.2634,0" in res["argv"]
    assert I.find_overlaps([{"name": n, "x": p["x"], "y": p["y"], "width": p["width"],
                             "height": p["height"]} for n, p in boxes.items()]
                           + [{"name": "eDP-1", "x": 0, "y": 0, "width": 1536, "height": 960}]) == []
    assert mgr.list()[0]["xy"] == [2634, 0]


def test_a_slot_move_the_compositor_dropped_is_reported_and_the_saved_side_goes_back(tmp_path):
    mgr, _fake = make(tmp_path, creds_dir=str(tmp_path / "cfg"))
    base = mgr._run

    def run(argv):
        if argv[:2] == ["kscreen-doctor", "-o"]:
            # Asked for left, the panel never moved, so the slot output is still right.
            return 0, ("Output: 1 eDP-1 92a86287\n\tenabled\n\tGeometry: 0,0 1536x960\n"
                       "Output: 2 Virtual-Sunbeam-1 9ebc6fd8\n\tenabled\n\tGeometry: 2634,0 1280x720\n")
        if argv[:2] == ["kscreen-doctor", "-j"]:
            return 1, ""
        return base(argv)

    mgr.add(slot=1)
    mgr._run = run
    res = mgr.set_layout({1: "left"})
    assert res["applied"] is False
    assert "cannot go to its left" in res["reason"]
    assert mgr.list()[0]["position"] == "right", "the refused side must not stay saved"


def test_a_slot_move_that_lands_is_reported_as_applied(tmp_path):
    mgr, _fake = make(tmp_path, creds_dir=str(tmp_path / "cfg"))
    base = mgr._run

    def run(argv):
        if argv[:2] == ["kscreen-doctor", "-o"]:
            return 0, ("Output: 1 Virtual-Sunbeam-1 9ebc6fd8\n\tenabled\n\tGeometry: 0,0 1280x720\n"
                       "Output: 2 eDP-1 92a86287\n\tenabled\n\tGeometry: 1280,0 1536x960\n")
        if argv[:2] == ["kscreen-doctor", "-j"]:
            return 1, ""
        return base(argv)

    mgr.add(slot=1)
    mgr._run = run
    res = mgr.set_layout({1: "left"})
    assert res["applied"] is True and res["reason"] == ""
    assert mgr.list()[0]["position"] == "left"


def test_find_overlaps_detects_stacked_outputs_and_ignores_touching_or_disabled():
    a = {"name": "eDP-1", "x": 0, "y": 0, "width": 1536, "height": 960, "enabled": True}
    b = {"name": "Virtual-Monitor", "x": 1536, "y": 0, "width": 1098, "height": 618, "enabled": True}
    c = {"name": "Virtual-Sunbeam-1", "x": 1536, "y": 0, "width": 1280, "height": 720, "enabled": True}
    assert I.find_overlaps([a, b]) == []
    assert I.find_overlaps([a, b, c]) == [("Virtual-Monitor", "Virtual-Sunbeam-1")]
    assert I.find_overlaps([a, b, dict(c, enabled=False)]) == []


# -- service glue: slot pairing + guard -------------------------------------------------------
def make_service(tmp_path):
    from app.core.service import AppService
    svc = AppService(SimpleNamespace(display_mode="idle"), theme=None,
                     sunshine=SimpleNamespace(status=lambda: SimpleNamespace(running=False)))
    mgr, fake = make(tmp_path, creds_dir=str(tmp_path / "cfg"))
    svc._instances = mgr
    svc._audit_rows = []
    svc._audit_pairing = lambda row: svc._audit_rows.append(row)
    return svc, mgr, fake


def test_an_abandoned_slot_session_is_cleared_so_the_client_can_ask_again(tmp_path):
    """A slot session nobody is sitting on blocks the next attempt, and Moonlight then
    shows no PIN at all instead of pairing."""
    import time as _time

    svc, mgr, _ = make_service(tmp_path)
    mgr.add(slot=1)
    pairer = svc.slot_pairing(1)
    row = {"name": "roth", "address": "10.42.0.23", "id": "ab" * 16}
    pairer.pairings = lambda: [row]
    pairer.approve_if_trusted = lambda *a, **k: []
    pairer.client_attached = lambda: (False, [])
    pairer.streaming = lambda: False
    cleared = []
    pairer.clear_sessions = lambda force=False: cleared.append(True) or {"ok": True, "remaining": []}
    svc._session_seen_slot_1 = {row["id"]: _time.time() - 300}
    svc._slot_pair_tick(True)
    assert cleared == [True]
    assert any(r.get("event") == "pairing.expired" and r.get("slot") == 1 for r in svc._audit_rows)


def test_a_slot_session_a_client_is_sitting_on_is_left_alone(tmp_path):
    import time as _time

    svc, mgr, _ = make_service(tmp_path)
    mgr.add(slot=1)
    pairer = svc.slot_pairing(1)
    row = {"name": "roth", "address": "10.42.0.23", "id": "cd" * 16}
    pairer.pairings = lambda: [row]
    pairer.approve_if_trusted = lambda *a, **k: []
    pairer.client_attached = lambda: (True, ["10.42.0.23"])
    pairer.streaming = lambda: False
    pairer.clear_sessions = lambda force=False: pytest.fail("must not clear a live attempt")
    svc._session_seen_slot_1 = {row["id"]: _time.time() - 300}
    svc._slot_pair_tick(True)


def test_slot_pairing_talks_to_the_slot_not_the_main_sunshine(tmp_path):
    svc, mgr, _ = make_service(tmp_path)
    mgr.add(slot=1)
    pairer = svc.slot_pairing(1)
    assert pairer._base == "https://127.0.0.1:48090"
    assert pairer.unit == "sunshine-sunbeam@1.service"
    assert pairer.has_credentials()
    assert pairer.CONTROL_PORTS == ("48084", "48089") and "48098" in pairer.VIDEO_PORTS
    assert "47989" not in pairer.VIDEO_PORTS + pairer.CONTROL_PORTS
    assert pairer._log_path == mgr.log_path(1)


def test_pairing_state_lists_slot_requests_and_pin_command_targets_the_slot(tmp_path):
    svc, mgr, _ = make_service(tmp_path)
    mgr.add(slot=1)
    pairer = svc.slot_pairing(1)
    sent = []
    pairer.pairings = lambda: [{"name": "roth", "address": "10.0.0.222", "id": "ab" * 16}]
    pairer.submit = lambda pin, name="": sent.append((pin, name)) or {"ok": True}
    pairer.approve_if_trusted = lambda *a, **k: []
    svc._slot_pair_tick(True)
    row = svc.pairing_state()["slots"][0]
    assert row["slot"] == 1 and row["name"] == mgr.sunshine_name(1) and row["has_credentials"]
    assert row["pending"][0]["name"] == "roth" and row["pending"][0]["address"] == "10.0.0.222"
    res = svc.execute("pairing.pin", {"slot": 1, "pin": "4821", "name": "roth"})
    assert res["ok"] and sent == [("4821", "roth")] and res["data"]["slot"] == 1
    assert svc.pairing_state()["slots"][0]["pending"] == []


def test_approve_without_digits_uses_the_pin_sunshine_printed_or_asks(tmp_path):
    svc, mgr, _ = make_service(tmp_path)
    mgr.add(slot=1)
    pairer = svc.slot_pairing(1)
    sent = []
    pairer.submit = lambda pin, name="": sent.append(pin) or {"ok": True}
    bad = svc.execute("pairing.pin", {"slot": 1})
    assert not bad["ok"] and "digits" in bad["error"]
    pairer.last_pin = "7719"
    assert svc.execute("pairing.pin", {"slot": 1})["ok"] and sent == ["7719"] and pairer.last_pin == ""
    assert not svc.execute("pairing.pin", {"slot": 5, "pin": "1234"})["ok"]


def test_log_pin_is_remembered_in_memory_only(tmp_path):
    log = tmp_path / "s.log"
    log.write_text("x\nInfo: Pin: 4821\n")
    p = SunshinePairing(config_dir=tmp_path, log_path=log, base_url="https://127.0.0.1:1")
    assert p.new_pins() == ["4821"] and p.last_pin == "4821"


def test_slot_pair_tick_skips_slots_without_a_login_and_drops_removed_ones(tmp_path):
    svc, mgr, _ = make_service(tmp_path)
    mgr.add(slot=1)
    mgr.creds_path(1).unlink()
    svc._slot_pair_tick(True)
    assert svc._slot_pending == {1: []}
    mgr.remove(1)
    svc._slot_pair_tick(True)
    assert svc._slot_pending == {}


def test_layout_guard_relays_out_only_on_overlap(tmp_path):
    svc, mgr, _ = make_service(tmp_path)
    mgr.add(slot=1)
    calls = []
    mgr.set_layout = lambda positions, apply=True: calls.append(positions) or {"applied": True}
    svc.display_probe = lambda: SimpleNamespace(invalidate=lambda: None)
    ok = [{"name": "eDP-1", "x": 0, "y": 0, "width": 1536, "height": 960, "enabled": True},
          {"name": "Virtual-Monitor", "x": 1536, "y": 0, "width": 1098, "height": 618, "enabled": True}]
    svc.displays_state = lambda: {"outputs": ok}
    svc._slot_layout_guard()
    assert calls == []
    svc._guard_at = 0
    svc.displays_state = lambda: {"outputs": ok + [
        {"name": "Virtual-Sunbeam-1", "x": 1536, "y": 0, "width": 1280, "height": 720, "enabled": True}]}
    svc._slot_layout_guard()
    assert calls == [{1: "right"}]


def test_layout_guard_is_inert_without_slots(tmp_path):
    svc, mgr, _ = make_service(tmp_path)
    svc.displays_state = lambda: pytest.fail("must not probe displays with no slot")
    svc._slot_layout_guard()


def test_qml_display_page_has_the_switch_and_approve():
    from pathlib import Path
    text = (Path(I.__file__).resolve().parents[2] / "app" / "qml" / "pages" / "DisplayPage.qml").read_text()
    for needle in ("Separate screen for a second device", "setSecondDevice", "setSecondDevicePosition",
                   "approveSecondDevice", "controller.secondDevice.name"):
        assert needle in text


def test_qml_display_page_states_the_left_limit_and_shows_a_refusal():
    """The desktop page has to say the same thing the web map says: left is refused."""
    from pathlib import Path
    text = (Path(I.__file__).resolve().parents[2] / "app" / "qml" / "pages" / "DisplayPage.qml").read_text()
    assert "controller.displayNote" in text
    assert "will not move it" in text


def test_find_detached_flags_an_output_parked_away_from_the_rest():
    a = {"name": "eDP-1", "x": 0, "y": 0, "width": 1536, "height": 960, "enabled": True}
    far = {"name": "Virtual-Sunbeam-1", "x": 6012, "y": 0, "width": 1280, "height": 720, "enabled": True}
    beside = dict(far, x=1536)
    assert I.find_detached([a, far]) == ["eDP-1", "Virtual-Sunbeam-1"]
    assert I.find_detached([a, beside]) == []
    assert I.find_detached([a]) == []


def test_layout_guard_also_fixes_a_detached_slot_output(tmp_path):
    svc, mgr, _ = make_service(tmp_path)
    mgr.add(slot=1)
    calls = []
    mgr.set_layout = lambda positions, apply=True: calls.append(positions) or {"applied": True}
    svc.display_probe = lambda: SimpleNamespace(invalidate=lambda: None)
    svc.displays_state = lambda: {"outputs": [
        {"name": "eDP-1", "x": 0, "y": 0, "width": 1536, "height": 960, "enabled": True},
        {"name": "Virtual-Sunbeam-1", "x": 6012, "y": 0, "width": 1280, "height": 720, "enabled": True}]}
    svc._slot_layout_guard()
    assert calls == [{1: "right"}]


def test_password_hash_matches_what_sunshine_wrote_itself():
    # Live check on the laptop: the hash `sunshine --creds` wrote equals the REVERSED digest bytes.
    pw = "X" * 20
    import hashlib
    d = hashlib.sha256((pw + "SALT1234SALT1234").encode()).digest()
    assert I.sunshine_password_hash(pw, "SALT1234SALT1234") == d[::-1].hex().upper()
    assert I.sunshine_password_hash(pw, "SALT1234SALT1234") != d.hex().upper()


def test_slot_undo_removes_only_its_own_output_when_a_client_disconnects(tmp_path):
    mgr, _ = make(tmp_path, creds_dir=str(tmp_path / "cfg"))
    mgr.add(slot=1)
    conf = mgr.conf_path(1).read_text()
    import json as _json
    row = _json.loads(conf.split("global_prep_cmd = ", 1)[1].split("\n", 1)[0])
    assert "start --name Sunbeam-1" in row[0]["do"]
    assert row[0]["undo"].endswith("vdisplay stop --name Sunbeam-1")


def test_find_overlaps_and_detached_ignore_outputs_with_no_mode():
    rows = [{"name": "eDP-1", "x": 0, "y": 0, "width": 1536, "height": 960, "enabled": True},
            {"name": "HDMI-A-1", "x": 0, "y": 0, "width": 0, "height": 0, "enabled": True}]
    assert I.find_overlaps(rows) == [] and I.find_detached(rows) == []


def test_find_detached_tolerates_a_one_pixel_rounding_gap():
    a = {"name": "Virtual-Monitor", "x": 1536, "y": 0, "width": 1097, "height": 617, "enabled": True}
    b = {"name": "Virtual-Sunbeam-1", "x": 2634, "y": 0, "width": 1920, "height": 1080, "enabled": True}
    assert I.find_detached([a, b]) == []


def test_client_sessions_name_the_link_each_stream_is_routed_over(tmp_path):
    from types import SimpleNamespace as NS
    svc, mgr, _ = make_service(tmp_path)
    mgr.add(slot=1)
    svc.stream_state = lambda: {"session": {"client": "roth", "address": "10.42.0.23"}}
    slot_events = NS(snapshot=lambda: {"session": {"client": "Vexpod", "address": "10.0.0.50"}})
    mgr._events_for = lambda n: slot_events
    routes = {"10.42.0.23": "wlan0", "10.0.0.50": "enp0"}
    svc._route_device = lambda addr: routes.get(addr, "")
    svc.connections = lambda: [{"interface": "wlan0", "kind": "wifi"},
                               {"interface": "enp0", "kind": "ethernet"}]
    svc.hotspot = NS(status=lambda: NS(active=True, interface="wlan0"))
    rows = svc.client_sessions()
    assert {(r["client"], r["kind"], r["slot"]) for r in rows} == {
        ("roth", "hotspot", 0), ("Vexpod", "lan", 1)}


def test_client_sessions_is_empty_with_nothing_streaming(tmp_path):
    svc, mgr, _ = make_service(tmp_path)
    svc.stream_state = lambda: {"session": None}
    assert svc.client_sessions() == []
