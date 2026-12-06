# Architecture

Sunbeam is a PySide6/Qt Quick application plus a shell helper. The app runs as the
desktop user. One small root helper changes DRM connector state. Everything else is
an adapter over tools the system already owns: KWin, kscreen-doctor, NetworkManager,
iw, ufw, and Sunshine.

## Runtime pieces

```
Qt Quick UI (app/main.qml, app/qml/)
        │
app/main.py Controller ────────────────┐
        │                              │
        ▼                              ▼
app/core/service.py AppService    app/core/vdisplay.py
        │                              │
        ├── display / kscreen / connectors / touch / theme
        ├── network / uplink / hotspot / shared AP / firewall
        ├── sunshine / sunshine settings / pairing
        ├── remote server (aiohttp) ◄── app/web/ (browser)
        └── telemetry collectors

Sunshine prep/undo ──► scripts/vdisplay ──► krfb-virtualmonitor
                                          └► kscreen-doctor
                                          └► display-priv (sudo) ──► /sys/class/drm
```

`AppService` is the single command surface. The desktop UI calls it locally; the web
panel calls the same commands over HTTP. Both end in the same handlers, audit log, and
state broadcast.

## Entry points and UI

| Path | Responsibility |
|---|---|
| `app/main.py` | `Controller` (state, display/hotspot actions, QML bindings), `build_engine()`, `main()`, `--self-check` |
| `app/remote_main.py` | headless entry point for the web server; builds a controller, service, and server without Qt |
| `app/main.qml` | window, navigation, page host |
| `app/qml/pages/*.qml` | Overview, Display, Network, Input, Pairing, Streaming, Telemetry, Settings |
| `app/qml/components/*.qml` | buttons, cards, toggles, segmented controls, sidebar, status bar, pills |
| `app/qml/InfoPanel.qml`, `TelemetryCard.qml` | reusable panels |
| `app/ui/info_panel.py` | Python-side info panel model |
| `app/web/` | static web panel: `index.html`, `app.js`, `styles.css`, manifest, icons |

## Core modules

| Module | Responsibility |
|---|---|
| `service.py` | command dispatch, state snapshot, audit, pairing orchestration, touch and vdisplay watches |
| `display.py` | display-mode planning: which connector ops and which `kscreen-doctor` argv |
| `kscreen.py` | parse `kscreen-doctor -o`; identify the panel and portal/virtual outputs |
| `connectors.py` | scan `/sys/class/drm`, plan and verify connector on/off |
| `vdisplay.py` | typed wrapper around `scripts/vdisplay`; reads `vdisplay.conf` |
| `touch_profile.py` | KDE touch/input settings applied only while solo mode is live |
| `theme.py` | built-in and user themes, contrast validation |
| `connection.py`, `connection_probe.py` | detect USB, Ethernet, Wi-Fi, hotspot candidates from `nmcli`/`ip` output |
| `uplinks.py` | choose the internet uplink, plan NAT, avoid flapping |
| `clientpath.py` | decide which path reaches the client and which reaches the internet |
| `net.py` | NetworkManager profiles and ufw rule parsing/application |
| `netstats.py` | per-interface counters from procfs/sysfs |
| `netcaps.py` | parse `iw list` / `iw reg get` into bands, channels, widths |
| `wifi_caps.py` | pure capability model, AP validation, AP info parsing |
| `channelscan.py`, `channel_health.py` | pick and score a channel from scan data |
| `hotspot_plan.py` | hotspot configuration model and legal band/channel/width decisions |
| `hotspot_config.py` | validate a hotspot config and generate the `nmcli` argv |
| `hotspot_runtime.py` | create, start, stop the NetworkManager `sunbeam-hotspot` profile |
| `hotspot_ui.py` | shape capability data for the UI |
| `shared_ap.py` | hostapd + dnsmasq access point on the uplink radio, with crash-recovery state |
| `automation.py` | rules that start/stop the hotspot (`lan_lost`, `lan_back`, `schedule`, `while_streaming`) |
| `sunshine.py` | Sunshine status, config parsing, start/stop/restart, encoder detection |
| `sunshine_settings.py` | read/write Sunshine's `sunshine.conf` fields shown in the UI |
| `sunshine_pair.py` | submit Moonlight PINs through Sunshine's web API, adopt clients |
| `remote.py` | aiohttp server: auth, pairing, Host/Origin checks, state cache, websocket |
| `remote_runtime.py` | runs the server on its own thread and event loop; mDNS name, addresses |
| `apple.py` | iPad identity and crash logs through libimobiledevice |
| `device_profile.py` | per-device touch/ergonomics profiles in `profiles.json` |
| `gestures.py` | gesture bindings and iPadOS conflict validation |
| `environment.py` | tool, session, distro, GPU, Wi-Fi and display probe |
| `notify.py` | desktop notifications through KDE |
| `speedtest.py` | link speed measurement and ranking |
| `telemetry/` | metrics model, collectors (link, latency, throughput, traffic, stream, laptop, USB, client link), dashboard, CSV/JSON export |

## Shell and system files

| Path | Installed as | Responsibility |
|---|---|---|
| `scripts/vdisplay` | `~/.local/bin/vdisplay` | create/remove `Virtual-Monitor`, apply layout, panel on/off, reconcile, install guard |
| `scripts/kwin-virtual-display.sh` | run from the checkout | prune stale `Virtual-*` entries; install a unit through `vdisplay` |
| `scripts/sunbeam-firewall` | `/usr/local/sbin/sunbeam-firewall` | ufw rules for the client subnets and link-local IPv6 |
| `scripts/90-sunbeam-firewall` | `/etc/NetworkManager/dispatcher.d/` | re-run the firewall script on link changes |
| `packaging/display-priv` | `/usr/local/lib/sunbeam/display-priv` | set one DRM connector `on`/`off`, or the backlight |
| `packaging/install.sh` | run from the checkout | venv, launchers, desktop entry, helper, sudoers, firewall, guard |
| `packaging/uninstall.sh` | run from the checkout | reverse install; `--purge` removes config and cache |

## Data flow

### Stream start

1. The user picks a mode or presses Start. `Controller` or `AppService` records the
   intent and calls `SunshineManager.start()`.
2. Sunshine runs its prep command: `vdisplay start`.
3. `vdisplay` starts `krfb-virtualmonitor`, waits for `Virtual-Monitor`, prunes stale
   KWin entries, applies scale/position/priority, and writes `vd-started-at` and
   `vd-guard-hold`.
4. In `only` mode it also switches the connector off and writes `vd-panel.state`
   before touching the panel.
5. Sunshine captures `Virtual-Monitor`; Moonlight connects.

### Stream end

1. Sunshine runs `vdisplay stop`, or the app calls `vdisplay stop`.
2. `vdisplay` restores the panel from `vd-panel.state`, stops `krfb-virtualmonitor`,
   removes the output, prunes KWin's entry, restores the KDE profile, and clears the
   marker files.
3. If no undo ever ran, `sunbeam-guard.timer` runs `vdisplay reconcile` every 5
   seconds and does the same thing once the client has been gone long enough.

### Command path

```
desktop UI ─┐
            ├─► AppService.execute(name, payload, actor) ─► handler ─► system tool
web panel ──┘                 │
                              ├─► audit.log
                              └─► subscribers ─► /ws state push
```

## Sunshine event socket (optional)

`app/core/sunshine_events.py` is a daemon-thread reader for the Sunshine fork's
`sunbeam_events_socket` (newline-delimited JSON, `v` must be 1, unknown types and
malformed lines are ignored). It reconnects with exponential backoff and tracks the
current session (client, size, fps, codec, `started_at`), the last event time and a
`connected` flag. Setting `sunshine_events` is `auto` (default: connect only if the socket
file exists) or `off`; `sunshine_events_socket` overrides the path (default
`$XDG_RUNTIME_DIR/sunbeam-events.sock`). Sunbeam does not write the key into
`sunshine.conf`; stock Sunshine only warns about the unknown key. While connected,
`AppService.stream_running()` answers from events and skips `ss`/`pw-dump`, and
`state()["stream"]["source"]` is `"events"`; otherwise it is `"inferred"` and behaviour is
unchanged. Disconnecting drops event-derived session state.

## Per-device virtual display (native resolution)

`app/core/device_profiles.py` owns one JSON store, `~/.config/sunbeam/devices.json`,
keyed by the Moonlight client's certificate uuid (`uuid:<unique_id>`; `name:<client>` when
no uuid is known). Each entry has `learned` (width/height/fps from the last launch) and
`overrides` (width, height, fps, scale, position). `plan_output(launch_event, profile)`
returns an `OutputMode` (exact WxH, fps, UI scale, position, portrait flag, source) with
precedence override > launch > learned > documented fallback (2360x1640@60, only when
nothing at all is known). Dimensions are rounded up to even and clamped to 320..8192;
rotation is never swapped. `handle_launch(event, store)` plans from the profile as it was
*before* the launch and then learns the new mode.

Two entry points feed the same planner:

- **Prep path.** `scripts/vdisplay start` resolves the mode as: `--width/--height` >
  manual size > profile (when `SUNBEAM_HOME` points at the app, via
  `python -m app.core.device_profiles plan`) > `SUNSHINE_CLIENT_WIDTH/HEIGHT/FPS` > saved
  size > fallback. `--dry-run` prints the `krfb-virtualmonitor` and `kscreen-doctor`
  commands without running them. `krfb-virtualmonitor` is only known to take
  `--resolution WxH`: there is no scale or refresh option, so scale is applied afterwards
  with `kscreen-doctor` and a refresh other than 60 Hz is reported as not honoured.
- **Events path.** When the fork's events socket delivers `session.launch` (it carries
  width/height/fps and client name/uuid), Sunbeam can plan and learn without the env.
  The hook for `AppService` is three lines, next to the existing
  `events.add_callback(...)`:

  ```python
  from app.core.device_profiles import DeviceProfiles, handle_launch
  self._device_profiles = DeviceProfiles()
  events.add_callback(lambda e: e.get("type") == "session.launch" and handle_launch(e, self._device_profiles))
  ```

  `handle_launch` returns the `OutputMode`; pass `mode.vdisplay_args()` to `vdisplay start`
  to create the output at exactly that mode before capture. Whether the launch event
  arrives before the prep command runs depends on the fork and is unverified; the prep
  path alone is sufficient and is the one that guarantees ordering.

Scale rule (pixels only, no device assumed; desktop/`--ui` streams only, games get canvas
scale 1): short edge <1200 → 1.0, <1500 → 1.25, <1900 → 1.5, otherwise 2.0.
`scripts/vdisplay` mirrors the table and a test keeps both equal.
`recommend_settings` (no measured rate) picks bitrate by pixels per frame, not by device.

## Privilege boundaries

Unprivileged, as the desktop user:

- all parsing and planning;
- reading `/sys/class/drm`, `/sys/class/net`, procfs, and sysfs;
- `kscreen-doctor`, `nmcli` reads, `iw` reads, `systemctl --user`;
- writing `~/.config/sunbeam`, `~/.config/sunshine`, and application data;
- the web server on port 8787.

Privileged:

- `display-priv connector <name> on|off` and `display-priv backlight 0|4`, granted by
  exact command lines in `/etc/sudoers.d/sunbeam-display`;
- the firewall script and its NetworkManager hook, run as root;
- the shared access point, which needs `iw`, `ip`, `hostapd`, `dnsmasq`, `sysctl`, and
  `iptables` through `sudo -n`. The installer does not grant these; shared-AP mode is
  documented as requiring prior sudo configuration.

The app never runs a shell string from user input. SSIDs and passphrases are validated
before they reach hostapd, and connector names must match `^[A-Za-z][A-Za-z0-9_-]{0,63}$`
and exist under `/sys/class/drm`.

## State and recovery

| State | File |
|---|---|
| panel to restore | `~/.config/sunshine/vd-panel.state` |
| session is starting | `~/.config/sunshine/vd-started-at` |
| streaming claims the desktop | `~/.config/sunshine/vd-guard-hold` |
| output looks orphaned | `~/.config/sunshine/vd-orphan.since` |
| shared AP to undo | `$XDG_RUNTIME_DIR/sunbeam-shared-ap.json` |

`vdisplay` serialises prep, stop, and reconcile with `flock` on
`~/.config/sunshine/vdisplay.lock`. The guard timer and Sunshine's `ExecStopPost`
both call `vdisplay reconcile`, so recovery does not depend on a clean exit.

## Tests

Core modules are pure Python where possible; subprocess calls are injected. The suite
covers parsers with real command output in `tests/fixtures/`, the HTTP server and its
security middleware, the web client in jsdom, QML accessibility, packaging scripts,
and the vdisplay shell helper.

```bash
QT_QPA_PLATFORM=offscreen python -m pytest tests/ -q -p no:cacheprovider --timeout=60 -o addopts=''
node tests/web/client.test.mjs
```

See [CONTRIBUTING.md](../CONTRIBUTING.md) for setup.
