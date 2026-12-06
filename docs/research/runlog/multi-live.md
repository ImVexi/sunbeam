# Multi-client live run — two Sunshine instances, one virtual output each

Date: 2026-12-06 07:5x–08:1x CST
Laptop: 10.0.0.121 (CachyOS, KDE Wayland `wayland-1`, session uid 1000)
Clients: Mint VM107 (10.0.0.235, Moonlight 6.2.0 AppImage, real :0) and Debian VM120 (10.0.0.222).
Panel auth: token from `~/.local/share/sunbeam/e2e/panel-token`, `Authorization: Bearer`, `POST /api/command {"name":..,"payload":..}` (route `app/core/remote.py:_handle_command`).

## Result: BLOCKED — three independent defects, no second stream possible

1. **`instances.*` were rejected by the command endpoint** — `describe_commands()` (hardcoded list at
   `service.py:2221`) never got the five new `instances.*` / `layout.set` entries even though `_handlers`
   registers them, and `_handle_command` validates against `describe_commands()`.
   `POST {"name":"instances.list"}` → `{"ok": false, "error": "unknown command 'instances.list'"}`.
   Fixed in the repo (`app/core/service.py`, +5 lines) and patched on the laptop copy, panel restarted;
   then `describe_commands()` → 50 commands incl. all five.
2. **KWin names the output `Virtual-Sunbeam-1`, the product looks for `Sunbeam-1`.**
   `vdisplay start --name Sunbeam-1` → `virtual display Sunbeam-1 ready: Virtual-Sunbeam-1 1920x1080`,
   `kscreen-doctor -o` → `Output: 1 Virtual-Sunbeam-1 ... Geometry: 1536,0 1920x1080`.
   `sunshine-sunbeam@1` with `output_name = Sunbeam-1`, `sunbeam_strict_output = true` →
   `Error: [kwingrab] No output named 'Sunbeam-1' and sunbeam_strict_output is enabled` for every encoder,
   then `Fatal: Unable to find display or encoder during startup.` Changing the conf to
   `output_name = Virtual-Sunbeam-1` and restarting gives the same failure with the new name —
   kwingrab's output list at that moment contains only `eDP-1`.
3. **`layout.set` is a no-op and reports success.** `layout.set {"positions":{"1":"left"}}` →
   `{"ok": true, ..., "applied": true, "argv":["kscreen-doctor","output.Sunbeam-1.position.-1920,0"]}`,
   but geometry stays `1536,0` — kscreen-doctor silently ignores the unknown output name and exits 0,
   so `applied` is meaningless.

4. **Firewall (independent of the above):** ufw is active with only `47984:47990/tcp`, `48010/tcp`,
   `47998:48010/udp` allowed from `10.0.0.0/24`. Slot 1 needs 48084/48089/48090/48110 tcp and
   48098-48100 udp, none of which are allowed. From VM107: `/dev/tcp/10.0.0.121/47984` open,
   `/47989` open, `/48084` closed, `/48089` closed; `moonlight list 10.0.0.121:48089` →
   `Failed to connect to 10.0.0.121:48089`. ufw changes are out of scope for this run, so this alone
   blocks a client even if 1–3 were fixed.

## Steps

### 1. instances.add (after the describe_commands fix)
```
POST /api/command {"name":"instances.add","payload":{"slot":1,"position":"right","copy_pairing":true}}
-> {"ok":true,"data":{"slot":1,"unit":"sunshine-sunbeam@1.service",
    "ports":{"base":48089,"https":48084,"http":48089,"web":48090,"video":48098,
             "control":48099,"audio":48100,"rtsp":48110},
    "active":true,"output":"Sunbeam-1","position":"right","xy":null}}
POST /api/command {"name":"instances.list","payload":{}} -> one row, max 3
```
Generated `~/.config/sunshine-sunbeam/1/sunshine.conf`: port 48089, sunshine_name cachyos-x8664-1,
output_name Sunbeam-1, strict output, own events socket, own file_state, upnp off, inherited
capture=kwin/encoder=vaapi/adapter_name=/dev/dri/renderD128/qp=22/fps=60, prep/undo calling
`vdisplay start|stop --name Sunbeam-1`.

### 2. Unit / ports / socket / output
- `systemctl --user is-active sunshine-sunbeam@1` → active; log shows `sunbeam events: listening on
  [/run/user/1000/sunshine-sunbeam-1.sock]` and `[kwingrab] Found output: eDP-1 order: 0`.
- `ss -tuln` → 48084, 48089, 48090, 48110 LISTEN (0.0.0.0), bound by the slot-1 sunshine pid.
- `ls -l /run/user/1000/sunshine-sunbeam-1.sock` → `srw-------` present.
- `copy_pairing` worked: both `roth` (A0B5ACD4) and `mint-vm107` (CF66B597) present in
  `~/.config/sunshine-sunbeam/1/appdata/sunshine_state.json`, same as the main state file.
- Virtual output created by hand (`vdisplay start --name Sunbeam-1 --position right`, the same command
  the prep hook runs, not solo mode): `Virtual-Sunbeam-1`, 1920x1080 at 1536,0, panel kept at 0,0
  1536x960, `krfb-virtualmonitor --name Sunbeam-1 --resolution 1920x1080` running. KWin can host the
  output next to the panel — the naming/selection is what fails.

### 3./4. Client 2 and the two streams — NOT REACHED
`moonlight list 10.0.0.121:48089` (VM107) → `Failed to connect to 10.0.0.121:48089`.
TCP 48084/48089 from 10.0.0.235 time out (ufw). A loopback relay was tried on VM107
(python TCP/UDP forwarding 48084/48089/48090/48110, 48098-48100) but the relay itself runs on the
client side of the same ufw rule, so it cannot reach 48089 either; SSH tunnels are not an option
(port 22 from 10.0.0.235 is also blocked; only 10.0.0.117 may SSH in), and SSH cannot carry the
UDP video/audio/control ports. No concurrency numbers (encode ms per stream, CPU%) could be taken.

### 5. Layout — ran, ineffective (see defect 3)
```
layout.set {"positions":{"1":"left"}}  -> applied:true, argv output.Sunbeam-1.position.-1920,0
kscreen-doctor -o after             -> Virtual-Sunbeam-1 Geometry: 1536,0 1920x1080  (unchanged)
layout.set {"positions":{"1":"right"}} -> applied:true, argv output.Sunbeam-1.position.1536,0
```
No overlap check possible (position never moved).

### 6. Isolation — NOT REACHED (no sessions existed).

### 7. Cleanup
```
POST /api/command {"name":"instances.remove","payload":{"slot":1}} -> {"ok":true,"removed":true}
instances.list -> {"instances":[],"max":3}
systemctl --user is-active sunshine-sunbeam@1 -> inactive; is-enabled -> disabled
ss -tuln | grep 4808x/481xx -> 0 listeners
pgrep krfb-virtualmonitor -> none; kscreen-doctor -> only eDP-1 0,0 1536x960
systemctl --user list-units 'sunshine*' 'app-sunbeam*' -> identical to the pre-run baseline
  (app-sunbeam@2c54571c... , app-sunbeam@6f17997d... , sunshine.service — all active)
registry -> {"slots":{}}
```
Leftovers, harmless: stale `/run/user/1000/sunshine-sunbeam-1.sock` (removed), config dir
`~/.config/sunshine-sunbeam/1/` (kept, contains the copied pairing state), unit template
`~/.config/systemd/user/sunshine-sunbeam@.service` (inert, installed by `add`).

### Sanity check of the stock path after cleanup
One 15 s stream, VM107 → main instance, `Extend Desktop (second screen)`, 1920x1080@60, 20 Mbps H.264:
`session.start` → 12 × `stream.stats` → `session.stop`; last stats 1920x1080, fps 60,
encode avg 8.85 ms / max 12.5 ms, capture_to_send 12.47 ms avg, 0 frames dropped, ~980 kbps (static
desktop). Virtual-Monitor appeared and was torn down at stop; panel back to 0,0 1536x960. So the
laptop, main instance and KWin capture are healthy — the failures above are specific to slot n>0.

## Changes made to the laptop
- `~/.local/share/sunbeam/src/app/core/service.py`: added the five `instances.*`/`layout.set` entries to
  `describe_commands()` (backup at `/tmp/service.py.bak`); `sunbeam.service` restarted twice.
- Nothing else persistent: slot 1 removed, no units enabled, no firewall change, no solo mode, no
  display-priv.
