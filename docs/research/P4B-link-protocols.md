# P4B — Link protocols: what the USB, Wi-Fi, and other transports can actually give Sunbeam

Research + read-only probing, 2026-12-06 06:30–06:52 CST. Laptop `jayden87@10.0.0.121`
(CachyOS, kernel `7.3.5-2-cachyos-eac`), iPad unplugged throughout. Every remote command is in
`runlog/protocols.md`. Labels: **OBSERVED** (read off the live host), **CODE** (read out of kernel or
Sunshine source, with file/line), **WEB** (vendor/spec document, URL at §7), **INFERRED** (reasoning
from those), **UNVERIFIED** (plausible, nobody checked).

Two facts up front that contradict the brief and change the answers:

1. **There is no Intel Wi-Fi in this laptop.** `lspci -nnk` reports `14c3:7925`, *MediaTek MT7925
   802.11be 160 MHz 2×2*, driver `mt7925e`, firmware `____000000-20260813113118`. OBSERVED. Every
   "Intel iwlwifi AP restrictions" question below is therefore hypothetical for this machine; the
   real constraints are MT7925 + cfg80211 + the US regdomain, and they are stricter in one place
   (6 GHz) than the Intel story would have been.
2. **The USB link enumerated at 10 Gb/s, not 5.** P3 caught the iPad at `2-1.2` with
   `speed=10000`, `version=3.20`, behind a 10 Gb hub. OBSERVED (P3). The owner's "5 Gbps link,
   ~3 Gbps real" is either a different port/cable combination or a Gen-1 hub in the path. Both
   numbers are recorded; the throughput analysis below does not depend on which is true, and I say
   where it does.

---

## 1. USB: what the iPad actually is on the wire

### 1.1 The device and its functions

| Item | Value | Label |
|---|---|---|
| VID:PID | `05ac:12ab` (Apple), product string generic | OBSERVED (P3) |
| Enumeration | USB 3.2 Gen 2×1, `speed=10000`, `version=3.20`, behind hub `05e3:0625` at 10 Gb | OBSERVED (P3) |
| Function 1 | interface `5.2` → netdev `usb0`, host `10.42.1.1/24`, UP | OBSERVED (P3) |
| Function 2 | interface `5.4` → netdev `usb1`, DOWN, never configured | OBSERVED (P3) |
| Class binding | `cdc_ncm` on both (CDC Communications + CDC Data) | OBSERVED (P3) |
| Kernel aliases | `usb:v05ACp12A8d*…in02*`, `…12ABd*…in02*`, `…in04*` all match `cdc_ncm` | OBSERVED (`modinfo cdc_ncm`) |
| Power | `control=on`, `autosuspend_delay_ms=2000`, `runtime_status=active` | OBSERVED (P3) |

So the iPad presents **standard CDC-NCM Ethernet functions**, not a vendor protocol. That is the
single most important fact in this document: the data path is a normal Linux Ethernet driver, and
everything Sunbeam can do to an Ethernet link (qdisc, DSCP, ethtool stats, MTU, IPv6, mDNS) applies
unchanged.

Two NCM functions is unusual and unexplained. One is the tethering/uplink interface; the second is
probably the "USB Ethernet" gadget that iPadOS also exposes for developer/Continuity use. Nothing in
the kernel or Apple documentation I found names the second one. UNVERIFIED — do not build on `usb1`.

### 1.2 `cdc_ncm` vs `ipheth` vs `rndis_host`

| Driver | Matches | Role here |
|---|---|---|
| `cdc_ncm` | class 02/0D (NCM) **and** explicit Apple aliases `05ac:12a8/12ab` | **What is bound.** Standard NCM, multi-packet aggregation via NTB |
| `ipheth` | `icFF iscFD ip01` — Apple vendor-specific "iPhone USB Ethernet" | Older iPhone tethering; would only bind if the device exposed that vendor interface |
| `rndis_host` | class `02/02/FF` and Microsoft RNDIS aliases | Not involved; RNDIS is the Windows-world alternative and is slower/worse |
| `apple_mfi_fastcharge` | any `05ac:*` | Charging quirk only (raises input current limit); no data role |

`ipheth` is described by its own module as "Apple iPhone USB Ethernet driver" (OBSERVED,
`modinfo`). It is a single-URB, no-aggregation driver — strictly worse than NCM. The fact that this
iPad takes `cdc_ncm` is good news and means **there is no reason to prefer `ipheth`** even if a
future iPad model exposes it.

### 1.3 Pairing and trust: two independent planes

This is the part most likely to be mis-designed. There are two separate things on this cable:

* **Data plane (NCM).** Handled entirely by `cdc_ncm`/`usbnet`. usbmuxd's own README states:
  "usbmuxd is not used for tethering data transfers which uses a dedicated USB interface to act as
  a virtual network device." WEB [4]. OBSERVED corroboration: `usb0` came up and passed 2 ms pings
  in P3 while `idevice_id -l` was failing in this session for lack of a device.
  **Consequence: the stream link works with no pairing, no trust prompt, no usbmuxd.**
* **Control plane (lockdown/usbmuxd).** `ideviceinfo`, `idevicepair`, screenshots, battery — all go
  through usbmuxd over the *usbmux* interface and require a **trusted pairing record**. The record
  lives in `/var/lib/lockdown/<UDID>.plist`; this laptop already has
  `00008103-001C752E0144201E.plist` from 30 Nov. OBSERVED. First-time trust requires the user to tap
  "Trust" on the iPad; there is no way around it without jailbreak, and libimobiledevice explicitly
  does not require jailbreak for everything else. WEB [5].

**Design rule:** treat model detection as an *enhancement* that silently degrades. If
`idevicepair validate` fails or usbmuxd is absent, fall back to the resolution Moonlight reports or
the last known profile, and never block the stream on it.

### 1.4 NCM framing and the throughput ceiling

NCM aggregates many Ethernet frames into one **NTB** (NCM Transfer Block) carried by one USB bulk
transfer. The driver's own constants (`include/linux/usb/cdc_ncm.h`, CODE):

| Constant | Value | Meaning |
|---|---|---|
| `CDC_NCM_NTB_MAX_SIZE_TX/RX` | 65536 | absolute cap the driver will honour |
| `CDC_NCM_NTB_DEF_SIZE_TX/RX` | 16384 | **what the driver actually asks for at probe** |
| `CDC_NCM_MIN_DATAGRAM_SIZE` | 1514 | min `wMaxDatagramSize` |
| `CDC_NCM_MAX_DATAGRAM_SIZE` | 8192 | max `wMaxDatagramSize` it will accept |
| `CDC_NCM_DPT_DATAGRAMS_MAX` | 40 | **hard cap on datagrams per NTB** |
| `CDC_NCM_TIMER_INTERVAL_USEC` | 400 | TX batching timer default |

The critical code path is `cdc_ncm_setup()` (CODE, `drivers/net/usb/cdc_ncm.c:702-716`):

```c
/* be conservative when selecting initial buffer size to
 * increase the number of hosts this will work for */
def_rx = min_t(u32, CDC_NCM_NTB_DEF_SIZE_RX, dwNtbInMaxSize);
def_tx = min_t(u32, CDC_NCM_NTB_DEF_SIZE_TX, dwNtbOutMaxSize);
cdc_ncm_update_rxtx_max(dev, def_rx, def_tx);
```

On this iPad `dwNtbInMaxSize = dwNtbOutMaxSize = 32764` (OBSERVED, P3), but the driver still
programs **16384** — exactly the `rx_max=16384 / tx_max=16385` P3 measured. The 32 KB the device
advertises is left on the table, on both directions, because 16 KB is the conservative default.

`rx_max` and `tx_max` are `DEVICE_ATTR_RW` (CODE, `cdc_ncm.c:307-308`), clamped to
`[min_datagram+NDP+NTH, device_max]`. A root write of `32764` is legal and doubles the per-URB
payload. **This is the single cheapest experiment available and it was not run** (no writes allowed
tonight; and the workers were streaming). It is the top-ranked tuning item in §5.

Also capped: `wNtbOutMaxDatagrams = 512` is clamped to `CDC_NCM_DPT_DATAGRAMS_MAX = 40`
(CODE, `cdc_ncm.c:592-594`). At 1500-byte frames, 40 datagrams ≈ 60 KB, so the 32 KB NTB fills
first — the datagram cap is not binding, the NTB size is.

### 1.5 Why ~3 of 5 Gbps

Arithmetic first. 3 Gbit/s = 375 MB/s; at 32 764 B per NTB that is **11 400 NTBs/s**, i.e. 88 µs per
NTB. At 16 384 B per NTB (what the driver actually programs) it is **22 900 NTBs/s**, 44 µs each.
At 5 Gbit/s with 16 KB NTBs: 38 100 NTBs/s, 26 µs each. Those are *end-to-end* per-transfer times,
so they require several bulk transfers in flight, not one — which is what `usbnet`'s TX queue
provides.

Three candidate limiters, in order of how much I believe them:

1. **16 KB NTB instead of 32 KB** (§1.4). Halves the payload per URB and doubles the per-URB
   overhead (NTH + NDP ≈ 24-60 B, URB setup, completion interrupt). INFERRED, high confidence,
   trivially testable.
2. **iPad-side NCM stack.** P3 measured **2.0 ms RTT** on a point-to-point 10 Gb link with 0 %
   loss, invariant between 56 B and 1200 B payloads. That is not serialisation and not the host;
   it is per-packet cost in iPadOS (one core doing NCM framing + checksum + copy, no TSO/GSO).
   INFERRED (P3's data, my interpretation), and consistent with 3 Gbps being "the iPad's CPU
   number" rather than a USB number.
3. **Host offloads are off.** P3: `tso off`, `gso off`, `tx/rx-checksum off`,
   `scatter-gather off`, `gro on`. OBSERVED. `cdc_ncm` cannot do TSO/GSO by design (frames must be
   individually addressable inside the NTB), so this is not a configuration mistake — but it means
   every 1500-byte frame costs a copy and a checksum in software on both ends.

The `tx_timer_usecs=400` batching hold (OBSERVED, P3; default `CDC_NCM_TIMER_INTERVAL_USEC`) adds up
to 0.4 ms to the *tail* of each burst. For 60 fps video that is ≤ 2.4 % of a frame period; it is not
the 3 Gbps limiter, but it is a real latency floor component on small packets (input, audio).

**What would settle it**, when the link is free: read `ethtool -S usb0` (`tx_ntbs`, `rx_ntbs`,
`tx_reason_ntb_full`, `tx_reason_ndp_full`, `tx_reason_max_datagram`), then raise `tx_max`/`rx_max`
to 32764 and repeat. If `tx_reason_ntb_full` dominates, bigger NTBs help. If NTB counts rise
proportionally with bytes and rate does not move, it is the iPad. NOT RUN.

### 1.6 Is 10 Gbps possible? No.

* USB4/Thunderbolt networking (`thunderbolt-net`, USB4NET) requires **two hosts** running the
  Apple ThunderboltIP protocol; the kernel doc says "currently we only support Apple ThunderboltIP
  protocol" and describes `thunderbolt0` interfaces appearing when both ends are hosts. WEB [6].
  The iPad Air's own spec sheet lists "USB 3 (up to 10Gb/s)" under the USB-C port and **no
  Thunderbolt / USB 4**, unlike iPad Pro. WEB [7]. No TB partner is present on either domain now
  (`/sys/bus/thunderbolt/devices` has only `0-0`, `1-0`, and `boltctl list` is empty). OBSERVED.
  → thunderbolt-net is impossible with this iPad.
* NCM itself cannot reach 10 Gbps: 65536 B is the driver's absolute NTB ceiling, so 10 Gbit/s
  needs 19 000 NTBs/s at 64 KB (and 38 000 at 32 KB, 76 000 at 16 KB) with zero per-URB overhead.
  The driver also caps at 40 datagrams/NTB. INFERRED from CODE.
* Practical ceiling with the observed hardware: **3–4 Gbps**, i.e. what the owner already sees.

**Conclusion: stop treating 10 Gb/s as a target.** The USB path is already 4-5× faster than the
Wi-Fi path (§2). Effort is better spent on the 3→3.8 Gbps step (§1.4) and on latency, not on a
transport that does not exist on this tablet.

### 1.7 DisplayPort alt mode: the iPad cannot be a display sink

The spec sheet's USB-C section lists "Charging / DisplayPort / USB 3 (up to 10Gb/s)" and a separate
"Display Support" section describing *digital video output* to an external display up to 6K60. WEB
[7]. That is DP **source** only. There is no documented mode in which an iPad accepts DP input, and
no iPad has ever shipped one; Apple's "use iPad as a second display" feature is **Sidecar**, a
proprietary Mac-to-iPad protocol, not DP. WEB [7] (absence) + INFERRED.

**Consequence for the product:** the "second display" must always be a Moonlight client decoding a
stream. There is no zero-copy, encode-free path where the laptop drives the iPad's panel over the
cable. Any roadmap item that assumes "just send DP over USB-C" is dead on arrival; this is worth
stating in the README because it is the first thing a technical buyer will ask.

### 1.8 Power delivery while tethered

The laptop exposes two UCSI source power supplies; `port1` is `power_role=source`,
`power_operation_mode=3.0A`, Type-C rev 1.1, and the partner PDO set is populated (`pd0..pd3`).
`ucsi-source-psy-USBC000:002` advertises 5 V / 3 000 000 µA = **15 W**. OBSERVED.

So: **yes, the laptop can charge the iPad while tethering**, but at the USB default 15 W ceiling
unless a higher PDO is negotiated; the iPad's own adapter is 20 W. Expect "charging, slowly" or
"holding" during a stream, not fast charge — and the iPad's battery will still fall under heavy
decode + bright panel. OBSERVED (capability) + INFERRED (net effect).

Data and power roles are independent in Type-C, so a source-role port can still be a USB host. The
observed `data_role=device` on both ports is a UCSI reporting quirk of the current dock topology,
not a blocker; when the iPad was attached (P3) it enumerated as a device behind the hub. UNVERIFIED
which port the owner uses.

Feature value: a "charging while tethered" indicator that reads
`/sys/class/power_supply/ucsi-source-psy-*/{online,voltage_now,current_max}` and
`/sys/class/typec/port*/{power_role,power_operation_mode}` is cheap, needs no root (world-readable),
and answers the #1 support question for a tablet-as-monitor product ("why is my iPad dying").

### 1.9 Autosuspend, LPM, and latency

P3 caught `power/control=on`, `autosuspend_delay_ms=2000`, `runtime_status=active` for the iPad
function. OBSERVED. `usbnet` devices are runtime-PM capable, and if the link goes idle between
frames a suspend/resume cycle costs milliseconds. In practice an active video stream keeps the
device busy, so this matters for **input-only idle periods**, not for streaming. INFERRED.

`mt7925e` exposes `disable_aspm=N`; there is no equivalent per-device knob for the iPad beyond
`power/control`. USB 3 link power management (U1/U2) is enabled by default and adds ~µs-to-ms
wakeup; the kernel has `usbcore.usb2_lpm_disable` / `usbcore.usb3_hardware_lpm` (module params, boot
time, root). INFERRED — worth one experiment, not worth a feature.

### 1.10 libimobiledevice: what it can tell us without jailbreak

| Capability | Tool / key | Needs trust pairing? | Value to Sunbeam |
|---|---|---|---|
| Model identifier (`iPad13,1` etc.) | `ideviceinfo -k ProductType` | yes | exact panel + scale lookup (D-10's missing input) |
| iOS version | `-k ProductVersion` | yes | feature gating (e.g. Stage Manager, HDR) |
| Device name/UDID | `-k DeviceName`, `-k UniqueDeviceID` | yes | profile keying that survives cert rotation |
| Battery / charging | `idevicediagnostics` / battery domain | yes | "is it charging" without guessing |
| Screen size in pixels | not exposed as a key; must map ProductType → spec table, or `idevicescreenshot` dimensions | yes (screenshot also needs developer image) | confirm the 2360×1640 profile |
| Screen *usable* area / scale | not exposed | — | infer from model + iPadOS display-zoom setting; UNVERIFIED |

The laptop already has `ideviceinfo`, `idevicepair`, `usbmuxd`, and a pairing record. OBSERVED.
`ideviceinfo` currently fails only because no device is attached (`ERROR: Unable to retrieve device
list!`, rc 255). OBSERVED.

**Do not** use `idevicescreenshot` for resolution detection in production: it needs a mounted
developer image and takes a full framebuffer copy (slow, permission-heavy). A static
ProductType→(width,height,scale) table is enough and can be shipped as data.

---

## 2. Wi-Fi

### 2.1 What the radio can do

MT7925 (Filogic 360), `mt7925e`, Wi-Fi 7 marketing but **EHT without MLO and without 320 MHz** as
reported: `iw list` shows EHT MAC caps of only `EPCS Priority Access` + `OM Control`, EHT-MCS maps
for `BW <= 80` and `BW = 160`, and the self-managed regdomain carries `NO-320MHZ` on every band.
No `TWT Requester/Responder` lines appear in the HE MAC capabilities either. OBSERVED.

| Capability | Value | Label |
|---|---|---|
| Bands | 2.4 GHz (1-13, 12-13 no-IR), 5 GHz, 6 GHz (all no-IR) | OBSERVED |
| Streams | 2 TX / 2 RX (`Available Antennas TX 0x3 RX 0x3`) | OBSERVED |
| Max width | 160 MHz (5 GHz), 80 MHz AP per EHT-MCS map | OBSERVED |
| AP mode | supported (`* AP`, `* AP/VLAN`, `start_ap`) | OBSERVED |
| A-MPDU | RX max 65 535 B, min spacing 1 µs | OBSERVED |
| A-MSDU | max 7935 B | OBSERVED |
| Airtime fairness / AQL | `[AIRTIME_FAIRNESS]`, `[AQL]` extended features | OBSERVED |
| AP+STA concurrency | `#{managed,P2P-client} <= 2, #{AP} <= 1, #{P2P-device} <= 1, total <= 3, #channels <= 1` | OBSERVED |
| Current AP | 5 GHz ch36, 80 MHz, WPA2-PSK, `ipv4.method shared`, txpower 14 dBm | OBSERVED |
| Current client | `960.7 MBit/s 80 MHz HE-MCS9 HE-NSS2`, −48 dBm, WMM yes, 27 349 retries / 254 000 pkts | OBSERVED |

### 2.2 6 GHz is unusable for the hotspot, and this is the biggest Wi-Fi finding

Every one of the **59** channel entries in Band 4 (5955–7115 MHz, 20 MHz spacing) is marked `no IR`
— 59 of 59, no exceptions. OBSERVED. Per
`nl80211.h`, `NL80211_FREQUENCY_ATTR_NO_IR` means "no mechanisms that initiate radiation are
permitted on this channel, this includes sending probe requests, or **modes of operation that
require beaconing**". WEB [8]. An AP beacons. Therefore **hostapd/wpa_supplicant cannot start an AP
on 6 GHz on this machine**, regardless of what `WIFI-PROPERTIES.6GHZ: yes` in NetworkManager
suggests (that flag only means the card can *scan/associate* there).

Cause: the driver's self-managed regdomain (`iw reg get`, phy#0) lists 5945–7125 MHz with
`PASSIVE-SCAN` and 12 dBm. That is what a device reports when it has no 6 GHz AP channel list /
AFC/LPI entitlement. Changing it needs a driver/firmware regd fix, not a `reg set` (self-managed
phys ignore user regdom). INFERRED from the reg dump + cfg80211 semantics.

Also note `NO-320MHZ` on *every* band in the self-managed regd, so 320 MHz is out even on 5 GHz.

**Feature consequence:** the "hotspot channel auto-select and 6 GHz" idea from the brief must be
cut down to **5 GHz auto-select**. Promising 6 GHz would be a support-ticket generator.

### 2.3 Hotspot + Wi-Fi uplink can only share one channel

`#channels <= 1` for the AP + managed combination (OBSERVED). So "shared AP" mode — laptop joins
the home Wi-Fi *and* runs its own AP on the same card — works only if both are on the **same
channel**, which means the AP inherits the uplink's channel and its congestion, and the AP's clients
compete with the laptop's own uplink traffic for airtime on that one channel. With Ethernet or USB
uplink (the current setup) the AP is free to pick its own channel. OBSERVED capability + INFERRED
effect.

**Feature consequence:** a mode selector that *refuses* "Wi-Fi uplink + hotspot on different
channels" and explains why, preferring Ethernet/USB uplink whenever the hotspot is on. This is
exactly the kind of thing Sunbeam currently gets wrong silently (P1: `hotspot.json` band 5 GHz
channel 1 — a 2.4 GHz channel number in a 5 GHz config, i.e. already inconsistent).

### 2.4 The iPad's own Wi-Fi ceiling

iPad Air (5th gen, M1): "Wi-Fi 6 (802.11ax) with 2×2 MIMO; speeds up to 1.2 Gbps", Bluetooth 5.0.
WEB [7]. 1.2 Gbps is the 80 MHz 2×2 MCS11 PHY rate; Apple's iPad implementations do not do 160 MHz.
So:

* 160 MHz on the AP buys **nothing** for this client; 80 MHz is the correct width.
* Real throughput ~600–800 Mbit/s at −48 dBm with a clean channel; the `39 Mb/s` in
  `nmcli CAPABILITIES.SPEED` is a cosmetic NM estimate, not a measurement (OBSERVED; P1 quotes the
  same figure from the old WIFI-CAPABILITIES doc).
* At 3 Gbps on USB vs ~0.7 Gbps on Wi-Fi, USB is ~4× faster in the good case and infinitely better
  in the bad case.

### 2.5 Latency factors that matter, ranked

| Factor | State here | Effect on a 60 fps stream | Action |
|---|---|---|---|
| Power save | `Power save: off` for the AP; client's PS is the iPad's choice | iPad PS can add 10-100 ms bursts if it dozes | cannot control from AP; WMM U-APSD ("AP-side u-APSD" supported) helps |
| Channel congestion | survey on 5180: busy 1 537 s of 112 328 s = **1.4 %** | none today | auto-select should *measure* this, not assume |
| DFS | ch52-64, 100-144 need radar detection; ch36-48/149-165 do not | DFS CAC (60 s) at AP start; radar event = channel switch = stream freeze | restrict auto-select to non-DFS unless the user opts in |
| A-MPDU/A-MSDU | 65 KB / 7935 B, 1 µs spacing | good aggregation already | nothing to do |
| Airtime fairness / AQL | both supported | prevents one client starving others | leave on; expose counters |
| WMM/QoS | WMM yes; Sunshine tags DSCP 40 video / 48 audio (CODE) | DSCP 40 → UP 5 → AC_VI, 48 → UP 6 → AC_VO (CODE, `cfg80211_classify8021d`, RFC 8325 top-3-bits mapping) | verify the client requests QoS; otherwise tagging is skipped |
| TWT | not advertised | n/a | out of scope |
| MLO | not advertised | n/a | out of scope |
| Roaming | single BSS, no roaming | none | n/a |

The DSCP chain is worth spelling out because it already exists end-to-end and nobody has verified
it: Sunshine sets `IP_TOS = 40` for video and `48` for audio when `dscp_tagging` (default **true**,
CODE `config.cpp:824`) **and** the client's `videoQosType != 0` (CODE `stream.cpp:2227`). Linux then
classifies the skb with `cfg80211_classify8021d()`, which for IPv4 takes the DS field and uses
`dscp >> 5` (top three bits, RFC 8325 §2.3) as the 802.1D user priority — 40→5, 48→6 — and mac80211
maps UP 5/6 to WMM AC_VI/AC_VO. CODE [3]. So the mechanism is real *provided Moonlight iOS asks for
it*; whether it does is UNVERIFIED and is a 2-minute check in the Moonlight log or a `tcpdump -v`
of the RTSP ANNOUNCE.

### 2.6 IPv6 link-local and mDNS are half-missing

* `wlan0` has **no** link-local address (`ip -6 addr show wlan0` empty). OBSERVED. So the hotspot is
  IPv4-only; a client that arrives before DHCP cannot be addressed by `fe80::`.
* Avahi already publishes `_nvstream._tcp` on `wlan0` (IPv4) and on the Ethernet uplink (v4+v6).
  OBSERVED. `usb0` cannot publish because it is down/unconfigured when the iPad is away.
* The laptop is **not** a USB gadget (`/sys/class/udc` absent), so "laptop pretends to be a USB
  Ethernet dongle" is impossible. OBSERVED.

Feature consequence: publish `_nvstream._tcp` on **every** Sunbeam-owned interface (usb0, wlan0,
Ethernet) and enable IPv6 LL on the hotspot. Moonlight's discovery then works identically on all
four transports with no hard-coded IP, and the fallback order can be driven by which interface
answered.

### 2.7 Intel iwlwifi, for the record

Since the brief asked: Intel's `iwlwifi` in AP mode is limited to 2.4/5 GHz (no 6 GHz AP on most
parts), is subject to the same `NO-IR`/LAR rules, and historically allows only one AP interface with
`#channels <= 1` for AP+STA — the same structural constraint observed here on MediaTek. WEB/INFERRED
[9]. It does not apply to this laptop; keep it only as a portability note for other owners' hardware.

---

## 3. The other transports

| Transport | State | Verdict |
|---|---|---|
| **Ethernet direct** | `enp0s13f0u3c2` is an **AX88179B bound to `cdc_ncm` instead of `ax88179_178a`** (OBSERVED, P3) — the known 10-15 ms latency bug in this homelab | Lowest latency of all paths (~1 ms) *if* the driver binding is fixed (root, udev rule). Best "docked" mode. Feature: detect and warn/repair binding |
| **Bluetooth PAN** | iPad BT 5.0; laptop has `btusb` (Foxconn/Hon Hai `0489:e111`) | ~1-2 Mbit/s, 20-50 ms. Fine for a control/heartbeat channel, useless for video. Document as out of scope |
| **AWDL** | Apple-proprietary ad-hoc Wi-Fi; Linux support only via the reverse-engineered OWL userspace, which needs **active monitor mode with frame injection** and is explicitly "not all features … might be incompatible with future AWDL versions" WEB [10] | Not viable. Requires a second radio, monitor mode, and Apple cooperation we do not have |
| **Wi-Fi Direct / P2P** | Card supports P2P-GO/client. iPadOS exposes no P2P group API to third-party apps; the only Apple-sanctioned P2P is AWDL/AirDrop and Multipeer Connectivity | Impossible for a stock Moonlight client. Do not build |
| **USB gadget (laptop as device)** | no UDC | Impossible |
| **USB4/Thunderbolt** | no TB on this iPad | Impossible |

---

## 4. Feature table (what each finding enables)

Feasibility: **P** possible now, **W** workaround, **I** impossible. Root: does it need root on the
laptop. Fork: does it need a Sunshine fork change (vs Sunbeam-side only).

| # | Feature | Evidence | Feas | Root | Fork | Value |
|---|---|---|---|---|---|---|
| F1 | Transport preference + auto-failover USB→Wi-Fi→Eth with reason surfaced | §1.1, §2.4, P3 2 ms vs Wi-Fi | P | no | no | very high |
| F2 | NCM NTB doubling (`tx_max`/`rx_max` 16384→32764) | §1.4, CODE | P | yes | no | high (unmeasured) |
| F3 | Link-health monitor from `cdc_ncm` ethtool stats + `iw station dump` + qdisc drops | §1.5, OBSERVED counters exist | P | no | no | high |
| F4 | iPad model → exact panel resolution via `ideviceinfo ProductType`, graceful without trust | §1.10 | P | no | no | high |
| F5 | Hotspot 5 GHz channel auto-select using `iw survey` busy time, non-DFS first, 80 MHz | §2.2, §2.5 | P | no | no | high |
| F6 | Refuse/flag AP+Wi-Fi-uplink on different channels | §2.3 | P | no | no | high |
| F7 | Charging-while-tethered status + 15 W warning | §1.8 | P | no | no | medium |
| F8 | DSCP/WMM verification (and per-profile force) | §2.5, CODE | P | no | maybe | medium |
| F9 | mDNS + IPv6 LL on all Sunbeam interfaces | §2.6 | P | maybe (sysctl) | no | medium |
| F10 | Ethernet driver-binding check (AX88179B on `cdc_ncm`) | §3, P3 | P | yes | no | medium |
| F11 | `tx_timer_usecs` / `ndp_to_end` experiment harness (latency, not throughput) | §1.4, CODE | W | yes | no | low-medium |
| F12 | USB autosuspend/LPM guard during stream | §1.9 | P | yes | no | low |
| F13 | BT PAN heartbeat/control channel | §3 | W | no | yes | low |
| F14 | 6 GHz hotspot | §2.2 | **I** | — | — | none (kill it) |
| F15 | USB4/TB or DP-alt-mode display path | §1.6, §1.7 | **I** | — | — | none (kill it) |
| F16 | AWDL / Wi-Fi Direct transport | §3 | **I** | — | — | none (kill it) |
| F17 | 10 Gbps USB target | §1.6 | **I** | — | — | none (kill it) |

---

## 5. Ranked top 15 (by value ÷ effort, evidence attached)

1. **Transport preference + auto-failover with visible reason.** USB is ~4× Wi-Fi and 2 ms vs
   ~3 ms RTT; failover on `carrier` loss, RTT > threshold, or `tx_reason_ntb_full` spike. §1.1/§2.4,
   P3 measurements. Sunbeam-side only.
2. **NCM NTB doubling.** `echo 32764 > /sys/class/net/usb0/cdc_ncm/tx_max` (and `rx_max`) recovers
   the 32 KB the iPad advertises but the driver declines by default. CODE `cdc_ncm.c:702-716` +
   OBSERVED `rx_max=16384 / dwNtbInMaxSize=32764`. Needs root, needs a measurement run, could be
   the whole 3→4 Gbps story.
3. **Link-health panel driven by real counters**, not NM's `CAPABILITIES.SPEED` (39 Mb/s is
   meaningless). `ethtool -S usb0` gives `tx_ntbs`, `tx_reason_ntb_full`, `tx_reason_max_datagram`;
   `iw dev wlan0 station dump` gives 960.7 Mbit/s, retries, signal; `tc -s` gives drops. All
   world-readable. §1.5/§2.5.
4. **Model→resolution autodetect over USB**, with `idevicepair validate` as the gate and a static
   ProductType table, degrading to Moonlight's reported mode. §1.10. Directly unblocks D-10 without
   a client change.
5. **Hotspot 5 GHz auto-select**: score channels by `iw survey` busy fraction, exclude DFS and all
   exclude DFS and all of 6 GHz (59/59 channels NO-IR), fix the current 2.4 GHz-channel-number-in-5 GHz-config bug.
   §2.2/§2.5, P1 `hotspot.json`.
6. **Concurrency guard for shared-AP mode**: `#channels <= 1` means Wi-Fi uplink + hotspot must be
   co-channel; prefer Ethernet/USB uplink and say so in the UI. OBSERVED `iw list`.
7. **Charging-while-tethered indicator** reading UCSI (`15 W` ceiling observed), plus a warning that
   a stream will out-drain the charger. §1.8.
8. **DSCP/WMM end-to-end check**: Sunshine already tags 40/48 (default on) and Linux maps to
   AC_VI/AC_VO; verify the iOS client requests it, then surface the state and allow forcing it per
   profile. §2.5, CODE.
9. **mDNS + IPv6 LL on usb0/wlan0/Ethernet** so Moonlight discovery works on every transport with
   no hard-coded address (today `wlan0` has no LL at all). §2.6, OBSERVED avahi output.
10. **Ethernet binding check/repair** for the AX88179B-on-`cdc_ncm` mis-bind, which currently
    poisons every "LAN is slow" comparison with 10-15 ms. §3, P3.
11. **USB power/PM guard**: keep `power/control=on`, warn if `runtime_status=suspended` mid-stream,
    optionally test `usbcore.usb3_hardware_lpm=0`. §1.9.
12. **`tx_timer_usecs`/`ndp_to_end` lab harness** (root, experimental) to quantify the 400 µs
    batching cost on input latency — measure before shipping anything. §1.4.
13. **Documented transport capability matrix in-app** ("USB 3 Gbps / Wi-Fi 6 ~0.7 Gbps / Eth 1 Gbps
    1 ms / BT no / 6 GHz no / TB no"), so support questions die. Evidence throughout.
14. **BT PAN as heartbeat only** — cheap reachability signal when USB/Wi-Fi are down; never video.
    §3.
15. **Kill-list item**: explicitly mark 6 GHz hotspot, USB4/TB networking, DP-alt-mode input, AWDL,
    Wi-Fi Direct, and "10 Gbps USB" as unsupported with the one-line reason, in the roadmap and the
    README. Prevents the next round of work from re-deriving them.

---

## 6. What I could not determine tonight

* Actual `tx_max`/`rx_max` effect on throughput (needs a write + iperf; both forbidden).
* Whether Moonlight iOS sets `videoQosType` (DSCP gating) — needs a live stream + packet capture.
* Which USB-C port the owner uses, and whether the 5 vs 10 Gb discrepancy is cable/hub/port.
* Whether the second NCM function (`usb1`) has a purpose Sunbeam could use.
* 6 GHz AP behaviour with a different regdomain/firmware — the current firmware reports the whole
  band passive; that is a vendor/driver property, not a setting.
* iPad battery/charging readout via libimobiledevice (needs the device attached and trusted).

---

## 7. Sources

1. Linux kernel, `drivers/net/usb/cdc_ncm.c` (torvalds/master) — NTB setup, 40-datagram clamp,
   `tx_timer_usecs`/`ndp_to_end`/`rx_max`/`tx_max` sysfs.
   https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/net/usb/cdc_ncm.c
2. Linux kernel, `include/linux/usb/cdc_ncm.h` — `CDC_NCM_NTB_MAX_SIZE_*` 65536,
   `CDC_NCM_NTB_DEF_SIZE_*` 16384, `CDC_NCM_DPT_DATAGRAMS_MAX` 40, `CDC_NCM_TIMER_INTERVAL_USEC` 400.
   https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/include/linux/usb/cdc_ncm.h
3. Linux kernel, `net/wireless/util.c`, `cfg80211_classify8021d()` — DSCP → 802.1D UP, RFC 8325
   §2.3 top-three-bits rule. https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/net/wireless/util.c
4. usbmuxd README — "usbmuxd is not used for tethering data transfers which uses a dedicated USB
   interface to act as a virtual network device." https://github.com/libimobiledevice/usbmuxd
5. libimobiledevice README — no jailbreak required; device info/screenshot/backup interfaces.
   https://github.com/libimobiledevice/libimobiledevice
6. Kernel docs, "USB4 and Thunderbolt" — networking over Thunderbolt, Apple ThunderboltIP only,
   USB4NET vs USB4STREAM. https://docs.kernel.org/admin-guide/thunderbolt.html
7. Apple, "iPad Air (5th generation) — Tech Specs" — USB-C: Charging, DisplayPort, USB 3 up to
   10 Gb/s; Wi-Fi 6 2×2 up to 1.2 Gbps; Bluetooth 5.0; digital video *output* up to 6K60.
   https://support.apple.com/en-us/111887
8. Linux UAPI, `include/uapi/linux/nl80211.h` — `NL80211_FREQUENCY_ATTR_NO_IR`: "no mechanisms that
   initiate radiation are permitted … or modes of operation that require beaconing."
   https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/include/uapi/linux/nl80211.h
9. Kernel docs, `networking/cdc_mbim.rst` — `prefer_mbim` policy for NCM/MBIM functions.
   https://docs.kernel.org/networking/cdc_mbim.html
10. OWL (Open Wireless Link) README — AWDL reimplementation, requires active monitor mode with frame
    injection, incomplete and version-fragile. https://github.com/seemoo-lab/owl

Local corroboration (not web): P3-latency-usb.md for the live USB numbers, P1-current-state.md for
`hotspot.json`/`nmcli`/driver facts, and `/root/projects/sunshine-src/src/platform/linux/misc.cpp`
for the DSCP values.
