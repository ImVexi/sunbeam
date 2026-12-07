"""The five-view panel: floating dock, merged pages, bottom sheets, grouped temperatures."""
from __future__ import annotations

import contextlib
import copy

import pytest

from tests.browser.test_panel import VIEW_OF, go, open_panel

pytest.importorskip("playwright.sync_api")

DOCK = ["live", "display", "network", "devices", "more"]
SIZES = [(1180, 820), (820, 1180), (390, 844)]


@contextlib.contextmanager
def payload_patch(panel, mutate):
    """Change the fake snapshot for one test and put the original back."""
    original = copy.deepcopy(panel.service.payload)
    try:
        mutate(panel.service.payload)
        panel.server._invalidate_state()
        yield
    finally:
        panel.service.payload = original
        panel.server._invalidate_state()


def test_dock_is_the_only_navigation_with_five_items(browser, panel):
    with open_panel(browser, panel) as (page, probe):
        assert page.locator("#sidebar, #nav-toggle, .sidebar, .nav-section").count() == 0
        items = page.locator("#tab-bar .tab-btn")
        assert items.count() == 5
        assert [items.nth(i).get_attribute("data-page") for i in range(5)] == DOCK
        assert [items.nth(i).inner_text().strip() for i in range(5)] == \
            ["Live", "Display", "Network", "Devices", "More"]
        # One view is shown, and only its dock item is current.
        assert page.locator(".view.active").count() == 1
        for name in DOCK:
            page.locator(f'#tab-bar [data-page="{name}"]').click()
            page.locator(f"#view-{name}.active").wait_for(state="visible", timeout=3000)
            assert page.locator("#tab-bar .tab-btn.active").get_attribute("data-page") == name
            assert page.locator("#tab-bar .tab-btn[aria-current='page']").count() == 1
            assert page.locator("#page-title").inner_text().strip().lower() == name
        probe.assert_clean("dock")


@pytest.mark.parametrize("size", SIZES, ids=["ipad-landscape", "ipad-portrait", "phone"])
def test_dock_fits_every_width_and_clears_the_content(browser, panel, size):
    with open_panel(browser, panel, viewport=size) as (page, probe):
        for name in DOCK:
            page.locator(f'#tab-bar [data-page="{name}"]').click()
            page.wait_for_timeout(120)
            m = page.evaluate("""() => {
                const r = e => e.getBoundingClientRect();
                const dock = r(document.getElementById('tab-bar'));
                const items = [...document.querySelectorAll('#tab-bar .tab-btn')].map(r);
                const scroller = document.getElementById('pages');
                const pad = parseFloat(getComputedStyle(document.querySelector('.view.active')).paddingBottom);
                const label = document.querySelector('#tab-bar .dock-label');
                return {
                  inside: dock.left >= 0 && dock.right <= innerWidth && dock.bottom <= innerHeight,
                  inset: innerHeight - dock.bottom,
                  centered: Math.abs((dock.left + dock.right) / 2 - innerWidth / 2) < 2,
                  minTarget: Math.min(...items.map(i => Math.min(i.width, i.height))),
                  overflowX: scroller.scrollWidth > scroller.clientWidth
                              || document.documentElement.scrollWidth > innerWidth,
                  pad, reserved: innerHeight - dock.top, font: getComputedStyle(label).fontSize,
                };
            }""")
            assert m["inside"], (name, m)
            assert m["inset"] > 0 and m["centered"], (name, m)          # floats, centred
            assert m["minTarget"] >= 44, (name, m)
            assert not m["overflowX"], (name, m)
            assert m["pad"] >= m["reserved"], (name, m)                  # last content clears it
            assert m["font"] == "11px", (name, m)
        probe.assert_clean("dock layout")


@pytest.mark.parametrize("old,view", sorted(VIEW_OF.items()))
def test_old_page_names_still_resolve(browser, panel, old, view):
    with open_panel(browser, panel) as (page, probe):
        page.evaluate("(n) => Sunbeam.parts.navigateTo(n)", old)
        page.locator(f"#view-{view}.active").wait_for(state="visible", timeout=3000)
        assert page.locator("#tab-bar .tab-btn.active").get_attribute("data-page") == view
        if old not in DOCK:
            assert page.locator(f"#page-{old}").is_visible()
        probe.assert_clean(f"alias {old}")


def test_every_old_page_block_lives_in_its_view(browser, panel):
    with open_panel(browser, panel) as (page, _probe):
        for old, view in VIEW_OF.items():
            if old in DOCK:
                continue
            inside = page.evaluate(
                "([o, v]) => Boolean(document.querySelector(`#view-${v} #page-${o}`))", [old, view])
            assert inside, (old, view)


def test_connected_pill_is_hidden_but_a_dropped_feed_is_shown(browser, panel):
    with open_panel(browser, panel) as (page, probe):
        pill = page.locator("#connection-pill")
        assert pill.count() == 1 and pill.get_attribute("data-state") == "connected"
        assert page.evaluate("() => document.getElementById('connection-pill')"
                             ".getBoundingClientRect().width") <= 2
        panel.close_sockets()
        panel.stop_sites()
        try:
            page.wait_for_function(
                "() => document.getElementById('connection-pill').dataset.state !== 'connected'",
                timeout=3000)
            box = pill.bounding_box()
            assert box and box["width"] > 40 and box["y"] < 60   # a chip near the top
            assert pill.is_visible()
        finally:
            panel.start_sites()
        page.wait_for_function(
            "() => document.getElementById('connection-pill').dataset.state === 'connected'",
            timeout=15000)


def test_live_dot_follows_the_stream(browser, panel):
    with open_panel(browser, panel) as (page, probe):
        dot = page.locator("#dock-live-dot")
        assert dot.is_hidden()
        with payload_patch(panel, lambda p: p["status"].update(stream_live=True)):
            page.wait_for_function("() => !document.getElementById('dock-live-dot').hidden",
                                   timeout=5000)
            assert dot.is_visible()
            assert page.locator("#btn-stream-toggle").inner_text().strip() == "Stop stream"
        page.wait_for_function("() => document.getElementById('dock-live-dot').hidden",
                               timeout=5000)
        probe.assert_clean("live dot")


def test_warnings_are_a_badge_that_opens_a_bottom_sheet(browser, panel):
    def warn(p):
        p["status"]["warnings"] = ["Channel 6 is crowded", "Sunshine restart pending"]

    with payload_patch(panel, warn):
        with open_panel(browser, panel, viewport=(820, 1180)) as (page, probe):
            badge = page.locator("#warnings-badge")
            badge.wait_for(state="visible", timeout=5000)
            assert "2" in badge.inner_text()
            assert page.locator("#warnings-sheet").is_hidden()
            badge.click()
            sheet = page.locator("#warnings-sheet")
            sheet.wait_for(state="visible", timeout=2000)
            assert "crowded" in sheet.inner_text()
            page.wait_for_timeout(350)                                   # the slide-up finishes
            box = sheet.bounding_box()
            assert abs((box["y"] + box["height"]) - 1180) < 2          # sits on the bottom edge
            assert box["height"] <= 1180 * 0.7 + 1
            assert sheet.locator(".sheet-grabber").count() == 1
            page.keyboard.press("Escape")
            sheet.wait_for(state="hidden", timeout=2000)
            badge.click()
            sheet.wait_for(state="visible", timeout=2000)
            page.mouse.click(10, 10)                                     # the backdrop
            sheet.wait_for(state="hidden", timeout=2000)
            probe.assert_clean("warnings sheet")


def test_no_warnings_means_no_badge(browser, panel):
    with open_panel(browser, panel) as (page, _probe):
        assert page.locator("#warnings-badge").is_hidden()


def test_topology_details_open_as_a_bottom_sheet(browser, panel):
    with open_panel(browser, panel, viewport=(1180, 820)) as (page, probe):
        go(page, "dashboard")
        page.wait_for_selector("#dash-svg .dash-display", timeout=5000)
        page.evaluate("() => Sunbeam.parts.openDashboardDrawer('display:Virtual-Monitor')")
        drawer = page.locator("#dash-drawer")
        drawer.wait_for(state="visible", timeout=2000)
        page.wait_for_timeout(300)
        box = drawer.bounding_box()
        assert abs((box["y"] + box["height"]) - 820) < 2, box
        assert box["height"] <= 820 * 0.7 + 1, box
        assert box["width"] < 1180, box                                   # not a full-screen side panel
        assert drawer.locator(".sheet-grabber").count() == 1
        for ident in ("dash-drawer-title", "dash-drawer-subtitle", "dash-drawer-body",
                      "dash-drawer-close", "dash-drawer-scrim"):
            assert page.locator(f"#{ident}").count() == 1
        page.keyboard.press("Escape")
        drawer.wait_for(state="hidden", timeout=2000)

        page.evaluate("() => Sunbeam.parts.openDashboardDrawer('display:Virtual-Monitor')")
        drawer.wait_for(state="visible", timeout=2000)
        page.mouse.click(10, 10)
        drawer.wait_for(state="hidden", timeout=2000)
        probe.assert_clean("topology sheet")


def test_sheet_closes_on_swipe_down(browser, panel):
    with open_panel(browser, panel, viewport=(1180, 820)) as (page, _probe):
        go(page, "dashboard")
        page.wait_for_selector("#dash-svg .dash-display", timeout=5000)
        page.evaluate("() => Sunbeam.parts.openDashboardDrawer('display:Virtual-Monitor')")
        drawer = page.locator("#dash-drawer")
        drawer.wait_for(state="visible", timeout=2000)
        page.wait_for_timeout(300)
        box = drawer.locator(".sheet-grabber").bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x, y + 90, steps=5)
        page.mouse.move(x, y + 200, steps=5)
        page.mouse.up()
        drawer.wait_for(state="hidden", timeout=2000)


def test_closed_details_hide_their_body(browser, panel):
    with open_panel(browser, panel) as (page, _probe):
        go(page, "network")
        # Uplink 'Priority' is a closed <details>: its body must not be on screen.
        assert page.locator("#uplink-priority-list").is_hidden()
        assert "details:not([open]) > *:not(summary)" in (
            page.evaluate("() => fetch('/styles.css').then(r => r.text())"))


def test_network_view_has_one_sunshine_network_section(browser, panel):
    with open_panel(browser, panel) as (page, _probe):
        assert page.locator("#network-sunshine-form").count() == 0
        go(page, "streaming")
        assert page.locator("#sunshine-form").count() == 1


def test_display_view_groups_its_controls(browser, panel):
    with open_panel(browser, panel) as (page, _probe):
        go(page, "display")
        view = page.locator("#view-display")
        assert view.locator(".card").count() <= 4
        for ident in ("display-mode-segmented", "display-resolution-select", "display-target-select",
                      "session-end", "toggle-touch-profile", "second-device-toggle",
                      "display-profile-current"):
            assert view.locator(f"#{ident}").count() == 1, ident


def test_devices_view_holds_ipad_pairing_and_input(browser, panel):
    with open_panel(browser, panel) as (page, _probe):
        go(page, "devices")
        view = page.locator("#view-devices")
        for ident in ("ipad-name", "pin-code", "clients-list", "gestures-list", "btn-ipad-log"):
            assert view.locator(f"#{ident}").count() == 1, ident


def test_more_view_holds_the_rest(browser, panel):
    with open_panel(browser, panel) as (page, _probe):
        go(page, "more")
        view = page.locator("#view-more")
        for ident in ("sunshine-form", "telemetry-tbody", "app-update-card", "audit-table",
                      "sunshine-user", "btn-disconnect", "theme-selector", "status-app-version"):
            assert view.locator(f"#{ident}").count() == 1, ident


def test_stream_button_is_the_primary_control_on_live(browser, panel):
    with open_panel(browser, panel) as (page, _probe):
        button = page.locator("#view-live #btn-stream-toggle")
        assert button.is_visible()
        assert "btn-primary" in (button.get_attribute("class") or "")
        assert button.bounding_box()["height"] >= 44


def test_temperatures_are_grouped_with_a_summary(browser, panel):
    rows = [("Temp Core 0", 48), ("Temp Core 1", 61), ("Temp Package id 0", 63),
            ("Temp Composite", 39), ("Temp Sensor 1", 44),
            ("Temp Iwlwifi 1", 52), ("Temp R8169 0", 47), ("Temp Gizmo", 30)]

    def add(p):
        p["telemetry"]["rows"] += [
            {"label": n, "value": v, "unit": "C", "health": "ok"} for n, v in rows]

    with payload_patch(panel, add):
        with open_panel(browser, panel) as (page, probe):
            go(page, "telemetry")
            page.wait_for_selector(".temp-group", timeout=5000)
            names = page.locator(".temp-group .temp-group-name").all_inner_texts()
            assert names == ["CPU", "Storage", "Network", "Other"], names
            sums = page.locator(".temp-group .temp-group-sum").all_inner_texts()
            assert sums[0].startswith("Max 63") and "4 sensors" in sums[0], sums     # incl. fixture Core 0
            assert sums[1].startswith("Max 44") and "2 sensors" in sums[1], sums
            assert sums[2].startswith("Max 52"), sums
            # Summaries show by default; the full rows are inside a closed <details>.
            first = page.locator(".temp-group").first
            assert first.get_attribute("open") is None
            assert not first.locator("table").is_visible()
            first.locator("summary").click()
            assert first.locator("table").is_visible()
            assert first.locator("tr").count() == 4
            # A push must not collapse a group the user opened.
            panel.service.payload["telemetry"]["rows"][0]["value"] = 77
            page.locator("#telemetry-tbody").get_by_text("77", exact=False).wait_for(timeout=3000)
            assert first.locator("table").is_visible()
            probe.assert_clean("temperature groups")


def test_no_refresh_controls_on_any_view(browser, panel):
    from tests.browser.test_panel import assert_no_refresh_controls
    with open_panel(browser, panel) as (page, _probe):
        for name in DOCK:
            go(page, name)
            assert_no_refresh_controls(page, name)
