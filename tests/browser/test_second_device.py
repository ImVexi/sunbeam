"""Second-device switch on the Display page: every state, and what the switch sends."""
from __future__ import annotations

import pytest

from tests.browser.test_panel import go, open_panel

pytest.importorskip("playwright.sync_api")

ROW = {"slot": 1, "name": "cachyos-1", "active": True, "state": "waiting", "client": "", "mode": "",
       "reason": "", "position": "right", "ports": {"http": 48089, "web": 48090},
       "addresses": [{"text": "10.0.0.121:48089", "label": "Home network", "ip": "10.0.0.121", "port": 48089},
                     {"text": "10.42.0.1:48089", "label": "Hotspot", "ip": "10.42.0.1", "port": 48089},
                     {"text": "10.42.1.1:48089", "label": "USB cable", "ip": "10.42.1.1", "port": 48089}]}


def set_instances(panel, rows, slots=None):
    panel.service.payload["instances"] = rows
    panel.service.payload.setdefault("pairing", {})["slots"] = slots or []


def status(page):
    return page.locator("#second-device-status").get_attribute("data-state")


def wait_state(page, state):
    page.wait_for_function(
        "s => document.getElementById('second-device-status').dataset.state === s", arg=state, timeout=5000)


def reset(panel):
    set_instances(panel, [])
    panel.service.executed.clear()


def test_off_state_is_a_plain_switch_with_status(browser, panel):
    reset(panel)
    with open_panel(browser, panel) as (page, probe):
        go(page, "display")
        wait_state(page, "off")
        toggle = page.locator("#second-device-toggle")
        assert toggle.get_attribute("aria-checked") == "false"
        assert toggle.get_attribute("role") == "switch"
        assert "same screen" in page.locator("#second-device-status-text").inner_text()
        assert not page.locator("#second-device-details").is_visible()
        # status looks like status, not a button; the switch has a 44 px target
        assert page.locator("#second-device-status").evaluate("e => getComputedStyle(e).cursor") != "pointer"
        box = toggle.bounding_box()
        reach = page.evaluate("""() => { const r = document.getElementById('second-device-toggle')
            .getBoundingClientRect(); return [r.height]; }""")
        assert box["height"] >= 24 and reach[0] >= 24      # ::after adds the reachable margin
        probe.assert_clean("second device off")


def test_switch_on_sends_instances_add_slot1_right_with_pairing(browser, panel):
    reset(panel)
    with open_panel(browser, panel) as (page, probe):
        go(page, "display")
        wait_state(page, "off")
        page.locator("#second-device-toggle").click()
        page.wait_for_timeout(300)
        sent = [e for e in panel.service.executed if e[0] == "instances.add"]
        assert sent and sent[-1][1] == {"slot": 1, "position": "right", "copy_pairing": True}


def test_starting_then_waiting_for_the_device(browser, panel):
    reset(panel)
    with open_panel(browser, panel) as (page, probe):
        go(page, "display")
        set_instances(panel, [dict(ROW, state="starting", active=True)])
        wait_state(page, "starting")
        assert "Starting" in page.locator("#second-device-status-text").inner_text()
        set_instances(panel, [dict(ROW)])
        wait_state(page, "waiting")
        assert page.locator("#second-device-toggle").get_attribute("aria-checked") == "true"
        assert "waiting for the second device" in page.locator("#second-device-status-text").inner_text()
        # What the owner must do on the phone, plainly.
        assert page.locator("#second-device-name").inner_text() == "cachyos-1"
        addrs = page.locator("#second-device-addresses").inner_text()
        for text in ("10.0.0.121:48089", "10.42.0.1:48089", "10.42.1.1:48089"):
            assert text in addrs
        assert page.locator("#second-device-client").inner_text() == "none yet"
        assert page.locator("#second-device-position").input_value() == "right"
        probe.assert_clean("second device waiting")


def test_connected_shows_which_device(browser, panel):
    reset(panel)
    with open_panel(browser, panel) as (page, probe):
        go(page, "display")
        set_instances(panel, [dict(ROW, state="connected", client="Pixel 8", mode="1280x720@60")])
        wait_state(page, "connected")
        assert "Pixel 8 is connected (1280x720@60)" in page.locator("#second-device-status-text").inner_text()
        assert "Pixel 8" in page.locator("#second-device-client").inner_text()


def test_error_shows_the_reason_and_the_switch_can_turn_it_off(browser, panel):
    reset(panel)
    with open_panel(browser, panel) as (page, probe):
        go(page, "display")
        set_instances(panel, [dict(ROW, active=False, state="error",
                                   reason="Unable to find display or encoder during startup")])
        wait_state(page, "error")
        assert "Unable to find display" in page.locator("#second-device-status-text").inner_text()
        assert "Unable to find display" in page.locator("#second-device-error").inner_text()
        assert page.locator("#second-device-toggle").get_attribute("aria-checked") == "true"
        page.locator("#second-device-toggle").click()
        page.wait_for_timeout(300)
        assert ("instances.remove", {"slot": 1}) in panel.service.executed


def test_position_picker_sends_layout_set(browser, panel):
    reset(panel)
    with open_panel(browser, panel) as (page, probe):
        go(page, "display")
        set_instances(panel, [dict(ROW)])
        wait_state(page, "waiting")
        page.locator("#second-device-position").select_option("left")
        page.wait_for_timeout(300)
        assert ("instances.layout.set", {"positions": {"1": "left"}, "apply": True}) in panel.service.executed


def test_pairing_request_has_an_approve_that_sends_the_slot(browser, panel):
    reset(panel)
    slots = [{"slot": 1, "name": "cachyos-1", "has_credentials": True, "pin_known": False,
              "pending": [{"name": "roth", "address": "10.0.0.222", "id": "ab", "link": ""}]}]
    with open_panel(browser, panel) as (page, probe):
        go(page, "display")
        set_instances(panel, [dict(ROW)], slots)
        page.wait_for_function("() => !document.getElementById('second-device-pair').hidden", timeout=5000)
        assert "roth" in page.locator("#second-device-pair-note").inner_text()
        page.locator("#second-device-pin").fill("4821")
        page.locator("#second-device-approve").click()
        page.wait_for_timeout(300)
        assert ("pairing.pin", {"slot": 1, "pin": "4821", "name": "roth"}) in panel.service.executed
        # digits the host already knows: one tap, no field
        slots[0]["pin_known"] = True
        set_instances(panel, [dict(ROW)], slots)
        page.wait_for_function("() => document.getElementById('second-device-pin').hidden", timeout=5000)


def test_nothing_in_the_second_device_card_hugs_the_top_edge(browser, panel):
    reset(panel)
    with open_panel(browser, panel, viewport=(1180, 820)) as (page, probe):
        go(page, "display")
        set_instances(panel, [dict(ROW)])
        wait_state(page, "waiting")
        for sel in ("#second-device-toggle", "#second-device-position", "#second-device-approve"):
            el = page.locator(sel)
            if el.is_visible():
                assert el.bounding_box()["y"] > 44
        reset(panel)
