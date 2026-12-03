# Glossary and writing rules

One term per concept. If a word is not in this list, it does not go in the UI.

This file exists because the app currently calls the same thing by several names. The
rewrite fails if that is not settled first, so the glossary is written before any text is
changed.

## Terms

**Host** — the Linux machine running this software. Formerly "server", "laptop", "PC" in
various places. Canonical: *Host*. Never "server".

**Client** — any device viewing or controlling the Host. iPad, iPhone, Android, Windows,
macOS, Linux. Canonical: *Client*. Never "device" when a client is meant, never "remote".

**Session** — one live connection between a Client and the Host, from start to disconnect.
Canonical: *Session*.

**Stream** — the video and audio inside a Session. Canonical: *Stream*. A Session can exist
without a Stream (connected, not streaming).

**Pairing** — the one-time exchange that lets a Client connect without re-entering
credentials. Canonical: *Pair*. Its code is a **pairing code**, never "PIN", "password",
"token" or "key" in user-facing text.

**Uplink** — the network connection carrying the Host out to the internet. Canonical:
*Uplink*. Never "WAN", "internet connection", "gateway" in the UI.

**Client link** — the connection between Host and Client: USB cable, hotspot, or the local
network. Canonical: *Client link*. Never "bridge link", "tethered connection".

**Passthrough** — letting the Client reach the internet through the Host. Canonical:
*Passthrough*. Never "sharing", "NAT", "forwarding" in user-facing text.

**Hotspot** — the Host broadcasting its own Wi-Fi network for Clients. Canonical: *Hotspot*.

**Touch profile** — the set of display and input changes applied while a touch Client is
connected. Canonical: *Touch profile*. Never "tablet mode", "touch mode", "iPad mode".

**Device profile** — the settings remembered for one specific Client. Canonical:
*Device profile*.

**Virtual display** — the extra display the Host creates for a Client that has no physical
monitor attached. Canonical: *Virtual display*.

## Writing rules

1. A setting says three things: what it does, when to change it, and the recommended
   choice. Downside goes last, in the same sentence.
2. Recommended values are stated, not implied. "Recommended: Automatic."
3. Buttons name the action: *Start stream*, not *OK*. *Remove client*, not *Delete*.
4. Errors say what happened and what to do next. No error code alone, no blame.
5. Numbers come from the system. If a value cannot be read, the UI says *Unavailable* and
   why. It never shows a plausible default.
6. Technical detail goes under a control labelled **Advanced**. Everything else is written
   for someone who has never configured a network.
7. Short sentences. One idea each. No nested clauses.
8. No hype, no exclamation marks, no "seamless", "blazing", "simply", "just".

## Naming problems found (to fix during rewrite, not before)

- The app is named for one device type in several places while claiming to support any
  Client. Names must describe the function, not the hardware.
- "Connection" is used for three different things: an uplink, a client link, and a paired
  client. Each gets its own term above.
- Speed figures are shown without saying whether they measure the internet or the local
  link. They must be labelled as one or the other.
