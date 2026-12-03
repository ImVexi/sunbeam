# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **Resolution picker.** The virtual output's size is chosen in the UI and written to
  `vdisplay.conf`; "Match this device" hands sizing back to the connecting client. The
  extended-layout offset now follows the panel's reported width instead of the constant
  `2360`, which was wrong on any panel that was not the iPad's width.
- **Gesture editor.** Bindings are validated against the zones iPadOS keeps for itself —
  the bottom edge (home, app switcher, dock, expose), the top edge, and both top corners.
  A binding placed there never arrives, so the editor refuses it and says which iOS
  gesture owns the area. Three-finger horizontal swipes are refused for the same reason
  (undo/redo). Bindings and their commands are stored in `~/.config/ipad-bridge/gestures.json`.
- **Telemetry dashboard.** Per-metric rows with health and a plain-English reason, CSV
  export, and a redaction pass for MAC addresses, IP addresses, SSIDs and usernames.
- **Hotspot configuration.** Band, channel, width, mode, security and TX power offered
  strictly from the capability matrix read off the adapter, with a reason for every
  refusal (DFS, no-IR, indoor-only, firmware-disabled), an `nmcli` argv preview, and a
  0-100 channel health score. Settings are saved; nothing is applied without the user
  pressing the button, because replacing the client connection can cut the session.
- **Floating control strip** (opt-in): desktop, keyboard, next workspace, exit.

### Fixed

- **Extended mode tried to move the internal panel.** The planner asked for
  `output.eDP-1.position.2360,0` and priority 2. KWin pins the panel at `0,0` and drops the
  request, leaving both outputs stacked at the origin. The panel now stays primary at the
  origin and the virtual output is placed at the panel's own width.
- **Solo mode asserted the origin before freeing it.** With the panel still on the bus at
  `0,0`, the position command was refused and the virtual output stayed at `1920,0` —
  primary, but with the desktop origin off the streamed area. The connector is switched
  off first, then the position is set, with one retry.
- **Every successful solo switch exited non-zero.** A disabled connector disappears from
  `kscreen-doctor -o` entirely; the verifier read that as "panel still enabled".
- **Unavailable telemetry read as healthy.** A metric that could not be collected was
  reported `ok`, which is how a dashboard lies. It is now `warn` with its reason.
- **Telemetry thresholds never fired.** They were keyed on `cpu_usage_pct`/`memory_usage_pct`
  while the collectors emit `cpu_load_percent`/`ram_used_percent`.
- **Redaction missed SSIDs and ate the label.** The IPv6 pattern matched any
  colon-terminated word, so `SSID:` became `SSI[REDACTED_IPV6]:` and the SSID rule never
  matched. Usernames are now redacted when labelled.
- **Hotspot suggestions were invented.** `health()` ranked hardcoded channel tables
  (`1/6/11`, the UNII list) instead of the adapter's legal channels, and TX power was
  capped by `max(20, 30)` — a constant, not regulation. Both now come from the matrix.
- **The SSID leaked in git history.** `git filter-repo` on the repository replaced it in
  every revision; no remote existed, so nothing was published.
- Inert switches removed from the ergonomics card: a toggle with nothing behind it is
  worse than an absent feature.

### Notes

- Gesture bindings are stored and validated; the host-side touch listener that would fire
  them is not implemented, and nothing here pretends otherwise. See TODO.
- Multi-device (two clients at once) still needs a second Sunshine instance and its own
  virtual output; documented in `docs/VOIDLINK-EVALUATION.md`, not implemented.


- **Solo mode never switched the internal display off.** It called `kscreen-doctor
  output.<panel>.disable`, which KWin accepts, exits 0 for, and ignores — the panel stayed
  lit holding priority 1. Display switching now writes the DRM connector's `status`
  attribute through a narrow privileged helper (`packaging/display-priv`), which removes
  the output below the compositor. Reads the result back instead of trusting exit codes.
- **The iPad never became the primary display.** With the panel still on the bus at `0,0`
  holding priority 1, no priority change for the virtual output could apply. The connector
  is switched off first, then the layout is planned a second time against the new output
  list.
- **Solo mode hardcoded the internal panel.** `disable_targets()` now enumerates real
  connected outputs, the UI offers a picker (internal panel first), and the choice persists
  in `~/.config/ipad-bridge/display.conf`.
- **`Virtual-Monitor` was not recognised as the stream output.** Only the portal's
  `Virtual-virtual-xdp-kde-` prefix matched, so with krfb's virtual monitor live the app
  saw no stream and planned nothing for any mode. `Virtual-<n>` (vkms) is still excluded.

### Added

- `app/core/connectors.py`: DRM connector scanning, target selection, and verified state
  changes.
- `packaging/display-priv`: root helper limited to one connector name and `on|off`, or
  `backlight 0|4`; installed with an enumerated sudoers grant.
- **Documentation:** Comprehensive iPadOS gesture conflict analysis (research/IPADOS-GESTURES.md) detailing 22 system gestures, 9 non-disableable edge-based controls, and recommended Linux-side gesture bindings
- **Documentation:** iPad setup guide (docs/IPAD-SETUP.md) with Moonlight configuration, Settings optimization to disable interfering gestures, and troubleshooting steps
- **Documentation:** Touch test checklist (docs/TOUCH-TEST-CHECKLIST.md) for 5-minute hands-on validation of touch input, edge gestures, and display modes

## [0.1.0] - 2026-11-30

### Added

#### Connection Detection
- USB-C connection detection and status monitoring
- Ethernet connection detection and status monitoring
- Wi-Fi connection detection and status monitoring
- Automatic connection state tracking and reporting

#### Display Mode Management
- Idle mode support for power-saving display states
- Extended mode for multi-display configurations
- Display-only mode for dedicated display output
- Seamless mode switching based on user input and connection state

#### Sunshine Server Control
- Start/stop Sunshine streaming server on demand
- Automatic server lifecycle management
- Server status monitoring and health checks
- Integration with system streaming infrastructure

#### Telemetry Collectors
- Link quality metrics collection and reporting
- Network traffic monitoring and analytics
- Latency measurement and tracking
- Laptop system metrics collection
- Stream performance metrics collection

#### Input Support
- Touch input handling and gesture recognition
- Keyboard shortcuts for common operations
- Multi-modal input coordination

### Initial Release Features
- Full system integration with remote streaming workflows
- Real-time connection status monitoring
- Privileged action execution via polkit integration
- Metrics telemetry pipeline for performance analytics
- Seamless device input routing

[0.1.0]: https://github.com/example/ipad-bridge/releases/tag/v0.1.0
