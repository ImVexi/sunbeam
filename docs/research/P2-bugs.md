# P2 — Bug / risk audit, 2026-12-06 (repo HEAD 56183ee)

Test run: `python3 -m venv sbvenv; pip install -r requirements-test.txt PySide6 aiohttp; QT_QPA_PLATFORM=offscreen pytest -q`
Result: **`1246 passed, 2 skipped, 2 warnings in 36.83s`**. (First attempt failed at collection with `ModuleNotFoundError: aiohttp`: `requirements-test.txt` lists only pytest/pytest-asyncio/pytest-timeout, so CI/test setup needs `pip install -e .` or aiohttp separately — see B28.)

Evidence tags: **[V]** reproduced or confirmed against the laptop read-only; **[C]** code reading only. Nothing on the laptop was changed; no POST was made to the panel or Sunshine.

Outbound network calls: see section at the end. Short answer: **none** in app/ or app/web/ (no CDN, no fonts, no update check, no telemetry). Only `http://127.0.0.1`/`https://127.0.0.1:47990` and local sockets.

---

## Critical / High

### B01 — HIGH — Sunshine's prep path uses unrestricted `sudo -n sh -c`, not `display-priv`; the sudoers rule can't authorise it
- File: `scripts/vdisplay:325-326, 340-341` (`panel_off` / `panel_on`).
- Evidence: `sudo -n sh -c "printf 'off\n' > $d/status" 2>/dev/null || true` and `sudo -n sh -c "printf '4\n' > $bl/bl_power" …`.
- Why it's a bug: the whole security story (`CHANGELOG`, `ARCHITECTURE.md:141`, `install.sh:426-455`) is that sudoers grants *exact* `display-priv connector <name> on|off` lines. `scripts/vdisplay` — the code Sunshine actually runs in `global_prep_cmd`/`prep-cmd` — never calls `display-priv` (`grep display-priv scripts/vdisplay` is empty). Either (a) the box has a broad `NOPASSWD: ALL`/`sh` grant (the helper's narrowness is moot), or (b) the call fails and `|| true` swallows it, so "Solo Desktop" never switches the panel off from Sunshine's prep command. At probe time `vdisplay.conf` has `mode=only` and `eDP-1` was still enabled at 0,0 with Virtual-Monitor, consistent with (b), though the log line `panel off:` appears 0 times in `vdisplay.log`. Sudoers unreadable, so which one is true is **unverified**.
- Also `$d`/`$bl` are interpolated into a root shell string; they come from `/sys/class/drm/card*-eDP-*` globs and `$HOME/.config/sunshine/vd-panel.state` (`name=`/`blname=` read back by `sed`, user-writable) → `panel_on` runs `sudo sh -c "printf 'on\n' > /sys/class/drm/$name/status"` with `$name` from a user-owned file: command injection to root if the broad rule exists (`name=x; id #`).
- Repro: [V for the call shape], [C] for outcome. `grep -n "sudo -n" scripts/vdisplay`.
- Fix: replace the four calls with `sudo -n /usr/local/lib/sunbeam/display-priv connector "$name" off|on` and `backlight 0|4`; validate `$name`/`$blname` against `^[A-Za-z0-9_-]+$`; log failures instead of `|| true`.

### B02 — HIGH — Home-LAN hosts are treated as a "trusted link" and can mint panel tokens without a code
- File: `app/core/service.py:1293-1330` (`trusted_link`), used by `app/core/remote.py:625-664` (`POST /api/pair/auto`) and the pairing auto-approve/adopt path (`service.py:379-445`).
- Evidence: `if adapter.get("kind") == "ethernet" and any(d in driver for d in self.USB_DRIVERS): return f"USB ({device})"` with `USB_DRIVERS = ("cdc_ncm", "cdc_ether", "cdc_subset", "rndis_host", "ipheth", "usbnet")`. Any address routed through *any* USB Ethernet adapter counts as "possession of the cable".
- On the laptop: the home LAN is `enp0s13f0u3c2` = ASIX 0b95 USB Ethernet, driver **`cdc_ncm`** (`readlink …/device/driver`; `lsusb -t` port 003 `cdc_ncm`), address 10.0.0.121/24; `ip route get 10.0.0.50` → `dev enp0s13f0u3c2`. So `trusted_link("10.0.0.50")` returns `"USB (enp0s13f0u3c2)"` and `POST /api/pair/auto` from any 10.0.0.x host hands out a 1-year `ib_session` bearer token with full command rights (run any service command: edit sunshine.conf, restart, hotspot, etc.). The same trust applies to adopting Sunshine client certificates.
- Commit `874ce01` fixed "only Apple USB devices become client links" for uplinks but `trusted_link` still keys on driver only; docs claim "The home LAN is not [trusted] — it still has to type the pairing code" (docstring at `service.py:1295`).
- Repro: [C + laptop facts]. I did not POST (read-only rule). Test to write: fake adapter {kind: ethernet, driver: cdc_ncm, vendor: 0b95} must return "".
- Fix: require USB vendor 05ac (Apple) or an interface whose IPv4 is in the Sunbeam client subnets (10.42.0.0/24, 10.42.1.0/24) and which has no default route; reject any link that is the default-route/uplink interface.

### B03 — HIGH — Auto-adopt trusts *every* unknown certificate in the whole Sunshine log, not the one that arrived over the trusted link
- File: `app/core/sunshine_pair.py:161-178` (`new_certificates`), `:196-237` (`adopt`), `app/core/service.py:419-445`.
- Evidence: `for match in PEM_RE.finditer(text):` over `self._log_path.read_text()` — the entire `sunshine.log` (with `min_log_level = 0`, verbose, which prints peer certs). `adopt(certificates, …)` writes **all** of them into `named_devices` with `"enabled": True` when "all current peers are on a trusted link" (`service.py:431-439`).
- Race/attack: a hostile host on the LAN (or anyone who can reach 47984/47989; ufw allows 10.0.0.0/24) starts a pairing handshake so Sunshine logs its cert; later the iPad connects over USB/hotspot; the next 5 s tick sees peers = iPad only → adopts *both* certs. Attacker's client is now a paired Moonlight client with full desktop control (input injection + screen).
- Also: depends on log format; if the log rotates before the iPad pairs, the cert disappears (the iPad cert must be in the log of the same run).
- Repro: [C].
- Fix: tie each cert to a peer address (parse the log line's remote IP near the PEM, or watch `sunshine_state.json`/API `unpaired` list), and adopt only certs whose logged peer IP is on a trusted link and was seen in the last N seconds.

### B04 — HIGH — Config-file injection in `sunshine.set` lets any paired panel client run arbitrary commands as the user
- File: `app/core/sunshine_settings.py:90-110` (`validate`, free-text fields `adapter_name`, `output_name`) and `:175-212` (`set`).
- Evidence/repro [V]: `SunshineSettings(...).set('output_name', 'Virtual-Monitor\nglobal_prep_cmd = [{"do":"touch /tmp/pwn","undo":""}]')` wrote
  ```
  output_name = Virtual-Monitor
  global_prep_cmd = [{"do":"touch /tmp/pwn","undo":""}]
  ```
  and `read_all()['global_prep_cmd']` returns the injected value. `validate` only `strip()`s the text. Sunshine executes `global_prep_cmd` on the next session start as the desktop user.
- Impact: any paired client (token holder: including every auto-paired USB/hotspot device, and via B02 any LAN host) → code execution as the user. Command `sunshine.set` is reachable from `POST /api/command` (`service.py:148`, `:2110`).
- Fix: reject `\n`, `\r` and NUL in all values; also restrict `adapter_name` to `^/dev/dri/renderD\d+$` and `output_name` to `^[\w .:-]{1,64}$`. Also never expose `global_prep_cmd`/`prep` keys via `set` (they aren't in `FIELDS`, which is good).

### B05 — HIGH — Panel binds `0.0.0.0:8787` by default, plain HTTP, with auto-pair on any "trusted" link
- File: `app/core/remote.py:167` (`host: str = "0.0.0.0"`), `~/.config/sunbeam/remote.json` on the laptop `{"enabled": true, "host": "0.0.0.0"}`; `ss -ltn`: `0.0.0.0:8787`.
- Evidence: `host: str = "0.0.0.0"` and docs `CONFIGURATION.md:285` "no TLS". Bearer tokens and the `ib_session` cookie cross the cable/AP/LAN in cleartext; `Set-Cookie … secure=False, # TODO: set to True in production with HTTPS` (`remote.py:761`).
- The panel sits on the home LAN interface too (not just the iPad links) because it binds all interfaces; combined with B02 it is a LAN-reachable unauthenticated pairing route.
- Fix: bind to the client links only (10.42.0.1, 10.42.1.1 and link-local) or loopback + a reverse proxy; at minimum drop requests whose peer is not on a Sunbeam client link before the pair routes.

### B06 — HIGH (availability) — `vdisplay reconcile` timer every 5 s plus Sunshine's SIGSEGV on stop
- Files: laptop `sunbeam-guard.timer` (`OnUnitActiveSec=5s`), `scripts/vdisplay` reconcile (`:600-730`). Not in repo's source? `docs/ARCHITECTURE.md:91-93` documents install of the guard; the installer writes the timer.
- Evidence [V]: journal for `sunbeam-guard` has 2,544 lines in 3 days; each run forks `ss`, `pw-dump`, `python3`, `iw`, `kscreen-doctor`, `pgrep` (`scripts/vdisplay:89-155, 660`). sunshine core-dumped 3× in 3 days.
- Fix: replace the timer poll with a socket/inotify trigger or at least `OnUnitActiveSec=30s`; cache `pw-dump` results; skip when `vd-guard-hold` exists.

## Medium

### B07 — MED — Sunbeam exposes `fps` and `min_fps_factor` settings that the installed Sunshine rejects
- File: `app/core/sunshine_settings.py:42-47`.
- Evidence [V]: `sunshine --version` on the laptop prints `Warning: Unrecognized configurable option [fps]` and `[min_fps_factor]`. The values live in the laptop `sunshine.conf` and the UI offers `Frame rate` and `Minimum FPS factor` with a restart; they do nothing on this build.
- Fix: detect supported keys (parse `sunshine --help`/probe) or remove the two fields; document that the framerate comes from the client.

### B08 — MED — `parse_log` returns the *oldest* encoder, not the latest; client flags are order-blind
- File: `app/core/sunshine.py:243-285`, specifically `:267-269`.
- Evidence: loop is `for line in reversed(lines):` (newest first) but `if encoder_match: entry.encoder = encoder_match.group(1).lower()` has no `and not entry.encoder` guard (unlike `stream_resolution`), so each older match overwrites the newer one. `client_connected`/`client_disconnected` are both set `True` if either string appears anywhere in the log.
- Repro [V]: a log with `Creating encoder [hevc_vaapi]` then (newer) `Creating encoder [av1_vaapi]` → `parse_log().encoder == "hevc_vaapi"` (the older one).
- Fix: guard with `not entry.encoder`; track the most recent of connect/disconnect.

### B09 — MED — Stream telemetry parser matches log lines Sunshine never writes
- File: `app/core/telemetry/collectors/stream.py:8-75` (`parse_sunshine_log_line`).
- Evidence: regexes `\[ENCODER\].*encoder\s+(\w+)`, `Resolution:\s+(\d+)x(\d+)@(\d+)`, `Bitrate:`, `Capture time:`, `Encode time:`, `Dropped frames:`. Real lines on the laptop: `Info: Creating encoder [hevc_vaapi]`, `Info: [wayland] Resolution: 2360x1640` (no `@fps`), `Color coding: SDR (Rec. 709)`. None of the stat patterns exist in 3 days of journal. The telemetry card therefore reports nothing or stale data. `get_pairing_pin()` (`sunshine.py:214-227`) is a stub that always returns `None` (dead code).
- Fix: derive stream metrics from real counters (PipeWire/`ss`/`tc`), or from lines grepped from real logs; delete `get_pairing_pin` or implement it.

### B10 — MED — Pairing credential check submits a real PIN "0000" to Sunshine
- File: `app/core/service.py:~474-481` (`_pairing_credentials`), calling `sunshine_pair.py:82` `submit("0000", "credential check")`.
- Evidence: `probe = self.pairing().submit("0000", "credential check")`. If a client is mid-pairing, `submit` picks the single pairing session (`sunshine_pair.py:95`) and burns it with a wrong PIN; on "already exists" it triggers a Sunshine restart (`:117-118` → `clear_sessions`, which refuses only if streaming).
- Fix: probe with `GET /api/clients/list` (read-only) instead.

### B11 — MED — Sunbeam restarts Sunshine to clear pairing sessions, which drops the idle-menu session and the virtual display
- File: `app/core/sunshine_pair.py:180-194` (`clear_sessions`), called from `service.py:414` (`_expire_stale_session` every >120 s old session) and `submit()` retry.
- Evidence: `subprocess.run(["systemctl","--user","restart","sunshine"], timeout=40, …); time.sleep(3)`, guarded only by `self.streaming()` (UDP 47998–48010) — a client sitting in Moonlight's app list isn't "streaming" (the vdisplay script itself comments that idle clients have no media sockets, `:318-325`). Restart → `ExecStopPost=vdisplay reconcile` → output teardown.
- Fix: guard with `client_attached()` as `_expire_stale_session` does, in every caller; prefer an API cancel call if Sunshine provides one.

### B12 — MED — Duplicate Sunbeam instances (2 GUI + 1 service) each run the service loops
- Evidence [V]: `systemctl --user list-units` shows `sunbeam.service` plus two `app-sunbeam@….service` (desktop launches), all running `app.main`. Each starts `_install_vdisplay_watch`, `_install_touch_watch`, pairing ticks (`service.py:262-299`) and (the service) the panel.
- Fix: single-instance lock (`QLockFile`/`flock`) in `app/main.py`; the service should own the loops.

### B13 — MED — `ib_session` cookie parsing is substring-based
- File: `app/core/remote.py:773-776` and `:958-961`.
- Evidence: `if "ib_session=" in part: token = part.split("ib_session=")[1].strip()` also matches cookie names like `xib_session` / `not_ib_session` and takes the first match; a value containing `ib_session=` is cut. Low exploitability, but use `request.cookies.get("ib_session")`.
- Also `Bearer` header check is case-sensitive, and `/ws?token=` query tokens end up in browser history/proxy logs (the access log strips them, `:78`).

### B14 — MED — Cookie attributes inconsistent; auto-pair token lives 1 year with `SameSite=Strict`, code-pair 30 days with `Lax`
- File: `remote.py:663` vs `:756-763`. No `Secure`, no token expiry/rotation server-side: `remote-clients.json` holds 14+ never-expiring tokens, including debugging tokens (`touch-state`, `ipad-shots`, `touch-tog`, `diag`×2, `paircheck`). `/api/clients/prune` only drops clients unseen for a day when invoked by hand.
- Fix: server-side expiry, absolute lifetime, prune on a timer.

### B15 — MED — Two non-atomic writers of Sunshine's own files
- Files: `sunshine_settings.py:210-212` (`open(..., "w")` + `writelines`), `sunshine_pair.py:228` (`self._state_path.write_text(...)`), `:59-60` (`write_text` then `os.chmod`, leaving a window with the default umask 0644 on the file holding the Sunshine web password).
- A crash mid-write leaves a truncated `sunshine.conf` / `sunshine_state.json` (the latter holds every paired cert; there are already `.pre-unpair-*` backups on the laptop, i.e. this has bitten before).
- Fix: write temp file + `os.replace`; create credentials with `os.open(..., 0o600)`.

### B16 — MED — `adopt()` leaves Sunshine stopped if the write raises something other than `OSError`
- File: `sunshine_pair.py:225-236`. After `systemctl stop sunshine`, `write_text` errors other than OSError (e.g. `UnicodeEncodeError` from a weird cert name) propagate with Sunshine down. Wrap in `try/finally: start`.

### B17 — MED — Hotspot saved config is inconsistent/unsafe
- Evidence [V] on laptop: `~/.config/sunbeam/hotspot.json` = `{"band": "5 GHz", "channel": 1, "width": 20, "security": "open"}`. Channel 1 is a 2.4 GHz channel; "5 GHz"+ch 1 is invalid; **security `open`** for an AP that serves the Sunbeam panel and Sunshine ports. `network.json` simultaneously says `wpa2`.
- Fix: validate band/channel pairs and refuse `open` unless explicitly chosen; reconcile `hotspot.json` vs `network.json` (two config formats for the same thing).

### B18 — MED — Sunshine admin password stored in plaintext, and its UI is reachable over the LAN
- File: `sunshine_pair.py:35,57-60` (`~/.config/sunbeam/sunshine-web.json`); `sunshine.conf: origin_web_ui_allowed = lan`; ufw rules include 47990 for 10.0.0.0/24.
- The password never leaves 127.0.0.1 in code (good), but the local file has the Sunshine admin password with default username `admin` (`:50`, `service.py:477`), and the same password is accepted from any LAN host on :47990.
- Fix: keep `origin_web_ui_allowed = pc`; store via the keyring.

### B19 — MED — `vdisplay` hardcodes the iPad geometry and interface names
- Files: `scripts/vdisplay:133,135` (`iw dev wlan0 station dump`; `for iface in usb0 usb1`), `:534` `ipad) echo "2360x1640"`, `:576` fallback `eDP-1`, `:168` `Virtual-Monitor`; laptop unit `krfb-virtualmonitor.service` has `--resolution 2360x1640`; `app/core/shared_ap.py:22,295,350` (`10.42.0.1`, `10.42.0.50-200`, `10.42.0.0/24`), `shared_ap.py:81,119` (`wlan0` default), `hotspot_runtime.py:129,208`, `hotspot_config.py:227`, `net.py:82,137`, `telemetry/collectors/link.py:180`, `traffic.py:84` (`interface="wlan0"` defaults), `doctor.py:58,558-560`, `uplinks.py:172,217`, `service.py:94-95` (client subnets). The USB tether name here is `usb0`, but elsewhere the code expects `enp0s20f0u*` (`ui/__init__.py:101`), and `iw dev wlan0` fails silently on any laptop whose Wi-Fi is `wlp*`. `client_present()` then reports "no client", which makes `reconcile` tear down a live session after 5 s for Wi-Fi clients on a differently named interface.
- Fix: discover interfaces from `network.json`/`nmcli` (the Python side already has `shared_ap.py:101` auto-detect, and `scripts/vdisplay` doesn't).

### B20 — LOW/MED — `apps.json`/`global_prep_cmd` are assumed, never validated; stale `elevated: "false"` string
- Evidence: laptop `apps.json` hardcodes `/home/jayden87/.local/bin/vdisplay`; `"elevated": "false"` is a string. If `vdisplay` is not on that path Sunshine silently fails every prep and the connect aborts. No Sunbeam code checks that `global_prep_cmd`/`prep-cmd` call `vdisplay`. `doctor.py` doesn't mention it.
- Fix: add a doctor check and a one-click "repair Sunshine hooks".

### B21 — MED — Hardcoded `10.0.0.117` / `10.0.0.0/24` / `192.168.2.0/24` rules on the laptop vs. shipped script
- Evidence [V]: `/etc/ufw/user.rules` has `tcp 22 from 10.0.0.117`, `192.168.2.0/24`, 47984:47990+48010/47998:48010 from `10.0.0.0/24`. The repo's `scripts/sunbeam-firewall:78-86` correctly does not bake in addresses (it reads `SSH_ALLOW`). So the laptop's rules are manual and not tracked by `uninstall.sh`; and the firewall opens 47984:**48010** to 10.42.x, which includes **47990, Sunshine's admin UI/API** (`scripts/sunbeam-firewall:62,71`) to the iPad subnets. Only 47984/47989/48010 + UDP 47998-48010 are needed for streaming.
- Fix: narrow to `47984,47989,48010/tcp` and `47998:48000,48002,48010/udp`.

### B22 — MED — The Qt app and the Sunshine prep scripts each decide "panel off" independently
- Files: `app/core/display.py:205,239` (display-priv via `connectors.argv_set_status`) vs `scripts/vdisplay:318-346` (raw sudo). Two sources of truth for panel state (`vd-panel.state` file vs kscreen/DRM `status`). If the Qt app forces the panel off and Sunshine's undo runs `panel_on` using a missing `vd-panel.state` (`:337`: `[ -f "$st" ] || { return 0; }`), the panel stays dark. `docs/RECOVERY.md` exists precisely because of this.
- Fix: one implementation (the script calling display-priv, the app calling the script).

### B23 — MED — `client_present()` and the `pgrep -f "/sunshine( |$)"` check are fragile
- File: `scripts/vdisplay:128-141, 660`. `pgrep -f` pattern matches any process whose command line contains `/sunshine ` (e.g. `vim ~/.config/sunshine/…` no, but `less /usr/local/bin/sunshine` yes); `iw dev wlan0 station dump | grep -c '^Station'` counts any station on the hotspot, not the Sunshine client. The guard's "Sunshine is alive; leave the output alone while a client sits anywhere" makes the guard a no-op unless the iPad leaves both transports; a phone joining the hotspot keeps a dead session's output alive forever.
- Fix: ask Sunshine (API `/api/clients`) or check the stream sockets only.

## Low

### B24 — LOW — Decorative TODO and false "secure" cookie flag
- `remote.py:761` `secure=False,  # TODO: set to True in production with HTTPS`. Panel is HTTP-only by design (docs say so), so the TODO is permanently unactionable; remove or implement TLS.

### B25 — LOW — Host header allow-list accepts any IP literal
- File: `remote.py:117-128`. `_host_allowed` returns True for any `ipaddress.ip_address(name)`; DNS rebinding can't produce an IP-literal Host, so this is correct for rebinding, but there is no check that the IP is one of this machine's addresses; `Origin == Host` is the only CSRF defence and is skipped when `Origin` is absent (non-browser clients) or for GET. All state-changing routes are POST, so OK. [C]

### B26 — LOW — `_is_loopback` trusts `request.remote`
- File: `remote.py:975-978`. Any local process (including sandboxed apps, other users on the box) can `POST /api/pair/code` and `GET /api/pair/code` and then `POST /api/pair` for a full token. A multi-user laptop or any local malware gets panel control, the same way as the user's own browser. Fix: restrict to the owning UID via `SO_PEERCRED` (Unix socket) or require the session cookie.

### B27 — LOW — Pair rate limiting is per `request.remote` plus a global counter that rotates the code
- File: `remote.py:673-698`. Per-peer 5/min; `_pair_global_failures` is a class attribute (`_pair_global_failures = 0`, `:690`) but rebinding via `self._pair_global_failures += 1` makes it per-instance (fine). The global rotation after 15 failures lets an attacker on any address *deny* pairing (invalidating the code a legitimate iPad is about to type) — a trivial DoS. 6-digit code × 10 min × 5/min/IP is ~50 tries per code; fine.

### B28 — LOW — Test/CI setup gap
- `requirements-test.txt` omits `aiohttp` and `PySide6` (both are in `pyproject.toml` dependencies). A fresh venv with only the test file fails at collection (`ModuleNotFoundError: No module named 'aiohttp'`, `tests/test_remote.py`). Fix: `pip install -e .[test]` in CI/docs, or add the deps.

### B29 — LOW — `main.py` restarts Sunshine with `check=False` and 15 s timeout, ignoring failures
- `app/main.py:874-881`; same `systemctl --user restart sunshine` (hardcoded unit name) used in `sunshine.py:124` and `sunshine_pair.py:190,225-235`. The Sunshine unit name is assumed to be `sunshine`; Flatpak/AUR/`app-dev.lizardbyte.app.Sunshine@*.service` setups break silently. A restart while a stream is up is not guarded in `restart_sunshine()`.

### B30 — LOW — `sunshine_settings.paired_clients()` and `pairing_pin()` read the whole log into memory and regex it on each call
- `:236-270`. Log on the laptop is 2.6 MB at `min_log_level=0` (`sunshine.log.2`). Called from the 5-second state path → repeated 2–3 MB reads. Cache by mtime/offset.

### B31 — LOW — Placeholder/legacy naming and dead artefacts
- `app/web/manifest.webmanifest:2-4` still `"name": "iPad Bridge"`, "Remote control interface for iPad Bridge desktop application" (project is "Sunbeam"). `app/web/js/pages/ipad.js`, route `/api/ipad/log` (`remote.py:454`). Laptop drop-in `ipad-bridge-recover.conf` duplicates `sunbeam-recover.conf`. `docs/GLOSSARY.md:61` "Naming problems found (to fix during rewrite, not before)". `app/web/probe.html` exists in the deployed tree only (not in repo): an undocumented diagnostic page served by the static handler. `app/core/sunshine.py:214` stub `get_pairing_pin`.

### B32 — LOW — `recommend_settings` embeds iPad assumptions
- `app/core/sunshine.py:313-340`: "Flags anything under 25 Mbps as likely to stutter at 2360x1640@60", comments about iPad Air 11" (2024). `device_profile.py:127-128` `match_width=2360, match_height=1640` and `vdisplay.py:22` `"ipad": (2360, 1640)`. Other tablets fall back to generic, but the Sunshine bitrate advice is iPad-specific.

### B33 — LOW — `speedtest` & `/api/speed/*` can be used for authenticated bandwidth DoS
- `remote.py:48-49,543-597` up to 32 MiB per request, no concurrency cap; auth is required (so only paired clients, but B02 widens that). Low.

### B34 — LOW — `_asset_stamp` uses MD5 and caches forever
- `remote.py:913-936`: `hashlib.md5` (not security relevant, but flagged by FIPS builds) and `_stamp_cache` never invalidates, so a redeploy without restarting the service keeps the old `?v=` stamp (the exact thing the stamp is supposed to prevent). Not a bug when the service is restarted on deploy, which the installer does.

### B35 — LOW — `ss`-based state is IPv4-port-suffix matching
- `sunshine_pair.py:271,293,316`, `sunshine.py:44-77`, `scripts/vdisplay:89-105`: `endswith(":" + port)` matches any local OR peer port equal to e.g. `47989`; outbound connections from other apps using an ephemeral port in 47984–48010 look like Sunshine peers. Peer address then feeds the "trusted link" decision (B02/B03).

### B36 — LOW — Drop-in `KWIN_WAYLAND_NO_PERMISSION_CHECKS=1` on the Sunshine unit
- Laptop `kwingrab.conf`. Documented nowhere in the repo; disables KWin's screencast/permission checks for the process tree Sunshine spawns (Steam via `setsid steam …`, and any prep-cmd) — includes the Steam Big Picture app started by Sunshine. Scope it to the Sunshine process only (it is inherited by children) or use the portal token.

## Claims in README/docs that are false or overstated
1. README:8 "It is not a Sunshine fork" / "Sunshine, installed separately" — the working setup needs a locally patched binary (`/usr/local/bin/sunshine`, 125 MB, `[kwingrab]`, `capture = kwin`). Stock `/usr/bin/sunshine` has no kwin backend. (P1 §1.)
2. `docs/TABLET-SETUP.md:~295` ("krfb-virtualmonitor unit deliberately **not enabled**") vs the enabled, always-restarting unit on the laptop, with the resolution hardcoded.
3. `CHANGELOG`/`ARCHITECTURE.md:141`: the "exact-command sudoers rule" is only honoured by the app path (B01).
4. `service.py:1295` docstring "The home LAN is not [trusted]" is false on this machine (B02).
5. `docs/TABLET-SETUP.md:246-250` latency/throughput table (~3 / ~2 / ~1 ms; 100 / 400+ Mbps) has no stated measurement; `WIFI-CAPABILITIES.md:55` measures 48 ms avg / 45 ms jitter on the LAN path, which isn't reflected in the table.
6. `docs/TABLET-SETUP.md:365` "Both directions verified on this laptop" — the probe found both outputs present and eDP-1 enabled with mode=only; at best verified once on a past date.
7. README "Tested on one … laptop" — honest. `SUPPORTED-HARDWARE.md:66` says AMD/NVIDIA encode is untested; `sunshine_settings.py:36` exposes `encoder` choices `vaapi/nvenc/software` (no `quicksync`/`amf`) and a capture `choice` list (`kwin, wlr, x11, nvfbc`) that omits `portal`/`kms` which Sunshine does have; the doc says those fail "here" but the UI can't select them.
8. `CHANGELOG` "display target saved to `~/.config/sunbeam/display.conf`" — file absent on the laptop; `scripts/vdisplay` doesn't read it at all (it reads `vdisplay.conf` and the first `eDP-*`), so a non-default target is ignored by the prep path.

## Outbound network calls (every `http(s)://` in app/ and app/web/)
Searched `app/**/*.{py,js,html,css,qml,webmanifest}`:
- `app/core/sunshine_pair.py:34` — `https://127.0.0.1:47990` (local Sunshine API, TLS verify off by design).
- `app/core/remote_runtime.py:143,149` — `http://{mdns_name}:{port}/`, `http://{addr}:{port}/` (builds display URLs, no request).
- `app/core/doctor.py:791` — text hint `https://github.com/LizardByte/Sunshine/releases` (string only).
- `app/web/styles.css:516` — `xmlns='http://www.w3.org/2000/svg'` in a data-URI (not a fetch).
- No CDN, no web fonts, no `fetch(` to remote hosts, no update checks, no analytics. `app/web/js/*` use same-origin relative URLs (`/api/...`, `/ws`).
- Subprocess-level outbound: `speedtest.py` is local (the panel's own `/api/speed/*`); `nmcli`, `iw`, `ip`, `kscreen-doctor`, `ss` do not contact the internet. `shared_ap.py` can enable NAT/ip_forward for hotspot clients (`:313,350`) — that does let clients reach the internet through the laptop by design.

## Appendix: what I checked and found OK
- Static file serving: `Path.resolve()` + `is_relative_to` containment (`remote.py:862-868`); `body_limit_middleware` caps JSON at 64 KiB; websocket caps (32 total, 8 per client); token comparison constant-time, only SHA-256 stored (mode 0600 atomic write); `display-priv` validates name with `^[A-Za-z][A-Za-z0-9_-]{0,63}$`, matches only existing `/sys/class/drm/card*-NAME` entries and `on|off` / `0|4` only, `os.geteuid()==0` check; argv-list subprocess calls (no `shell=True` found in app/).
- Test suite: 1246 pass.
