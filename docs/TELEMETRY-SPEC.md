# Telemetry dashboard — requirements and data sources

An add-on to the main app: live, honest measurement of the link, the stream and both machines,
plus a display-only information screen for the laptop panel while the iPad is the only desktop.

## Non-negotiable rules

1. **Never invent a number.** Every metric is either measured, marked `unavailable` with a reason,
   or explicitly labelled an estimate. No silent interpolation, no extrapolated "typical" values.
2. **No secrets in logs or exports.** Passwords, PINs and tokens never reach the log. Exported CSV
   and diagnostics redact IP addresses, MAC addresses and device IDs by default, with an explicit
   opt-in switch to keep them.
3. **Speed tests never run automatically during a stream.** They are a tap, always, because they
   saturate the link being measured.
4. **Lightweight.** The collector must be measurable itself: report its own CPU time and cycle cost
   so the overhead claim is verifiable rather than asserted.

## Display

- Laptop screen, iPad screen, or both. Full dashboard or a small movable overlay on the streamed
  desktop.
- The overlay must be touch-friendly (>= 44 px targets) and draggable with a finger, remembering its
  position.

## Metrics and where each comes from

| Group | Metric | Source | Notes |
|---|---|---|---|
| Overview | connection type | `nmcli device status`, sysfs `idVendor` | usb-c / ethernet / wifi / none |
| | display mode | KScreen plan state | idle / extended / only |
| | session uptime | first CLIENT event timestamp | monotonic clock, survives log truncation |
| | health score + bottleneck | derived | must name the limiting factor in plain English |
| Link (Wi-Fi) | signal, noise | `iw dev wlan0 link`, `station dump` | dBm |
| | band, channel, width | `iw dev info` | |
| | TX/RX rate, retries | `station dump` | retries are cumulative; report delta |
| Link (wired/USB) | negotiated speed | `ethtool` or sysfs `speed` | `unavailable` if the driver does not expose it |
| Traffic | live up/down | `/proc/net/dev` deltas per interface | delta/interval, labelled as measured over that interval |
| | peak, average, total | derived from the same samples | session-scoped |
| | loss, drops | `/proc/net/dev` drop/error counters | |
| Latency | ping, jitter, min/avg/max, spikes | ICMP to the iPad, or RTT from the stream if ICMP is blocked | spikes threshold documented |
| Stream | resolution, fps target vs actual, bitrate, codec, HDR | Sunshine log lines | actual fps only if the log reports it; otherwise `unavailable` |
| | dropped frames, capture/encode time | Sunshine log | `unavailable` when absent rather than zero |
| | decode time | Moonlight overlay only | host cannot see it; show `unavailable` with that reason |
| Laptop | CPU, GPU, encoder load | `/proc/stat`, `/sys/class/drm/card*/device/gpu_busy_percent`, VAAPI context | |
| | RAM, temps, fans, power | `/proc/meminfo`, `/sys/class/hwmon/*` | fan RPM often absent on laptops |
| | battery, charge/drain | `/sys/class/power_supply/BAT*` | power_now in microwatts where available |
| iPad | IP, connection state | DHCP lease / ARP / nmcli | |
| | battery, charging | not readable | `unavailable`, reason: iPadOS exposes no host-side API |

## Features

- Live graphs (rolling window), history, session logs, CSV export, adjustable refresh rate,
  show/hide and reorder metrics, threshold alerts.
- One-tap speed test (OpenSpeedTest or an equivalent local endpoint), side-by-side USB-C vs Ethernet
  vs Wi-Fi comparison from stored results, and a bitrate suggestion derived from the measured result.

## Information panel in iPad Only mode

Requirement: while the iPad is the only usable desktop, the laptop panel can optionally come back as
a **display-only information screen**.

- Content: the fullscreen dashboard only. No desktop, no panels, no notification popups.
- Input to that screen is blocked: laptop touchscreen ignored, pointer and keyboard focus kept off it,
  windows cannot open on it or move to it.
- Input for the iPad session keeps working: an external keyboard or mouse must still act on the iPad
  display only.
- It becomes usable again only when the mode changes from the iPad side or the app. The force-restore
  shortcut remains the emergency exit.
- Turning telemetry off while in iPad Only turns the panel off again.
- Restore normal display and input on disconnect, crash or app exit.

### How KDE can and cannot do this

- **Possible:** enable the panel, place it, keep the virtual output primary, and show a fullscreen
  window on the panel — a Qt window with `WindowStaysOnTop`, `FullScreen`, no focus
  (`Qt::WindowDoesNotAcceptFocus`), set as a layer-shell style surface scope via KWin window rules.
- **Partial:** KWin window rules can force a window onto a specific output and keep it above others,
  but Plasma does not offer a true "kiosk output" primitive. Non-notified windows still exist on the
  same activity; a rule that matches "everything except the dashboard" is fragile.
- **Not possible cleanly:** globally blocking pointer entry to one output while leaving the other
  interactive, without a compositor feature. Wayland has no per-output input barrier. Practical
  approximation: keep the panel disabled for input by never giving it focus, and let the pointer
  cross onto it while ignoring clicks (KWin cannot drop that today).
- **Documented limits go in the README**, with the approximation stated plainly rather than implied
  to be complete.

## Acceptance tests

Every metric, every display target, the overlay drag, touch, mouse, keyboard, opening a new window,
mode switching in both directions, disconnect, crash, sleep/wake and reconnect. A metric that reports
a value when its source is absent is a bug, not a tolerance.
