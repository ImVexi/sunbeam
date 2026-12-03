# Installing iPad Bridge

## Supported Setup

- **Display server:** KDE Plasma 6 on Wayland. Display switching requires Wayland.
- **Distro:** Arch-based (using pacman) and Debian/Ubuntu-based distributions; generic installations with pip also work.
- **Python:** 3.10 or later.

## System Dependencies

Install these before running the installer:

### Arch / pacman

```bash
sudo pacman -S kscreen networkmanager iw libva-utils python-virtualenv
```

Sunshine is not in the official repositories. Install `sunshine` or `sunshine-bin` from
the AUR with your AUR helper, and check `sunshine --version` before continuing.

### Debian / Ubuntu / apt

```bash
sudo apt install kscreen network-manager iw vainfo python3-venv
```

Sunshine is not packaged in the Debian or Ubuntu archives either. Install the package
from the Sunshine releases page, then check `sunshine --version`.

| Tool | Purpose |
|------|---------|
| kscreen-doctor | Display switching and layout (required for solo mode) |
| NetworkManager / nmcli | Hotspot creation and network status (required) |
| iw | Wi-Fi capabilities and channel scanning (required) |
| sunshine | Streaming server (required) |
| libva-utils / vainfo | Hardware encoding probe (optional) |
| python3-venv | Virtual environment support (required) |

## Installation Methods

### Using the Installer (Recommended)

```bash
bash packaging/install.sh install [--autostart]
```

The installer will:
- Create a Python virtual environment at `~/.local/share/ipad-bridge/venv`
- Install the app into that venv
- Set up helper scripts, firewall rules, and display switching
- Create a launcher at `~/.local/bin/ipad-bridge` and a desktop entry
- Optionally enable autostart with `--autostart`

For autostart on session login:

```bash
bash packaging/install.sh install --autostart
```

### Manual Installation (Advanced)

For environments where the installer does not work:

#### 1. Create and activate a virtual environment

```bash
python3 -m venv ~/.local/share/ipad-bridge/venv
source ~/.local/share/ipad-bridge/venv/bin/activate
```

#### 2. Install the app

From the repository root:

```bash
pip install .
```

#### 3. Install the virtual display helper

```bash
mkdir -p ~/.local/bin
install -m 0755 scripts/vdisplay ~/.local/bin/vdisplay
```

Optionally install the crash-recovery guard:

```bash
~/.local/bin/vdisplay install
```

#### 4. Configure the firewall (optional)

If ufw is active, allow Sunshine ports:

```bash
sudo install -m 0755 scripts/ipad-bridge-firewall /usr/local/sbin/ipad-bridge-firewall
sudo /usr/local/sbin/ipad-bridge-firewall
```

Also install the NetworkManager hook so rules persist across network changes:

```bash
sudo install -m 0755 scripts/90-ipad-bridge-firewall /etc/NetworkManager/dispatcher.d/90-ipad-bridge-firewall
```

#### 5. Set up display switching privilege (required for solo mode)

The privileged display helper must exist and be callable via sudo:

```bash
sudo mkdir -p /usr/local/lib/ipad-bridge
sudo install -m 0755 packaging/display-priv /usr/local/lib/ipad-bridge/display-priv
```

Enumerate the display connectors on this machine:

```bash
for status in /sys/class/drm/card*-*/status; do
  [ -e "$status" ] || continue
  name="${status%/status}"
  name="${name##*/}"
  name="${name#card*-}"
  [[ "$name" =~ ^[A-Za-z0-9-]+$ ]] && echo "$name"
done | sort -u
```

Create a sudoers grant with the exact command line for each connector. Write to `/etc/sudoers.d/ipad-bridge-display`:

```
<user> ALL=(root) NOPASSWD: /usr/local/lib/ipad-bridge/display-priv connector <connector1> on, \
    /usr/local/lib/ipad-bridge/display-priv connector <connector1> off, \
    /usr/local/lib/ipad-bridge/display-priv connector <connector2> on, \
    /usr/local/lib/ipad-bridge/display-priv connector <connector2> off, \
    /usr/local/lib/ipad-bridge/display-priv backlight 0, \
    /usr/local/lib/ipad-bridge/display-priv backlight 4
```

(Backlight rules only apply if `/sys/class/backlight/intel_backlight` exists; adjust accordingly.)

Verify the sudoers file with:

```bash
sudo visudo -cf /etc/sudoers.d/ipad-bridge-display
```

#### 6. Create a launcher script (optional)

Create `~/.local/bin/ipad-bridge`:

```bash
#!/bin/bash
APP_DIR="${HOME}/.local/share/ipad-bridge"
VENV_DIR="${APP_DIR}/venv"
ENTRY="${VENV_DIR}/bin/ipad-bridge"
if [[ -x "${ENTRY}" ]]; then
    exec "${ENTRY}" "$@"
elif [[ -f "${VENV_DIR}/bin/activate" ]]; then
    exec "${VENV_DIR}/bin/python" -m app.main "$@"
else
    echo "Error: virtual environment not found at ${VENV_DIR}" >&2
    exit 1
fi
```

Then:

```bash
chmod +x ~/.local/bin/ipad-bridge
```

#### 7. Set up autostart (optional)

Create `~/.config/systemd/user/ipad-bridge.service`:

```ini
[Unit]
Description=iPad Bridge
After=network.target

[Service]
Type=simple
ExecStart=~/.local/share/ipad-bridge/venv/bin/python -m app.main
Restart=on-failure
RestartSec=10

[Install]
WantedBy=default.target
```

Then:

```bash
systemctl --user daemon-reload
systemctl --user enable --now ipad-bridge.service
```

## What Each Component Does

| Component | Location | Purpose |
|-----------|----------|---------|
| Virtual environment | `~/.local/share/ipad-bridge/venv` | Isolated Python installation with all dependencies |
| App package | Inside venv | iPad Bridge application code and QML interface |
| vdisplay | `~/.local/bin/vdisplay` | Control the virtual display (resolution, layout, solo mode) |
| Guard timer | `~/.config/systemd/user/ipad-bridge-guard.timer` | Recover from crashes and reboots (optional) |
| Guard service | `~/.config/systemd/user/ipad-bridge-guard.service` | Executed by the guard timer |
| Display helper | `/usr/local/lib/ipad-bridge/display-priv` | Privileged connector control (needs sudo) |
| Sudoers grant | `/etc/sudoers.d/ipad-bridge-display` | Allows display-priv to run without a password prompt |
| Firewall script | `/usr/local/sbin/ipad-bridge-firewall` | Opens Sunshine ports in ufw |
| Firewall hook | `/etc/NetworkManager/dispatcher.d/90-ipad-bridge-firewall` | Re-applies firewall rules on network changes |
| Launcher | `~/.local/bin/ipad-bridge` | Shell wrapper to activate the venv and run the app |
| Desktop entry | `~/.local/share/applications/ipad-bridge.desktop` | Menu shortcut for the application |
| Systemd unit | `~/.config/systemd/user/ipad-bridge.service` | Autostart service (optional) |

## Uninstalling

### Using the Installer

```bash
bash packaging/install.sh uninstall
```

This removes all application files, the helper, firewall rules, and the systemd unit. User configuration in `~/.config/ipad-bridge` and `~/.cache/ipad-bridge` are preserved by default. To remove them too:

```bash
bash packaging/uninstall.sh --purge
```

### Manual Removal

Remove the app directory:

```bash
rm -rf ~/.local/share/ipad-bridge ~/.local/bin/ipad-bridge ~/.local/bin/vdisplay
rm -rf ~/.local/share/applications/ipad-bridge.desktop
rm -rf ~/.config/systemd/user/ipad-bridge.service
systemctl --user disable --now ipad-bridge.service 2>/dev/null
systemctl --user disable --now ipad-bridge-guard.timer 2>/dev/null
```

Remove system files (requires sudo):

```bash
sudo rm -rf /etc/sudoers.d/ipad-bridge-display
sudo rm -rf /usr/local/lib/ipad-bridge
sudo rm -f /usr/local/sbin/ipad-bridge-firewall
sudo rm -f /etc/NetworkManager/dispatcher.d/90-ipad-bridge-firewall
```

Optionally remove configuration:

```bash
rm -rf ~/.config/ipad-bridge ~/.cache/ipad-bridge
```

## Verification

### Check the installation

```bash
systemctl --user status ipad-bridge.service
```

Expected output: `active (running)` or `inactive (dead)` (if autostart was not enabled).

### Launch the app

```bash
~/.local/bin/ipad-bridge
```

The desktop application should open. If it does not, check the terminal output for errors.

### Access the web panel

The web panel runs on `localhost:8787` and requires a pairing code. Open a browser to:

```
https://localhost:8787
```

You will be prompted for a 6-digit pairing code. Find it in the desktop app under Settings.

The pairing code is valid for 10 minutes and changes each time the server restarts. After pairing, the browser stores a token and does not require the code again (until the token is revoked).

### Check the virtual display

```bash
~/.local/bin/vdisplay status
```

Expected output includes the configured resolution, scale, mode, and current live output (if any).

If nothing is shown, run:

```bash
~/.local/bin/vdisplay res 1920x1080
~/.local/bin/vdisplay status
```

The status should then show `configured: 1920x1080 scale=1 mode=extended manual=0`.

### Verify display switching works (optional)

If the display helper is installed:

```bash
systemctl --user start sunshine.service
```

(Sunshine must be running for the iPad to connect. The app starts it automatically.)

Then in the app, switch to solo mode and confirm the laptop panel turns off and the iPad shows the full desktop.

## Troubleshooting

### "Cannot find python3" or version error

Ensure Python 3.10+ is installed:

```bash
python3 --version
```

If using a system that ships Python 3.8 or 3.9 by default, install a newer version and use it explicitly:

```bash
python3.11 -m venv ~/.local/share/ipad-bridge/venv
```

### "ensurepip missing" or "venv module not found"

Install Python development headers:

- **Arch:** `sudo pacman -S python`
- **Debian/Ubuntu:** `sudo apt install python3-venv`

### Virtual display does not appear

The virtual display requires KDE Plasma 6 on Wayland and the `krfb-virtualmonitor` command:

```bash
which krfb-virtualmonitor
```

If not found, install KDE Plasma and ensure you are logged into a Wayland session:

```bash
echo $XDG_SESSION_TYPE
```

Should print `wayland`, not `x11`.

### Solo mode does not switch the panel off

The display helper must be installed and callable via sudo without a password:

```bash
sudo -n /usr/local/lib/ipad-bridge/display-priv connector eDP-1 off
```

If this succeeds silently, the helper is working. If it asks for a password or says "command not found", review the sudoers setup above.

### Sunshine does not start or crashes

Sunshine writes its log to `~/.config/sunshine/sunshine.log`. Check it for details:

```bash
tail -f ~/.local/share/sunshine/logs/sunshine.log
```

Common issues: missing VA-API support (check with `vainfo`), conflicting X11/Wayland settings, or port 47989 already in use.
