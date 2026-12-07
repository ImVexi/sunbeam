# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.0.0/) and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

Consolidates the audit work: cleanup, CI, security, display recovery, networking,
UI, performance, and documentation.

### Added

- **Glass theme.** A third built-in theme with translucent surfaces and a frosted blur,
  selectable from Settings in the web panel and in the desktop app. The theme supplies only
  colours; the blur lives in one CSS block keyed off `body.is-glass`, and the flag travels
  with the theme so a custom theme file can ask for it with `"glass": true`. Panels fall back
  to solid surfaces when the system asks for reduced transparency.

### Fixed

- **A refused display move no longer sticks in the saved layout.** When the compositor
  accepts a move and does not perform it, the slot's saved side is put back and the reason
  is shown, instead of a control that says "left" over a display that is on the right.
- **Abandoned pairing sessions now expire on every extra instance**, not only the main one.
  A session left over from a cancelled attempt made the client answer with no PIN at all,
  which reads as pairing being broken.
- **Browser tests pick a free loopback port** instead of 8799, so another listener on the
  machine no longer fails the suite at fixture time.

### Known limitation: no display can go left of (or above) the laptop screen

On the reference machine, KWin 6.8.3 with libkscreen 6.8.3, an Intel Arc 140V on the `xe`
driver and kernel 7.3.6, the compositor accepts a request to move the built-in panel and
then throws it away. Scale, mode, rotation and brightness on that panel still apply, and
other outputs can be moved freely, so the connector works. Position and enable/disable on
the panel never land. While the request is pending the journal fills with
`Key repeat discarded, Wayland compositor doesn't seem to be processing events fast enough!`
and earlier in one session `The main thread was hanging temporarily!`. The compositor
stalls and drops the change.

This is not stale state. It reproduced on a restarted compositor, on a clean boot, with
every Sunbeam and krfb unit stopped, and with the panel as the only connected output.

What the app does about it:

- `displays.layout.set` refuses `left` and `above` and says why, then puts the display back
  on the right. The dashboard hint says the same thing before you drop. The decision comes
  from reading the layout again after the compositor returns, not from
  `kscreen-doctor`'s exit code, because that exit code is 0 for a move that never happened.
- The KDE display settings window is not a way to check. After a drag and Apply it draws
  the new arrangement and greys out Apply, while the live geometry has not changed.

Tested with `kscreen-doctor output.<panel>.position.<x>,<y>`, `kscreenctl <panel>
set-position <x> <y>`, `kscreenctl <virtual> left-of <panel>` (which normalises the whole
layout in one request), `kscreenctl <panel> set-enabled false`, the display KCM, stored
layouts in `~/.config/kwinoutputconfig.json` at login, and an output hotplug.

The evidence is in `docs/DISPLAY-MODES.md` under "Why left and above are refused", along
with the one check that does not trust any client.

### Added (multi-client, off by default)

- `app/core/instances.py`: extra Sunshine fork instances (one per extra device) as `sunshine-sunbeam@n.service`, each with its own port base (47989+100n), config, appdata, virtual output and events socket; `instances.list/add/remove/layout.set` service commands and an `instances` snapshot section. See `docs/MULTI-CLIENT.md`.
- `scripts/vdisplay --name N [--at X,Y]`: several named virtual outputs; stopping one never removes another.
- `app/core/layout.py`: pure layout planner (left/right/above of the panel, top-aligned, logical sizes).

### Fixed (service/core audit, P2)

- B06: `sunbeam-guard.timer` now runs 30 s after the previous run finishes (was every 5 s); tracked in `packaging/systemd/` and embedded verbatim by `vdisplay install`.
- B01: `vdisplay` panel writes go through the exact-argv `display-priv` helper; `packaging/sudoers.d/sunbeam` + `apply-b01.sh`/`revert-b01.sh` install and validate the grant.
- B17: saved hotspot config is normalised (band/channel pairs, width, refusal of `open` unless explicit) and `network.json` wins on security.
- B20: `app/core/sunshine_hooks.py` validates and repairs `global_prep_cmd`/`apps.json`; `"elevated": "false"` becomes a boolean.
- B21: `sunbeam-firewall` derives client subnets from USB/AP interfaces or `/etc/sunbeam/firewall.conf` and opens only 47984/47989/48010 TCP and 47998-48000/48002/48010 UDP (47990 stays closed).
- B22: the app and `vdisplay` share `vd-panel.state`, and restore works without it.
- B23: Sunshine liveness uses `pgrep -x`; stations are counted only on AP interfaces.
- B28: `.github/workflows/tests.yml` installs `requirements-test.txt` (now with aiohttp/PySide6) and runs pytest offscreen plus `node --test`.
- B31: remove the broken `packaging/PKGBUILD` and the remaining "iPad Bridge" notes in shipped scripts.
- B36: `KWIN_WAYLAND_NO_PERMISSION_CHECKS=1` is shipped as a `sunshine.service` drop-in and documented; never session-wide.
- B10: the credential check uses read-only `GET /api/clients/list` instead of submitting PIN `0000`.
- B11: `clear_sessions()` refuses to restart Sunshine while any client holds a control connection.
- B12: single-instance `flock` (`app/core/instance_lock.py`); only the owner runs the pairing, touch and vdisplay loops.
- B15: Sunshine state, conf and web credentials are written atomically (temp file + `os.replace`, 0600 at creation).
- B16: `adopt()` restarts Sunshine after any write failure, not only `OSError`.
- B29: `restart_sunshine()` checks the result, refuses mid-stream, honours `SUNBEAM_SUNSHINE_UNIT`.
- B30: log-derived PIN/client names are cached by inode/size/mtime and read incrementally.
- B35: `ss` matching uses the exact local port only.

### Added

- **Per-device virtual display profiles** (`app/core/device_profiles.py`,
  `~/.config/sunbeam/devices.json`): learned mode, scale, position and overrides keyed by
  client cert uuid (name fallback); `plan_output()` returns the exact WxH@R to create.
  `vdisplay` accepts `--width --height --refresh --scale --position --dry-run`, reads
  `SUNSHINE_CLIENT_*` or the profile, and picks a UI scale from a pixel-density class.
- Optional client for the Sunshine fork's event socket (`app/core/sunshine_events.py`): session state from events with automatic fallback to inference; `state()["stream"]["source"]` reports `events` or `inferred`; settings `sunshine_events` (`auto|off`) and `sunshine_events_socket`.
- **Virtual display helper.** `scripts/vdisplay` creates and removes the KWin
  `Virtual-Monitor` output, applies position/scale/priority, saves the chosen size,
  and installs a guard timer plus a Sunshine `ExecStopPost` drop-in.
- **Crash recovery.** `vdisplay reconcile` restores a panel and removes a leftover
  output after a crash, kill, or reboot. Guard state is kept in
  `~/.config/sunshine/`; prep, stop, and reconcile are serialised with `flock`.
- **Display target picker.** Solo mode no longer assumes the internal panel; the
  connector is chosen in the UI and saved to `~/.config/sunbeam/display.conf`.
- **Connector helper.** `packaging/display-priv` changes one DRM connector, or the
  backlight, and nothing else. The installer enumerates the machine's connectors and
  writes an exact-command sudoers rule, validated with `visudo -cf`.
- **Hotspot capability model.** Bands, channels, widths, DFS and regulatory limits
  are read from the adapter and explained in the UI; automatic channel selection
  records its reason in `hotspot-auto.json`.
- **Shared access point** on the uplink radio, with persisted state so a crashed
  process can be undone at the next start.
- **Web panel.** Touch-first control panel at port 8787 with pairing, live state
  over a websocket, telemetry, speed test, and an audit log.
- **Live web panel state.** The server fingerprints each snapshot and pushes it at
  most once a second when it changes, and sends a full snapshot on every connect.
  The client reconnects with capped, jittered backoff, on `online`, and when the page
  becomes visible, then re-syncs; the header pill reports connected, reconnecting or
  disconnected instead of claiming "Live" before a socket exists.
- **One honest update control.** Settings shows the app version this page loaded and
  the backend version; "Update app" appears only when they differ and reloads with a
  cache-busting URL. The manifest is named Sunbeam rather than iPad Bridge, and
  `index.html`/JS/CSS are served `no-cache` so installed panels revalidate.
- **Mission control dashboard** (`docs/DASHBOARD.md`): live topology from the
  existing snapshot (host, clients, real links and uplink candidates) with SVG
  nodes, Canvas traffic particles proportional to measured bps, a failover view
  with reasons, a detail drawer with client-side sparklines, a snapshot-change
  timeline, a text table equivalent, and `prefers-reduced-motion` support. No new
  endpoint and no external assets.
- **Deterministic telemetry diagnosis** (`app/core/diagnosis.py`): pure rule table
  for thermal throttling, Wi-Fi power save, encoder over frame budget, packet
  loss, link speed below stream bitrate, USB autosuspend, and powersave governor.
  Findings carry code, severity, message, evidence, and suggestion; missing
  signals produce no finding.
- **Telemetry dashboard** with per-metric health and reasons, CSV export, and
  redaction of MAC addresses, IP addresses, SSIDs, and usernames.
- **Environment self-check** (`sunbeam --self-check`) with per-tool install hints.
- **Documentation:** install, configuration, troubleshooting, recovery, supported
  hardware, architecture, tablet setup, Wi-Fi capabilities, design rules, glossary.

### Security

- The web panel no longer binds `0.0.0.0` by default. `remote.json` defaults to
  `"host": "auto"`, which listens on loopback and on Sunbeam's own client links
  (`10.42.0.0/24`, `10.42.1.0/24`) and follows links that appear after start; the home
  LAN can no longer reach the unauthenticated pairing route. `"host": "all"` restores
  the old all-interfaces bind explicitly, and a legacy `"0.0.0.0"` is read as `auto`.
- The session cookie no longer carries a `secure=False` flag with a "set this in
  production" TODO. The panel is HTTP-only by design, so the flag could never be
  turned on without breaking login; cookies are documented as not `Secure`.
- **Trusted link no longer keys on USB driver alone.** A USB Ethernet dongle using
  `cdc_ncm` that carries the home LAN used to get code-less `/api/pair/auto`. Trust now
  needs a direct route inside the Sunbeam client subnets on an interface without a default route.
- **Auto-adopt binds to one peer.** Sunshine client certificates are adopted only when
  exactly one unknown certificate and one (trusted) peer are present.
- **`sunshine.set` injection closed.** Values with CR/LF/NUL or characters outside a
  conservative set are rejected, and `*_cmd` keys (`global_prep_cmd`) can't be set.
- `sunshine-web.json` (Sunshine's admin password, which has to be plain text for HTTP
  Basic) is written atomically with mode 0600 and repaired on read if it is wider; no
  API response or state snapshot contains the password. The docs note that Sunshine's
  own :47990 UI accepts the same credentials and is LAN-reachable when
  `origin_web_ui_allowed = lan`; Sunbeam does not change that setting.
- Web panel rejects foreign `Host` headers and cross-origin state changes, which
  closes the DNS-rebinding path to the local API. The Host allow-list accepts only
  `localhost`/`localhost.localdomain`, the configured `.local` name, and IP addresses
  actually assigned to a Sunbeam-owned interface; arbitrary IP literals are refused.
- Loopback-only routes (`/api/pair/code`) decide from the TCP peer address
  (`transport.peername`), not `request.remote` or a forwarding header, so a local
  process cannot borrow the browser's apparent address.
- Pairing codes are six digits, valid for ten minutes, rotated on use, and rate
  limited to five failures per minute per peer. A global ceiling of 30 failures per
  minute refuses further attempts for the rest of the window instead of rotating the
  code, so a distributed guesser cannot invalidate the code a real device is typing.
  Tokens are stored as SHA-256 hashes; the registry is
  written atomically with mode 0600. Session cookies are `HttpOnly; SameSite=Strict;
  Path=/` on every pairing path, and both the cookie and the stored record expire
  after 30 days (auto-pairing included).
- Request bodies are capped at 64 KiB (32 MiB for upload speed tests); non-JSON
  bodies are rejected. A speed test also has a 10-second wall-clock limit, one
  concurrent transfer per paired token, and a server-wide ceiling of four.
- The access log records the path without the query string, so bearer tokens in
  `/ws?token=...` do not reach the journal.
- Shared access points validate the SSID and passphrase before they reach hostapd,
  and stage root-owned configuration with mode 0600.
- The privileged helper accepts only a connector name present under `/sys/class/drm`
  and `on|off`, or `backlight 0|4`.

### Changed

- `vdisplay` no longer hardcodes interface names (Wi-Fi and USB tether are discovered) or the
  `eDP-1` panel fallback; 2360x1640 remains only as a documented last-resort size (B19).
- `recommend_settings` picks the unmeasured bitrate from pixels per frame, not an iPad
  width heuristic (B32).

- Solo mode switches the connector off at DRM level instead of calling
  `kscreen-doctor output.<name>.disable`, which KWin accepts and ignores for the last
  physical output.
- Extended mode places the virtual output at the panel's reported width instead of a
  fixed offset; the panel stays primary at the origin.
- The virtual output is held at scale 1 so Sunshine's absolute pointer coordinates
  line up. Comfort scaling applies to the physical panel.
- A session start claims the desktop (`vd-guard-hold`), and a late undo cannot remove
  an output created seconds earlier.
- `uninstall.sh` removes the helper, sudoers rule, firewall hook, guard units, and
  Sunshine drop-in.
- CI runs on `host-app` for Python 3.10–3.13 and installs dependencies from
  `pyproject.toml`.
- The desktop interface is live by push instead of by a Refresh button: the four page
  headers and the General settings copy are gone, and the five-second tick now also
  notifies the pairing card, known Clients, and the privileged-helper badge.
- The Network page shows the active Client link as a read-only badge with the
  system's reason; choosing a transport is a separate **Connection priority**
  preference (`network.prefer`), so status no longer looks like a selector.
- Three inert profile switches (`large_targets`, `shaded_corners`,
  `floating_button`) are no longer offered in QML; nothing read them at runtime.
- QML wording follows `docs/GLOSSARY.md`: *Host*, *Client*, *pairing code*, *web
  panel*, *Client only*. The Sunshine field controls, Settings category rows, and
  pairing-code field are at least 44 px tall.

### Fixed

- The client bundle's `?v=` stamp is now SHA-256 (FIPS builds reject MD5) and is
  keyed by each asset's mtime, so a redeploy changes the stamp without a restart.
- Stream telemetry now parses the lines this Sunshine build actually writes
  (`Creating encoder [...]`, `[wayland] Resolution:`, `Streaming bitrate is <bps>`,
  `Requested frame rate: 60fps`). The old patterns matched nothing, so the card showed
  no data. Metrics this build does not log (dropped frames, capture/encode times) stay
  explicitly unavailable instead of inventing numbers. A scrubbed real-log fixture
  covers the parser, and the dead `get_pairing_pin` stub is gone.
- `parse_log` returned the oldest encoder in the log instead of the newest: the
  newest-first scan let every older `Creating encoder [...]` line overwrite the
  current one. Client connection flags now also follow the most recent event rather
  than reporting both connected and disconnected.
- The Streaming settings no longer offer `fps` or `min_fps_factor`; this Sunshine
  build rejects both keys (`Unrecognized configurable option`). `minimum_fps_target`
  is offered instead, and the frame rate now comes from the client as Sunshine
  intends.
- A failed or crashed solo session could leave the panel dark with no way back; the
  panel record is written first and the guard retries until the panel reads back on.
- `Virtual-Monitor` was not recognised as the streamed output, so no layout was
  planned when krfb's virtual monitor was live.
- The web panel served a stale state snapshot after a command; state is now built off
  the event loop, cached briefly, and invalidated by a generation counter.
- Websocket broadcasts could block on one slow client; sends have a timeout and
  failing sockets are dropped.
- The web panel no longer offers refresh, rescan or reload controls: every page is
  rendered from the pushed snapshot. The iPad page's Refresh, the always-visible
  "Reload app" button and the post-command network polls are gone.
- Dead web controls: the speed advice no longer fetches `/api/state` without its
  token; the display page offers "Start session" instead of a dead end and explains
  why the mode buttons are disabled; the uplink "Manual" button (which sent no
  command) is replaced by an "Automatic" control plus a badge stating the mode in
  force; the pairing code and its expiry come from the snapshot instead of a
  loopback-only endpoint; the inert `large_targets`, `shaded_corners` and
  `floating_button` profile toggles are not offered.
- `btn-compact` and `.text-input` meet the 44 px touch floor, and inputs use 16 px
  text so iOS does not zoom on focus.
- Polling continued at full rate on hidden pages and after errors; polling pauses
  when hidden and backs off to 30 seconds.
- QML controls had targets below 44 px and were not fully keyboard reachable.
- Dark and light themes were below WCAG AA contrast.
- Missing tools were reported as raw failures; they are now warnings that name the
  feature and the package to install.
- Network path selection could flap between transports; it now requires the
  alternative to stay healthy before switching.
- A pending Moonlight pairing request never appeared on the QML Pairing page until an
  unrelated command ran: `refresh()` never emitted `sunSettingsChanged`, which the
  requests, Clients, and helper badge were bound to.

### Removed

- Unused helper scripts, the probe page, the 1024 px icon, and stale research and
  specification documents that described behaviour the code did not have.
- Inert UI switches with nothing behind them.
- The second, partial uninstaller; `install.sh uninstall` delegates to
  `packaging/uninstall.sh`.

### Notes

- Gesture bindings are stored and validated, including iPadOS edge conflicts, but no
  host-side touch listener fires them yet.
- Multi-client streaming is not implemented: it needs a second Sunshine instance and
  a second virtual output.
- Shared access point mode needs passwordless sudo for `iw`, `ip`, `hostapd`,
  `dnsmasq`, `sysctl`, and `iptables`. The installer does not grant these.
- The audit's installer rewrite (refuse root, staging venv, rollback, generic
  backlight, `--purge`, `sunbeam-firewall --remove`) and `sunbeam doctor` are on
  unmerged branches and are not in this release.

## [0.1.0] - 2026-11-30

### Added

- Connection detection for USB-C NCM, Ethernet, Wi-Fi, and hotspot.
- Display modes: idle, extended, and iPad-only.
- Sunshine start, stop, restart, status, and PIN handling.
- Telemetry collectors for link, traffic, latency, laptop, and stream metrics.
- Touch input profile, keyboard shortcuts, and a Qt Quick interface.
