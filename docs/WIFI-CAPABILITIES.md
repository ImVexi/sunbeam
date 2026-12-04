# Wi-Fi capabilities — measured on the target laptop

From `iw list` / `iw reg get` on the host, not from the vendor's marketing sheet.

## Interface combinations

```
 * #{ managed, P2P-client } <= 2, #{ P2P-GO } <= 1, #{ P2P-device } <= 1,
   total <= 3, #channels <= 2
 * #{ managed, P2P-client } <= 2, #{ AP } <= 1, #{ P2P-device } <= 1,
   total <= 3, #channels <= 1
```

Reading the second line, which is the one that governs "laptop shares its WAN to the iPad over Wi-Fi":

- **AP + managed simultaneously: yes.** One AP interface and up to two client interfaces.
- **`#channels <= 1`: the AP and the uplink must share one channel.**

That kills the naive repeater idea. Hosting a 5 GHz hotspot *and* connecting to a school 5 GHz network
on a different channel is not a supported combination on this radio — the firmware would have to sit on
two channels at once. Same-channel repeating works but halves the airtime: every packet crosses the
radio twice.

Consequences for the connection modes:

| Mode | Feasible | Notes |
|---|---|---|
| USB-C direct (NCM) | yes, independent of Wi-Fi | preferred: no radio contention at all |
| Ethernet direct | yes | second-best, no radio at all |
| Hotspot with WAN from a *different* interface (Ethernet, USB tether) | yes | the useful case: laptop on Ethernet, AP on Wi-Fi |
| Hotspot with WAN from the *same* radio, different channel | **no** | `#channels <= 1` |
| Hotspot with WAN from the same radio, same channel | yes | throughput roughly halves; fragile |

## Regulatory

- `country US: DFS-FCC` — 2.4 GHz usable, DFS channels available in 5 GHz with the usual radar
  constraints (no IR until a CAC completes).
- Never set a false regulatory domain to unlock channels; out-of-band operation is illegal and the
  project must fail closed instead.

## Bands

- 2.4 GHz: HT20/HT40, HE (802.11ax) supported.
- 5 GHz: HE with 80 MHz and 160/80+80 MHz capability reported.
- 6 GHz: the radio supports it, but the M1 iPad Air does not, so it is not a usable
  path for this project. The hotspot picker is driven by the card, not the client;
  choose 5 GHz or 2.4 GHz for this iPad.

## Measured link quality (Wi-Fi hotspot path)

With the iPad associated to the laptop's 5 GHz AP (channel 149, 20 MHz) and the laptop
uplink on Ethernet: 3.17 ms average latency, 0.53 ms jitter, 0% loss, PHY 286.7 Mbit/s
at −45 dBm, against a 39 Mbps HEVC stream. Roughly 7x headroom.

Through the household router with the iPad on the same LAN, the same measurement was 48 ms average with
45 ms jitter — the radio contention of two stations sharing one AP, not a codec or CPU limit.
