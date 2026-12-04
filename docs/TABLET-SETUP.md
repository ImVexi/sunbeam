# Tablet setup Guide for Sunbeam Streaming

**Last Updated:** November 30, 2026  
**Target Device:** any iPad running Moonlight on iPadOS 16 or later. Written and tested against an iPad Air 11-inch (2360x1640).  
**Scope:** Configuring iPad settings to maximize Moonlight passthrough and minimize OS gesture interception

---

## Quick Setup (5 minutes)

### 1. Install Moonlight
1. Open **App Store** on iPad
2. Search for "Moonlight" (by Moonlight Stream team, official)
3. Tap **Get** → authenticate with Face ID or Apple ID
4. Wait for installation (~2 minutes)

### 2. Optimize Settings for Streaming
Follow the section **"Disable Interfering Gestures"** below.

### 3. Connect to Linux Host
1. Open **Moonlight** app
2. Tap **Add Host** (or **Discover**)
3. Enter Linux laptop IP (or select from discovered list)
4. Authorize on the Linux host when prompted
5. Tap the host to start streaming

### 4. Test Touch Input
- Tap a button on the Linux desktop
- Try a two-finger scroll
- Verify clicks and text input work
- Note which edge swipes are captured by iOS (expected: bottom, top-right)

---

## Moonlight Client Settings (Touch & Display)

### Display Resolution

**Recommended:** Match your iPad's native resolution for crisp UI.

**iPad Air 11" (2360×1640):**
1. In Moonlight: **Settings** (gear icon) → **Resolution & Codec**
2. Select **2360 × 1640** if available, or highest match to native
3. Codec: **H.264** (most compatible) or **H.265** (lower bitrate, may impact CPU)
4. **Apply** and reconnect

**Why:** Moonlight stretches non-native resolutions, causing text blur and touch misalignment. Using native resolution ensures sharp UI and accurate pointer positioning.

### Touch Mode

**Recommended: Enabled (default)**

1. **Settings** (gear icon) → **Input Settings**
2. Ensure **Touch Input** is enabled (should be default)
3. If disabled, toggle **ON**

**What it does:** Routes iPad touch events back to Linux as uinput device (absolute coordinates). Without this, touch does not reach the Linux host.

### Optimize Game Settings (Optional)

1. **Settings** → **Optimize Game Settings**
2. Toggle based on your use case:
   - **If streaming a desktop GUI:** OFF (use full bitrate, uncompressed UI)
   - **If streaming a game:** ON (prioritizes smooth motion over detail)

---

## Disable Interfering Gestures (Critical for Streaming)

### Step 1: Multitasking & Gestures

**Navigation:** Settings (gear icon on home screen) → **Multitasking & Gestures**

| Gesture | Setting Name | Current | Desired | Why |
|---------|---|---|---|---|
| 4–5 Finger Gestures | "Four & Five Finger App Switching" | Usually ON | **Turn OFF** | Prevents pinch-to-Home and 4-finger swipe interference |
| 3-Finger Edit Gestures | "Productivity Gestures" | Usually ON | **Turn OFF** | Disables Undo/Redo/Copy/Paste gestures; use keyboard instead |
| Shake to Undo | "Shake to Undo" | Usually ON | **Turn OFF** | Prevents accidental Undo from iPad movement |
| Corner Swipe Action | "Swipe Finger from Corner" | Usually Screenshot or Quick Note | **Configure or Note** | Gesture cannot be fully disabled; configure to your preference or accept it may trigger |

**Visual guide:**
- Settings gear → Multitasking & Gestures
- Look for toggle switches (blue = ON, gray = OFF)
- Flip all four to gray (OFF)

### Step 2: Siri Activation

**Navigation:** Settings → **Siri & Search**

| Trigger | Setting Name | Current | Desired | Why |
|---|---|---|---|---|
| Voice ("Hey Siri") | "Listen for 'Hey Siri'" | Usually ON | **Turn OFF** | Prevents Siri activating mid-stream |
| Button Press | "Press Top Button for Siri" | Usually ON | **Turn OFF** | Frees top button for other uses |

**Note:** If you want to keep Siri enabled, it's not critical — but disabling reduces accidental triggers while streaming.

### Step 3: Guided Access (Optional Advanced Feature)

Guided Access can suppress system gestures while Moonlight is streaming. **This feature is UNVERIFIED with Moonlight on this hardware.**

**Setup (if you want to try it):**

1. Settings → **Accessibility** → **Guided Access**
2. Toggle **ON**
3. Tap **Passcode Settings** → **Set Guided Access Passcode** (choose a 4-6 digit code or use Face ID)

**To activate during streaming:**
1. While in Moonlight, triple-click the **Top/Side Button** (the physical button on the iPad's side)
2. Guided Access session starts
3. Try tapping system gesture zones (bottom edge, top-right corner) — OS gestures should not trigger
4. To exit: triple-click Top/Side Button → enter passcode or use Face ID

**Caveat:** This may **not** suppress system gestures entirely; Apple's implementation may keep them active regardless. Test before relying on it.

---

## Known Limitations

### What Cannot Be Blocked (Always Active)

✗ **Bottom Edge Swipe** (Go Home)  
↳ Swipe up from bottom of screen → returns to Home; cannot be disabled  
↳ **Workaround:** Use on-screen Linux buttons or external keyboard for critical commands

✗ **Top-Right Swipe** (Control Center)  
↳ Swipe down from top-right corner → opens Control Center; cannot be disabled  
↳ **Workaround:** Avoid placing critical UI in top-right 50 pixels

✗ **Physical Button Combos** (Accessibility, Screenshot)  
↳ Triple-click top button → toggles accessibility  
↳ Top button + Volume → takes screenshot; cannot be disabled  
↳ **Workaround:** Be aware of these before using those buttons

✗ **Touch & Hold** (Long Press)  
↳ Holding your finger triggers context menus and edit mode; cannot be disabled  
↳ **Workaround:** Use short taps (< 500ms) for primary interaction; long-press is built-in

---

## Troubleshooting

### "My swipes are going to iOS, not the Linux app"

**Cause:** You're swiping in a system gesture zone (bottom 50pt, top-right corner 60pt).

**Fix:**
1. Confirm you've disabled **Multitasking & Gestures** in Settings (Step 1 above)
2. Avoid swiping at screen edges; use on-screen buttons or keyboard shortcuts instead
3. If swiping is essential, use **three-finger swipes** (after disabling Productivity Gestures) or **external controller**

### "Touch input stopped working"

**Cause:** Touch mode disabled in Moonlight or /dev/uinput permission issue on Linux host.

**Fix on iPad:**
1. In Moonlight: **Settings** → **Input Settings** → ensure **Touch Input** is ON
2. Disconnect and reconnect to the host
3. If still broken, check Linux host logs (see Linux troubleshooting in main README)

### "My touches are landing in the wrong place on the screen"

**Cause:** Display resolution mismatch (e.g., Moonlight capturing 1920×1080 but iPad is 2360×1640).

**Fix:**
1. In Moonlight: **Settings** → **Resolution & Codec**
2. Select **2360 × 1640** (iPad Air 11" native)
3. Reconnect

**Why this matters:** Sunshine reports pointer positions in captured resolution; if Moonlight is capturing at a different res than the iPad's physical pixels, touch coordinates are scaled incorrectly.

### "Siri keeps activating when I'm streaming"

**Cause:** "Hey Siri" or Top Button for Siri still enabled.

**Fix:**
1. Settings → **Siri & Search**
2. Toggle OFF: "Listen for 'Hey Siri'" and "Press Top Button for Siri"
3. Test by speaking "Siri" → should not activate

### "Screenshots are accidentally triggering"

**Cause:** Accidentally pressing Top Button + Volume while using the iPad.

**Fix:**
1. Be aware of button placement (top/side button + volume up = screenshot)
2. If critical, use Guided Access to suppress button presses (see Step 3 above; UNVERIFIED)
3. Or simply accept it as a known limitation and work around it

---

## Display Settings (Optional Tweaks)

### Text Size & Zoom

If 2360×1640 is too small:
1. Settings → **Display & Brightness** → **Text Size** (adjust slider)
2. Or: Settings → **Display & Brightness** → **Zoom** (toggle to Zoomed for larger UI)

**Trade-off:** Zoomed mode may reduce visible desktop area.

### Brightness & Auto-Lock

**Recommended:**
1. Settings → **Display & Brightness** → **Auto-Lock** → **Never** (while streaming for long sessions)
2. Brightness: Adjust to your preference (or enable **True Tone** / **Night Shift** for eye comfort)

---

## Multitasking on iPad (Split View & Slide Over)

### Can you use Moonlight in Split View?

**Yes, but with caveats:**
- Moonlight can run in Split View or Slide Over (share screen with another app)
- **Touch input:** May be mapped incorrectly to the smaller Moonlight window
- **Recommended:** Use **Full Screen** for best touch accuracy

### How to test Split View:
1. Open Moonlight (full screen)
2. Swipe from right edge to open app switcher
3. Drag an app onto the right side → Moonlight moves to left half
4. Try touching: Coordinates should be relative to the Moonlight window, not full iPad screen

**If touches are wrong in Split View:** Revert to full-screen Moonlight for streaming sessions.

---

## Keyboard Shortcuts on iPad (If Using External Keyboard)

### Moonlight + iPad Keyboard Support

If you've connected an external Bluetooth keyboard to the iPad:
- **Cmd+Q:** Quit Moonlight
- **Cmd+Tab:** Switch between apps (not Moonlight stream)
- **Escape:** Exit full screen
- **Cmd+Left/Right Arrow:** Swipe gesture alternative (passthrough to host)

**Note:** iOS keyboard cannot send modifier keys to Moonlight (no Ctrl/Alt/Cmd passthrough in Moonlight iOS v5.0+). This is an iOS limitation, not a bug. Linux apps must handle commands via GUI buttons or mouse clicks.

---

## Network Configuration

### Wi-Fi vs. USB-C vs. Ethernet (Connection Quality)

| Connection | Setup | Throughput | Latency | Recommended Use |
|---|---|---|---|---|
| **Wi-Fi** | Wireless (no cable) | ~39 Mbps HEVC | ~3ms | Casual use, games at 60 FPS |
| **USB-C (CDC-NCM)** | iPad USB-C cable → Laptop | ~100 Mbps | ~2ms | High-bitrate desktop or competitive games |
| **Ethernet** | iPad USB-C → Ethernet adapter → Laptop | ~400+ Mbps | ~1ms | Best for sustained streaming |

**Choose:**
- **Gaming or interactive work:** USB-C or Ethernet (lower latency)
- **Casual browsing or reading:** Wi-Fi (convenient, no cable)

The connection is configured on the **Linux host**, not the iPad. See the main README for network setup.

---

## Final Checklist

Before declaring your setup complete:

- [ ] Moonlight app installed from App Store
- [ ] Display resolution set to 2360 × 1640 (or native iPad resolution)
- [ ] Touch Input enabled in Moonlight Settings
- [ ] Multitasking & Gestures disabled in iPad Settings
- [ ] Siri voice/button activation disabled in iPad Settings
- [ ] Connected to Linux host (Sunshine server running)
- [ ] Tested a tap on Linux desktop → verified it works
- [ ] Tested a two-finger scroll → verified it works
- [ ] Tried bottom-edge swipe → confirmed iOS captures it (expected)
- [ ] Tried top-right swipe → confirmed iOS captures it (expected)
- [ ] Keyboard or external controller connected (if planning to use it)

✓ **You're done! Your iPad is ready for Sunbeam.**

---

## References

- **Moonlight-iOS GitHub:** https://github.com/MoonLight-Stream/Moonlight-iOS
- **Apple Accessibility (Guided Access):** https://www.apple.com/accessibility/
- **Main Sunbeam README:** See docs/ARCHITECTURE.md and project root README.md for Linux-side setup

## Virtual display (extended / solo desktop) on Plasma 6.8

Sunshine can only ever ask a portal for an existing **monitor**; it cannot create one. KWin can,
but only for a krfb/RDP client, and only if `~/.config/kwinoutputconfig.json` holds no stale
`Virtual-*` entries — a dead entry recorded as enabled blocks every new virtual output, with the
request still reporting success.

Setup, in order:

1. `vdisplay start` — creates the `Virtual-Monitor` output for the session and removes it again on
   disconnect. The `krfb-virtualmonitor` unit is deliberately **not enabled**: an enabled unit
   starts a phantom monitor at every login whether or not anyone is streaming. `vdisplay` owns
   the unit's lifecycle; `scripts/kwin-virtual-display.sh prune` clears stale `Virtual-*` entries
   from KWin's saved config.
2. Sunshine: `capture = kwin` and `output_name = Virtual-Monitor`.
   `capture = portal`, `kms` and `virtual` all fail here; `kwin` is the KWin screencast backend.
3. Extended: panel stays primary at the origin and the virtual output is placed at the panel's
   reported width. Solo: the internal connector is switched off at DRM level first, then the
   desktop moves to the virtual output.

Measured behaviour of the virtual output (2026-11-30, Plasma 6.8.3, Intel Arc 130V):

- **Arbitrary sizes are accepted.** `--resolution WxH` produced exact outputs for 1920x1080,
  2560x1440, 3840x2160, 3440x1440 (ultrawide), 1640x2360 (portrait) and 2360x1640, each confirmed
  in `kscreen-doctor -o` as a single mode `WxH@60.00`.
- **Refresh is 60 Hz, fixed.** Asking for `@90` or `@120` still yields `@60.00`; the request is
  accepted and ignored by krfb/KWin. There is no higher mode to select afterwards.
- **Scale is set after creation**, not at creation: the monitor is created at the pixel size, then
  `output.<name>.scale.<n>` adjusts the logical size.
- **Changing size recreates the monitor.** Its mode list holds exactly one entry, so there is
  nothing to switch to in place; the saved virtual entry must be dropped first or the new one
  fails to configure.

Control it with `scripts/vdisplay` (installed to `~/.local/bin/vdisplay`):

```
vdisplay res 2360x1640            # exact size
vdisplay res 1640x2360 --scale 2  # portrait, 2x UI scale
vdisplay preset ipad|1080p|1440p|4k
vdisplay custom work 3440x1440    # saved custom size
vdisplay client                   # SUNSHINE_CLIENT_WIDTH/HEIGHT from Sunshine's prep command
vdisplay mode extended|only|mirror
vdisplay status
```

`vdisplay client` reads `SUNSHINE_CLIENT_WIDTH`, `SUNSHINE_CLIENT_HEIGHT` and
`SUNSHINE_CLIENT_FPS`, so a prep command can size the desktop to whatever the connecting device
actually asked for. A manual size (`vdisplay res`) sets `manual=1` and takes priority over it.

## Layout: extended and solo (measured)

- The **panel is pinned at 0,0** and refuses to move; only the virtual output accepts a position
  change. Extended is therefore: panel primary at the origin, iPad immediately to its right.
- One position change per pass. Sending `position.0,0` and then the real offset in quick succession
  makes KWin drop the second one **without an error** — read the geometry back and retry.
- Solo mode needs the connector off the bus **before** the desktop is moved, or the panel keeps
  priority 1 and the position change is refused.
- The only trustworthy check of the layout is the desktop bounding box from a screenshot:
  panel only = `1920x1200`, extended = `4280x1640`, iPad only = `2360x1640`. `kscreen-doctor -o` will
  happily print "enabled" for an output that contributes nothing to the desktop.
- Recovery is the guard timer: `vdisplay reconcile` runs every 5 seconds and restores the panel
  only when no client is streaming. `vd-guard-hold` marks a live session; `vd-panel.state`
  records the connector and backlight to restore.

## Solo mode, the mechanism that actually works

KScreen will not disable the last physical output, and after a failed attempt it drops `eDP-1` from
its output list entirely (`Output with name or uuid eDP-1 not found`), leaving the machine blind.
Force the connector offline at DRM level instead — the compositor then simply stops seeing it:

```
printf 'off\n' > /sys/class/drm/card0-eDP-1/status   # status: connected -> disconnected
printf '4\n'   > /sys/class/backlight/intel_backlight/bl_power   # backlight off
printf 'on\n'  > /sys/class/drm/card0-eDP-1/status   # restore
printf '0\n'   > /sys/class/backlight/intel_backlight/bl_power
```

Order matters in both directions: create and enable the virtual output **before** dimming the panel
(so the desktop has somewhere to live), and power the panel back **before** destroying the virtual
(output restoration first, teardown second). Both directions verified on this laptop:
`status: disconnected / bl_power: 4` with the desktop at 2360x1640 solo, and `connected / 0` back.

Sources reviewed (all three agree on this shape): `Lord-Valen/sunshine-kde-virtual-display`
(krfb + `capture = kwin`, snapshot of disabled outputs, reconcile on crashed session),
`khoipm06/linux-sidecar` (DRM connector `off` + `bl_power 4`, restore getty before unblanking),
`vinnavannewton/project-monitorize` (virtual display manager using the same KWin virtual outputs).
