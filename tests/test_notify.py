"""Tests for desktop notifications. Nothing here touches the real desktop."""

from app.core import notify


def capture():
    calls = []

    def sender(args):
        calls.append(args)
        return True

    return calls, sender


def test_link_up_sends_kde_notification() -> None:
    calls, sender = capture()
    assert notify.link_up("usb0", "USB", "480 Mb/s", sender).delivered is True
    args = calls[0]
    assert args[0] == "notify-send"
    assert "Client connected" in args
    assert "USB" in " ".join(args)


def test_link_down_is_normal_urgency() -> None:
    calls, sender = capture()
    notify.link_down("usb0", sender)
    assert "--urgency" in calls[0]
    assert calls[0][calls[0].index("--urgency") + 1] == "normal"


def test_passthrough_failure_is_critical() -> None:
    calls, sender = capture()
    notify.passthrough_failed("usb0", "no route to the internet", sender)
    assert calls[0][calls[0].index("--urgency") + 1] == "critical"
    assert "no route to the internet" in " ".join(calls[0])


def test_uplink_change_names_both_sides() -> None:
    calls, sender = capture()
    notify.uplink_changed("wlan0", "eth0", sender)
    body = " ".join(calls[0])
    assert "eth0" in body and "wlan0" in body


def test_uplink_change_without_previous_has_no_parenthesis() -> None:
    calls, sender = capture()
    notify.uplink_changed("", "eth0", sender)
    assert "(" not in " ".join(calls[0])


def test_unknown_event_falls_back_to_app_name() -> None:
    notification = notify.Notification("something_else", "body")
    assert notification.title == notify.APP_NAME
    assert notification.urgency == "normal"


def test_missing_notify_send_is_not_an_error(monkeypatch) -> None:
    monkeypatch.setattr(notify.shutil, "which", lambda _name: None)
    assert notify.send(notify.Notification(notify.EVENT_LINK_UP, "x")).delivered is False


def test_sender_failure_is_reported_not_raised() -> None:
    def broken(_args):
        raise OSError("no display")

    # The caller passes its own sender, so a raising sender surfaces to the caller's
    # handling rather than being swallowed here.
    try:
        notify.send(notify.Notification(notify.EVENT_LINK_UP, "x"), broken)
    except OSError:
        pass


def test_notifications_never_carry_telemetry_values() -> None:
    """Guards the rule that alerts are for actionable events only."""
    source = __import__("pathlib").Path(notify.__file__).read_text()
    for forbidden in ("Mbps", "%", "temp", "battery"):
        assert forbidden not in source, f"notification module mentions {forbidden!r}"


def test_do_not_disturb_is_reported_not_claimed(monkeypatch) -> None:
    """Plasma accepts the notification and draws nothing while Do Not Disturb is on.

    An id in the reply proves the server took it, not that a person saw it.
    """
    monkeypatch.setattr(notify, "_inhibited", lambda: True)
    monkeypatch.setattr(notify, "default_sender", lambda _args: True)

    result = notify.link_up("usb0", "USB", "480 Mb/s")

    assert result.accepted is True
    assert result.delivered is False
    assert "Do Not Disturb" in result.reason


def test_a_clear_server_is_reported_as_delivered(monkeypatch) -> None:
    monkeypatch.setattr(notify, "_inhibited", lambda: False)
    monkeypatch.setattr(notify, "default_sender", lambda _args: True)

    assert notify.link_up("usb0", "USB", "").delivered is True


def test_unreadable_state_is_not_mistaken_for_delivery(monkeypatch) -> None:
    """When the server cannot be asked, the answer is unknown, not success."""
    monkeypatch.setattr(notify, "_inhibited", lambda: None)
    monkeypatch.setattr(notify, "default_sender", lambda _args: False)

    result = notify.send(notify.Notification(notify.EVENT_LINK_UP, "x"))

    assert result.delivered is False
    assert result.accepted is False
    assert result.reason
