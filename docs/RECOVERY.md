# Recovery

These are the ways back from the states Sunbeam can leave a machine in: a dark
panel, a virtual output that will not go away, a hotspot still running, or firewall
rules that outlive the app.

Run the first command that matches, then stop. `vdisplay` serialises its own actions
with a lock, so it is safe to run while the app is open.

## The laptop panel is black

The desktop may still be alive on the virtual output. Try, in order:

```bash
~/.local/bin/vdisplay stop
```

If a client is still streaming, `stop` refuses and says so. End the session first, or
force it:

```bash
VD_FORCE_TEARDOWN=1 ~/.local/bin/vdisplay stop
```

`stop` restores the panel from `~/.config/sunshine/vd-panel.state`, stops
`krfb-virtualmonitor`, and removes the virtual output. If `vdisplay` is missing or the
panel is still dark, read the record and restore it directly.

### Turn the internal panel back on

```bash
cat ~/.config/sunshine/vd-panel.state
```

It names the connector and backlight device:

```
drm=card0-eDP-1
bl=intel_backlight
```

Use those names:

```bash
sudo sh -c 'printf "on\n" > /sys/class/drm/card0-eDP-1/status'
sudo sh -c 'printf "0\n" > /sys/class/backlight/intel_backlight/bl_power'
kscreen-doctor output.eDP-1.enable
```

`eDP-1` is the connector name; the directory is `card0-eDP-1`. If you do not have the
record, list what exists:

```bash
ls /sys/class/drm | grep -E '^card[0-9]+-(eDP|LVDS|DSI)'
ls /sys/class/backlight
```

Then enable the compositor output and make it primary:

```bash
kscreen-doctor output.eDP-1.enable output.eDP-1.priority.1
```

Backlight devices differ by laptop: `intel_backlight`, `amdgpu_bl0`, `acpi_video0`.
Writing `0` to `bl_power` turns the backlight on; `4` turns it off.

If `kscreen-doctor -o` no longer lists the connector at all, KWin dropped it. Log out
and back in (or reboot) so the session re-reads the connectors. The DRM `status` write
above is what makes it appear again.

Newer display code also provides a dedicated restore command. Check before relying on
it:

```bash
~/.local/bin/vdisplay panel-restore
```

That command exists on the unmerged `audit/phase3-risky` branch, not on `host-app`.

## The virtual output will not go away

```bash
~/.local/bin/vdisplay stop
```

If that is refused or the output survives:

```bash
systemctl --user stop krfb-virtualmonitor.service
pkill -f krfb-virtualmonitor
bash scripts/kwin-virtual-display.sh prune
rm -f ~/.config/sunshine/vd-guard-hold
```

`prune` backs up `~/.config/kwinoutputconfig.json` and removes saved `Virtual-*`
entries. A stale entry there blocks the next virtual output from configuring even
when no process is running.

Then confirm:

```bash
kscreen-doctor -o | grep -A3 -E 'Virtual|eDP'
```

## A hotspot is still running

### NetworkManager hotspot (`sunbeam-hotspot`)

```bash
nmcli connection down sunbeam-hotspot
nmcli connection delete sunbeam-hotspot
```

`down` stops it; `delete` also removes the saved profile. The app recreates the
profile when you start the hotspot again.

### Shared access point (hostapd + dnsmasq)

A shared access point borrows the uplink radio and is not a NetworkManager profile.
Its state is in `$XDG_RUNTIME_DIR/sunbeam-shared-ap.json`:

```bash
cat "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/sunbeam-shared-ap.json"
```

The app removes leftovers at startup. To do it without starting the app:

```bash
~/.local/share/sunbeam/venv/bin/python -c \
  'from app.core.shared_ap import reconcile_stale; print(reconcile_stale())'
```

If that cannot run, undo it by hand. Replace `ap0` and `wlan0` with the `ap` and
`uplink` values from the state file:

```bash
sudo pkill -f /run/sunbeam/hostapd.conf
sudo pkill -f 'dnsmasq --conf-file=/run/sunbeam/dnsmasq.conf'
sudo iw dev ap0 del
sudo iptables -D POSTROUTING -t nat -s 10.42.0.0/24 -o wlan0 -j MASQUERADE
sudo iptables -D FORWARD -i ap0 -o wlan0 -j ACCEPT
sudo iptables -D FORWARD -i wlan0 -o ap0 -m state --state ESTABLISHED,RELATED -j ACCEPT
```

Restore IP forwarding only if the state file says it was `0` before:

```bash
sudo sysctl -w net.ipv4.ip_forward=0
```

Remove the state file last, so a repeated recovery still knows what to undo:

```bash
rm -f "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/sunbeam-shared-ap.json"
```

## Firewall rules block something else

List the rules with numbers:

```bash
sudo ufw status numbered
```

Delete the Sunbeam rules by number, highest first, or by repeating the rule with
`delete`:

```bash
sudo ufw delete allow from 10.42.0.0/24 to any port 8787 proto tcp
sudo ufw delete allow from 10.42.0.0/24 to any port 47984:48010 proto tcp
sudo ufw delete allow from 10.42.0.0/24 to any port 47998:48010 proto udp
sudo ufw delete allow 67/udp
sudo ufw route delete allow from 10.42.0.0/24
```

Repeat for `10.42.1.0/24` and `fe80::/10`. Check what remains:

```bash
sudo ufw status verbose
```

The unmerged installer branch adds `sunbeam-firewall --remove`, which removes the
rules the script owns, including rules tagged with a comment. This branch has no such
flag; deleting by number is the reliable way.

## Removing what uninstall leaves

If the panel is dark, restore it before uninstalling (the helper and `vdisplay` are
removed by the uninstaller):

```bash
~/.local/bin/vdisplay stop
```

`packaging/uninstall.sh` removes the app, helper, sudoers rule, firewall script and
hook, units, and application data. It deliberately leaves:

```bash
# NetworkManager profile
nmcli connection delete sunbeam-hotspot

# Guard units, if they survived an interrupted uninstall
systemctl --user disable --now sunbeam-guard.timer
rm -f ~/.config/systemd/user/sunbeam-guard.timer \
      ~/.config/systemd/user/sunbeam-guard.service \
      ~/.config/systemd/user/sunshine.service.d/sunbeam-recover.conf \
      ~/.config/systemd/user/krfb-virtualmonitor.service

# Virtual output record (only after the panel is back on)
rm -f ~/.config/sunshine/vd-panel.state \
      ~/.config/sunshine/vd-guard-hold \
      ~/.config/sunshine/vd-started-at \
      ~/.config/sunshine/vd-orphan.since

# Optional firewall configuration
sudo rm -f /etc/sunbeam/firewall.conf
```

Do not delete `vd-panel.state` before the panel is back on: it is the only record of
which connector to restore.

## Reset everything

A full reset, in order:

```bash
~/.local/bin/vdisplay stop || true
bash packaging/uninstall.sh --purge
nmcli connection delete sunbeam-hotspot 2>/dev/null || true
sudo ufw status numbered          # delete Sunbeam rules by number
```

Then reboot if the panel is still dark or a `Virtual-*` output remains; a fresh
session re-reads the DRM connectors and KWin's saved output list.
