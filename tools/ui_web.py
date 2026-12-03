#!/usr/bin/env python3
"""Drive the web panel like an impatient person and record what breaks.

Pairs itself, visits every view, screenshots each one, then presses every button it can
find while capturing console errors, failed requests and page dialogs. Runs against the
disposable server (tools/hunt_server.py) so nothing here can reach a real machine.

    python3 tools/ui_web.py --url http://127.0.0.1:8899 --out /tmp/web-shots

Playwright lives in the system Python, not the repo venv.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import time

from playwright.sync_api import sync_playwright


def attach_recorders(page, events):
    page.on("console", lambda m: events.append(
        {"kind": "console", "level": m.type, "text": m.text[:300]}) if m.type in ("error", "warning") else None)
    page.on("pageerror", lambda e: events.append({"kind": "pageerror", "text": str(e)[:300]}))
    page.on("requestfailed", lambda r: events.append(
        {"kind": "requestfailed", "url": r.url[:160], "error": (r.failure or "")[:120]}))
    page.on("response", lambda r: events.append(
        {"kind": "http", "status": r.status, "url": r.url[:160]}) if r.status >= 400 else None)
    page.on("dialog", lambda d: (events.append({"kind": "dialog", "text": d.message[:200]}), d.dismiss()))


def pair(page, base):
    """Take a code from loopback and register this browser as a client."""
    response = page.context.request.get(f"{base}/api/pair/code")
    if not response.ok:
        return False, f"code endpoint {response.status}"
    code = response.json().get("code")
    if not code:
        return False, "no code in response"
    paired = page.context.request.post(f"{base}/api/pair",
                                       data={"code": code, "name": "hunt-ui"})
    return paired.ok, f"pair -> {paired.status}"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8899")
    parser.add_argument("--out", default="/tmp/web-shots")
    parser.add_argument("--no-press", action="store_true", help="capture views only")
    args = parser.parse_args()

    base = args.url.rstrip("/")
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    events: list[dict] = []
    report: dict = {"url": base, "views": [], "presses": [], "events": events}

    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport={"width": 1024, "height": 1366})
        page = context.new_page()
        # Default is 30s per action; a hung click should be a finding, not a stall.
        page.set_default_timeout(4000)
        attach_recorders(page, events)

        page.goto(base + "/", wait_until="domcontentloaded")
        time.sleep(1.2)  # the panel opens a websocket, so networkidle never fires
        page.screenshot(path=str(out / "00-pairing.png"))

        ok, detail = pair(page, base)
        report["pair"] = detail
        if not ok:
            print(f"pairing failed: {detail}", file=sys.stderr)

        page.goto(base + "/", wait_until="domcontentloaded")
        time.sleep(1.5)

        # Sidebar entries are the only reliable map of the app's views.
        # The panel renders a desktop and a mobile nav; the hidden one cannot be
        # clicked, so drive the handlers directly instead of waiting for visibility.
        nav = page.query_selector_all("nav a, nav button, aside a, aside button")
        nav = [n for n in nav if n.is_visible()] or nav
        labels = [n.inner_text().strip().replace("\n", " ") for n in nav]
        report["nav"] = labels[:20]

        for index, item in enumerate(nav):
            try:
                item.evaluate("el => el.click()")
                time.sleep(0.7)
                name = re.sub(r"[^a-z0-9]+", "-", (item.inner_text() or f"view-{index}").lower()).strip("-")
                page.screenshot(path=str(out / f"{index+1:02d}-{name}.png"))
                report["views"].append(name)
            except Exception as error:  # noqa: BLE001
                events.append({"kind": "nav-error", "text": str(error)[:200]})

        if not args.no_press:
            buttons = page.query_selector_all("button, [role=button]")[:40]
            report["button_count"] = len(buttons)
            for index, button in enumerate(buttons):
                try:
                    label = (button.inner_text() or button.get_attribute("aria-label") or f"#{index}").strip()
                    if not button.is_visible() or not button.is_enabled():
                        report["presses"].append({"label": label, "skipped": "hidden or disabled"})
                        continue
                    button.click(timeout=2000)
                    time.sleep(0.35)
                    page.screenshot(path=str(out / f"press-{index:02d}.png"))
                    report["presses"].append({"label": label, "ok": True})
                except Exception as error:  # noqa: BLE001
                    report["presses"].append({"label": locals().get("label", "?"), "error": str(error)[:160]})

        # A tablet is not always 1024 wide; layout bugs hide in the narrow one.
        page.set_viewport_size({"width": 700, "height": 1000})
        time.sleep(0.6)
        page.screenshot(path=str(out / "99-narrow.png"))
        page.set_viewport_size({"width": 1366, "height": 1024})
        time.sleep(0.6)
        page.screenshot(path=str(out / "99-wide.png"))

        context.close()
        browser.close()

    (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    errors = [e for e in events if e["kind"] in ("console", "pageerror", "requestfailed", "http")]
    print(f"views: {len(report['views'])}  buttons: {report.get('button_count', 0)}  "
          f"events: {len(errors)}  -> {out}")
    for event in errors[:8]:
        print("  ", event)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
