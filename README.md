# Sunbeam

Use an iPad as a second display for a Linux laptop on KDE Plasma 6 Wayland.
Sunbeam creates a virtual KWin output, connects the iPad over USB or a hotspot,
and drives Sunshine, which Moonlight on the iPad connects to. A desktop app and a
web control panel share the same controls.

It is not a Sunshine fork. Sunshine captures and encodes the screen; Sunbeam does
the host-side work Sunshine leaves to the system: creating and removing the virtual
output, choosing the network path, bringing up the access point, switching the
internal panel off in solo mode, and putting the desktop back when the client leaves.

## Screenshots

The web control panel on an iPad in landscape, Glass theme, with a live host.

| Live | Display |
| --- | --- |
| ![Live: topology map, stream controls and live path](docs/screenshots/panel-live.png) | ![Display: screens, touch and session](docs/screenshots/panel-display.png) |
| **Network** | **Devices** |
| ![Network: connection, hotspot, uplink and speed test](docs/screenshots/panel-network.png) | ![Devices: iPad, pairing and input](docs/screenshots/panel-devices.png) |

![More: streaming, telemetry, updates and credentials](docs/screenshots/panel-more.png)

More views in every theme are in [docs/screenshots](docs/screenshots/).

## Requirements

- KDE Plasma 6 on Wayland. Display switching needs Wayland; X11 does not work.
- Python 3.10 or later.
- Sunshine, installed separately.
- NetworkManager (`nmcli`), `kscreen-doctor`, and `iw`.
- `ufw`, if you want Sunbeam to open the streaming ports.
- `krfb-virtualmonitor` from KDE's `krfb` package for the virtual output.
- An iPad running Moonlight.

Tested on one Arch-family laptop (CachyOS) with an Intel GPU and one iPad. See
[docs/SUPPORTED-HARDWARE.md](docs/SUPPORTED-HARDWARE.md) for what is known and
what is only covered by fixture tests.

## Quick start

```bash
git clone https://github.com/ImVexi/sunbeam
cd sunbeam
bash packaging/install.sh install
```

Then:

1. In Sunshine, set `capture = kwin` and `output_name = Virtual-Monitor`, and make
   its prep command `vdisplay start` and its undo command `vdisplay stop`.
2. Start Sunbeam from the desktop menu or with `sunbeam`.
3. Pick a connection: USB-C tether, hotspot, or the local network.
4. Pick a display mode: Extended (panel and iPad) or Only (panel off).
5. On the iPad, open Moonlight, add the host, and pair with the code Sunbeam shows.
6. Open the web panel at `http://<host>:8787` if you want the same controls on the iPad.

## Documentation

- [docs/INSTALL.md](docs/INSTALL.md) — dependencies, install, upgrade, uninstall, purge
- [docs/CONFIGURATION.md](docs/CONFIGURATION.md) — every file and environment variable the app reads
- [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) — symptom, cause, command
- [docs/RECOVERY.md](docs/RECOVERY.md) — black panel, stuck output, leftover hotspot or firewall rules
- [docs/SUPPORTED-HARDWARE.md](docs/SUPPORTED-HARDWARE.md) — tested and untested hardware
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — module map and data flow
- [docs/TABLET-SETUP.md](docs/TABLET-SETUP.md) — Moonlight and iPadOS settings
- [docs/WIFI-CAPABILITIES.md](docs/WIFI-CAPABILITIES.md) — what the Wi-Fi radio can do
- [docs/DESIGN.md](docs/DESIGN.md) — the design rule: read from the system
- [docs/GLOSSARY.md](docs/GLOSSARY.md) — terms used in the UI and docs
- [CONTRIBUTING.md](CONTRIBUTING.md) — development setup and tests

## How it works

- **Virtual output.** `vdisplay start` starts `krfb-virtualmonitor`, which makes KWin
  create an output named `Virtual-Monitor`, then applies position, scale, and priority.
- **Display modes.** Extended keeps the panel on and puts the virtual output to its
  right. Only switches the internal connector off at DRM level before moving the
  desktop to the virtual output. `vdisplay mode mirror` exists for manual use.
- **Solo mode.** KScreen will not disable the last physical output, so the connector
  is taken off the bus through the narrow privileged helper `display-priv`, granted
  by an exact-command sudoers rule.
- **Recovery.** A systemd user timer runs `vdisplay reconcile` every 5 seconds; it
  restores a panel and removes an output only when no client is streaming and the
  state has been stale for a few seconds.
- **Network.** The app prefers USB-C, then direct Ethernet, Wi-Fi, and hotspot, and
  only switches away from a working path after the alternative stays healthy.
- **Web panel.** The aiohttp server listens on `0.0.0.0:8787` over plain HTTP. API
  and websocket requests need a paired token; pairing uses a six-digit code or an
  automatic grant on a link Sunbeam owns (USB or its own hotspot).

## Limitations

- Solo mode and virtual-output control are Plasma 6 Wayland features. X11 and
  Plasma 5 are not supported.
- Backlight control is best effort: this branch's helper writes
  `/sys/class/backlight/intel_backlight`; the connector change is what actually removes
  the panel from the desktop.
- The USB path expects the iPad to expose a CDC-NCM network interface.
- Display privileges are granted for the connectors present at install time. Adding
  a dock or monitor later means re-running the installer.
