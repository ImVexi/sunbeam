# Test VM — stock Moonlight 6.2.0 client vs laptop Sunshine

Created 2026-12-06 06:00–06:12 CST on Proxmox host `pve` (10.0.0.247). Purpose: prove that an
**unmodified** Moonlight client on a clean Debian 12 box can discover and reach the owner's Sunshine
at 10.0.0.121, without touching the laptop or any existing guest.

| Item | Value |
|---|---|
| VMID | **120** (name `moonlight-test`) |
| Guest IP | **10.0.0.222/24**, gateway 10.0.0.2, DHCP (MAC `BC:24:11:B5:B5:EC`) |
| Hostname | `moonlight-test` |
| OS | Debian 12 (bookworm) genericcloud, kernel 6.1.0-57-cloud-amd64, cloud-init (NoCloud) |
| Spec | 2 cores (host CPU), 4096 MB RAM, 24 GB disk, `vga: std`, serial0 socket, qemu-guest-agent |
| Storage | `Ember` (zfspool, 729 GB free at create time; already holds VM 100's disk) — `scsi0` + cloud-init `ide2` |
| Network | `virtio`, bridge `vmbr0` |
| Login | user `tester`, key `/root/.ssh/hermes_vm.pub` (this machine's `hermes_vm` key), passwordless sudo |
| Snapshot | `clean` (taken 06:10:50, VM shut down; current state is a delta on top of it) |

## How to SSH

From this machine:

```
ssh -o StrictHostKeyChecking=no -i /root/.ssh/hermes_vm tester@10.0.0.222
```

`tester` has `NOPASSWD` sudo, so `sudo apt-get …` works. There is no password login.
If the lease changes, get the address from the host with
`qm guest cmd 120 network-get-interfaces` (agent is installed and running).

## Installed software (exact versions)

| Package | Version / source |
|---|---|
| Moonlight | **6.2.0**, official AppImage `Moonlight-6.2.0-x86_64.AppImage` from GitHub release tag `v6.2.0` (54,032,888 B, sha256 `787b0dcbd42ae90620e76fb8d77d7c441ba6473a91c2d7fc3a0fc2466f992437`) |
| Moonlight install form | extracted AppImage at `/opt/moonlight/squashfs-root`, launcher symlink `/usr/local/bin/moonlight` → `AppRun`; `/opt/moonlight/Moonlight-6.2.0-x86_64.AppImage` kept |
| Extra runtime libs pulled in | `libegl1 libgl1 libopengl0 libgbm1 libxkbcommon-x11-0 libfontconfig1 libdbus-1-3 libxcb-{icccm4,image0,keysyms1,render-util0,shape0,xinerama0,xkb1} libxkbcommon0 libpulse0 libasound2 libfuse2 libgl1-mesa-dri libglx-mesa0 mesa-utils x11-utils` |
| Xvfb | 2:21.1.7-3+deb12u13 (`xvfb-run` works; GLX via llvmpipe, Mesa 22.3.6, OpenGL 4.5) |
| iperf3 | 3.12 |
| ffmpeg | 5.1.9-0+deb12u1 |
| qemu-guest-agent | 1:7.2+dfsg-7+deb12u18+b3, enabled and active |

Moonlight must be run with an X display: `QT_QPA_PLATFORM=xcb xvfb-run -a moonlight …`
(the AppImage ships only the `xcb` platform plugin, so `offscreen`/`minimal` refuse to start).

## Reachability results from inside the VM

All commands run as `tester` on 10.0.0.222, 2026-12-06 ~06:07–06:12 CST.

| Probe | Result |
|---|---|
| `ping -c3 10.0.0.121` | **3/3 received, 0% loss**, rtt 1.50/2.02/3.06 ms (min/avg/max) |
| `curl -s http://10.0.0.121:47989/serverinfo` | **HTTP 200**, 3.4 ms, body (excerpt): `<hostname>cachyos-x8664</hostname><appversion>7.1.431.-1</appversion><GfeVersion>3.23.0.74</GfeVersion><HttpsPort>47984</HttpsPort><ExternalPort>47989</ExternalPort><LocalIP>10.0.0.121</LocalIP><PairStatus>0</PairStatus><state>SUNSHINE_SERVER_BUSY</state>` |
| `curl -sk https://10.0.0.121:47984/serverinfo` | TCP connects, **TLS 1.3 handshake completes** (cert `CN=Sunshine Gamestream Host`, self-signed, valid to 2046), then the server sends TLS alert 628 **"certificate required"** and closes → `http_code=000`. This is Sunshine's mutual-TLS port: it only answers paired clients that present a client certificate. **Not a firewall problem**; `bash </dev/tcp/10.0.0.121/47984` confirms the port is open. |
| `moonlight list 10.0.0.121` (under `xvfb-run`) | Prints `Computer cachyos-x8664 has not been paired. Please open Moonlight to pair before retrieving games list.` — i.e. discovery, TLS and the unpaired serverinfo exchange all succeed. The process then **segfaults during shutdown** (exit 139, `QNetworkAccessM[...]` thread, `segfault … in libc.so.6` in dmesg). Cosmetic: the answer is already printed before the crash. Seen on 5 consecutive runs after the first; the message only came out on 2 of ~7 attempts (first run after a fresh config, and one run with `QT_LOGGING_RULES=qt.network.*=true`), so treat the exit code as unreliable and re-run with logging if you need the message. |

### What works
- Stock Moonlight 6.2.0 launches and answers `--version` (`Moonlight 6.2.0`) under Xvfb.
- Discovery + unpaired handshake against Sunshine at 10.0.0.121: **works**, host identified as `cachyos-x8664`, appversion `7.1.431.-1`, `PairStatus 0`.
- Plain HTTP `47989` serverinfo: **works, 200**.
- ICMP to the laptop: **works, ~2 ms**.
- Guest has a working X server, software GL (llvmpipe 4.5), iperf3, ffmpeg, guest agent.

### What is blocked / broken
- **HTTPS `47984` with plain curl**: needs a client cert (mTLS). Expected Sunshine behaviour; `moonlight` itself handles it. Not tested end-to-end because pairing needs the owner's PIN.
- **Pairing / game list / streaming**: not attempted by design (needs the PIN). `PairStatus 0` means the client is unpaired, so no app list can be returned.
- **Moonlight GUI** (`moonlight` with no args under Xvfb): starts, loads settings, loads gamepad DB, then **SIGSEGV** in `QNetworkAccessManager` (`qrc:/gui/main.qml` ToolTip warning is the last log line). Same libc crash site as the CLI teardown crash. GUI under Xvfb is therefore not usable as-is; CLI works.
- **Laptop ufw**: never needed to be touched — `47989` answered on the first try, so no LAN block was observed. The laptop firewall was not modified.

## Notes / gotchas for next time

- The Debian genericcloud image's cloud-init writes a Netplan config for `eth0` with `set-name: eth0`.
  On the first boot that worked; after the offline fix the guest uses `ens18`. To keep it deterministic
  the disk now contains `/etc/systemd/network/10-dhcp-all.network` (`[Match] Name=en*` → `DHCP=yes`)
  and `/etc/cloud/cloud.cfg.d/99-disable-network-config.cfg` (`network: {config: disabled}`), and
  `/etc/netplan/50-cloud-init.yaml` was removed. Do not re-enable cloud-init networking without also
  fixing the interface name, or the VM comes up with IPv6 link-local only.
- `qm guest cmd 120 ping` is the quick health check; the guest agent was installed after first boot,
  so the `clean` snapshot already includes it.
- The proxmox serial console (`serial0: socket`) shows nothing; the Debian image keeps its console on
  tty1, so use VNC (`proxmox_console_screenshot`) or SSH instead of the serial socket.
- VM is left **running**, no `onboot` entry.

## Delete the VM

```
qm stop 120 && qm destroy 120 --purge
```

`--purge` also removes the `clean` snapshot, the cloud-init disk and the `Ember:vm-120-*` zvols.
The downloaded image `/var/lib/vz/template/iso/debian-12-genericcloud-amd64.qcow2` (348 MB, on `local`)
can be deleted separately if not reused.
