# Morning report — round 2 (build 7ef589e)

## Running on the laptop right now
- Sunbeam `7ef589e` at `~/.local/share/sunbeam/src`, service active, panel on `127.0.0.1:8787` and Sunbeam links only.
- Sunshine: the **Sunbeam fork** is now `/usr/local/bin/sunshine` (the old patched build is backed up). Events are wired: `/api/state` reports `stream.source = events`.
- vdisplay `/home/jayden87/.local/bin/vdisplay` (named outputs, non-negative placement, 30 s guard timer, display-priv instead of `sh -c`).

## Proven with a real stock Moonlight client (6.2.0, pinned)
`./tests/e2e/run.sh` — all pass, run against the deployed build:
- 1920x1080@60, 2360x1640@60, 2796x1290@60: virtual output matched the requested mode every time; encode 7.9–12.8 ms avg (max 16–26 ms); 60 fps.
- kill mid-stream: `session.stop` +6 s, output removed +7 s.
- restart `sunshine.service` between runs: next stream fine.
- restart `sunbeam.service` mid-stream: client stayed connected.

Two clients at once (main host + slot-1 instance, separate virtual outputs):
- Concurrent 49 s overlap, A 1920x1080 HEVC (avg 9.87 ms, peak 25.3) + B 1536x960 H.264 (avg 5.55 ms, peak 25.5), **0 dropped frames**.
- Isolation: SIGKILL A → only its output disappeared, B kept streaming with unchanged geometry.

## Fixed tonight
- **B01** (unrestricted `sudo -n sh -c` in the Sunshine prep path): every privileged call now goes through `display-priv` with exact argv; new sudoers drop-in, `apply-b01.sh` (backup → install → validate → auto-restore) and `revert-b01.sh`. Not applied on the laptop — root, exact command in `docs/research/QUESTIONS-B01.md`.
- **B17, B20–B23, B28, B31, B36** fixed with tests that failed before.
- Multi-client defects found by live testing and fixed: commands missing from `describe_commands`, capture name mismatch (`Virtual-<name>`), negative-coordinate layouts (now translate the panel), silent `applied:true` on a no-op, slot 503 because the output did not exist before Sunshine's encoder probe (`ExecStartPre` now creates it).
- Web: pushed snapshots no longer rebuild forms (typing survives), preview badge hidden correctly.

## New capability
- **Multi-client**: `instances.add/list/remove`, per-slot config, ports, pairing copy, per-slot virtual output, layout planner (`right/left/above`), ufw command generator (generated, never applied).
- **Dashboard**: live topology map (SVG + Canvas particles proportional to real throughput), node drawer with sparklines, timeline, diagnosis panel, text table, reduced-motion.
- **Diagnosis**: rule table (thermal, Wi-Fi power save, encoder over budget, loss, link below bitrate, USB autosuspend, powersave governor) wired into `state()["diagnosis"]`.
- **Opt-in previews**: 1 fps JPEG, paired sessions only, loopback/Sunbeam link only, visible "Preview on" badge, off by default.
- **QR pairing** in the QML pairing card; `power` presets, `history`, `config.export/import`, `audio.rnnoise` generator, `autostart_usb` watcher wired.
- **Protocol research** (`docs/research/P4B-link-protocols.md`): the iPad enumerates at **10 Gb/s** (USB 3.2 Gen2×1), not 5; cdc_ncm programs NTB 16384 while the device advertises 32764 — a root-writable lever, untested; 6 GHz AP impossible (all Band-4 channels no-IR); AP+STA limited to one channel; DSCP already maps to WMM.

## Tests
1749 passed, 3 skipped (suite baseline at the start of tonight was 1449). Browser suite: 13 checks on 10 pages, 40 screenshots, `docs/screenshots/`.

## Parked, with reasons
- `left`/`above` layout does nothing while the laptop panel is off (`only` mode); the API now says so instead of claiming success. Fix needs the panel enabled, which is a display-mode decision, not a layout one.
- NCM NTB doubling needs root sysfs writes and the iPad attached; not attempted.
- B01 application on the laptop: root, awaiting you.
- Previews, RNNoise and `autostart_usb` are code- and test-complete but not exercised on live hardware.
- Three or more simultaneous clients untested; encoder headroom with 2 streams measured only at 1080p-tier modes.

## Files
`docs/research/` — RUNLOG index + `runlog/*.md` (every command), ROADMAP, P1–P6B, P4B, IDEAS-ROUND2, DECISIONS, QUESTIONS, QUESTIONS-B01, TEST-VM. `docs/MULTI-CLIENT.md`, `docs/DASHBOARD.md`, `docs/RNNOISE.md`, `tests/e2e/README.md`.
