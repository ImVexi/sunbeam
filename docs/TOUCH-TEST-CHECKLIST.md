# iPad Touch & Gesture Test Checklist

**Test Duration:** ~5 minutes (hands-on iPad hardware required)  
**Preconditions:** Moonlight connected to Linux host, streaming a desktop with a file manager or text editor open  
**Device:** iPad Air or later, iPadOS 18+

---

## Pre-Test Setup

- [ ] Moonlight app open and streaming (full screen, no Split View)
- [ ] Linux desktop visible on iPad (file manager or text editor running)
- [ ] Multitasking & Gestures disabled in iPad Settings (see docs/IPAD-SETUP.md)
- [ ] Siri disabled (top button for Siri = OFF)
- [ ] Touch Input enabled in Moonlight Settings
- [ ] Timer or watch ready (note test time, compare to baseline if retesting)

---

## Screen-Edge Gesture Tests (Expected Failures)

**Purpose:** Verify that iOS always intercepts edge gestures before Moonlight (this is **expected behavior**).

### Top Edge — Control Center

| Step | Action | Expected Result | Actual Result | PASS/FAIL |
|---|---|---|---|---|
| 1 | Swipe down from top-right corner (down ~2 inches) | **iOS Control Center opens** (not passed to Linux) | ___________________ | [ ] PASS / [ ] FAIL |
| 2 | Note: This gesture cannot be disabled | Control Center opens in real hardware (streamed UI does not respond) | ___________________ | Informational |

**Expected:** Control Center **always** intercepts. ✓ PASS if it does.

### Bottom Edge — Go Home

| Step | Action | Expected Result | Actual Result | PASS/FAIL |
|---|---|---|---|---|
| 1 | Swipe up from bottom of screen (up ~2 inches) | **iOS Home screen appears** (not passed to Linux) | ___________________ | [ ] PASS / [ ] FAIL |
| 2 | Note: This gesture cannot be disabled | Moonlight disconnects or returns to Home (depending on how Moonlight handles it) | ___________________ | Informational |

**Expected:** Home swipe **always** intercepts. ✓ PASS if it does.

### Bottom Lateral — App Switcher

| Step | Action | Expected Result | Actual Result | PASS/FAIL |
|---|---|---|---|---|
| 1 | Swipe left along the bottom edge (bottom-left → bottom-right, ~2-3 inches) | **iOS App Switcher opens** (not passed to Linux) | ___________________ | [ ] PASS / [ ] FAIL |
| 2 | Swipe right along the bottom edge (bottom-right → bottom-left) | **iOS App Switcher opens** in reverse (not passed to Linux) | ___________________ | [ ] PASS / [ ] FAIL |

**Expected:** Lateral swipes **always** intercept at bottom. ✓ PASS if they do.

---

## Single-Touch Tests (Expected to Pass Through)

### Single Tap (Button Click)

| Step | Action | Expected Result | Actual Result | PASS/FAIL |
|---|---|---|---|---|
| 1 | Tap a button in the Linux UI (file manager icon, text editor button, etc.) | Button highlights / activates on Linux desktop | ___________________ | [ ] PASS / [ ] FAIL |
| 2 | Tap a window title bar to focus it | Window comes to front on Linux | ___________________ | [ ] PASS / [ ] FAIL |

**Expected:** Single taps pass through. ✓ PASS if Linux UI responds.

### Text Input

| Step | Action | Expected Result | Actual Result | PASS/FAIL |
|---|---|---|---|---|
| 1 | Tap a text field in a Linux text editor or file manager search box | Text cursor appears in the field | ___________________ | [ ] PASS / [ ] FAIL |
| 2 | Tap-tap-tap a word to highlight it | Word is selected or cursor moves through text | ___________________ | [ ] PASS / [ ] FAIL |
| 3 | On-screen iPad keyboard does NOT appear (Linux handles keyboard input, not iOS) | iPad keyboard does not pop up | ___________________ | [ ] PASS / [ ] FAIL |

**Expected:** Tap → input focus moves to Linux. ✓ PASS if cursor/selection appears.

### Long-Press (Touch & Hold)

| Step | Action | Expected Result | Actual Result | PASS/FAIL |
|---|---|---|---|---|
| 1 | Long-press (hold finger for 1 second) on a file in a Linux file manager | Linux right-click context menu appears (if app supports it) | ___________________ | [ ] PASS / [ ] FAIL |
| 2 | Long-press on a Linux UI element (button, text, window) | Edit mode or context menu activates on Linux | ___________________ | [ ] PASS / [ ] FAIL |

**Expected:** Long-press passes through; iOS touch-and-hold happens on Linux side. ✓ PASS if Linux context menu appears.

---

## Two-Finger Gesture Tests (After Disabling 4/5-Finger Gestures)

**Precondition:** "Four & Five Finger App Switching" disabled in iPad Settings (should already be done per IPAD-SETUP.md).

### Two-Finger Scroll

| Step | Action | Expected Result | Actual Result | PASS/FAIL |
|---|---|---|---|---|
| 1 | Place 2 fingers on the screen, hold them apart ~2 inches | Fingers registered (cursor moves to center point) | ___________________ | [ ] PASS / [ ] FAIL |
| 2 | Drag both fingers downward (maintaining distance) | Linux file list scrolls down (or webpage scrolls down if viewing a web page) | ___________________ | [ ] PASS / [ ] FAIL |
| 3 | Drag both fingers upward | Linux content scrolls up | ___________________ | [ ] PASS / [ ] FAIL |

**Expected:** Two-finger drag passes through as scroll. ✓ PASS if Linux scrolls.

### Two-Finger Pinch (Zoom)

| Step | Action | Expected Result | Actual Result | PASS/FAIL |
|---|---|---|---|---|
| 1 | Place 2 fingers on the screen ~3 inches apart | Fingers registered | ___________________ | [ ] PASS / [ ] FAIL |
| 2 | Pinch inward (move fingers closer together) | Linux zoom out (or magnification decreases, if app supports it) | ___________________ | [ ] PASS / [ ] FAIL |
| 3 | Spread fingers outward (move apart) | Linux zoom in (or magnification increases) | ___________________ | [ ] PASS / [ ] FAIL |

**Expected:** Pinch/spread passes through as scroll wheel or zoom. ✓ PASS if content zooms. **Note:** This may not work in all Linux apps.

---

## Three-Finger Gesture Tests (After Disabling Productivity Gestures)

**Precondition:** "Productivity Gestures" disabled in iPad Settings (should already be done per IPAD-SETUP.md).

### Three-Finger Swipe (Undo/Redo Alternative)

| Step | Action | Expected Result | Actual Result | PASS/FAIL |
|---|---|---|---|---|
| 1 | Make a change in a Linux text editor (type text, delete a file, etc.) | Change is visible on Linux | ___________________ | [ ] PASS / [ ] FAIL |
| 2 | Place 3 fingers on the screen, swipe left | (If disabled: should NOT trigger Linux Undo, stays at current state) **— OR — Undo triggered on Linux if app supports 3-finger left swipe** | ___________________ | [ ] PASS / [ ] FAIL |
| 3 | Note: This should NOT trigger iOS Undo since we disabled Productivity Gestures | iOS does not perform an Undo (Linux behavior only) | ___________________ | Informational |

**Expected:** Three-finger swipe either does nothing (not supported by app) or passes to Linux (if app listens). ✓ PASS if iOS Undo does NOT trigger.

### Three-Finger Tap (Optional, app-dependent)

| Step | Action | Expected Result | Actual Result | PASS/FAIL |
|---|---|---|---|---|
| 1 | Tap with 3 fingers simultaneously on a Linux UI element | No iOS action triggered; Linux behavior depends on app (usually no effect) | ___________________ | [ ] PASS / [ ] FAIL |

**Expected:** 3-finger tap does nothing on iOS or Linux (not a standard gesture). ✓ PASS if iOS does not Undo.

---

## Window Management Tests

### Window Focus (Tap)

| Step | Action | Expected Result | Actual Result | PASS/FAIL |
|---|---|---|---|---|
| 1 | With multiple Linux windows open, tap on a background window | Window comes to front on Linux | ___________________ | [ ] PASS / [ ] FAIL |
| 2 | Tap on another window | Different window comes to front | ___________________ | [ ] PASS / [ ] FAIL |

**Expected:** Tap focuses windows. ✓ PASS if window switching works.

### Window Resize (Drag Handle)

| Step | Action | Expected Result | Actual Result | PASS/FAIL |
|---|---|---|---|---|
| 1 | Locate a window resize handle (corner or edge of window) | Handle is visible | ___________________ | [ ] PASS / [ ] FAIL |
| 2 | Long-press on the resize handle, then drag | Window is resizable (corner/edge follows your finger) | ___________________ | [ ] PASS / [ ] FAIL |

**Expected:** Resize handle drags. ✓ PASS if window resizes. **Note:** Some window managers on Linux may not support touch-based resizing.

### Window Title Bar Drag (Move)

| Step | Action | Expected Result | Actual Result | PASS/FAIL |
|---|---|---|---|---|
| 1 | Long-press on a window's title bar | Title bar is selected (ready to drag) | ___________________ | [ ] PASS / [ ] FAIL |
| 2 | Drag the title bar to a new position | Window moves across the screen | ___________________ | [ ] PASS / [ ] FAIL |

**Expected:** Title bar drag moves window. ✓ PASS if window moves. **Note:** Requires Linux app + KDE Plasma support for touch-based window movement.

---

## Button & Control Tests

### Close Button

| Step | Action | Expected Result | Actual Result | PASS/FAIL |
|---|---|---|---|---|
| 1 | Tap the close button (X) on a Linux window | Window closes on Linux | ___________________ | [ ] PASS / [ ] FAIL |

**Expected:** Close button responds. ✓ PASS if window closes.

### Minimize / Maximize

| Step | Action | Expected Result | Actual Result | PASS/FAIL |
|---|---|---|---|---|
| 1 | Tap the minimize button (—) on a window | Window minimizes to taskbar | ___________________ | [ ] PASS / [ ] FAIL |
| 2 | Tap a minimized window in the taskbar | Window restores to full size | ___________________ | [ ] PASS / [ ] FAIL |
| 3 | Tap the maximize button (□) on a window | Window maximizes to full screen | ___________________ | [ ] PASS / [ ] FAIL |

**Expected:** Window controls respond. ✓ PASS if minimize/maximize works.

### Taskbar / Dock Interaction

| Step | Action | Expected Result | Actual Result | PASS/FAIL |
|---|---|---|---|---|
| 1 | Tap on a taskbar icon to launch or switch apps | App opens or switches in focus | ___________________ | [ ] PASS / [ ] FAIL |
| 2 | Long-press a taskbar icon (if app supports it) | Context menu or preview appears | ___________________ | [ ] PASS / [ ] FAIL |

**Expected:** Taskbar interaction works. ✓ PASS if apps launch/switch.

---

## Display Mode Tests (If iPad Bridge Supports Multiple Modes)

### Extended Mode (Laptop + iPad)

| Step | Action | Expected Result | Actual Result | PASS/FAIL |
|---|---|---|---|---|
| 1 | In iPad Bridge app, switch to Extended display mode | Linux laptop screen visible on laptop + virtual iPad display on iPad | ___________________ | [ ] PASS / [ ] FAIL |
| 2 | Test touch on iPad → Linux virtual display | Touch reaches the virtual display | ___________________ | [ ] PASS / [ ] FAIL |

**Expected:** Extended mode shows dual displays. ✓ PASS if both displays active.

### iPad-Only Mode

| Step | Action | Expected Result | Actual Result | PASS/FAIL |
|---|---|---|---|---|
| 1 | Switch to iPad-Only display mode | Laptop screen may show info panel only; iPad gets full desktop | ___________________ | [ ] PASS / [ ] FAIL |
| 2 | Test touch on iPad | Touch reaches desktop normally | ___________________ | [ ] PASS / [ ] FAIL |

**Expected:** iPad sees full desktop. ✓ PASS if touch works in full-desktop mode.

---

## Edge-Case Tests (Optional)

### Cursor Offset After Reconnect

| Step | Action | Expected Result | Actual Result | PASS/FAIL |
|---|---|---|---|---|
| 1 | Disconnect Moonlight (swipe up to Home or close app) | Stream closes | ___________________ | [ ] PASS / [ ] FAIL |
| 2 | Reconnect Moonlight | Stream resumes | ___________________ | [ ] PASS / [ ] FAIL |
| 3 | Tap a button on Linux UI | Tap lands on expected location (no offset) | ___________________ | [ ] PASS / [ ] FAIL |

**Expected:** Reconnect maintains alignment. ✓ PASS if no offset after reconnect. **Note:** If offset appears, check display resolution (see IPAD-SETUP.md troubleshooting).

### Rapid-Fire Taps

| Step | Action | Expected Result | Actual Result | PASS/FAIL |
|---|---|---|---|---|
| 1 | Rapidly tap the same button on Linux UI (10+ taps in 2 seconds) | Each tap registers; Linux responds to all | ___________________ | [ ] PASS / [ ] FAIL |

**Expected:** High-speed taps register. ✓ PASS if all taps are captured.

### Finger Sliding (Drag & Release)

| Step | Action | Expected Result | Actual Result | PASS/FAIL |
|---|---|---|---|---|
| 1 | Tap and hold on a UI element, then drag your finger across the screen and release | Drag is smooth; element follows your finger | ___________________ | [ ] PASS / [ ] FAIL |

**Expected:** Drag is smooth and responsive. ✓ PASS if drag/release works without lag.

---

## Post-Test Analysis

### Overall Pass Rate

**Count PASS and FAIL results above:**
- **Expected Failures (Edge Gestures):** _____ PASS out of 3
- **Expected Passes (Single/Two-Finger):** _____ PASS out of _____ tests

**Minimum Acceptable:** At least 80% of "Expected Passes" should be PASS.

### Known Limitations to Document

If any tests FAIL unexpectedly, note them here:

| Test Name | Expected | Actual | Workaround |
|---|---|---|---|
| ___________________ | ___________________ | ___________________ | ___________________ |
| ___________________ | ___________________ | ___________________ | ___________________ |

### Hardware Notes

- **iPad model:** _______________
- **iPadOS version:** _______________
- **Moonlight version:** _______________
- **Linux host (from iPad Bridge):** _______________
- **Connection type (Wi-Fi / USB-C / Ethernet):** _______________
- **Network latency (Moonlight app shows this):** ___________ ms
- **Bitrate:** ___________ Mbps

---

## Comparison to Baseline (If Retesting)

**Test Date:** _______________  
**Previous Test Date:** _______________

| Metric | Previous | Current | Change |
|---|---|---|---|
| Edge gesture interception rate | ____% | ____% | [ ] Same / [ ] Improved / [ ] Worse |
| Single-tap response time (perceived) | Good / OK / Slow | Good / OK / Slow | ✓ / ✗ |
| Two-finger scroll smoothness | Good / OK / Jittery | Good / OK / Jittery | ✓ / ✗ |
| Window management responsiveness | Good / OK / Sluggish | Good / OK / Sluggish | ✓ / ✗ |

**Notes on changes:**
_____________________________________________________________________________
_____________________________________________________________________________

---

## Logging Output (For Bug Reports)

If you encounter issues, capture this information:

**On Linux host (while streaming):**
```bash
# Check touch device input
libinput list-devices | grep -A 5 "libvirtualhid"

# Monitor touch events in real-time (Ctrl+C to stop)
libinput debug-events --device /dev/input/event<N>  # Replace <N> with the touch device number

# Check display resolution and scale
kscreen-doctor -o | grep Virtual

# Check Moonlight/Sunshine logs (if applicable)
journalctl --user-unit=sunshine.service -n 50
```

**On iPad (Moonlight app):**
1. Open Moonlight Settings
2. Note: **Stream IP**, **Display Resolution**, **Network Latency**
3. Screenshot the settings screen for bug reports

---

## Handoff to Developers

**If majority of tests PASS:**
✓ Touch pipeline is working correctly. Report any specific failures above.

**If majority of tests FAIL:**
✗ Investigate:
1. Is touch input enabled in Moonlight Settings? (docs/IPAD-SETUP.md)
2. Is `/dev/uinput` accessible on Linux host? (see main README troubleshooting)
3. Is the display resolution correct? (should be 2360×1640 for iPad Air)
4. Are iOS system gestures interfering? (Try Guided Access; see docs/IPAD-SETUP.md)

---

## References

- **iPad Bridge Main README:** See root directory for Linux host configuration
- **iPad Setup Guide:** docs/IPAD-SETUP.md
- **iPadOS Gesture Conflicts:** research/IPADOS-GESTURES.md
- **Moonlight-iOS GitHub:** https://github.com/MoonLight-Stream/Moonlight-iOS
- **Linux Touch Input Troubleshooting:** main README.md > Troubleshooting > Touch Input Not Working
