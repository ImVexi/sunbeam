# Display modes: who writes what

**Single source of truth:** `mode=` in `~/.config/sunshine/vdisplay.conf`
(`extended` | `only` | `mirror`; absent = `extended`). `idle` is never saved: it means
"no virtual output, panel on".

**Single enactor:** `apply_layout` in `scripts/vdisplay`. It reads the saved mode, decides
what to enact (`effective_mode`: no virtual output, or idle => `panel`, i.e. panel on),
returns early when the desktop already matches (`layout_satisfied`), and otherwise does
panel power at the connector (`panel_on`/`panel_off` via `display-priv`) and then the
KScreen layout. Never disables the panel unless the virtual output is provably enabled.

## Who calls apply_layout
| Trigger | Path |
|---|---|
| Web/QML/API mode tap | `display.mode` -> `Controller.set_display_mode` -> `VDisplay().mode(x)` -> `vdisplay mode x` (saves conf, then apply_layout) |
| Stream start (Sunshine prep `vdisplay start`) | `start` -> `recreate` or `apply_layout` |
| Connect resize | `start`/`client`/`res` -> `recreate` -> `apply_layout` |
| Guard (`sunbeam-guard.timer`, ExecStopPost) | `reconcile` -> `VD_SOFT=1 apply_layout` while a stream is live (drift repair, ignores virtual position); no output -> `panel_on` |
| Stream end (Sunshine undo `vdisplay stop`) | `teardown` -> `panel_on` + remove output (saved mode untouched) |
| App "stop stream" | `Controller._restore_local_display` -> `vdisplay mode idle` (panel on, saved mode untouched) |

## Writers of the saved mode
Only `vdisplay mode X` (X != idle). Python no longer writes it, and no longer runs any
kscreen/connector plan (`DisplayManager.plan_mode` was removed).

## Readers / reporting
- `Controller.display_mode`: while a stream is live, re-read from vdisplay.conf on every
  access; otherwise `idle`. `refresh()` no longer infers the mode from KScreen
  (a dark panel is absent from KScreen and used to read as "extended").
- `/api/state` `display.saved_mode` always carries the conf value; the web buttons show it
  and are never disabled (an idle tap is saved and applied on the next start).

## Other things that touch outputs (not mode)
- `named_*` (second devices, `Virtual-Sunbeam-N`): own krfb unit, `named_reflow` after the
  main layout; never touch the panel or the saved mode.
- `kde_profile_on/off`: look only; `on` is triggered from apply_layout in solo, `off` from
  teardown. `service.sync_touch_profile` (wrapped around `set_display_mode`) is look only.
- Dashboard layout editing / `instances.py` move virtual outputs by position only.

## Old seesaw (root causes)
1. Python ran its own KScreen plan + connector ops *in addition to* vdisplay, from a
   KScreen snapshot that could not see the dark panel; order and snapshot differed per mode.
2. `refresh()` overwrote the in-memory mode from KScreen state, so state and conf disagreed.
3. Web buttons were disabled whenever state read `idle`, so a tap during a reconnect gap
   was silently dropped.
4. `apply_layout` resolved the panel name *before* powering it on (empty name after solo),
   and returned failure with no virtual output.

## Why "left" and "above" are refused

KWin pins the built-in panel at `0,0` and keeps it primary. Measured on this machine
(KWin 6.8.3, libkscreen 6.8.3): every setting on the panel is accepted — scale, mode,
enable — but `output.eDP-1.position.<x>,<y>` is dropped with exit 0 and no journal line.
The same call on a virtual output moves it. Priority writes (`priority.N`, `primary`) are
dropped as well, so the panel cannot be demoted out of the origin either.

Anything that places a display to the left of, or above, the panel therefore needs the
panel to move, and that request cannot be honoured. The layout code asks for it, measures
where the outputs actually ended up, and refuses the move in plain words rather than
leaving both outputs on `0,0` — that overlap is what downstream reads as mirroring.

The KDE display panel will happily draw and store a layout like this; the stored layouts
live in `~/.config/kwinoutputconfig.json` under `setups` and are replayed at login. Entries
naming outputs that no longer exist leave the panel non-primary for a while after login,
so that file is kept to one entry that matches the real machine.

### The display settings window also lies about it

Dragging the virtual display to the left of the built-in screen in **System Settings →
Display Configuration** and pressing Apply leaves the arrangement picture showing exactly
that, with **Apply greyed out as if the layout were live**. It is not. Measured
immediately afterwards: the built-in screen is still `0,0` and the virtual output still to
its right. The arrangement picture is the KCM's own model, not a read-back of what KWin
accepted, so "it worked in the KCM" is not evidence of anything.

To check the truth without trusting a client, look at which output carries the Plasma
panel: with the taskbar at the left edge of a fresh full-desktop screenshot, the built-in
screen is at `0,0` and nothing moved.

### What was tried, in order

| Client / path | Result on this machine (KWin 6.8.3, libkscreen 6.8.3, Intel Arc 140V on `xe`, kernel 7.3.6) |
|---|---|
| `kscreen-doctor output.eDP-1.position.300,0` | exit 0, no change, no journal line |
| `kscreen-doctor output.Virtual-Monitor.position.-1349,0` | `applying config failed! Position of enabled output … is negative` |
| `kscreenctl eDP-1 set-position 300 0` (Plasma 6.5+ tool) | exit 0, no change |
| `kscreenctl Virtual-Monitor left-of eDP-1` (normalises the whole layout atomically) | the virtual output moves to `0,0`; the panel stays at `0,0`, so they overlap |
| `kscreenctl eDP-1 set-enabled false` | exit 0, output stays enabled |
| KDE display KCM drag + Apply | picture changes, geometry does not |
| panel as the **only** connected output, every Sunbeam and krfb unit stopped | still `0,0` |
| a stored `setups` entry with the panel at `1349,0` + login / output hotplug | not replayed |
| a compositor restart (fresh KWin, nothing else running) | identical refusals |

During an apply the compositor logs `Key repeat discarded, Wayland compositor doesn't seem
to be processing events fast enough!` in bursts, and earlier in the session
`The main thread was hanging temporarily!`. The apply is accepted by the protocol handler,
the compositor stalls, and the change is dropped — including the trivial ones (`enabled`,
position) that require no modeset. Scale, mode, brightness and rotation on the same output
apply instantly, so it is specifically global-layout state that never lands.

Nothing in the shipped KWin source pins the panel: `outputmanagement_v2.cpp` only rejects
negative or absurd coordinates and both the DRM and virtual backends copy `props->pos` into
their next state. That makes this a compositor or driver fault rather than a rule, and it
is not something a client can work around.

### Consequence for this app

`displays.layout.set` with `left`/`above` is refused in plain words, the display is put
back on the right, and the drop hint says so before the drop. The refusal is verified by
re-reading the layout after the compositor returns, never by trusting an exit code.

