# Changes worth making to Sunshine for this setup

Target: one laptop, KDE Plasma 6 Wayland, Intel Arc 140V (VA-API iHD), one iPad client,
link is either USB-C ethernet or a 5 GHz access point hosted on the same machine.

Source: SunshineStream/Sunshine at `caed55d`. Every file and line below was read in that tree.

Moonlight compatibility is not touched by anything on this list. These are host-side changes.

---

## Tier 0 — configuration only, no patch

These already exist as settings. Test them before writing any code.

| Setting | Default | Suggested | Why |
|---|---|---|---|
| `ping_timeout` | `10000` ms (`src/config.cpp:815`) | `2000` | A dead USB link is detectable in under a second; ten seconds of a frozen session is the current cost. |
| `fec_percentage` | `20` (`src/config.cpp:817`) | `0` on USB, keep 20 on Wi-Fi | FEC buys nothing on a cable with no loss and costs CPU plus 20% more packets. |
| `min_fps_factor` | 1 | 1 | Leave alone; raising it trades smoothness for recovery speed. |
| `qp` / rate control | CQP (`src/platform/linux/vaapi.cpp:324`) | test CQP vs ICQ | CQP is predictable on Intel; ICQ often looks better at the same bitrate. |

A patch that only changes a default is a patch you have to carry forever. Settings first.

---

## Tier 1 — patches that fix real failure modes

### 1. Prep and undo commands can hang forever  *(verified)*

`src/process.cpp:202` — `child.wait(ec)` with no timeout.
`src/process.cpp:396` — the undo path does the same.

A stuck `krfb-virtualmonitor` call, or a compositor that will not release the output, blocks
Sunshine permanently. The session never tears down, the panel stays dark, and the next client
gets nothing.

**Change:** wrap both waits in a deadline, 10 s for prep and 5 s for undo, then terminate and
kill the process group. **Effort S, risk low.**

### 2. Undo commands run while capture threads may still hold the output  *(code read)*

`src/process.cpp:371-403` runs the undo chain immediately on terminate; audio and video
threads are stopped separately (`src/audio.cpp:165-288`).

Destroying the virtual display while a capture thread still reads it is the crash this project
already met from the other side: Sunshine's undo removing a display the next session just made.

**Change:** signal capture shutdown, join with a 2 s deadline, then run undo.
**Effort M, risk medium.**

### 3. On a miss, Sunshine captures the first stream it finds  *(verified)*

`src/platform/linux/portalgrab.cpp:1146` — falls back to `dbus.pipewire_streams.at(0)`.
`src/platform/linux/kwingrab.cpp:418` — falls back to `outputs.begin()`.

When the portal hands back a stream under a new name after a reconnect, Sunshine silently
records whatever is first in the list. That is another monitor, or the laptop panel when you
asked for the virtual one.

**Change:** match by dimensions and position before falling back; refuse rather than guess.
**Effort M, risk medium.**

### 4. Encoder probing wastes seconds on hardware that is not there  *(code read)*

`src/video.cpp:3722-3804` walks the encoder list, probing each.

On this machine only VAAPI exists, but the probe walks other backends first and re-probes on
every codec. Session start pays for tests that cannot succeed.

**Change:** order VAAPI first, and stop after the first encoder that supports the client's
requested codec. **Effort S, risk low.**

### 5. Encoder queue depth is fixed at one frame  *(verified)*

`src/video.cpp:994, 1023, 1060, 1090, 1130` — `{"async_depth"s, 1}`.

One frame of pipelining is the safe choice, but on Xe2 with a single client there is headroom.
Making it configurable allows measuring 1 vs 2 without a rebuild.

**Change:** read from config, default 1. **Effort S, risk low.**

### 6. Monitor identity is lost across a capture restart  *(code read)*

`src/platform/linux/wlgrab.cpp:503-508` — on `REINIT` the monitor selection is not restored;
`src/platform/linux/kwingrab.cpp:536` has no debounce for rapid hotplug.

The virtual display disappears and returns in a fraction of a second. Without a debounce and
a remembered identity, Sunshine can bind to the wrong output mid-session.

**Change:** 150 ms debounce, remember name plus geometry, re-select on return.
**Effort M, risk medium.**

---

## Tier 2 — proposed, but I would not do them

- **Jumbo frames (`9000` MTU).** The iPad's USB-NCM interface is MTU 1500. Packets above that
  fragment and cost you more, not less.
- **Turning off encryption for "LAN" video.** Already the default: `lan_encryption_mode` is
  `ENCRYPTION_MODE_NEVER` (`src/config.cpp:819`). Nothing to gain, and the classification
  change proposed for it is a security regression.
- **Allowing B-frames for quality.** Adds reorder latency. For a touchscreen over a cable,
  that is the wrong trade.
- **One ENet channel / hand-tuned peer timeouts.** The ENet defaults are not the bottleneck
  here; the ping timeout above is.

---

## What this costs

Six patches, roughly 1–2 days of work, plus a build pipeline: an Arch package built from the
fork, and a decision about tracking upstream. Every release of Sunshine then needs a rebase.

The honest ranking:

1. `ping_timeout` and `fec_percentage` as settings — ten minutes, no code.
2. Timeouts on prep and undo (patches 1) — the one that fixes a failure you have already seen.
3. Capture-thread sync before undo (2) — fixes the class of bug behind "Sunshine removed my
   display".
4. Everything else is refinement.
