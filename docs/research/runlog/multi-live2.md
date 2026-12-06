# Multi-client live run #2 — two Sunshine instances, two virtual outputs

Date: 2026-12-06 08:12–08:40 CST
Laptop: 10.0.0.121 (CachyOS, KDE Wayland `wayland-1`, uid 1000)
Clients: Mint VM107 (10.0.0.235, Moonlight 6.2.0 AppImage, real :0) and Debian VM120 (10.0.0.222, Xvfb :99, llvmpipe, software decode).
Panel API: `Authorization: Bearer $(cat ~/.local/share/sunbeam/e2e/panel-token)`, `POST /api/command {"name":..,"payload":..}`.

## Result: PARTIAL — pairing PASS, slot layout/isolation PASS, **concurrent streams FAIL (firewall)**

Slot-1 could not carry a second live stream because **TCP 48110 (the slot's RTSP port) is not in ufw**.
The instance returns `sessionUrl0=rtspenc://10.0.0.121:48110`, the client aborts after ~10 s, and the
slot journal never logs a client. ufw was out of scope for this run.

| Item | Result | Evidence |
|---|---|---|
| Pairing VM120 -> slot-1 (:48089) | **PASS** | POST /api/pin 200 `{"status":true}`; `/api/clients/list` shows client; `moonlight list 10.0.0.121:48089` -> Desktop / Low Res Desktop / Steam Big Picture |
| Concurrent streams A+B | **FAIL (blocked)** | A streams; B gets launch 200 then `Failed to connect`/10 s abort; `tcp/48110` closed from 10.0.0.222 while `ss` shows LISTEN |
| Encode budget | A: avg 9.0–9.7 ms, max 12.3 ms | B: no session, no stats |
| Layout applied | **FAIL for `left`, PASS for `right`** | `layout.set left` -> `applied:true`, geometry unchanged; kscreen: `applying config failed! Position of enabled output Virtual-Sunbeam-1 is negative (-1,536, 0)` |
| Isolation (kill A) | **PASS** | Virtual-Monitor removed, eDP-1 back at 0,0, Virtual-Sunbeam-1 stays 1536,0 1536x960, slot unit active, krfb alive |
| Cleanup | **PASS** | slot removed, unit inactive/disabled, only eDP-1, main services active |

## 1. Pairing sequence that worked

Slot instance had **no web credentials** (`sunshine.log`: "Open the Web UI to set your new username
and password"). `POST /api/password` with empty current credentials returns
`400 {"error":"Password Mismatch"}`. Sunshine keeps the web creds in the **top level of
`sunshine_state.json`** (`username`, `salt`, `password`), not only in `credentials/`.

```bash
# on the laptop, slot unit stopped first
systemctl --user stop sunshine-sunbeam@1
python3 - <<'P'
import json, os
main=json.load(open(os.path.expanduser("~/.config/sunshine/sunshine_state.json")))
slot=json.load(open(os.path.expanduser("~/.config/sunshine-sunbeam/1/appdata/sunshine_state.json")))
for k in ("username","salt","password"): slot[k]=main[k]
json.dump(slot, open(os.path.expanduser("~/.config/sunshine-sunbeam/1/appdata/sunshine_state.json"),"w"), indent=4)
P
systemctl --user start sunshine-sunbeam@1
curl -sk -u 'admin:LJVFAUO5A5CNDUQNJ2UH' https://127.0.0.1:48090/api/pin      # -> 200 {"pairings":[]}
```

Client (VM120) — **must** export the AppImage's own libs or `pair` segfaults right after
`serverinfo` (works with host libs for `list`, crashes for `pair`; same crash against 47989, so it is
a client-env bug, not slot-specific):

```bash
export DISPLAY=:99 XDG_RUNTIME_DIR=/tmp/xdg-tester QT_QPA_PLATFORM=xcb
export LD_LIBRARY_PATH=/opt/moonlight/squashfs-root/usr/lib
/opt/moonlight/squashfs-root/AppRun pair 10.0.0.121:48089 --pin 4821 &
```

Laptop answers the pending session (the POST needs `pairing_id`, `pin` alone gets a 400):

```bash
GET  https://127.0.0.1:48090/api/pin         -> {"pairings":[{"id":"1477de1d…","name":"roth","address":"10.0.0.222"}]}
POST https://127.0.0.1:48090/api/pin
     {"pin":"4821","pairing_id":"1477de1d54cb76309a8fe099100a5d8f","name":"roth"}
     -> 200 {"status":true}
GET  https://127.0.0.1:48090/api/clients/list -> {"named_certs":[{"name":"roth","enabled":true,...}],"status":true}
```

Stale/abandoned sessions block a retry: `DELETE /api/pin` with `-H 'Content-Type: application/json'
-d '{"pairing_id":"<32 hex>"}'` clears it (a body-less DELETE returns 400).

Note: the client presents itself as **`roth`** (name inherited from `Moonlight.conf`), so two
clients share one display name in the slot's client list.

## 2. Concurrency — A works, B blocked on ufw

Started both, A from VM107 (main, :47989), B from VM120 (slot, :48089):

```
VM107: AppImage --appimage-extract-and-run stream 10.0.0.121:47989 "Extend Desktop (second screen)" \
       --resolution 1920x1080 --fps 60 --bitrate 20000 --video-codec HEVC --video-decoder software
VM120: AppRun stream 10.0.0.121:48089 Desktop --resolution 1536x960 --fps 60 \
       --bitrate 10000 --video-codec H.264 --video-decoder software
```

Hosting the main host by bare IP is now ambiguous: both instances advertise mDNS on 10.0.0.121 and
Moonlight picked `cachyos-x8664-1` (`Failed to find application Desktop`). **Use `10.0.0.121:47989`.**

B's side:
```
00:00:06 Launch response: <sessionUrl0>rtspenc://10.0.0.121:48110</sessionUrl0>
00:00:14 Cleaning up audio stream... / Cleaning up platform...
```
Slot journal after `Executing [Desktop]`: nothing (no client, no session). Evidence of the block:
```
$ timeout 5 bash -c "echo > /dev/tcp/10.0.0.121/48110"     # from 10.0.0.222
rtsp-closed
$ ss -tulnH | grep 48110
tcp LISTEN 0 4096 0.0.0.0:48110 0.0.0.0:*
$ ufw status | grep slot1
48084:48090/tcp   ALLOW 10.0.0.0/24
48098:48110/udp   ALLOW 10.0.0.0/24
```
48110 **tcp** is missing (only the udp range covers it). No ufw change was made.

### Sampled numbers (stream A, 2 s cadence, ~12 s window)

| sample | encode avg ms | encode max ms | frames_sent/2s | kbps | drops | CPU A | CPU B |
|---|---|---|---|---|---|---|---|
| 1 | 9.03 | 11.48 | 27 | 912 | 0 | 109 % | 0.0 % |
| 2 | 9.67 | 11.80 | 28 | 946 | 0 | 114 % | 0.0 % |
| 3 | 9.12 | 11.40 | 28 | 946 | 0 | 114 % | 0.0 % |
| 4 | 9.54 | 12.00 | 28 | 946 | 0 | 114 % | 0.0 % |
| 5 | 9.26 | 12.25 | 30 | 1014 | 0 | 109 % | 0.0 % |
| 6 | 9.36 | 12.13 | 29 | 980 | 0 | 114 % | 0.0 % |

`ps -o pcpu`: A 100 %, B 0.2 % (B idle: launch handled, no session).
GPU busy: `/sys/class/drm/card*/device/gpu_busy_percent` **does not exist** on this host (i915 exposes
no such file) — no GPU-busy reading available. Encoder was VAAPI (`h264_vaapi`/`hevc_vaapi` present);
A's ~14 fps and ~1 Mbps reflect a static desktop.

## 3. Layout

With panel present and the slot output alive:
```
BEFORE: eDP-1 0,0 1536x960 | Virtual-Sunbeam-1 1536,0 1536x960
layout.set {"positions":{"1":"right"}}
 -> applied:true argv=["kscreen-doctor","output.Virtual-Sunbeam-1.position.1536,0"]
AFTER:  eDP-1 0,0 1536x960 | Virtual-Sunbeam-1 1536,0 1536x960      (no overlap)
layout.set {"positions":{"1":"left"}}
 -> applied:true argv=["kscreen-doctor","output.Virtual-Sunbeam-1.position.-1920,0"]
AFTER:  unchanged (1536,0)
kscreen-doctor output.Virtual-Sunbeam-1.position.-1536,0
 -> applying config failed! Position of enabled output Virtual-Sunbeam-1 is negative (-1,536, 0)
```
`right` is real and correct; `left` is impossible here because KWin rejects negative coordinates for
the krfb virtual output — and `kscreen-doctor` still exits 0, so `layout.set`'s `applied` flag is a lie
for that case. The `Virtual-` prefix fix in `app/core/layout.py` is what makes the `right` case work
at all (before it, every arg named `Sunbeam-1` and was silently ignored).

Observation while both outputs existed: once the slot's `Virtual-Sunbeam-1` was present, the main
instance's prep (`vdisplay start`, unnamed) left **`Virtual-Monitor` at 0,0 and eDP-1 disabled**, i.e.
the "extend" app behaved like solo. It overlapped the slot output (both at 0,0) and KWin then moved
the slot output to 1920,0 on its own.

## 4. Isolation

A streaming, slot output 1536,0 1536x960:
```
kill -9 -- -$(cat /tmp/moon-a.pid)        # client A process group, mid-stream
+6 s: eDP-1 0,0 1536x960 | Virtual-Sunbeam-1 1536,0 1536x960
      sunshine-sunbeam@1 active, krfb-virtualmonitor --name Sunbeam-1 --resolution 1536x960 alive
```
Virtual-Monitor was torn down, the panel came back at 0,0, and the slot's output kept its exact
geometry and process. Stream B could not be run (see §2), so "B keeps producing stats" is unverified.

## 5. Cleanup / baseline

```
POST /api/command {"name":"instances.remove","payload":{"slot":1,"purge":false}}
 -> {"ok":true,"removed":true}
systemctl --user is-active sunshine-sunbeam@1  -> inactive ; is-enabled -> disabled
sunshine.service active, sunbeam.service active
ss -tulnH | grep 4808x/4809x/481xx -> (none)
pgrep krfb-virtualmonitor -> (none)
kscreen-doctor -o -> eDP-1 0,0 1536x960 only
instances.json -> {"slots":{}}
```

## Changes made to the laptop

- Synced `app/core/instances.py` (output_name `Virtual-Sunbeam-n`) and `app/core/layout.py`
  (`kscreen_arg` prefixes `Virtual-`) from the repo to `~/.local/share/sunbeam/src/app/core/`
  (backups `/tmp/instances.py.bak2`, `/tmp/layout.py.bak2`); `sunbeam.service` restarted once.
- Slot-1 state file: copied `username`/`salt`/`password` from the main state (web creds).
- Nothing else persistent: instance removed, no units enabled, no ufw change, no solo mode,
  no display-priv.
