# Installing Sunbeam

## What you need

- KDE Plasma 6 on Wayland. Check with `echo $XDG_SESSION_TYPE`; it must print
  `wayland`.
- Python 3.10 or later (`python3 --version`).
- Sunshine, installed separately.
- An iPad with Moonlight.

Sunbeam runs as your desktop user. It asks for sudo only for the display helper,
the sudoers rule, and the firewall hook.

## Dependencies

Required for streaming:

| Tool | Purpose | Arch | Debian/Ubuntu | Fedora |
|---|---|---|---|---|
| `kscreen-doctor` | read and change outputs | `kscreen` | `kscreen` | `kscreen` |
| `nmcli` | hotspot and connection state | `networkmanager` | `network-manager` | `NetworkManager` |
| `iw` | Wi-Fi capabilities and scanning | `iw` | `iw` | `iw` |
| `sunshine` | capture and encode | AUR: `sunshine` or `sunshine-bin` | Sunshine release package | Sunshine release package |
| `python3 -m venv` | application environment | `python` | `python3-venv` | `python3` |
| `ufw` | firewall rules (optional) | `ufw` | `ufw` | `ufw` |

Useful for diagnosis and telemetry:

| Tool | Purpose | Arch | Debian/Ubuntu | Fedora |
|---|---|---|---|---|
| `vainfo` | encoder probe | `libva-utils` | `vainfo` | `libva-utils` |
| `pw-dump` | detect a live PipeWire capture | `pipewire` | `pipewire-bin` | `pipewire` |
| `ethtool` | wired link details | `ethtool` | `ethtool` | `ethtool` |
| `idevice_id`, `ideviceinfo` | iPad details over USB | `libimobiledevice` | `libimobiledevice-utils` | `libimobiledevice` |

`krfb-virtualmonitor` creates the virtual output. Install the package that provides
it for your distribution (usually `krfb`) and confirm with:

```bash
which krfb-virtualmonitor
```

Arch:

```bash
sudo pacman -S kscreen networkmanager iw libva-utils ufw python krfb
```

Debian/Ubuntu:

```bash
sudo apt install kscreen network-manager iw vainfo ufw python3-venv krfb
```

Fedora:

```bash
sudo dnf install kscreen NetworkManager iw libva-utils ufw python3 krfb
```

Sunshine is not in the Arch, Debian, or Fedora repositories. Install it from its
release package or the AUR, then check `sunshine --version`.

## Install

From the repository root:

```bash
bash packaging/install.sh install
```

The installer:

- creates `~/.local/share/sunbeam/venv` and installs the app into it;
- copies `scripts/vdisplay` to `~/.local/bin/vdisplay` and installs the guard timer
  and Sunshine `ExecStopPost` drop-in (`vdisplay install`);
- writes `~/.local/bin/sunbeam` and a desktop entry;
- installs `/usr/local/sbin/sunbeam-firewall` and the NetworkManager dispatcher hook,
  then applies the rules if `ufw` is active;
- installs `/usr/local/lib/sunbeam/display-priv` and generates
  `/etc/sudoers.d/sunbeam-display` for the connectors present in `/sys/class/drm`,
  validating it with `visudo -cf`.

It warns, but continues, when a tool is missing or the session is not Wayland. Run
`bash packaging/install.sh install --autostart` to also install and enable a systemd
user unit.

Do not run the installer with `sudo`. It uses `sudo` for the system-level steps and
keeps the application and its configuration in your home directory. (The unmerged
installer rewrite refuses root outright and adds rollback; this branch only relies on
the per-command sudo.)

## Configure Sunshine

Sunbeam does not rewrite Sunshine's prep and undo commands. In Sunshine's
configuration:

- `capture = kwin`
- `output_name = Virtual-Monitor`
- prep command: `vdisplay start`
- undo command: `vdisplay stop`

`vdisplay start` creates the output before capture begins; `vdisplay stop` removes it
and restores the panel. If Sunshine runs a late undo after a new prep, `vdisplay`
refuses to tear down a session that started seconds ago.

## Upgrade

Re-run the installer from the new checkout:

```bash
git pull
bash packaging/install.sh install
```

On this branch the installer removes and recreates `~/.local/share/sunbeam/venv`, so
the app is unavailable while the new environment is built. The unmerged installer
rewrite builds a staging venv and swaps it in, keeping the old one as `venv.bak`
until the install succeeds.

User configuration in `~/.config/sunbeam` and `~/.config/sunshine` is not touched by
an upgrade.

## Uninstall

Remove the application and system files, keeping configuration:

```bash
bash packaging/install.sh uninstall
```

That delegates to `packaging/uninstall.sh`, which stops the app, the guard timer and
Sunshine, removes the helper, sudoers rule, firewall script and hook, the desktop
entry, launchers, systemd units, and `~/.local/share/sunbeam`.

Remove configuration and cache as well:

```bash
bash packaging/uninstall.sh --purge
```

`install.sh uninstall` does not accept `--purge` on this branch; call
`uninstall.sh` directly.

Uninstall does not delete NetworkManager profiles, ufw rules, or the virtual output.
See [RECOVERY.md](RECOVERY.md#removing-what-uninstall-leaves) for those commands.

## Verify

```bash
~/.local/bin/sunbeam --self-check   # environment report; exit 1 if a required tool is missing
~/.local/bin/vdisplay status        # saved size/mode, plus the live output if any
systemctl --user status sunbeam.service
```

Then open the app, start a stream, and confirm the virtual output appears:

```bash
kscreen-doctor -o | grep -A3 Virtual-Monitor
```

To reach the web panel, open `http://<host-address>:8787` from the iPad and enter the
six-digit code shown in the app. The panel is plain HTTP and is not reachable from
outside the machine's firewall rules by default.

## Manual install

If the installer cannot run:

```bash
python3 -m venv ~/.local/share/sunbeam/venv
~/.local/share/sunbeam/venv/bin/pip install .
install -m 0755 scripts/vdisplay ~/.local/bin/vdisplay
~/.local/bin/vdisplay install
```

Then install the privileged helper and firewall by hand:

```bash
sudo install -d -m 0755 /usr/local/lib/sunbeam
sudo install -m 0755 packaging/display-priv /usr/local/lib/sunbeam/display-priv
sudo install -m 0755 scripts/sunbeam-firewall /usr/local/sbin/sunbeam-firewall
sudo install -m 0755 scripts/90-sunbeam-firewall /etc/NetworkManager/dispatcher.d/90-sunbeam-firewall
sudo /usr/local/sbin/sunbeam-firewall
```

Write `/etc/sudoers.d/sunbeam-display` with one exact line per connector and one per
backlight action, then validate it:

```
<user> ALL=(root) NOPASSWD: /usr/local/lib/sunbeam/display-priv connector eDP-1 on, \
    /usr/local/lib/sunbeam/display-priv connector eDP-1 off, \
    /usr/local/lib/sunbeam/display-priv backlight 0, \
    /usr/local/lib/sunbeam/display-priv backlight 4
```

```bash
sudo visudo -cf /etc/sudoers.d/sunbeam-display
```

Repeat the connector lines for every name from `ls /sys/class/drm | grep -E '^card[0-9]+-'`,
stripping the `cardN-` prefix. A connector missing from the rule cannot be switched
off.
