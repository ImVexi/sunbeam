# RUNLOG

Round 1 commands were not logged (owned in MORNING-REPORT). Round 2 onward: each worker logs every command it runs, with results, in `runlog/<worker>.md`; this file indexes them and logs the coordinator's own commands.

## Coordinator (round 2)
- pve `qm list`, `qm config` 100-120 (read): identified Mint = VM 107 "JP" (linuxmint-22.3 ISO), ssh alias `jp` = jaydenp@10.0.0.235, sudo -n works.
- pve `qm snapshot 107 pre-sunbeam-round2` -> ok.

## Round 2 index
- `runlog/harness.md` — fork install on the laptop, E2E loop bring-up
- `runlog/multi.md`, `runlog/multi-live.md`, `runlog/multi-live2.md`, `runlog/multi-live3.md` — multi-client build and three live attempts
- `runlog/bugs.md`, `runlog/web.md`, `runlog/protocols.md`, `runlog/ideas.md`
- Coordinator: `qm snapshot 107 pre-sunbeam-round2`; worktrees sbo-*/r2-*; merges; three deploys to the laptop (e116ed3, 4b7785e, 7ef589e); ufw rules `48084:48090/tcp`, `48098:48110/tcp+udp` from 10.0.0.0/24 and 10.42.0.0/24 commented `sunbeam slot1` (additive; remove with `sudo ufw delete` if you drop multi-client).
