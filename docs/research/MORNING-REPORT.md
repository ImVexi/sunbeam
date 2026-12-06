# Morning report: overnight run 2026-12-06

## Read this first
1. **Your laptop has a real remote-code-execution chain, and it is live right now.** B02 + B03 + B04: any host on the home LAN reaches the panel through the ASIX USB-Ethernet dongle (cdc_ncm counts as a "trusted link"), gets a token without a code, then injects `global_prep_cmd` through `sunshine.set` with a newline. All three are fixed on the branch. The fix is **staged on the laptop but not activated**, because it changes who may pair, and nobody was awake to fix a lock-out.
2. **README calls it "not a Sunshine fork", but you already run one.** `/usr/local/bin/sunshine` is a locally built, patched binary with a KWin capture backend, not the CachyOS package.
3. **Sunbeam is not verified end to end.** No Moonlight client VM exists, so nothing was tested with a stock client: no Moonlight regression run, no mode-matching table, no multi-stream load test. All results below come from unit tests, code, live logs and read-only probes.

## Branches (nothing pushed; `host-app` untouched)
- `auto/overnight-2026-12-06` in `/root/projects/sunbeam-overnight`: the integration branch. All research, plus merges of:
  - `auto/feat-sec`: B02 trusted link (only Sunbeam-owned shared links and the hotspot; fails closed), B03 cert adoption bound to the peer, B04 config value validation and a block on `*_cmd` keys.
  - `auto/feat-web`: websocket status indicator, reconnect with backoff, full resync, server-side change push (≤1 Hz), all refresh buttons removed, "Update app" shown only on a version mismatch, no-cache headers, manifest renamed to Sunbeam, dead controls fixed, 44 px touch targets.
  - `auto/feat-qml`: 4 duplicate Refresh buttons removed, Pairing card now live, dead toggles removed, active interface shown as a read-only badge, reasons shown on disabled controls.
  - `auto/w3-sec`: client for the fork's event socket (`app/core/sunshine_events.py`). When connected, session state comes from events and the state shows `stream.source: events|inferred`. Falls back to the old behaviour.
  - `auto/w3-web`: B05 panel binds loopback plus Sunbeam link subnets by default (`host: all` opts out), B07 dropped settings this Sunshine rejects, B08 newest encoder wins, B09 telemetry parses real log lines (fixture captured from your journal and scrubbed).
- **Tests:** 1308 passed, 2 skipped (baseline 1246). I ran them myself after the merges. JS passes `node --check`. No browser or Moonlight E2E.
- **Fork:** `/root/projects/sunbeam-sunshine-fork`, branch `sunbeam/main` on upstream `v2026.1202.222431`. 6 commits, all additive and off by default:
  - `sunbeam_cmd_timeout` (prep/undo commands no longer hang forever)
  - `sunbeam_strict_output` (a wrong output name is an error, not a silent capture of display 0)
  - `sunbeam_events_socket`: user-only unix socket with NDJSON events (`session.launch/start/stop` with client name/uuid, `client.paired/unpaired`, 1 Hz `stream.stats` with encode ms, frames, real bitrate)
  - Full binary builds (126 MB) and smoke-tests: starts, opens the socket, accepts a reader, exits cleanly. `stream.stats` has never run with a real session.
  - No Moonlight protocol bytes changed.
  - Docs: `docs/SUNBEAM-PATCHES.md` in the fork.

## How to try it (laptop)
```
~/.local/share/sunbeam/staged-overnight-b3a44b5/activate.sh   # backs up src → src.pre-overnight, swaps, restarts sunbeam.service
~/.local/share/sunbeam/staged-overnight-b3a44b5/rollback.sh   # exact restore + restart
```
After activating, check that the iPad still pairs/connects over USB. If it does not, run rollback and tell me what the panel said. The fork binary is **not** installed. Replacing `/usr/local/bin/sunshine` is your call (QUESTIONS.md).

## Parked, and why
- Activating on the laptop: pairing-trust change, lock-out risk while you sleep.
- B01 (Sunshine prep path runs unrestricted `sudo -n sh -c`; the sudoers rule doesn't actually cover it): needs a sudoers change, which is root work.
- B06 (5 s reconcile timer + Sunshine SIGSEGV on stop), B10–B12 and the rest of the 36 bugs: not started. Each has a file:line and a fix in `P2-bugs.md`.
- Native-resolution vdisplay (6A), multi-client (6C), mission-control dashboard (6D): designed in ROADMAP §6a/6b/6d, not built. All need the Moonlight test VM first.
- USB 10 Gbps / iperf tuning: read-only probes only; throughput tests need the iPad running iperf.

## Key findings
- Latency: the 16 ms is one 60 Hz frame of pacing/vsync on the virtual output. The ~6 ms is host capture+encode on VAAPI HEVC. Details and ranked fixes: ROADMAP §4, P3.
- AI/NPU: nothing belongs on the hot path. Rule-based telemetry diagnosis beats a local LLM for this use. RNNoise for the mic is the only cheap real win. Verdicts: P5B.
- Multi-client: stock Sunshine is single-session by design (3 blockers in nvhttp/rtsp/display_device). Recommended path is N fork instances orchestrated by Sunbeam first, then a single process. ROADMAP §6b.

## Questions waiting for you
`docs/research/QUESTIONS.md`. The top three: may I activate the staged build; may the fork replace `/usr/local/bin/sunshine` (side-by-side unit first); may I create a Moonlight client VM on Proxmox.

## Recommended next
1. Activate + verify pairing (5 min).
2. Approve the Moonlight VM so E2E and Moonlight regression become real.
3. Run the fork side by side on an alternate port and feed Sunbeam real events.

All files: `docs/research/` (ROADMAP, P1–P6B, DECISIONS, QUESTIONS, STATUS).
