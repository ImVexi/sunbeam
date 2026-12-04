# Troubleshooting

## First step: `sunbeam doctor`

Run `sunbeam doctor` (or `python -m app.main doctor` from a source checkout). It checks the distro, session, required tools, NetworkManager, Wi-Fi AP support, interfaces and subnet conflicts, the iPad USB link, GPU encoders, displays, Sunshine, the sudo helper and firewall rules. MACs, hostnames, user names, SSIDs and public IPs are redacted, so the output can be pasted into a bug report. `--json` prints machine-readable output. Exit code is 1 only when a check fails.


Start with the state, not a guess:

```bash
~/.local/bin/vdisplay status
kscreen-doctor -o
systemctl --user status sunbeam.service
ufw status
```

`vdisplay status` prints the saved size, scale, mode, and manual flag, then the live
`Virtual-Monitor` block if one exists. `vdisplay` also logs every action to
`~/.config/sunshine/vdisplay.log`.

For a black panel or a machine left in solo mode, go straight to
[RECOVERY.md](RECOVERY.md).

## The app does not start

Run it from a terminal to see the error:

```bash
~/.local/bin/sunbeam
```

- `ModuleNotFoundError: PySide6` — the venv is incomplete. Reinstall:
  `bash packaging/install.sh install`.
- `Error: could not load the Qt platform plugin "wayland"` — you are not in a
  graphical session, or the launcher was started without `WAYLAND_DISPLAY` and
  `XDG_RUNTIME_DIR`. Start it from the desktop session.
- `virtual environment not found` — `~/.local/share/sunbeam/venv` is missing.
  Reinstall.

Check the service log if it was started by systemd:

```bash
journalctl --user -u sunbeam.service -n 100 --no-pager
```

## The virtual display does not appear

1. Confirm the session and the tool:

```bash
echo "$XDG_SESSION_TYPE"          # must be wayland
which krfb-virtualmonitor
```

2. Ask `vdisplay` what it sees:

```bash
~/.local/bin/vdisplay status
~/.local/bin/vdisplay live
```

3. Remove stale KWin entries. A dead `Virtual-*` connector recorded as enabled in
   `~/.config/kwinoutputconfig.json` stops the next virtual output from configuring,
   while the request still reports success:

```bash
bash scripts/kwin-virtual-display.sh prune
```

4. Check the Wayland socket name. `vdisplay` uses `$WAYLAND_DISPLAY`, falling back to
   `wayland-1`. If your compositor uses another name, export it before running:

```bash
echo "$WAYLAND_DISPLAY"
WAYLAND_DISPLAY=wayland-0 ~/.local/bin/vdisplay start
```

5. `kscreen-doctor -o` must list `Virtual-Monitor`. A `Virtual-1` output is vkms, not
   the Sunbeam output, and is deliberately ignored.

## Solo mode does not switch the panel off

The connector write is privileged. Test the helper directly:

```bash
sudo -n /usr/local/lib/sunbeam/display-priv connector eDP-1 off
sudo -n /usr/local/lib/sunbeam/display-priv connector eDP-1 on
```

Use your own connector name from `vdisplay status` or
`ls /sys/class/drm | grep -E '^card[0-9]+-'`.

- `command not found` — the helper is missing. Reinstall.
- `a password is required` or a sudo denial — the sudoers rule does not name this
  connector or this user. Check with `sudo -l | grep display-priv`, then reinstall so
  the rule is regenerated for the connectors present now.
- The helper works but the panel stays lit — confirm the mode is `only`
  (`vdisplay status`) and that the target in `~/.config/sunbeam/display.conf` is the
  internal connector, not an external monitor.

On this branch `vdisplay` writes the connector through `sudo -n sh -c`, which the
generated sudoers rule does not grant; the helper test above can succeed while the
solo switch still does nothing. The unmerged display branch calls `display-priv`
directly. If you are on this branch and need solo mode now, use the manual commands
in [RECOVERY.md](RECOVERY.md#turn-the-internal-panel-back-on) to switch the connector,
or install from the display branch.

## The display disappears when the client reconnects

Sunshine can run the previous session's undo command after the next prep has already
created the output. `vdisplay stop` refuses to tear down a session younger than
`VD_START_WINDOW` seconds (20 by default), so this should not happen. If it does:

```bash
tail -50 ~/.config/sunshine/vdisplay.log
```

Look for `teardown ... refused` or `prep finished ... ago`. A manual `vdisplay stop`
run while Sunshine is idle is allowed. Reinstall the guard with:

```bash
~/.local/bin/vdisplay install
```

## The hotspot starts but the iPad cannot reach the host

- Read the hotspot card: it shows the channel and width the radio actually negotiated.
- Avoid 160 MHz on 5 GHz. It needs DFS channels and is usually narrowed or refused.
  Choose 80 MHz, or automatic.
- A DFS channel may prevent the AP from starting at all on some cards. Check:

```bash
dmesg | grep -i -E 'dfs|radar'
iw dev
```

- Confirm NetworkManager owns the profile:

```bash
nmcli connection show sunbeam-hotspot
nmcli connection up sunbeam-hotspot
```

- If the link is a shared access point rather than a NetworkManager hotspot, look for
  the leftover-state message at startup and see
  [RECOVERY.md](RECOVERY.md#a-hotspot-is-still-running).

## The firewall blocks the iPad

```bash
sudo ufw status verbose
```

Rules are scoped to `10.42.0.0/24` (hotspot) and `10.42.1.0/24` (USB tether), plus
link-local IPv6. Re-apply them:

```bash
sudo /usr/local/sbin/sunbeam-firewall
```

If `ufw` is inactive, the script exits without doing anything. Enable it first:

```bash
sudo ufw enable
```

The NetworkManager hook only fires on `up`, `down`, and `dhcp4-change`. After changing
rules by hand, run the script again.

## The web panel does not open

- `Connection refused` — the server is disabled or bound elsewhere. Check
  `~/.config/sunbeam/remote.json` and that the app is running:

```bash
ss -ltnp | grep 8787
```

- `403 Host not allowed` — you reached the panel by a name it does not answer to. Use
  the IP address, `localhost`, or add the name:

```bash
SUNBEAM_ALLOWED_HOSTS=my-name.local sunbeam
```

- `403 Origin not allowed` — the page was loaded from a different origin than the
  `Host` header. Open the panel at the address it is served from, not through a proxy
  or a rewritten URL.
- `401` — the token is missing, expired, or revoked. Pair again with the current
  six-digit code.
- The panel is HTTP only. `https://<host>:8787` will fail; use `http://`.

Firewall rules open 8787 only to the USB and hotspot subnets and link-local IPv6. A
panel reached over the LAN needs its own rule.

## Touch lands in the wrong place

- Check whether the size is pinned. `manual=1` in `vdisplay.conf` keeps the saved
  size; `manual=0` follows the client. `vdisplay status` shows which.
- The virtual output runs at scale 1 so Sunshine's absolute coordinates match. If a
  comfort scale was applied to the virtual output by hand, reset it:
  `vdisplay start` (or `vdisplay ui 1`).
- In Moonlight, use the iPad's native resolution and enable touch input. See
  [TABLET-SETUP.md](TABLET-SETUP.md).

## Where the logs are

| Log | Path |
|---|---|
| `vdisplay` actions | `~/.config/sunshine/vdisplay.log` |
| Sunshine | `~/.config/sunshine/sunshine.log` |
| App service | `journalctl --user -u sunbeam.service` |
| Kernel, Wi-Fi, DRM | `dmesg` |
| Firewall script | run it in a terminal; it prints nothing on success |
