# P6B — UI honesty audit: desktop QML app and web panel

Branch: `auto/overnight-2026-12-06`. Read-only audit: no application file was modified; this
document is the only write.

**Rule being audited.** A control may only look interactive if it actually changes something.
Status must look like status. Values come from live system data and update by push, never by a
"refresh", "rescan", or "check again" button. The single allowed refresh is a "reload to a new
version" control, shown only when an update exists.

**Verdict vocabulary used throughout**

| Verdict | Meaning |
| --- | --- |
| **Real control** | Sends a command that changes system state, and the state shown afterwards is the system's answer. |
| **Status wearing a control's clothes** | Renders live or static state in something that looks operable (segmented button, select, switch) but does not change anything, or a control whose only effect is to re-render status. |
| **Preference setting** | Stores an intent that is only applied later (on Start/Apply), with no visible draft state unless noted. |
| **Dead or broken** | Does nothing observable, duplicates a timer that already does the same work, or fails silently. |

Files read: all eight `app/qml/pages/*.qml`, the shared components (`AppButton`, `Segmented`,
`Toggle`, `SunField`, `StatusBar`, `Sidebar`, `FormRow`), `app/main.qml`, the QML controller
bridge in `app/main.py:960-1400`, `app/core/service.py` (command registry + `state()`),
`app/core/remote.py` (HTTP/WS/static serving), and the whole web client (`app/web/index.html`,
`app/web/app.js`, `app/web/js/*.js`, `app/web/js/pages/*.js`, `app/web/styles.css`,
`app/web/manifest.webmanifest`).

---

## 1. Inventory and classification, page by page

### 1.1 QML — Overview (`app/qml/pages/OverviewPage.qml`)

| Control | Where | Handler → backend | Verdict |
| --- | --- | --- | --- |
| Start stream / Stop stream | 24-28 | `controller.startStream` / `stopStream` → `app/main.py:1144,1149` → `stream.start` / `stream.stop` | Real control |
| Refresh | 29-32 | `controller.refresh` → `app/main.py:1119` → `Controller.refresh` (`main.py:312`) | Dead or broken — `main.qml:21-26` already calls the same `refresh()` every 4 s; tapping it changes nothing the user can perceive |
| Interface (`ComboBox`) | 93-101 | `selectConnection` → `main.py:1109` → `connection.select` (`service.py:147`) | Real control, but duplicated on the Network page |
| "Re-check environment" | 120-123 | `refreshEnvironment` → `main.py:1134` → `Controller.refresh_environment` (`main.py:884`) | Real control. It is the *only* way `warnings` ever change (`refresh()` never re-probes the environment), so it is a workaround for a missing automatic path, not a feature |
| Sunshine / Stream / Display mode / Resolution rows | 44-85 | properties, `notify=telemetryChanged` / `displayModeChanged` | Status, correctly presented as text |

Note: the stream button is the page's only real action, and it sits in the page header next to a
button that does nothing.

### 1.2 QML — Display (`app/qml/pages/DisplayPage.qml`)

| Control | Where | Handler → backend | Verdict |
| --- | --- | --- | --- |
| Mode segmented (iPad only / Extended / Idle) | 31-39 | `setDisplayMode` → `main.py:1139` → `display.mode` | Real control. Failure is discarded (`service.execute` result is not read), so a refused mode looks like a successful one until the next 4 s refresh silently reverts it |
| Target output (`ComboBox`) | 48-69 | `setDisplayTarget` → `main.py:1064` → `display.target` | Real control; selection resyncs only on `onDisplayModeChanged` |
| Resolution (`ComboBox`) | 74-82 | `setResolution` → `main.py:1045` → `display.resolution` | Real control, but the displayed selection is set once in `Component.onCompleted` (77-80) and is never updated when the resolution changes from the web panel or a client reconnect → stale value in an enabled control |
| Device profile / Minimum touch target text | 89-104 | `profileDisplayName`, `profileMinTargetPx` | Status. `min_target_px` is a constant in the profile (`app/core/device_profile.py:55,116`), not a measurement, and the shipped web CSS violates it (36 px buttons, see §5.3) |

"Idle" is offered as a *mode you pick*, while the web panel models idle as "no stream". See §5.1.

### 1.3 QML — Streaming (`app/qml/pages/StreamingPage.qml`)

| Control | Where | Handler → backend | Verdict |
| --- | --- | --- | --- |
| Restart Sunshine | 33-36 | `restartSunshine` → `main.py:1288` | Real control. No confirmation, no result shown, and it sits next to the page title before any change exists to apply (the web equivalent only appears when a restart is actually pending) |
| Sunshine fields (choice / toggle / number / text), repeated per row | 48-53, 60-65, 71-77 → delegate `app/qml/components/SunField.qml:41-66` | `saveSunSetting` → `main.py:1273` → `sunshine.set` | Real control, with a defect: `SunField.qml:49,57,65` ignores the error string that `saveSunSetting` returns, so a rejected value stays in the field and the file keeps the old value. There is also no "restart pending" indicator on this page, although the header text (39-43) admits changes need one |

### 1.4 QML — Pairing (`app/qml/pages/PairingPage.qml`)

| Control | Where | Handler → backend | Verdict |
| --- | --- | --- | --- |
| Refresh | 24-27 | `controller.refresh()` | **Dead or broken.** The page's dynamic content (`pairingRequests`, `pairedClients`, `remoteCode`) is bound to `sunSettingsChanged` (`main.py:1220-1223`), which `refresh()` never emits (`main.py:1119-1131`). Tapping Refresh cannot make a pending request appear — yet the page promises "the request appears here within a second" (185) |
| Pairing code text | 64-70 | `remoteCode`, `notify=themeChanged` | Status. Only changes on `rotateRemoteCode()` or a service event that emits `themeChanged` (`main.py:990`), i.e. effectively on command, not on expiry |
| New code | 76-79 | `rotateRemoteCode` → `main.py:1361` | Real control |
| Copy address | 80-84 | `copyToClipboard`; disabled until `remoteRunning` | Real control, honest disabled state |
| Revoke (per browser client) | 97-101 | `revokeRemoteClient` → `main.py:1366` → `remote.revoke` | Real control; no confirmation |
| PIN `TextField` | 130-141 | input for Approve; disabled while no request | Real control, honest disabled state with an explanation (182-186) |
| New session | 142-152 | `clearPairingSession` → `main.py:1260` | Real control |
| Approve | 153-169 | `submitPairingPin` → `main.py:1266` | Real control, validates length and reports the error inline |

Two ways to type a PIN exist (this page and the web banner); neither is reachable from the other
device without a refresh.

### 1.5 QML — Input (`app/qml/pages/InputPage.qml`)

| Control | Where | Handler → backend | Verdict |
| --- | --- | --- | --- |
| Gesture zone `StatusPill` (OK / RESERVED) | 35-38 | `gestureBindings`, read-only | Status, correctly presented |
| Large touch targets | 54-57 | `setToggle("large_targets")` → `profile.toggle` (`service.py:164`) | **Dead or broken.** The key is only ever written to the profile JSON (`app/core/device_profile.py:58-62`); nothing reads it at runtime, no CSS/QML metric consumes it |
| Shaded corners | 62-65 | same | Dead or broken — stored, never applied |
| Floating control bar | 70-73 | same | Dead or broken — stored, never applied |

The page has no gesture editor, although `saveGesture` exists in the bridge (`main.py:1055`).

### 1.6 QML — Network (`app/qml/pages/NetworkPage.qml`)

| Control | Where | Handler → backend | Verdict |
| --- | --- | --- | --- |
| Refresh | 55-57 | `controller.refresh()` | Dead or broken — duplicates the 4 s timer; the page's live values come from `telemetryChanged` anyway |
| Connection (`ComboBox`) | 72-80 | `selectConnection` → `connection.select` | Real control (same control as Overview 93-101) |
| USB link text | 83-94 | `connectionMatrix` | Status |
| "Start alongside" (shared AP) | 117-122 | `startSharedHotspot` → `main.py:1331` | Real control; error text shown (130-137) |
| "Stop" (shared AP) | 123-127 | `stopSharedHotspot` → `main.py:1343` | Real control, honest disabled state |
| Hotspot state / Band / Width / Channel | 144-183 | local `page.selectedBand/Width/Channel` | **Preference setting**, but a *silent draft*: the selectors write to page-local properties and are only consumed by Start (192-194). No dirty indicator, so choosing 160 MHz looks applied while the radio still runs 80. The web equivalent solves this with an "Unsaved: …" note (`network.js:279-284`) |
| Hotspot Start / Restart | 188-196 | `enableHotspot` → `main.py:1302` → `hotspot.enable` | Real control; error surfaced (205-212) |
| Hotspot Stop | 197-202 | `disableHotspot` → `main.py:1312` | Real control |
| Automation toggles (per rule) | 232-235 | `setAutomationEnabled` → `main.py:1316` → `automation.set` | Real control |
| Sunshine network fields | 243-247 → `SunField` | `sunshine.set` | Real control (same "ignored error" defect as §1.3) |
| "Measured throughput" values | 255-291 | `speedSummary.last` | Status with a dead end: it can only be filled by a test run from the iPad/web (`NetworkPage.qml:253`), and the desktop offers no way to run one or to see *when* it was measured |

There are **two** hotspot cards on this page ("Hotspot alongside Wi-Fi" and "Hotspot"), each with
its own Start/Stop pair. That is two competing controls for one radio.

### 1.7 QML — Telemetry (`app/qml/pages/TelemetryPage.qml`)

| Control | Where | Handler → backend | Verdict |
| --- | --- | --- | --- |
| Export CSV | 24-27 | `exportTelemetry` → `main.py:1077` → `exportTelemetryCsv` (`main.py:571`) | Real control that reports nothing: it returns the written path and the QML discards it, so the click is indistinguishable from a no-op |
| Refresh | 28-31 | `controller.refresh()` | Dead or broken — telemetry is re-read by the 5 s `QTimer` (`main.py:996-1000`) and the 4 s refresh timer |
| Target segmented (Laptop / iPad / Both) | 38-46 | `setTelemetryTarget` → `main.py:1114` | Real control |
| Connection cards | 65-138 | `connectionMatrix` | Status, well presented |
| Live metric `StatusPill`s | 152-165 | `telemetryRows` | Status. A numeric value inside a pill is stylistically a badge — acceptable, but the pill gets the same green for "value present" and "value healthy", which hides the `health` field it already carries |

### 1.8 QML — Settings (`app/qml/pages/SettingsPage.qml`)

| Control | Where | Handler → backend | Verdict |
| --- | --- | --- | --- |
| Category rows (General…Advanced) | 54-76 | local `page.category` | Real control; 34 px tall (`58`) with a full-row `MouseArea` — below the profile's own 44 px minimum |
| Refresh (General) | 113-119 | `controller.refresh()` | Dead or broken — the hint above it says "The interface polls the machine every four seconds", which is the admission that the button is decorative |
| Theme Use / Selected | 151-156 | `setTheme` → `main.py:1179` | Real control; "Selected" is disabled with a self-explaining label |
| Theme Remove | 157-162 | `deleteTheme` → `main.py:1197` | Real control; no confirmation for a destructive action |
| Import theme… | 175 | file dialog → `importTheme` → `main.py:1185` | Real control, reports the refusal |
| Open folder | 176 | `openThemesFolder` → `main.py:1202` | Real control |
| Create example | 182 | `createExampleTheme` → `main.py:1208` | Real control |
| Profile Use / Selected | 205-209 | `setProfile` → `main.py:1157` | Real control |
| Toggles (large_targets, gesture_remap, shaded_corners, floating_button) | 216-241 | `profile.toggle` | Dead or broken for three of the four (nothing consumes the keys); duplicated from the Input page, which offers the same switches with different labels |
| Restart | 266 | `restartSunshine` → `main.py:1288` | Real control |
| Open log | 267 | `openSunshineLog` → `main.py:1370` | Real control |
| Helper `StatusPill` INSTALLED/MISSING | 291-294 | `helperAvailable`, `notify=sunSettingsChanged` | Status whose source only re-reads on `sunSettingsChanged` (`main.py:1225`) — so installing the helper while the app is open still shows MISSING until an unrelated command runs |
| Paths (themes, config, sunshine.conf) | 275, 301-305 | properties | Status, page-load values |

### 1.9 Web — Overview (`index.html` + `js/pages/overview.js`)

| Control | Where | Handler → backend | Verdict |
| --- | --- | --- | --- |
| Start / Stop Stream | `index.html:173`, `overview.js:22-26`, `events.js:38-42` | `POST /api/command` `stream.start` / `stream.stop` | Real control, label and tone follow `status.stream_live` |
| Version / Host / Sunshine / Stream status / Mode / Resolution | `index.html:140-168`, `overview.js:12-19` | `state` (page load + push after a command) | Status; **stale for events the app did not cause** (stream started from Moonlight, cable pulled) — see §3 |
| Warnings list | `index.html:176-179`, `overview.js:29-43` | `state.status.warnings` | Status; no way to re-probe an environment that changed while the page sat open |

### 1.10 Web — Display (`js/pages/display.js`, `events.js`)

| Control | Where | Handler → backend | Verdict |
| --- | --- | --- | --- |
| Mode segmented (Both / iPad only) | `index.html:191-194`, `events.js:45-50` | `display.mode` (confirmed via modal, `transport.js:9-13`) | Real control, **but disabled in the only state where it would matter** (`display.js:18`: `btn.disabled = mode === 'idle'`). With no stream there is no way to start one from this page — the user must go to Overview |
| Change size (`select`) | `index.html:220-221`, `events.js:60-64` | `display.resolution` | Real control |
| Panel to switch off (`select`) | `index.html:229-230`, `events.js:53-57` | `display.target`; hidden and disabled when there are no targets (`display.js:73-76`) | Real control, honest hiding |
| End session | `index.html:207`, `uplinks.js:12-22` | `display.end_session` | Real control with busy text and result line |
| Size in force / Chosen by / Mode / Profile | `index.html:215-217,240` | state | Status, well labelled |

### 1.11 Web — Streaming (`js/pages/streaming.js`)

| Control | Where | Handler → backend | Verdict |
| --- | --- | --- | --- |
| Sunshine fields (toggle / select / text / number) | `streaming.js:40-107` | `sunshine.set` (`streaming.js:104-107`) | Real control with three defects: (a) the whole form is rebuilt on every `applyState` (`streaming.js:23-37`), so an incoming push destroys the field being typed in; (b) the toggle flips its own class before the server answers (`56`), then is rebuilt from the *old* state on the next push — the switch visibly bounces; (c) no dirty/unsaved marker |
| Restart Now (banner) | `index.html:252-257`, renders on `sunshine.restart_pending` (`streaming.js:13-14`) | `sunshine.restart` | Real control, correctly conditional. This is the pattern the QML page lacks |

### 1.12 Web — Pairing (`js/pages/pairing.js`)

| Control | Where | Handler → backend | Verdict |
| --- | --- | --- | --- |
| Copy PIN | `index.html:276`, `events.js:68-75` | clipboard only | Real control |
| PIN code + "Expires in —" | `index.html:274-277`, `pairing.js:27-47` | `state.sunshine.pin`, then `GET /api/pair/code` | Status with a broken source: the endpoint is loopback-only (comment at `pairing.js:16-17`), so from the iPad the fetch fails and "Expires in —" stays forever while the PIN is shown. A stale PIN with a dash for the timer is worse than no PIN |
| Revoke (per client) | `pairing.js:67-71` | confirm → `POST /api/revoke` (`ui.js:38-51`) | Real control, confirmed |
| Forget stale devices | `index.html:289`, `events.js:243-261` | `POST /api/clients/prune` | Real control, reports the count |
| Client list | `pairing.js:50-77` | `GET /api/clients` on page entry / reload | Status; only refreshed on page entry, after a revoke, or after prune |
| Pair-request banner (Approve / New session) | `index.html:119-128`, `events.js:111-136` | `pairing.pin` / `pairing.clear` | Real controls |

### 1.13 Web — Input (`js/pages/input.js`)

| Control | Where | Handler → backend | Verdict |
| --- | --- | --- | --- |
| Gesture cards | `input.js:12-36` | state | Status |
| Profile toggles (every key in `profiles.toggles`) | `input.js:39-56` | `profile.toggle` | Dead or broken for `large_targets`, `shaded_corners`, `floating_button` (nothing consumes them); additionally the handler closes over `enabled` (`52`), so two taps without an intervening push send the same value twice |

### 1.14 Web — Network (`js/pages/network.js`, `pages/uplinks.js`, `pages/speed.js`)

| Control | Where | Handler → backend | Verdict |
| --- | --- | --- | --- |
| Prefer (`select`) | `index.html:331-332`, `network.js:37-42` | `network.prefer` | Real control; the "— unavailable" option and note explain refusals |
| Hotspot Start / Stop | `index.html:341`, `network.js:27-35,218-224` | `network.hotspot_start` / `_stop`; disabled with `title` when the plan has errors | Real control, honest disabled state |
| Hotspot mode segmented (Off / Shared / Dedicated) | `index.html:344-348`, `network.js:16-24,143-148` | `network.hotspot_mode` (confirmed, `transport.js:17-19`) | Real control; per-option reason shown as `title` and in the note |
| SSID / password / security / band / channel / width / hidden / autostart | `index.html:362-394`, `network.js:47-63` | draft → `applyHotspot` (`287-327`) → `network.hotspot_config`, then rebuild if running | Real control with a proper draft model: "Unsaved: …" / "Nothing to apply." (`265-285`). This is the reference implementation the QML page should copy |
| Apply | `index.html:396`, `network.js:287-327` | as above | Real control; surfaces the radio's refusal (`network.js:305-315`) and a declined width (`321-326`) |
| Uplink Automatic | `index.html:425`, `uplinks.js:35-36` | `uplink.resume_automatic` | Real control |
| Uplink Manual | `index.html:426`, `uplinks.js:37-40` | **nothing** — only `renderUplinkPriority()` | **Status wearing a control's clothes.** It never leaves automatic mode; it merely redraws a list that is already drawn |
| Priority drag list | `index.html:429`, `uplinks.js:166-199` | `uplink.set_priority` on drop | Real control that cannot be used on the target device: HTML5 `dragstart`/`drop` on plain `div`s does not fire for touch drags in Safari on iPad (and the panel is an iPad-first app). On the iPad the priority list is a static list |
| Connection Internet / Streaming checkboxes | `index.html:433-437`, `uplinks.js:211-248` | `uplink.set_connection` (`service.py:2344`) | Real control |
| Force connection + fallback | `index.html:443-450`, `uplinks.js:55-77` | `uplink.force` / `resume_automatic` | Real control |
| Passthrough toggle | `index.html:456-460`, `uplinks.js:45-51` | `uplink.set_passthrough` | Real control |
| Speed Test Run | `index.html:468`, `speed.js:146` | `/api/speed/*` then `speed.report` (`speed.js:402`) | Real control — a measurement, not a refresh |
| Speed advice line | `index.html:526`, `speed.js:24-39` | `fetch('/api/state')` **without the Authorization header** (`28`) | Dead or broken: `/api/state` requires the bearer token, so the request 401s and the paragraph is hidden forever for every paired client |
| Speed values / graph | `index.html:471-535`, `speed.js` | `/api/speed/*`, `localStorage.ib_speed_history` | Status; client-local history, not the server's last measurement |

### 1.15 Web — iPad (`js/pages/ipad.js`)

| Control | Where | Handler → backend | Verdict |
| --- | --- | --- | --- |
| Refresh | `index.html:570`, `events.js:191-203` | `apple.refresh` | Real control that exists only to compensate for the missing push: `state.apple` is otherwise re-read only after commands. This is exactly the banned "rescan" pattern |
| Load tail (device log) | `index.html:608`, `events.js:170-189` | `GET /api/ipad/log?lines=80` | Real control (an explicit fetch of a large, slow resource is legitimate) |
| Device / battery / storage / profiles / crashes | `index.html:574-618`, `ipad.js:95-188` | `state.apple` | Status; `data.stale` is displayed honestly (`ipad.js:129`) |

### 1.16 Web — Telemetry (`js/pages/telemetry.js`)

| Control | Where | Handler → backend | Verdict |
| --- | --- | --- | --- |
| Target segmented (Laptop / iPad / Both) | `index.html:628-630`, `events.js:78-83` | `telemetry.target` | Real control. The renderer knows about a fourth value, `off` (`telemetry.js:22-23`), that no button offers |
| Export CSV | `index.html:652`, `events.js:205-207` | `telemetry.export` | Real control; result only in a toast, no file path |
| Connections matrix / metric table | `index.html:637-647`, `telemetry.js:18-131` | `state.telemetry.rows` via the 2 s chain | Status; this is the only page whose values are genuinely live while it is open |

### 1.17 Web — Settings (`js/pages/settings.js`)

| Control | Where | Handler → backend | Verdict |
| --- | --- | --- | --- |
| Reload app | `index.html:684-687`, `events.js:231-235`, `session.js:8-51` | cache-bust + `location.replace` | **Allowed refresh** — but it is always visible, not conditional on an update existing (§4) |
| Theme buttons | `settings.js:49-59` | `theme.select` | Real control |
| Profile buttons | `settings.js:62-72` | `profile.select` | Real control |
| Revoke (client card) | `settings.js:87-89` | confirm → `/api/revoke` | Real control |
| Auto-approve pairing toggle | `index.html:699-703`, `events.js:86-93` | `pairing.auto` | Real control (optimistic flip, corrected by the next push) |
| Touch profile toggle | `index.html:733`, `events.js:149-156` | `touch.toggle`; disabled when unsupported with an explanation (`ipad.js:26,29-34`) | Real control, honest disabled state |
| Sunshine user / password + Save and test | `index.html:709-717`, `events.js:94-110` | `pairing.credentials`, reports the probe result | Real control |
| Approve (manual PIN) | `index.html:722-723`, `events.js:138-147` | `pairing.pin` | Real control |
| Restart Sunshine (×2) | `index.html:255,768` | `sunshine.restart` | Real control; two identical buttons on two pages |
| Disconnect this device | `index.html:797`, `events.js:215-217` | local session removal (`ui.js:33-37`) | Real control |
| Audit table | `settings.js:94-105` | `state.audit` | Status |

---

## 2. Every refresh, rescan, reload, poll-on-click and timer

### 2.1 Buttons and pull-to-refresh

| Surface | Control | File:line | Effect | Compliant? |
| --- | --- | --- | --- | --- |
| QML Overview | Refresh | `OverviewPage.qml:29-32` | `Controller.refresh()` — same call the 4 s timer makes | No |
| QML Network | Refresh | `NetworkPage.qml:55-57` | ditto | No |
| QML Telemetry | Refresh | `TelemetryPage.qml:28-31` | ditto | No |
| QML Pairing | Refresh | `PairingPage.qml:24-27` | ditto, and it cannot refresh the page's own content | No (and dead) |
| QML Settings → General | Refresh now | `SettingsPage.qml:113-119` | ditto, with a hint admitting the 4 s poll | No |
| QML Overview | Re-check environment | `OverviewPage.qml:120-123` | `refresh_environment()`; the only path to new warnings | Borderline — works, but only because nothing else re-probes |
| Web iPad | Refresh | `index.html:570`, `events.js:191-203` | `apple.refresh`; only path to a re-read of device data | No |
| Web iPad | Load tail | `index.html:608` | explicit log fetch | Yes — it fetches data that was never in `state` |
| Web Settings | Reload app | `index.html:684`, `session.js:8-51` | cache-clear + reload | Allowed in principle; shown unconditionally |
| Web backend banner | Retry | `index.html:67`, `events.js:30`, `session.js:88-103` | `loadState()` + reconnect | Acceptable (recovery after a known disconnect) |
| Web error fallback | Reload (injected) | `index.html:847-855` | page reload | Acceptable (startup failure) |
| Web Pairing | (none) | — | no rescan for a pending request | Missing: the list only changes on page entry or a push |

No pull-to-refresh gesture exists in either UI: there is no `touchmove` reload handler, no
`RefreshView`, no `ptr` class, and `body` sets `overscroll-behavior: contain`
(`styles.css:72`), which also suppresses the browser's own pull-to-refresh. That part of the rule
is met in the web panel; the QML app has no such gesture mechanism at all.

### 2.2 Polling loops

| UI | Loop | Interval | File:line | What it refreshes |
| --- | --- | --- | --- | --- |
| QML | `Timer` in the window | **4000 ms** | `app/main.qml:21-26` | Full `controller.refresh()`: displays, 5 shell probes for connections, Sunshine status, telemetry |
| QML (bridge) | `QTimer` | **5000 ms** | `app/main.py:996-1000` | Emits `telemetryChanged` only; every property bound to it re-reads `_state()` |
| Web | live chain (`refreshLive`) | **2000 ms** floor, ×2 backoff to 30 s, paused when hidden | `js/polling.js:12-82` | `GET /api/state` → `loadTelemetryPage()`, **only when `currentPage === 'telemetry'`** (47) |
| Web | network chain (`pollNetwork`) | **2000 ms** floor, ×2 backoff to 30 s, paused when hidden | `js/polling.js:84-150` | `GET /api/state` → `renderNetworkPage()`, only on the Network page |
| Web | update check | **120 000 ms** + `focus` + `visibilitychange` + page entry | `app.js:30-48`, `session.js:144-170` | Compares `state.app.build` to `localStorage.ib_running` and reloads |
| Web | speed progress | 200 ms during a run | `speed.js:270` | progress bar only (not data) |
| Web | speed under-load probe | 500 ms during a run | `speed.js:309` | latency under load only |
| Server | WS heartbeat | 30 s | `remote.py:668,801` | keepalive only — **no periodic state broadcast** |

---

## 3. Where each displayed value comes from

Legend: **PUSH** = websocket after a command; **POLL** = a loop above; **LOAD** = only when the
page is built or entered; **CONST** = compiled in.

| Value | Desktop (QML) | Web | Verdict |
| --- | --- | --- | --- |
| Sunshine running/stopped | POLL 4 s (`main.qml:25` → `Controller.refresh` 312-377) | PUSH only, or POLL while on Telemetry/Network | Web is stale on Overview/Streaming/Settings until a command or a page that polls |
| Stream live | POLL 4 s | PUSH only | Starting a stream from Moonlight leaves the web Overview saying "Stopped" indefinitely |
| Display mode / resolution | POLL 4 s | PUSH only | Same |
| Host address | POLL 4 s | PUSH only | A cable pull is invisible on the web Overview |
| Connection matrix (rx/tx, latency, link state) | POLL 5 s (`telemetryChanged`) + 4 s refresh | POLL 2 s, Network/Telemetry only | Web needs the user to be *on* the page |
| Telemetry rows | POLL 5 s | POLL 2 s on Telemetry only | Acceptable |
| Hotspot state (shared + dedicated) | POLL 5 s (`main.py:1294-1299` re-read through `_state()`) | POLL 2 s on Network only | The desktop shows a hotspot change from another device within 5 s; the web Overview does not show it at all |
| Automation rules | POLL 5 s | not displayed | — |
| Pairing requests | **event only** (`sunSettingsChanged`), and `refresh()` does not emit it | PUSH only, and `loadPairingPage` early-returns off-page (`pairing.js:14`) | Both fail the "appears within a second" promise on the desktop |
| Known Moonlight clients | event only (`main.py:1222`) | not displayed | QML list is stale until a pairing command runs |
| Browser clients / pairing code | event only (`main.py:1352-1358`) | PUSH + page-entry fetch | — |
| Sunshine config rows | event only (`sunSettingsChanged`) | PUSH + page-entry fetch | Editing `sunshine.conf` by hand is invisible to both |
| Warnings / environment | LOAD (`main.py:134-166`) until "Re-check" | PUSH once | — |
| Application version | **not shown anywhere** in QML | `state.app.version` (`overview.js:13`, `settings.js:12`) | See §4 |
| Web build fingerprint | not applicable | `state.app.build` (`settings.js:16`), plus `localStorage.ib_running` | — |
| Speed summary ("Measured throughput") | POLL 5 s, but the value only changes when a client runs a test | client-local history + server `speed.advice` (broken) | `NetworkPage.qml:255-291` gives "not measured yet" with no action and no timestamp |
| Minimum touch target | CONST `min_target_px` (44/48) | not shown | Presented as a measurement; is a profile constant |
| "Live" pill | — | **hardcoded "Live"** in markup (`index.html:76`), corrected only when the socket opens or closes | First paint lies on a dead network |

---

## 4. Web transport, updates and versioning

**Connection state.** A pill exists (`index.html:76`, `ws.js:58-67`) and shows `Live` or
`Reconnecting...`. It is initialized to `Live` in the markup before any socket exists. There is no
third state: after `wsReconnectMaxAttempts` the loop gives up (`ws.js:43-48`), the banner and a
toast appear, and the pill is left reading "Reconnecting..." forever. The desktop app has no
equivalent at all — `StatusBar.qml:25-31` only colours a dot by `sunshineStatus`; a dead web
server, a dead state feed and a healthy one look identical.

**Reconnect.** Exponential: `1000 ms × 1.5^(n-1)`, capped at 30 s, 10 attempts, then stop
(`ws.js:43-56`, constants at `core.js:12-16`). No jitter, so several tablets reconnect in lockstep
after a host reboot. No resync on reconnect: the `open` handler (`ws.js:14-18`) resets the attempt
counter, clears the banner and sets the pill — it never calls `loadState()`. Everything that
changed while the socket was down stays wrong until a command happens or the user visits Network
or Telemetry. That is the single most damaging gap in the panel.

**Server-side push.** `_broadcast_event` (`remote.py:1033-1043`) sends a full state snapshot
**only** for `event == "command"`. Nothing pushes on a timer, on a udev/netlink event, or on a
child-process change. Consequently "live" in this product means "live after you did something",
except on the two pages that poll.

**Service worker / manifest / cache.**
- No service worker is registered anywhere. The only SW code unregisters existing ones
  (`session.js:34-37`). There is no offline cache and no precache manifest, so the "installed app"
  is a home-screen bookmark.
- `manifest.webmanifest` names the app **"iPad Bridge" / "Bridge"** while every screen says
  Sunbeam. `start_url: "/"`, `display: standalone`, `theme_color` fixed at `#4da6ff` (the theme
  system overrides the runtime meta tag, `core.js:151`, but not the manifest). The manifest carries
  no version or build field.
- Cache headers: `index.html` is served `no-store, must-revalidate` (`remote.py:895-899`); `.js`,
  `.css`, `.html`, `.webmanifest` get `no-cache, must-revalidate` (`904-905`). `index.html` is
  rewritten on the fly so every local `src`/`href` gains `?v=<bundle hash>` (`remote.py:883-894`,
  stamp at `913+`).
- Update path: on load, on `focus`, on `visibilitychange`, when entering Telemetry, and every
  120 s, the client fetches `/api/state`, compares `state.app.build` with `localStorage.ib_running`
  and calls `reloadClient(null)` if they differ (`session.js:144-170`, `app.js:30-48`). A guard
  limits auto-reload to one per 30 s (`session.js:148`). `reloadClient` probes the server, deletes
  all caches, unregisters SWs, then navigates with `?v=<timestamp>` (`session.js:13-45`).
- The manual "Reload app" button (`index.html:684`) is **always** shown. The rule allows it only
  when an update exists; `settings.js:27-41` already knows whether one does and writes
  "Up to date — build …", but does not hide the button.

**Versions shown.** Application version: web Overview and Settings (`overview.js:13`,
`settings.js:12`, source `state.app.version` ← `service.py:1074`). Web build fingerprint: Settings
only (`settings.js:16-25`, "build served" and "running (served: …)"). Backend version is the same
number as the app version — the panel and the service are one process, so there is no separate
backend badge; the build hash is the only thing that distinguishes "panel files" from "running
service". The desktop app shows **no version and no build at all** anywhere in QML.

---

## 5. Cross-UI disagreements, terminology, touch targets, dead disabled states

### 5.1 Desktop vs web

| Topic | Desktop (QML) | Web |
| --- | --- | --- |
| Pages | Overview, Display, Streaming, Pairing, Input, Network, Telemetry, Settings (8) | Overview, Display, Streaming, Pairing, Input, Network, **iPad**, Telemetry, Settings (9); `main.qml:44-91` has no iPad page |
| Display modes | Three: iPad only / Extended / **Idle** (`DisplayPage.qml:33-37`) | Two: **Both** / iPad only (`index.html:192-193`); idle is a derived state. Same state, two vocabularies ("Extended" vs "Both") |
| Mode when idle | Selectable (`Segment.onPicked` always enabled) | Both buttons disabled (`display.js:18`) — a dead end on the page dedicated to display |
| Hotspot | Two cards, Start/Stop in each; band/width/channel are a silent draft | One card, Off/Shared/Dedicated + explicit Apply with dirty/error state |
| Hotspot naming | "Sunbeam" SSID hardcoded (`NetworkPage.qml:120,193`) | Editable SSID, defaults from the plan |
| Throughput | Read-only summary, "run it from the iPad" (`NetworkPage.qml:253`) | Full speed-test card with history |
| Uplink | Not represented anywhere in QML | Full card: priority, per-connection flags, force, passthrough |
| Destructive actions | No confirmation (Restart Sunshine, change mode, revoke) | Modal confirmation for every disruptive command (`transport.js:9-13,24-37`) |
| Errors | `service.execute` result discarded in `setDisplayMode`, `setDisplayTarget`, `setResolution`, `startStream`, `stopStream`, `saveSunSetting` | Toast/banner with the server's text |
| Version / build | None | Shown on two pages |
| Connection health | None | Pill + backend banner |

### 5.2 Terminology vs `docs/GLOSSARY.md`

| UI text | Where | Glossary says |
| --- | --- | --- |
| "iPad" as a page name and as a device class (`DisplayPage.qml:34`, `index.html:565`, nav item) | both | **Client** — iPad is one client, and the app supports Android/Windows/Moonlight |
| "iPad only" as a mode name | both | acceptable as a label only if it means "client only"; the glossary would prefer *Client only* |
| "PIN" everywhere (web: 12 occurrences; QML: `PairingPage.qml:115,130-138`) | both | **pairing code**, never "PIN" |
| "Laptop" (`TelemetryPage.qml:41`, `NetworkPage.qml:53`, segment labels) | both | **Host** |
| "device" / "devices" for clients (`index.html:283,289,677`, `input.js`, `ipad.js`) | web | **Client** |
| "Remote interface" (`PairingPage.qml:31`) | QML | no term defined; should be *web panel* |
| "server" in user-facing strings (`session.js:15,25,37`) | web | never "server"; **Host** |
| App name: manifest "iPad Bridge"/"Bridge" (`manifest.webmanifest`) | web | product name is **Sunbeam** |
| "Both" vs "Extended" | web vs QML | one term required (glossary has no entry; pick *Extended*) |
| "touch targets" / "Shaded corners" / "Floating control bar" | QML Input | undefined terms, and all three are inert (§1.5) |

Writing-rule violations also appear in defaults: `NetworkPage.qml:99` and the web hotspot card
state recommended values inconsistently; `docs/GLOSSARY.md` rule 2 asks for "Recommended: …" in
the text, which only the uplink card does (`index.html:422`).

### 5.3 Touch targets below 44 px

| Surface | Element | Size | File:line |
| --- | --- | --- | --- |
| QML | Sunshine field controls (ComboBox, Toggle, TextField inside `SunField`) | **34 px** | `components/SunField.qml:38-39` (used by Streaming 48-77 and Network 243-247) |
| QML | Settings category rows | **34 px** | `pages/SettingsPage.qml:58` |
| QML | Page-level `ComboBox` / `SpinBox` (connection, band, width, channel, target, resolution) | Qt default (~40 px), never raised | `NetworkPage.qml:72,156,166,176`; `DisplayPage.qml:48,74` |
| QML | Pairing PIN `TextField` | default height, 18 px text | `PairingPage.qml:130-138` |
| Web | `.btn-compact` — Start/Stop hotspot, Apply, Run, Retry, iPad Refresh, Approve, New session, Keyboard, Restore Desktop | **36 px** | `styles.css:1305-1310` |
| Web | `.text-input` — hotspot SSID/password, auth code/name, Sunshine credentials, manual PIN | **40 px**, font `0.9rem` (<16 px → iOS zooms on focus) | `styles.css:1711-1719` |
| Web | `.toggle-switch` visual track (the wrapping `<label class="toggle">` is the hit area, so acceptable) | 48×28 visual | `styles.css:792-796` |

`.btn-small` has no size rule of its own outside the narrow-screen media query (`styles.css:1852`),
so inline Revoke buttons inherit the 44 px `.btn` height and are not offenders.

The profile claims 44 px (`device_profile.py:55`) and one profile claims 48
(`device_profile.py:180`); the UI violates both.

### 5.4 Disabled controls, with and without a reason

| Control | Disabled when | Reason visible? | Verdict |
| --- | --- | --- | --- |
| Web display mode buttons | `mode === 'idle'` (`display.js:18`) | Note says "No stream is running, so the laptop panel is on its own" — but offers no way to start one | Dead end |
| Web hotspot Start | plan errors (`network.js:222-223`) | `title` only (invisible on touch) plus the problems list | Weak |
| Web hotspot Apply | not dirty | "Nothing to apply." (`network.js:283`) | Correct |
| Web touch toggle | `!touch.supported` | Explicit reason (`ipad.js:29-34`) | Correct |
| Web target select | no targets / idle | Note (`display.js:77-79`) | Correct |
| QML Pairing Approve / New session | no pending request | Explanatory row + field disabled | Correct |
| QML Network Stop (×2) | not running | Self-evident label | Correct |
| QML theme "Selected" | current theme | Label says "Selected" | Correct |
| QML hotspot state "Stop" | `sharedHotspot.active` false | — | Correct |
| QML `StatusPill` labels | never disabled | n/a | Correct |

The only control that is disabled *and* blocks the user's next step is the web Display mode pair.

---

## 6. Redesign

Three cross-cutting changes make the page-level proposals possible:

1. **Push, not poll.** Broadcast state on a 1-2 s coalescing timer in `RemoteRuntime`
   (`remote.py:1002-1043`) in addition to post-command broadcasts, and add `loadState()` to the
   websocket `open` handler. That deletes the need for the 2 s telemetry/network chains
   (`polling.js`), the web iPad Refresh, the QML Refresh buttons and the 4 s `main.qml` timer.
   Degrade gracefully: keep a 10 s safety poll only while the socket is not `OPEN`.
2. **One source per concept.** Merge the QML pair of hotspot cards, and make the desktop reuse the
   web's draft model (dirty list + Apply + server refusal). Delete duplicated surfaces rather than
   keeping two UIs in sync by hand.
3. **Status is a badge, not a chooser.** Any value the system owns (mode in force, channel the
   radio actually used, measured throughput, link generation) is a badge with a timestamp, never a
   select or a segmented control.

### 6.1 Network

**Becomes a read-only header (badges, pushed):** client link badge (USB-C 3.2 / Wi-Fi 5 GHz ch 44 /
Hotspot / Ethernet), host address, uplink badge with latency, and a single "path" line:
`iPad → USB-C (USB 3.2, 5 Gb/s) → Host → Ethernet`. This replaces the "Path to client" detail grid
(`index.html:321-328`) and the duplicate `Connection` card in QML (`NetworkPage.qml:60-95`).

**Becomes a priority list (the page's primary interaction):**
- Uplink: `Automatic | Priority` as a real two-state control. `Priority` is the only way into the
  list; today's "Manual" button does nothing (`uplinks.js:37-40`) and the list is already visible.
- Rows are reorderable with **up/down buttons plus long-press drag**, not HTML5 drag, so it works
  on an iPad. Each row shows: interface, internet yes/no, negotiated speed, and two switches
  (Internet, Streaming) — merging the current `Connections` details block into the same list
  instead of a second hidden section.
- A single line under the list: "A preferred connection is used only while it is connected."
  (already exists as `network-prefer-note`).

**Removed:**
- QML: the two hotspot cards collapse into one; both `Refresh` buttons; the duplicate connection
  `ComboBox` on Overview.
- Web: the separate "Force connection (advanced)" select (subsumed by the priority list — pinning
  is "move to top and lock"); `network-prefer` as a second, conflicting preference. If client-link
  preference is kept, rename it **Preferred client link** and put it in the read-only header as a
  one-line badge with a change menu.
- Both: the "Measured throughput" block becomes one line with a timestamp and origin
  ("12:04, measured by iPad over Wi-Fi") and a `Measure now` action on the client that actually
  owns that link; the host page stops pretending it can show a client's measurement without one.

**Hotspot** keeps exactly three controls: mode segmented (Off / Shared / Dedicated), a Start/Stop
button whose label is the state verb, and an Advanced disclosure containing SSID, password,
security, band, channel, width, hidden, autostart, **with the web's `Unsaved: …` / `Apply` model
copied to QML**. Per-option refusals stay as inline notes, not `title` tooltips.

### 6.2 Display

**Read-only badges:** `Mode in force` (No session / Client only / Extended), `Size in force` and
`Chosen by` ("2560×1600, asked for by the iPad"), `Output in use`, `Profile` — all pushed. This is
already how the web page's detail grid reads (`index.html:215-217`); the QML page needs the same
rows instead of a "Minimum touch target: 44 px" pseudo-measurement.

**Controls, in this order:**
1. Mode: a two-state segmented (Client only / Extended) with `Idle` removed from both UIs — idle is
   the absence of a session, not a mode. When there is no session, the control is replaced by a
   `Start session` button in the same slot (fixes `display.js:18`), so the page is never a dead end.
2. Size: one select with the first option "Match the client" and presets below a separator; the
   in-force value as a badge underneath, with the sentence from `display.js:57-59`.
3. Panel to switch off: visible only when there is more than one physical output and a session
   exists; hidden otherwise (keep `display.js:73-76`).
4. Session card with `End session` and its result line (already good, `uplinks.js:12-22`).

**Removed:** the QML mode `Idle` entry; the duplicate "Resolution" status row on Overview (the
badge on Display is the owner); the "Panel Output" card when it has no content.

### 6.3 Streaming

**Read-only:** a "Restart pending" banner with the count of unsaved fields, and a per-group summary
of what Sunshine is actually running (e.g. "NVENC, 1440p, 60 fps — running since 09:12").

**The form becomes a transaction:**
- Fields edit a local draft; nothing is written on blur.
- Each dirty field gets an "unsaved" dot; a sticky bar at the bottom reads `3 unsaved changes` with
  `Apply` and `Restart Sunshine`.
- Apply writes via `sunshine.set`; a refusal is shown **under the field**, with the server's reason,
  and the field reverts to the value read back from the config. This closes the QML defect where
  the error string is discarded (`SunField.qml:49,57,65`) and the web defect where the form is
  rebuilt mid-typing (`streaming.js:23-37`).
- Restart is offered only from that bar and from the pending banner — the QML header button
  (`StreamingPage.qml:33-36`) moves there, so it cannot be pressed with nothing to apply.

**Removed:** per-field save-on-blur (web), per-field save-on-`onEditingFinished` (QML), the
optimistic toggle flip (`streaming.js:56`), the duplicate `Restart Sunshine` on Settings
(`index.html:768`), and the always-visible web "Reload app" (it becomes conditional on
`running !== served`).

---

## 7. Machine-readable findings

```json
[
  {"page":"Overview","ui":"qml","control":"Start stream / Stop stream","file_line":"app/qml/pages/OverviewPage.qml:24","verdict":"Real control","fix":"Keep. Add a busy state and surface the command error instead of discarding it."},
  {"page":"Overview","ui":"qml","control":"Refresh","file_line":"app/qml/pages/OverviewPage.qml:29","verdict":"Dead or broken","fix":"Remove. The 4 s timer at app/main.qml:21 already calls controller.refresh(); replace with push and delete both."},
  {"page":"Overview","ui":"qml","control":"Interface combo box","file_line":"app/qml/pages/OverviewPage.qml:93","verdict":"Real control","fix":"Keep one copy only: move to Network as 'Preferred client link' and remove from Overview."},
  {"page":"Overview","ui":"qml","control":"Re-check environment","file_line":"app/qml/pages/OverviewPage.qml:120","verdict":"Real control","fix":"Rename 'Run diagnostics', show the probe timestamp, and run it once at startup so warnings are not load-only."},
  {"page":"Display","ui":"qml","control":"Mode segmented (iPad only / Extended / Idle)","file_line":"app/qml/pages/DisplayPage.qml:31","verdict":"Real control","fix":"Drop the Idle option (idle = no session), rename Extended to match the web, and show the refusal when service.execute fails."},
  {"page":"Display","ui":"qml","control":"Target output combo box","file_line":"app/qml/pages/DisplayPage.qml:48","verdict":"Real control","fix":"Hide when fewer than two outputs exist, as the web page does at js/pages/display.js:73."},
  {"page":"Display","ui":"qml","control":"Resolution combo box","file_line":"app/qml/pages/DisplayPage.qml:74","verdict":"Real control","fix":"Sync currentIndex on displayModeChanged, not only Component.onCompleted, or it shows a stale size after a client change."},
  {"page":"Streaming","ui":"qml","control":"Restart Sunshine (page header)","file_line":"app/qml/pages/StreamingPage.qml:33","verdict":"Real control","fix":"Move into a 'N unsaved changes — Restart to apply' bar so it exists only when something is pending; confirm the restart."},
  {"page":"Streaming","ui":"qml","control":"Sunshine fields (choice/toggle/number/text)","file_line":"app/qml/components/SunField.qml:41","verdict":"Real control","fix":"Keep, but make them draft+Apply, show the returned error under the field, and revert the field to the value read back from the config."},
  {"page":"Pairing","ui":"qml","control":"Refresh","file_line":"app/qml/pages/PairingPage.qml:24","verdict":"Dead or broken","fix":"Remove. refresh() does not emit sunSettingsChanged, so it cannot update pairing requests or clients; push them instead."},
  {"page":"Pairing","ui":"qml","control":"New code","file_line":"app/qml/pages/PairingPage.qml:76","verdict":"Real control","fix":"Keep; show the new code in place and announce the rotation."},
  {"page":"Pairing","ui":"qml","control":"Copy address","file_line":"app/qml/pages/PairingPage.qml:80","verdict":"Real control","fix":"Keep; the disabled state is honest because the address row explains why."},
  {"page":"Pairing","ui":"qml","control":"Revoke (per browser client)","file_line":"app/qml/pages/PairingPage.qml:97","verdict":"Real control","fix":"Add a confirmation — the web panel confirms every revoke."},
  {"page":"Pairing","ui":"qml","control":"PIN text field","file_line":"app/qml/pages/PairingPage.qml:130","verdict":"Real control","fix":"Rename to 'pairing code' per GLOSSARY.md and raise the field height to 44 px."},
  {"page":"Pairing","ui":"qml","control":"New session","file_line":"app/qml/pages/PairingPage.qml:142","verdict":"Real control","fix":"Keep; it already reports success and failure inline."},
  {"page":"Pairing","ui":"qml","control":"Approve","file_line":"app/qml/pages/PairingPage.qml:153","verdict":"Real control","fix":"Keep; disable rule (>=4 chars) and inline result are correct."},
  {"page":"Input","ui":"qml","control":"Large touch targets toggle","file_line":"app/qml/pages/InputPage.qml:54","verdict":"Dead or broken","fix":"Remove, or wire it to a real metric source (min_target_px + CSS/QML sizing). Nothing reads the stored key today."},
  {"page":"Input","ui":"qml","control":"Shaded corners toggle","file_line":"app/qml/pages/InputPage.qml:62","verdict":"Dead or broken","fix":"Remove until a consumer exists; storing a preference that changes nothing is the exact failure this audit targets."},
  {"page":"Input","ui":"qml","control":"Floating control bar toggle","file_line":"app/qml/pages/InputPage.qml:70","verdict":"Dead or broken","fix":"Remove, or implement the floating bar and let the switch control it."},
  {"page":"Network","ui":"qml","control":"Refresh","file_line":"app/qml/pages/NetworkPage.qml:55","verdict":"Dead or broken","fix":"Remove; the page's values arrive on telemetryChanged and the 4 s timer already re-probes."},
  {"page":"Network","ui":"qml","control":"Connection combo box","file_line":"app/qml/pages/NetworkPage.qml:72","verdict":"Real control","fix":"Keep as the single 'Preferred client link' control; remove the Overview duplicate."},
  {"page":"Network","ui":"qml","control":"Start alongside (shared hotspot)","file_line":"app/qml/pages/NetworkPage.qml:117","verdict":"Real control","fix":"Fold into the single hotspot card as the 'Shared' mode, rather than a second Start/Stop pair."},
  {"page":"Network","ui":"qml","control":"Stop (shared hotspot)","file_line":"app/qml/pages/NetworkPage.qml:123","verdict":"Real control","fix":"Same merge as above; disabled state is honest."},
  {"page":"Network","ui":"qml","control":"Hotspot band combo box","file_line":"app/qml/pages/NetworkPage.qml:156","verdict":"Preference setting","fix":"Keep as draft but show 'Unsaved: band' and require Apply, copying the web model at js/pages/network.js:265."},
  {"page":"Network","ui":"qml","control":"Hotspot width combo box","file_line":"app/qml/pages/NetworkPage.qml:166","verdict":"Preference setting","fix":"Same: draft plus dirty indicator; today choosing 160 MHz looks applied while the radio keeps the old width."},
  {"page":"Network","ui":"qml","control":"Hotspot channel spin box","file_line":"app/qml/pages/NetworkPage.qml:176","verdict":"Preference setting","fix":"Same draft/Apply treatment; also offer the allowed channel list from the capability matrix instead of 0-233."},
  {"page":"Network","ui":"qml","control":"Hotspot Start / Restart","file_line":"app/qml/pages/NetworkPage.qml:188","verdict":"Real control","fix":"Keep; change label to the state verb and keep the inline error."},
  {"page":"Network","ui":"qml","control":"Hotspot Stop","file_line":"app/qml/pages/NetworkPage.qml:197","verdict":"Real control","fix":"Keep."},
  {"page":"Network","ui":"qml","control":"Automation toggles","file_line":"app/qml/pages/NetworkPage.qml:232","verdict":"Real control","fix":"Keep; add a one-line explanation of when the rule last fired."},
  {"page":"Network","ui":"qml","control":"Sunshine network fields","file_line":"app/qml/pages/NetworkPage.qml:243","verdict":"Real control","fix":"Same draft/Apply and error surfacing as the Streaming page."},
  {"page":"Network","ui":"qml","control":"Measured throughput values","file_line":"app/qml/pages/NetworkPage.qml:255","verdict":"Dead or broken","fix":"Replace with one timestamped line (who measured, when) plus a 'Measure now' action on the client path; the host cannot measure the client link."},
  {"page":"Telemetry","ui":"qml","control":"Export CSV","file_line":"app/qml/pages/TelemetryPage.qml:24","verdict":"Real control","fix":"Keep; show the returned path or 'saved to …' so the click has an observable result."},
  {"page":"Telemetry","ui":"qml","control":"Refresh","file_line":"app/qml/pages/TelemetryPage.qml:28","verdict":"Dead or broken","fix":"Remove; telemetry is re-read by the 5 s QTimer in app/main.py:996."},
  {"page":"Telemetry","ui":"qml","control":"Target segmented","file_line":"app/qml/pages/TelemetryPage.qml:38","verdict":"Real control","fix":"Keep; align the option set with the web (both lack the backend's 'off' value)."},
  {"page":"Telemetry","ui":"qml","control":"Live metric status pills","file_line":"app/qml/pages/TelemetryPage.qml:152","verdict":"Status wearing a control's clothes","fix":"Render values as plain text and keep the pill for health only; a green pill for any present value hides the warn/bad state."},
  {"page":"Settings","ui":"qml","control":"Category rows","file_line":"app/qml/pages/SettingsPage.qml:58","verdict":"Real control","fix":"Raise row height from 34 px to 44 px."},
  {"page":"Settings","ui":"qml","control":"Refresh now","file_line":"app/qml/pages/SettingsPage.qml:118","verdict":"Dead or broken","fix":"Remove; the hint above it already says the UI polls every four seconds."},
  {"page":"Settings","ui":"qml","control":"Theme Use / Selected","file_line":"app/qml/pages/SettingsPage.qml:151","verdict":"Real control","fix":"Keep."},
  {"page":"Settings","ui":"qml","control":"Theme Remove","file_line":"app/qml/pages/SettingsPage.qml:157","verdict":"Real control","fix":"Add a confirmation; deleting a custom theme is irreversible."},
  {"page":"Settings","ui":"qml","control":"Import theme","file_line":"app/qml/pages/SettingsPage.qml:175","verdict":"Real control","fix":"Keep; it already reports the refusal reason."},
  {"page":"Settings","ui":"qml","control":"Open folder","file_line":"app/qml/pages/SettingsPage.qml:176","verdict":"Real control","fix":"Keep."},
  {"page":"Settings","ui":"qml","control":"Create example","file_line":"app/qml/pages/SettingsPage.qml:182","verdict":"Real control","fix":"Keep; report the path written."},
  {"page":"Settings","ui":"qml","control":"Profile Use / Selected","file_line":"app/qml/pages/SettingsPage.qml:205","verdict":"Real control","fix":"Keep."},
  {"page":"Settings","ui":"qml","control":"Profile toggles (4 switches)","file_line":"app/qml/pages/SettingsPage.qml:216","verdict":"Dead or broken","fix":"Remove the three inert keys; keep gesture_remap only if it is consumed. Do not duplicate the Input page switches here."},
  {"page":"Settings","ui":"qml","control":"Restart Sunshine","file_line":"app/qml/pages/SettingsPage.qml:266","verdict":"Real control","fix":"Keep, but merge with the Streaming pending bar so there is one restart affordance."},
  {"page":"Settings","ui":"qml","control":"Open log","file_line":"app/qml/pages/SettingsPage.qml:267","verdict":"Real control","fix":"Keep."},
  {"page":"Settings","ui":"qml","control":"Helper status pill","file_line":"app/qml/pages/SettingsPage.qml:291","verdict":"Status wearing a control's clothes","fix":"Keep as status, but re-read helper_available on the push timer; it is bound to sunSettingsChanged only."},
  {"page":"Overview","ui":"web","control":"Start / Stop Stream","file_line":"app/web/index.html:173","verdict":"Real control","fix":"Keep; it is the only place a session can be started, so link it from Display."},
  {"page":"Display","ui":"web","control":"Mode segmented (Both / iPad only)","file_line":"app/web/index.html:191","verdict":"Real control","fix":"Stop disabling both buttons when idle (js/pages/display.js:18); replace them with 'Start session' in the same slot. Rename Both to Extended."},
  {"page":"Display","ui":"web","control":"Change size select","file_line":"app/web/index.html:220","verdict":"Real control","fix":"Keep."},
  {"page":"Display","ui":"web","control":"Panel to switch off select","file_line":"app/web/index.html:229","verdict":"Real control","fix":"Keep; already hidden when there is nothing to choose."},
  {"page":"Display","ui":"web","control":"End session","file_line":"app/web/index.html:207","verdict":"Real control","fix":"Keep; busy state and result line are correct."},
  {"page":"Streaming","ui":"web","control":"Sunshine fields","file_line":"app/web/js/pages/streaming.js:40","verdict":"Real control","fix":"Make it a draft+Apply form; stop rebuilding on every applyState (focus loss) and stop flipping the toggle before the server answers."},
  {"page":"Streaming","ui":"web","control":"Restart Now (pending banner)","file_line":"app/web/index.html:255","verdict":"Real control","fix":"Keep; this conditional banner is the pattern the QML page should copy."},
  {"page":"Pairing","ui":"web","control":"Copy PIN","file_line":"app/web/index.html:276","verdict":"Real control","fix":"Keep; rename PIN to pairing code."},
  {"page":"Pairing","ui":"web","control":"PIN expiry line","file_line":"app/web/js/pages/pairing.js:27","verdict":"Dead or broken","fix":"Remove the loopback-only /api/pair/code fetch and its 'Expires in —' line, or move expiry into the state snapshot so it works from the iPad."},
  {"page":"Pairing","ui":"web","control":"Revoke client","file_line":"app/web/js/pages/pairing.js:67","verdict":"Real control","fix":"Keep."},
  {"page":"Pairing","ui":"web","control":"Forget stale devices","file_line":"app/web/index.html:289","verdict":"Real control","fix":"Keep; it reports how many were removed."},
  {"page":"Input","ui":"web","control":"Profile toggles","file_line":"app/web/js/pages/input.js:39","verdict":"Dead or broken","fix":"Remove the inert keys (large_targets, shaded_corners, floating_button); for the rest, send the current state instead of the captured closure value."},
  {"page":"Network","ui":"web","control":"Prefer select","file_line":"app/web/index.html:331","verdict":"Real control","fix":"Rename 'Preferred client link' per GLOSSARY.md and move beside the path badge."},
  {"page":"Network","ui":"web","control":"Hotspot Start / Stop","file_line":"app/web/index.html:341","verdict":"Real control","fix":"Keep; disabled reason is title-only, so also print the first plan error next to the button."},
  {"page":"Network","ui":"web","control":"Hotspot mode segmented","file_line":"app/web/index.html:344","verdict":"Real control","fix":"Keep; it is the correct single control for Off/Shared/Dedicated."},
  {"page":"Network","ui":"web","control":"Hotspot tuning fields (SSID/password/security/band/channel/width/hidden/autostart)","file_line":"app/web/index.html:362","verdict":"Preference setting","fix":"Keep the draft model; it is the reference implementation. Add per-field validation messages instead of one note."},
  {"page":"Network","ui":"web","control":"Apply (hotspot)","file_line":"app/web/index.html:396","verdict":"Real control","fix":"Keep; surface the declined-width result inline, not only as a toast."},
  {"page":"Network","ui":"web","control":"Uplink Automatic","file_line":"app/web/index.html:425","verdict":"Real control","fix":"Keep."},
  {"page":"Network","ui":"web","control":"Uplink Manual","file_line":"app/web/index.html:426","verdict":"Status wearing a control's clothes","fix":"Replace with a real 'Priority' mode that persists, or delete it; today it only redraws the list (uplinks.js:37-40)."},
  {"page":"Network","ui":"web","control":"Priority drag list","file_line":"app/web/index.html:429","verdict":"Dead or broken","fix":"HTML5 drag does not fire on iOS touch. Replace with up/down buttons plus long-press drag."},
  {"page":"Network","ui":"web","control":"Connection Internet / Streaming checkboxes","file_line":"app/web/index.html:433","verdict":"Real control","fix":"Keep, but merge into the priority rows instead of a separate hidden section."},
  {"page":"Network","ui":"web","control":"Force connection select","file_line":"app/web/index.html:443","verdict":"Real control","fix":"Fold into the priority list as a lock toggle on the top row; two ways to pick a preferred connection confuse."},
  {"page":"Network","ui":"web","control":"Passthrough toggle","file_line":"app/web/index.html:456","verdict":"Real control","fix":"Keep; it reflects uplink.passthrough_enabled on push."},
  {"page":"Network","ui":"web","control":"Speed Test Run","file_line":"app/web/index.html:468","verdict":"Real control","fix":"Keep; a measurement is not a refresh."},
  {"page":"Network","ui":"web","control":"Speed advice line","file_line":"app/web/js/pages/speed.js:28","verdict":"Dead or broken","fix":"fetch('/api/state') has no Authorization header and always 401s; use this.state.speed.advice instead."},
  {"page":"iPad","ui":"web","control":"Refresh","file_line":"app/web/index.html:570","verdict":"Dead or broken","fix":"Remove once Device data is pushed; until then rename 'Read device now' and show the read timestamp."},
  {"page":"iPad","ui":"web","control":"Load tail","file_line":"app/web/index.html:608","verdict":"Real control","fix":"Keep; it fetches data that was never in state."},
  {"page":"Telemetry","ui":"web","control":"Target segmented","file_line":"app/web/index.html:628","verdict":"Real control","fix":"Keep; add the 'Off' option the renderer already handles (telemetry.js:22)."},
  {"page":"Telemetry","ui":"web","control":"Export CSV","file_line":"app/web/index.html:652","verdict":"Real control","fix":"Keep; report the filename or path in the toast."},
  {"page":"Settings","ui":"web","control":"Reload app","file_line":"app/web/index.html:684","verdict":"Real control","fix":"Show only when running !== served (settings.js:27 already knows), per the one allowed refresh."},
  {"page":"Settings","ui":"web","control":"Theme buttons","file_line":"app/web/js/pages/settings.js:57","verdict":"Real control","fix":"Keep."},
  {"page":"Settings","ui":"web","control":"Profile buttons","file_line":"app/web/js/pages/settings.js:70","verdict":"Real control","fix":"Keep."},
  {"page":"Settings","ui":"web","control":"Auto-approve pairing toggle","file_line":"app/web/index.html:701","verdict":"Real control","fix":"Keep; stop flipping the class before the command returns."},
  {"page":"Settings","ui":"web","control":"Touch profile toggle","file_line":"app/web/index.html:733","verdict":"Real control","fix":"Keep; the disabled reason is explicit and correct."},
  {"page":"Settings","ui":"web","control":"Restart Sunshine (settings copy)","file_line":"app/web/index.html:768","verdict":"Real control","fix":"Remove the duplicate; one restart affordance on Streaming."}
]
```
