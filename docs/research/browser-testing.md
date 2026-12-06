# Browser tests for the web panel

`tests/browser/test_panel.py` runs the **real** `RemoteServer` from this worktree
against a fake `AppService` and drives Chromium with Playwright. It is not a
screenshot-only check: every assertion is about what a paired client sees and
what the page asks the host for.

## Setup (once per machine)

```sh
python -m venv --system-site-packages /root/.hermes/cache/scratch/sbvenv-web2
/root/.hermes/cache/scratch/sbvenv-web2/bin/pip install pytest playwright aiohttp pytest-asyncio
/root/.hermes/cache/scratch/sbvenv-web2/bin/python -m playwright install chromium
```

The module skips with a clear reason when `playwright.sync_api` is missing, so the
normal suite (`sbvenv-qml`) stays green without a browser.

## Run

```sh
cd /root/projects/r2-web
QT_QPA_PLATFORM=offscreen /root/.hermes/cache/scratch/sbvenv-web2/bin/python \
  -m pytest -q tests/browser/test_panel.py
```

The server binds `127.0.0.1:8799` only. It must never use 8787, which is the live
panel on this host.

## What is checked

| Check | How |
|---|---|
| Every page renders | Ten pages visited by clicking the real navigation. |
| No console errors | `console` + `pageerror` listeners; any error fails the page. |
| No failed requests | `requestfailed` and any HTTP status ≥ 400. |
| Nothing leaves the host | Every request URL's host must be `127.0.0.1` or `localhost`. |
| No refresh/rescan/reload controls | Visible buttons and links are matched against `/refresh|rescan|reload|check again/i`; `#btn-reload-app` ("Update app") is the only exception. |
| Live push, no interaction | The fake snapshot gains a USB link, then a client; the dashboard table must show each within 2 s, and lose the link when the cable goes. Telemetry rows likewise. |
| Disconnect and resync | The test closes the websocket server-side and stops the listening socket; the pill must read "Reconnecting…" within 2 s. The socket is then restored with a state change made while it was down; the page must say "Live" without a click. |
| Update app is conditional | Bumping the backend version makes "Update app" visible on Settings; restoring it hides the control again. |
| Typing survives a push | Text typed into a Sunshine field must keep its value and focus across two pushed snapshots. |
| Preview is opt-in | With the host switch on, the frame appears only after the checkbox is ticked, at most one request per second, and requests stop when the dashboard is left; the server's viewer count returns to zero. With the switch off the checkbox is disabled and nothing is captured. |
| Screenshots | Every page at 1440×900 and 1180×820, dark and light, under `docs/screenshots/`. |

## Test data, not product screenshots

Everything under `docs/screenshots/` is generated from the fake backend on
127.0.0.1:8799. The host name, addresses and telemetry are synthetic; the files are
named `testdata-*` for that reason.
