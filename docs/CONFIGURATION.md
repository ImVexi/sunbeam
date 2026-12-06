# Configuration

Sunbeam keeps user configuration in `~/.config/sunbeam`, display configuration in
`~/.config/sunshine`, cached data in `~/.cache/sunbeam`, and state in
`~/.local/share/sunbeam`. `$XDG_CONFIG_HOME` is honoured by the files the app writes
through `main.py` and `vdisplay.py`; `vdisplay` honours it for its own files too.

Files are JSON or `key=value`. Most are written by the app; edit only the ones marked
safe below, with the app stopped.

## `~/.config/sunbeam/`

### `display.conf`

Which connector solo mode switches off.

```
target=eDP-1
```

| Key | Value | Notes |
|---|---|---|
| `target` | connector name, or empty | Empty means auto-detect. The UI writes this when you pick a target. |

Safe to edit. Names must exist under `/sys/class/drm` when the helper runs.

### `hotspot.json`

A saved hotspot preference read when the desktop hotspot card is built. It is not
the file the service applies, and current UI changes are written to `network.json`;
this file may be absent.

| Key | Type | Values |
|---|---|---|
| `band` | string | band label saved by the hotspot card, such as `5GHz` |
| `channel` | integer | 0 (automatic) or a channel number |
| `width` | integer | 20, 40, 80, 160 |
| `security` | string | security mode name, such as `WPA3` |
| `hiddenSSID` | boolean | hide the network name |
| `txPower` | integer | requested transmit power in dBm |

Safe to edit while the app is stopped.

### `hotspot-auto.json`

The last automatic channel choice, so it survives a restart.

```json
{
  "channel": 36,
  "width": 80,
  "reason": "channel 36 kept; 80 MHz fits"
}
```

Read-only. Delete it to force a new scan on the next hotspot start.

### `network.json`

The hotspot configuration the service applies, including SSID and password. Written
with mode `0600`.

| Key | Type | Default | Notes |
|---|---|---|---|
| `mode` | string | `"off"` | `off`, `shared`, or `dedicated` |
| `ssid` | string | `"Sunbeam"` | network name |
| `password` | string | empty | WPA passphrase |
| `security` | string | `"wpa2wpa3"` | `wpa2`, `wpa3`, or `wpa2wpa3` |
| `band` | string | `"auto"` | `auto`, `2.4`, `5`, `6` |
| `channel` | integer | 0 | 0 is automatic |
| `width` | integer | 0 | 0 is automatic |
| `hidden` | boolean | false | hide the SSID |
| `autostart` | boolean | false | start the hotspot when the service starts |
| `preferred` | string | `"auto"` | `auto`, `usb`, `ethernet`, `wifi`, or `hotspot` |

Managed by the app. Editing it by hand is possible but the next UI change overwrites it.

### `settings.json`

App preferences:

| Key | Type | Default | Notes |
|---|---|---|---|
| `touch_profile` | boolean | false | apply the touch profile in iPad-only mode |
| `auto_pair` | boolean | true | let trusted links pair without a code (only a direct USB tether or our own hotspot in 10.42.x.0/24 with no default route; the home LAN never qualifies) |
| `touch_keyboard` | boolean | false | enable the on-screen keyboard option |
| `uplinks` | object | defaults | uplink selection and NAT settings |
| `uplink_apply_enabled` | boolean | false | allow the app to apply NAT rules |

Managed by the app.

### `remote.json`

Web panel bind settings. Created on first start.

```json
{"enabled": true, "host": "auto", "port": 8787}
```

`host` accepts:

| Value | Meaning |
|---|---|
| `auto` (default) | listen on `127.0.0.1` and on every address in Sunbeam's client subnets (`10.42.0.0/24`, `10.42.1.0/24`, read from `AppService.CLIENT_SUBNETS`). A link plugged in after the panel started is picked up within a couple of seconds; the panel does not need a restart. |
| `all` | listen on every interface (`0.0.0.0`). This is the old behaviour and is an explicit opt-in only. |
| an IP address | listen on that address alone. |

A legacy `"host": "0.0.0.0"` (written by earlier versions and still passed by older
callers) is treated as `auto`, not as `all`, so upgrading does not leave the panel
reachable from the home LAN. Write `"host": "all"` to restore the all-interfaces bind.

Changing `host` or `port` takes effect on the next start. The panel still speaks plain
HTTP; see [Web panel](#web-panel).

### `remote-clients.json`

Paired web-panel clients. Contains a SHA-256 hash of each token, never the token.

```json
[
  {
    "id": "0f3c…",
    "name": "iPad",
    "token_sha256": "…",
    "created_at": 1765000000.0,
    "last_seen": 1765000100.0,
    "auto_pair": true,
    "link": "usb"
  }
]
```

Revoke from the app; do not hand-edit while the server is running.

### `audit.log`

One JSON object per line, with `at`, `actor`, `action`, and a size-limited `detail`.
Append-only. Delete it to start a new log.

### `gestures.json`

Gesture bindings from the gesture editor.

```json
{"bindings": [{"name": "Desktop", "zone": "center", "fingers": 4, "action": "show_desktop"}]}
```

The bindings are stored and validated; no host-side touch listener fires them yet.

### `profiles.json`

Per-device touch and ergonomics profiles. Managed by the app.

### `devices.json`

Per-device virtual-display profiles, keyed by client certificate uuid (`uuid:...`), with a
`name:<client>` fallback. Written atomically (mode 0600) from each session launch.

```json
{"version": 1, "devices": {"uuid:ABC": {
  "name": "My tablet",
  "learned": {"width": 2796, "height": 1290, "fps": 120},
  "overrides": {"scale": 1.25, "position": "left"}}}}
```

`learned` is updated on every launch. `overrides` accept `width`/`height`/`fps` (fixed
size), `scale` (0.5-4) and `position` (`right` default, `left`, `above`) and are never
changed by learning. Precedence: override > launch request > learned > fallback.

### `automation.json`

Hotspot automation rules (`lan_lost`, `lan_back`, `schedule`, `while_streaming`).
Managed by the app.

### `theme.conf` and `themes/`

`theme.conf` holds the selected theme id (`system` by default). `themes/*.json`
holds user themes. The app creates the directory on request.

### `sunshine-web.json`

Sunshine web username and password used by the pairing helper. Sunshine's API takes
HTTP Basic, so the password is stored in plain text, but the file is written
atomically with mode `0600` (an existing file with wider permissions is repaired when
it is read). Sunbeam never returns the password: state and commands expose only
`has_credentials`.

The same credentials protect Sunshine's own web UI/API on port 47990. If Sunshine's
`origin_web_ui_allowed` is `lan`, every host that can reach that port can try the
same admin password. Sunbeam does not change Sunshine's configuration; set
`origin_web_ui_allowed = pc` in `sunshine.conf` to keep that UI on this machine.

## `~/.config/sunshine/`

### `vdisplay.conf`

Virtual output geometry and layout. Written by `vdisplay`; the app also writes
`manual` when you choose "Match this device".

```
width=2360
height=1640
scale=1
mode=extended
manual=0
ui_scale=1.75
```

| Key | Type | Default | Meaning |
|---|---|---|---|
| `width`, `height` | integer | none | last applied pixel size |
| `scale` | float | 1 | comfort scale for the laptop panel |
| `mode` | string | `extended` | `extended`, `only`, or `mirror` |
| `manual` | 0/1 | 0 | 1 pins `width`/`height`; 0 follows `SUNSHINE_CLIENT_WIDTH`/`HEIGHT` |
| `ui_scale` | float | by size | scale for `vdisplay start --ui`; when unset, a density class from the short edge (<1200 → 1, <1500 → 1.25, <1900 → 1.5, else 2). Games use scale 1 |
| `position` | string | `right` | side of the panel for the virtual output: `right`, `left`, `above` |
| `custom_<name>` | `WxH` | none | saved via `vdisplay custom <name> <WxH>` |
| `kde_profile` | string | none | KDE colour/theme profile applied in solo mode |

Safe to edit. Changes apply on the next stream or the next `vdisplay` command.

`vdisplay` also takes `--width N --height N --refresh N --scale N --position right|left|above`
and `--dry-run` (print the commands, change nothing). With none of them and no
`SUNSHINE_CLIENT_*` environment, profile or saved size, it uses 2360x1640@60 as a
documented fallback. Interfaces for client detection are discovered, not named.

### `vd-panel.state`

The undo record for a dark panel:

```
drm=card0-eDP-1
bl=intel_backlight
```

`vdisplay` writes it before switching the panel off and deletes it only after the
panel reads back on. If the laptop is dark, this file names what to restore. See
[RECOVERY.md](RECOVERY.md).

### Guard and runtime marker files

| File | Purpose |
|---|---|
| `vd-guard-hold` | a session owns the desktop; the guard must not restore the panel |
| `vd-started-at` | epoch seconds of the last prep |
| `vd-orphan.since` | when the virtual output was first seen without a stream |
| `vd-gone.since` | when the client was first seen missing |
| `vdisplay.log` | timestamped log of `vdisplay` actions, rotation at 256 KiB |
| `vdisplay.lock` | `flock` serialising prep, stop, and guard |

Do not edit or create these by hand unless a recovery step says to.

### `sunshine.conf`, `sunshine.log`, `sunshine_state.json`

Sunshine's own configuration, log, and pairing state. `sunshine.conf` is the file the
Streaming page edits and where `capture` and `output_name` live. The status reader
also checks a legacy `config.conf` if one exists. The streaming server owns the rest.

## `~/.local/share/sunbeam/`

| Path | Contents |
|---|---|
| `venv/` | application environment |
| `src/` | staged source used by an editable install |
| `touch-profile.json` | KDE touch settings applied while solo mode is active |
| `touch-profile-baseline.json` | pristine values, written once |
| `ipad-crashes/` | crash reports copied from the iPad |
| `telemetry.csv` | CSV export from the telemetry page |

## `~/.cache/sunbeam/`

| Path | Contents |
|---|---|
| `environment.json` | last environment probe |
| `telemetry/` | transient telemetry data |

Safe to delete; it is rebuilt.

## Runtime files

| Path | Owner | Contents |
|---|---|---|
| `$XDG_RUNTIME_DIR/sunbeam-shared-ap.json` | user | state needed to undo a shared access point |
| `/run/sunbeam/hostapd.conf`, `dnsmasq.conf` | root | shared-access-point configuration, mode 0600 |
| `/run/sunbeam/hostapd.pid` | root | hostapd pid |
| `/run/sunbeam-firewall.lock` | root | serialises firewall changes |
| `/etc/sunbeam/firewall.conf` | root | optional `SSH_ALLOW=<address or CIDR>` for the firewall script |

The shared-access-point state is what `reconcile_stale()` uses at startup to remove an
access point left by a crash. Deleting it by hand loses the automatic cleanup; use the
commands in [RECOVERY.md](RECOVERY.md) instead.

## Environment variables

| Variable | Read by | Effect |
|---|---|---|
| `SUNBEAM_ALLOWED_HOSTS` | `app/core/remote.py` | comma-separated extra names allowed in the web panel's `Host` header |
| `SUNBEAM_MDNS_NAME` | `app/core/remote_runtime.py` | name advertised and accepted as a host name; defaults to `<hostname>.local` |
| `SUNBEAM_MDNS` | `app/core/service.py` | display-only mDNS name shown in the app; falls back to `<hostname>.local` |
| `SUNBEAM_DATA` | `apple.py`, `touch_profile.py` | data directory; default `~/.local/share/sunbeam` |
| `SUNBEAM_PAGE` | `app/main.py` | start page index, clamped to 0–7 (for example `3` opens Pairing) |
| `VDISPLAY_SCRIPT` | `app/core/vdisplay.py` | path to the `vdisplay` script instead of `shutil.which("vdisplay")` |
| `SUNSHINE_CLIENT_WIDTH`, `SUNSHINE_CLIENT_HEIGHT`, `SUNSHINE_CLIENT_FPS` | `vdisplay` | client size exported by Sunshine to its prep command |
| `WAYLAND_DISPLAY` | `vdisplay`, `touch_profile.py`, `environment.py` | compositor socket; `vdisplay` falls back to `wayland-1` |
| `DBUS_SESSION_BUS_ADDRESS` | `touch_profile.py` | session bus used to apply KDE settings |
| `XDG_CONFIG_HOME`, `XDG_RUNTIME_DIR` | both | standard base directories |

`vdisplay` also accepts these tuning variables, all optional:

| Variable | Default | Effect |
|---|---|---|
| `VD_CANVAS_SCALE` | 1 | scale applied to the virtual output during creation |
| `VD_FORCE_TEARDOWN` | 0 | `1` lets `vdisplay stop` tear down while a client is streaming |
| `VD_START_WINDOW` | 20 | seconds after a prep during which `stop` refuses to run |
| `VD_GRACE` | 45 | seconds a session may be absent before reconcile acts |
| `VD_CLIENT_GONE` | 5 | seconds the client must be missing on every transport |
| `VD_ORPHAN_SETTLE` | 15 | seconds an output must look orphaned before removal |
| `VD_RECONCILE_TEARDOWN` | 0 | `1` lets reconcile remove an output while Sunshine runs |
| `VDISPLAY_ALLOW_PANEL_OFF` | unset | set internally by `vdisplay start` in solo mode |

The unmerged installer/display branch adds `SUNBEAM_BACKLIGHT_ROOT`,
`SUNBEAM_DISPLAY_PRIV`, `VD_DRM_ROOT`, `VD_BACKLIGHT_ROOT`, and `VD_PRIV_DEFAULTS`
(mostly test hooks). They do not exist on this branch.

## Web panel

The panel is served over plain HTTP by aiohttp on port 8787. By default it listens only
on `127.0.0.1` and on the addresses of Sunbeam's own client links (`10.42.0.0/24`,
`10.42.1.0/24`), so the home LAN cannot reach it; a link that appears after start is
bound without a restart. Set `"host": "all"` in `remote.json` to listen on every
interface instead (see [`remote.json`](#remotejson)). There is no TLS. Open
`http://<address>:8787`; `https://` will not connect.

Authentication:

- Pair with the six-digit code shown in the desktop app. Codes are valid for
  10 minutes and are rotated on use. Failed attempts are limited to five per minute
  per peer, with a global ceiling of 30 per minute that refuses further attempts
  (without invalidating the current code) until the window passes.
- On a link Sunbeam owns — USB tether, direct Ethernet, or its own hotspot — the panel
  may pair automatically (`auto_pair` in `settings.json`, default on).
- The browser receives a token and stores it as the `ib_session` cookie; the server
  stores only `sha256(token)`. The cookie is `HttpOnly; SameSite=Strict; Path=/` and
  expires after 30 days, and the server enforces the same 30-day absolute lifetime on
  the stored record (code pairing and auto-pairing alike), so a copied token cannot
  outlive its window. The panel is HTTP-only, so the cookie is not marked `Secure`;
  use `SUNBEAM_ALLOWED_HOSTS`/an SSH tunnel rather than expecting TLS.

Requests are rejected with 403 when the `Host` header is not one of: `localhost`,
`localhost.localdomain`, the configured mDNS (`*.local`) name, or an IP address that is
actually assigned to this machine on a Sunbeam-owned client link (loopback included).
An arbitrary IP literal is not enough — only addresses the panel is served on count.
State-changing requests and the websocket upgrade must also
have a matching `Origin` when the browser sends one. If you reach the panel through
another name, add it:

```bash
SUNBEAM_ALLOWED_HOSTS=ipad.local sunbeam
```

Set it in the systemd unit or desktop launcher to make it persistent.

### API

All routes except pairing require `Authorization: Bearer <token>` or the cookie.
Speed tests are rate-limited: `/api/speed/down` and `/api/speed/up` carry at most
32 MiB, stop after 10 seconds, allow one transfer at a time per paired token, and at
most four across the server (`429` when busy).

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/state` | current state snapshot |
| `GET` | `/api/commands` | command names and payload schemas |
| `POST` | `/api/command` | `{"name": "...", "payload": {...}}` |
| `GET` | `/api/clients` | paired clients |
| `POST` | `/api/clients/prune` | forget long-gone clients |
| `POST` | `/api/revoke` | `{"id": "..."}` |
| `GET` | `/api/audit?limit=50` | audit log |
| `GET` | `/api/link` | link this client is measured over |
| `GET` | `/api/ipad/log?lines=120` | tail of a device log |
| `GET` | `/api/speed/ping`, `/api/speed/down`, `POST /api/speed/up` | speed test |
| `POST` | `/api/pair` | pair with a code |
| `POST` | `/api/pair/auto` | pair on a trusted link |
| `POST` | `/api/pair/code` | rotate the code (loopback or authenticated) |
| `GET` | `/api/pair/code` | current code (loopback only) |
| `GET` | `/ws` | websocket state stream |

Request bodies are capped at 64 KiB, except upload speed tests, which are capped at
32 MiB.

### Sunshine capture environment

Sunbeam's Sunshine build captures with `capture = kwin`. That backend needs

```ini
# ~/.config/systemd/user/sunshine.service.d/10-kwin-grab.conf
[Service]
Environment=KWIN_WAYLAND_NO_PERMISSION_CHECKS=1
```

KWin otherwise asks for screencast permission per capture, and Sunshine has no portal
session to answer the prompt, so every connect hangs. The variable is deliberately
scoped to `sunshine.service`: systemd passes it to Sunshine's children (including a
prep command and the detached Steam process), but not to the rest of the session. Never
put it in `environment.d/`, a shell profile or the user manager default — that exempts
every application on the desktop from the permission check. Sunshine's `portal`
capture backend needs no such exemption; use it if you install an unpatched build.
