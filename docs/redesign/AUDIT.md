# Web UI visual audit

Method: every page (10 routes) shot at 1440x900, 1180x820 and 820x1180 against the fixture
`panel-one-virtual` (`before/`), plus DOM measurements (overflow, label-vs-path hit tests) and a
read of `styles.css` (1.9k lines) and `css/dashboard.css` (1.2k lines). Shots are of fixture data on
127.0.0.1, not a real host. Screenshots were reviewed with the vision tool, which was flaky
(several calls failed or contradicted the code), so findings below are tied to CSS/DOM evidence.

1. **One box for everything.** `.card` (surface fill, 1px border, radius, 24px padding, 24px margin)
   wraps every section on every page, and the dashboard repeats it for the map, four side panels and
   the table, with inner "tile" boxes (`.detail`, `.speed-metric`, `.speed-tile`, `.client-card`,
   `.gesture-card`, `.dash-session-fact`) nested inside. Result: boxes in boxes, no sense of which
   section matters.
2. **Uniform rhythm.** Every section uses 1.5rem padding and 1.5rem gap regardless of content.
   Dense data (tables, link facts) and the hero (topology, stream state) get identical air.
3. **Tracked caps labels.** `text-transform: uppercase` + letter-spacing on nav groups (OPERATE /
   DEVICES / SETTINGS), legend titles (PATH / DISPLAY), table headers, session facts (CODEC, MODE),
   speed labels and tile labels, SVG state text. 11 rules, mostly 0.68-0.75rem.
4. **Subtitle under every heading, some of it debug output.** Dashboard: "eDP-1 idle · Virtual-Monitor
   streaming for iPad · from kscreen-doctor -j" (command line leaked into the UI), plus an arrange
   hint and a table note. Cards carry grey 0.78rem note lines that mostly restate the control above.
5. **Run-on status lines.** `2 clients · 3 links · 2 displays · streaming (h264 · 2360×1640 · 60 fps).
   Updated 09:14:53 PM.`, `Uplink: … · internet passthrough on · internet offline`, device rows with
   `·` chains. Unscannable; the numbers that matter (fps, Mbps, battery) are the same size as prose.
6. **Weak hierarchy.** Almost all text is 0.75-0.9rem. Only the PIN code and the speed test figures are
   large. Stream state, fps, throughput and battery are not.
7. **Stock look.** Accent glow (`radial-gradient` on the map), a 40px grid pattern behind the topology,
   a gradient + backdrop-blur touch banner, drop shadows on the notice and drawer, translucent
   rgba tints on badges/meters, hard-coded hex that bypasses the theme (`#e0a33a`, `#e05454`,
   `#ff6b6b`, `#4c8dff`). Palette comes from the theme system (server-owned) and is left alone.
8. **Fake toggles.** "Animate traffic", "Screen preview", hotspot "Hidden network"/"Start on boot" and
   "Allow fallback" are raw checkboxes (some inside pill buttons) while the Display page has a real
   switch. Two toggle languages on one panel.
9. **Topology label collides with its link.** `findLabelSpot` centres the label box on the Bezier
   point, so `usb0 · 480 Mb/s` / `10.2 Mbps` sit on top of the line (measured: 9-12 of 60 curve
   samples fall inside the label box; only a 3.5px halo hides it). "speed not reported" is the
   same case.
10. **Right-edge fragility.** `env(safe-area-inset-*)` is used in a dozen places inconsistently: page
    content pads both sides with left+right insets even though the sidebar already covers the left;
    the detail drawer, toast stack, sticky banners and sidebar ignore the right inset entirely; the
    page-content cap and `overflow-x:hidden` on `#pages` silently crop anything that is wider than its
    box (long unbroken strings in header/summary/arrange note). I could not reproduce a crop with
    zero insets in the fixture (no element exceeds the viewport at any of the three sizes), so this
    is fixed by routing every inset through tokens, adding `min-width:0`/wrapping and checking with
    injected inset values.
