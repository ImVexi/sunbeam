# iPad Bridge

Connect an iPad to a Linux laptop and use Moonlight to stream the desktop. The app runs on KDE Plasma Wayland and manages a virtual display, network connection, Sunshine streaming server, and display switching in solo mode.

## Documentation

- [docs/INSTALL.md](docs/INSTALL.md) — dependency lists, manual install, verification commands
- [docs/CONFIGURATION.md](docs/CONFIGURATION.md) — every config file, hotspot settings, web panel access
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — how the pieces fit together
- [docs/WIFI-CAPABILITIES.md](docs/WIFI-CAPABILITIES.md) — what the Wi-Fi card can and cannot do

## Relationship to Sunshine

This is not a fork of Sunshine and contains none of its source. Sunshine is the program that
captures the screen and encodes it. This app runs beside it and does the parts Sunshine leaves
to the host system: creating and removing a virtual display on KDE Wayland, choosing the
network path, bringing up the access point, and restoring the desktop when the client leaves.
It reaches Sunshine through its executable and its prep/undo commands.

## Requirements

- Linux distribution with KDE Plasma 6 on Wayland (required for display switching)
- Python 3.10 or later
- Sunshine installed separately (the app configures it, but does not bundle it)
- ufw for firewall rules
- An iPad running the Moonlight app
- System tools: kscreen-doctor, nmcli, iw, vainfo, pw-dump

The app is unverified on distributions other than CachyOS. It does not work on X11 sessions.

## Install

Clone or extract the source and run:

```bash
cd ipad-bridge
bash packaging/install.sh install
```

To install with autostart (runs on login):

```bash
bash packaging/install.sh install --autostart
```

This installs:

- Application venv at `~/.local/share/ipad-bridge/venv`
- Launcher scripts at `~/.local/bin/ipad-bridge` and `~/.local/bin/vdisplay`
- Desktop entry at `~/.local/share/applications/ipad-bridge.desktop`
- Systemd user unit at `~/.config/systemd/user/ipad-bridge.service` (with --autostart)
- Firewall rules via ufw, scoped to the USB and hotspot subnets: TCP 47984-48010, UDP 47998-48010, the panel port 8787, and mDNS 5353/5355 plus DNS 53
- Sudoers entry at `/etc/sudoers.d/ipad-bridge-display` for the display-priv helper

To uninstall:

```bash
bash packaging/install.sh uninstall
```

This removes application files and system units but leaves your configuration in ~/.config/ipad-bridge in place. To remove the configuration too:

```bash
bash packaging/uninstall.sh --purge
```

## First Run

1. Open the app: click the iPad Bridge desktop entry or run `ipad-bridge`
2. Select a network connection (USB-C NCM, hotspot, or Wi-Fi)
3. Choose a display mode: Extended (panel + iPad), Only (iPad only, panel off), or Mirror
4. The app shows Sunshine status and a PIN code
5. On the iPad, open Moonlight, add a host, and pair with the PIN
6. Connect. The app will start the virtual display if needed.

## How It Works

- **Virtual display:** The app creates a virtual KDE Plasma output using krfb-virtualmonitor. This output exists only while the app is running and a client connects.
- **Sunshine prep/undo:** Sunshine runs the app's vdisplay helper before capture starts (prep command) and after the session ends (undo command). These commands create or remove the virtual display.
- **Display modes:** Extended keeps the laptop panel on and places the iPad to the right. Only turns the panel off for exclusive use. Mirror shows the same image on both.
- **Guard timer:** A systemd user timer checks every 5 seconds. It never removes a display while Sunshine is running and a client is on the wire; when the iPad is gone from both the USB link and the hotspot for 5 seconds, it puts the panel back and undoes the solo desktop state.
- **Hotspot:** The app can create an access point for the iPad, or share an existing connection. When several transports are up, it picks one in this order: USB-C, direct Ethernet, Wi-Fi, hotspot, and only switches away from a working path after the alternative has been healthy for several polls.
- **Firewall:** UFW rules allow Sunshine traffic through the USB and hotspot interfaces. Rules are re-applied on every link change.
- **Web panel:** A settings and telemetry panel listens on 0.0.0.0:8787. Every request needs a paired client token; pairing is done from the desktop app. The firewall rules only open 8787 to the USB and hotspot subnets.

## Configuration

Configuration files live in `~/.config/ipad-bridge/` and `~/.config/sunshine/`:

**~/.config/ipad-bridge/display.conf**
```
target=eDP-1
```
Saves which display connector should be turned off in solo mode.

**~/.config/sunshine/vdisplay.conf**
```
width=2360
height=1640
scale=1
mode=extended
manual=1
```
Stores the virtual display resolution, scale, layout mode, and whether to follow the client's requested size or use a manual override.

**~/.config/ipad-bridge/hotspot.json**
```json
{
  "mode": "dedicated",
  "ssid": "iPad Bridge",
  "password": "change-this",
  "security": "wpa2wpa3",
  "band": "5",
  "channel": 0,
  "width": 0,
  "hidden": false,
  "preferred": "auto"
}
```
Access point settings. `channel` and `width` of 0 mean automatic: the app scans nearby
networks, picks the widest quiet block, and records the choice and its reason in
`hotspot-auto.json`.

## Troubleshooting

**Virtual display does not appear**

The app needs the krfb-virtualmonitor portal from KDE Frameworks. Some distributions do not ship it or it may not be available in your Wayland session. Run `which krfb-virtualmonitor` to check. If missing, install the kdeconnect or kde-frameworks package for your distribution. The KDE portal patch mentioned in the docs is not included in this release.

**Sunshine removes the display on the first connect**

Sunshine's undo command runs after the next connection starts. If the vdisplay helper is not found or fails to respond, the undo removes the output under the new client. Check that `~/.local/bin/vdisplay` exists and has execute permission. Verify the sudoers entry with `sudo -l | grep display-priv`.

**Solo mode does not turn off the panel**

The display-priv helper must exist at `/usr/local/lib/ipad-bridge/display-priv` and the sudoers rule must list the exact display connectors present on your machine. The installer generates this rule by scanning `/sys/class/drm` at install time. If you added a display since install (a docking station or external monitor), reinstall the helper: `bash packaging/install.sh install`.

**Hotspot connects but the iPad is unreachable**

The access point may be on a channel the iPad cannot use, or the channel is crowded. Read the hotspot card in the app: it shows the channel and width the radio actually negotiated, and says when a request was narrowed. A 160 MHz request on channel 36 covers 36-64, which crosses DFS channels, so the driver drops to a narrower width; on this hardware an access point on DFS does not start at all. Pick 80 MHz or let automatic choose. Check `dmesg | grep -i dfs` for regulatory messages.

**Firewall rules are not applied**

UFW must be installed and active. Run `sudo ufw status` to verify. If UFW is not running, the rules will not be applied. Restart the app after enabling UFW.

## Limitations

The app was developed and tested on one laptop (Arch-based, KDE Plasma 6 on Wayland) with one iPad. Display switching and video encoding depend on the hardware and drivers present on your machine. The virtual display feature requires KDE Plasma 6 on Wayland and the krfb-virtualmonitor command. The KDE portal patch that improves compatibility is not included.

Display control via the display-priv helper is confined to connectors that exist at `/sys/class/drm` at install time. Portable monitors or USB display adapters added later will not be included in the sudoers grant.

The USB-C path assumes the iPad provides a CDC-NCM network interface. The hotspot assumes a single Wi-Fi card named in the configuration and NetworkManager's access point mode.
