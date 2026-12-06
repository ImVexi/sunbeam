# P6 — Sunshine source study (multi-session, client params, vdisplay hooks, events/API)

Research for the Sunbeam fork design. All citations are `file:line` against the clone named in §0 and were
opened and read before being written down.

---

## 0. Provenance / which tree this describes

| Item | Value |
|---|---|
| Upstream | https://github.com/SunshineStream/Sunshine (moved from LizardByte/Sunshine) |
| Local clone | `/root/projects/sunshine-src` (shallow, pre-existing) |
| Commit | `caed55daad2f628645477323813fa4a8e85c028e` — 2026-12-02 |
| Nearest tag | `refs/tags/v2026.1202.222431` (same SHA), newest tag overall `v2026.1205.172947` |
| Owner's build | `2026.1127.15710` (CachyOS) |
| Owner's tag? | **No such upstream tag.** `git ls-remote --tags` shows only tag names of the form `vYYYY.MMDD.HHMMSS`; there is no `v2026.1127.*`. `2026.1127.15710` is a distro build stamp (date 2026‑11‑27 + build number). Nearest upstream ancestors are `v2026.914.233613` … `v2026.1202.222431`, i.e. the package was built from a commit between those two. |
| Apollo clone | `/root/projects/apollo-src`, commit `adc5c5a0bd80831ce495434bb16aee2cd4175fb8` (2026-05-21, branch tip) |

Consequence for the fork: **pin to `caed55d` / `v2026.1202.222431`, not to the CachyOS version string.** The
file:line numbers below are valid for that commit only; a `2026.1127` build may differ by a handful of lines
in `nvhttp.cpp`/`rtsp.cpp` because that window contains the multi-session refactor described in §1.

Relevant sizes (for diff-size estimates later):

```
1946 nvhttp.cpp   1411 rtsp.cpp   2464 stream.cpp   2647 confighttp.cpp
 896 process.cpp  4152 video.cpp   382 audio.cpp   2640 input.cpp
```

---

## 1. Can one Sunshine instance stream to more than one client at once?

**Short answer: the transport and encode layers already support N sessions; the *policy* layer allows exactly
one launched app and one pending launch handshake at a time, and display/audio configuration is global.**
So "multi-session" for this tree is really three separate problems: (a) admission, (b) handshake slot,
(c) per-session capture target.

### 1.1 What already supports N sessions

* The RTSP server keeps a **set** of live sessions, not one:
  `sync_util::sync_t<std::set<std::shared_ptr<stream::session_t>>> _session_slots;` — `src/rtsp.cpp:700`.
* `insert()` logs `"New streaming session started [active sessions: N]"` — `src/rtsp.cpp:665-672`.
* Session lifetime counters already handle "first" and "last" session transition, not "the" session:
  `if (++running_sessions == 1) { platf::streaming_will_start(); ... }` — `src/stream.cpp:2377`
  and `if (--running_sessions == 0) { ... display_device::revert_configuration(); }` — `src/stream.cpp:2320-2330`.
* UDP fan-out is **one shared socket set for all sessions**. `broadcast_ctx_t` is a process-wide
  `safe::make_shared` singleton — `src/stream.cpp:644`, struct at `src/stream.cpp:481-495` — containing a single
  video socket, audio socket and ENet control server, bound once:
  `control_server.bind(...)` `src/stream.cpp:2045`, `ctx.video_sock.bind(...)` `:2073`,
  `ctx.audio_sock.bind(...)` `:2087`. Ports are the fixed GameStream offsets
  (`VIDEO_STREAM_PORT = 9`, `CONTROL_PORT = 10`, `AUDIO_STREAM_PORT = 11` — `src/stream.h:19-21`) added to
  `config::sunshine.port` by `net::map_port()` (`src/network.cpp:263-273`).
  Per-session routing is done *inside* the shared sockets by queue (`message_queue_queue`
  `src/stream.cpp:482`), by peer endpoint, and by `control.connect_data` matching
  (`src/stream.cpp:690-705`). **No port conflict for N sessions in one process.**
* RTSP `SETUP` for audio/video/control always answers with the same three shared ports
  (`src/rtsp.cpp:989-993`), so N clients all converge on 47998/47999/48000.
* Per-session encode/capture contexts: `stream::session_t` owns its own `config`, `mail`, `input`
  (`src/stream.cpp:500-512`), and `video::capture(mail, config, session)` / `audio::capture(...)` are started
  per session in the session threads (`src/stream.cpp:2230` and `:2257`).
* `video::capture` groups sessions by encoder: `capture_groups<...>().ref(encoder)`
  (`src/video.cpp:3284` for the sync path, `:3189` for the async path). Encoders flagged
  `PARALLEL_ENCODING` (`src/video.cpp:418`) get one capture thread *per session*; others share one capture
  thread per encoder and fan the same captured frame into N per-session `convert()`+encode paths
  (`make_synced_session` → `session->convert(img)` at `src/video.cpp:2934-2968`).
  **VAAPI carries `PARALLEL_ENCODING`** (`... | LIMITED_GOP_SIZE | PARALLEL_ENCODING | NO_RC_BUF_LIMIT`,
  `src/video.cpp:1472`), so on the owner's Arc iGPU each session gets its **own** `platf::display` and its own
  capture pipeline on the same DRM output — independent resolution/fps, duplicated capture cost.

### 1.2 What blocks N sessions

1. **Admission (the real blocker).** `/launch` refuses while any app runs:
   `auto current_appid = proc::proc.running(); if (current_appid > 0) { ... "An app is already running on this host" }`
   — `src/nvhttp.cpp:1416-1424`. A second Moonlight client that sends `/launch` is told the host is busy.
   `/resume` has **no** such check (`src/nvhttp.cpp:1530-1590`), so a second client *can* attach today if it
   sends `/resume` — that is the accidental "join" path.
2. **Single pending handshake slot.** `session_raise()` bails out if a launch is already queued:
   `if (launch_event.view(0s)) { return; }` — `src/rtsp.cpp:566-568`; and the accept path closes any RTSP
   connection with no pending session: `"No pending session for incoming RTSP connection"`
   `src/rtsp.cpp:525-536`. `launch_event` is a single-slot event (`src/rtsp.cpp:612`), cleared by
   `session_clear()` (`src/rtsp.cpp:589-599`) which itself asserts "we currently only support a single pending
   RTSP session". Three RTSP connections (audio/video/control) share that one launch session, which is why
   the slot is consumed by `launch_session_clear()` when the control stream matches
   (`src/stream.cpp:707`). **A second concurrent client therefore needs a queue/multi-slot
   `launch_event` keyed by `control_connect_data`.**
3. **Display configuration is global and done once.** `display_device::configure_display(config::video,
   *launch_session)` runs only when `rtsp_stream::session_count() == 0` (`src/nvhttp.cpp:1428-1443`), i.e. the
   **first** client decides the mode for everybody. `configure_display` is a process-wide display-device
   settings apply (`src/display_device.cpp:952`, persistence at `:723-760`), and
   `config::video.output_name` is a single global (`display_device::map_output_name`, `src/display_device.cpp:932`)
   consumed by `video.cpp` at display creation (`src/video.cpp:3014`, `:3385`) and during encoder probing
   (`:3421`).
4. **Audio sink is global-ish but already "first wins".** `platf::audio_control()` context is a process-wide
   singleton (`safe::make_shared<audio_ctx_t>` — `src/audio.cpp:302`) and only the first session may switch the
   default sink: `if (!ref->sink_flag->exchange(true, ...))` — `src/audio.cpp:219-224`. Effect: with two clients
   of different channel layouts, the second client's sink request is silently ignored; both clients receive the
   audio captured from the first client's chosen sink.
5. **Input is per-session already, but only per *client identity*.** `input::alloc(mail, input_session_id)`
   (`src/stream.cpp:2346`) keys retained state by cert/uniqueid (`src/stream.cpp:2398`,
   `retained_input_state_t` at `src/input.cpp:359-379`), while the platform backend
   `static platf::input_t platf_input` is a lazily-initialised singleton (`src/input.cpp:189`). Two sessions
   from **different** clients → two virtual HID devices, both injecting into the same desktop. Two sessions from
   the *same* cert share one input context.
6. **`proc::proc` is one app.** `terminate()`/`execute()` are plain non-locked methods on a process-wide
   singleton (`src/process.cpp:215`, `:371`); `running()` returns one app id (`src/process.cpp:336`).

### 1.3 Minimal change to allow N sessions each with its own capture target

Design "N sessions, one app, one display per session":

1. **Admission**: replace the hard `current_appid > 0` rejection with a policy
   (`multi_session.enabled`, `multi_session.max_sessions`, per-client permission). Touch
   `src/nvhttp.cpp:1417-1424` (+ a `launch` branch for "join existing app as second viewer").
2. **Handshake**: make `launch_event` a multi-slot structure — e.g.
   `safe::sync_t<std::map<uint32_t /*connect_data*/, std::shared_ptr<launch_session_t>>>`
   plus the existing per-session expiry timer. Touch `src/rtsp.cpp:564-599, 612, 525-536` and the clear path
   `src/stream.cpp:707`. (~80–120 LOC, mechanical.)
3. **Capture target per session**: the plumbing already passes a per-session `config` and a per-session
   `platf::display` (PARALLEL_ENCODING path). What is global is *name selection*: `video.cpp` resolves
   `display_device::map_output_name(config::video.output_name)` at display creation
   (`src/video.cpp:3385, 3421`). Add an optional `std::string output_name` to `video::config_t`
   (`src/video.h:50`) and prefer it over `config::video.output_name` in `reset_display` call sites; populate it
   from the launch session. (~40 LOC + 3 call sites.)
4. **Display mode per session**: only meaningful if each session has its **own output**. On Linux with a real
   monitor you cannot give two clients different modes on one output. The honest options are (a) one client
   gets the physical output, the others get headless/virtual outputs (see §7 — Sunshine has no Linux virtual
   output), or (b) all sessions share the first client's mode and differ only in encode resolution (works today
   via PARALLEL_ENCODING + per-session convert).
5. **Encoder capacity**: VAAPI `async_depth=1` (`src/video.cpp:1458`) and one VCN/VDEnc session per stream;
   Arc 140V handles a handful of simultaneous 1080p60 H.264/HEVC sessions, but each `capture_async` session
   opens its **own** KWin/portal/KMS capture — measure before promising 3+.

Estimated total: **M** (250–400 LOC across nvhttp/rtsp/stream/video + config keys), see §8.

### 1.4 Option B — N processes with different `port` and different config dirs

`config::sunshine.port` (default `47989`, `src/config.cpp:883`; validated to
`[1024 - PORT_HTTPS, 65535 - RTSP_SETUP_PORT]` at `src/config.cpp:1934`) shifts **all** ports:
HTTP `+0`, HTTPS `-5` (47984), Web UI `+1` (47990), video `+9`, control `+10`, audio `+11`, RTSP `+21`
(`src/nvhttp.h:48-53`, `src/confighttp.h:29`, `src/rtsp.h:27` `RTSP_SETUP_PORT = 21`, `src/stream.h:19-21`).
That part is clean. The conflicts are elsewhere:

| Resource | Conflict | Evidence |
|---|---|---|
| Config dir / state | `appdata()` is `$CONFIGURATION_DIRECTORY/sunshine` → `$XDG_CONFIG_HOME/sunshine` → `~/.config/sunshine` (`src/platform/linux/misc.cpp:312-355`). It holds **logs, `sunshine_state.json` (pairing), `display_device.state` (`src/main.cpp:294`), `portal_token` (`src/platform/linux/misc.cpp:396`)**. `--config <file>` only redirects the *config file* (`src/config.cpp:2072`), **not** appdata. → two instances share pairing state, portal token and display-device revert state unless you give each its own `XDG_CONFIG_HOME`/`CONFIGURATION_DIRECTORY` (i.e. separate systemd units with `Environment=`). |
| Pairing state | Same `sunshine_state.json` (`src/config.cpp:837`, `:1807`) → both instances accept the same clients but rewriting the file from two processes races. |
| mDNS | Avahi publish of `_nvstream._tcp` (`src/platform/common.h:1368`, publish call `src/platform/linux/publish.cpp:561`). Two registrations on one host → two distinct service instances with the same name; Avahi renames the second (`avahi_alternative_service_name` is loaded at `publish.cpp:270`), so clients see two hosts ("host", "host #2") but there is no way to tell which is which. Also TXT records advertise the *base port*, so discovery of instance #2 only works if it advertises its own port (it does — it reads `config::sunshine.port`). |
| UPnP | Both instances call `upnp::start()` (`src/main.cpp:485-487`) and will fight over the same WAN port mappings. Disable in all but one. |
| uinput / virtual HID | Linux input goes through libvirtualhid (`src/platform/linux/input/virtualhid.cpp`, 79 lines, uses `src/platform/virtualhid_input.h`); each process creates its own device set. No hard conflict, but **two keyboards/mice/gamepads exist in the session simultaneously**, so every input event from instance A is invisible to B and both write to the focused window — i.e. two clients controlling one desktop with double devices. Not fixable by config. |
| Audio sink | Each process has its own `audio_ctx_t` singleton and will call `set_sink()` on the same PulseAudio/PipeWire default (`src/audio.cpp:219-224`, `:335-350`) → they will ping-pong the default sink and restore each other's "restore_sink" state. Also two `null` sinks named the same. |
| Display | Both call `display_device::configure_display` for the same `output_name` (`src/display_device.cpp:952`) and both persist/revert into the *same* `display_device.state` file → revert storms. |

Verdict: **Option B works for "two independent hosts on two port bases"** (that is effectively what a second
Sunshine package does), but it does **not** give two clients a sane shared desktop: input and audio are duplicated
and display config fights. It is a shipping workaround, not the fork design.

---

## 2. What a Moonlight client sends at launch/resume

### 2.1 `/launch` and `/resume` query parameters (GameStream HTTPS)

Parsed by `make_launch_session(bool host_audio, const args_t &args)` — `src/nvhttp.cpp:487-549`:

| Param | Consumed at | Type | Meaning / notes |
|---|---|---|---|
| `rikey` | `nvhttp.cpp:492` | hex string → 16 B | AES-GCM key for encrypted RTSP. Required (400 if absent, `:1402-1408`). |
| `rikeyid` | `nvhttp.cpp:545` | int, big-endian into first 4 B of IV | IV prefix. Required. |
| `mode` | `nvhttp.cpp:496-510` | `WxHxFPS` string | **Stream** resolution+fps. Split on `'x'`; `atoi`. Default `0x0x0`. |
| `uniqueid` | `nvhttp.cpp:516` | string | Client UUID (used as input-session key when no cert, `stream.cpp:2398`). Default `unknown`. |
| `appid` | `nvhttp.cpp:517` | int | Required for `/launch` (`:1404`). |
| `sops` | `nvhttp.cpp:518` | 0/1 | Enable "optimize game settings" hook. |
| `surroundAudioInfo` | `nvhttp.cpp:519` | int, low 16 bits = channel count, upper = mask | Default 196610 (0x00030002 = 2ch, mask 3). Drives `SUNSHINE_CLIENT_AUDIO_CONFIGURATION` (`process.cpp:244-255`). |
| `surroundParams` | `nvhttp.cpp:520` | string `CnMm` + mapping digits | Custom Opus mapping; validated at `rtsp.cpp:1190-1213`. |
| `continuousAudio` | `nvhttp.cpp:521` | 0/1 | `audio::config_t::CONTINUOUS_AUDIO` (`rtsp.cpp:1215-1218`). |
| `gcmap` | `nvhttp.cpp:522` | int bitmask | Gamepad-to-player mapping. |
| `hdrMode` | `nvhttp.cpp:523` | 0/1 | Request HDR. |
| `corever` | `nvhttp.cpp:526-533` | int | `>=1` ⇒ encrypted RTSP (`rtspenc://`). |
| `localAudioPlayMode` | `nvhttp.cpp:1425`, `:1539` | 0/1 | Host-audio (play on host speakers). On `/resume` it is only honoured when there are no active sessions (`:1537-1540`). |
| `clientcert` | `nvhttp.cpp:1012` (pairing only) | hex | Pairing, not launch. |
| `devicename` | `nvhttp.cpp:1014` | string | Pairing request. Gives `client_name` for prep env. |

Not present anywhere in Sunshine or Apollo: **`clientname`, `additionalStates`, any native-display size, any
scale factor.** Verified by `grep -rn "additionalStates\|clientname" src/` (both trees, zero hits). Unknown query
params are simply ignored — `make_launch_session` only reads the keys above. Client name arrives via the TLS
client certificate (`last_verified_client_name`, `src/nvhttp.cpp:535-536`), not via a query param.

**Does anything carry native display resolution or scale? No.** The only geometry the client sends is the
requested *stream* mode (`mode=`). Apollo adds a non-standard `scaleFactor` param (§7). Sunshine has no field
for "my panel is 2880x1800" — a fork that wants native-resolution rendering must add one (or infer from
`mode` + a config override).

### 2.2 RTSP ANNOUNCE (`a=` SDP attributes) — `src/rtsp.cpp:1029-1300`

Defaults injected when absent: `encoderCscMode=0`, `bitStreamFormat=0`, `dynamicRangeMode=0`,
`x-nv-aqos.packetDuration=5`, `useReliableUdp=1`, `fec.minRequiredFecPackets=0`,
`x-nv-general.featureFlags=135`, `x-ml-general.featureFlags=0`,
`x-nv-vqos[0].qosTrafficType=5`, `x-nv-aqos.qosTrafficType=4`, `configuredBitrateKbps=0`,
`x-ss-general.encryptionEnabled=0`, `x-ss-video[0].chromaSamplingType=0`, `x-ss-video[0].intraRefresh=0`,
`clientRefreshRateX100=0` — `src/rtsp.cpp:1089-1104`.

| Attribute | Line | Maps to |
|---|---|---|
| `x-nv-video[0].clientViewportWd` | `1147` | `config.monitor.width` (then capped by `config::cap_stream_resolution`, `:1152`) |
| `x-nv-video[0].clientViewportHt` | `1148` | `config.monitor.height` |
| `x-nv-video[0].maxFPS` | `1153` | `monitor.framerate` |
| `x-nv-video[0].clientRefreshRateX100` | `1154` | `monitor.framerateX100`; discarded unless within 1 % of `maxFPS` (`:1156-1163`) |
| `x-nv-vqos[0].bw.maximumBitrateKbps` | `1165` | `monitor.bitrate` (overridden by `configuredBitrateKbps` math at `:1219-1243`) |
| `x-nv-video[0].videoEncoderSlicesPerFrame` | `1166` | `monitor.slicesPerFrame` |
| `x-nv-video[0].maxNumReferenceFrames` | `1167` | `monitor.numRefFrames` |
| `x-nv-video[0].encoderCscMode` | `1168` | `monitor.encoderCscMode` (bit 0 = limited range) |
| `x-nv-vqos[0].bitStreamFormat` | `1169` | `monitor.videoFormat` (0 H.264, 1 HEVC, 2 AV1, 0x10 MPEG-2, 0x100 H.263+) |
| `x-nv-video[0].dynamicRangeMode` | `1170` | `monitor.dynamicRange` (0 SDR, 1 HDR10, 2 HLG?) |
| `x-ss-video[0].chromaSamplingType` | `1171` | YUV 4:2:0 / 4:4:4 |
| `x-ss-video[0].intraRefresh` | `1172` | intra-refresh instead of IDR |
| `x-ml-video.configuredBitrateKbps` | `1173`, recompute `:1219-1243` | authoritative bitrate (FEC + audio subtracted) |
| `x-nv-video[0].packetSize` | `1118` | RTP payload size, clamped to config (`:1125-1145`) |
| `x-nv-audio.surround.numChannels` / `.channelMask` / `.AudioQuality` | `1110-1115` | audio config; 2-ch quality is inferred from the `Host:` header being `0.0.0.0` (`:1183-1188`) |
| `x-nv-aqos.packetDuration` | `1112` | Opus frame duration |
| `x-nv-general.useReliableUdp` | `1114` | control protocol type |
| `x-nv-general.featureFlags` | `1127` (bit 0x20) | legacy audio-encryption flag |
| `x-ss-general.encryptionEnabled` | `1123` | `SS_ENC_VIDEO`/`SS_ENC_AUDIO` bits |
| `x-ml-general.featureFlags` | `1119` | `ML_FF_SESSION_ID_V1` etc.; used to route the control stream (`stream.cpp:690-705`) |
| `x-nv-vqos[0].qosTrafficType`, `x-nv-aqos.qosTrafficType` | `1120-1121` | DSCP classes |
| `x-nv-vqos[0].fec.minRequiredFecPackets` | `1113` | FEC |
| `s=` (session name) | `1075-1077` | parsed into `client`, otherwise unused |

`SETUP` carries no client geometry; it only names the channel (`stream=audio|video|control` in the target URL)
and receives `server_port=<base+offset>`, `Session: DEADBEEFCAFE;timeout=90`, plus
`X-SS-Ping-Payload` or `X-SS-Connect-Data` — `src/rtsp.cpp:980-1012`.

---

## 3. Prep/undo command environment

### 3.1 Environment variables

Set on `proc_t::_env` in `execute()` — `src/process.cpp:234-256` — and inherited by **prep commands, detached
commands and the app itself** (all launched with `_env`, e.g. `src/process.cpp:292, 305, 322`):

| Variable | Line |
|---|---|
| `SUNSHINE_APP_ID` | `process.cpp:234` |
| `SUNSHINE_APP_NAME` | `:235` |
| `SUNSHINE_CLIENT_NAME` | `:236` |
| `SUNSHINE_CLIENT_WIDTH` | `:237` |
| `SUNSHINE_CLIENT_HEIGHT` | `:238` |
| `SUNSHINE_CLIENT_FPS` | `:239` |
| `SUNSHINE_CLIENT_HDR` (`true`/`false`) | `:240` |
| `SUNSHINE_CLIENT_GCMAP` | `:241` |
| `SUNSHINE_CLIENT_HOST_AUDIO` | `:242` |
| `SUNSHINE_CLIENT_ENABLE_SOPS` | `:243` |
| `SUNSHINE_CLIENT_AUDIO_CONFIGURATION` (`2.0`/`5.1`/`7.1`) | `:244-255` |
| `SUNSHINE_CLIENT_AUDIO_SURROUND_PARAMS` | `:256` |

Width/height are **post-cap** values: `make_launch_session` calls `config::cap_stream_resolution()` before
anything else (`src/nvhttp.cpp:515`), so prep scripts see the resolution Sunshine will actually encode, not the
raw client request. There is **no** variable for display name, encoder, codec, bitrate, HDR metadata, client
uniqueid, or session id — a fork adding per-session prep needs at least `SUNSHINE_CLIENT_UNIQUE_ID`,
`SUNSHINE_DISPLAY_NAME`, `SUNSHINE_SESSION_ID`.

### 3.2 Known issues

**(a) `child.wait()` with no timeout.** `wait_for_prep_command()` does a blocking `child.wait(ec)` with no
deadline — `src/process.cpp:202` (helper at `:190`, called at `:294`). A prep command that hangs blocks the
`/launch` HTTPS handler forever; Moonlight times out but Sunshine keeps the launch in flight, and because
`proc_t` has no mutex (`src/process.h` has no lock member), a later launch/session-stop can run concurrently.
Undo has the same problem, worse: `child.wait();` with no error_code and no timeout — `src/process.cpp:397`
(inside the undo loop `:379-408`).

**(b) Undo ordering vs. the next session's prep.** Undo runs inside `terminate()` (`src/process.cpp:371-408`)
which is invoked (i) from `execute()` *before* the new app's `_app`/`_app_prep_it`/`_env` are set
(`:215-232` → `:216`), and (ii) from the **session-stop thread** when the last session ends
(`src/stream.cpp:2324-2333`). Both paths mutate the same unlocked singleton. Therefore:
* Undo of app A is ordered before prep of app B *on the launch path*, which is correct;
* but if the last session tears down while a new `/launch` is already inside `execute()`, two `terminate()`
  calls and one prep can interleave: app B's `do_cmd` can run **before** app A's `undo_cmd`, i.e. a
  display-resolution script applies the new mode and is then reverted by the previous session's undo.
* `_app_prep_it` is a mutable iterator into `_app.prep_cmds` (`:224-227`, undo walks it backwards `:379`), so a
  concurrent `_app` reassignment makes the undo iterate the *wrong* list.
* `update_apps_and_env()` deliberately copies stale `SUNSHINE_APP_*`/`SUNSHINE_CLIENT_*` into the fresh env while
  an app is running (`:447-457`), so a reloaded `apps.json` keeps the *old* client's width/height.
* Undo commands receive the *ending* session's env (good) but no session identity, so with N sessions a
  per-client undo cannot tell which client just left.

**(c) Ordering flags.** There is no "legacy ordering" toggle upstream; Apollo added
`enable_legacy_ordering` per client (see §7). Upstream always runs app-prep in list order, undo in reverse.

---

## 4. HTTP API, auth, events, stats

### 4.1 Endpoints (Web UI server, `port + 1`)

All registered in `start()` — `src/confighttp.cpp:2575-2613`:

```
GET  /  /pin  /apps  /config  /password  /welcome  /login  /logout  /troubleshooting   (pages, no auth)
GET  /api/browse            /api/apps            /api/clients/list      /api/config
GET  /api/configLocale      /api/covers/{id}     /api/csrf-token        /api/pin
GET  /api/logs              /api/permissions     /api/virtual-input/license
GET  /api/virtual-input/status
POST /api/apps   /api/apps/close   /api/clients/unpair   /api/clients/unpair-all
POST /api/clients/update   /api/config   /api/covers/upload   /api/password
POST /api/pin   /api/reset-display-device-persistence   /api/reset-portal-token
POST /api/restart   /api/permissions/request   /api/virtual-input/license
DELETE /api/apps/{id}   /api/pin
GET  /images/sunshine.ico  /images/logo-sunshine-45.png  /assets/...
```

GameStream side (HTTPS `base-5`, HTTP `base+0`) — `src/nvhttp.cpp:1739-1760`:
`/serverinfo`, `/pair`, `/unpair`, `/applist`, `/appasset`, `/launch`, `/resume`, `/cancel`.

### 4.2 Auth

* Web UI: HTTP Basic against `sunshine.conf` credentials (`authenticate()`, `src/confighttp.cpp:648-760`), plus a
  CSRF token for every mutating call (`validate_csrf_token`, `:849-906`; token issue `:1056-1075`). Localhost
  origins are allow-listed via `csrf_allowed_origins` (`src/config.cpp:1938-1942`).
* GameStream: mutual TLS — `verify_peer | verify_fail_if_no_peer_cert | verify_client_once`
  (`src/nvhttp.cpp:97`), cert must be in `sunshine_state.json` (`authorize_client_certificate`,
  `src/nvhttp.cpp:1917-1925`). No bearer tokens.

### 4.3 Events / webhooks / SSE

**None.** `grep -rn "event-stream|websocket|sse"` over `confighttp.cpp`/`httpcommon.cpp` returns nothing; every
handler writes one response and sets `close_connection_after_response = true` (e.g. `src/nvhttp.cpp:986, 1096,
1320`). The only "event" mechanism in the process is the in-memory mailbox/event bus
(`safe::event_t`, `src/thread_safe.h:27-160`) — process-internal only.

**Best minimal place for a local event stream.** Two candidate hook sets:

* *Session lifecycle*: `stream::session::start()` (`src/stream.cpp:2345`, increments `running_sessions` at
  `:2377`) and `join()` (decrements at `:2320`) already mark exactly the events we want
  (start/stop, and first/last). Client connect is `rtsp_server::insert` (`src/rtsp.cpp:665-672`).
  Pairing success is `complete_pairing` (`src/nvhttp.cpp:583`) / `add_client` (`src/nvhttp.cpp:1894`).
* *Stats*: nothing is counted; see §4.4.

Recommended shape (smallest diff, zero risk to the streaming path):

1. New `src/events.cpp` + `events.h` (~120 LOC) exposing
   `events::emit(kind, nlohmann::json)` backed by a `safe::sync_t<std::vector<std::weak_ptr<subscriber>>>`, i.e.
   the same primitives already used everywhere (`thread_safe.h`).
2. A dedicated plain-TCP/HTTP listener on `config::sunshine.port + 2` (new key `events_port`) implemented with
   a raw `boost::asio` acceptor, emitting `newline-delimited JSON` per subscriber — **do not** try to do SSE
   through SimpleWeb: all handlers are one-shot `response->write(...)` + `close_connection_after_response`, and
   there is no chunked-transfer helper in the tree. ~150 LOC.
3. Emit at exactly 6 call sites: `rtsp.cpp:665` (client connected), `stream.cpp:2377` (session start),
   `stream.cpp:2320` (session stop), `nvhttp.cpp:583` `complete_pairing` (paired), `process.cpp:329` (app started),
   `process.cpp:371` (app stopped). Diff: ~10 lines in existing files.

Alternative with a marginally smaller diff but worse semantics: long-poll `GET /api/events?since=N` inside
`confighttp.cpp` (ring buffer of 256 events, 25 s hold), ~90 LOC in one file, requires no new socket and inherits
Basic auth + CSRF automatically. Acceptable for a panel, not for real-time encoder stats.

### 4.4 What stats exist internally

There is **no stats API and no counters** — only periodic log lines driven by
`logging::min_max_avg_periodic_logger` (`src/logging.h:180-245`):

| Metric | Where produced |
|---|---|
| Frame processing latency (`now - packet->frame_timestamp`, ms) | `src/stream.cpp:1673-1681` (logger declared `:1619`) |
| Network `send_batch()` latency | `src/stream.cpp:1621`, `:1870-1890` |
| FEC block latency | `src/stream.cpp:1622`, `:1781-1784` |
| Whole-frame network latency | `src/stream.cpp:1623`, `:1903` |
| Per-frame capture timestamp | `platf::img_t::frame_timestamp` → `packet->frame_timestamp` (`src/video.cpp:2133, 2167, 2196`) |
| Frame processing latency reported *to the client* | `RTP_PACKET.frame_processing_latency` (`src/stream.cpp:111-113`, set `:1678-1682`) |
| Client-reported loss stats (count, interval, last good frame) | `IDX_LOSS_STATS` handler `src/stream.cpp:1206-1220` — logged only, never stored |
| Dropped/late frames | not tracked; `platf::capture_e::timeout/reinit` just loop (`src/video.cpp:2022-2026`) |
| Encoder name/bitrate/fps actually used | in the session `config` only (`stream::session_t::config`, `src/stream.cpp:501`) |

So a stats API needs new counters, not new plumbing: add `std::atomic<uint64_t> frames_captured/encoded/sent,
frames_dropped, bytes_sent` to `stream::session_t` (`src/stream.cpp:500`) and increment at
`video.cpp:2808` (per encode), `stream.cpp:1890` (per send batch), `stream.cpp:1678` (latency). ~60 LOC +
a `GET /api/sessions` handler reading the `_session_slots` set (already reachable via `rtsp_stream::session_count()`,
`src/rtsp.cpp:722`).

---

## 5. Linux capture backends in this tree

`src/platform/linux/` contains: `kmsgrab.cpp`, `wlgrab.cpp` (wlroots `zwlr_export_dmabuf`/screencopy),
`portalgrab.cpp` (XDG Desktop Portal + PipeWire), `kwingrab.cpp` (**new**: KWin `zkde_screencast_unstable_v1`),
`x11grab.cpp`, plus `cuda/cuda_gl/vaapi/vulkan_encode` encoders. Selection order is in
`src/platform/linux/misc.cpp:1326-1360` (`display_names`) and `:1379-1425` (`display`), guarded by
`verify_wl()` `:1212`, `verify_kms()` `:1221`, `verify_portal()` `:1273`, `verify_kwin()` `:1318`.

| Backend | Exists | Selected by | Name→output mapping | Miss behaviour |
|---|---|---|---|---|
| kmsgrab | yes | capture source `kms` | `enumeration.display_index(display_name)`, names like `"DP-1"`, `"HDMI-A-1"` built from connector type+index (`src/platform/linux/kmsgrab.cpp:2232-2243`) | **falls back to first output**, logs a warning: `"Couldn't map '<name>' to a kmsgrab monitor. Falling back to the first output."` — `kmsgrab.cpp:1104-1108` (then `index.value_or(0)`) |
| wlgrab | yes | `wlr` | xdg_output `name` first, then numeric index for backward compat — `wlgrab.cpp:395-415` | **silently falls back to `monitors[0]`** (`auto monitor = interface.monitors[0].get();` `:393`, overwritten only on a match) |
| portalgrab | yes | `portal` | `match_display_name()` on `"<monitor_name>"` / position (`portalgrab.cpp:335-352`) | **falls back to first stream**: `"[portalgrab] Using first available stream as no matching stream was found for: '<name>'"` — `portalgrab.cpp:1145-1156` |
| kwingrab | yes (KWin 6, `SUNSHINE_BUILD_KWIN`) | `kwin` | `zkde_screencast_unstable_v1_stream_output` on the `wl_output` whose `name` matches (`kwingrab.cpp:402-425`), ordered via `kde_output_order_v1` (`:367-381`, `:516-536`) | **falls back to first `wl_output`** (`kwingrab.cpp:418-424`) |
| x11grab | yes | `x11` | XRandR output name | falls back to first |

For the owner's stack (Plasma 6 Wayland, Arc iGPU, VAAPI) `kwin` is the correct source and is present in this
tree; `portal` is the fallback that pops a picker dialog. `kwin` needs the `zkde_screencast` protocol plus the
permission desktop file (see the error text at `kwingrab.cpp:430-442`,
`KWIN_WAYLAND_NO_PERMISSION_CHECKS=1` escape hatch).

**Strict capture-target-by-name** is therefore a ~15-line change: in each `init()`, return `-1` instead of
falling through when `display_name` is non-empty and unmatched (`kmsgrab.cpp:1104`, `wlgrab.cpp:399-416`,
`portalgrab.cpp:1151`, `kwingrab.cpp:418`). Behaviour risk: existing configs with stale names start failing with
"no display" instead of silently streaming the wrong screen — which is exactly what a multi-target fork wants.

---

## 6. Live config reload

**Nothing reloads.** `config::apply_config()` runs once from `config::parse()` at startup
(`src/config.cpp:2103-2114`), populating the global `config::sunshine` / `config::video` / `config::audio` /
`config::stream` structs. `/api/config` POST only *writes the file* —
`file_handler::write_file(config::sunshine.config_file.c_str(), ...)` at `src/confighttp.cpp:1655` — and returns
`{"status": true}`; there is no re-parse, no diff, no signal. The UI's "Save" is followed by an explicit
`/api/restart` (`src/confighttp.cpp:2093-2108` → `platf::restart()`).

What is read *per session* (so a value change would take effect at the next launch if it were re-read — it is not,
because the struct in memory is stale): encoder probing and codec selection
(`video::probe_encoders()` on every launch, `src/video.cpp:3662`), audio channel config (`src/audio.cpp:195-230`),
capture resolution cap (`src/config.cpp` `cap_stream_resolution`), prep env (`src/process.cpp:234`).

Settings that are **structurally** restart-only: `port`, `address_family` (bound at startup,
`src/rtsp.cpp:1333`, `src/stream.cpp:2045-2087`), `output_name`/capture source (probed at startup),
`encoder`/`adapter_name`, `audio.sink`, `system_tray`, `upnp`, `dd.*` (display-device manager is constructed once,
`src/main.cpp:294`). Practically: **treat every setting as restart-required**, which is what the UI does.

For the fork: a reload path would need `config::apply_config` to be idempotent + a "changed keys" diff + explicit
"requires restart" tagging per key (the `/api/config` handler is the natural place to report it). ~M effort.

---

## 7. Apollo — virtual display, per-client config, permissions

> All file paths in §7 are in `/root/projects/apollo-src` unless prefixed with `sunshine:`.

### 7.1 Virtual display (Windows only)

`src/platform/windows/virtual_display.cpp` (1197 lines) talks to the **SudoVDA** driver via IOCTL
(`HANDLE SUDOVDA_DRIVER_HANDLE`, `virtual_display.cpp:24`; API in `virtual_display.h:26-45`:
`createVirtualDisplay`, `removeVirtualDisplay(GUID)`, `changeDisplaySettings{,2}`,
`setPrimaryDisplay`, `get/setDisplayHDRByName`, `setRenderAdapterByName`,
`DRIVER_STATUS openVDisplayDevice()`).

Per-session lifecycle in `proc_t::execute()` — `src/process.cpp:236-345`, all inside `#ifdef _WIN32`:

1. Pick a stable **GUID per client/app** — `launch_session->unique_id`, or app uuid XOR client uuid when
   `per_client_app_identity` (`process.cpp:262-286`), then `memcpy(&launch_session->display_guid, ...)`
   (`:279`).
2. `VDISPLAY::createVirtualDisplay(uuid, name, w, h, fps*1000 [*2 if double_refreshrate], guid)`
   (`process.cpp:290-302`), then `changeDisplaySettings(...)` and optional
   `changeDisplaySettings2(..., isolated=true)` (`:307-317`).
3. **Retarget the global**: `config::video.output_name = display_device::map_display_name(display_name)`
   (`process.cpp:325-327`), with a fail_guard that restores `initial_display` (`:216-224`).
4. On teardown `VDISPLAY::removeVirtualDisplay(display_guid)` (`process.cpp:761`).

That is the whole "native vdisplay hook" pattern: **create a display, redirect the single global
`output_name` at it for the lifetime of the launch, remove it afterwards.** Portable parts: the GUID derivation,
the `output_name` swap, the fail_guard restore. Non-portable: everything that talks to SudoVDA/`DEVMODE`/DXGI.
Linux has no equivalent in either tree — `src/display_device.cpp` only *configures existing* outputs
(`:952`, `:970`); there is no create-output path.

### 7.2 Per-client config

`crypto::named_cert_t` — `src/crypto.h:99-111` — carries, per paired client:
`name`, `uuid`, `cert`, **`display_mode`** (`"1920x1080x59.94"`), `do_cmds`, `undo_cmds`, `perm`,
`enable_legacy_ordering`, `allow_client_commands`, **`always_use_virtual_display`**.
Serialized in `src/nvhttp.cpp:250-254, 325-352, 1024-1030`; edited via
`POST /api/clients/update` (`src/confighttp.cpp:881-930`, body documented at `:884-893`).

At launch: `display_mode` overrides the client's `mode=` (`src/nvhttp.cpp:417-424`); `scaleFactor` from the
client (`nvhttp.cpp:463`) is applied to the app by `process.cpp:199-213` (render at
`scale w×h`, encode at client `w×h` — the one existing "render larger than stream" mechanism);
`do_cmds`/`undo_cmds` are copied into the launch session (`nvhttp.cpp:465-466`) and executed per **session**
in `stream.cpp:2126-2144` (do) / `:2050-2072` (undo), on detached threads, using
`proc::proc.get_env()` and `child.detach()` — i.e. **fire-and-forget, no ordering guarantee, no output capture**.

### 7.3 Permissions

`crypto::PERM` bitmask — `src/crypto.h:45-74`:
`input_controller|input_touch|input_pen|input_mouse|input_kbd` / `clipboard_set|clipboard_read|file_upload|
file_dwnload|server_cmd` / `list|view|launch`; `_default = view|list` (`:72`); first paired device gets `_all`.
Enforced in `nvhttp.cpp` at: `serverinfo` permission echo `:928-943`, `applist` `:1134-1139`,
`launch` `:1188-1192`, `resume` `:1362-1366`, `cancel` `:1473-1477`, app asset `:1506`, clipboard `:1535/1583`.
`!_allow_view` triggers a disconnect on permission update (comment at `crypto.h:68`).

### 7.4 Apollo's multi-session model (worth copying)

Not true N-session — "one app, N viewers":

* `/launch` with `appid == current_appid` (or matching app uuid) is treated as **resume/join** instead of a
  rejection (`src/nvhttp.cpp:1270-1296`), and display is configured only `if (no_active_sessions && !virtual_display)`
  (`:1285-1297`) — same first-wins rule as upstream.
* `is_input_only` launches a session with no video (`:1256-1268`, `proc::proc.launch_input_only()`).
* The single pending `launch_event` bug is **still there** (`src/rtsp.cpp:492-511`, `520-528`) — Apollo did not
  fix the handshake slot; it only relaxed admission. Both trees therefore have the same latent race if two
  clients launch within one ping-timeout window.

---

## 8. Fork feature candidates — files, size, risk

| Candidate | Files touched | Size | Upstream merge conflict risk | Moonlight compat risk |
|---|---|---|---|---|
| **Events API** (NDJSON on `base+2`, or long-poll `/api/events`) | `src/events.{h,cpp}` (new), `confighttp.cpp` (route+auth), `main.cpp` (start/stop), emit calls in `rtsp.cpp:665`, `stream.cpp:2320/2377`, `nvhttp.cpp:583`, `process.cpp:329/371`, `config.cpp` (new key) | **S** (~250 LOC, ~10 lines in existing files) | Low — additive file + 6 one-line emits; `confighttp.cpp` route table churn is the only hotspot | None (clients never see it) |
| **Per-client profiles** (like Apollo's `named_cert_t` extras) | `crypto.h` (fields), `nvhttp.cpp` (serialize/parse 3 sites), `confighttp.cpp` (`/api/clients/update` body), `rtsp.h` (launch_session fields) | **S/M** (~200 LOC, but touches the state-file schema → migration code) | **High** — Apollo/upstream both edit the same 3 serialize blocks; schema drift breaks pairing state | None (fields are optional; old clients just don't set them) |
| **Native vdisplay hook** (Linux) | no portable base exists. Would need `display_device` create-output backend (KWin has no "create virtual output" public API; would be gamescope/`krfb-virtualmonitor`-style external tool) + `process.cpp` hook + `video.cpp` `output_name` override | **L** (new backend, 500+ LOC, external dependency) | Low conflict (new file) but high maintenance; depends on a non-upstream component | Medium — if the created output's name/mode is wrong, the first frame fails and Moonlight shows a 503 |
| **Multi-session** | `nvhttp.cpp` admission (`:1416`), `rtsp.cpp` multi-slot `launch_event` (`:564-612`), `rtsp.h` (session map), `video.{h,cpp}` per-session `output_name` in `config_t` (`video.h:50`) + `reset_display` sites (`video.cpp:3014, 3385`), `audio.cpp` sink policy (`:219`), `stream.cpp` counters | **M** (250–400 LOC) | **High** — `rtsp.cpp`/`nvhttp.cpp` are the two most actively churned files upstream (the `_session_slots` refactor landed inside the 2026-11 window); expect manual rebases every release | **Medium** — Moonlight has no "join session" UI for a second launch; it will show "host busy" unless the client sends `/resume`. A fork that wants this must also ship a Moonlight patch or accept resume-only joins |
| **Stats API** | `stream.cpp` (counters in `session_t` + increments), `confighttp.cpp` (`GET /api/sessions`), `rtsp.cpp` (enumerate slots) | **S** (~150 LOC) | Low — additive endpoint; counters live in a struct upstream also edits (`session_t`) | None |
| **Prep timeout** | `process.cpp` only: `wait_for_prep_command` (`:190-212`) → `wait_for(timeout)` + `terminate`, undo loop (`:397`) same, new config keys `prep_timeout`/`undo_timeout`, error path returns 503-ish to `/launch` | **S** (~80 LOC, one file + 2 config keys) | **Low** — `process.cpp` is stable | Low/positive: converts a hang into a clean "failed to start" |
| **Capture-target-by-name strict** | `kmsgrab.cpp:1104`, `wlgrab.cpp:399-416`, `portalgrab.cpp:1151`, `kwingrab.cpp:418`, new config flag | **S** (~40 LOC) | Low (4 small hunks, but all four backends are rewritten often) | None by itself; changes failure mode from "wrong screen" to "no display" |

Recommended order for the fork (value ÷ risk): **prep timeout → stats API → events API → capture-target strict →
per-client profiles → multi-session → vdisplay**. The first four are all `S` and mostly additive; multi-session is
the only `M` with `High` merge risk and it is *also* the one Moonlight cannot drive without a client-side change.

---

## 9. Facts worth pinning in the fork's README

* One process = one app, N viewers maximum, and N is currently limited by three unrelated things
  (admission, handshake slot, display config) — not by the transport.
* Ports are `base+0/+1/-5/+9/+10/+11/+21`; `base` default 47989.
* There is no Linux virtual display and no "create output" API in `display_device`.
* There is no event/webhook/SSE surface and no stats counters — both must be added.
* Nothing reloads without a restart, including `/api/config`.
* `SUNSHINE_CLIENT_*` is the only prep-command contract, and it has no session id, display name, or codec.
* Capture backends all *silently* fall back to output #0 on a name miss. That is the single most dangerous
  behaviour for a multi-target design.
