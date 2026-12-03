# Configuration Files

The app reads and writes configuration files in two directories:

- `~/.config/ipad-bridge` — user settings and state
- `~/.local/share/ipad-bridge` — cached data

All files are JSON or plaintext key=value. The app will create them if they do not exist.

## Configuration Files

### `~/.config/ipad-bridge/display.conf`

**Purpose:** Remembers which display connector solo mode switches off.

**Format:** Plaintext key=value

**Example:**

```
target=eDP-1
```

**Keys:**

| Key | Value | Notes |
|-----|-------|-------|
| `target` | connector name or empty | Empty means auto-detect (use the internal panel). Name must match a connector under `/sys/class/drm/card*-*/`. |

**Edit by hand?** Yes, safe to edit.

---

### `~/.config/ipad-bridge/hotspot.json`

**Purpose:** Saves access point settings between app restarts.

**Format:** JSON object

**Example:**

```json
{
  "mode": "dedicated",
  "ssid": "iPad Bridge",
  "password": "change-this",
  "security": "wpa2wpa3",
  "band": "5",
  "channel": 0,
  "width": 0,
  "hidden": false,
  "autostart": false,
  "preferred": "auto"
}
```

**Keys:**

| Key | Type | Values | Notes |
|-----|------|--------|-------|
| `mode` | string | `"off"`, `"shared"`, `"dedicated"` | Access point off, sharing an existing connection, or its own network |
| `ssid` | string | any | Network name broadcast by the access point |
| `password` | string | 8 characters or more | Required for WPA2/WPA3 |
| `security` | string | `"wpa2"`, `"wpa3"`, `"wpa2wpa3"` | WPA3 sets PMF to required; the WPA2 profile uses PMF optional |
| `band` | string | `"auto"`, `"2.4"`, `"5"`, `"6"` | Band for the access point |
| `channel` | integer | 0 or a channel number | 0 means automatic |
| `width` | integer | 0, 20, 40, 80, 160 | 0 means automatic; 160 needs DFS channels and is normally narrowed by the driver |
| `hidden` | boolean | `true`, `false` | Hide the network name |
| `autostart` | boolean | `true`, `false` | Start the access point when the app starts |
| `preferred` | string | `"auto"` or a transport kind | Which link the client should use when several are up |

**Edit by hand?** Yes, safe to edit while the app is stopped. The app rewrites the file when settings change in the panel.

---

### `~/.config/ipad-bridge/hotspot-auto.json`

**Purpose:** Caches the last automatic channel selection (read-only; do not edit).

**Format:** JSON object

**Example:**

```json
{
  "channel": 36,
  "width": 80,
  "reason": "channel 36 kept; 80 MHz fits"
}
```

**Edit by hand?** No. Delete it to force a rescan on the next hotspot start.

---

### `~/.config/ipad-bridge/network.json`

**Purpose:** Stores network preferences and connection history.

**Format:** JSON object

**Edit by hand?** No. Managed by the app.

---

### `~/.config/ipad-bridge/settings.json`

**Purpose:** Stores miscellaneous app settings.

**Format:** JSON object

**Edit by hand?** No. Managed by the app.

---

### `~/.config/ipad-bridge/remote.json`

**Purpose:** Web panel bind settings and whether it is enabled.

**Format:** JSON object

**Edit by hand?** No.

---

### `~/.config/ipad-bridge/remote-clients.json`

**Purpose:** Registered devices that have paired with the web panel.

**Format:** JSON array of client objects

**Example:**

```json
[
  {
    "id": "abc123def456",
    "name": "iPad Pro",
    "token_sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "paired_at": "2024-01-15T10:30:00Z",
    "last_seen": "2024-01-15T14:22:35Z"
  }
]
```

**To revoke a client:** Delete the entry with matching ID or use the app's Settings panel.

**Edit by hand?** No. Use the app to revoke clients.

---

### `~/.config/ipad-bridge/audit.log`

**Purpose:** Audit log of commands executed via the web panel (optional).

**Format:** Plaintext, one line per event

**Example:**

```
2024-01-15 10:30:15 iPad Pro executed stream.start
2024-01-15 14:22:35 iPad Pro executed display.mode (payload: {"mode": "only"})
```

**Edit by hand?** No. Append-only. Delete to start fresh.

---

### `~/.config/sunshine/vdisplay.conf`

**Purpose:** Virtual display configuration (resolution, layout, comfort scale).

**Format:** Plaintext key=value

**Example:**

```
width=1920
height=1080
scale=1
mode=extended
manual=1
ui_scale=1.75
```

**Keys:**

| Key | Type | Values | Default | Notes |
|-----|------|--------|---------|-------|
| `width` | integer | 800–7680 | (required) | Resolution width in pixels |
| `height` | integer | 600–4320 | (required) | Resolution height in pixels |
| `scale` | float | 0.5–3.0 | `1` | Comfort scale for the laptop panel (not the virtual output). Set via `vdisplay ui <scale>`. |
| `mode` | string | `"extended"`, `"only"`, `"mirror"` | `"extended"` | Display layout: laptop + iPad side-by-side, iPad only (panel off), or mirror. |
| `manual` | integer | `0`, `1` | `0` | If `1`, use the saved width/height. If `0`, follow the connecting client's resolution. |
| `ui_scale` | float | 0.5–3.0 | `1.75` | Comfort scale for the virtual output in solo mode (games render at scale 1; this only affects UI readability). |
| `custom_<name>` | string | `WxH` | (none) | Custom resolution preset, e.g., `custom_mysize=2560x1440` |
| `kde_profile` | string | profile name | (none) | KDE profile to apply when entering solo mode (optional) |

**Edit by hand?** Yes, safe to edit. Changes take effect on the next stream.

---

### `~/.cache/ipad-bridge/`

**Purpose:** Runtime cache (do not edit).

**Files:**

- `telemetry/` — cached sensor readings
- Other transient files

**Edit by hand?** No. Delete to clear cache.

---

## Hotspot Settings Reference

### "Automatic" Resolution

When band and/or channel are set to automatic (channel 0 or width 0), the app resolves them as follows:

**Static defaults (no scan):**

| Band | Channel | Width |
|------|---------|-------|
| 2.4 GHz | 6 | 20 MHz |
| 5 GHz | 36 | 80 MHz |
| 6 GHz | 5 | 80 MHz |

**With scan data:** The app scans nearby access points and chooses a channel with the least interference, subject to regulatory constraints.

**How to control:**

- Set `channel: 0, width: 0` in `hotspot.json` to use static defaults.
- Set `channel: 36, width: 0` to fix the channel and auto-choose width.
- Set `channel: 36, width: 80` to fix both.

### Security Modes

| Mode | Key | Compatibility | Notes |
|------|-----|---------------|-------|
| WPA2 | `"wpa2"` | Broad (older devices) | PSK only |
| WPA3 | `"wpa3"` | Modern only (iPad 11+) | SAE, more secure |
| WPA2/WPA3 | `"wpa2wpa3"` | All | Fallback to WPA2 if client does not support WPA3 |

iPad Air M1 supports all three. For older devices, use WPA2.

### Channel Width Selection

| Band | Available | Notes |
|------|-----------|-------|
| 2.4 GHz | 20 MHz, 40 MHz | 40 MHz may cause interference; 20 MHz is safest. |
| 5 GHz | 20 MHz, 40 MHz, 80 MHz, 160 MHz | 80 MHz is a good balance; 160 MHz requires DFS or specific channels. |
| 6 GHz | 20 MHz, 40 MHz, 80 MHz, 160 MHz | Mostly uncontested; 80 MHz is recommended. |

---

## Display Configuration Reference

### Display Modes

**Extended:** Laptop panel and iPad side-by-side. Panel stays on, virtual output to the right.

**Only (Solo):** iPad fills the screen. Laptop panel turns off; desktop lives on the virtual output only.

**Mirror:** Both show the same thing (not commonly used).

### Switching to a Mode

```bash
~/.local/bin/vdisplay mode extended
~/.local/bin/vdisplay mode only
~/.local/bin/vdisplay mode mirror
```

The layout is remembered in `~/.config/sunshine/vdisplay.conf` as `mode=<name>`.

### Applying a Resolution

```bash
~/.local/bin/vdisplay res 1920x1080
~/.local/bin/vdisplay preset ipad    # 2360x1640
~/.local/bin/vdisplay preset 1080p   # 1920x1080
~/.local/bin/vdisplay preset 1440p   # 2560x1440
~/.local/bin/vdisplay preset 4k      # 3840x2160
```

The resolution is saved to `~/.config/sunshine/vdisplay.conf` as `width=<w> height=<h>`.

---

## Web Panel Configuration

### Access

The web panel listens on `https://localhost:8787` by default.

Authorized access requires either:

1. **Bearer token:** `Authorization: Bearer <token>` header
2. **Session cookie:** Automatic after pairing

### Pairing

**Initial pairing:**

1. Find the 6-digit pairing code in the desktop app (Settings → Remote).
2. Open `https://localhost:8787` in a browser.
3. Enter the code.
4. Browser receives a persistent token (stored as a cookie).

**Pairing code validity:** 10 minutes. A new code is minted each time the server restarts.

**Token storage:** Browser stores the token in a session or persistent cookie. The server stores only `sha256(token)`, never the token itself.

### Adding a Remote Client

A client must pair with the app to get access. There is no way to pre-authorize a device without first pairing it.

### Revoking a Client

**Via the app:**

1. Open Settings → Remote.
2. Find the device in the client list.
3. Click "Revoke".

**Via configuration:**

Edit `~/.config/ipad-bridge/remote-clients.json` and delete the entry with the client's ID. Then restart the app.

**Via command line:**

```bash
# List connected clients
curl -H "Authorization: Bearer <token>" https://localhost:8787/api/clients

# Revoke by ID
curl -X POST -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{"id":"<client_id>"}' \
  https://localhost:8787/api/revoke
```

### API Endpoints

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `GET` | `/api/state` | Bearer or cookie | Get current app state (read-only snapshot) |
| `POST` | `/api/command` | Bearer or cookie | Execute a command (payload: `{name, payload}`) |
| `GET` | `/api/commands` | Bearer or cookie | List available commands and their schemas |
| `GET` | `/api/clients` | Bearer or cookie | List paired clients (name, ID, last seen) |
| `POST` | `/api/revoke` | Bearer or cookie | Revoke a client (payload: `{id}`) |
| `GET` | `/ws` | Bearer or cookie | WebSocket stream of state updates |

---

## Notes

**What is safe to edit by hand:**

- `display.conf` — Display connector choice
- `hotspot.json` — Hotspot settings (will be re-validated on startup)
- `vdisplay.conf` — Resolution and layout (applies on next stream or manual command)

**What to never edit by hand:**

- `remote.json`, `remote-clients.json` — Server state; use the app to manage.
- `network.json`, `settings.json` — Internal state; not meant for direct editing.
- `hotspot-auto.json` — Cached scan results; delete if you want a rescan.
- `audit.log` — Append-only; delete to start fresh, but do not edit entries.
- Files in `~/.cache/ipad-bridge` — Transient; can be deleted anytime.

**When configuration is rewritten:**

The app rewrites config files when:

- A hotspot setting is changed via the UI.
- A display target is chosen via the UI.
- The app starts (validation of existing files).

Manual edits are overwritten silently. If you need to preserve a manual change, make it immediately after the app stops and before it starts again.
