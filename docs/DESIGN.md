# Design rule: the system is the source of truth

The app asks the system what is true, shows that, and controls intent. It does not
reimplement what the driver, kernel, NetworkManager, KWin or Sunshine already decide.

## The rule

1. **Read from the owner.** Capabilities come from `iw list` and `iw reg get`. Negotiated
   state comes from `iw dev` and `station dump`. Displays come from KWin. Uplinks come from
   the routing table and NetworkManager. Encoder state comes from Sunshine. Never from a
   table we maintain, and never from an assumption about hardware.

2. **Control intent, not outcome.** Set "auto channel, 160 MHz preferred" and let the card
   pick. Do not compute a channel. Set a display mode and let the compositor apply it. The
   system decides; we state what we want and then report what happened.

3. **Surface, do not derive.** If the regulatory domain says `NO-320MHZ`, say that. Do not
   keep a list of cards that support 320 MHz - that list is wrong the day a new card ships.

4. **Our own code is only for gaps.** We own what no system component owns:
   - wired-first uplink selection and failover without flapping
   - passthrough and NAT following the active uplink
   - knowing which client is on which link
   - reconciling desktop state after a crash
   Everything else is an adapter.

5. **Missing means missing.** When the system cannot answer, show why. Never substitute a
   default that looks plausible: a fabricated number is worse than "unavailable", because
   nobody investigates a number that appears to work.

## What this replaced

`hotspot_plan.py` (748 lines) computed bands, channels, widths, DFS avoidance and start
fallback - all of which NetworkManager and hostapd already do, for every card rather than
the one that was tested. Deleted. The surviving capability code parses the driver's own
answer and explains exclusions to the user; it does not second-guess them.

## Test for future changes

Ask: if the driver/kernel/NetworkManager changed tomorrow and handled this properly, would
our code become unnecessary? If yes, it should not exist now.
