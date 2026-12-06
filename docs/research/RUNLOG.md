# RUNLOG

Round 1 commands were not logged (owned in MORNING-REPORT). Round 2 onward: each worker logs every command it runs, with results, in `runlog/<worker>.md`; this file indexes them and logs the coordinator's own commands.

## Coordinator (round 2)
- pve `qm list`, `qm config` 100-120 (read): identified Mint = VM 107 "JP" (linuxmint-22.3 ISO), ssh alias `jp` = jaydenp@10.0.0.235, sudo -n works.
- pve `qm snapshot 107 pre-sunbeam-round2` -> ok.
