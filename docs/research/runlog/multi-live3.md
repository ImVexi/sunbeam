# Multi-client live run #3 — two concurrent streams, layout, isolation

Date: 2026-12-06 08:39–08:53 CST
Laptop: 10.0.0.121 (CachyOS, KDE Wayland `wayland-1`, uid 1000), Sunbeam build `4b7785e` at `~/.local/share/sunbeam/src`
Clients: VM107 `10.0.0.235` (Moonlight 6.2.0 AppImage, real `:0`) and VM120 `10.0.0.222` (AppImage squashfs, Xvfb `:99`, llvmpipe, software decode)
Panel API: `POST http://127.0.0.1:8787/api/command` with `Authorization: Bearer $(cat ~/.local/share/sunbeam/e2e/panel-token)` and body `{"name": "<command>", "payload": {...}}` (the field is **`name`**, not `command` — `{"command":…}` returns `unknown command ''`). `/api/state` takes ~8 s, so allow `-m 20`.

Artifacts: `docs/research/runlog/multi3-artifacts/` (`multi3-a.ndjson`, `multi3-b.ndjson`, `multi3-pass2.jsonl`, `multi3-samples.jsonl`).

## Result: PASS with two caveats — both streams ran together, but slot launch needs a pre-created output and `left` layout cannot work while the panel is disabled

| Item | Result | Evidence |
|---|---|---|
| Slot 1 add + unit active + capture | **PASS** | `instances.add` -> `active:true`, ports 48084/48089/48090/48098-48100/48110, `output_name = Virtual-Sunbeam-1`; no kwingrab/encoder fatal once the output existed |
| Concurrent streams A+B | **PASS (after pre-creating slot output)** | A: 1920x1080 HEVC 20 Mbps, 66 stats 08:50:27–08:51:32; B: 1536x960 H.264 10 Mbps, 71 stats 08:50:43–08:51:53; **49 s of overlap** |
| Per-stream encode budget | **PASS** | A avg 9.87 ms / peak 25.3 ms, 2110 frames, 0 drops, ~1125 kbps; B avg 5.55 ms / peak 25.5 ms, 1835 frames, 0 drops, ~898 kbps |
| Layout right | **PASS** | `applied:true`, `Virtual-Sunbeam-1` moved 11520,0 -> **1920,0**; no overlap with `Virtual-Monitor` 0,0 1098x618; no negative coordinates |
| Layout left | **FAIL** | plan `eDP-1 -> 1536,0`, `Virtual-Sunbeam-1 -> 0,0`; kscreen answers `Output with name or uuid eDP-1 not found.` (rc=0) and geometry does not change, yet `applied:true` |
| Isolation (SIGKILL A) | **PASS** | `Virtual-Monitor` gone at +5 s, eDP-1 back at 0,0 1536x960; `Virtual-Sunbeam-1` stays 1536x960 (1536,0), B stats 51 -> 56 -> 61 over 10 s |
| Cleanup | **PASS** | slot removed, unit inactive/disabled, only `:47990` listening, no `krfb-virtualmonitor`, eDP-1 0,0 1536x960 only, `instances.json` gone, main services active |
| ufw | unchanged | slot-1 rules still exactly: 48084:48090/tcp and 48098:48110/tcp+udp from 10.0.0.0/24 and 10.42.0.0/24 |

## 1. Slot setup

```
POST /api/command {"name":"instances.add","payload":{"slot":1,"position":"right","copy_pairing":true}}
 -> {"ok":true,"data":{"slot":1,"unit":"sunshine-sunbeam@1.service","active":true,
     "ports":{"base":48089,"https":48084,"http":48089,"web":48090,"video":48098,
              "control":48099,"audio":48100,"rtsp":48110},"output":"Sunbeam-1",...}}
systemctl --user is-active sunshine-sunbeam@1 -> active
```
Generated conf contains `output_name = Virtual-Sunbeam-1`, `sunbeam_strict_output = true`,
`sunbeam_events_socket = /run/user/1000/sunshine-sunbeam-1.sock`,
`global_prep_cmd = [{"do":"…/vdisplay start --name Sunbeam-1 --position right", …}]`.

Pairing was intact from last night: `GET :48090/api/clients/list` -> `roth`, `roth`, `mint-vm107`
(the slot's `sunshine_state.json` already has the main host's `username`/`salt`/`password`).
Web API auth uses `admin:LJVFAUO5A5CNDUQNJ2UH` (main state's password is the salted hash, so the
`username:password` from the state file is **not** a valid credential).

## 2. Concurrency

A = VM107 -> `10.0.0.121:47989`, app **`Extend Desktop (second screen)`** (the main host has no app
named plain "Desktop"), 1920x1080@60, HEVC, 20 Mbps, software decode.
B = VM120 -> `10.0.0.121:48089`, app `Desktop`, 1536x960@60, H.264, 10 Mbps, software decode.

Raw event summary over the 49 s overlap (all `stream.stats` in the NDJSON files):

| | A (main, Virtual-Monitor) | B (slot 1, Virtual-Sunbeam-1) |
|---|---|---|
| resolution | 1920x1080 | 1536x960 |
| encode avg / min / peak | **9.87 / 5.43 / 25.3 ms** | **5.55 / 3.49 / 25.53 ms** |
| frames encoded | 2110 (≈32 fps) | 1835 (≈26 fps) |
| frames dropped | 0 | 0 |
| bitrate avg | ~1125 kbps | ~898 kbps |
| Sunshine CPU (instantaneous) | 109–112 % | 4–9 % |

Sample timeline (2 s cadence, `/tmp/multi3-samples.jsonl`, 30 rows):

| t | A frames/2s | A encode avg | A kbps | B frames/2s | B encode avg | B kbps |
|---|---|---|---|---|---|---|
| 2 s | 60 | 9.04 | 1014 | 54 | 5.83 | 889 |
| 6 s | 62 | 9.17 | 1047 | 50 | 6.26 | 845 |
| 12 s | 58 | 9.54 | 980 | 50 | 6.38 | 845 |
| 18 s | 60 | 9.36 | 1014 | 51 | 6.00 | 862 |

Both encoders stayed inside a 16.7 ms frame budget on average (peaks ~25 ms at scene/IDR changes);
neither stream starved the other. A's capture_to_send peaked at 270 ms on session start, then settled.

### Two real blockers found while getting there

**(a) Slot sessions 503 until the slot output already exists.** Sunshine probes encoders *before*
`global_prep_cmd` runs, and with `sunbeam_strict_output` the probe cannot find `Virtual-Sunbeam-1`
because only the prep command creates it:

```
[08:45:29.007] Error: [kwingrab] No output named 'Virtual-Sunbeam-1' and sunbeam_strict_output is enabled
[08:45:30.663] Fatal: Unable to find display or encoder during startup.
client: Launch response … <root status_code="503" status_message="Failed to initialize video capture/encoding.
        Is a display connected and turned on?">
```
The prep command *does* run right after encoder init (`[08:46:30.738] Info: Executing Do Cmd: … vdisplay start --name Sunbeam-1`),
so the ordering is the bug: the output has to exist before `/launch`. Workaround used here (also what
`vdisplay` would do): `vdisplay start --name Sunbeam-1 --position right` **before** starting the client;
after that B got `200 <sessionUrl0>rtspenc://10.0.0.121:48110</sessionUrl0>` and streamed. Proper fix is
to create the output on `instances.add` / unit start (or before encoder probe), not in prep.
Note the unit's `ExecStopPost` removes the output on restart, so a pre-created output is lost on
`systemctl restart sunshine-sunbeam@1` and has to be re-created.

**(b) VM120 client env.** AppRun + `nohup setsid` dies silently right after the launch response
(last log line is the launch XML, process gone, no cleanup lines). The same stream run as
`/opt/moonlight/squashfs-root/usr/bin/moonlight stream …` with
`LD_LIBRARY_PATH=/opt/moonlight/squashfs-root/usr/lib` survives. Not host-side.

Also observed: the main host's "Extend Desktop (second screen)" leaves **only `Virtual-Monitor` and
disables eDP-1** (same solo-like behaviour as run #2), logical geometry 1098x618 at scale 1.75,
while the slot output sits far right (11520,0) because each prep re-places it right of the last one.

## 3. Layout

Both streams live:
```
BEFORE  Virtual-Sunbeam-1 11520,0 1536x960 | Virtual-Monitor 0,0 1098x618

layout.set {"positions":{"1":"right"}}
 -> applied:true argv=["kscreen-doctor","output.Virtual-Sunbeam-1.position.1920,0"]
AFTER   Virtual-Sunbeam-1 1920,0 1536x960  | Virtual-Monitor 0,0 1098x618     (no overlap, no negatives)

layout.set {"positions":{"1":"left"}}
 -> applied:true layout=[{Sunbeam-1 0,0 1536x960}]
    argv=["kscreen-doctor","output.eDP-1.position.1536,0","output.Virtual-Sunbeam-1.position.0,0"]
AFTER   unchanged (1920,0)
$ kscreen-doctor output.eDP-1.position.1536,0 output.Virtual-Sunbeam-1.position.0,0
  Output with name or uuid eDP-1 not found.
  rc=0
```
The non-negative rule itself is right (plan has no negative coordinates); the `left` case fails for a
different reason: it must move the panel, but the main session has disabled eDP-1, so the first
argument fails and kscreen-doctor exits 0 without applying the second. `applied:true` is then a lie.
`left` should only be offered when the panel is an enabled output, or the plan should anchor on the
first enabled output rather than assuming eDP-1.

## 4. Isolation

```
t=0   Virtual-Sunbeam-1 1920,0 1536x960 | Virtual-Monitor 0,0 1098x618   B stats 51
kill -9 -- -$(cat /tmp/moon-a.pid)       # VM107, mid-stream
t=5   eDP-1 0,0 1536x960 | Virtual-Sunbeam-1 1536,0 1536x960            B stats 56
      krfb-virtualmonitor --name Sunbeam-1 --resolution 1536x960 alive, unit active
t=10  same geometry                                                      B stats 61
```
`Virtual-Monitor` is torn down, the panel comes back at 0,0, the slot output keeps its size and keeps
streaming (5 new stats every 5 s). It reflows from 1920,0 to 1536,0 because the panel reappears —
expected, and it stays inside the non-negative rule.

## 5. Cleanup / baseline

```
POST instances.remove {"slot":1,"purge":false} -> {"ok":true,"removed":true,"purged":false}
sunshine-sunbeam@1: is-active inactive, is-enabled disabled
sunshine.service active, sunbeam.service active
ss -tulnH -> only 0.0.0.0:47990
pgrep krfb-virtualmonitor -> none
kscreen-doctor -> only eDP-1 0,0 1536x960
~/.config/sunbeam/instances.json -> absent
```
ufw was **not** touched; the owner-approved slot-1 rules remain:
`48084:48090/tcp`, `48098:48110/tcp`, `48098:48110/udp` for both `10.0.0.0/24` and `10.42.0.0/24`.

## Appendix — command log (chronological, abbreviated)

```
# discovery
read docs/research/runlog/multi-live2.md, tests/e2e/run.sh, app/core/{instances,layout,service,remote}.py
ssh laptop: git log (no repo), config/instances.json absent, panel-token present
curl /api/state (Bearer token) -> 200 after 8.1 s
sudo ufw status | grep 4808/4809/4811  -> tcp 48110 now present
# slot add
POST /api/command instances.add {"slot":1,"position":"right","copy_pairing":true}
curl -sk -u admin:… https://127.0.0.1:48090/api/clients/list -> roth, roth, mint-vm107
# first concurrent attempt 08:40:50
VM107: Moonlight AppImage stream 10.0.0.121:47989 "Extend Desktop (second screen)" 1920x1080 HEVC 20000
VM120: AppRun stream 10.0.0.121:48089 Desktop 1536x960 H.264 10000  -> 503 (no slot output yet)
journalctl -u sunshine-sunbeam@1 -> "No output named 'Virtual-Sunbeam-1'" x8 -> Fatal
# diagnostic
~/.local/bin/vdisplay start --name Sunbeam-1 --position right  -> "ready: Virtual-Sunbeam-1 1920x1080"
systemctl --user restart sunshine-sunbeam@1   # ExecStopPost removed the output again -> 503 repeats
# working attempt 08:50
vdisplay start --name Sunbeam-1 --position right
events.py 95 /tmp/multi3-a.ndjson (sunshine-events.sock) ; same for sunshine-sunbeam-1.sock
VM107 stream A, then VM120: squashfs-root/usr/bin/moonlight stream … -> 200 + 1536x960x60
sampler2.py 62s (encode_ms schema, /proc CPU deltas, kscreen geometry)
instances.layout.set {1:left} / {1:right}, kscreen-doctor -o before/after, direct kscreen argv
kill -9 -- -183198 (VM107) ; kscreen+stats at +0/+5/+10
kill VM120 client ; instances.remove {slot:1} ; baseline checks
```
Solo mode and display-priv were not used; no other VM was touched; nothing was pushed.
