# P4B — commands run against the laptop (read-only)

Host: `jayden87@10.0.0.121` (CachyOS, kernel `7.3.5-2-cachyos-eac`, fish shell).
Method: each probe written locally to `/root/.hermes/cache/scratch/probeN.sh` and piped with
`timeout 120 ssh -o BatchMode=yes -i /root/.ssh/id_ed25519_vex_laptop jayden87@10.0.0.121 'bash -s' < probeN.sh`.
No writes, no service restarts, no link changes, no sudo. Window 06:30–06:52 CST 2026-12-06.
The iPad was unplugged for the whole window (no `05ac:12ab` in `lsusb`; `usb0`/`usb1` absent), so all
USB figures below are either re-read from P3's capture or from kernel source, not re-measured.

| # | Command (remote) | Result summary |
|---|---|---|
| 1 | `date -Is; uname -r; uname -a` | 2026-12-06T06:30:51-06:00; `7.3.5-2-cachyos-eac`; x86_64, PREEMPT_DYNAMIC |
| 2 | `lspci -nnk` (grep net/tb/usb) | Type-C xHCI `8086:a831`; TB DMA0/DMA1 `8086:a833/a834` on `thunderbolt`; **Wi-Fi is `14c3:7925` MEDIATEK MT7925 802.11be 160MHz 2x2, driver `mt7925e`** — not Intel |
| 3 | `lsusb -t` / `lsusb` | Bus2 root hub 20000M/x2; 10 Gb Genesys hub; ASIX `0b95:1790` on `cdc_ncm` at 5000M; no Apple data device present; only `05ac:1392` Apple Watch charger at 12M |
| 4 | loop over `/sys/bus/usb/devices/*/{speed,version,idVendor,idProduct}` | 2-1 hub 10000/3.20; 2-3 AX88179B 5000/3.20; Apple Watch 12M; rest as above |
| 5 | loop over `05ac` devices: product, serial, interface class/subclass/protocol + driver, `power/*` | Only the Watch charger matched (HID, autosuspend 2000 ms, control=on) |
| 6 | `ls /sys/bus/thunderbolt/devices/; boltctl list` | `0-0 1-0 domain0 domain1` only — no connected TB/USB4 partner, `boltctl` empty |
| 7 | `modinfo` for cdc_ncm, r8152, ax88179_178a, rndis_host, ipheth, apple_mfi_fastcharge, usbnet, thunderbolt_net | `cdc_ncm` aliases include `v05ACp12A8`/`v05ACp12AB` with `in02`/`in04`; `ipheth` matches `icFFiscFDip01`; `thunderbolt_net` param `e2e=Y` |
| 8 | `cat /sys/module/cdc_ncm/parameters/*` | `prefer_mbim=Y` (only parameter) |
| 9 | `ip -br addr`, mtu, carrier, `ethtool -i/-k` for usb0/usb1 | Both gone (iPad unplugged) — "No such device" |
| 10 | `iw dev` | `wlan0` type AP, SSID `iPad Bridge`, **ch36 5180 MHz, 80 MHz**, txpower 14 dBm; `p2p-dev-wlan0` present |
| 11 | `nmcli -f all dev show wlan0` | MT7925/mt7925e, fw `____000000-20260813113118`, `CAPABILITIES.SPEED 39 Mb/s`, WIFI-PROPERTIES AP/2GHZ/5GHZ/6GHZ = yes, MESH/ADHOC = no |
| 12 | `ethtool -i wlan0; ethtool -k wlan0` | rx-checksum on [fixed]; tx-checksum off; tso/gso off; gro on |
| 13 | `iw list` (973 lines, saved `/tmp/iwl.txt`) | see P4B §2: 4 bands, HE+EHT, 2x2, 160 MHz, no MLO/320 in caps, `#channels <= 1` for AP+managed |
| 14 | `iw reg get` | global `US: DFS-FCC`; phy self-managed: 6 GHz `5945-7125 @160 ... PASSIVE-SCAN`, all bands `NO-320MHZ` |
| 15 | `dmesg | grep -i mt7925/cfg80211/regulatory` | empty (dmesg restricted for this user) |
| 16 | `iw dev wlan0 station dump` | one client `8a:3d:ed:26:76:3e`, WMM yes, MFP yes, signal −48 dBm, **tx 960.7 MBit/s 80 MHz HE-MCS9 HE-NSS2**, 27 349 retries, 312 MB tx |
| 17 | `iw dev wlan0 survey dump` | in-use 5180 MHz: active 112 328 s, busy 1 537 s (~1.4 %), rx 26.9 s, tx 108.8 s |
| 18 | `tc qdisc show dev wlan0` / `ip -d link show wlan0` | `noqueue`; mtu 1500, minmtu 256 maxmtu 2304, 1 txq/1 rxq, gso/tso/gro max 65536 |
| 19 | `iw dev wlan0 get power_save` | off |
| 20 | `nmcli con show ipad-bridge-hotspot` (band/channel/width/mode/security only) | band `a`, ch 36, 80 MHz, mode ap, key-mgmt wpa-psk, ipv4 shared |
| 21 | `ls /sys/module/mt7925e/parameters/` | `disable_aspm=N` |
| 22 | `command -v` for ideviceinfo/idevicepair/usbmuxd/boltctl/tc/nft/hostapd/wpa_supplicant/ethtool | all present; hostapd/wpa_supplicant 2.12 |
| 23 | `ip -6 addr show wlan0`, `ip -6 route` | **no link-local on wlan0**; only `fe80::/64` on `enp0s13f0u3c2` |
| 24 | `avahi-browse -at` | `_nvstream._tcp` on `wlan0` IPv4 and `enp0s13f0u3c2` v4+v6; also `_apple-mobdev2._tcp`, `_remotepairing._tcp` on the Ethernet iface |
| 25 | `idevice_id -l` | `ERROR: Unable to retrieve device list!` rc=255 (usbmuxd has no device — iPad unplugged) |
| 26 | `sudo -n ls -la /var/lib/lockdown` | readable; pairing record `00008103-001C752E0144201E.plist` (9401 B, Nov 30) → a trusted pairing already exists |
| 27 | `ls /sys/class/udc` | absent — the laptop has no USB device controller, cannot become a USB gadget |
| 28 | `ls /sys/class/typec`, role/mode files, `power_supply/ucsi*` | `port0` sink/device; `port1` **source**, `power_operation_mode=3.0A`, typec rev 1.1, partner PDO set `pd0..pd3`; `ucsi-source-psy-USBC000:002` online=0, 5 V, 3 000 000 µA |

Local (this host, not the laptop): `curl` of kernel docs and source, plus `grep` over
`/root/projects/sunshine-src` for `IP_TOS`/`dscp_tagging` (read-only).
