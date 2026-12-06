# Sunbeam + Sunshine fork — ROADMAP

Written 2026-12-06 from P1, P2, P3, P5, P5B, P6, P6B (all in this directory). Repo `/root/projects/sunbeam-overnight`, branch `auto/overnight-2026-12-06` (from `host-app`; the repo has no `main`).

**Hard constraints**
1. Stock Moonlight compatibility. The owner's client is the stock iPad Moonlight app. P5 §8 notes that iOS has no fork ecosystem like Artemis on Android, so any feature needing a client change is out of scope for this owner.
2. 100% offline and on-device. P2 found no outbound calls in `app/` or `app/web/` today. Nothing in this roadmap may add one.

**Evidence labels used throughout**
- **OBSERVED**: read off the live laptop or reproduced (P1, P2 `[V]`, P3).
- **CODE**: read in source (Sunbeam repo, Sunshine `caed55d`, Apollo `adc5c5a`). CODE is not proof of runtime behaviour.
- **WEB**: GitHub/KDE Bugzilla counts as returned by the API on 2026-12-06 (P5). Reddit was unreachable, so there are no Reddit numbers anywhere.
- **INFERRED / UNVERIFIED**: my reasoning, or something no report checked. Marked where it appears.

**What was NOT done tonight**
- No Moonlight client test VM exists (P3 §10). So nothing that needs a connected client was run: no 6A mode-matching table, no 6C multi-stream measurements, no Moonlight regression runs, no `Frame processing latency` samples, no iPad decode/render numbers. Test plans are given in §6a, §6b and §6c instead.
- The laptop was probed read-only. No ufw, sudo, display-priv, or Sunshine/Sunbeam restart (STATUS.md safety rules).
- Not read: `/etc/sudoers.d` (permission denied), ufw rules beyond the first 40 lines, and the build recipe of `/usr/local/bin/sunshine`.

---

## 1. Current state

### 1.1 Stack (OBSERVED, P1)
| Item | Value |
|---|---|
| Sunshine actually running | `/usr/local/bin/sunshine`, 125,602,984 B, built locally, owned by no package. Same version string as the package (`2026.1127.15710`, commit `019b1ba…`). |
| Packaged Sunshine | `/usr/bin/sunshine`, 53,869,192 B, pacman `sunshine 2026.1127.15710-1`. Not used. |
| Capture | `capture = kwin`, `output_name = Virtual-Monitor`, KWin screencast over PipeWire, 2360x1640 |
| Encoder | VAAPI (Intel iHD), `hevc_vaapi` / `av1_vaapi`, VBR single-frame VBV, `qp = 22` |
| Build | libva/pipewire/wayland, no libcuda/libnvidia-encode |
| Tests | 1246 passed, 2 skipped (P2) |
| Deployed vs repo | Deployed `app/` differs from the repo in 6 files (pairing/auto-pair edits, uncommitted). It also has 2 deployed-only files. A plain redeploy of the repo would regress them. |
| Crashes | 3 SIGSEGV core dumps of sunshine in 3 days (P1). P3 found 3 of them in 7 minutes (04:15:49, 04:18:54, 04:22:33). |

### 1.2 The README claim "not a Sunshine fork" is inaccurate in practice
P1 §7: the working setup depends on a locally built binary that is not the distro package. The docs never say so.

**Refinement from P5/P6, so we don't overclaim.** The upstream source tree at `caed55d` already contains `kwingrab.cpp`. PR #5009, "KWin direct screencast capture", was merged 2026-05-05 (P5 §3, P6 §5). It is built only with `SUNSHINE_BUILD_KWIN`. So the local binary may be upstream source built with the KWin flag, with or without extra local patches. **UNVERIFIED**: nobody has diffed the local binary against a source tree, and the build recipe is not recorded. Facts that argue for local patches: the env vars `SUNSHINE_VD_OFFSET_X/Y` set in the unit, and the unknown-key warnings for `fps` / `min_fps_factor`. The `SUNSHINE_VD_OFFSET_*` variables were not found in the P6 review of the tree (INFERRED: not verified by grep).

**Consequence.** Whether the "fork" is mostly a build flag or a real patch set decides how much work §9 is. Finding the build recipe, or rebuilding from `caed55d` with the KWin flag and diffing behaviour, is step zero.

### 1.3 Laptop configuration drift (OBSERVED, P1)
- `krfb-virtualmonitor.service` is enabled with `Restart=always` and a hardcoded `--resolution 2360x1640`. TABLET-SETUP says it is "deliberately not enabled".
- `sunbeam-guard.timer` runs `vdisplay reconcile` every 5 s. That is 2,544 journal lines in 3 days.
- At probe time `eDP-1` and `Virtual-Monitor` both sat at 0,0 while `vdisplay.conf` said `mode=only`.
- KWin reports scale 1.75 while `vdisplay.conf` says 1.25 (P3).
- Two extra GUI Sunbeam instances run next to the service, so there are two copies of the service loops.
- Hotspot config is `5 GHz`, channel 1, security `open` (invalid pair; B17).
- `sunshine.conf` has `min_log_level = 0` (verbose). The log is about 2.6 MB and contains client certificates.
- Duplicate `ExecStopPost` drop-ins, and stale "ipad-bridge" names.

### 1.4 Workarounds Sunbeam uses against stock Sunshine (P1 §8, 28 items; grouped)
Each one exists because Sunshine has no events, no hooks and no cancel/trust API.

**A. Scraping `sunshine.log` (format is not a contract)**
- `sunshine_pair.py:241-256` tails the log for `Pin:` regexes.
- `sunshine_pair.py:161-178` regexes every PEM out of the whole log to find new client certificates. This depends on `min_log_level=0`.
- `sunshine_settings.py:30,142-170` does the same for PIN and paired clients.
- `sunshine.py:244-285` infers encoder, resolution and connect/disconnect from the log.
- `telemetry/collectors/stream.py:8-75` expects line formats that Sunshine does not write (B09).

**B. Polling Sunshine's HTTPS API :47990 with stored plaintext admin credentials**
- `sunshine_pair.py:31-151`: TLS verify off, `/api/pin`, `/api/clients/list`.
- `service.py:~466-520` tests the password by submitting PIN `0000` (B10).
- The pairing tick polls these every few seconds.

**C. Editing Sunshine's files and restarting it**
- `sunshine_settings.py:134-230` rewrites `sunshine.conf` by hand. It is non-atomic and has no lock.
- `sunshine_pair.py:180-237` restarts Sunshine to clear pairing sessions. It stops Sunshine, rewrites `sunshine_state.json`, then starts it, to "adopt" a certificate.
- Every setting needs a restart (P6 §6: nothing reloads, not even `/api/config`).
- `apps.json` and `global_prep_cmd` are installed by hand or by `install.sh` and never validated (B20).

**D. Prep/undo commands as the only lifecycle hook**
- `vdisplay start/stop/mode` runs from `global_prep_cmd`.
- `vdisplay:560-572` refuses a "late stop" because undo can run after the next prep started. It uses `flock` and `vd-guard-hold`.
- `ExecStopPost=vdisplay reconcile` drop-ins plus the 5 s guard timer.

**E. Inferring "is a client attached" from OS state**
- `ss -tnH` / `ss -unH` on ports 47984/47989/48010 and 47998–48010.
- `pw-dump` looking for a Sunshine video node.
- `iw dev wlan0 station dump` and `usb0/usb1` carrier.
- `pgrep -f "/sunshine( |$)"`.
- A 20 s watcher thread in `service.py:268-330`.
- Re-applying scale after every prep, because the output is recreated at scale 1.

**F. KWin capture hacks**
- Local binary with `capture = kwin`.
- `KWIN_WAYLAND_NO_PERMISSION_CHECKS=1` in a unit drop-in (inherited by everything Sunshine spawns, including Steam; B36).
- `vd-position.service` keeps the output at 0,0 for input mapping.
- `krfb-virtualmonitor` as a runtime-rewritten unit to create the output.
- `KillSignal=SIGINT` because SIGTERM crashes VAAPI teardown.

**G. No live settings.** The app has no live-update path, and the web panel has no restart guard against an active stream outside the pairing code.

A fork that emits events, supports prep timeouts, and creates outputs removes most of A, B, D and E. C and F need a config reload path and a capture/output story.

---

## 2. Findings from testing (OBSERVED only)

Source: P1 (laptop probe), P2 `[V]` items, P3 (read-only measurement). Nothing below comes from a Moonlight session; none occurred.

**Host**
1. Sunshine segfaulted 3× in 7 minutes at 04:15:49 / 04:18:54 / 04:22:33 (P3). All three dumps list `libLLVM.so.23.1` as a module without build-id; one frame is in `libxml2.so.16`; two have an unresolved PC. P1 counts 3 core dumps in 3 days. These look like the same events, but P1 and P3 disagree on the time window; see Q-14.
2. The user journal holds one boot only (first entry 03:09:56 on probe day). No 7-day history exists. P1's "3 days" counts and P3's one-boot finding are not reconciled here.
3. `journalctl --user -u sunshine | grep -ic latency` returned 0. No stream had run since 04:22:37.
4. Sunshine process: 0.2 % CPU, RSS 69 MB, 19 threads. `krfb-virtualmonitor` 3.8 % CPU. Sunbeam app 1.1 % CPU, 174 MB RSS.
5. All 8 cpufreq policies: `governor=powersave`, `EPP=performance`.
6. 10-bit colour is negotiated (`Color depth: 10-bit`, `p010le` into the encoder).

**Link**
7. iPad USB device `05ac:12ab` at speed 10000, behind a 10 Gb hub. `usb0` is 10.42.1.1/24.
8. 50-ping idle RTT, 0 % loss: 56 B min/avg/max/mdev = 1.333 / 2.049 / 2.443 / 0.168 ms. 1200 B: 1.443 / 2.045 / 2.377 / 0.209 ms.
9. `/sys/class/net/usb0/speed` reports 100 although the link is 10 Gb.
10. MTU 1500, `tx_timer_usecs=400`, qdisc `fq_codel target 5ms`, `tso/gso/checksum offload off`.
11. The home-LAN adapter (ASIX `0b95:1790`) is bound to `cdc_ncm` instead of `ax88179_178a`.

**Security/behaviour reproduced**
12. B04 reproduced: `SunshineSettings.set('output_name', 'Virtual-Monitor\nglobal_prep_cmd = [...]')` wrote an injected `global_prep_cmd` line.
13. B08 reproduced: the encoder reported is the older of two `Creating encoder` lines.
14. `sunshine --version` warns `Unrecognized configurable option [fps]` and `[min_fps_factor]`. Sunbeam's UI exposes both (B07).
15. The panel listens on `0.0.0.0:8787` plain HTTP.
16. `enp0s13f0u3c2` (the home LAN, `10.0.0.121/24`) is a `cdc_ncm` USB Ethernet adapter. This is what makes B02 reachable (CODE reading plus these OBSERVED facts; no POST was made).
17. `remote-clients.json` holds 14+ never-expiring tokens, including debug names (`touch-state`, `ipad-shots`, `touch-tog`, `diag`×2, `paircheck`).
18. `sunshine-web.json` holds the Sunshine admin password in plaintext (mode 0600).
19. `/etc/ufw/user.rules` (first 40 lines) has hand-added rules: tcp 22 from `10.0.0.117` and `192.168.2.0/24`, and 47984:47990 + 48010 / 47998:48010 from `10.0.0.0/24`. That range includes 47990, Sunshine's admin UI.

**Encode benchmark (VAAPI, 600 frames, 2360x1640@60, `-qp 22`)**: see §4.

**Not measurable tonight**: `Frame processing latency`, FEC queue, per-frame send time, iPad decode/render, `intel_gpu_top` (root only), KWin composition timestamps.

---

## 3. Bug list (condensed; detail in P2)

Evidence: `[V]` reproduced/confirmed on the laptop, `[C]` code reading only. "Branch" shows tonight's in-progress work.

| ID | File:line | Sev | Repro | Fix (one line) | Branch |
|---|---|---|---|---|---|
| B01 | `scripts/vdisplay:325-326,340-341` | HIGH | [V] call shape, [C] outcome. Sudoers unreadable. | Call `display-priv`, validate names, log failures | not started |
| B02 | `service.py:1293-1330` | HIGH | [C] + laptop facts | Trusted link needs Apple vendor 05ac or Sunbeam client subnet, never the default-route interface | `auto/feat-sec` (in progress) |
| B03 | `sunshine_pair.py:161-237`, `service.py:419-445` | HIGH | [C] | Adopt only certs tied to a trusted peer IP seen recently | `auto/feat-sec` (in progress) |
| B04 | `sunshine_settings.py:90-110,175-212` | HIGH | [V] | Reject `\n \r NUL`; regex-restrict `adapter_name` / `output_name` | `auto/feat-sec` (in progress) |
| B05 | `remote.py:167` | HIGH | [V] listener | Bind client links only | not started |
| B06 | `sunbeam-guard.timer`, `vdisplay` reconcile | HIGH (avail.) | [V] | Event trigger or ≥30 s; cache `pw-dump` | not started |
| B07 | `sunshine_settings.py:42-47` | MED | [V] | Detect supported keys or drop `fps`/`min_fps_factor` | `auto/feat-qml` / web (partial, unconfirmed) |
| B08 | `sunshine.py:243-285` | MED | [V] | Guard with `not entry.encoder`; track latest connect/disconnect | not started |
| B09 | `telemetry/collectors/stream.py:8-75` | MED | [V] absence | Real counters (needs fork stats API) | not started |
| B10 | `service.py:~474-481` | MED | [C] | Probe with `GET /api/clients/list` | not started |
| B11 | `sunshine_pair.py:180-194` | MED | [C] | Guard every caller with `client_attached()` | not started |
| B12 | `app/main.py` | MED | [V] | Single-instance lock | not started |
| B13 | `remote.py:773-776,958-961` | MED | [C] | Use `request.cookies.get` | `auto/feat-web` (possible overlap; unconfirmed) |
| B14 | `remote.py:663` vs `:756-763` | MED | [V] tokens | Server-side expiry + timer prune | not started |
| B15 | `sunshine_settings.py:210`, `sunshine_pair.py:228,59` | MED | [C] | Temp file + `os.replace`; create creds with 0600 | not started |
| B16 | `sunshine_pair.py:225-236` | MED | [C] | `try/finally: start` | not started |
| B17 | `hotspot.json` | MED | [V] | Validate band/channel; refuse `open` unless chosen | not started |
| B18 | `sunshine_pair.py:35,57-60` | MED | [V] | `origin_web_ui_allowed = pc`; keyring | not started |
| B19 | `scripts/vdisplay:133-135,168,534,576` + many | MED | [C] | Discover interfaces; stop hardcoding wlan0/usb0/2360x1640 | not started |
| B20 | laptop `apps.json` | LOW/MED | [V] | Doctor check + "repair hooks" | not started |
| B21 | `sunbeam-firewall:62,71` + laptop ufw | MED | [V] | Narrow to 47984,47989,48010/tcp and 47998:48000,48002,48010/udp | not started |
| B22 | `display.py:205,239` vs `vdisplay:318-346` | MED | [C] | One implementation of panel off | not started |
| B23 | `vdisplay:128-141,660` | MED | [C] | Ask Sunshine API/stream sockets, not `pgrep -f` / any hotspot station | not started |
| B24–B35 | various | LOW | mixed | P2 | not started |
| B36 | laptop `kwingrab.conf` | LOW | [V] | Scope permission bypass to Sunshine only | not started |
| B28 | `requirements-test.txt` | LOW | [V] | Add aiohttp/PySide6 or `pip install -e .[test]` | not started |

Additional items from P1/P3/P6B that P2 doesn't number:
- Sunshine SIGSEGV loop (P3 §1) — see §4 and §9.
- QML dead controls and web live-update gaps — see §6; tonight in `auto/feat-qml` and `auto/feat-web`.
- Deployed-vs-repo drift of 6 `app/` files — operational risk when merging.
- Speed advice `fetch('/api/state')` without an Authorization header always 401s (P6B).

---

## 4. Latency breakdown and fixes

### 4.1 The two numbers the owner saw
The owner saw **6 ms** and **16 ms**. No recording of that session exists (journal holds one boot, 0 latency lines since 04:22:37), so attribution is INFERRED.

- **16 ms ≈ one frame period (16.667 ms at 60 Hz).** The host is a 60 Hz virtual output (`Modes: 2360x1640@60.00`, `Vrr: incapable`). Sunshine's pacer spreads a frame's packets across one frame interval (CODE, `stream.cpp:1739-1901`). KWin hands over the previous composite. So 16.7 ms is a quantum of this system, not a measured work item.
- **6 ms ≈ host processing, dominated by encode.** Measured encode is 4.7–8.1 ms (table below). A 6 ms reading is consistent with encode on a mostly static desktop.
- **Must rule out first**: whether the number came from the Moonlight overlay or from the Sunbeam panel's latency tile. The panel has a history of reporting a `fetch` round trip as "latency". Idle RTT is 2.05 ms, so a panel reading of 6 or 16 would itself be a defect. P3 §7 has the one-step test.

### 4.2 Encode cost, measured on this host (OBSERVED, P3 §4)
`ffmpeg -vaapi_device /dev/dri/renderD128`, `testsrc2` 2360x1640@60, `-qp 22`, **600 frames**, `nice -n 19`.

| Codec / input | Wall | fps | ms/frame |
|---|---|---|---|
| AV1 10-bit (`p010le`) | 4.61 s | 130.1 | **7.69** |
| AV1 8-bit (`nv12`) | 2.85 s | 210.2 | **4.76** |
| HEVC 10-bit | 4.84 s | 124.1 | **8.06** |
| HEVC 8-bit | 2.80 s | 214.1 | **4.67** |
| H.264 8-bit | 2.67 s | 224.4 | **4.46** |
| H.264 10-bit | n/a | n/a | unsupported |

- 10-bit costs +2.9 ms/frame over 8-bit (AV1 and HEVC).
- Do not use a 120-frame run: it reports 15.2 ms/frame for AV1 10-bit because ~0.9 s of init is amortised over 2 s. That figure only resembles "16 ms" by coincidence.
- Synthetic content: treat these as the encoder's share, ±1–2 ms (P3's own caveat). They are not session measurements.
- 10-bit AV1 consumes about 46 % of the 16.7 ms budget before capture conversion, FEC and link.

### 4.3 Where the time goes (P3 §6, 60 fps, live config)
| # | Component | Value | Label |
|---|---|---|---|
| 1 | iPad↔host RTT | 2.05 ms avg, 0.17 ms jitter, 0 % loss | OBSERVED |
| 2 | NCM TX hold | ≤0.4 ms per burst | OBSERVED |
| 3 | USB transit per packet | not a factor (10 Gb) | OBSERVED/INFERRED |
| 4 | qdisc queue allowance | up to ~5 ms under burst (`fq_codel target 5ms`) | param OBSERVED, effect INFERRED |
| 5 | KWin composite → PipeWire handoff | 0–16.7 ms | INFERRED |
| 6 | NV12→P010 convert + upload | ~1 ms (inside #7) | INFERRED |
| 7 | **Encode, AV1 10-bit** | **7.7 ms** (4.8 ms at 8-bit) | OBSERVED |
| 8 | FEC 20 % (default) + packetise | <1 ms, +20 % packets | CODE |
| 9 | Pacer tail inside the frame | 0–16.7 ms | CODE |
| 10 | `frame_processing_latency` as logged | not measurable (no client) | — |
| 11 | iPad decode + render | not measurable | — |
| 12 | CPU ramp at 400 MHz floor | plausibly 0.5–2 ms, unmeasured | INFERRED |
| 14 | `min_fps_factor=2` static re-encode interval | 33 ms | CODE (and the key is rejected by this build, B07) |

Summing items 1+5+7+8+9 gives roughly 10–35 ms depending on phase. That is why one number reads as 6 or 16.

### 4.4 Ranked fixes (P3 §8; none applied)
| # | Fix | Side | Expected effect | Verify with |
|---|---|---|---|---|
| 1 | Stop the SEGV loop | fork/binary | reliability; a crash costs a reconnect (P3 estimates 20–40 s) | `coredumpctl list sunshine` count/hour |
| 2 | Force 8-bit SDR (client must not request 10-bit/HDR) | config + client | −2.9 ms/frame encode (7.7→4.8) | bench `format=nv12`, then `Frame processing latency` min |
| 3 | Capture at lower resolution (e.g. 1920x1200 vs 2360x1640) | config | −3 to −4 ms encode; loses sharpness | same logger + ffmpeg bench |
| 4 | Pacer tail: send the frame immediately when the socket is idle | **fork** `stream.cpp` | up to −8 ms avg tail at low bitrates; nothing at ≥60 Mbps (P3, INFERRED) | `Frame processing latency` avg + Moonlight network latency |
| 5 | `usb0` MTU 9000, larger `tx_queue_len` | root/NM | ~1–2 ms queueing, fewer URBs (INFERRED) | `ping -s 8000`, `tc -s qdisc` |
| 6 | Lower `fq_codel target` on `usb0` | root | ~2–3 ms worst-case queueing (INFERRED) | `tc -s qdisc` |
| 7 | `min_fps_factor=1` | config | removes 33 ms static interval (but key rejected, B07) | smoothness |
| 8 | governor `schedutil`/`performance` | root | <1 ms (INFERRED) | min latency over 5 min |
| 9 | Re-bind ASIX to `ax88179_178a` | root | 10–15 ms on the **LAN** path only (homelab note), no effect on iPad | ping 10.0.0.1 |
| 10 | Reconcile `vdisplay.conf scale=1.25` with live 1.75 | config | cosmetic | `kscreen-doctor -o` |

Only items 2–3 move the 6 ms (encode); only item 4 moves a 16 ms tail (pacing).

**Fork-side latency work**: item 4 and the stats API (§6c F5) are the only latency items that need the fork. Everything else is config or Sunbeam-side, and Sunbeam should expose the `Frame processing latency` log line (every 20 s at debug) as a live metric before any tuning, so changes are measurable.

---

## 5. USB link results (P3 §2, OBSERVED unless stated)

| Item | Result |
|---|---|
| Link speed | 10000 (USB 3.2 Gen 2×1) behind a 10 Gb hub |
| Function | NCM, `usb0` UP at 10.42.1.1/24; `usb1` DOWN |
| Idle RTT | 2.049 ms avg (56 B), 2.045 ms avg (1200 B); min 1.333; max 2.443; 0 % loss |
| NTB | `dwNtbInMaxSize=32764`, `dwNtbOutMaxSize=32764`, `rx_max=16384`, `tx_max=16385` |
| TX batching | `tx_timer_usecs=400` |
| MTU / qdisc | 1500; `fq_codel` target 5 ms, interval 100 ms, 36 requeues, 0 drops |
| Offloads | `gro on`; `tso off`, `gso off`, checksum off, scatter-gather off |
| Autosuspend | `power/control=on`, `autosuspend_delay_ms=2000`, `runtime_status=active` |
| IRQ | xhci IRQ 131, 49.7 M interrupts, all on CPU4 |
| `usb0/speed` | reports 100 (misleading for cdc_ncm) |

**Reading**
- 2 ms is high for a point-to-point 10 Gb link. Payload size does not move it, so it is per-packet cost in the iPad's NCM stack or host URB completion (INFERRED). It is a floor under every frame and cannot be removed from the host side.
- The link is not the bottleneck for bandwidth. The 2.05 ms floor is small next to encode (4.8–7.7 ms) and the pacer tail (0–16.7 ms).
- The 48 ms avg / 45 ms jitter figure in `WIFI-CAPABILITIES` for the LAN path is explained at least in part by the ASIX adapter bound to `cdc_ncm` (homelab note: 10–15 ms). Any "LAN beats USB" comparison made over that adapter is invalid. The TABLET-SETUP "~3 / ~2 / ~1 ms" table still has no recorded measurement context (P1 §7).
- UNVERIFIED: whether MTU 9000 works end to end with the iPad's NCM stack. Test with `ping -M do -s 8000` before changing anything.
- Not measured: throughput under a real stream, loss, and the 100 / 400+ Mbps claims in TABLET-SETUP.

---

## 5b. AI / NPU verdicts (P5B)

Platform: `intel_vpu` driver, `/dev/accel0`; Lunar Lake needs userspace NPU driver ≥ v1.5.0; the library was renamed `libze_intel_vpu.so` → `libze_intel_npu.so` in v1.16.0 (hardcoding the old soname breaks). LLM on NPU is static-shape, prompts ≤1024 tokens, ≥128-token responses (OpenVINO GenAI NPU docs). **No tokens/s figure was found for this NPU; any throughput claim is unmeasured.** The NPU does not share execution units with the VAAPI encoder, only memory bandwidth. Cloud inference is rejected outright.

| Idea | Verdict | One-line reason |
|---|---|---|
| Rules-based telemetry diagnosis | **Build** (no AI) | ~15 existing signals feed a decision table; this is a `switch`, not a model |
| RNNoise via PipeWire filter-chain | **Build** (low priority, see below) | CPU only, ~10 ms, no model shipping |
| LLM explains diagnosis findings | **Maybe**, optional | 1–3B model, ≤1024-token prompt, output is prose only; never load-bearing |
| NL config assistant | **Maybe**, config only | Do not bundle (~1–2 GB model); only after rules exist |
| VAAPI ROI / content-aware encode | **Maybe**, prototype behind a flag | Needs iHD to report `roi_max_regions`, **unverified**; kill if VMAF gain at 10 Mbps < ~2 points |
| Host-side palm rejection (pen/touch proximity heuristic) | **Maybe** | No ML; stock-client compatible; best done client-side, which needs an iOS fork |
| ML adaptive bitrate | **Rejected** | MACCA (Sunshine PR #6181, opt-in `bitrate_mode = adaptive`, no protocol change) already exists |
| Client-side upscaling | **Rejected** | `MetalFX` search in moonlight-ios returned `total_count: 0`; needs a client fork |
| Frame interpolation | **Rejected** | ≥16.7 ms added by construction; competes with the encoder on the iGPU |
| Denoise | **Rejected** | Digital source has no sensor noise; softens text |

**Caveat on RNNoise** (my addition, not in P5B): P5B calls it the cheapest real win, but its stated value is "if/when mic pass-through exists". Stock Moonlight has no mic path (P5 §4.4: PR #4078 closed unmerged), so for this owner it helps only the host's own mic. Treat as low priority unless a mic path appears.

**Demo that respects the constraints**: "explain this session's telemetry in English, locally". Input: the rule engine's JSON findings (<200 tokens). Output 3–5 sentences. Fallback to template strings if `/dev/accel0` or the soname is missing.

---

## 6. UI audit summary and redesign (P6B)

Rule audited: a control may look interactive only if it changes something. Status looks like status. Values arrive by push, not by refresh buttons. The only allowed refresh is "reload to a new version", shown only when an update exists.

### 6.1 Summary
82 controls in P6B's machine-readable table (QML + web): **60 real controls, 15 dead or broken, 3 status wearing a control's clothes, 4 preference settings** (draft values applied later). Counts are from P6B's JSON entries.

**Worst findings**
1. **No resync on websocket reconnect** (`ws.js:14-18`), and the server broadcasts a full snapshot **only after a `command`** (`remote.py:1033-1043`). A stream started from Moonlight, or a cable pulled, stays invisible on the web Overview. P6B calls this the most damaging gap.
2. Five QML "Refresh" buttons (Overview, Network, Telemetry, Pairing, Settings) duplicate the 4 s `main.qml:21-26` timer. The Pairing one is dead: `refresh()` never emits `sunSettingsChanged`, which is what the page binds to.
3. Three of four profile toggles (`large_targets`, `shaded_corners`, `floating_button`) are stored but never read (QML Input, QML Settings, web Input).
4. Web Display: both mode buttons are disabled when idle, so the page is a dead end (`display.js:18`).
5. Web uplink "Manual" does nothing (`uplinks.js:37-40`). The priority list uses HTML5 drag, which doesn't fire on iPad Safari.
6. Web speed advice `fetch('/api/state')` has no Authorization header and always 401s.
7. QML ignores error strings from `saveSunSetting` (`SunField.qml:49,57,65`); web Streaming rebuilds its form on every push, destroying the field being typed in (`streaming.js:23-37`).
8. Web "Reload app" is always visible (should be conditional); the "Live" pill is hardcoded in markup.
9. Web pairing "Expires in —" depends on a loopback-only endpoint, so it never resolves on an iPad.
10. Terminology: "PIN" vs "pairing code", "Laptop" vs "Host", "iPad" vs "Client", "Both" vs "Extended", and the manifest still says "iPad Bridge".
11. Touch targets: QML `SunField` and Settings rows are 34 px; web `.btn-compact` is 36 px; web text inputs are 40 px at 0.9rem (iOS zoom on focus). The profile promises 44 px.

**Tonight, in progress**
- `auto/feat-web`: live updates and ws reconnect+resync, version/update control, dead controls.
- `auto/feat-qml`: refresh buttons, dead toggles, status-vs-control fixes.

### 6.2 Cross-cutting redesign
1. **Push, not poll.** Coalesced 1–2 s broadcast in `RemoteRuntime` plus `loadState()` on ws open. This removes the 2 s web poll chains, QML refresh buttons, web iPad Refresh and the 4 s QML timer. Keep a 10 s safety poll only while the socket isn't OPEN (P6B). The fork's event stream (§6d) is the better long-term source than OS polling.
2. **One source per concept.** One hotspot card; draft + Apply model copied from web to QML.
3. **Status is a badge, not a chooser.** Anything the system owns (mode in force, size in force, radio channel actually used, link generation, measured throughput) is a badge with a timestamp, never a select.

### 6.3 Network
- **Read-only header (pushed)**: client link badge, host address, uplink badge with latency, one path line: `iPad → USB-C (USB 3.2, 5 Gb/s) → Host → Ethernet`. (The sample line in P6B says 5 Gb/s; P3 measured the iPad link at 10000 Mb/s.)
- **Uplink**: `Automatic | Priority` as a real two-state control. Rows reorder with up/down buttons plus long-press drag (works on iPad). Each row shows interface, internet yes/no, negotiated speed, and Internet/Streaming switches. This merges the hidden "Connections" block and the "Force connection" select (pinning becomes a lock on the top row).
- **Hotspot**: exactly three controls: mode segmented (Off / Shared / Dedicated), a Start/Stop button labelled with the state verb, and an Advanced disclosure (SSID, password, security, band, channel, width, hidden, autostart) with the web's "Unsaved: …" / Apply draft model.
- **Removed**: both QML Refresh buttons, the second QML hotspot card, the duplicate Overview interface combo, the second "prefer" setting.
- **Throughput** becomes one timestamped line with origin ("12:04, measured by iPad over Wi-Fi") and a "Measure now" action on the client that owns that link.

### 6.4 Display
- **Read-only badges**: Mode in force (No session / Client only / Extended), Size in force plus "Chosen by", Output in use, Profile.
- **Controls, in order**: (1) Mode two-state; "Idle" removed, and when no session exists the control is replaced by `Start session` in the same slot. (2) Size select: first option "Match the client", presets below, the in-force value as a badge underneath. (3) Panel to switch off: only when more than one physical output and a session exist. (4) Session card with End session.
- This is where §6a's native-resolution profile surfaces: "Match the client" resolves via the per-device profile.

### 6.5 Streaming
- **Read-only**: "Restart pending" banner with count, and a summary of what Sunshine is actually running.
- **The form becomes a transaction**: local draft, dirty dots, sticky bar "N unsaved changes — Apply / Restart Sunshine", server refusal shown under the field, field reverts to the value read back from the config.
- **Removed**: save-on-blur, the optimistic toggle flip, the QML header Restart button, the duplicate Restart on Settings, and the always-visible Reload app.
- With a fork that reloads some keys at runtime (P6 §6, effort M), "restart pending" shrinks to the keys that are structurally restart-only (`port`, `address_family`, `output_name`/capture, `encoder`/`adapter_name`, `audio.sink`, `upnp`, `dd.*`).

---

## 6a. Native-resolution virtual display

### 6a.1 What stock clients send (CODE, P6 §2 and P5 §7.2)
| Source | Field | Meaning |
|---|---|---|
| `/launch` query | `mode=WxHxFPS` (`nvhttp.cpp:496-510`) | requested **stream** size and fps |
| `/launch` query | `hdrMode`, `uniqueid`, `appid`, `rikey`/`rikeyid`, `surroundAudioInfo`, … | HDR request, client UUID, etc. |
| TLS client cert | client name (`nvhttp.cpp:535-536`) | identity of the paired device |
| RTSP ANNOUNCE | `clientViewportWd/Ht`, `maxFPS`, `clientRefreshRateX100` (`rtsp.cpp:1147-1163`) | viewport, fps, and the panel's real refresh rate (kept only if within 1 % of `maxFPS`) |
| moonlight-common-c `STREAM_CONFIGURATION` | width, height, fps, bitrate, `clientRefreshRateX100`, colorSpace, colorRange, `supportedVideoFormats` | no display id, scale or rotation |

**There is no native resolution field and no scale factor.** Verified by grep for `additionalStates` / `clientname` in both trees (zero hits). Unknown query params are ignored. Apollo adds a non-standard `scaleFactor` (P6 §7.2), which stock Moonlight never sends.

What the prep/undo environment gives a hook (`process.cpp:234-256`): `SUNSHINE_CLIENT_WIDTH`, `_HEIGHT`, `_FPS`, `_HDR`, `_NAME`, `_GCMAP`, `_HOST_AUDIO`, `_ENABLE_SOPS`, `_AUDIO_CONFIGURATION`, `_AUDIO_SURROUND_PARAMS`. Width and height are **post-cap** (`cap_stream_resolution`, `nvhttp.cpp:515`), so they equal what Sunshine will encode, not what the client asked for. **There is no uniqueid, session id, display name, codec or bitrate in the env.**

### 6a.2 Recommended mechanism (design; UNVERIFIED end to end)
**Sunshine launch hook → Sunbeam creates an exact WxH@R output before capture; per-device profile keyed by client cert / uniqueid.**

1. Sunshine runs `global_prep_cmd` (already installed) → a small hook (the existing `vdisplay` path or a Sunbeam client call) reads `SUNSHINE_CLIENT_WIDTH/HEIGHT/FPS/NAME`.
2. Sunbeam looks up the profile for that device, keyed by client **cert fingerprint** (stable, and already what `sunshine_state.json` stores). Fall back to `SUNSHINE_CLIENT_NAME`. `uniqueid` is not in the env today, so the fork must add `SUNSHINE_CLIENT_UNIQUE_ID` / `SUNSHINE_SESSION_ID` / `SUNSHINE_DISPLAY_NAME` (P6 §3.1; S-size).
3. The profile holds: native `W×H`, refresh rate (default from `clientRefreshRateX100`, which is only available at RTSP time, after the prep command; so prep alone sees only `SUNSHINE_CLIENT_FPS`), host-side scale, rotation, and the HDR policy.
4. Sunbeam creates the virtual output at exactly that mode, waits for KWin to report it, applies scale, then lets the hook return. Capture starts only after prep returns.
5. The output keeps the stable name `Virtual-Monitor`, so `output_name` and `kwingrab` don't change between sessions. A per-device output name would need the Apollo-style `output_name` swap (P6 §7.1) or a restart (P6 §6 says `output_name` is read at startup). That is a fork item, not a hook item.
6. Teardown on undo, with the existing late-stop guard (P1 §8.D) until the fork's prep timeout and ordering fixes land.

**Why the profile must exist.** A client that wants its panel's native size has to send that size in `mode=`. With stock iPad Moonlight the user picks a custom resolution in the client; the Android request for custom resolution has 21 reactions / 37 comments (moonlight-android#1109, WEB). Whether Moonlight iOS exposes the same is **UNVERIFIED**. The host-side profile makes the host independent of that: the output is created at the profile's size, and Sunshine scales or crops the capture into whatever stream size the client asked for. The scaling behaviour and its sharpness cost are **unmeasured**.

**Known constraints**
- B19: `vdisplay` hardcodes `ipad) 2360x1640`, `Virtual-Monitor`, `wlan0`, `usb0`, and the unit has `--resolution 2360x1640`.
- KDE: `krfb-virtualmonitor` is built for VNC, has no input injection (bug 507974) and has crash reports (521662, 523779) (P5 §6). A helper that creates outputs by speaking `zkde_screencast_stream_unstable_v1` directly is cleaner, but it is **L** work and has not been prototyped.
- KDE 525308 (rotated virtual output is flipped) and 521788 (virtual touchscreen not mapped) are RESOLVED in KDE Bugzilla (P5 §6); which Plasma release carries the fixes, and the laptop's Plasma version, were not recorded.
- Output recreation resets scale to 1 (existing `touch_profile` workaround), and scale drifts (KWin 1.75 vs conf 1.25). The profile must own scale and re-apply it after creation.
- Undo ordering race (P6 §3.2b): app B's prep can run before app A's undo. Fork item: prep/undo timeouts and ordering fixes in `process.cpp`.

### 6a.3 Test plan (NOT RUN: no Moonlight client VM)
Prerequisite: create a client VM or physical client able to run stock Moonlight (qt) and an iOS device. The Proxmox host was not touched tonight.

1. **Mode-matching table.** For each real client panel size available (at minimum 1920x1080 and the iPad's 2360x1640), at 60 fps and at the client's maximum refresh. Launch via stock Moonlight with the profile **off**, then **on**. Record: `SUNSHINE_CLIENT_*` env actually received (log it in the hook), output mode in `kscreen-doctor -o`, `Resolution:` line in the Sunshine log, and decoded size on the client.
2. **Cap check.** Request above the cap and confirm `SUNSHINE_CLIENT_WIDTH` is the capped value.
3. **Refresh rate.** Confirm whether `clientRefreshRateX100` is observable before prep (expected: no, RTSP is after prep).
4. **Race.** Disconnect and reconnect within 5 s, 10×; check for a late undo killing the new output.
5. **Input mapping.** Touch/pen at the four corners with output at 0,0 and non-zero offset (P5 §4.5: chronic misalignment bug).
6. **Failure path.** Make the output creation fail, and confirm the client gets a clean error and not a wrong-screen stream. This needs the strict `output_name` patch (§6c F4).
7. **Regression.** Repeat with the stock client and no profile; behaviour must equal today's.

---

## 6d. Web dashboard design

Goal: a live topology/status view served by the existing aiohttp panel, offline, with no external assets.

### 6d.1 Topology map proposal
Nodes: **Host** (center), **Clients** (iPad, other paired devices), **Links** (USB-C, Wi-Fi hotspot, Ethernet uplink), optionally **Internet**. Edges are links, labelled with type, negotiated speed and RTT.

- Edge style encodes link state: solid = up, dashed = down, dotted = degraded.
- Edge thickness is the throughput bucket.
- A moving-dot animation along an edge shows traffic. It is decoration and is capped to active links.
- Node badges: device name, battery (existing `state.apple`), current mode (Client only / Extended), and the stream codec/resolution/fps when streaming.
- Click a node for a side panel (profile, last seen, revoke, session end). Control actions reuse existing commands and confirmations.
- On a phone-width screen, collapse to a list; the map is a view, not the only UI.
- Terminology follows GLOSSARY: Host, Client, pairing code.

### 6d.2 Versioned event/API schema (proposal)
Every message is one JSON object with a common envelope:
```json
{ "v": 1, "type": "<event.type>", "seq": 1234, "ts": "2026-12-06T05:07:12.345Z", "data": { ... } }
```
- `v` is the schema major version. Clients ignore unknown fields and unknown `type`s (forward compatible). A breaking change bumps `v` and both versions are served for one release.
- `seq` is monotonic per Sunbeam process. A client that sees a gap, or reconnects, calls `GET /api/v1/snapshot` (returns `{v, seq, state}`) and resumes from `seq`. This is the resync that P6B found missing.
- Transport: the existing `/ws`. `ts` is host wall-clock, UTC.
- Auth is unchanged (bearer/cookie). **No event carries a secret**: no pairing codes beyond the existing pairing flow, no cert PEMs, no tokens, no Sunshine password.

Event types (field sketches; UNVERIFIED until implemented):

| type | When | `data` |
|---|---|---|
| `device.joined` | A client is paired, or first seen on a link | `device_id` (cert fingerprint), `name`, `kind` (ipad/other), `link_id`, `paired` (bool) |
| `device.left` | A client disconnects or its link drops | `device_id`, `reason` (`disconnect`/`link_down`/`revoked`/`timeout`) |
| `link.state` | A link changes state | `link_id`, `iface`, `kind` (usb/wifi_ap/ethernet), `state` (`up`/`down`/`degraded`), `speed_mbps` (nullable), `ip`, `reason` (nullable) |
| `link.sample` | ~1 Hz while the dashboard has a subscriber | `link_id`, `rx_bps`, `tx_bps`, `rtt_ms` (nullable), `loss_pct` (nullable), `errors` |
| `stream.stats` | ~1 Hz while a session is live | `session_id`, `device_id`, `codec`, `width`, `height`, `fps`, `bitrate_kbps`, `frame_latency_ms{min,avg,max}`, `dropped_frames` (nullable), `fec_pct` |
| `layout.changed` | Display layout / mode / size changes | `mode` (`none`/`client_only`/`extended`), `outputs[]{name, w, h, refresh, scale, x, y, role}`, `chosen_by`, `profile_id` |
| `pairing.requested` | A client starts pairing | `pairing_id`, `device_name`, `link_id`, `expires_at` |
| `pairing.approved` | PIN accepted | `pairing_id`, `device_id`, `how` (`manual`/`auto`) |
| `pairing.denied` | Refused | `pairing_id`, `reason` |
| `pairing.expired` | Timed out or cleared | `pairing_id` |
| `session.started` / `session.ended` | Stream lifecycle (the fork emits these natively) | `session_id`, `device_id`, `app` |

Sources:
- Today (stock): derived from existing polling and log parsing. This is fragile (§1.4 A and E) and gives no real `stream.stats` (B09), so `stream.stats` fields are best-effort (nullable) until the fork lands.
- Fork: the NDJSON event stream (scaffold in progress at `/root/projects/sunbeam-sunshine-fork`; P6 §4.3: 6 emit sites, ~250 LOC, S) supplies `session.*` and `pairing.*`. The stats counters (P6 §4.4, ~150 LOC, S) supply `stream.stats`. Sunbeam translates fork events to the schema above and doesn't expose the fork's raw format.
- `link.*` and `layout.changed` come from Sunbeam itself (sysfs/netlink/`ip`/`kscreen-doctor`). The 1 Hz `link.sample` rate and its CPU cost are **unmeasured**.

Backpressure: each subscriber has a bounded queue. Drop `*.sample`/`stream.stats` first, never state-change events. `link.sample` and `stream.stats` are not sent to a client that hasn't subscribed (a `subscribe` message with topic list).

### 6d.3 Rendering choice
**Recommendation: SVG for the node/edge graph (≤10 nodes), Canvas 2D only for the traffic-particle layer.**
- At ≤10 nodes and ≤~15 edges the DOM cost of SVG is small. SVG gives crisp scaling on a Retina iPad, native hit-testing for taps (no manual hit math), CSS theming (the app already has a theme system), and accessibility text for free.
- Particles are many short-lived moving dots. Putting them in SVG creates many DOM mutations per frame; Canvas draws them in one pass. Cap them (e.g. only on active edges) and pause when the tab is hidden.
- If the node count ever exceeds ~10 or edges become dense, move the whole graph to Canvas. That is a rewrite of the interaction layer, so decide before building.
- **UNMEASURED**: no frame-time or battery measurement was done on the iPad or the laptop. Before committing, test on the target iPad with 10 nodes + particles for 60 s, and compare SVG-only against SVG+Canvas. Respect `prefers-reduced-motion` (no particles).
- No chart/graph library. Offline and tiny: hand-written SVG helpers only.

### 6d.4 Preview cost and security analysis
A live screen preview in the dashboard is attractive but has real costs.

**Cost (all UNMEASURED; no tests run tonight)**
- Option 1, a still thumbnail every N seconds from a KWin screenshot of the virtual output (CPU JPEG). Cost unknown; it needs a measurement of CPU time and KWin impact.
- Option 2, reuse the PipeWire capture node. A second consumer on the same node may change negotiation or affect Sunshine; **UNVERIFIED**. Sunshine already opens its own capture per session on VAAPI (`PARALLEL_ENCODING`, P6 §1.1).
- Option 3, a second hardware encode for a low-res stream. This directly competes with the stream encode: a full-size encode is 4.5–8 ms/frame (§4.2). A small-resolution encode would cost less (not measured).
- The iPad link has headroom, but the same link carries the stream; keep the preview to a low rate.

**Security (CODE/OBSERVED context)**
- A preview exposes the full desktop contents to any holder of a panel token. Today the panel is plain HTTP on `0.0.0.0:8787` (B05), tokens last a year and 14+ exist (B14), and B02/B03 widen who can obtain one. **Do not ship a preview until B02–B05 and B14 are fixed.**
- Constraints if built: off by default, per-session opt-in on the host, only on trusted client links, authenticated, `Cache-Control: no-store`, nothing written to disk, nothing logged, a visible "preview active" indicator on the host, and automatic stop when the last viewer leaves.
- Offline: no external relay or STUN; the preview stays on the local link.
- The preview must not run through the existing speed-test or telemetry paths, and must not be part of `state` pushes.

**Verdict**: preview is a later stage (stage 4 below), gated on the security fixes and a measured cost.

### 6d.5 Staged plan
| Stage | Scope | Depends on | Notes |
|---|---|---|---|
| D0 | Resync on ws open, 1–2 s coalesced state push, `v:1` envelope, `/api/v1/snapshot` | `auto/feat-web` (in progress) | Fixes P6B's biggest gap. No topology yet. |
| D1 | `device.*`, `link.state`, `link.sample`, `layout.changed`, `pairing.*` from Sunbeam's own sources | D0 | Replaces the 2 s poll chains. |
| D2 | Topology view: SVG graph, side panel, list fallback on small screens | D1 | Measure SVG-only first. |
| D3 | Canvas particle layer (optional) | D2 | Only if D2 stays smooth on the iPad; honour reduced motion. |
| D4 | `session.*`, real `stream.stats` from the fork | fork events + stats API | Until then `stream.stats` is partial. |
| D5 | Screen preview | B02–B05, B14 fixed; measured cost | Off by default. |

---

## 6b. Multi-client plan

### 6b.1 Feasibility verdict (P6 §1)
**Feasible, effort M (250–400 LOC across `nvhttp`, `rtsp`, `stream`, `video`, plus config keys), merge risk High, Moonlight risk Medium.** The transport and encode layers already support N sessions; the blockers are policy.

What already works (CODE): the RTSP server keeps a set of live sessions (`rtsp.cpp:700`); session counting handles first/last transitions (`stream.cpp:2377`, `:2320-2330`); UDP uses one shared socket set routed per session by queue and `connect_data` (`stream.cpp:644`, `:690-705`); each session has its own `config`, `mail` and `input`; VAAPI carries `PARALLEL_ENCODING` (`video.cpp:1472`), so each session gets its own capture and encode pipeline.

**The three blockers**
1. **`nvhttp.cpp`: admission.** `/launch` rejects when any app runs (`:1416-1424`, "An app is already running on this host"). `/resume` has no such check (`:1530-1590`), which is the accidental "join" path. Display configuration also runs only when `session_count() == 0` (`:1428-1443`), so the first client decides the mode for everyone.
2. **`rtsp.cpp`: single pending handshake slot.** `session_raise()` returns if a launch is queued (`:566-568`), a connection with no pending session is closed (`:525-536`), and `launch_event` is a single slot (`:612`) cleared by `session_clear()` (`:589-599`), which asserts "we currently only support a single pending RTSP session". Two clients launching within one window race. Apollo did not fix this either (P6 §7.4).
3. **`display_device`: global display config and a single global `output_name`.** `display_device::configure_display` is a process-wide apply (`display_device.cpp:952`), and `config::video.output_name` is consumed at display creation (`video.cpp:3014`, `:3385`, `:3421`). A per-session output needs `video::config_t::output_name` (`video.h:50`) populated from the launch session (~40 LOC + 3 call sites).

Related, not a "blocker" but a trap: the audio sink is "first wins" (`audio.cpp:219-224`), so the second client silently gets the first client's sink.

**Moonlight constraint.** Stock Moonlight has no "join" UI, so a second client that sends `/launch` is told the host is busy. A `/resume` can attach today. With a stock client, a second viewer therefore works only if the host accepts `/launch` for the running app as a join (the Apollo behaviour, `nvhttp.cpp:1270-1296` in Apollo).

### 6b.2 Architectures
| | A. N sessions, one process (fork) | B. N Sunshine processes on different port bases | C. One app, N viewers (Apollo-style admission, shared display) |
|---|---|---|---|
| Idea | Remove the three blockers; per-session `output_name`; optional per-client virtual outputs | `port` shifts all ports (HTTP +0, HTTPS −5, UI +1, video +9, control +10, audio +11, RTSP +21); separate `XDG_CONFIG_HOME`/`CONFIGURATION_DIRECTORY` per unit | Treat `/launch` for the running app as join; first client sets the mode; others differ only in encode size |
| Fork needed | Yes (M) | No | Yes (admission + handshake slot, smaller than A) |
| Per-client mode | Only if each client has its own output | Each process has its own | No, only encode-size differences |
| Input | Per client identity (already) | **Duplicated**: two virtual HID sets writing to one desktop | As A |
| Audio | First wins; needs sink policy work | **Ping-pong**: each process sets the same default sink | First wins |
| Pairing state | One file | Two instances, shared appdata unless separated, race on `sunshine_state.json` | One file |
| Display/state files | One | `display_device.state` revert storms if shared | One |
| mDNS | One entry | Two entries on one host, Avahi renames the second; clients can't tell which is which | One |
| UPnP | One | Fights unless disabled in all but one | One |
| Moonlight risk | Medium (no join UI; busy message) | Low (each instance is a standard host) but the user sees two hosts | Medium (same busy-message problem; mitigated by resume) |
| Merge risk | High (`rtsp.cpp`/`nvhttp.cpp` are the most churned files; the session-slot refactor landed in the 2026-11 window) | None | Medium-High |

**Recommendation (my synthesis)**
1. **Do not choose B as the design.** P6 calls it a shipping workaround: it works as "two independent hosts" but duplicates input and fights over audio and display state. Keep it only as a no-fork stopgap if someone needs two clients before the fork is ready.
2. **Stage C first, then A.** C is the smallest change that gives a second stock-Moonlight viewer. A is needed only for different modes or outputs per client.
3. **Per-client virtual outputs (the A end state) depend on §6a.** Without Sunbeam creating outputs, there is nothing to give a second client. Whether KWin can host several virtual outputs through `krfb-virtualmonitor` or direct screencast is **UNVERIFIED**; not tested.
4. **Measure before promising 3+ clients.** VAAPI `async_depth=1`, one encode session per stream, and each `capture_async` session opens its own KWin capture (P6 §1.3 item 5). Arc 140V capacity is unmeasured.

### 6b.3 Stages and effort
| Stage | Scope | Effort | Depends on |
|---|---|---|---|
| M0 | Session list, kick and disconnect UI in Sunbeam using the fork's events and a `GET /api/sessions` handler (P5 §10 #10) | S | events + stats API |
| M1 | Prep/undo timeout and ordering fix in `process.cpp` (S) so launches can't hang | S | none |
| M2 | Multi-slot `launch_event` keyed by `connect_data`; relax `/launch` admission to a policy (`multi_session.enabled`, `max_sessions`) | M, merge risk High | M1 |
| M3 | Per-session `output_name` in `video::config_t`; audio sink policy | M | M2, §6a |
| M4 | Per-client permissions (view/launch/input), as in Apollo's `crypto::PERM` | S/M, schema-migration risk | M2 |

### 6b.4 Test plan (NOT RUN: no client VM) — "6C"
Prerequisite: two stock Moonlight clients (two VMs, or one VM plus the iPad).
1. Baseline: one client at 1080p60, record `Frame processing latency (min/max/avg)`, Sunshine CPU, `intel_gpu_top` (root).
2. Two clients with the same mode, then different modes. Record the same metrics per session.
3. A second `/launch` while the first is active, a `/resume`, and two simultaneous launches within 1 s (to hit the handshake-slot race).
4. Two clients with different channel layouts (audio sink "first wins").
5. Input: two different certs injecting at once; confirm the two virtual device sets.
6. Disconnect the first client while the second continues. Check that `revert_configuration` fires only when the last session ends (`stream.cpp:2320-2330`).
7. Capture cost: does each session open its own KWin capture (P6 §1.3)?
8. Regression: a single stock Moonlight session must be unchanged (latency log, encoder, pairing, touch).

---

## 6c. Ranked feature list

Ranking = strength of cited demand × fit for this owner (KDE/Wayland iPad second display, stock Moonlight, offline). **Demand counts are WEB (GitHub API 2026-12-06, via P5)** and under-count consumer demand (no Reddit). Links base: `https://github.com/SunshineStream/Sunshine`. Difficulty S/M/L is from P6 §8 where it gave one, otherwise my estimate (marked). Evidence types are kept separate.

### F1. Sunbeam-owned virtual output per session, sized from the client
- **What**: create a KWin virtual output at the session's exact WxH@R before capture (§6a).
- **Why**: top Linux Sunshine headless/virtual-display ask. [#2955](https://github.com/SunshineStream/Sunshine/issues/2955), 45 reactions / 26 comments, closed with no feature. [#2250](https://github.com/SunshineStream/Sunshine/issues/2250), open since 2024-03-13, 16 reactions / 56 comments. KDE [454645](https://bugs.kde.org/show_bug.cgi?id=454645) "iPad as second screen" (RESOLVED FIXED 2025-03-10). Windows got it (Apollo/Vibepollo); Linux still doesn't (Apollo [#1477](https://github.com/ClassicOldSong/Apollo/issues/1477), 22 reactions / 52 comments).
- **Side**: Sunbeam (hook + output helper); fork adds env vars and a per-session `output_name`.
- **Difficulty**: hook version **M** (Sunbeam `scripts/vdisplay`, `app/core/device_profile.py`, new profile store); direct-screencast helper **L** (P6 §8 puts a native backend at L, 500+ LOC, estimate; **not prototyped**).
- **Moonlight risk**: none for the hook version (clients see a normal host). Medium if the created output has the wrong name or mode: the first frame fails and Moonlight shows a 503 (P6 §8). Mitigation: strict `output_name` (F4) plus a Sunbeam pre-flight that verifies the output exists before returning from prep.
- **Feasibility**: high for the hook path. **Evidence**: WEB (counts above), CODE (P6), OBSERVED (the owner's existing `vdisplay`+`krfb` flow works at a fixed size).

### F2. Prep/undo command timeout (and ordering fix)
- **What**: bound `wait_for_prep_command` and the undo loop; fail launch cleanly.
- **Why**: CODE: `child.wait()` without a deadline at `process.cpp:202` and `:397`; an unlocked `proc_t` can interleave undo of the old app with prep of the new one (P6 §3.2). This is the race behind Sunbeam's `vdisplay` late-stop guard and `flock` (OBSERVED in `scripts/vdisplay:560-572`). No upstream demand count was found.
- **Side**: fork. **Difficulty**: S, ~80 LOC, `process.cpp` only, plus 2 config keys. In progress in the fork scaffold. Candidate to upstream.
- **Moonlight risk**: low/positive: a hang becomes a clean launch failure. **Feasibility**: high. **Evidence**: CODE, OBSERVED workaround.

### F3. Local event stream (NDJSON)
- **What**: `events::emit` at 6 call sites, plain-TCP NDJSON listener on a new `events_port` (default base+2, per P6).
- **Why**: product fit, **not demand**: P5 found no upstream request for outbound webhooks (48 hits for `webhook|API`, none a request). It removes workarounds A, B and E in §1.4. REST-state PRs exist ([#4771](https://github.com/SunshineStream/Sunshine/pull/4771) client enable/disable, [#5984](https://github.com/SunshineStream/Sunshine/pull/5984) cert fingerprints, [#5137](https://github.com/SunshineStream/Sunshine/pull/5137) session list).
- **Side**: fork (new `src/events.{h,cpp}`; emits in `rtsp.cpp:665`, `stream.cpp:2320/2377`, `nvhttp.cpp:583`, `process.cpp:329/371`; config key). **Difficulty**: S, ~250 LOC with ~10 lines in existing files (P6 §8).
- **Moonlight risk**: none (clients never see it). Security: bind to loopback or a Unix socket only; no cert material in events. **Feasibility**: high. **Evidence**: CODE; no WEB demand. In progress in the fork scaffold.

### F4. Strict capture-by-name
- **What**: if `output_name` is set and unmatched, fail instead of falling back to output #0.
- **Why**: CODE: all four Linux backends fall back silently (`kmsgrab.cpp:1104`, `wlgrab.cpp:393-416`, `portalgrab.cpp:1145-1156`, `kwingrab.cpp:418-424`). P6 calls this the most dangerous behaviour for a multi-target design. Upstream repeatedly had "wrong monitor" bugs ([#221](https://github.com/SunshineStream/Sunshine/issues/221), 9 reactions / 46 comments; [#3696](https://github.com/SunshineStream/Sunshine/issues/3696), 9 / 35).
- **Side**: fork. **Difficulty**: S, ~40 LOC (P6). Candidate to upstream behind a config flag.
- **Moonlight risk**: none by itself; stale names then fail with "no display" instead of showing the wrong screen. Mitigation: config flag, default off upstream. **Feasibility**: high. In progress in the fork scaffold. **Evidence**: CODE + WEB.

### F5. Stats API and counters
- **What**: per-session counters (frames captured/encoded/sent, dropped, bytes) and `GET /api/sessions`.
- **Why**: B09: Sunbeam's telemetry parser matches lines Sunshine never writes; there is no stats API and no counters (P6 §4.4). Today only periodic log lines exist (`logging.h:180-245`). Unlocks real `stream.stats` (§6d) and the diagnosis rules (F11).
- **Side**: fork. **Difficulty**: S, ~150 LOC (P6 §8). **Moonlight risk**: none. **Feasibility**: high. **Evidence**: CODE + OBSERVED (B09).

### F6. Match resolution and refresh to the client (auto mode)
- **What**: first option "Match the client" in Sunbeam Display; refresh from `clientRefreshRateX100` where available.
- **Why**: [moonlight-qt#784](https://github.com/moonlight-stream/moonlight-qt/issues/784), 71 reactions / 25 comments, open since 2022-04-28. Apollo ships it on Windows.
- **Side**: Sunbeam on top of F1. **Difficulty**: S given F1. **Moonlight risk**: none. **Feasibility**: high given F1. **Evidence**: WEB + CODE. `clientRefreshRateX100` is available only at RTSP time (after prep), so prep sees only `SUNSHINE_CLIENT_FPS` (CODE, INFERRED consequence).

### F7. Correct touch/pen mapping onto the virtual output
- **What**: guarantee input lands on the streamed output, including rotation and offsets.
- **Why**: [#3696](https://github.com/SunshineStream/Sunshine/issues/3696) 9 reactions / 35 comments, with four more separate fixes over two years ([#5049](https://github.com/SunshineStream/Sunshine/issues/5049), [#4665](https://github.com/SunshineStream/Sunshine/pull/4665), [#2893](https://github.com/SunshineStream/Sunshine/pull/2893), [#2166](https://github.com/SunshineStream/Sunshine/issues/2166)). [#3203](https://github.com/SunshineStream/Sunshine/issues/3203) portrait rotation, open, 48 comments. KDE 521788 (RESOLVED). The laptop already needs `vd-position.service` and `SUNSHINE_VD_OFFSET_X/Y` for this (OBSERVED).
- **Side**: Sunbeam + fork. **Difficulty**: M (estimate). **Moonlight risk**: none. **Feasibility**: medium: depends on KWin/libinput behaviour. **Evidence**: WEB + OBSERVED (the owner's workaround).

### F8. Per-device profiles (keyed by client cert)
- **What**: per-client native size, scale, rotation, HDR policy, prep/undo, permissions.
- **Why**: [#3865](https://github.com/SunshineStream/Sunshine/issues/3865) (second client inherits the first's 120 fps); [#2042](https://github.com/SunshineStream/Sunshine/issues/2042) name/unpair individual clients (4 reactions / 21 comments); Apollo's `named_cert_t` extras (CODE).
- **Side**: Sunbeam first (profile store keyed by cert fingerprint; no fork needed); fork-side per-client fields later. **Difficulty**: Sunbeam S/M; fork S/M with **High** merge risk (the state-file schema, 3 serialize sites; P6 §8). **Moonlight risk**: none (optional fields). **Evidence**: WEB + CODE.

### F9. Multi-client (C then A)
See §6b. **Difficulty**: M, merge risk High, Moonlight risk Medium. Demand: Vibepollo ships up to 8 per-client screens (WEB, Windows only); moonlight-qt [#1904](https://github.com/moonlight-stream/moonlight-qt/issues/1904) 28 reactions / 0 comments; upstream issue counts are modest because users moved to forks (P5's own reading). **Feasibility**: medium; capacity is unmeasured.

### F10. Session list and kick UI
- **What**: Sunbeam UI over `GET /api/sessions` and the events.
- **Why**: [PR #5137](https://github.com/SunshineStream/Sunshine/pull/5137) (open). **Side**: Sunbeam + F3/F5. **Difficulty**: S given F3/F5. **Moonlight risk**: none. **Evidence**: WEB (one open PR, no counts reported).

### F11. Deterministic telemetry diagnosis
- **What**: a rule table over ~15 signals, with an optional local LLM for phrasing (§5b).
- **Why**: P5B judges it the highest-value AI-adjacent feature (no AI needed). No demand count. **Side**: Sunbeam. **Difficulty**: M (estimate), and mostly blocked on real stats (F5). **Moonlight risk**: none. **Evidence**: P5B reasoning (INFERRED), plus OBSERVED B09.

### F12. Clipboard sync (text, opt-in)
- **What**: opt-in text clipboard, custom control message.
- **Why**: [moonlight-qt#1103](https://github.com/moonlight-stream/moonlight-qt/issues/1103), **101 reactions** / 24 comments, open since 2023-10-30, the top Moonlight request in P5. Sunshine [PR #5782](https://github.com/SunshineStream/Sunshine/pull/5782): draft, X11 only, text only, 32,755-byte cap, packet `0x55000008`.
- **Side**: fork, **and the client must send it**. **Difficulty**: M (estimate). **Moonlight risk**: stock Moonlight ignores unknown control messages, so the host side is safe, but **stock Moonlight never sends the clipboard**. For this owner, with stock iPad Moonlight, the feature **does not work** without a client fork, which the constraints exclude. Also Wayland support is unproven (the PR is X11 only). **Feasibility for this owner: low.** Park, despite the demand count.

### F13. Adaptive bitrate
- **What**: don't build our own; adopt upstream [PR #6181](https://github.com/SunshineStream/Sunshine/pull/6181) (MACCA, opt-in `bitrate_mode = adaptive`, RTT only, no protocol change) if it merges, or carry it as a patch.
- **Side**: fork (carry). **Difficulty**: S to carry. **Moonlight risk**: none by its own claim (not independently tested here). **Evidence**: WEB (open PR 2026-11-23); P5B rejects an ML version.

### F14. Pacer-tail change
- **What**: P3 fix 4. **Why**: up to −8 ms avg last-packet latency at low bitrates; none at ≥60 Mbps (INFERRED, P3). **Side**: fork, `stream.cpp`. **Difficulty**: M (estimate; `stream.cpp` is a hot file). **Moonlight risk**: Medium: pacing changes can increase client-side loss on Wi-Fi (INFERRED). Mitigation: config flag, default off, A/B with the stats API (F5). **Evidence**: CODE + INFERRED, **unmeasured**.

### F15. Crash fix for the SEGV loop
- **What**: root-cause the 3 SEGVs (§4, §9). **Side**: fork/build. **Difficulty**: unknown until a symbolised backtrace exists (the dumps list `libLLVM.so.23.1` without a build-id). Not demand-driven, but it outranks all latency work. P1 links one to VAAPI teardown ordering (the `killsignal.conf` comment). **Evidence**: OBSERVED.

### Feature ranking at a glance
| Rank | Feature | Side | Size | Moonlight risk |
|---|---|---|---|---|
| 1 | F15 SEGV root cause | fork/build | ? | none |
| 2 | F2 prep/undo timeout | fork | S | low |
| 3 | F1 virtual output per session (hook) | Sunbeam | M | none |
| 4 | F3 events | fork | S | none |
| 5 | F5 stats | fork | S | none |
| 6 | F4 strict capture name | fork | S | none |
| 7 | F8 per-device profiles (Sunbeam side) | Sunbeam | S/M | none |
| 8 | F6 match client resolution | Sunbeam | S | none |
| 9 | F7 touch mapping | both | M | none |
| 10 | F10 session list/kick | Sunbeam | S | none |
| 11 | F11 diagnosis rules | Sunbeam | M | none |
| 12 | F9 multi-client | fork | M | medium |
| 13 | F13 adaptive bitrate (carry) | fork | S | none |
| 14 | F14 pacer tail | fork | M | medium |
| 15 | F12 clipboard | fork + client | M | blocked |

Not ranked: mic pass-through ([#4078](https://github.com/SunshineStream/Sunshine/pull/4078), closed unmerged 2026-03-14; needs both ends), HDR through a virtual output (KDE [522928](https://bugs.kde.org/show_bug.cgi?id=522928) CONFIRMED: KWin virtual outputs cannot advertise HDR yet), pen pressure (absent from the iOS client), input-only mode ([#6104](https://github.com/SunshineStream/Sunshine/pull/6104), [moonlight-qt#1146](https://github.com/moonlight-stream/moonlight-qt/issues/1146) 14 reactions), webhooks (no demand evidence).

---

## 7. Groupings

**Quick wins** (S, no fork needed or tiny)
- B04, B02, B03 (in progress on `auto/feat-sec`).
- B08 encoder guard; B10 read-only credential probe; B15/B16 atomic writes and `finally`; B12 single-instance lock; B28 test deps.
- Web/QML honesty fixes (in progress on `auto/feat-web` and `auto/feat-qml`).
- Config only: force 8-bit SDR (§4.4 #2), narrow the firewall (B21), `origin_web_ui_allowed = pc` (B18), drop the unsupported `fps`/`min_fps_factor` keys (B07), 5 s guard timer → event/≥30 s (B06), remove duplicate drop-ins.
- Log the Sunshine `Frame processing latency` line into Sunbeam as a metric.
- Find the build recipe of `/usr/local/bin/sunshine` and record it.

**Big**
- F1 per-session virtual output (hook, then direct-screencast helper).
- F9 multi-client (stages M2–M4).
- Dashboard D2–D4.
- Symbolised crash analysis (F15), possibly a Sunshine/libva upstream bug.

**Fork-only** (cannot be done by Sunbeam alone)
- F2 prep timeout, F3 events, F4 strict capture, F5 stats, F9 multi-session, F14 pacer, F13 ABR carry, a config reload path (M), new prep env vars (`SUNSHINE_CLIENT_UNIQUE_ID`, `SUNSHINE_SESSION_ID`, `SUNSHINE_DISPLAY_NAME`), an audio sink policy.

**Bug fixes** (P2) — B01, B05, B06, B09, B11, B13, B14, B17, B19–B23 are not covered by tonight's branches. The scrape-based paths (§1.4 A–E) become fork-event consumers instead of bug-fixed scrapers once F3/F5 land; don't polish the log-scraping code beyond the security fixes.

**Maybe later**
- VAAPI ROI (needs an iHD `roi_max_regions` check and a VMAF measurement).
- Host-side palm rejection.
- Local LLM explanations, NL config assistant (optional component only).
- Screen preview in the dashboard (after the security fixes).
- Mic pass-through, pen pressure, HDR through virtual output (blocked by KWin/clients).
- Input-only mode, session permissions/invite-a-friend ([PR #5947](https://github.com/SunshineStream/Sunshine/pull/5947)).
- Clipboard (needs a client that sends it).
- RNNoise (only useful with a mic path).

**Don't bother, and why**
- ML adaptive bitrate: MACCA exists, delay-based control beats a learned policy here (P5B).
- Client-side upscaling: needs an iOS fork; `MetalFX` is absent from moonlight-ios.
- Frame interpolation: ≥16.7 ms by construction; fights the encoder.
- Denoise: digital source; softens text.
- Any cloud inference or analytics: violates the offline constraint.
- Webhooks justified by "demand": none found. Build only what Sunbeam itself consumes.
- Option B (N processes) as a design: see §6b.
- Polishing the log-scraping telemetry parser: replace it with the stats API.

---

## 8. Top 5 to build first

Order reflects dependencies and the fact that security items gate anything that widens exposure.

1. **Security gate: B01, B02, B03, B04, B05 (and B14/B18/B21).**
   - B02/B03/B04 are in progress on `auto/feat-sec`. Remaining and not started: B01 (vdisplay sudo path), B05 (panel bind), B14 (token expiry), B18, B21.
   - Why first: B02 + B03 + B04 chain into "any LAN host → panel token → code execution as the user" on this laptop (OBSERVED facts + CODE). Nothing that adds a preview, wider binding or a new API should ship before this.
   - Deploy rule: not to the laptop without the owner (see DECISIONS.md).
2. **Fork bring-up on `caed55d` / `v2026.1202.222431`, with its build recorded** (scaffold in `/root/projects/sunbeam-sunshine-fork`).
   - Content: PKGBUILD, the KWin flag, prep/undo timeout (F2), strict capture (F4), NDJSON events (F3), then stats (F5).
   - Also: get a symbolised backtrace for the SEGV (F15) and decide whether `/usr/local/bin/sunshine` is replaceable.
   - Depends on: none for the build; replacing the live binary needs the owner (§10).
3. **Live web state, resync and the v1 event schema** (`auto/feat-web` in progress → §6d D0/D1).
   - Depends on 1 for exposure. It consumes fork events (item 2) once they exist, but the first stage uses Sunbeam's own sources.
4. **Native-resolution virtual display via launch hook with per-device profile (§6a, F1/F6/F8).**
   - Depends on 2 (strict capture, prep timeout, env vars) for reliability; a first version can use today's `vdisplay` path.
   - Gated on a Moonlight client for the test plan (§6a.3). Without one it ships unverified.
5. **Real stream telemetry: stats API (F5), replace the scraping parser (B09), then diagnosis rules (F11) and the `Frame processing latency` metric.**
   - Depends on 2. Also what makes latency fixes (§4.4) measurable.

Dependency sketch: `1 → (anything exposed)`; `2 → 4, 5, multi-client`; `3 → D1+ (dashboard)`; `5 → diagnosis, D4`.

Not in the Top 5, on purpose: multi-client (blocked on 2 and 4, plus a client VM), the topology map (D2), and clipboard.

---

## 9. Fork strategy

### 9.1 Base
- **Fork base**: upstream is now `SunshineStream/Sunshine` (LizardByte URLs 301-redirect; P5 §0). Tag **`v2026.1202.222431`**, commit **`caed55d`** (`caed55daad2f628645477323813fa4a8e85c028e`, 2026-12-02). All P6 `file:line` references are valid for that commit only.
- Newest upstream tag seen: `v2026.1205.172947`. Don't start there; first land the patches on `caed55d`, then rebase.
- The owner's package version `2026.1127.15710` is a distro build stamp, not an upstream tag (P6 §0). Nearest upstream ancestors are between `v2026.914.233613` and `v2026.1202.222431`. The packaged and local binaries may differ from `caed55d` by a few lines in `nvhttp.cpp` / `rtsp.cpp` (the multi-session refactor window); behaviour parity is unverified.
- Step zero (§1.2): build `caed55d` with `SUNSHINE_BUILD_KWIN` and compare against `/usr/local/bin/sunshine`.

### 9.2 Patch structure: additive modules
- New files over edits: `src/events.{h,cpp}`, stats counters in a new header, `src/sunbeam/` for glue. Edits to existing files are one-liners (emit calls, config key registration, optional-field additions).
- Keep a patch series (one commit per feature, each with its own config flag and default-off where it changes behaviour). This is the reason the S-size items come first (P6 §8: events and stats are Low merge risk; per-client profiles and multi-session are High).
- Hotspot files, expect manual rebases: `rtsp.cpp`, `nvhttp.cpp`, `confighttp.cpp`, `stream.cpp`, plus the four capture backends (small hunks).
- Avoid touching the state-file schema until per-client profiles are unavoidable; if needed, store Sunbeam profiles in Sunbeam's own file keyed by cert fingerprint and keep `sunshine_state.json` untouched.
- Each patch carries a test or a documented manual check; CI = apply series on the new tag, build, run Sunshine's own tests.

### 9.3 Upstream tracking
- Branches: `upstream/master` (mirror), `sunbeam/<upstream-tag>` (rebased series), `sunbeam/stable`.
- Per upstream release tag: rebase the series, rebuild, run the §6a/§6b regression plan with stock Moonlight, then tag the fork. Tags like `vYYYY.MMDD.HHMMSS-sunbeam.N`.
- Never edit upstream-owned files wholesale; keep our diffs small so conflicts are mechanical.

### 9.4 What to upstream back
Candidates, from least to most controversial:
1. Prep/undo timeout (F2): small, stable file, behaviour-positive.
2. Strict capture-by-name behind a flag (F4).
3. Stats counters (F5), possibly with the log-line metrics.
4. Events stream (F3): needs maintainers' buy-in; P5 found no demand signal for webhooks, and upstream review bandwidth is low (P5 §5: many long-lived PRs die). Offer it, but don't depend on it.
5. Linux virtual-display hook interface: the upstream maintainer is designing a cross-platform "libvirtualdisplay" (P5 §4.1, 2026-12-04 comment). Align with that effort instead of competing; the KDE side stays Sunbeam's.
- Do not upstream: anything coupled to Sunbeam's profile store or the kwin-specific permission hacks.

### 9.5 Licensing (GPL-3.0)
**Caveat**: the research reports do not quote Sunshine's LICENSE file. The GPL-3.0 premise comes from the task brief. Confirm against the `LICENSE` in the fork at `caed55d` before publishing. I am not giving legal advice; items below are engineering practice.
- **The fork**: stays GPL-3.0. Keep all upstream copyright and license notices. Mark changes with dated notices in modified files. Provide corresponding source for every binary you distribute (including a PKGBUILD pointing at the fork's tagged source). The Corresponding Source includes the build scripts.
- **Bundled dependencies**: check licenses of vendored/submodule code that ends up in the binary (not reviewed tonight).
- **Sunbeam**: today it drives Sunshine as a separate process (systemd, HTTPS API, files, env). That is generally treated as separate programs, not a derivative work. **If** Sunbeam ships, links, or embeds fork code (a Python binding, a shared library, a vendored copy of fork sources), treat the combination as GPL-3.0 and license Sunbeam compatibly. **Sunbeam's own license is not stated in any report**; see Q-3.
- **Interface hygiene**: keep the Sunbeam↔fork contract a documented protocol (NDJSON events, HTTP API, env vars). It keeps Sunbeam usable with stock Sunshine, and it keeps the separation argument clean.
- **Apollo**: P6 read Apollo's code for ideas. Do not copy code from Apollo/Vibepollo into the fork without checking their licenses and attribution (not examined).
- **Offline**: the fork must not add telemetry or update checks; the build must work without network after dependencies are fetched.

### 9.6 Packaging
- **PKGBUILD from the fork** (CachyOS/Arch): `pkgname=sunbeam-sunshine`, source = the fork's tagged tarball, `cmake` flags including `SUNSHINE_BUILD_KWIN`, a `package()` that installs to a private prefix.
- **Side-by-side with the distro package** (rollback and A/B): own binary name (`sunbeam-sunshine`), own systemd user unit, own config dir via `CONFIGURATION_DIRECTORY`/`XDG_CONFIG_HOME` so pairing state is not shared (P6 §1.4: appdata holds `sunshine_state.json`, `display_device.state`, `portal_token`), and `Conflicts=sunshine.service` in the unit so both never bind the same ports. If both must run for testing, shift `port` (all ports move together).
- **Sunbeam must stop hardcoding the unit name** `sunshine` (B29; `sunshine.py:124`, `sunshine_pair.py:190,225-235`, `main.py:874-881`).
- **Move the `/usr/local/bin/sunshine` unpackaged build to the package.** One path, versioned and reproducible. That also removes the "no package owns it" state noted in P1.
- Carry over from the current unit: `KillSignal=SIGINT`, `kwingrab.conf` (scoped), and the VAAPI/`EGL context priority` warnings (`CAP_SYS_NICE`).
- Never replace the live binary without the owner present (see DECISIONS.md).

---

## 10. Open questions for the owner
Full list with the default I assumed is in `QUESTIONS.md`. The ones that change the plan:

1. May we replace `/usr/local/bin/sunshine` with a packaged fork build? Is the local build recipe recorded anywhere?
2. Is a Moonlight test client VM (or a spare device) available, or may I create one on Proxmox? Several phases are blocked on it.
3. What is Sunbeam's license, and will it ship or link fork code?
4. Do we deploy the security fixes (B02/B03/B04) to the laptop, and when?
5. Is the 6 ms / 16 ms reading from the Moonlight overlay or from the Sunbeam panel?
6. Is HDR / 10-bit wanted on the iPad stream, or can we force 8-bit SDR (−2.9 ms/frame)?
7. Are other clients (not the iPad) in scope for native-resolution profiles and multi-client?
8. Accept the reduced scope on clipboard and mic (blocked by the stock iOS client)?
9. Should the 5 s guard timer be replaced or slowed on the live laptop?
10. Dashboard preview: do we want it at all, given the security posture?
