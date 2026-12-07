"""Display-topology browser tests: real geometry, drag-to-arrange, narrow layouts.

The fake backend serves the four testdata snapshots in ``tests/testdata/topology``
(panel only, panel + one virtual, panel + two virtuals left/right, panel off) and
answers the layout commands itself, so a drag can be exercised end to end without
touching the owner's compositor.
"""

from __future__ import annotations

import contextlib
import copy
import json
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api",
                    reason="Playwright is installed only in the browser venv")

from tests.browser.test_panel import (  # noqa: E402
    SHOTS, assert_no_refresh_controls, go, open_panel, build_state,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "testdata" / "topology"


def load(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


@contextlib.contextmanager
def scenario(panel, displays: dict, instances=None):
    """Swap the fake snapshot for one scenario, then put the old one back."""
    service = panel.service
    original = copy.deepcopy(service.payload)
    original_layout = service.layout_result
    original_executed = list(service.executed)
    try:
        service.payload["displays"] = copy.deepcopy(displays)
        if instances is not None:
            service.payload["instances"] = copy.deepcopy(instances)
        panel.server._invalidate_state()  # the server caches /api/state for a moment
        yield service
    finally:
        service.payload = original
        service.layout_result = original_layout
        service.executed = original_executed
        panel.server._invalidate_state()


def dashboard(page):
    link = page.locator('.nav-link[data-page="dashboard"]')
    box = link.bounding_box()
    if not box or box["x"] + box["width"] <= 0 or box["x"] >= page.viewport_size["width"]:
        toggle = page.locator("#nav-toggle")
        if toggle.is_visible():
            toggle.click()
    go(page, "dashboard")
    narrow = page.viewport_size["width"] < 700
    page.wait_for_selector("#dash-display-list .dash-display-card" if narrow
                           else "#dash-svg .dash-display", timeout=5000)
    page.wait_for_timeout(250)


def rect(page, name):
    return page.locator(f'.dash-display[data-output="{name}"]').bounding_box()


def test_display_geometry_matches_the_snapshot(browser, panel):
    with scenario(panel, load("panel-two-virtuals")):
        with open_panel(browser, panel) as (page, probe):
            dashboard(page)
            boxes = {row.get_attribute("data-output"): row.bounding_box()
                     for row in page.locator(".dash-display").all()}
            assert set(boxes) == {"eDP-1", "Virtual-Monitor", "Virtual-Monitor-2"}
            # Real left/right order from kscreen: left virtual, panel, right virtual.
            assert boxes["Virtual-Monitor"]["x"] < boxes["eDP-1"]["x"]
            assert boxes["eDP-1"]["x"] < boxes["Virtual-Monitor-2"]["x"]
            # To scale: the two virtuals are the same width, the panel is narrower.
            assert abs(boxes["Virtual-Monitor"]["width"] -
                       boxes["Virtual-Monitor-2"]["width"]) < 2
            assert boxes["eDP-1"]["width"] < boxes["Virtual-Monitor"]["width"]
            table = page.locator("#dash-table-body").inner_text()
            assert "display · panel" in table and "display · virtual" in table
            # The table is a real table with its own horizontal scroller.
            assert page.locator("#dash-table-body tr").count() >= 3
            assert page.evaluate(
                "() => document.documentElement.scrollWidth <= "
                "window.innerWidth + 1")
            probe.assert_clean("displays geometry")


def test_drag_moves_a_virtual_display_and_reports_success(browser, panel):
    with scenario(panel, load("panel-one-virtual")) as service:
        service.layout_result = {"applied": True, "reason": ""}
        with open_panel(browser, panel) as (page, probe):
            dashboard(page)
            panel_box = rect(page, "eDP-1")
            target = rect(page, "Virtual-Monitor")
            page.mouse.move(target["x"] + target["width"] / 2,
                            target["y"] + target["height"] / 2)
            page.mouse.down()
            page.mouse.move(panel_box["x"] - 60, panel_box["y"] + panel_box["height"] / 2,
                            steps=8)
            # The snap ghost and its label appear while the pointer is down.
            assert page.locator("#dash-snap .dash-snap-ghost").count() >= 1
            assert "left of the laptop screen" in page.locator("#dash-snap").text_content()
            page.mouse.up()

            page.locator("#dash-notice").wait_for(state="visible", timeout=5000)
            page.wait_for_function(
                "() => document.getElementById('dash-notice').innerText.includes('KWin accepted')",
                timeout=5000)
            commands = [name for name, _ in service.executed]
            assert "displays.layout.set" in commands
            sent = [payload for name, payload in service.executed
                    if name == "displays.layout.set"][-1]
            assert sent["positions"] == {"Virtual-Monitor": "left"}
            assert sent["apply"] is True
            # The optimistic drawing puts the virtual left of the panel immediately.
            assert rect(page, "Virtual-Monitor")["x"] < rect(page, "eDP-1")["x"]
            probe.assert_clean("drag success")


def test_drag_refusal_is_shown_and_reverted(browser, panel):
    with scenario(panel, load("panel-one-virtual")) as service:
        service.layout_result = {"applied": False,
                                 "reason": "KWin rejected the layout: mode not found"}
        with open_panel(browser, panel) as (page, probe):
            dashboard(page)
            before = rect(page, "Virtual-Monitor")
            panel_box = rect(page, "eDP-1")
            page.mouse.move(before["x"] + before["width"] / 2,
                            before["y"] + before["height"] / 2)
            page.mouse.down()
            page.mouse.move(panel_box["x"] - 60, panel_box["y"] + panel_box["height"] / 2,
                            steps=8)
            page.mouse.up()
            page.wait_for_function(
                "() => { const el = document.getElementById('dash-notice');"
                " return el && !el.hidden && /Not moved/.test(el.textContent); }",
                timeout=5000)
            notice = page.locator("#dash-notice").inner_text()
            assert "Not moved" in notice
            assert "mode not found" in notice
            # Back to the snapshot geometry, not the optimistic plan.
            page.wait_for_function(
                "([name, x]) => { const el = document.querySelector("
                "`.dash-display[data-output=\"${name}\"]`);"
                " return el && Math.abs(el.getBoundingClientRect().x - x) < 2; }",
                arg=["Virtual-Monitor", before["x"]], timeout=5000)
            probe.assert_clean("drag refused")


def test_arrow_keys_are_the_keyboard_alternative(browser, panel):
    with scenario(panel, load("panel-one-virtual")) as service:
        service.layout_result = {"applied": True, "reason": ""}
        with open_panel(browser, panel) as (page, probe):
            dashboard(page)
            display = page.locator('.dash-display[data-output="Virtual-Monitor"]')
            display.focus()
            page.keyboard.press("ArrowLeft")
            page.wait_for_timeout(300)
            sent = [payload for name, payload in service.executed
                    if name == "displays.layout.set"]
            assert sent and sent[-1]["positions"] == {"Virtual-Monitor": "left"}
            # Focus stays on the output so repeated arrows still work.
            assert page.evaluate(
                "() => document.activeElement.dataset.output === 'Virtual-Monitor'")
            probe.assert_clean("keyboard arrange")


def test_slot_instance_drags_through_the_instance_command(browser, panel):
    with scenario(panel, load("panel-two-virtuals"), instances=[
        {"slot": "left", "state": "running", "port": 47990},
        {"slot": "right", "state": "running", "port": 47991},
    ]) as service:
        service.layout_result = {"applied": True, "reason": ""}
        with open_panel(browser, panel) as (page, probe):
            dashboard(page)
            source = rect(page, "Virtual-Monitor")
            target = rect(page, "Virtual-Monitor-2")
            page.mouse.move(source["x"] + source["width"] / 2,
                            source["y"] + source["height"] / 2)
            page.mouse.down()
            page.mouse.move(target["x"] + target["width"] / 2,
                            target["y"] + target["height"] / 2, steps=8)
            page.mouse.up()
            page.wait_for_timeout(400)
            sent = [(name, payload) for name, payload in service.executed
                    if name.endswith("layout.set")]
            assert sent, "the drag did not reach a layout command"
            name, payload = sent[-1]
            assert name == "instances.layout.set"
            assert payload["positions"] == {"left": "right"}
            probe.assert_clean("instance drag")


def test_panel_off_disables_arranging_and_says_why(browser, panel):
    with scenario(panel, load("panel-off")):
        with open_panel(browser, panel) as (page, probe):
            dashboard(page)
            note = page.locator("#dash-arrange-note").inner_text()
            assert "panel is off" in note
            assert page.locator(".dash-display.is-draggable").count() == 0
            buttons = page.locator("#dash-display-list button[data-side]")
            assert buttons.count() >= 1
            for i in range(buttons.count()):
                assert buttons.nth(i).is_disabled()
            # A drag attempt must not send anything.
            panel_box = rect(page, "eDP-1")
            page.mouse.move(panel_box["x"] + 20, panel_box["y"] + 20)
            page.mouse.down()
            page.mouse.move(panel_box["x"] + 200, panel_box["y"] + 100, steps=5)
            page.mouse.up()
            assert not [name for name, _ in panel.service.executed
                        if name.endswith("layout.set")]
            probe.assert_clean("panel off")


def test_phone_shows_the_display_cards_and_a_usable_table(browser, panel):
    with scenario(panel, load("panel-one-virtual")):
        with open_panel(browser, panel, viewport=(390, 844)) as (page, probe):
            dashboard(page)
            assert not page.locator("#dash-map").is_visible()
            cards = page.locator("#dash-display-list .dash-display-card")
            assert cards.count() == 2
            assert "eDP-1" in cards.nth(0).inner_text()
            # The layout buttons are present and enabled on a running virtual display.
            assert page.locator("#dash-display-list button[data-side='left']:enabled").count() == 1
            assert page.evaluate(
                "() => document.documentElement.scrollWidth <= window.innerWidth + 1")
            probe.assert_clean("phone displays")


def test_reduced_motion_stops_the_canvas(browser, panel):
    with scenario(panel, load("panel-one-virtual")):
        context = browser.new_context(viewport={"width": 1440, "height": 900},
                                      color_scheme="dark", reduced_motion="reduce")
        page = context.new_page()
        try:
            page.goto(f"http://127.0.0.1:8799/", wait_until="domcontentloaded")
            page.locator("#app").wait_for(state="visible", timeout=15000)
            page.wait_for_function("() => Boolean(window.Sunbeam && Sunbeam.parts.state)",
                                   timeout=15000)
            go(page, "dashboard")
            page.wait_for_selector("#dash-svg .dash-display", timeout=5000)
            assert page.evaluate("() => Sunbeam.parts.dashMotion") is False
            assert page.evaluate(
                "() => getComputedStyle(document.querySelector('.dash-node')).animationName") \
                in ("none", "")
            # The user can still opt back in from the switch.
            page.locator("#dash-motion").check()
            assert page.evaluate("() => Sunbeam.parts.dashMotion") is True
        finally:
            context.close()


@pytest.mark.parametrize("viewport,scheme,fixture,stem", [
    ((1440, 900), "dark", "panel-two-virtuals", "topo-desktop-dark"),
    ((1440, 900), "light", "panel-two-virtuals", "topo-desktop-light"),
    ((1180, 820), "dark", "panel-one-virtual", "topo-ipad-dark"),
    ((1180, 820), "light", "panel-one-virtual", "topo-ipad-light"),
    ((390, 844), "dark", "panel-one-virtual", "topo-phone-dark"),
    ((390, 844), "light", "panel-one-virtual", "topo-phone-light"),
])
def test_topology_screenshots(browser, panel, viewport, scheme, fixture, stem):
    from app.core.theme import DARK, LIGHT

    palette = dict(DARK if scheme == "dark" else LIGHT)
    SHOTS.mkdir(parents=True, exist_ok=True)
    with scenario(panel, load(fixture)) as service:
        service.payload["theme"] = {
            "active": {"id": scheme, "name": scheme.title(), "radius": 12,
                       "dark": scheme == "dark", **palette},
            "available": [], "selection": scheme,
        }
        panel.server._invalidate_state()
        with open_panel(browser, panel, viewport=viewport,
                        color_scheme=scheme) as (page, probe):
            page.wait_for_function(
                "bg => getComputedStyle(document.documentElement)"
                ".getPropertyValue('--bg').trim() === bg", arg=palette["bg"], timeout=5000)
            dashboard(page)
            # Grow the viewport until the whole dashboard fits, so the screenshot
            # shows the table instead of the fold.
            for _ in range(4):
                need = page.evaluate(
                    "() => document.querySelector('.pages').scrollHeight")
                if need <= viewport[1]:
                    break
                page.set_viewport_size({"width": viewport[0],
                                        "height": min(2400, need + 8)})
                page.wait_for_timeout(200)
            page.wait_for_timeout(500)
            page.screenshot(path=str(SHOTS / f"{stem}.png"), full_page=True)
            assert_no_refresh_controls(page, stem)
            probe.assert_clean(stem)


def test_touch_on_a_draggable_screen_does_not_scroll_the_page(browser, panel):
    """iPad: a finger on a draggable screen must start a drag, not a page scroll."""
    with scenario(panel, load("panel-one-virtual")):
        with open_panel(browser, panel) as (page, probe):
            dashboard(page)
            result = page.evaluate("""() => {
                const g = document.querySelector('.dash-display.is-draggable');
                const plain = document.querySelector('.dash-display:not(.is-draggable)');
                const fire = el => {
                  const ev = new Event('touchstart', { bubbles: true, cancelable: true });
                  el.dispatchEvent(ev);
                  return ev.defaultPrevented;
                };
                return { action: getComputedStyle(g).touchAction,
                         claimed: fire(g), other: plain ? fire(plain) : false };
            }""")
            assert result["action"] == "none"
            assert result["claimed"] is True
            assert result["other"] is False
            probe.assert_clean("touch drag")


def test_pairing_page_carries_a_pin_field_for_the_second_host(browser, panel):
    """A request aimed at the second host is approved where the user sees it."""
    with scenario(panel, load("panel-one-virtual")):
        with open_panel(browser, panel) as (page, probe):
            page.evaluate("() => Sunbeam.parts.navigateTo('pairing')")
            page.wait_for_timeout(400)
            field = page.locator("#pair-second-pin")
            assert field.count() == 1
            assert page.locator("#pair-second-card").is_hidden()
            probe.assert_clean("second host pair field")
