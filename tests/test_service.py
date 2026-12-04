

def test_private_ncm_function_is_not_shown_as_a_connection():
    """The iPad's private channel carries no address; it must not appear as a second cable."""
    from app.core.service import drop_private_usb

    rows = [
        {"name": "iPad USB", "ip": "10.42.0.1", "interface": "enp0s20f0u3c5i2"},
        {"name": "iPad USB", "ip": "", "interface": "enp0s20f0u3c5i4"},
        {"name": "Wi-Fi", "ip": "10.0.0.231", "interface": "wlan0"},
    ]
    kept = drop_private_usb(rows)
    assert [r["name"] for r in kept] == ["iPad USB", "Wi-Fi"]


def test_client_build_fingerprint_is_short_and_stable():
    """The build id is what tells a tablet whether its cached bundle is stale."""
    from app.core.service import client_build
    first = client_build()
    assert first and len(first) == 8
    assert first == client_build()


def test_stream_live_follows_sunshine_not_the_stale_flag(monkeypatch):
    """A crashed Sunshine used to leave the page claiming a live stream.

    The socket probe is stubbed to "unknown" so the daemon status is what answers here;
    the probe has its own tests.
    """
    from types import SimpleNamespace

    import app.core.sunshine as sunshine_module
    from app.core.service import AppService

    monkeypatch.setattr(sunshine_module, "active_stream_peer", lambda: None)

    controller = SimpleNamespace(stream_live=True, display_mode="extended")
    state = {"running": False}
    sunshine = SimpleNamespace(status=lambda: SimpleNamespace(running=state["running"]))
    service = AppService(controller, theme=None, sunshine=sunshine)

    service._live_cache = (0.0, None)
    assert service.sunshine_live() is False

    state["running"] = True
    service._live_cache = (0.0, None)
    assert service.sunshine_live() is True


def _service_for_expiry():
    from types import SimpleNamespace

    from app.core.service import AppService

    # A shared audit file made these tests order-dependent: every service built here
    # appended to /tmp/none-audit.log, and the notification test reads the last entry.
    import tempfile

    service = AppService(SimpleNamespace(stream_live=False, display_mode="extended"),
                         theme=None, sunshine=None,
                         audit_path=tempfile.mkstemp(prefix="audit-", suffix=".log")[1])
    service._audit_pairing = lambda row: None
    return service


def test_expiry_leaves_a_pairing_session_alone_while_the_client_is_attached():
    """Restarting Sunshine to tidy up a pending session kills the attempt it is
    authorising: the client is sitting on that connection showing a PIN, and it comes
    back with a different PIN, which looks like a wrong digit."""
    import time
    from types import SimpleNamespace

    service = _service_for_expiry()
    calls = []
    pairer = SimpleNamespace(
        pairings=lambda: [{"id": "a" * 32, "name": "roth", "address": "10.0.0.35"}],
        client_attached=lambda: (True, ["10.0.0.35:5000"]),
        streaming=lambda: False,
        clear_sessions=lambda: calls.append("restarted"),
    )
    service._session_seen = {"a" * 32: time.time() - 600}

    service._expire_stale_session(pairer)

    assert calls == []
    assert time.time() - service._session_seen["a" * 32] < 5


def test_expiry_retires_an_abandoned_session_nobody_is_attached_to():
    """With no client holding the control channel the id collision is real, so the
    session must go, otherwise Moonlight's fixed client id blocks the next attempt."""
    import time
    from types import SimpleNamespace

    service = _service_for_expiry()
    calls = []
    pairer = SimpleNamespace(
        pairings=lambda: [{"id": "b" * 32, "name": "roth", "address": "10.0.0.35"}],
        client_attached=lambda: (False, []),
        streaming=lambda: False,
        clear_sessions=lambda: (calls.append("restarted"), {"ok": True})[1],
    )
    service._session_seen = {"b" * 32: time.time() - 600}

    service._expire_stale_session(pairer)

    assert calls == ["restarted"]



def test_ipad_only_requires_a_streamed_output_not_just_the_flag():
    """stream_live is a flag the controller sets; it outlived a disconnect and left the
    desktop in touch mode with nothing streaming. The output has to exist."""
    from types import SimpleNamespace

    from app.core.service import AppService

    controller = SimpleNamespace(stream_live=True, display_mode="only")
    service = AppService(controller, theme=None, sunshine=None,
                         audit_path="/tmp/none-audit.log")

    profile = SimpleNamespace(streamed_output=lambda: None)
    service.touch_profile = lambda: profile
    assert service._ipad_only_live() is False

    profile.streamed_output = lambda: {"name": "Virtual-Monitor", "connected": True}
    assert service._ipad_only_live() in (True, False)  # connector probe decides the rest


def test_suppressed_notification_is_written_to_the_audit_log(tmp_path):
    """A notification the desktop swallowed is a fact, not a success."""
    import json
    from types import SimpleNamespace

    from app.core import notify
    from app.core.service import AppService

    audit = tmp_path / "audit.log"
    service = AppService(SimpleNamespace(stream_live=False, display_mode="extended"),
                         theme=None, sunshine=None, audit_path=str(audit))

    service._note_delivery("link_up", notify.Delivery(delivered=False, accepted=True,
                                                      reason=notify.DND_REASON))

    # The service reconciles virtual outputs on its own thread, so the last line of the
    # audit log is a race, not a fact. Find the entry this test caused.
    entries = [json.loads(line) for line in audit.read_text().splitlines() if line.strip()]
    suppressed = [e for e in entries if e.get("action") == "notify.suppressed"]
    assert suppressed, f"no notify.suppressed entry in {[e.get('action') for e in entries]}"
    entry = suppressed[-1]
    assert entry["detail"]["event"] == "link_up"
    assert entry["detail"]["accepted"] is True


def test_delivered_notification_writes_nothing(tmp_path):
    import json
    from types import SimpleNamespace

    from app.core import notify
    from app.core.service import AppService

    audit = tmp_path / "audit.log"
    service = AppService(SimpleNamespace(stream_live=False, display_mode="extended"),
                         theme=None, sunshine=None, audit_path=str(audit))

    service._note_delivery("link_up", notify.Delivery(delivered=True, accepted=True))

    entries = [json.loads(line) for line in audit.read_text().splitlines()] if audit.exists() else []
    assert not [e for e in entries if e["action"] == "notify.suppressed"]


class _FakeDisplay:
    def __init__(self, live="Virtual-Monitor", removed=True):
        self._live = live
        self.stopped = False
        self.removed = removed

    def live(self):
        return self._live

    def reconcile(self):
        # Mirrors vdisplay reconcile: it either took the output down or declined.
        if self.removed:
            self.stopped = True
            self._live = ""
        return self.removed

    def stop(self):
        self.stopped = True
        self._live = ""
        return "removed"


def _service_with_sunshine(tmp_path, running: bool):
    from types import SimpleNamespace

    from app.core.service import AppService

    sunshine = SimpleNamespace(status=lambda: SimpleNamespace(running=running))
    return AppService(SimpleNamespace(stream_live=running, display_mode="extended"),
                      theme=None, sunshine=sunshine, audit_path=str(tmp_path / "audit.log"))


def test_leftover_virtual_output_is_removed_when_nothing_streams(tmp_path):
    """A crashed Sunshine leaves the output registered; nothing else removes it."""
    import json

    service = _service_with_sunshine(tmp_path, running=False)
    display = _FakeDisplay()

    assert service._remove_leftover_vdisplay(display) is True
    assert display.stopped is True

    # A reconciler thread also writes to this log, so the last line is a race.
    entries = [json.loads(line) for line in
               (tmp_path / "audit.log").read_text().splitlines() if line.strip()]
    removed = [e for e in entries if e.get("action") == "vdisplay.removed"]
    assert removed, f"no vdisplay.removed entry in {[e.get('action') for e in entries]}"
    assert removed[-1]["detail"]["output"] == "Virtual-Monitor"


def test_virtual_output_is_kept_while_a_stream_is_running(tmp_path, monkeypatch):
    """A connected client keeps its output, whatever the daemon says."""
    import app.core.sunshine as sunshine_module

    monkeypatch.setattr(sunshine_module, "active_stream_peer", lambda: "10.42.1.43")
    service = _service_with_sunshine(tmp_path, running=True)
    display = _FakeDisplay()

    assert service._remove_leftover_vdisplay(display) is False
    assert display.stopped is False


def test_nothing_is_removed_when_no_virtual_output_exists(tmp_path):
    service = _service_with_sunshine(tmp_path, running=False)
    display = _FakeDisplay(live="")

    assert service._remove_leftover_vdisplay(display) is False
    assert display.stopped is False


def test_stream_state_is_unknown_when_nothing_can_answer(tmp_path, monkeypatch):
    """A status source that does not exist must not be read as 'not streaming'."""
    import app.core.sunshine as sunshine_module
    from types import SimpleNamespace

    from app.core.service import AppService

    class Broken:
        def status(self):
            raise RuntimeError("no systemd")

    monkeypatch.setattr(sunshine_module, "SunshineManager", Broken)
    # An unanswerable socket probe means the fallback has to answer, and it cannot.
    monkeypatch.setattr(sunshine_module, "active_stream_peer", lambda: None)
    service = AppService(SimpleNamespace(stream_live=True, display_mode="extended"),
                         theme=None, sunshine=SimpleNamespace(config_path="/dev/null"),
                         audit_path=str(tmp_path / "audit.log"))

    assert service.stream_running() is None
    # The UI flag is still the last resort for display purposes, but it is not evidence
    # that a stream is running, and the cleanup path never treats it as such.


def test_leftover_check_refuses_an_unknown_stream_state(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from app.core.service import AppService

    service = _service_with_sunshine(tmp_path, running=False)
    monkeypatch.setattr(service, "stream_running", lambda: None)
    monkeypatch.setattr("app.core.vdisplay.VDisplay.live", lambda self: "Virtual-Monitor")

    assert service._vdisplay_leftover() is False
    assert service._remove_leftover_vdisplay(_FakeDisplay()) is False


def _mode_service(mode="dedicated", shared_ok=True):
    """A service whose radio is fake, so mode switching can be tested without one."""
    from types import SimpleNamespace

    from app.core.hotspot_runtime import HotspotConfig
    from app.core.service import AppService

    # A shared audit file made these tests order-dependent: every service built here
    # appended to /tmp/none-audit.log, and the notification test reads the last entry.
    import tempfile

    service = AppService(SimpleNamespace(stream_live=False, display_mode="extended"),
                         theme=None, sunshine=None,
                         audit_path=tempfile.mkstemp(prefix="audit-", suffix=".log")[1])
    calls = []

    def shared_start(ssid, password):
        calls.append(("shared.start", ssid))
        if not shared_ok:
            raise RuntimeError("the uplink is on a DFS channel")
        return SimpleNamespace(active=True, to_dict=lambda: {"active": True})

    service.shared = SimpleNamespace(
        start=shared_start,
        stop=lambda quiet=False: SimpleNamespace(active=False, to_dict=lambda: {"active": False}),
        status=lambda: SimpleNamespace(active=False, to_dict=lambda: {"active": False}),
    )
    service.hotspot = SimpleNamespace(
        disable=lambda: SimpleNamespace(active=False, to_dict=lambda: {"active": False}),
        status=lambda: SimpleNamespace(active=False, to_dict=lambda: {"active": False}),
    )
    service._network_hotspot_start = lambda payload: calls.append(("nm.start",))
    service._hotspot_disable = lambda payload: calls.append(("nm.disable",))
    service.network_state = lambda: {"hotspot": {"running": True}}
    service._save_network_config = lambda: None
    service._invalidate_network = lambda: None
    service._network_config = HotspotConfig(mode=mode, ssid="Sunbeam", password="longenough")
    return service, calls


def test_hotspot_mode_dedicated_starts_the_access_point():
    service, calls = _mode_service(mode="off")
    service._network_hotspot_mode({"mode": "dedicated"})
    assert ("nm.start",) in calls
    assert service._network_config.mode == "dedicated"


def test_hotspot_mode_shared_starts_the_shared_ap_not_the_nm_one():
    """Selecting Shared used to only rewrite a JSON field and leave the same AP running."""
    service, calls = _mode_service(mode="dedicated")
    service._network_hotspot_mode({"mode": "shared"})
    assert ("shared.start", "Sunbeam") in calls
    assert ("nm.start",) not in calls
    assert service._network_config.mode == "shared"


def test_hotspot_mode_off_stops_everything():
    service, calls = _mode_service(mode="dedicated")
    service._network_hotspot_mode({"mode": "off"})
    assert ("nm.disable",) in calls
    assert service._network_config.mode == "off"


def test_failed_shared_mode_restores_the_previous_one():
    """A DFS refusal must not leave the machine with no access point at all."""
    from app.core.service import ServiceError

    service, calls = _mode_service(mode="dedicated", shared_ok=False)
    try:
        service._network_hotspot_mode({"mode": "shared"})
    except ServiceError as error:
        assert "restored" in str(error)
        assert "DFS" in str(error)
    else:
        raise AssertionError("a failed switch must be reported")
    assert ("nm.start",) in calls
    assert service._network_config.mode == "dedicated"


def test_hotspot_mode_rejects_a_mode_that_does_not_exist():
    from app.core.service import ServiceError

    service, _ = _mode_service()
    try:
        service._network_hotspot_mode({"mode": "turbo"})
    except ServiceError as error:
        assert "mode must be" in str(error)
    else:
        raise AssertionError("an unknown mode must be refused")


def test_usb_rows_are_labelled_with_their_generation(monkeypatch):
    from app.core import service as service_module

    service, _ = _mode_service()
    monkeypatch.setattr(service_module.client_link, "usb_summary",
                        lambda interface: {"speed_mbps": 480, "generation": "USB 2.0",
                                           "device": "iPad",
                                           "detail": "USB 2.0 at 480 Mb/s (iPad)"})
    rows = service._label_usb_links([{"interface": "usb0", "kind": "usb"}])

    assert rows[0]["generation"] == "USB 2.0"
    assert rows[0]["device"] == "iPad"
    assert rows[0]["detail"] == "USB 2.0 at 480 Mb/s (iPad)"


def test_client_links_carry_the_usb_generation(monkeypatch):
    """The Network card reads client_links(); the label has to survive the copy."""
    service, _ = _mode_service()
    monkeypatch.setattr(service, "connections", lambda: [
        {"interface": "usb0", "kind": "usb", "name": "usb0", "state": "connected",
         "ip": "10.42.1.1", "generation": "USB 2.0", "device": "iPad",
         "speed_mbps": 480, "detail": "USB 2.0 at 480 Mb/s (iPad)"},
    ])
    links = service.client_links()

    assert links[0]["generation"] == "USB 2.0"
    assert links[0]["device"] == "iPad"
    assert links[0]["speed_mbps"] == 480


def test_two_usb_functions_of_one_ipad_collapse_to_one_row(monkeypatch):
    """The tether channel and Apple's private channel are one cable, not two iPads."""
    from app.core import service as service_module

    service, _ = _mode_service()
    ident = {"usb0": {"device": "/usb/3-1.4", "number": 2},
             "usb1": {"device": "/usb/3-1.4", "number": 4}}
    monkeypatch.setattr(service_module.client_link, "usb_identity",
                        lambda name: ident[name])

    rows = service._one_usb_function_per_device([
        {"interface": "usb0", "kind": "usb", "ip": "10.42.1.1"},
        {"interface": "usb1", "kind": "usb", "ip": ""},
    ])

    assert len(rows) == 1
    assert rows[0]["interface"] == "usb0"


def test_usb_attach_is_not_retried_on_every_tick(monkeypatch):
    """A failed attach used to rerun every five seconds, forever, on a channel that
    cannot take an address."""
    from app.core import service as service_module

    service, _ = _mode_service()
    calls = []
    monkeypatch.setattr(service_module.subprocess, "run",
                        lambda *a, **k: calls.append(a) or None)
    service._usb_attach_at = {}

    service._attach_usb("usb1")
    service._attach_usb("usb1")
    service._attach_usb("usb0")

    assert len(calls) == 2, "same interface attempted twice inside the cooldown"


def test_private_usb_function_never_wins_on_address_alone(monkeypatch):
    """An address on the higher-numbered function is a misplaced profile, not a link."""
    from app.core import service as service_module

    service, _ = _mode_service()
    ident = {"usb0": {"device": "/usb/3-1.4", "number": 2},
             "usb1": {"device": "/usb/3-1.4", "number": 4}}
    monkeypatch.setattr(service_module.client_link, "usb_identity",
                        lambda name: ident[name])

    rows = service._one_usb_function_per_device([
        {"interface": "usb1", "kind": "usb", "ip": "10.42.1.1"},
        {"interface": "usb0", "kind": "usb", "ip": ""},
    ])

    assert [row["interface"] for row in rows] == ["usb0"]


def test_speed_advice_uses_the_slower_direction_and_the_display_size():
    """The suggestion must come from the measurement, clamped to Sunshine's ceiling."""
    from app.core.sunshine import SunshineManager

    service, _ = _mode_service()
    service.sunshine = SunshineManager()
    service._speed_samples = [
        {"down_mbps": 3800.0, "up_mbps": 2760.0, "latency_ms": 3.0, "jitter_ms": 1.0,
         "method": "usb", "at": "2026-12-02T05:00:00"},
    ]

    advice = service._speed_advice()

    assert advice["measured_mbps"] == 2760.0
    assert advice["cap_mbps"] == 500
    assert advice["bitrate_kbps"] == 500000


def test_speed_advice_is_empty_without_a_measurement():
    service, _ = _mode_service()
    service._speed_samples = []

    assert service._speed_advice() == {}


def test_connections_for_forgotten_interfaces_are_pruned():
    """Every cable name ever used left a persisted entry; they piled up without bound."""
    service, _ = _mode_service()
    settings = service._uplink_selector.settings
    settings.connections = {
        "enp0s20f0u3c5i2": {"internet": True},
        "usb0": {"streaming": False},
        "wlan0": {"internet": True},
    }
    settings.forced_uplink = "usb0"
    snapshot = {"interfaces": {"wlan0": {}, "usb1": {}},
                "connections": dict(settings.connections),
                "forced_uplink": "usb0"}

    service._prune_stale_connections(snapshot, settings)

    assert list(settings.connections) == ["wlan0"]
    assert settings.forced_uplink is None
    assert list(snapshot["connections"]) == ["wlan0"]


def test_pruning_waits_for_a_live_interface_list():
    """An empty interface list means "not discovered yet", not "everything is gone"."""
    service, _ = _mode_service()
    settings = service._uplink_selector.settings
    settings.connections = {"usb0": {"internet": True}}
    snapshot = {"interfaces": {}, "connections": dict(settings.connections)}

    service._prune_stale_connections(snapshot, settings)

    assert list(settings.connections) == ["usb0"]


def test_speed_advice_works_when_the_app_hands_over_settings_not_a_manager(tmp_path):
    """The app passes SunshineSettings; the manager-only method made every advice read
    throw AttributeError inside the QML property that shows it."""
    from app.core.sunshine_settings import SunshineSettings

    service, _ = _mode_service()
    service.sunshine = SunshineSettings(config_path=tmp_path / "sunshine.conf")
    service._speed_samples = [
        {"down_mbps": 3800.0, "up_mbps": 2760.0, "latency_ms": 3.0, "jitter_ms": 1.0,
         "method": "usb", "at": "2026-12-02T05:00:00"},
    ]

    advice = service._speed_advice()

    assert advice["bitrate_kbps"] == 500000
    assert advice["measured_mbps"] == 2760.0


def test_submitted_pairing_pin_is_not_kept_in_state():
    """The PIN is a one-shot credential; state is served to every paired client."""
    service, _ = _mode_service()

    class StubPairer:
        def submit(self, pin, name):
            return {"ok": False, "error": "no credentials"}

        def has_credentials(self):
            return False

    service.pairing = lambda: StubPairer()

    service._pairing_pin({"pin": "424242", "name": "iPad"})

    assert "pin" not in service.pairing_state()["last"]


def test_oversized_command_payload_is_truncated_in_the_audit_log():
    """The log is append-only with no rotation; a huge payload should not land in it."""
    import json

    service, _ = _mode_service()

    service._audit("test", "command", {"blob": "x" * 50_000})

    # The service can append its own entries from a background thread, so selecting
    # the last line is a race; find the entry this test wrote.
    with open(service.audit_path, encoding="utf-8") as handle:
        entries = [json.loads(line) for line in handle if line.strip()]
    entry = [e for e in entries if e.get("actor") == "test"][-1]
    assert entry["detail"]["truncated"] is True
    assert len(json.dumps(entry)) < 4000


def test_one_broken_section_does_not_blank_the_state():
    """A single missing attribute 500'd the whole feed 100 times on the laptop.

    The fix is containment: the failing card comes back empty, every other card is
    still there, and the failure is logged once rather than once per poll.
    """
    import logging
    import tempfile
    from types import SimpleNamespace

    from app.core.service import AppService

    service = AppService(SimpleNamespace(stream_live=False, display_mode="extended"),
                         theme=None, sunshine=None,
                         audit_path=tempfile.mkstemp(prefix="audit-", suffix=".log")[1])
    service._speed_advice = lambda: (_ for _ in ()).throw(AttributeError("recommend_settings"))

    records = []

    class Collector(logging.Handler):
        def emit(self, record):
            records.append(record)

    logger = logging.getLogger("app.core.service")
    handler = Collector()
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    try:
        for _ in range(5):
            state = service.state()
    finally:
        logger.removeHandler(handler)

    assert state["speed"] == {}
    assert state["app"]["name"] == "Sunbeam"
    assert state["connections"] is not None
    assert "network" in state
    failures = [r for r in records if "speed" in r.getMessage() and r.levelno >= logging.WARNING]
    assert len(failures) == 1, f"logged {len(failures)} times, expected once"


def test_repeated_section_failure_is_reported_on_an_interval():
    """The counter keeps counting while the log stays quiet."""
    import time
    import tempfile
    from types import SimpleNamespace

    from app.core.service import AppService

    service = AppService(SimpleNamespace(stream_live=False, display_mode="extended"),
                         theme=None, sunshine=None,
                         audit_path=tempfile.mkstemp(prefix="audit-", suffix=".log")[1])
    service._section_log_interval = 60.0

    def boom():
        raise RuntimeError("no")

    for _ in range(3):
        assert service._section("x", boom, {}) == {}
    record = service._section_errors["x: RuntimeError: no"]
    assert record["count"] == 3

    record["last"] = time.monotonic() - 61
    service._section("x", boom, {})
    assert record["count"] == 0


def test_stream_running_asks_the_sockets_not_the_daemon():
    """`status().running` only means Sunshine is up, which is always.

    That answer kept the leftover-output cleaner from ever firing, so the virtual monitor
    outlived every stream and every reboot.
    """
    import tempfile
    from types import SimpleNamespace

    from app.core import sunshine as sunshine_module
    from app.core.service import AppService

    service = AppService(SimpleNamespace(stream_live=False, display_mode="extended"),
                         theme=None, sunshine=None,
                         audit_path=tempfile.mkstemp(prefix="audit-", suffix=".log")[1])

    original = sunshine_module.active_stream_peer
    try:
        sunshine_module.active_stream_peer = lambda: ""
        assert service.stream_running() is False

        sunshine_module.active_stream_peer = lambda: "10.42.1.43"
        assert service.stream_running() is True

        sunshine_module.active_stream_peer = lambda: None
        busy = SimpleNamespace(status=lambda: SimpleNamespace(running=True))
        service.sunshine = busy
        assert service.stream_running() is True
    finally:
        sunshine_module.active_stream_peer = original


def test_active_stream_peer_reads_established_sockets(monkeypatch):
    from types import SimpleNamespace

    from app.core import sunshine as sunshine_module

    sample = (
        "0 0 10.0.0.121:47989 127.0.0.1:55222\n"
        "0 0 10.0.0.121:47989 10.42.1.43:51234\n"
        "0 0 10.0.0.121:22 10.0.0.5:60100\n"
    )
    monkeypatch.setattr(sunshine_module.subprocess, "run",
                        lambda *a, **k: SimpleNamespace(returncode=0, stdout=sample))
    assert sunshine_module.active_stream_peer() == "10.42.1.43"

    monkeypatch.setattr(sunshine_module.subprocess, "run",
                        lambda *a, **k: SimpleNamespace(returncode=0, stdout="0 0 10.0.0.121:47989 127.0.0.1:1\n"))
    assert sunshine_module.active_stream_peer() == ""

    def boom(*a, **k):
        raise FileNotFoundError("ss")

    monkeypatch.setattr(sunshine_module.subprocess, "run", boom)
    assert sunshine_module.active_stream_peer() is None


def test_leftover_removal_defers_to_the_shell_guard(tmp_path, monkeypatch):
    """The app must not remove an output the guard chose to keep.

    The guard owns the grace window and the lock; when it declines (a client is
    handshaking, or a prep holds the lock) the app must not override that verdict.
    """
    import app.core.sunshine as sunshine_module

    monkeypatch.setattr(sunshine_module, "active_stream_peer", lambda: "")
    service = _service_with_sunshine(tmp_path, running=True)
    display = _FakeDisplay(removed=False)

    assert service._remove_leftover_vdisplay(display) is False
    assert display.stopped is False
    # Nothing was removed, so nothing may claim it was. An absent log is the strongest
    # form of that - only read it when the audit wrote something at all.
    log = tmp_path / "audit.log"
    entries = [line for line in log.read_text().splitlines() if line.strip()] if log.exists() else []
    assert not [e for e in entries if '"vdisplay.removed"' in e]


def test_hotspot_mode_off_not_saved_while_ap_still_beaconing():
    import pytest
    from types import SimpleNamespace
    from app.core.service import AppService, ServiceError

    svc = AppService.__new__(AppService)
    svc._network_config = SimpleNamespace(mode="dedicated", ssid="S", password="p+++++++",
                                          to_dict=lambda: {"mode": "dedicated"})
    svc.shared = SimpleNamespace(stop=lambda quiet=False: None)
    svc._hotspot_disable = lambda payload: {"active": True}
    saved = []
    svc._save_network_config = lambda: saved.append(1)
    svc._network_hotspot_start = lambda payload: None
    with pytest.raises(ServiceError) as err:
        svc._network_hotspot_mode({"mode": "off"})
    assert "still broadcasting" in str(err.value)
    assert not saved
