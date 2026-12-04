# Supported hardware

What has been run on real hardware, what is only exercised by fixture tests, and
where the limits are. There is no support matrix beyond this: Sunbeam was developed
on one laptop and one iPad.

- **Real** — exercised on the author's machine.
- **Mocked** — command output or a sysfs tree replayed in tests.
- **Unsupported** — known not to work, or not implemented.

## Summary

| Variant | Real | Mocked | Unsupported or limited |
|---|---|---|---|
| Distribution | CachyOS (Arch family) | Arch, Fedora 41, Debian 12, Ubuntu 24.04 in `os-release` fixtures | Other distributions: the installer prints package names and continues; no install path is tested |
| Session | KDE Plasma 6.2 on Wayland | X11, Plasma 5, unset `XDG_SESSION_TYPE` | X11 and Plasma 5: no solo mode and no virtual-output control |
| GPU | Intel `i915` with VAAPI encode | `amdgpu`, `nvidia` + `nvidia-smi`, hybrid Intel+NVIDIA, no GPU | `nouveau` has no usable encoder |
| Wi-Fi driver | Intel `iwlwifi` (AX210) | MediaTek `mt7921e`, Realtek `rtw89`, Qualcomm `ath11k`, managed-only card | Cards without AP mode cannot host the hotspot |
| Wi-Fi bands | 2.4, 5, 6 GHz | 2.4+5 only, 6 GHz detection, 320 MHz widths | No real 6 GHz access-point test |
| Regulatory domain | US | US, DE, JP, `00` | `00` restricts AP channels; parsed as empty by `netcaps` on this branch |
| Wi-Fi cards | one | two cards, one card with two interfaces | More than two cards untested |
| Interface names | `enx<mac>` iPad tether (`cdc_ncm`) | `wlp0s20f3`, `wlx<mac>`, `enp0s20f0u3c5i2` | `uplinks` misclassifies `wlx*` and some USB gadget names on this branch |
| Ethernet only | — | `enp5s0` only: app runs, no client | Streaming needs USB or hotspot |
| VPN | — | `wg0`, `tun0` shown as VPN and excluded | Routing a client over a VPN is not tested |
| Docker and bridges | — | `docker0`, `br-*`, `veth*` excluded | — |
| IPv6-only link | — | warning | Unsupported: clients are identified by IPv4 in `10.42.0.0/24` or `10.42.1.0/24` |
| Subnet conflict | — | Ethernet on `10.42.0.0/24` warns | `CLIENT_SUBNETS` is not configurable |
| iPad over USB | iPad, vendor `05ac`, `cdc_ncm` tether | absent iPad, Apple device data | Hotspot with a real iPad not re-tested |
| Internal panel | `eDP-1` | `eDP-2`, `LVDS-1`, `DSI-1`, desktop-only, three monitors | No internal panel: solo mode cannot switch a panel off; streaming still works |
| `kscreen-doctor` | Plasma 6 English output | per-connector fixtures, multi-monitor | Localised output is not parsed on this branch |
| Sunshine | installed, service active, v0.23.x | missing, inactive, version parsing | Encoder names other than `*_vaapi` are not parsed from the log on this branch |
| Firewall | `ufw` active with Sunbeam rules | `firewalld` running, ufw inactive, ufw needs root, neither installed | `net.parse_ufw_status` drops range rules such as `47998:48000/udp` on this branch |
| Privileged helper | `/usr/local/lib/sunbeam/display-priv` + sudoers | missing helper, non-executable helper, missing sudoers | Without it, solo mode cannot switch the panel off |
| Locale | `en_US.UTF-8` | `de_DE.UTF-8` | Tool output is parsed as English on this branch |
| Home path | `/home/<user>` | path containing a space | — |

## Display

- The virtual output is `Virtual-Monitor`, created by `krfb-virtualmonitor`. KWin
  creates it only for a krfb/RDP client, and only when
  `~/.config/kwinoutputconfig.json` has no enabled `Virtual-*` entry that no longer
  exists.
- The output accepts arbitrary sizes. Refresh is fixed at 60 Hz; asking for 90 or 120
  is accepted and ignored.
- Scale is applied after creation. The virtual output is held at scale 1 so absolute
  pointer input lines up.
- The internal panel is pinned at `0,0` and refuses to move. Extended puts the
  virtual output at the panel's reported width; solo switches the connector off
  before moving the desktop.

## Network

- USB tether expects CDC-NCM and an address in `10.42.1.0/24`.
- The dedicated hotspot is a NetworkManager profile named `sunbeam-hotspot` on
  `10.42.0.0/24`.
- The shared access point uses hostapd and dnsmasq on the same radio as the uplink,
  so the AP and uplink must share a channel. DFS channels cannot be used this way.
- A card with one radio cannot serve 5 GHz on one channel and stay associated on
  another. See [WIFI-CAPABILITIES.md](WIFI-CAPABILITIES.md).

## Not tested

- Distributions outside the Arch, Debian/Ubuntu, and Fedora families.
- Plasma 5, X11, GNOME, and non-KWin compositors.
- More than one simultaneous client.
- AMD and NVIDIA encoding beyond command-output fixtures.
- Real 6 GHz access points.
- Localised desktops and non-English tool output.

The unmerged `audit/phase4-doctor` branch adds `sunbeam doctor`, a read-only report
that checks the distribution, session, GPU, Wi-Fi, firewall, helper, and display on
the machine in front of you. It is not part of this branch.
