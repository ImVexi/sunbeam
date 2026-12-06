# P1 — Current state (Sunbeam repo + laptop), 2026-12-06

Repo: `/root/projects/sunbeam-overnight`, branch `auto/overnight-2026-12-06`, HEAD `56183ee` ("Merge PR #8 docs-doctor"). 61 commits. Laptop probed read-only over SSH at 05:07 CST.
Test suite: **1246 passed, 2 skipped, 2 warnings in 36.83s** (see P2).

GitHub: 8 items, all PRs, no issues. #1–#5, #7, #8 closed (merged). **#6 open**: "Phase 3 (RISKY, for Vex): solo-mode recovery, display-priv, installer, firewall". It's the PR that carries the privileged-helper work. The tree already contains `display-priv`, `install.sh` and the firewall script, so either its contents landed through another route or the label is stale.

## 1. Sunshine on the laptop

| Item | Value |
|---|---|
| Version (from `sunshine.log`) | `Sunshine version: 2026.1127.15710 commit: 019b1ba661d829e334706557a3e2bdc3d2374591`, publisher LizardByte |
| Binary that runs | **`/usr/local/bin/sunshine`** (125,602,984 B, root, dated Nov 29 22:37, **no package owns it**). `sunshine.service` has `ExecStart=/usr/local/bin/sunshine`. |
| Packaged binary | `/usr/bin/sunshine` (53,869,192 B, Nov 27), owned by pacman `sunshine 2026.1127.15710-1` (cachyos). Not used. `sunshine.service.bak-pkg` is the old unit pointing at it. |
| What the local binary is | Same version/commit string as the package, but about 2.3× larger and with symbols the package build doesn't have: `[kwingrab]` (`zkde_screencast_unstable_v1`, `kde_output_order_v1`, "Found output", "no wl_output found", "failed event") and a `capture = kwin` backend. Stock Sunshine has no `kwin` capture backend. **This is a locally built, patched Sunshine, not stock.** README says "It is not a Sunshine fork" and `docs/TABLET-SETUP.md:301` describes `kwin` as "the KWin screencast backend" without saying it needs a patched build. |
| Build flags | Not printed by `--version`. `ldd` on the binary shows libva, libva-drm, libdrm, libpipewire-0.3, libwayland-{client,server,egl,cursor}, libX11. There is no libcuda or libnvidia-encode, so it's a VAAPI/Wayland/PipeWire build with no CUDA/NVENC. |
| `sunshine --version` | Prints config warnings: `Unrecognized configurable option [fps]` and `[min_fps_factor]`. This build does not know those keys. They are in `sunshine.conf` and exposed in Sunbeam's settings UI (see bug P2-B07). |
| Capture backend | `capture = kwin`, `output_name = Virtual-Monitor` (KWin screencast via PipeWire). Log: `[kwingrab] Screencasting output name Virtual-Monitor position 0x0 resolution 2360x1640`, `[pipewire] Streaming display 'Virtual-Monitor'`. |
| Encoder | `encoder = vaapi`, `adapter_name = /dev/dri/renderD128`. Log: `Trying encoder [vaapi]`, `vaapi vendor: Intel iHD driver … 26.3.5`, `Creating encoder [hevc_vaapi]` ×6 and `[av1_vaapi]` ×6 in 3 days. VBR with a single-frame VBV. Colour SDR Rec.601 (×9) and Rec.709 (×6). |
| Journal warnings (3 d) | 15× "EGL: context priority set to HIGH but CAP_SYS_NICE capability is missing"; 6× "Multiple slices were requested but this codec does not support…" (vaapi). |
| Crashes | **3 SIGSEGV core dumps** of sunshine in 3 days (`Main process exited, code=dumped, status=11/SEGV`; `Failed with result 'core-dump'`; one is mentioned in the `killsignal.conf` comment as VAAPI teardown ordering). Mitigated with `KillSignal=SIGINT`. 21 journal-level `err` lines for sunshine.service in 3 days. |
| Restarts | sunshine started 3×, sunbeam 5× in 3 days. |

### sunshine.conf (verbatim, nothing secret in it)
```
capture = kwin
encoder = vaapi
adapter_name = /dev/dri/renderD128
fps = 60
min_fps_factor = 2
qp = 22
origin_web_ui_allowed = lan
upnp = false
address_family = ipv4
locale = en
native_pen_touch = true
gamepad = auto
min_log_level = 0
output_name = Virtual-Monitor
global_prep_cmd = [{"do": "/home/jayden87/.local/bin/vdisplay start", "undo": "/home/jayden87/.local/bin/vdisplay stop"}]
```
Notes:
- `min_log_level = 0` is verbose. The log is about 2.6 MB and contains client certificates (see P2-B03).
- `origin_web_ui_allowed = lan` means Sunshine's own UI at :47990 accepts any LAN address.
- The sunshine process does not listen on `ss -ltn`'s IPv4 list I captured. `ss` only showed Sunbeam on 0.0.0.0:8787. Sunshine's ports were not in the 30-line cut, so they are unverified.

### apps.json (3 apps)
`Extend Desktop (second screen)`: prep `vdisplay start --ui && vdisplay mode extended`, undo `vdisplay stop`.
`Solo Desktop (only screen)`: prep `vdisplay start --ui && vdisplay mode only`, undo `vdisplay stop`.
`Steam Big Picture`: prep `vdisplay start`, undo `vdisplay stop`, detached `setsid steam steam://open/bigpicture`.
All use absolute `/home/jayden87/.local/bin/vdisplay`. The `elevated` flag is the string `"false"`. Backups: `apps.json.bak*` ×3.

## 2. systemd user units on the laptop

- `sunshine.service`: `After=graphical-session.target`, `StartLimitIntervalSec=0`, `Restart=on-failure`, `RestartSec=5`, `Nice=-5`, `ExecStartPre=/bin/sleep 3`. It sets `SUNSHINE_VD_OFFSET_X/Y=0` and `GIO_LAUNCHED_DESKTOP_FILE*` (copied from a desktop launch).
  - Drop-ins: `env.conf` (WAYLAND_DISPLAY=wayland-1, XDG_RUNTIME_DIR=/run/user/1000), `killsignal.conf` (`KillSignal=SIGINT`, `TimeoutStopSec=15`), `kwingrab.conf` (**`KWIN_WAYLAND_NO_PERMISSION_CHECKS=1`**), `virtual-monitor.conf` (After/Wants `krfb-virtualmonitor.service`), `ipad-bridge-recover.conf` and `sunbeam-recover.conf` (both `ExecStopPost=-%h/.local/bin/vdisplay reconcile`; duplicate, and the first uses the old name "ipad-bridge").
- `sunbeam.service`: `ExecStart=…/venv/bin/python -m app.main`, `Restart=on-failure`, `RestartSec=10`. A runtime drop-in `50-CPUWeight.conf` (`CPUWeight=10000`) is set by `systemctl set-property` and lives under `/run`. Also running are two `app-sunbeam@….service` transient units, i.e. the desktop entry launched two more Sunbeam GUI instances.
- `sunbeam-guard.service` (oneshot, `vdisplay reconcile`) fired by `sunbeam-guard.timer` with `OnBootSec=20s`, **`OnUnitActiveSec=5s`**, `AccuracySec=1s`. That is a bash reconcile run every 5 s forever, about 17k runs/day. Journal: sunbeam-guard 2,544 lines in 3 days.
- `krfb-virtualmonitor.service`: `ExecStart=/usr/bin/krfb-virtualmonitor --resolution 2360x1640`, `Restart=always`. **The unit is enabled and running**, although the docs say "deliberately **not enabled**" (TABLET-SETUP). The resolution is hardcoded to the iPad.
- `vd-position.service`: runs `~/.local/bin/vd-position.sh` (not in the repo) with `Restart=always`. It is a non-repo helper that keeps the virtual output at 0,0.
- Other, unrelated units: classnotes-*, nollama*, streamdash, wifi-agent, hermes-reverse-ssh, faceauthd, etc.
- Timers: `sunbeam-guard.timer`, `classnotes-upload.timer`, `arch-update.timer`.

## 3. Sunbeam deployment

- `~/.local/share/sunbeam/src` is a copy (no `.git`, no VERSION). `pyproject.toml` says 0.2.0. A venv is at `…/venv`. The launcher is `~/.local/bin/sunbeam` (shell wrapper). `~/.local/bin/vdisplay` (md5 `57145171…`, 42,619 B) **is identical to the repo's `scripts/vdisplay`**.
- Dated Dec 3 05:16 (PR-merge era), with app/ edited Dec 6 04:47 and backups `src.bak-preaudit-*`, `backup-pairpoll-*`, `backup-autopair-*`, `backup-pairing2-*.tar`.
- **Deployed `app/` vs repo `app/` (md5): 105 deployed files vs 103 repo files.** Differ:
  - `app/core/service.py`, `app/core/sunshine_pair.py`, `app/main.py`, `app/qml/pages/PairingPage.qml`
  - `app/web/index.html`, `app/web/js/core.js`, `app/web/js/events.js`, `app/web/js/pages/ipad.js`, `app/web/js/pages/pairing.js`, `app/web/styles.css`
  - Deployed-only: `app/web/icons/icon-1024.png`, `app/web/probe.html`.
  - All other 93 files are identical. So the running system has local, uncommitted pairing/auto-pair edits (the `backup-pairpoll`/`autopair`/`pairing2` trail, 2026-12-05/06) that are not in this repo. Whoever merges must diff those six app files before deploying the repo over them (a plain redeploy would regress them).
- Panel: listening `0.0.0.0:8787` (pid of `python -m app.main`). A second loopback listener, 127.0.0.1:8770 (pid 669, python), is not Sunbeam's.
- `~/.config/sunbeam/`: `audit.log` 71 KB (counts: telemetry.target 84, speed.report 73, network.hotspot_config 68, vdisplay.removed 19, touch.reconcile_missing 19, hotspot.shared_enable 15, hotspot_stop 13, stream.start 12, remote.revoke 11); `automation.json` (4 rules; only `wired-return` enabled); `hotspot.json` (**band "5 GHz", channel 1, security "open"**, txPower 20); `hotspot-auto.json` (ch 36, 80 MHz); `network.json` (mode off, ssid "iPad Bridge", wpa2, mode 0600); `profiles.json` `{}`; `remote.json` `{enabled, host 0.0.0.0, port 8787}`; `remote-clients.json` (14+ paired tokens including debugging names `touch-state`, `ipad-shots`, `touch-tog`, `diag`×2, `paircheck`; the first is an auto-paired "Device on USB (enp0s20f0u3c5i2)"); `settings.json` (`auto_pair: true`, uplinks enabled, client_subnets 10.42.0.0/24, 10.42.1.0/24, `uplink_apply_enabled false`); `sunshine-web.json` (0600, plaintext Sunshine web credentials: `admin` + password, redacted); `theme.conf`. No `display.conf` (target defaults).
- `~/.config/sunshine/`: `vdisplay.conf` (2360x1640, scale 1.25, mode only, manual 0), `vd-layout.state`, `vdisplay.log` 18 KB, `vd-guard-hold`, `kde-profile.lock`, `portal_token.kde`, state backups `sunshine_state.json.pre-unpair-*`.
- `vdisplay status` (read-only): `configured: 2360x1640 scale=1.25 mode=only manual=0`; kscreen: Virtual-Monitor 2360x1640 scale 1.75 at 0,0, and eDP-1 1920x1200 **enabled** at scale 1.25, also at 0,0 (geometry 0,0 1536x960). Both outputs share 0,0, i.e. a mirror, at probe time. `krfb age` 403 s orphan messages appear in `vdisplay.log` at 04:18 and 04:22.
- **Sudoers rule**: `/etc/sudoers.d` is not readable without sudo (Permission denied), so its content is **unverified**. `/usr/local/lib/sunbeam/display-priv` was not listed by my `ls` of `/usr/local/*`; I did not check `/usr/local/lib/sunbeam` directly. Repo-side: `install.sh:380-466` generates exact `display-priv connector <name> on|off` / `backlight 0|4` lines per connector. **But `scripts/vdisplay` never calls display-priv**; it uses `sudo -n sh -c "printf 'off\n' > …/status"` (lines 325-326, 340-341), which an exact-command rule can't authorise (P2-B01).
- Firewall: `/usr/local/sbin/sunbeam-firewall` is installed (Dec 3). `/etc/ufw/user.rules` (readable) has: KDE Connect 1714:1764; **tcp/22 from 10.0.0.117 and 192.168.2.0/24**; tcp 47984:47990 and 48010 and udp 47998:48010 from 10.0.0.0/24; wlan0 tcp/udp 53, udp 67, tcp/udp 3000 (3000 is unexplained). My capture was cut at 40 lines (`head -40`), so rules after that, including any 8787 rules from `sunbeam-firewall` for 10.42.0.0/24, 10.42.1.0/24 and fe80::/10, are unseen. ufw's enabled state wasn't readable. The shipped script (`scripts/sunbeam-firewall:56-71`) opens 8787 and 47984:48010 to the 10.42.x nets and link-local only, not the home LAN; the laptop's 47984:47990 rules for 10.0.0.0/24 and ssh from 10.0.0.117 are hand-added and not from the shipped script, which takes `SSH_ALLOW` from `/etc/sunbeam/firewall.conf`. The 47984:48010 range includes 47990, Sunshine's admin UI.

## 4. Network, USB, links
- `nmcli` connections (names/types): `ipad-usb` (ethernet, dev usb0, autoconnect no), `ipad-bridge-hotspot` (wifi, dev wlan0, yes), `Wired DHCP` (ethernet, enp0s13f0u3c2), `lo`, `docker0` (bridge), `JJCGuest` (wifi), `Stream Hotspot` (wifi, no), `sunbeam-hotspot` (wifi, yes), `usb0` (ethernet, yes, inactive), `Vextroboomin` (wifi), `VextroIOT security` (wifi). Devices: usb0/wlan0/enp0s13f0u3c2 connected, usb1 unmanaged, p2p-dev-wlan0.
- IPs: wlan0 `10.42.0.1/24` (hotspot), usb0 `10.42.1.1/24` (iPad tether), **enp0s13f0u3c2 `10.0.0.121/24`** (the home LAN, default route via 10.0.0.2), docker0 down.
- `lsusb -t`: Bus 002 hub → port 002 Apple (Class Imaging + usbfs + cdc_ncm ×2: iPad) and **port 003 Dev 005 cdc_ncm 5000M** (the ASIX 0b95 USB Ethernet adapter that carries the LAN). Bus 003: HID, UVC webcam, btusb.
- `ip -s link`: wlan0 RX 5.28 GB / TX 4.72 GB, 521 RX / 491 TX drops; enp0s13f0u3c2 RX 62.9 GB, 375,990 RX drops, TX 6 drops; usb0 RX 23 MB / TX 17 MB, no errors; usb1 down (second NCM function of the iPad).
- `wlan0` driver `mt7925e` (one radio serves the hotspot AP and `wlan0` uplink; `ip` shows `wlan0` as the hotspot with the uplink on Ethernet).

## 5. What works (evidenced)
- Pipeline in the logs: KWin screencast → PipeWire → VAAPI (Intel iHD) HEVC/AV1 at 2360x1640, SDR; 24 resolution/stream setups in 3 days.
- Test suite green (1246). Sunbeam service up with 0 error-level journal lines; panel serving 254 × 200 and 2 × 101 (websocket) in 3 days, no 4xx/5xx counted.
- `vdisplay` guard has real recovery: log shows reconcile tearing down orphans (Dec 4 00:25, Dec 5 23:26) and `kde_profile_off` restores.
- Auto-pairing adopted a client (audit `pairing.adopt ok`, 5e3069…) and expired stale sessions.
- Telemetry/speed test/hotspot config code paths are exercised in the audit log.

## 6. What's janky (counts, last 3 days)
- sunshine SIGSEGV core dumps ×3 (VAAPI teardown). The `killsignal.conf` workaround exists but the dumps still occurred in this window.
- sunbeam-guard: bash/`ss`/`pw-dump`/`iw` poll every 5 s; 2,544 journal lines.
- `vdisplay` "orphaned" notices at 04:18/04:22 while a client had just disconnected, and a Dec 5 23:19 double `teardown (stop)` (two stop calls the same second).
- Duplicate `ExecStopPost` drop-ins; stale `ipad-bridge` naming in the laptop config (`ipad-bridge-hotspot`, `ipad-bridge-recover.conf`, `ssid "iPad Bridge"`, manifest `"name": "iPad Bridge"`).
- Mirror state: eDP-1 and Virtual-Monitor both at 0,0 at probe time, while `vdisplay.conf mode=only`.
- Two extra GUI instances (`app-sunbeam@…`) running next to the service-run `app.main` (two Sunbeam processes → two service loops: duplicate watchers).
- `qt locale C` warnings and one `krfb` portal-registration error (`Could not register app ID: App info not found for 'org.kde.krfb-virtualmo…'`), 2× `GL_FRAMEBUFFER_INCOMPLETE_ATTACHMENT`.
- Dropped packets on the LAN NIC (375,990 RX drops) are unrelated to Sunbeam but worth knowing.

## 7. Docs claims verified / unverified
| Claim | Status |
|---|---|
| "Not a Sunshine fork", "Sunshine, installed separately" (README:8,17) | **False in practice**: the running Sunshine is a locally-built patched binary with a `kwin` capture backend. The docs never say so; stock Sunshine from pacman/releases can't do `capture = kwin`. |
| `krfb-virtualmonitor` unit deliberately not enabled (TABLET-SETUP:~295) | **False on the laptop**: enabled and `Restart=always`; created by a hand-written unit at 2360x1640 independent of `vdisplay`. (`vdisplay` rewrites the unit at runtime from the script, so it may be a deploy artefact.) |
| "Solo: internal connector switched off at DRM level via display-priv; sudoers is exact-command" (CHANGELOG, ARCHITECTURE:141) | **Partly false**: only the app path (`display.py`→`connectors.argv_*`) uses display-priv; the Sunshine prep path (`scripts/vdisplay`) uses `sudo -n sh -c`. Sudoers file unreadable, so unverified. |
| "Both directions verified on this laptop" (TABLET-SETUP:365) | Plausible, not re-verified (read-only run). At probe time eDP-1 was enabled while mode=only. |
| Tested on one CachyOS laptop, Intel GPU, one iPad (README) | Matches host facts (Intel iHD, CachyOS). |
| Latency "~3 ms Wi-Fi / ~2 ms USB-C / ~1 ms Ethernet", "~100 Mbps", "~400+ Mbps" (TABLET-SETUP:246-250) | Unverified; only the 39 Mbps/3.17 ms figure in WIFI-CAPABILITIES has a measurement context. The 48 ms-on-LAN result is contradictory to "~3 ms". |
| "All routes except pairing require Bearer/cookie" (CONFIGURATION:310) | True for the code (all handlers call `_check_auth`, except `/api/pair`, `/api/pair/auto`, `/api/pair/code` GET loopback, and static files). |
| "HTTP only, no TLS" | True. |
| "Guided Access … UNVERIFIED" | Honest. |
| Install docs say ufw rules are opened for streaming ports | Script opens 8787 only for 10.42.0.0/24, 10.42.1.0/24 and fe80::/10 (hardcoded nets). Laptop rules for 10.0.0.0/24 are hand-added; whether 8787 is reachable from the LAN depends on ufw rules not captured. |

## 8. CRUCIAL: workarounds Sunbeam uses because it only talks to stock Sunshine from outside

None of these exist if Sunshine exposed events/hooks. Each is a place the repo scrapes, polls, or edits-and-restarts.

**A. Scraping `sunshine.log` (private, format not a contract)**
1. `app/core/sunshine_pair.py:241-256` `new_pins()` tails `~/.config/sunshine/sunshine.log` by byte offset with `PIN_RE = r"Pin:\s*(\d{4,9})"` (`:26`) to learn the PIN a client is showing. Resets on truncation only (`:247`).
2. `sunshine_pair.py:161-178` `new_certificates()` reads the entire log, regexes every PEM (`PEM_RE`, `:27`), fingerprints, and compares with `sunshine_state.json` to find "untrusted client certs seen". **Depends on `min_log_level=0` (verbose) dumping certificates.**
3. `app/core/sunshine_settings.py:30,142-170`: `_PIN_RE` plus `pairing_pin()` (last 400 log lines) and `paired_clients()` (regexes for "client … paired|added|connected", `:~164`).
4. `app/core/sunshine.py:244-285` `parse_log()` reads the whole log to infer encoder (`ENCODER_RE` `:33`), resolution (any `\d{3,4}x\d{3,4}`) and "client connected/disconnected".
5. `app/core/telemetry/collectors/stream.py:8-75` `parse_sunshine_log_line()` expects `[ENCODER] … encoder X`, `Resolution: WxH@fps`, `Bitrate:`, `Capture time:`, `Encode time:`, `Dropped frames:`, `FPS:`. None of those match the real log lines seen on the laptop (P2-B09).
6. `app/core/doctor.py` reads the log/config for the doctor report (not itemised here).

**B. Polling Sunshine's HTTPS API (:47990) with stored admin credentials**
7. `sunshine_pair.py:31-43` self-signed context with verification off (`check_hostname=False`, `CERT_NONE`) to `https://127.0.0.1:47990`; credentials in `~/.config/sunbeam/sunshine-web.json` (`:35-60`, plaintext).
8. `:64-80` `pairings()` GET `/api/pin`; `:82-128` `submit()` POST `/api/pin` (`pin`, `name`, `pairing_id`), with a retry that restarts Sunshine on "already exists"; `:140-151` `clients()` GET `/api/clients/list`.
9. `app/core/service.py:~466-520` `_pairing_credentials` probes with a fake `submit("0000")` just to test the password.
10. The pairing tick (`service.py:379-445`, `_pair_tick`, `_expire_stale_session`, `_adopt_trusted_clients`) polls all of the above every few seconds.

**C. Editing Sunshine's files and restarting it**
11. `sunshine_settings.py:134-230` `set()`/`reset()` rewrites `~/.config/sunshine/sunshine.conf` by hand (line-oriented, no locking, no atomic rename), with `RESTART_REQUIRED = {"sunshine.set","sunshine.reset"}` (`service.py:51`) and `app/main.py:874-881` `restart_sunshine()` → `systemctl --user restart sunshine`.
12. `sunshine_pair.py:180-194` `clear_sessions()` **restarts Sunshine** to clear in-memory pairing sessions. `:196-237` `adopt()` rewrites `~/.config/sunshine/sunshine_state.json` (the paired-device list) while Sunshine is stopped (stop → write → reset-failed → start). Both exist because Sunshine's API has no "cancel session"/"trust cert" call.
13. `app/core/sunshine.py:113-130` start/stop/restart/is-active via `systemctl --user … sunshine` (hardcoded unit name `sunshine`).
14. Apps (`apps.json`) and `global_prep_cmd` are installed by `packaging/install.sh` and by hand on the laptop; Sunbeam relies on it, and no code validates it (P2-B20).

**D. Prep/undo commands as the only lifecycle hook**
15. `sunshine.conf: global_prep_cmd` + `apps.json prep-cmd` → `vdisplay start/stop/mode`. The only way for the host to learn that a session began/ended.
16. Because undo runs after the next session's prep has started, `scripts/vdisplay:560-572` refuses a late `stop` ("prep finished Ns ago, a session is starting") and uses `flock` (`:77-82`, `:359`) and `vd-guard-hold`.
17. `sunshine.service.d/*recover.conf` `ExecStopPost=vdisplay reconcile` (crash path), plus `sunbeam-guard.timer` (every 5 s) running `vdisplay reconcile`.
18. `scripts/vdisplay:231-296`: don't restart Sunshine from inside its own prep command (it is the parent process). Output-list refresh is therefore manual-only.

**E. Inferring "is a client attached / is it streaming" from OS state**
19. `scripts/vdisplay:84-155` `sunshine_control` (`ss -tnH` ports 47984/47989/48010), `sunshine_media` (`ss -unH` ports 47998/47999/48000/48002), **`sunshine_capturing()` `pw-dump` JSON → any `Stream/Input/Video` node whose name contains "sunshine"** (:108-122), `client_present()` (`iw dev wlan0 station dump`, usb0/usb1 `carrier`).
20. `sunshine_pair.py:258-320` `peers()`, `streaming()`, `client_attached()`: `ss -tnH state established` / `ss -unH` with port tuples (`PORTS`, `VIDEO_PORTS`, `CONTROL_PORTS`). `app/core/sunshine.py:29,44-77` `STREAM_PORTS = (47984,47989,48010)` + `active_stream_peer()` using `ss`.
21. `scripts/vdisplay:660` `pgrep -f "/sunshine( |$)"` to decide if Sunshine is alive.
22. `service.py:268-330` `_install_vdisplay_watch`: 20 s thread, two quiet checks, then "remove leftover vdisplay" via `vdisplay`.
23. `app/core/touch_profile.py:~568`, `service.py:331`: re-applying scale after the next prep recreates the output at scale 1 (workaround for Sunshine's create/destroy cycle).

**F. Capture-path hacks needed for KWin**
24. `kwingrab.conf` sets `KWIN_WAYLAND_NO_PERMISSION_CHECKS=1` for the Sunshine unit (disables KWin's screencast permission checks for everything that process starts). A patched Sunshine binary in `/usr/local/bin` (out of package control) provides `capture = kwin` and reads KWin's `zkde_screencast_unstable_v1`.
25. `vd-position.service` keeps Sunshine's output at 0,0 so input maps right (`SUNSHINE_VD_OFFSET_X/Y` env, i.e. a patched-binary feature).
26. `scripts/vdisplay` creates/destroys the virtual monitor with `krfb-virtualmonitor` as a systemd unit rewritten at runtime (`:26,:257-282`) because stock Sunshine on Wayland can't create outputs itself.
27. `KillSignal=SIGINT` in `killsignal.conf` (stock SIGTERM segfaults the VAAPI teardown).

**G. Settings Sunshine can't change at runtime**
28. Every change in `sunshine_settings.FIELDS` (`encoder`, `capture`, `fps`, `qp`, …) needs a restart (`restart: bool = True`, `:32`); the app has no live-update path and the web panel offers no restart guard against an active stream except in the pairing code.
