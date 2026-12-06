# Overnight run status

Started: 2026-12-06 ~05:05 CST. Branch: `auto/overnight-2026-12-06` (from `host-app`, the repo default; there is no `main`).
Working tree: `/root/projects/sunbeam-overnight` (fresh clone; older trees in /root/projects untouched).

## Understood
- Laptop: `jayden87@10.0.0.121` (cachyos-x8664), Core Ultra 200V (Lunar Lake), Arc 140V iGPU, NPU at /dev/accel0, 8 cores, 16 GB.
- Sunshine: CachyOS package `sunshine 2026.1127.15710-1`, binary at /usr/local/bin/sunshine (to verify which one runs).
- Sunbeam deployed at ~/.local/share/sunbeam/src, user units: sunbeam, sunshine, krfb-virtualmonitor, vd-position, sunbeam-guard.timer.

## Phases
- [x] Wave 1 (parallel): P1+P2 env/code audit; P5+5B web research; Sunshine source study (6A/6C/workarounds); P6B UI audit; P3/P4 measurement (read-only, non-disruptive)
- [x] ROADMAP.md
- [x] Build wave: top items on feature branches off this branch
- [x] MORNING-REPORT.md

## Safety
- No push, no PRs, no solo mode, no display-priv, no ufw/network changes on the laptop, no sudo password use.
- Laptop measurements are read-only and nice'd; the live Sunshine/Sunbeam units are not restarted.

## Result
Run finished; see MORNING-REPORT.md. Integration HEAD tested 1308 passed. Staged on laptop at ~/.local/share/sunbeam/staged-overnight-b3a44b5 (not activated).
