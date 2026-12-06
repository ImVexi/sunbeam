# r2-web — browser panel tests, fixes, opt-in previews

Branch: `auto/r2-web`, worktree `/root/projects/r2-web`. Date: 2026-12-06.

## What was run

| # | Command | Result |
|---|---|---|
| 1 | `python -m venv --system-site-packages /root/.hermes/cache/scratch/sbvenv-web2` | ok |
| 2 | `sbvenv-web2/bin/pip install aiohttp playwright pytest-asyncio` | ok (playwright 1.x, aiohttp 3.14.5) |
| 3 | Chromium from `~/.cache/ms-playwright/chromium-1255` (already installed) | launch + `set_content` smoke ok |
| 4 | `sbvenv-web2/bin/python -m pytest -q tests/browser/test_panel.py -k "every_page or live_backend"` | 2 passed |
| 5 | `... -q tests/browser/test_panel.py -k "not screenshots"` | 1 failed (`update_app`), 5 passed — test looked at a hidden Settings page; test corrected, not a product bug |
| 6 | `... -q tests/browser/test_panel.py -k "typing"` | **failed**: typed Sunshine text wiped by the next push (`'HDMI-1' == 'HDMI-1-extra'`) → fixed in `streaming.js` |
| 7 | `... -q tests/browser/test_panel.py` (after fix) | 13 passed in 40.95 s |
| 8 | `QT_QPA_PLATFORM=offscreen nice -n 10 sbvenv-qml/bin/python -m pytest -q` | **1461 passed, 3 skipped** (baseline 1449/2; +12 preview tests, browser module skipped: no Playwright in this venv) |
| 9 | final `sbvenv-web2 ... tests/browser/test_panel.py` | 13 passed in 40.62 s |
| 10 | final main suite | 1461 passed, 3 skipped in 41.36 s |

Port used by the browser server: **127.0.0.1:8799**. No run touched 8787 or any
other host.

## Browser checks and results

All 13 pass:

1. `test_every_page_renders_clean` — ten pages via real nav clicks; zero console
   errors, zero failed requests, zero off-host URLs, no refresh/rescan/reload
   control except `#btn-reload-app` ("Update app").
2. `test_dashboard_shows_live_backend_changes` — USB link appears and disappears,
   Moonlight client appears, each within 2 s, no interaction.
3. `test_telemetry_updates_without_interaction` — a telemetry value is reflected
   within 2 s.
4. `test_reconnect_indicator_and_resync` — server-side websocket close + listening
   socket stopped: pill reads "Reconnecting…" within 2 s. Restore + a change made
   while down: pill returns to Connected and Overview says "Live" without a click.
5. `test_update_app_is_conditional_on_the_backend_version` — hidden when versions
   match, visible after a backend bump, hidden again after restore.
6. `test_theme_and_content_do_not_leak_off_host` — every page's requests stay on
   127.0.0.1.
7. `test_typing_survives_a_pushed_snapshot` — typed value and focus survive two
   pushes.
8–11. `test_screenshots[desktop|ipad-dark|light]` — 40 PNGs under
   `docs/screenshots/`, all labelled `testdata-*`.
12. `test_preview_is_opt_in_and_stops_when_the_dashboard_closes` — disabled until
   the box is ticked, image arrives, "Preview on" badge appears, leaving the page
   stops capture, server viewer count returns to 0.
13. `test_preview_stays_off_when_the_host_disables_it` — switch disabled, no card,
   no badge, note explains `previews_enabled`.

## Fixes made in app/web

| Fix | File | Evidence |
|---|---|---|
| Pushed snapshots no longer rebuild the Sunshine form; values are written in place and the focused field is untouched. Form rebuild happens only when the shape changes. | `app/web/js/pages/streaming.js` | check 7 failed before, passes after |
| Sunshine toggle reads the current snapshot at tap time; no optimistic class flip before the host answers. | `app/web/js/pages/streaming.js` | code review of P6B §1.11 |
| "Preview on" badge was visible on every dashboard load because its `display:inline-flex` beat `[hidden]`. | `app/web/css/dashboard.css` | seen in the 1180×820 light screenshot, now asserted hidden |

No other page failed the checks. The prior P6B items already fixed in this tree
(no refresh buttons, resync on websocket open, conditional Update app, pairing code
in snapshot, speed advice from snapshot, input toggle reading state) were confirmed
by the browser run rather than re-implemented.

## Preview design (documents/design)

- Endpoint `GET /api/preview?output=<name>`: authenticated paired session only; also
  requires loopback or `service.trusted_link(peer)`; 403 when
  `previews_enabled=false` (default). 1 fps, JPEG, 320 px, `no-store`.
- `app/core/preview.py`: `Capture` protocol, `SpectacleCapture`
  (`spectacle -b -n -f -o`), `FakeCapture`, `PreviewBroker` (rate limit, viewer TTL
  3 s, no background task → stops when nobody watches), Qt thumbnail encoder.
- Snapshot gains `preview: {enabled, watching, max_fps, max_width, output}`.
- UI: dashboard "Screen preview" switch (default off, persisted per browser) plus a
  server-driven "Preview on" badge; fetch loop only while the dashboard is visible.
- Capture method: spectacle is prompt-free. KWin `ScreenShot2` is the only API that
  names an output but returns a PipeWire fd and needs
  `X-KDE-DBUS-Restricted-Interfaces=org.kde.KWin.ScreenShot2`; documented as a
  future backend, not implemented.
- **Not tested live**: no KDE/Wayland session here. **CPU cost: not measured** — no
  compositor to measure against; any number would be invented.

## Screenshots

`docs/screenshots/testdata-<page>-<desktop|ipad>-<dark|light>.png` — 40 files plus
`README.md` declaring them TEST DATA from the fake backend.

## Git log (this work)

```
97d6189 fix(web): keep the Preview on badge hidden when nobody watches
ba4d6bd test(web): refresh test-data screenshots for the preview control
6530ec0 docs: preview contract, capture limits, browser test instructions
949ce88 feat(web): dashboard Screen preview switch and Preview on badge
99e4008 feat(preview): opt-in private screen previews behind a Capture interface
d37cc34 fix(web): do not rebuild the Streaming form on every push
4264ff3 test(web): drive every panel page in a real headless browser
```
