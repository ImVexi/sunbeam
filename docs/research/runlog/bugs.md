
## 2026-12-06 — B01/B17/B20/B21/B22/B23/B28/B31/B36 + vdisplay timer (auto/r2-bugs)

Commands and results (worktree /root/projects/r2-bugs, branch auto/r2-bugs):

- `git status --short` / `git log --oneline -5` — clean tree at c6210d1 before work.
- `sed -n '1,200p' docs/research/P2-bugs.md` — verified each cited site; B19/B06 already fixed, so B19 not touched.
- `grep -n "sudo -n\|pgrep\|OnUnitActiveSec\|47984\|10.42" scripts/vdisplay scripts/sunbeam-firewall` — B01, B21, B23, timer confirmed.
- `bash -n scripts/vdisplay packaging/apply-b01.sh packaging/revert-b01.sh scripts/sunbeam-firewall` — all rc=0.
- Fake-root apply: `HOME=<tmp> DESTDIR=<tmp>/root SUDO_BIN= SUNBEAM_USER=tester bash packaging/apply-b01.sh` — rc=0; sudoers exact-argv for eDP-1, apps.json `elevated: false`, shell chains preserved, backups under var/backups/sunbeam.
- Fake-root revert: `... bash packaging/revert-b01.sh` — rc=0; previous sudoers restored, helper removed (absent before).
- Rollback: `VISUDO=/bin/false ... apply-b01.sh` — rc!=0, previous sudoers restored, helper absent.
- `docker run --rm debian:bookworm ...` — image has no sudo/visudo and apt had no network in the timeout; used the script's structural fallback validator instead. No laptop/remote contacted.
- Firewall stub test: `PATH=<tmp>/bin SYSFS_NET=<tmp>/sys LOCK_FILE=<tmp>/lock bash scripts/sunbeam-firewall` — derived 10.42.0.0/24 + 10.42.1.0/24 from AP/USB, no 47990, media ports only.
- `node --test tests/*.mjs tests/web/*.mjs` — 14 pass, 0 fail.
- `QT_QPA_PLATFORM=offscreen pytest -q -o addopts=''` — 1492 passed, 2 skipped (baseline 1449 passed, 2 skipped; +43 new tests).

Commits (one per bug):

8274a53 B01: route panel writes through display-priv with exact-argv sudoers
f68c9d4 B22: one panel-state format for the app and the prep script
5a2e169 B23: identify Sunshine by argv[0], count stations only on AP interfaces
cf0afe9 guard timer: install 30 s OnUnitInactiveSec, matching packaging/systemd
65ac041 B17: normalise saved hotspot settings and refuse open by default
86510ae B20: validate and repair Sunshine's prep hooks
5907d18 B21: derive firewall subnets and stop opening Sunshine's admin UI
ba75290 B28: add a CI workflow that runs both test suites
c3e312f B31: drop old project naming in shipped scripts; record the audit fixes
37559d0 B36: scope KWIN_WAYLAND_NO_PERMISSION_CHECKS to sunshine.service

Hooks left to the service owner (files not owned here):

- B20 doctor check: `from app.core.sunshine_hooks import check_hooks, doctor_lines`; call from `app/core/doctor.py` with `sunshine.conf` text, parsed `apps.json`, and the installed vdisplay path, then print `doctor_lines(report)`.
- B22: after executing a `DisplayPlan` whose `panel_ops` turn a connector off, call `app.core.display.write_panel_state(plan.panel_ops, display.connectors())` (one line in the plan executor).
- B01: the service does not need a hook; `vdisplay` now uses the helper. `packaging/apply-b01.sh` must be run once on the laptop (see docs/research/QUESTIONS-B01.md).
