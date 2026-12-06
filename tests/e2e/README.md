# End-to-end stream test

One command proves the whole path works: a stock Moonlight client pairs with the
laptop, streams at the modes a tablet actually asks for, and the host's own event
stream is checked against what the client requested. It is meant to be run after
touching Sunshine (the fork), `scripts/vdisplay`, or Sunbeam's event reader.

```sh
cd /root/projects/r2-harness
./tests/e2e/run.sh            # everything (about five minutes)
ONLY=modes ./tests/e2e/run.sh # the three resolutions only
ONLY=failure ./tests/e2e/run.sh
ONLY=kill ./tests/e2e/run.sh  # a single failure case
```

Exit status is 0 only when every case passes. The table is printed at the end and
saved with the evidence in `tests/e2e/results/<timestamp>/`.

## What it talks to

| Where | What |
| --- | --- |
| Laptop `10.0.0.121` (CachyOS, KDE Wayland) | `sunshine.service` running the Sunbeam fork, `sunbeam.service`, KWin virtual output |
| Client `jp` = Mint VM 107, `10.0.0.235` | Moonlight 6.2.0 AppImage in the logged-in Cinnamon session (`:0`) |
| This host (LXC 106) | Drives both ends over ssh, parses events, prints the table |

Defaults live at the top of `run.sh`. Override with environment variables, e.g.
`CLIENT_SSH="ssh jp"`, `MOONLIGHT=/opt/moonlight/...`, `STREAM_SECONDS=30`,
`MODES="1920x1080@60 2360x1640@60"`.

## What a case asserts

For each mode in `MODES` (default `1920x1080@60`, `2360x1640@60`,
`2796x1290@60`):

* the KWin output list (`kscreen-doctor -o`, ANSI stripped) shows a
  `Virtual-Monitor` whose live mode is exactly the requested size — this is the
  check that catches "Sunshine streams the previous client's geometry";
* `session.launch` reports the requested width/height, `session.start` follows,
  at least one `stream.stats` has encoded frames and an `encode_ms`, and
  `session.stop` arrives when the client goes away;
* after the stop the virtual output is torn down, so the next case starts clean.

Failure cases:

* **kill mid-stream** — `SIGKILL` the client's process group 6 s in; the host must
  emit `session.stop` and remove the virtual output within 15 s.
* **restart sunshine** — `systemctl --user restart sunshine.service`, then a full
  15 s stream must work again with the right geometry.
* **restart sunbeam mid-stream** — restart `sunbeam.service` while streaming; the
  client must stay connected and `stream.stats` must keep arriving afterwards.

## How the ends are driven

* Pairing: the harness picks a PIN, starts `moonlight pair --pin`, and submits the
  same PIN on the laptop with `~/.local/share/sunbeam/e2e/sunshine-pin.sh`, which
  reads the pending pairing from Sunshine's `GET /api/pin` and answers it with its
  `pairing_id` (the fork requires one; a bare `{"pin": ...}` is rejected). Web
  credentials come from `~/.config/sunbeam/sunshine-web.json`.
* Events: `events.py` is copied to the laptop and appends the fork's
  `sunbeam_events_socket` NDJSON to `/tmp/e2e-events.ndjson`; the harness copies
  that file back into the results directory. A dropped ssh cannot lose evidence.
* Ending a stream: the client runs under `setsid` so the harness can signal the
  whole process group (the AppImage re-execs, so the launched PID is not the one
  holding the session).
* Placeholder apps (`Extend Desktop`) have no command of their own, so the fork
  closes them on the last `session.stop` and runs the prep undo commands. When a
  case needs the undo without a client (recovery from a previous hard kill), the
  harness calls `POST /api/apps/close`.
* Sunbeam state: `ensure_panel_token` mints a panel token through the
  loopback-only pairing code and stores it in
  `~/.local/share/sunbeam/e2e/panel-token` (0600). Preflight prints whether
  Sunbeam reports `stream.source=events`, i.e. whether it is reading the socket.

Nothing here touches solo mode, the display-priv connector, ufw, or NetworkManager.

## Reading a failure

* `vdisplay=1920x1080` when `2360x1640` was asked for → the prep command reused a
  leftover output or never ran; check `~/.config/sunshine/vdisplay.log` and
  whether Sunshine still thinks an app is running (`/serverinfo`).
* `events=no session.start` → the client never got a session: usually the host is
  still busy with the previous one, or pairing expired.
* A teardown timeout after a pass → `krfb-virtualmonitor.service` came back;
  `vdisplay stop` should stop the unit, not just the process.

Each results directory keeps `events-*.ndjson`, `check-*.json` (the parsed
numbers), `moonlight-*.log` (client-side decode/render rates) and
`summary.txt` (client version and hash).
