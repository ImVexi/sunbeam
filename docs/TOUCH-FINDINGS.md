# Touch findings — host side

Measured on the target laptop, not assumed.

## Environment

| Item | Value |
|---|---|
| Distro | CachyOS |
| Kernel | 7.3.6-3-cachyos |
| Session | Wayland (`XDG_SESSION_TYPE=wayland`), KDE Plasma (`XDG_CURRENT_DESKTOP=KDE`) |
| KWin | 6.8.3 |
| Sunshine | local patched build, reports `0.0.0-dirty` (source build, not the distro package) |
| Portal | `/usr/lib/xdg-desktop-portal-kde` patched to request 2360x1640 instead of 1920x1080 |

X11 is not in play: the session is Wayland, so `MOZ_USE_XINPUT2` and X11 touch flags are irrelevant
here. They are documented below only for the case where someone runs this project on X11.

## Devices

`libinput list-devices` reports two touch-capable devices:

```
Wacom HID 53FE Finger        cap:t   size 345x215mm  ntouches 10   calib    <- built-in panel touchscreen
libvirtualhid Touchscreen    cap:t                    ntouches 16   calib    <- Sunshine's passthrough device
```

Two facts follow:

1. **Real touch events reach the compositor.** Both devices register as `cap:t` (touch), not as
   relative pointers. `libinput debug-events --device /dev/input/event21` opens the Sunshine device
   cleanly and reports `DEVICE_ADDED ... cap:t`.
2. **The built-in touchscreen reports a physical size; the Sunshine device does not.** KWin matches a
   touchscreen to an output using that size (aspect ratio). A device with no size has nothing to match
   on, so it falls back to the primary output. This is why the streamed touch surface must make the
   virtual display primary, not merely enabled.

`libinput` the CLI is not in the library package on Arch/CachyOS; it lives in `libinput-tools`. The
probe scripts must check for that binary rather than for the library.

## Why swiping selects text

Swipe-to-select is the signature of **mouse emulation**, not of touch. When an application does not
consume touch events, the compositor or the toolkit synthesises press-drag-release from the touch
stream, and in a text-bearing surface that drag is a text selection.

Causes, in order of likelihood:

- The app runs under XWayland (Chromium/Electron without `--ozone-platform-hint`), where touch arrives
  as emulated mouse.
- The touch device is mapped to the wrong output, so the pointer lands on the panel while the finger
  is on the iPad — drags then select whatever text happens to sit under the synthesised cursor.
- The app has no touch scrolling implementation at all (many Electron apps, Discord among them);
  a two-finger drag is then reported as a wheel-less drag and selects text.

## Changes applied (host)

| Change | File | Revert |
|---|---|---|
| Chromium runs Wayland-native and consumes touch | `~/.config/chromium-flags.conf` | delete the file |
| Firefox forced to native Wayland | `~/.config/environment.d/50-touch.conf` | delete the file |
| Virtual output pinned to scale 1.0 | `~/.local/bin/vd-position.sh` (`SCALE=1.0`) | edit back to another value |

Backups: `~/.config-backups/ipad-bridge-<timestamp>/`.

`environment.d` requires a re-login to take effect; `chromium-flags.conf` takes effect on next launch.

## Scale versus pointer accuracy

Sunshine computes absolute pointer positions in the captured (physical) pixel space, while KWin
interprets them in logical space. With output scale N, a touch or click lands N times too far from the
origin. There is no Sunshine setting to compensate. Consequence: the virtual display must run at
scale 1.0 for input to line up. Larger UI must therefore come from font/theme sizes, or from a tablet
layout with bigger controls — not from display scaling.

## On-screen keyboard

`kwinrc` already has `InputMethod=plasma-keyboard`, and `plasma-keyboard 6.8.3` is installed. Plasma
shows it on demand; Moonlight's own iOS keyboard is a separate path and cannot send modifiers (no
Ctrl/Alt), which is why the dashboard exposes injected key combinations instead.

## Open items

- Long-press-for-right-click and touchpad-style gestures need a session test with a finger on glass.
- Whether Chromium's touch scrolling actually engages on this build is unverified until tested on the
  iPad; the flag is necessary but not proven sufficient.
- Electron apps (Discord) will likely still not scroll by touch; that is an app limitation, not a host
  misconfiguration.
