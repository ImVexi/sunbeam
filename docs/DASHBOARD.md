# Mission control dashboard

The dashboard is a live topology and status view in the existing web panel. It is
served by `app/core/remote.py` like every other page: static files, one
authenticated websocket, and the same snapshot. It adds no endpoint, no asset from
a CDN, and no refresh button.

Open the panel and choose **Dashboard**. The map is for desktop widths; a phone
width gets the same data as a labelled list.

## What it shows

| Element | Source in the snapshot | If the field is missing |
|---|---|---|
| Host node | `app.name`, `app.host`, `app.mdns`, `app.version`, `status.sunshine`, `status.display_mode` | "not reported" / "unknown" |
| Client nodes | `remote.clients` (connected panel clients), `sunshine.clients` (paired names), `apple.present` + `apple.device` | no node; a link with no identified client ends at "Client endpoint — not identified" |
| Link edges | `network.links[]` (`interface`, `kind`, `state`, `speed_mbps`, `address`, `band`, `channel`, `detail`, `has_route`, `reachable`) | speed "not available", health says why |
| Throughput | `connections[]` matched by `interface` (`rx_bps`, `tx_bps`) | "not available"; no particles |
| Uplink node | `uplinks.active` and `uplinks.interfaces{}` (`link_up`, `has_internet`, `reason`) | "not available" node with a reason |
| Failover candidates | `uplinks.interfaces` entries that are not active, and `network.internet.interface` | drawn dimmed/dotted with the reported reason |
| Stream detail | `stream.active`, `stream.session` (`client`, `codec`, `width`, `height`, `fps`) | "stream state not reported" |
| Timeline | client-side diff of consecutive snapshots | starts empty: "Watching the snapshot for changes…" |
| Diagnosis | `state["diagnosis"]["findings"]` when the host wires it in | "Diagnosis is not enabled in this snapshot." |

The snapshot does not carry per-link RTT, packet loss, or a per-client association.
The dashboard therefore does not show them. It never substitutes zero for an
unknown: zero throughput means a measured zero, while a missing interface is
"not available".

### Edge semantics

- Solid green: link reported up and reachable.
- Dashed red: interface down / no carrier.
- Dotted amber: up but degraded (for example no route and no measured traffic).
- Dotted grey: failover candidate, not carrying traffic. The reason is printed
  next to the edge and in the table; candidates are never counted as active.
- Edge thickness follows a throughput bucket; the label shows the negotiated
  speed and the measured total.
- Nodes and edges are focusable (`Tab`, `Enter`/`Space`) and open the detail
  drawer, which holds the full field list and client-side sparklines.

## Rendering

- **SVG** for nodes and edges: native hit-testing, crisp scaling, CSS theming,
  and no layout library. At the current scale (≤15 links) the DOM cost is small.
- **Canvas 2D** for the traffic particles only. Two streams per edge: upload
  (accent, host → endpoint) and download (green, endpoint → host). Spawn rate is
  `4 particles/s per Mb/s`, capped at 60/s. A link with `rx_bps + tx_bps == 0`
  spawns none.
- The animation stops when the tab is hidden, when the page is not active, when
  **Animate traffic** is unchecked, or when `prefers-reduced-motion: reduce` is
  set. The toggle persists in `localStorage` (`sunbeam_dash_motion`).
- No external assets, fonts, or chart libraries.

## Accessibility

- The map has a title and each node/edge has an `aria-label` built from the same
  fields the drawer shows.
- The table under the map is the text equivalent for screen readers. At
  `max-width: 700px` it becomes the primary view and each row is a labelled
  block, so nothing depends on hover or on seeing the graph.
- The drawer is a labelled dialog and closes with `Escape`.
- Status is text as well as colour.

## Screen preview (opt-in, private)

The dashboard can show a low-rate thumbnail of the host's virtual output. It is off
by default: set `"previews_enabled": true` in `remote.json` and restart the service.
Then tick **Screen preview** on the dashboard.

- Only an authenticated paired session on loopback or on a link the host owns (USB,
  direct cable, its own hotspot) can fetch a frame; a paired client on Wi-Fi is
  refused. The route is `GET /api/preview?output=<name>`.
- One capture per second at most, JPEG, 320 px wide, `Cache-Control: no-store`.
- While a preview is being viewed, `state.preview.watching > 0` and the dashboard
  shows a **Preview on** badge. There is no background capture: leaving the page or
  closing the tab stops the requests, and the viewer expires within 3 s.
- Capture runs behind `Capture` in `app/core/preview.py`; `SpectacleCapture` is the
  real KDE/Wayland backend. It has **not** been exercised on a live KDE session from
  this machine, and the CPU cost could not be measured here. See
  `docs/research/preview-design.md`.

## File map

| File | Purpose |
|---|---|
| `app/web/js/dashboard/model.js` | pure data layer: topology, health, throughput, layout, particles rate, sparkline paths, snapshot diff |
| `app/web/js/pages/dashboard.js` | renderer: SVG map, Canvas particles, table, timeline, drawer |
| `app/web/css/dashboard.css` | all dashboard styles, scoped to `.dash` |
| `tests/test_dashboard_model.mjs` | `node --test` unit tests for the pure layer |
| `app/core/diagnosis.py` | deterministic telemetry rules |
| `tests/test_diagnosis.py` | rule fixtures |
| `app/core/preview.py` | opt-in capture broker, `Capture` interface, spectacle backend |
| `tests/test_preview.py` | broker, route, config and JPEG tests (fake capture) |
| `tests/browser/test_panel.py` | real Chromium: ten pages, push, reconnect, update, preview |
| `docs/research/browser-testing.md` | how to run the browser suite |
| `docs/research/preview-design.md` | preview contract, capture method and its limits |

## Deterministic diagnosis

`app/core/diagnosis.py` is a pure module. It does not read sysfs, spawn processes,
or call an LLM.

```python
from app.core.diagnosis import diagnose, summarize

findings = diagnose(samples, state)   # list[dict], deterministic order
counts = summarize(findings)          # {"critical": 0, "warning": 2, "info": 0}
```

`samples` is a list of telemetry samples (oldest first) or one sample mapping.
`state` is optional and is used only as a fallback for signals the sample does not
carry (for example `state["stream"]["session"]["fps"]`). A missing signal produces
no finding.

Each finding is:

```json
{
  "code": "encoder_over_budget",
  "severity": "warning",
  "message": "Encoding takes 20.0 ms per frame; the frame budget is 16.7 ms.",
  "evidence": {"encoder_frame_ms": 20.0, "frame_budget_ms": 16.7, "ratio": 1.2},
  "suggestion": "Lower the resolution, frame rate or quality preset..."
}
```

### Rules and signal names

| Code | Signal | Rule |
|---|---|---|
| `thermal_throttling` | `cpu_temp_c` / `temperature_c` / `temp_c`, `thermal_throttled` | critical at ≥95 °C or throttled flag; warning at ≥85 °C |
| `wifi_power_save` | `wifi_power_save`, `wifi_power_save_enabled`, `power_save` | any truthy spelling (`true`, `1`, `on`, `enabled`) |
| `encoder_over_budget` | `encoder_frame_ms`, `frame_budget_ms`, or `fps` | encode time above the budget; critical at ≥1.5× |
| `packet_loss` | `packet_loss_pct`, `loss_pct`, `loss_percent` | warning above 0 %, critical at ≥3 % |
| `link_below_stream` | `link_speed_mbps`, `stream_bitrate_kbps` | link below stream bitrate × 1.1 headroom |
| `usb_autosuspend` | `usb_autosuspend`, `usb_autosuspend_ms` | enabled flag or a positive delay |
| `cpu_governor_powersave` | `cpu_governor`, `governor` | value `powersave` (case-insensitive) |

### Hook into the snapshot

The dashboard already understands this shape. `app/core/service.py` or the remote
snapshot decorator only needs to add it; nothing else changes:

```python
findings = diagnose(telemetry_samples, state)
state["diagnosis"] = {"findings": findings, "counts": summarize(findings)}
```

Do not place raw samples in the snapshot; only findings. The module is not wired
into `state()` yet, and the dashboard says so plainly.

## Tests

```sh
node --check app/web/js/dashboard/model.js
node --check app/web/js/pages/dashboard.js
node --test tests/test_dashboard_model.mjs
QT_QPA_PLATFORM=offscreen python -m pytest -q tests/test_diagnosis.py
```

The screenshots used during review were taken from a static copy of `app/web`
served on `127.0.0.1:8798` with a recorded snapshot labelled `TEST-DATA`. The
capture harness lives in the scratch directory, not in the repository.
