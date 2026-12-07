# Multi-client: one Sunshine fork instance per extra device

Architecture B of ROADMAP §6b: Sunbeam runs N additional Sunshine fork processes, one per
extra device, each with its own port base, its own KWin virtual output and its own place in
the desktop layout (e.g. laptop panel in the middle, iPad on the right, a second tablet on
the left). **Nothing changes until you add an instance**: with no `instances.json` the
snapshot's `instances` is `[]`, no unit is installed, nothing is started.

> Status: unit-tested with fakes only. Not yet run against a live KWin/Sunshine
> (see "Verify live" below).

## Slots, ports, files

Slot `n` (1..max, default max 3; main instance = slot 0):

| | |
|---|---|
| unit | `sunshine-sunbeam@n.service` (template `packaging/systemd/sunshine-sunbeam@.service`, installed to `~/.config/systemd/user/` with the binary path filled in) |
| config | `~/.config/sunshine-sunbeam/n/sunshine.conf` |
| appdata | `~/.config/sunshine-sunbeam/n/appdata/sunshine/` (`CONFIGURATION_DIRECTORY`), `sunshine_state.json` via `file_state` |
| registry | `~/.config/sunshine-sunbeam/instances.json` (slots, side, last planned x,y, optional `max`) |
| name / output | `sunshine_name = <hostname>-n`, `output_name = Sunbeam-n`, `sunbeam_strict_output = true` |
| events | `sunbeam_events_socket = $XDG_RUNTIME_DIR/sunshine-sunbeam-n.sock` |
| prep/undo | `vdisplay start --name Sunbeam-n --position <side>` / `vdisplay stop --name Sunbeam-n`; the mode comes from `SUNSHINE_CLIENT_*` / device profile as for the main instance |

Capture/encoder keys (`capture`, `encoder`, `adapter_name`, codecs, rate control, ...) are
copied from the main `sunshine.conf` when the instance is added. `upnp = off` always.
Web UI credentials are **not** copied: set them on `https://localhost:<base+1>` per instance.

Port base `P = 47989 + 100*n`; allocation refuses a slot whose ports appear in `ss -tulnH`.

| Port | Offset | Proto |
|---|---|---|
| HTTPS (pairing) | P-5 | tcp |
| HTTP | P | tcp |
| Web UI | P+1 | tcp |
| video | P+9 | udp |
| control | P+10 | udp |
| audio | P+11 | udp |
| RTSP | P+21 | tcp |

mDNS (udp 5353) is shared. Moonlight on the client must be pointed at the new host (it is
advertised as `<hostname>-n`; add by IP:P if mDNS shows duplicates).

## Pairing state

Sunshine stores paired clients in `sunshine_state.json` at `root.named_devices`
(`[{name, uuid, cert}]`). `instances.add {copy_pairing: true}` copies that list from the
main instance's state into the new one, so the server side accepts those clients' certs.
The server identity (`root.uniqueid`, `credentials/`) is deliberately **not** copied: a
duplicate host UUID would make Moonlight merge two hosts. Consequence (UNVERIFIED): Moonlight
may still ask to pair with the new host once, because it pins the server cert per host.

## Commands (service API)

- `instances.list` -> `{instances, max}`
- `instances.add {slot?, position?: right|left|above, copy_pairing?, start?}`
- `instances.remove {slot, purge?}` (stops the unit, removes only `Sunbeam-n`)
- `instances.layout.set` (alias `layout.set`) `{positions: {"1": "left", "2": "right"}, apply?}`

Snapshot section `instances`: `[{slot, unit, ports, active, client, mode, output, position, xy}]`
(`client`/`mode` come from that instance's event socket).

## Layout

`app/core/layout.py` (pure): the panel stays at 0,0. `right`: after the panel and earlier
right outputs, top edge y=0. `left`: mirrored, y=0. `above`: x=0, stacking upward. Sizes are
logical (mode / scale). Applied in a single `kscreen-doctor output.Sunbeam-1.position.x,y ...`.

## vdisplay with several outputs

`vdisplay start|stop|live|status|reconcile --name N [--at X,Y]`. Each name has its own
`krfb-vm-N.service` (`krfb-virtualmonitor --name N --resolution WxH`) and a marker in
`~/.config/sunshine/vd-named/`. The unnamed paths ignore named outputs (the lookup skips
registered names; teardown/recreate only kill `krfb-virtualmonitor --resolution`). `stop
--name N` touches nothing else: no panel restore, no KDE profile, no shared state files.
`reconcile` drops registry entries whose unit is dead; it never removes a live output.

## Firewall (generated, not applied)

Only needed if ufw is active; limit the source to the client subnet. Slots 1-3, source
`10.42.0.0/24` (also `InstanceManager.ufw_commands(source=...)`):

```
ufw allow from 10.42.0.0/24 to any port 48084 proto tcp comment 'sunbeam slot 1'
ufw allow from 10.42.0.0/24 to any port 48089 proto tcp comment 'sunbeam slot 1'
ufw allow from 10.42.0.0/24 to any port 48090 proto tcp comment 'sunbeam slot 1'
ufw allow from 10.42.0.0/24 to any port 48098 proto udp comment 'sunbeam slot 1'
ufw allow from 10.42.0.0/24 to any port 48099 proto udp comment 'sunbeam slot 1'
ufw allow from 10.42.0.0/24 to any port 48100 proto udp comment 'sunbeam slot 1'
ufw allow from 10.42.0.0/24 to any port 48110 proto tcp comment 'sunbeam slot 1'
ufw allow from 10.42.0.0/24 to any port 48184 proto tcp comment 'sunbeam slot 2'
ufw allow from 10.42.0.0/24 to any port 48189 proto tcp comment 'sunbeam slot 2'
ufw allow from 10.42.0.0/24 to any port 48190 proto tcp comment 'sunbeam slot 2'
ufw allow from 10.42.0.0/24 to any port 48198 proto udp comment 'sunbeam slot 2'
ufw allow from 10.42.0.0/24 to any port 48199 proto udp comment 'sunbeam slot 2'
ufw allow from 10.42.0.0/24 to any port 48200 proto udp comment 'sunbeam slot 2'
ufw allow from 10.42.0.0/24 to any port 48210 proto tcp comment 'sunbeam slot 2'
ufw allow from 10.42.0.0/24 to any port 48284 proto tcp comment 'sunbeam slot 3'
ufw allow from 10.42.0.0/24 to any port 48289 proto tcp comment 'sunbeam slot 3'
ufw allow from 10.42.0.0/24 to any port 48290 proto tcp comment 'sunbeam slot 3'
ufw allow from 10.42.0.0/24 to any port 48298 proto udp comment 'sunbeam slot 3'
ufw allow from 10.42.0.0/24 to any port 48299 proto udp comment 'sunbeam slot 3'
ufw allow from 10.42.0.0/24 to any port 48300 proto udp comment 'sunbeam slot 3'
ufw allow from 10.42.0.0/24 to any port 48310 proto tcp comment 'sunbeam slot 3'
```

## Verify live (2026-12-06, laptop 10.0.0.121, log: `docs/research/runlog/multi-live.md`)

1. `krfb-virtualmonitor --name Sunbeam-1` yields the KWin output **`Virtual-Sunbeam-1`**, not
   `Sunbeam-1`. `vdisplay` accepts both, `sunshine.conf` (`output_name = Sunbeam-1`,
   `sunbeam_strict_output = true`) and `layout.kscreen_args` do not: kwingrab reports
   `No output named 'Sunbeam-1' and sunbeam_strict_output is enabled` (also with
   `output_name = Virtual-Sunbeam-1`), and `kscreen-doctor output.Sunbeam-1.position.x,y` is
   silently ignored (`layout.set` still returns `applied: true`). Named outputs must use the
   `Virtual-` prefix end to end, or the lookup must strip it.
2. Two krfb-virtualmonitor processes: not reached (1 blocked).
3. `sunbeam_strict_output` + `output_name = Sunbeam-n`: fails, see 1.
4. Two simultaneous streams: not reached — slot ports 48084/48089/48090/48110 and
   48098-48100 are not in ufw (only 47984:47990, 48010, 47998:48010 from 10.0.0.0/24), so a LAN
   client gets `Failed to connect to 10.0.0.121:48089`.
5. Pairing copy: `copy_pairing: true` copies both named_devices (`roth`, `mint-vm107`) into the
   slot state; whether Moonlight accepts the new host without re-pairing is still unverified
   (no connection possible).
6. `CONFIGURATION_DIRECTORY` redirects appdata: yes, slot state file is
   `~/.config/sunshine-sunbeam/1/appdata/sunshine_state.json`.

Also: `instances.*` never reached the command endpoint because `describe_commands()` is a separate
hardcoded list from `_handlers`; fixed 2026-12-06.


## Second device (UI, pairing, persistence)

Web panel and desktop app: **Display → Second device → "Separate screen for a second device"**.

* On = `instances.add {slot:1, position:"right", copy_pairing:true}`; off = `instances.remove {slot:1}`.
  `add` enables `sunshine-sunbeam@1.service` (starts with the graphical session after a reboot) and
  writes `~/.config/sunshine-sunbeam/instances.json`; Sunbeam's start-up re-adopts the slot
  (`InstanceManager.reconcile()`: unit template, config, web login, `enable --now` if not running).
* The card shows the host name to pick in Moonlight (`<hostname>-1`), address:port per link
  (USB / hotspot / home network, port 48089), the connected device, a position picker
  (`instances.layout.set`) and state: off / starting / waiting / connected / error + reason.
* Web login: `add` gives the slot a Sunshine web login Sunbeam holds (`~/.config/sunbeam/sunshine-web-slot1.json`,
  0600; same user/password as the main one when `sunshine-web.json` exists, else random). Written as
  `username/salt/password` (sha256(password+salt), digest bytes reversed, uppercase hex) into the slot's `sunshine_state.json` before start.
* Pairing: stock Moonlight generates its PIN on the client, and Sunshine never prints it, so Sunbeam
  cannot read it. Sunbeam polls the slot's web API (`:48090/api/pin`), lists the pending request
  ("roth (10.0.0.222) is asking to pair") on Display and Pairing, and the owner types the digits the
  device shows and taps **Approve** (`pairing.pin {slot:1, pin}`); no Sunshine page, no password.
  Trusted links (USB/hotspot) use the same auto-approve path as the main host when the log has a PIN.
* Layout: `plan_layout()` now reads the real outputs, keeps the first device's `Virtual-Monitor`
  next to the panel, and puts slot outputs after it; a 6 s guard in the pairing loop re-applies the
  layout when two enabled outputs overlap; `vdisplay` also moves a named output that the main
  output landed on (`named_reflow`).
