# P5 — Demand research: what Sunshine / Moonlight users actually ask for

Research date: 2026-12-06. All counts are as returned by the GitHub REST API on that date
(`reactions.total_count` includes 👍 and all other reaction types; `comments` is the issue
comment count, not counting the body).

## 0. Repo identity check (prerequisite)

| Claim | Result |
|---|---|
| `LizardByte/Sunshine` still canonical? | **No.** `GET /repos/LizardByte/Sunshine` → `301` to repository id `438803890`. |
| Canonical repo | `SunshineStream/Sunshine`, 44,439 stars, 2,522 forks, 187 open issues, last push 2026-12-05. |
| Old URLs | Still redirect (301), so scripts keep working, but new links should use `SunshineStream/Sunshine`. |

Canonical link base for this document: `https://github.com/SunshineStream/Sunshine/issues/<n>`.

## 1. Method and its limits

Sources queried:

* GitHub search/issues REST API: `repo:SunshineStream/Sunshine`, sorted by reactions and by
  comments, plus keyword searches (`virtual display`, `headless`, `multiple clients`,
  `per-client`, `touch`, `clipboard`, `HDR`, `microphone`, `webhook|API`, `second monitor|tablet`).
* GitHub pulls API for all 76 open PRs, plus merge state of specific closed PRs.
* `moonlight-qt`, `moonlight-ios`, `moonlight-android` issue search sorted by reactions.
* `ClassicOldSong/Apollo`, `Nonary/Vibepollo`, `ClassicOldSong/moonlight-android` (Artemis).
* bugs.kde.org REST (`product=kwin`, `product=krfb`, summary searches).
* `moonlight-common-c` `src/Limelight.h` (protocol surface, read directly).
* Hacker News Algolia search.

**Failed fetches — reported, not papered over:**

* **Reddit is unreachable from this host.** `old.reddit.com/...json`, `www.reddit.com/...json`,
  a Googlebot UA, `r.jina.ai` proxy and DuckDuckGo/Bing HTML all returned `403` /
  "blocked due to a network policy" / empty result pages. The r/MoonlightStreaming,
  r/linux_gaming and r/kde queries in the brief **could not be run**. No Reddit numbers appear
  anywhere in this document; nothing was estimated.
* Hacker News has no meaningful discussion volume for this niche (best match: one 2016
  "Moonlight Game Streaming" submission, 1 point). Not used as evidence.

So demand evidence below is GitHub + KDE Bugzilla only. That biases toward *developer-visible*
demand (people who file), and under-counts the "iPad as a second screen" consumer audience that
lives on Reddit/YouTube. Treat absolute counts as a lower bound.

## 2. Top issues by reactions (open + closed)

| # | Title | State | Reactions | Comments | Opened | Read |
|---|---|---|---|---|---|---|
| [2955](https://github.com/SunshineStream/Sunshine/issues/2955) | Can't stream a headless monitor created with Hyprland | closed | **45** | 26 | 2024-08-03 | Highest-reaction issue in the repo. `Unknown Monitor connector type [HEADLESS]`. |
| [3327](https://github.com/SunshineStream/Sunshine/issues/3327) | migrate from kmsgrab | closed | 22 | 19 | 2024-10-24 | Capture-stack modernization. |
| [4314](https://github.com/SunshineStream/Sunshine/issues/4314) | Rendering artifact on VA-API HEVC AMD Linux | closed | 20 | 40 | 2025-09-30 | Encode quality bug, not a feature. |
| [2250](https://github.com/SunshineStream/Sunshine/issues/2250) | KMS + Headless + Nvidia: `Unknown Monitor connector type [Meta]` | **open** | 16 | **56** | 2024-03-13 | Oldest still-open headless blocker, labelled `help wanted`. |
| [4950](https://github.com/SunshineStream/Sunshine/issues/4950) | (Linux) `audio_sink` should not change your default audio output | open | 13 | 5 | 2026-04-04 | Audio routing regression class. |
| [3860](https://github.com/SunshineStream/Sunshine/issues/3860) | Bazzite: No Steam Overlay in Gamescope Gamemode | open | 13 | 21 | 2025-05-08 | Immutable-distro / gamescope. |
| [3696](https://github.com/SunshineStream/Sunshine/issues/3696) | Mouse/Stylus/Touch input lands on wrong monitor (Linux, multi-monitor) | closed | 9 | 35 | 2025-03-01 | Directly a tablet-as-display problem. |
| [221](https://github.com/SunshineStream/Sunshine/issues/221) | Sunshine reads incorrect monitor index | closed | 9 | 46 | 2022-06-22 | Four years of the same class of bug. |
| [3953](https://github.com/SunshineStream/Sunshine/issues/3953) | Flatpak does not work on KDE Wayland | closed | 9 | 26 | 2025-06-08 | Packaging/capture interaction. |
| [3203](https://github.com/SunshineStream/Sunshine/issues/3203) | Portrait screens in landscape orientation seen as portrait with KMS | **open** | 8 | **48** | 2024-09-19 | Rotation handling; exactly the iPad-portrait case. |
| [93](https://github.com/SunshineStream/Sunshine/issues/93) | KDE Plasma Wayland: mouse cursor is not visible | closed | 8 | **101** | 2022-03-12 | Most-commented KDE issue in the repo. |

Reaction counts repo-wide are small: after the top ~10 issues everything is ≤8. Sunshine users
react rarely; comment counts and duplicate reports are the better demand signal.

## 3. Top issues by comment count (what people argue about)

| # | Title | State | Comments | Opened | Note |
|---|---|---|---|---|---|
| [2149](https://github.com/SunshineStream/Sunshine/issues/2149) | Add capture using WinRT Windows.Graphics.Capture API | closed | 92 | 2024-02-18 | Windows capture stack; PR-scale work. |
| [4603](https://github.com/SunshineStream/Sunshine/issues/4603) | feat(linux): Add Vulkan video encoder | closed | 84 | 2026-01-19 | Linux encode future. |
| [3180](https://github.com/SunshineStream/Sunshine/issues/3180) | macOS compilation failures | closed | 111 | 2024-09-13 | Not our platform. |
| [93](https://github.com/SunshineStream/Sunshine/issues/93) | KDE Plasma Wayland cursor invisible | closed | 101 | 2022-03-12 | **KDE-specific, cursor capture.** |
| [2032](https://github.com/SunshineStream/Sunshine/issues/2032) | Add new API to modify display devices for Windows | closed | 72 | 2024-01-17 | Predecessor of the display-config feature. |
| [2606](https://github.com/SunshineStream/Sunshine/issues/2606) | feat(input/linux): support more virtual input devices | closed | 58 | 2024-05-29 | inputtino expansion — pen/touch neighbours. |
| [5009](https://github.com/SunshineStream/Sunshine/pull/5009) | feat(capture/linux): KWin direct screencast capture | **merged 2026-05-05** | 43 | 2026-04-16 | Sunshine now speaks the KWin screencast protocol without the portal. Big for us. |
| [4931](https://github.com/SunshineStream/Sunshine/issues/4931) | xdgportal: expose pipewire streams as separate screens | closed | 55 | 2026-03-31 | Multi-output capture selection. |
| [3441](https://github.com/SunshineStream/Sunshine/pull/3441) | feat(display): configure display device from user config | **merged 2025-01-08** | 51 | 2024-12-11 | Per-app / per-client display selection groundwork. |
| [3203](https://github.com/SunshineStream/Sunshine/issues/3203) | Portrait screens seen as portrait with KMS | open | 48 | 2024-09-19 | Rotation. |
| [5917](https://github.com/SunshineStream/Sunshine/issues/5917) | feat(audio): optional Dolby Digital (AC-3/E-AC-3) output | open | 40 | 2026-10-13 | Surround for TV clients. |

## 4. Theme-by-theme findings

### 4.1 Virtual display / headless on Linux — the core gap

This is the single loudest cluster, and it is *still unsolved upstream on Linux*.

* [#2955](https://github.com/SunshineStream/Sunshine/issues/2955) — 45 reactions, 26 comments,
  closed without a Linux virtual-output feature. Body: virtual outputs from
  `hyprctl output create headless` are rejected with `Unknown Monitor connector type [HEADLESS]`.
* [#2250](https://github.com/SunshineStream/Sunshine/issues/2250) — open since 2024-03-13,
  16 reactions, 56 comments, `help wanted`. KMS + headless + NVIDIA cannot map the connector.
* [#3783](https://github.com/SunshineStream/Sunshine/issues/3783) (2025-04-04, 9 reactions) and
  [#4946](https://github.com/SunshineStream/Sunshine/issues/4946) (2026-04-04) are repeated
  attempts to fix headless monitors on Wayland — closed, problem keeps returning.
* Windows got the feature first: PR [#5114](https://github.com/SunshineStream/Sunshine/pull/5114)
  "feat(vdd): add virtual display management" (2026-05-14, 18 comments) integrates Parsec VDD,
  adds config + REST endpoints — **closed unmerged**. Maintainer response (2026-12-04) redirects
  the work to a roadmap issue: "Going to add a detailed plan of attack to
  https://github.com/LizardByte/roadmap/issues/54" and asks a contributor with a macOS
  `CGVirtualDisplay` prototype to move it into `libvirtualdisplay`.
  → Upstream is *designing* a cross-platform virtual-display abstraction, not shipping one.
* KDE side confirms the platform gap (see §6): virtual outputs exist but only behind the screen
  sharing portal or `krfb-virtualmonitor`.

**Implication for Sunbeam:** this is not a "nice to have" we are inventing. It is the top-voted
Linux Sunshine issue, open for two years, with upstream explicitly still at the design stage.
Sunbeam owning the virtual-output lifecycle on KWin is a defensible differentiator.

### 4.2 Multi-client / concurrent sessions and per-client settings

* [#3865](https://github.com/SunshineStream/Sunshine/issues/3865) — "Second client inherits 120 FPS
  stream from first client, causing lag on older device" (2025-05-10, closed `stale`). The stream
  config is effectively global; the second client is served the first client's mode. This is the
  canonical statement of the missing per-client pipeline.
* [#3441](https://github.com/SunshineStream/Sunshine/pull/3441) (merged 2025-01-08, 51 comments) —
  display device chosen from user config; groundwork for per-client display targeting.
* [#2042](https://github.com/SunshineStream/Sunshine/issues/2042) — "Name and unpair individual
  clients" (closed, 21 comments, 4 reactions). Identity, not isolation.
* [#4771](https://github.com/SunshineStream/Sunshine/pull/4771) — `feat(api/ui): client
  enable/disable access control` (2026-02-24, 11 comments); [#5947](https://github.com/SunshineStream/Sunshine/pull/5947)
  — "Add Client peripheral permissions" (2026-10-16, open, 15 comments) whose author writes:
  "I really like this project but wish that I could eventually use it to invite friends to play,
  just like Parsec." Both are *permission*, not per-client encode.
* Moonlight side: [moonlight-qt#1904](https://github.com/moonlight-stream/moonlight-qt/issues/1904)
  "Native multi-monitor / multi-window streaming support for multi-display clients" (2026-06-08,
  28 reactions, 0 comments) — clients want one session per display.
* Vibepollo already ships the Windows answer: `virtual_display_max_clients` (default 4, max 8),
  "Up to eight clients can each have their own virtual screen" (README, §4.4).

**Reading:** demand exists and is *proven by a competitor shipping it*, but upstream Sunshine
issue counts are modest because users gave up and moved to Apollo/Vibepollo. This is a "build it
and they will come back" feature, not a "top issue" feature.

### 4.3 Clipboard

* [moonlight-qt#1103](https://github.com/moonlight-stream/moonlight-qt/issues/1103) "Shared
  ClipBoard Feature" — **101 reactions, 24 comments, open since 2023-10-30.** The single
  highest-reaction Moonlight feature request in this dataset.
* Sunshine side: [#5782](https://github.com/SunshineStream/Sunshine/pull/5782) "feat(linux): add
  opt-in text clipboard sync" (2026-09-23, draft, 11 comments) — X11 only, text only, 32,755-byte
  cap, custom input packet `0x55000008` and control message `0x5505`.
* [#5384](https://github.com/SunshineStream/Sunshine/issues/5384) "Proposal: optional text-only
  clipboard sync" (2026-07-06, 0 comments) — no traction as an issue, but the PR exists.
* Apollo lists "Clipboard sync" as a shipped feature.

**Protocol note:** clipboard is *not* in stock Moonlight. Apollo/Artemis implement it with private
control messages. A stock-compatible fork can ship it only as an opt-in extension that degrades
cleanly (stock clients simply never send the packet).

### 4.4 Microphone / mic pass-through

* [#4078](https://github.com/SunshineStream/Sunshine/pull/4078) "feat: implement bidirectional
  microphone pass-through" — 11 reactions, 21 comments, labelled `protocol update`, `roadmap`.
  Body claims it "addresses the long-standing feature request for microphone pass-through that
  has been requested by the community for over 5 years". Adds `IDX_MIC_DATA`, `IDX_MIC_CONFIG`,
  a mic stream on port 12. **Closed unmerged 2026-03-14** ("Closing due to no response"), after a
  comment on 2026-01-22: "Is this ever going to be implemented 😞".
* Apollo [#1428](https://github.com/ClassicOldSong/Apollo/issues/1428) — reported in Apollo as
  "Add Windows microphone passthrough via Steam Streaming Microphone" (2026-03-18, 6 reactions,
  25 comments, open). Users route around it with Voicemeeter/VBAN (comment on #4078, 2026-11-14).
* Sunshine has only 6 issues matching `microphone|mic` in title — low issue count, high pain.

### 4.5 Touch / pen / stylus

* [#3696](https://github.com/SunshineStream/Sunshine/issues/3696) — 9 reactions, 35 comments,
  closed: mouse/stylus/touch input routed to the wrong monitor on Linux multi-monitor.
* [#5049](https://github.com/SunshineStream/Sunshine/issues/5049), [#4665](https://github.com/SunshineStream/Sunshine/pull/4665),
  [#2893](https://github.com/SunshineStream/Sunshine/pull/2893), [#2166](https://github.com/SunshineStream/Sunshine/issues/2166)
  — the same misalignment bug, four separate fixes over two years. Chronic, not glamorous.
* [#5468](https://github.com/SunshineStream/Sunshine/pull/5468) "feat(windows): map multitouch
  input to primary display" (open, 2026-08-02).
* [moonlight-ios#597](https://github.com/moonlight-stream/moonlight-ios/issues/597) "Multi-touch
  Support" — 29 reactions, 16 comments, open since 2023-12-14.
* [moonlight-qt#1247](https://github.com/moonlight-stream/moonlight-qt/issues/1247) "Pen pressure
  function" — 15 reactions, 22 comments, open since 2024-04-01.
* [moonlight-android#1271](https://github.com/moonlight-stream/moonlight-android/issues/1271)
  "Windows multi-touch support" — open, 28 comments.
* [moonlight-android#1572](https://github.com/moonlight-stream/moonlight-android/issues/1572)
  "pinch-to-zoom support for non-gaming/remote-desktop use cases" (2026-05-22).
* [#5693](https://github.com/SunshineStream/Sunshine/pull/5693) — `native_pen_touch` initializer
  fix (2026-09-11), i.e. the pen path is still being repaired.

**Reading:** touch exists but is fragile; pen pressure is *not* plumbed end-to-end on iOS/qt.
For a tablet-as-display product, touch correctness is table stakes and pen is a differentiator
that requires client work.

### 4.6 HDR

* [#3298](https://github.com/SunshineStream/Sunshine/issues/3298) HDR very dark after Plasma 6.2
  (42 comments, closed `stale`); [#5025](https://github.com/SunshineStream/Sunshine/pull/5025)
  "feat(linux/pipewire): Handle HDR (Rec.2020/SMPTE 2084 PQ) visuals" (2026-04-18);
  [#5615](https://github.com/SunshineStream/Sunshine/pull/5615) wlgrab HDR report (draft).
* [moonlight-qt#1117](https://github.com/moonlight-stream/moonlight-qt/issues/1117) "HDR support
  for the Steam Deck" — **474 comments, 43 reactions.** Largest thread in the whole dataset.
* KDE: [bug 522928](https://bugs.kde.org/show_bug.cgi?id=522928) "Add HDR capability to screencast
  virtual outputs" — CONFIRMED, 2026-07-11. A virtual output today cannot advertise HDR, so
  HDR-into-virtual-display is blocked at the compositor.

### 4.7 Latency, bitrate, frame pacing

* [#6181](https://github.com/SunshineStream/Sunshine/pull/6181) "feat(stream): add RTT-based
  adaptive bitrate (MACCA)" — open, 2026-11-23, opt-in `bitrate_mode = adaptive`, uses only the
  ENet RTT already measured, "works with any Moonlight client and adds nothing to the protocol".
  From an SBESC 2026 paper. **This is the incumbent answer to "adaptive bitrate".**
* [#5460](https://github.com/SunshineStream/Sunshine/pull/5460) "feat(stream): add adaptive NVENC
  bitrate control" — open, 2026-07-29.
* [moonlight-android#1241](https://github.com/moonlight-stream/moonlight-android/issues/1241)
  "30 ms decoding latency on Mediatek Dimensity 9000" — 143 comments (decode-side, client's problem).
* [moonlight-ios#643](https://github.com/moonlight-stream/moonlight-ios/issues/643) input lag
  100–150 ms on Apple TV (19 reactions).
* [#3189](https://github.com/SunshineStream/Sunshine/issues/3189) screen tearing / vsync on KDE
  Wayland (closed `stale`).

### 4.8 Webhooks / events / API

Searched `webhook|API in:title` → 48 hits, none of them a request for an event webhook. What
exists is REST config/state: [#4771](https://github.com/SunshineStream/Sunshine/pull/4771)
(client enable/disable), [#5984](https://github.com/SunshineStream/Sunshine/pull/5984) (report
client cert fingerprints), [#5506](https://github.com/SunshineStream/Sunshine/pull/5506)
(reload apps on disk change), [#5137](https://github.com/SunshineStream/Sunshine/pull/5137)
(session management UI: list/disconnect active streams).

**Honest verdict: no measurable upstream demand for outbound webhooks.** For Sunbeam it is an
integration feature (automation, Stream Deck, Home Assistant), justified by product fit, not by
issue counts. Do not rank it on "demand".

### 4.9 Other recurring asks worth ranking

* Auto resolution/refresh switching: [moonlight-qt#784](https://github.com/moonlight-stream/moonlight-qt/issues/784)
  — **71 reactions, 25 comments, open since 2022-04-28.** Apollo ships exactly this ("Built-in
  Virtual Display ... matches the resolution/framerate config of your client automatically").
* Input-only / controller-only mode: [moonlight-qt#1146](https://github.com/moonlight-stream/moonlight-qt/issues/1146)
  (14 reactions), [moonlight-android#1360](https://github.com/moonlight-stream/moonlight-android/issues/1360);
  Sunshine PR [#6104](https://github.com/SunshineStream/Sunshine/pull/6104) (open, 2026-11-14)
  implements it with a blank IDR every 10 s to defeat the client watchdog. Apollo ships it.
* Cursor behaviour: [#93](https://github.com/SunshineStream/Sunshine/issues/93) (101 comments),
  [moonlight-qt#1268](https://github.com/moonlight-stream/moonlight-qt/issues/1268) (14 reactions),
  [#6200](https://github.com/SunshineStream/Sunshine/pull/6200) per-app cursor capture (open).
* USB/IP passthrough for DualSense haptics: [moonlight-qt#1470](https://github.com/moonlight-stream/moonlight-qt/issues/1470)
  (11 reactions), Apollo [#957](https://github.com/ClassicOldSong/Apollo/issues/957) (6 reactions,
  20 comments).
* Gyro/touchpad passthrough: [moonlight-qt#960](https://github.com/moonlight-stream/moonlight-qt/issues/960)
  (35 reactions, closed).
* Audio routing without hijacking the default sink: [#4950](https://github.com/SunshineStream/Sunshine/issues/4950)
  (13 reactions), PR [#5935](https://github.com/SunshineStream/Sunshine/pull/5935) closed unmerged.
* Ultrawide / aspect cropping: PR [#6025](https://github.com/SunshineStream/Sunshine/pull/6025)
  "source aspect ratio cropping" (2026-10-31).
* Session visibility: PR [#5137](https://github.com/SunshineStream/Sunshine/pull/5137).
* "Where is the user typing" for soft-keyboard avoidance: PR
  [#5513](https://github.com/SunshineStream/Sunshine/pull/5513) (2026-08-17), plus Moonlight-qt
  keyboard issues. Niche but exactly a tablet problem.

## 5. Stalled / unmerged feature PRs (open ≥30 days or closed unmerged)

| PR | Title | Opened | Status | Why it matters |
|---|---|---|---|---|
| [#4078](https://github.com/SunshineStream/Sunshine/pull/4078) | bidirectional microphone pass-through | 2025-07-15 | **closed unmerged** 2026-03-14 | 5-year ask; protocol update; port 12 mic stream |
| [#5114](https://github.com/SunshineStream/Sunshine/pull/5114) | VDD virtual display management | 2026-05-14 | **closed unmerged** | Windows VDD + REST control; moved to roadmap |
| [#5935](https://github.com/SunshineStream/Sunshine/pull/5935) | keep_default_sink routing | 2026-10-15 | **closed unmerged** | Audio sink hijack fix |
| [#6181](https://github.com/SunshineStream/Sunshine/pull/6181) | RTT adaptive bitrate (MACCA) | 2026-11-23 | open | Closest thing to "smart bitrate" upstream |
| [#5460](https://github.com/SunshineStream/Sunshine/pull/5460) | adaptive NVENC bitrate | 2026-07-29 | open | Encoder-side ABR |
| [#6104](https://github.com/SunshineStream/Sunshine/pull/6104) | input-only streaming mode | 2026-11-14 | open | Apollo parity |
| [#5947](https://github.com/SunshineStream/Sunshine/pull/5947) | client peripheral permissions | 2026-10-16 | open, draft-ish | "invite friends like Parsec" |
| [#5782](https://github.com/SunshineStream/Sunshine/pull/5782) | Linux text clipboard sync | 2026-09-23 | open, draft | X11 only |
| [#5717](https://github.com/SunshineStream/Sunshine/pull/5717) | zero-copy v4l2 encoder | 2026-09-14 | open | Latency/CPU on Linux |
| [#5570](https://github.com/SunshineStream/Sunshine/pull/5570) | exact 4:4:4 via 4:2:0 supersampling | 2026-08-29 | open, draft | Text sharpness for desktop use |
| [#6025](https://github.com/SunshineStream/Sunshine/pull/6025) | source aspect ratio cropping | 2026-10-31 | open | Ultrawide |
| [#5137](https://github.com/SunshineStream/Sunshine/pull/5137) | session management UI | 2026-05-17 | open | Multi-client visibility |
| [#5615](https://github.com/SunshineStream/Sunshine/pull/5615) | wlgrab HDR from image description | 2026-09-05 | open, draft | HDR on wlroots |
| [#6209](https://github.com/SunshineStream/Sunshine/pull/6209) | macOS HDR10 via SCK + VideoToolbox | 2026-12-01 | open | Shows HDR is being rebuilt per-platform |

Pattern: the features users want most (mic, virtual display, clipboard, per-client) sit in
long-lived PRs that die on reviewer bandwidth. That is the opening for a fork that ships them.

## 6. KDE Bugzilla — KWin virtual outputs

| Bug | Summary | Status | Created |
|---|---|---|---|
| [454645](https://bugs.kde.org/show_bug.cgi?id=454645) | Wishlist: add headless outputs — **"iPad as second screen using VNC or RDP — like Gnome and Sway"** | RESOLVED FIXED (2025-03-10) | 2022-05-31 |
| [523737](https://bugs.kde.org/show_bug.cgi?id=523737) | Allow creating virtual outputs without screen sharing | UNCONFIRMED | 2026-08-01 |
| [522928](https://bugs.kde.org/show_bug.cgi?id=522928) | Add HDR capability to screencast virtual outputs | CONFIRMED | 2026-07-11 |
| [529138](https://bugs.kde.org/show_bug.cgi?id=529138) | Sharing a virtual output via portal resizes the virtual output | ASSIGNED | 2026-11-19 |
| [521788](https://bugs.kde.org/show_bug.cgi?id=521788) | Virtual touchscreen from Sunshine not mapped to active output | RESOLVED | 2026-06-19 |
| [527401](https://bugs.kde.org/show_bug.cgi?id=527401) | EDID-less virtual outputs collide on one saved output entry | RESOLVED | 2026-10-19 |
| [527747](https://bugs.kde.org/show_bug.cgi?id=527747) | Virtual screencast output stored disabled; later sessions start headless | RESOLVED | 2026-10-24 |
| [525308](https://bugs.kde.org/show_bug.cgi?id=525308) | Screencast never emits SPA_META_VideoTransform → rotated virtual output is flipped | RESOLVED | 2026-09-06 |
| [523735](https://bugs.kde.org/show_bug.cgi?id=523735) | Allow starting headless session without physical display | RESOLVED | 2026-08-01 |

Quoting 523737 verbatim: "Currently, virtual outputs can be created only through the screen
sharing portal. krfb-virtualmonitor can also create virtual outputs, but it is for use with VNC
due to the addition of a password and port. It would be ideal to allow creating virtual outputs
through the 'Display & Monitor' KCM or through a CLI tool." (Plasma 6.7.3, 2026-08-01.)

krfb-virtualmonitor status (product `krfb`, component `krfb-virtualmonitor`):

* [506906](https://bugs.kde.org/show_bug.cgi?id=506906) system-tray support — UNCONFIRMED, 2025-07-11
* [507974](https://bugs.kde.org/show_bug.cgi?id=507974) virtual input support — UNCONFIRMED, 2025-08-07
* [521662](https://bugs.kde.org/show_bug.cgi?id=521662) crash: `zkde_screencast_stream_unstable_v1 has no event` — UNCONFIRMED, 2026-06-18
* [523779](https://bugs.kde.org/show_bug.cgi?id=523779) crash if a display is disabled after a virtual monitor exists — UNCONFIRMED, 2026-08-02
* [497071](https://bugs.kde.org/show_bug.cgi?id=497071) allow running without `--password`/`--port` — RESOLVED, 2024-12-05

**Implication:** `krfb-virtualmonitor` is the only CLI path to a KWin virtual output today, it is
built for VNC (password + port), it has no input injection (507974) and it crashes in known ways.
A host app that speaks `zkde_screencast_stream_unstable_v1` itself — which Sunshine now does for
*capture* after PR #5009 — is the clean path. Sunbeam should own output creation + input mapping,
not shell out to krfb.

## 7. Moonlight clients: feature requests and protocol surface

### 7.1 Top requests

moonlight-qt (1,704 issues):

| # | Title | State | Reactions | Comments |
|---|---|---|---|---|
| [1103](https://github.com/moonlight-stream/moonlight-qt/issues/1103) | Shared ClipBoard Feature | open | **101** | 24 |
| [784](https://github.com/moonlight-stream/moonlight-qt/issues/784) | Auto switch resolution on stream start (ultrawide) | open | 71 | 25 |
| [960](https://github.com/moonlight-stream/moonlight-qt/issues/960) | Gyroscope/Touchpad transfer to host | closed | 35 | 22 |
| [1126](https://github.com/moonlight-stream/moonlight-qt/issues/1126) | Customizable hotkeys | open | 29 | 17 |
| [1904](https://github.com/moonlight-stream/moonlight-qt/issues/1904) | Native multi-monitor / multi-window streaming | open | 28 | 0 |
| [1016](https://github.com/moonlight-stream/moonlight-qt/issues/1016) | Local mouse with dynamic icon state | open | 16 | 13 |
| [1247](https://github.com/moonlight-stream/moonlight-qt/issues/1247) | Pen pressure | open | 15 | 22 |
| [1268](https://github.com/moonlight-stream/moonlight-qt/issues/1268) | Always show only client cursor in desktop mode | open | 14 | 1 |
| [1146](https://github.com/moonlight-stream/moonlight-qt/issues/1146) | Controller-only (no audio/video) | open | 14 | 1 |
| [1470](https://github.com/moonlight-stream/moonlight-qt/issues/1470) | USB/IP passthrough | open | 11 | 2 |

moonlight-ios (645 issues):

| # | Title | State | Reactions | Comments |
|---|---|---|---|---|
| [597](https://github.com/moonlight-stream/moonlight-ios/issues/597) | Multi-touch Support | open | **29** | 16 |
| [626](https://github.com/moonlight-stream/moonlight-ios/issues/626) | M4 Magic Keyboard trackpad unresponsive | open | 25 | 52 |
| [643](https://github.com/moonlight-stream/moonlight-ios/issues/643) | Input lag 100–150 ms (Apple TV?) | open | 19 | 20 |
| [627](https://github.com/moonlight-stream/moonlight-ios/issues/627) | Stutter on iPad Pro M4 | open | 18 | 67 |
| [606](https://github.com/moonlight-stream/moonlight-ios/issues/606) | visionOS native app | open | 16 | 7 |
| [547](https://github.com/moonlight-stream/moonlight-ios/issues/547) | **External display full-screen support** | open | 11 | 8 |
| [515](https://github.com/moonlight-stream/moonlight-ios/issues/515) | Stage Manager + external display | open | 9 | 8 |
| [596](https://github.com/moonlight-stream/moonlight-ios/issues/596) | Touch control improvement | open | 8 | 2 |

moonlight-android (1,397 issues): [#1109](https://github.com/moonlight-stream/moonlight-android/issues/1109)
custom resolution (21 reactions, 37 comments), [#1311](https://github.com/moonlight-stream/moonlight-android/issues/1311)
multi-touch toggle (11), [#1572](https://github.com/moonlight-stream/moonlight-android/issues/1572)
pinch-to-zoom (9), [#1271](https://github.com/moonlight-stream/moonlight-android/issues/1271)
Windows multi-touch (28 comments).

### 7.2 What a client actually sends at launch — from the source

`moonlight-common-c/src/Limelight.h`, `STREAM_CONFIGURATION` (read 2026-12-06):

```c
int width;                 // requested stream width in pixels
int height;                // requested stream height
int fps;
int bitrate;
int packetSize;
int streamingRemotely;     // STREAM_CFG_AUTO / LOCAL / REMOTE
int audioConfiguration;
int supportedVideoFormats; // codec bitmask (H.264/HEVC/AV1)
int clientRefreshRateX100; // e.g. 5994 for 59.94 Hz
int colorSpace;            // COLORSPACE_REC_601 / 709 / 2020
int colorRange;            // limited / full
int encryptionFlags;
char remoteInputAesKey[16];
char remoteInputAesIv[16];
```

Consequences for a Sunshine fork:

1. **There is no "display id", no "scale", no "rotation", no "HDR" field in the stream config.**
   HDR is negotiated out-of-band: the host answers RTSP with `hdrMode`, the client advertises
   capability, and Sunshine adds `LiGetHdrMetadata()` / `SS_HDR_METADATA` as a *Sunshine protocol
   extension* (`Limelight.h` lines ~986–1016: "This is a Sunshine protocol extension").
2. Resolution + fps + refresh + colourspace are enough to size and clock a virtual output — which
   is exactly what Apollo does. No new client is needed for auto-resolution.
3. Anything beyond that (clipboard, mic, per-client display pick, pen pressure) needs a protocol
   extension. Stock Moonlight ignores unknown control messages, so extensions must be opt-in and
   negotiated, never assumed.
4. `clientRefreshRateX100` is the only hint of the panel's real refresh rate; use it for the
   virtual output mode instead of guessing 60.

## 8. Forks: what already exists

| Fork | Stars / last push | What it adds | What users still ask it for |
|---|---|---|---|
| [ClassicOldSong/Apollo](https://github.com/ClassicOldSong/Apollo) | 11,874 / 2026-05-21 | Built-in virtual display with HDR that matches client resolution+fps (Windows only, SudoVDA); per-client permission system; clipboard sync; connect/disconnect commands; input-only mode; native client resolution | **Linux virtual display.** [#1477](https://github.com/ClassicOldSong/Apollo/issues/1477) "Add experimental virtual display support for Linux" — 22 reactions, 52 comments, open since 2026-04-25; [#1161](https://github.com/ClassicOldSong/Apollo/issues/1161) "Virtual Display does not work on Linux" — 8 reactions, 43 comments. Also VDD failures ([#1532](https://github.com/ClassicOldSong/Apollo/issues/1532)), HDR breakage ([#1147](https://github.com/ClassicOldSong/Apollo/issues/1147), 54 comments) |
| [Nonary/Vibepollo](https://github.com/Nonary/Vibepollo) (fork of Apollo) | 1,772 / 2026-12-06 (active daily) | AI/script bundle on top of Apollo: display-layout automation and recovery; WGC-in-service capture; bundled VDD with per-client virtual screens (`virtual_display_max_clients`, default 4, max 8); **Remote Monitor** (client as an extra streamed display) and **Remote Input**; client display arrangement UI; VRR capture (1000 Hz virtual mode) with its own moonlight-qt fork; PyroWave GPU wavelet codec | Their README markets "AI-enhanced" but the actual value is Windows-only plumbing. Linux users are left to Apollo's open Linux requests. No Linux support in the README. |
| [ClassicOldSong/moonlight-android](https://github.com/ClassicOldSong/moonlight-android) = **Artemis** | 4,305 / 2026-09-09 | Android client fork paired with Apollo: native resolution, virtual-display-aware, permission UI, Apollo extensions | Apollo [#937](https://github.com/ClassicOldSong/Apollo/issues/937) "Artemis for Windows, MacOS, Linux (AppImage, Flatpak, SteamDeck) underway" — **56 reactions**, 33 comments, open since 2025-07-16. Users want the *client* everywhere, not just Android |
| Multi-session fork | **None found that is general-purpose.** Vibepollo is the only one shipping per-client virtual screens, and only on Windows. | | |

Notes:

* Apollo's own README: "Currently Virtual Display support is Windows only, Linux support is
  planned and will be implemented in the future." That sentence has been true for over a year.
* Artemis being Android-only is a structural limit: Sunbeam's target client is iPad/iPhone
  (Moonlight iOS), which has **no** fork ecosystem comparable to Artemis. Any Sunbeam-specific
  protocol extension therefore cannot rely on a modified iOS client — that is a hard design
  constraint and it pushes features toward *host-side only* implementations.

## 9. Competitor feature comparison (cited sources only)

| Product | Host OS | Client | Virtual display | Multi-client | Touch/pen | Notable limit | Source |
|---|---|---|---|---|---|---|---|
| **spacedesk** | Windows | Windows/Android/iOS/HTML5 viewer | Yes — "extend or duplicate your Windows Desktop Workspace", USB + LAN | Not documented on the page | Markets tablet drawing / "Windows Graphics Tablet App" | Windows host only | [spacedesk.net](https://www.spacedesk.net/) (fetched 2026-12-06) |
| **Deskreen** | macOS/Windows/Linux (Electron) | any browser via WebRTC | No — screen *sharing*, not a real output | Community Edition "has limited features"; Pro not released at time of writing | No | Not a low-latency game stream; no virtual output | [README](https://github.com/pavlobu/deskreen) |
| **Duet Display** | macOS/Windows | iPad/iPhone/Android | Yes (driver-based) | n/a | Yes, Apple Pencil | Proprietary, subscription | Not verified in this pass — no fetch performed, excluded from claims |
| **Sidecar** | macOS only | iPad | Yes (Apple) | n/a | Yes, Apple Pencil | Apple-only, no Linux | Not verified in this pass — excluded from claims |
| **Parsec** | Windows/macOS/Linux host | Windows/macOS/Linux/Android/iOS/browser | Yes (VDD on Windows) | Yes, invite-based, per-user | Limited | Cloud coordination; Linux host supports virtual display only recently | Not verified in this pass — excluded from claims |
| **Apollo / Vibepollo** | Windows | Artemis / Moonlight | Yes, per-client on Windows | Yes (Vibepollo, up to 8) | Via Moonlight | **No Linux virtual display** | repos above |

Only spacedesk and Deskreen were actually fetched; Duet, Sidecar and Parsec are listed as
"not verified" rather than filled in from memory. The one comparison that matters and *is*
verified: every credible competitor has a real virtual output; on Linux, Sunshine does not.

## 10. Ranked candidate features (demand-ranked)

Ranking = strength of cited demand × fit for a KDE/Wayland tablet-second-display product.
"Demand" cites the strongest single artifact; "status" says whether upstream/Apollo already has it.

| # | Feature | Demand evidence | Status | Fit |
|---|---|---|---|---|
| 1 | **Create/manage a KWin virtual output per session** (mode from client width/height/fps) | [#2955](https://github.com/SunshineStream/Sunshine/issues/2955) 45 reactions; [#2250](https://github.com/SunshineStream/Sunshine/issues/2250) 56 comments open 2 yrs; KDE [454645](https://bugs.kde.org/show_bug.cgi?id=454645) exactly "iPad as second screen" | Missing on Linux; Windows-only in Apollo | Core |
| 2 | **Per-client stream pipeline** (each client its own resolution/fps/bitrate) | [#3865](https://github.com/SunshineStream/Sunshine/issues/3865) second client inherits 120 fps; Vibepollo ships 8 | Upstream: no; Vibepollo: Windows | Core |
| 3 | **Clipboard sync (text, opt-in)** | [moonlight-qt#1103](https://github.com/moonlight-stream/moonlight-qt/issues/1103) **101 reactions** | PR [#5782](https://github.com/SunshineStream/Sunshine/pull/5782) draft, X11 only; Apollo ships | High |
| 4 | **Auto resolution/refresh match to client** | [moonlight-qt#784](https://github.com/moonlight-stream/moonlight-qt/issues/784) 71 reactions | Apollo ships (Windows); needs virtual output on Linux | Core |
| 5 | **Microphone pass-through** | [#4078](https://github.com/SunshineStream/Sunshine/pull/4078) 5-year ask, closed unmerged; Apollo [#1428](https://github.com/ClassicOldSong/Apollo/issues/1428) | Not shipped anywhere fully | High |
| 6 | **Correct touch mapping on multi-monitor / virtual output** | [#3696](https://github.com/SunshineStream/Sunshine/issues/3696) 35 comments + 4 repeat fixes; KDE [521788](https://bugs.kde.org/show_bug.cgi?id=521788) | Chronic bug | Table stakes |
| 7 | **Multi-touch on iOS client** | [moonlight-ios#597](https://github.com/moonlight-stream/moonlight-ios/issues/597) 29 reactions | Client missing | Blocker for tablet UX |
| 8 | **HDR through virtual output** | [moonlight-qt#1117](https://github.com/moonlight-stream/moonlight-qt/issues/1117) 474 comments; KDE [522928](https://bugs.kde.org/show_bug.cgi?id=522928) CONFIRMED | Apollo Windows-only; KWin lacks virtual-output HDR | Differentiator |
| 9 | **Input-only / companion mode** | [moonlight-qt#1146](https://github.com/moonlight-stream/moonlight-qt/issues/1146); PR [#6104](https://github.com/SunshineStream/Sunshine/pull/6104) | Apollo ships | Medium |
| 10 | **Session list + kick/disconnect UI** | PR [#5137](https://github.com/SunshineStream/Sunshine/pull/5137); [#2042](https://github.com/SunshineStream/Sunshine/issues/2042) | Open PRs only | Medium |
| 11 | **Pen/stylus with pressure** | [moonlight-qt#1247](https://github.com/moonlight-stream/moonlight-qt/issues/1247) 15 reactions/22 comments; Sunshine [#5693](https://github.com/SunshineStream/Sunshine/pull/5693) still fixing pen init | Partial on Linux, absent iOS | Differentiator |
| 12 | **Portrait/rotation correct end-to-end** | [#3203](https://github.com/SunshineStream/Sunshine/issues/3203) 48 comments; KDE [525308](https://bugs.kde.org/show_bug.cgi?id=525308) | Buggy | Table stakes |
| 13 | **Audio: don't hijack default sink; per-client route** | [#4950](https://github.com/SunshineStream/Sunshine/issues/4950) 13 reactions; PR [#5935](https://github.com/SunshineStream/Sunshine/pull/5935) closed unmerged | Unfixed | High (annoyance) |
| 14 | **Cursor: correct shape/visibility on Wayland** | [#93](https://github.com/SunshineStream/Sunshine/issues/93) 101 comments; PR [#6200](https://github.com/SunshineStream/Sunshine/pull/6200) | Recurring | Table stakes |
| 15 | **Adaptive bitrate** | PR [#6181](https://github.com/SunshineStream/Sunshine/pull/6181) MACCA, [#5460](https://github.com/SunshineStream/Sunshine/pull/5460) | Open PRs; default still fixed | Medium |
| 16 | **Multi-display streaming to one client** | [moonlight-qt#1904](https://github.com/moonlight-stream/moonlight-qt/issues/1904) 28 reactions | Nobody ships it | Low near-term |
| 17 | **Per-client permissions / invite-a-friend** | PR [#5947](https://github.com/SunshineStream/Sunshine/pull/5947); Apollo permission system | Apollo ships; upstream PR open | Medium |
| 18 | **4:4:4 / text sharpness** | PR [#5570](https://github.com/SunshineStream/Sunshine/pull/5570); desktop-use complaints throughout | Draft | Medium |
| 19 | **USB/IP passthrough (DualSense haptics)** | [moonlight-qt#1470](https://github.com/moonlight-stream/moonlight-qt/issues/1470); Apollo [#957](https://github.com/ClassicOldSong/Apollo/issues/957) | Not shipped | Low |
| 20 | **Event webhook / automation API** | **No demand evidence found**; only REST state PRs ([#4771](https://github.com/SunshineStream/Sunshine/pull/4771), [#5984](https://github.com/SunshineStream/Sunshine/pull/5984)) | — | Product-fit only, not demand |

### What this means for the fork

1. The top four items are one feature in disguise: **a virtual output that Sunbeam owns**, sized
   per client, which then makes auto-resolution, per-client fps and rotation fall out for free.
2. Clipboard is the cheapest high-reaction win (101 reactions, one protocol extension, host-side
   only for text).
3. Microphone is the most valuable *unshipped* ask, but needs a protocol extension and both ends;
   on iOS that means a client fork or a Creative-style workaround. Deprioritize until the host
   side is stable.
4. Do **not** build webhooks on "demand". Build them if Sunbeam needs them for its own
   orchestration, and say so honestly.
5. Reddit evidence is missing from this document. If the owner wants consumer-side demand
   numbers (r/MoonlightStreaming, r/linux_gaming), re-run §1 from a non-datacenter IP.
