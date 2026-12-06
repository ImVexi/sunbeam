# P3 — Where the latency goes: host-side measurement over wired USB

Read-only measurement pass against the live laptop (`jayden87@10.0.0.121`, CachyOS, kernel
`7.3.5-2-cachyos-eac`). Nothing was restarted, reconfigured, written to sysfs, or POSTed to any API.
Probe window: 2026-12-06 05:07–05:25 CST. All labels are OBSERVED (read off the live host),
CODE (read out of Sunshine source in `/root/projects/sunshine-src`, upstream `master` @ `caed55d` —
the deployed binary is a fork, so wording may differ), or INFERRED (reasoning from the two).

## 0. What the measurement window can and cannot show

- The user journal holds **one boot only** (`--list-boots` → single entry, first entry 03:09:56
  today). There is **no 7-day history**: the persistent journal is not keeping past boots, so the
  session in which the owner saw 6 ms / 16 ms left no trace. OBSERVED
- `journalctl --user -u sunshine | grep -ic latency` → **0**. No stream has run since the last
  Sunshine start (04:22:37); only encoder probes and web-UI polling appear. OBSERVED
- So the two numbers are analysed below from the live configuration, the link, and a host-side
  encode benchmark — not from a recorded session. Every "value" that needs a connected client is
  marked as not measurable.

## 1. Health finding that outranks latency

Sunshine segfaulted **three times in seven minutes** before the current run:

| Time | Evidence |
|---|---|
| 04:15:49 | `Process 2563943 (sunshine) ... status=11/SEGV`, frame in `libxml2.so.16 + 0x186160` |
| 04:18:54 | same, `#0 n/a (n/a + 0x0)` |
| 04:22:33 | same, `#0 n/a (n/a + 0x0)` |

All three dumps name `libLLVM.so.23.1` as a module without build-id; two have an unresolved PC.
The current instance (pid 3673222) has been up 46 min with no crash. Start-up cost of each crash is
a full stream teardown. OBSERVED. Any latency work is worthless if the host drops the session every
few minutes; this belongs at the top of the fix list even though it is not a latency item.

## 2. Link facts (USB-C reverse tether)

| Item | Value | Label |
|---|---|---|
| iPad USB device | `05ac:12ab` at `/sys/bus/usb/devices/2-1.2`, **speed 10000** (USB 3.2 Gen 2×1), behind a 10 Gb hub on bus 2 | OBSERVED |
| NCM functions | interface `2-1.2:5.2` → `usb0` (10.42.1.1/24, UP); `2-1.2:5.4` → `usb1` (DOWN) | OBSERVED |
| USB power state | `power/control=on`, `autosuspend_delay_ms=2000`, `runtime_status=active` | OBSERVED |
| `cdc_ncm` NTB | `dwNtbInMaxSize=32764`, `dwNtbOutMaxSize=32764`, `rx_max=16384`, `tx_max=16385`, `min_tx_pkt=13313`, `wNtbOutMaxDatagrams=512` | OBSERVED |
| TX batching timer | `tx_timer_usecs=400` (0.4 ms hold per TX burst) | OBSERVED |
| Module param | `prefer_mbim=Y` (default; not the negotiated function here) | OBSERVED |
| MTU | 1500 on `usb0` **and** on a 32 KB-capable NCM link | OBSERVED |
| qdisc | `fq_codel` root, `target 5ms`, `interval 100ms`, `quantum 1514`, `limit 10240p`; 36 requeues, 0 drops | OBSERVED |
| Offloads | `gro on`; `tso off`, `gso off [requested on]`, `tx/rx-checksum off`, `scatter-gather off` | OBSERVED |
| `/sys/class/net/usb0/speed` | reports **100** (Mb/s) — misleading for cdc_ncm, the USB link is 10 Gb | OBSERVED |
| IRQ | `xhci_hcd 0000:00d.0` IRQ 131, 49.7 M interrupts, all on CPU4; affinity mask `0-7` | OBSERVED |

Idle RTT to the iPad (no stream, `usb0`, 0% loss):

```
50 pings @0.2s, 56 B : min/avg/max/mdev = 1.333 / 2.049 / 2.443 / 0.168 ms
50 pings @0.2s, 1200 B: min/avg/max/mdev = 1.443 / 2.045 / 2.377 / 0.209 ms
```

2 ms on a 10 Gb point-to-point NCM link is high — an Ethernet hop to the gateway is sub-ms. Payload
size does not move it, so it is not serialisation: it is per-packet cost in the iPad's NCM stack or
the host's URB completion (one interrupt context, one netdev queue). This 2 ms is a **floor under
every frame** on this path and cannot be removed from the host side. OBSERVED, cause INFERRED.

### Not the iPad path, but poisons LAN comparisons

`/sys/bus/usb/devices/2-3` is an **ASIX AX88179B** (`0b95:1790`) at 5000 Mb driven by `cdc_ncm`
instead of `ax88179_178a` — that is the wired uplink at 10.0.0.121. The homelab note records
10–15 ms of added latency/jitter for exactly this mis-bind. Any "LAN is faster than USB" verdict
measured over this adapter is invalid. OBSERVED (binding), INFERRED (penalty size).

## 3. Capture, display and pacing facts

| Item | Value | Label |
|---|---|---|
| Capture backend | `capture = kwin` → `[kwingrab]` screen cast over PipeWire (`node=129`), *not* KMS, *not* the xdg portal prompt path | OBSERVED (config + log) |
| Captured output | `Virtual-Monitor`, `resolution 2360x1640`, offset 0x0, from `krfb-virtualmonitor --resolution 2360x1640` | OBSERVED |
| Refresh | `Modes: 1:2360x1640@60.00*!`, `Vrr: incapable`; eDP panel also 60.00, `Vrr: Never` | OBSERVED (`kscreen-doctor -o`) |
| Desktop scale | KWin reports `Scale: 1.75`, geometry 1349x938, rotation 1 — but `~/.config/sunshine/vdisplay.conf` says `scale=1.25`. State drift: a `vdisplay` re-apply would change text size | OBSERVED |
| Colour depth | `Info: Color depth: 10-bit`; PipeWire negotiates `p010le`, encoder input `p010le` | OBSERVED (log) |
| Encoder | `encoder = vaapi`, `adapter_name=/dev/dri/renderD128` (Arc 140V, `xe` driver, iHD 26.3.5); probes succeed for `h264_vaapi`, `hevc_vaapi`, `av1_vaapi` | OBSERVED |
| Rate control | `VBR rate control with single frame VBV size (whitelist override)`; `qp = 22`; AV1 level 4.1, 1×1 tiles | OBSERVED (log) / CODE |
| client-requested bitrate | probe only: `Streaming bitrate is 1000000` | OBSERVED |
| `fec_percentage` | absent from config → **default 20 %** | CODE (`config.h`) |
| `min_threads` | absent → **default 2** (largely inert for a VAAPI surface) | CODE (`config.cpp:719`) |
| `min_fps_factor` | **2** → `minimum_fps_target = framerate/2 = 30`, `max_frametime ≈ 33 ms` | OBSERVED (config) + CODE (`video.cpp:2749`) |
| Pacer | Per-frame: `ratecontrol_next_frame_start` advances by exactly one frame interval; packets inside a frame are released at `frame_start + 1 ms × n / packets_in_1ms`, where `packets_in_1ms = 80 % of bitrate / blocksize` | CODE (`stream.cpp:1633,1739-1901`) |
| Latency field | `frame_header.frame_processing_latency = now − packet->frame_timestamp` (capture pts), 0.1 ms units, logged as `Frame processing latency (min/max/avg): …ms` every 20 s at debug | CODE (`stream.cpp:1672-1680`, `logging.h:163-198`) |
| Log level | `min_log_level = 0` (verbose) → that 20 s logger **is** enabled and will appear during any session | OBSERVED + CODE |
| Process cost | sunshine pid 3673222: 0.2 % CPU, RSS 69 MB, 19 threads; krfb-virtualmonitor 3.8 % CPU; Sunbeam app 1.1 % CPU, 174 MB RSS | OBSERVED |
| CPU | all 8 policies `governor=powersave`, `EPP=performance`, min 400 MHz, max 4.5 GHz (0–3) / 3.5 GHz (4–7) | OBSERVED |
| Wi-Fi | `wlan0` is the 10.42.0.1 AP, `power_save: off`, not connected as a client; not in the path | OBSERVED |
| Thermals idle | acpitz 46 °C, SEN1–3 45–49 °C | OBSERVED |

## 4. Encoder cost, measured on this host

`ffmpeg -vaapi_device /dev/dri/renderD128`, `testsrc2=size=2360x1640:rate=60`, `-qp 22`,
**600 frames**, `format=<fmt>,hwupload` per frame, `nice -n 19`, output to `-f null`:

| Codec / input | Wall | fps | ms per frame |
|---|---|---|---|
| AV1 10-bit (`p010le`) | 4.61 s | 130.1 | **7.69** |
| AV1 8-bit (`nv12`) | 2.85 s | 210.2 | **4.76** |
| HEVC 10-bit | 4.84 s | 124.1 | **8.06** |
| HEVC 8-bit | 2.80 s | 214.1 | **4.67** |
| H.264 8-bit | 2.67 s | 224.4 | **4.46** |
| H.264 10-bit | — | — | unsupported (`No usable encoding profile`) |

OBSERVED. Two caveats, both material:

1. **Do not read the 120-frame run.** The same command at 120 frames reports 15.2 ms/frame for AV1
   10-bit because ~0.9 s of process/VAAPI init is amortised over 2 s of work. 15.2 ms looks
   seductively like "16 ms" but is an artefact. Steady state is 7.7 ms.
2. Synthetic `testsrc2` is easier than desktop content in some frames and harder in others; treat
   these as the encoder's share of the budget, ±1–2 ms, not as a session measurement.

10-bit costs **+2.9 ms/frame** over 8-bit on both AV1 and HEVC, and caps the host at ~130 fps of
encode head-room — 46 % of the 16.7 ms frame budget consumed by encode alone, before capture
conversion, FEC (20 %) and the 2 ms link floor.

## 5. The two numbers

`1000/60 = 16.667 ms`. The host is a 60 Hz virtual output with a pacer that spreads each frame's
packets across exactly one frame interval, so **16.7 ms is the quantum of this system**; any number
near it is a count of frame periods, not a measurement of work.

**16 ms — one frame period (pacing/queueing), not compute.** OBSERVED structures, INFERRED
attribution:

- KWin composites the virtual output, then hands the buffer over PipeWire: the frame Sunshine
  receives is the *previous* composite. Mean half a frame, worst case a full frame. INFERRED
- `stream.cpp` paces a frame's packets over `[frame_start, frame_start + 1 period]` and will not
  start the next frame earlier (`ratecontrol_frame_start = max(next_frame_start, now)`). The tail
  of a fat frame — and therefore the client's last packet — lands up to 16.7 ms after capture. CODE
- `fq_codel target 5ms` allows another ~5 ms of queueing before dequeue under a burst. OBSERVED
  config (parameter), INFERRED effect.

**6 ms — host processing, and it is dominated by encode.** Moonlight's "host processing latency"
is built from `frame_processing_latency` (capture pts → just before send). Measured encode alone is
4.8 ms (8-bit) to 7.7 ms (10-bit AV1) at this resolution, so a 6 ms reading is exactly what a
mostly-static desktop on the 10-bit AV1 path should produce: 5–6 ms of encode plus sub-ms FEC and
pacing. It is **not** network and **not** USB.

Alternative reading that must be ruled out before tuning anything: if the owner was reading the
Sunbeam panel's latency tile rather than a Moonlight overlay, 6/16 ms are *ping-derived* RTTs, and
the panel has a known history of reporting a `fetch` round trip as "latency". The idle RTT here is
2.05 ms, not 6 or 16, so a panel reading of 6/16 ms would itself be a defect. Disambiguating is one
look at which overlay produced the number — see §7.

## 6. Where the time goes

Per-frame budget = 16.7 ms at 60 fps. Values assume the live configuration (10-bit AV1, 2360×1640,
60 Hz, qp 22, FEC 20 %).

| # | Component | Measured value | Evidence | Label |
|---|---|---|---|---|
| 1 | iPad↔host link RTT | 2.05 ms avg, 0.17 ms jitter, 0 % loss | 50×ping @0.2 s, 2 payload sizes | OBSERVED |
| 2 | cdc_ncm TX aggregation hold | ≤ 0.4 ms per burst | `tx_timer_usecs=400` | OBSERVED |
| 3 | USB transit per packet | ~1.2 µs at 10 Gb for 1500 B; not a factor | `speed=10000`, NTB 32 KB | OBSERVED/INFERRED |
| 4 | qdisc queueing allowance | up to ~5 ms under burst | `fq_codel target 5ms` | OBSERVED param, INFERRED effect |
| 5 | KWin composite → PipeWire handoff | 0–16.7 ms (avg ~8) | `[kwingrab]` stream, pts from compositor | INFERRED |
| 6 | Colour convert + hwupload (NV12→P010) | ~1 ms (inside #7) | 10-bit negotiation in log | INFERRED |
| 7 | **Encode, AV1 10-bit, 2360×1640, qp22** | **7.7 ms** (4.8 ms at 8-bit) | 600-frame VAAPI bench | OBSERVED |
| 8 | FEC (20 %) + shard/packetise | < 1 ms, +20 % packets | `fec_percentage` default | CODE |
| 9 | Pacer tail inside the frame | 0–16.7 ms, avg ~8 | `stream.cpp:1739-1901` | CODE |
| 10 | `frame_processing_latency` as logged | **not measurable without a client session** | logger enabled, 0 lines since 04:22 | OBSERVED (absence) |
| 11 | iPad decode + render | **not measurable without a client session** | needs Moonlight overlay | — |
| 12 | CPU ramp cost (powersave, 400 MHz floor) | plausible 0.5–2 ms on a burst; unmeasured | governor/EPP sysfs | INFERRED |
| 13 | Sunbeam app / krfb CPU interference | 1.1 % / 3.8 % CPU, 19+ threads; not in video path | `top -b -n1`, `/proc/*/status` | OBSERVED |
| 14 | `min_fps_factor=2` re-encode interval | 33 ms when the scene is static | `max_frametime` log/code | CODE |

Sum of the host-side, per-frame items (1+5+7+8+9) lands between ~10 ms and ~35 ms depending on
where in the frame the sample is taken — which is exactly why a single number is being read as
either "6 ms" or "16 ms" depending on the phase of the pacer and the compositor.

## 7. Instrument before tuning (cheap, no client needed on the host)

1. **Which overlay?** Moonlight's stats overlay rows are `Host processing latency`, `Network
   latency`, `Decode`, `Render`, `FEC queue`. If the 6/16 ms were on the tile in the Sunbeam panel,
   it is a ping, not a stream metric, and the fix is in the panel (`app/core/telemetry/collectors/
   latency.py`), not in Sunshine.
2. **Host-side truth during a session**, no restarts required:
   `journalctl --user -u sunshine -f | grep -E "Frame processing latency|FEC|frame"`.
   Expect `Frame processing latency (min/max/avg): Xms/Yms/Zms` every 20 s. Record min, avg, max
   for 60 s idle-desktop and 60 s moving content; that separates encode cost (min) from pacing
   (avg−min) and queueing (max).
3. **Link floor**, unchanged by any setting: the 2.05 ms ping above. Any "network latency" reading
   materially above it is queueing or Wi-Fi, not the cable.

## 8. Ranked fixes

Ranked by expected gain per unit of risk. Nothing here was applied.

| # | Fix | Side | Expected gain | How to measure before/after |
|---|---|---|---|---|
| 1 | Stop the SEGV loop (3 crashes / 7 min) | fork / binary | Reliability, not ms: a crash costs a 20–40 s reconnect | `journalctl --user -u sunshine -p warning` count per hour; `coredumpctl list sunshine` |
| 2 | Force 8-bit SDR on the stream (make sure the client does not request HDR / 10-bit) | config + client | **−2.9 ms/frame encode** (7.7→4.8), +38 % encoder head-room | bench with `format=nv12`; then `Frame processing latency` min before/after |
| 3 | Capture at 1920×1200 instead of 2360×1640 (client is 2360×1640 but the desktop is 1349×938 logical; 3.87→2.30 MP) | config (`vdisplay res` / client resolution) | −3 to −4 ms encode, less PCIe/USB traffic; costs sharpness | same logger, plus `ffmpeg` bench at the new size |
| 4 | Kill the pacer tail: send the whole frame immediately when the socket is idle, or widen `send_batch` | fork (`stream.cpp`) | up to **−8 ms avg** on last-packet latency at low bitrates; nothing at 60 Mbps+ | `Frame processing latency` avg and Moonlight `Network latency` |
| 5 | Raise `usb0` MTU to 9000 (NCM can carry 16 KB NTB) and `tx_queue_len` | config/NM (root) | ~1–2 ms of queueing + fewer URBs per frame; also cuts CPU | `ping -s 8000` RTT; `tc -s qdisc` requeues; packet rate in `ip -s link` |
| 6 | Lower `fq_codel target` (e.g. 2 ms) on `usb0`, or `pfifo_fast` for a point-to-point tether | config (root) | ~2–3 ms of worst-case queueing | `tc -s qdisc` backlog/maxpacket during a session |
| 7 | Set `min_fps_factor = 1` | config | Removes the 33 ms frame interval on static screens (perceived as a hitch, not latency) | visible smoothness + logger max |
| 8 | `governor=schedutil` (or `performance` on cores 0–3) | config (root) | < 1 ms; removes 400 MHz ramp on bursty frames | `Frame processing latency` min over 5 min |
| 9 | Re-bind the AX88179B to `ax88179_178a` (LAN uplink) | config (root) | 10–15 ms on the *LAN* path only; no effect on iPad | ping 10.0.0.1 before/after |
| 10 | Reconcile `vdisplay.conf scale=1.25` with the live 1.75 | config | Cosmetic; no latency | `kscreen-doctor -o` |

Items 2–3 are the only ones that move the *measured* 6 ms, because that number is encode. Item 4 is
the only one that can move a 16 ms tail, because that number is pacing.

## 9. Not measured, and why

- `Frame processing latency`, FEC queue, per-frame send time: need an active client. The host has
  none (0 established sockets on 47984–48009); no session since 04:22:37.
- iPad decode/render: needs the client overlay.
- `intel_gpu_top`: root-only, skipped. GPU frequency sysfs (`gt_cur_freq_mhz`) is empty under `xe`.
- KWin per-frame composition timestamps: not exposed by `kscreen-doctor`.
- 7-day Sunshine history: journal retains one boot only.

## 10. Moonlight test client VM

No client VM is documented anywhere reachable from here:

- `grep -ril moonlight /root/vault` → four notes, all about the iPad Moonlight app, pairing and
  touch; no VM id, name or address.
- `references/client-vm-testing.md` is a procedure ("drive a guest VM as a test client"), with no
  VM identity recorded.
- `docs/research/STATUS.md` and `docs/research/P1-current-state.md` list no client VM either.

Verdict: **no documented Moonlight client VM** (no id, no address). One would have to be created or
identified on the Proxmox host; not done here (read-only, no VM operations).

## Appendix — exact probes used

```sh
ping -c 50 -i 0.2 10.42.1.43 ; ping -c 50 -i 0.2 -s 1200 10.42.1.43
lsusb -t ; cat /sys/bus/usb/devices/2-1.2/{speed,power/control,power/runtime_status}
cat /sys/module/cdc_ncm/parameters/* ; cat /sys/class/net/usb0/cdc_ncm/*
ip -s link show usb0 ; tc -s qdisc show dev usb0 ; ethtool -k usb0
ethtool -i wlan0 ; iw dev wlan0 get power_save
cat /sys/devices/system/cpu/cpufreq/policy*/{scaling_governor,energy_performance_preference}
kscreen-doctor -o
journalctl --user -u sunshine --list-boots ; ... | grep -iE "latency|encoder|pipewire|SEGV"
ffmpeg -vaapi_device /dev/dri/renderD128 -f lavfi -i testsrc2=size=2360x1640:rate=60 \
  -vf format=p010le,hwupload -c:v av1_vaapi -qp 22 -frames:v 600 -f null -
```
