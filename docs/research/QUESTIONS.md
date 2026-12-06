# Open questions for the owner

Each question lists the **default assumption taken** so work could continue overnight. Reverse any default and the dependent items in ROADMAP.md change. References are to ROADMAP.md sections.

| # | Question | Default assumption taken | Affects |
|---|---|---|---|
| Q-1 | May `/usr/local/bin/sunshine` be replaced by a packaged fork build? Is the local build recipe recorded anywhere (flags, patches, source tree)? | No replacement tonight. The live binary is untouched. Recipe treated as unknown; step zero is to rebuild `caed55d` with `SUNSHINE_BUILD_KWIN` and diff behaviour. | §1.2, §9 |
| Q-2 | Is a Moonlight test client available (VM on Proxmox, or a spare device)? May one be created? | None exists (P3 §10). No VM created. Phases 6A mode table, 6C multi-stream measurements and Moonlight regression runs are not done; test plans written instead. | §6a.3, §6b.4 |
| Q-3 | What is Sunbeam's license? Will it ship or link any fork code? | Unknown. Assumed Sunbeam talks to Sunshine only across process boundaries (HTTP, env, files, NDJSON), so no GPL propagation. If it ships or links fork code, license it GPL-3.0-compatibly. | §9.5 |
| Q-4 | May the security fixes (B02/B03/B04, later B01/B05) be deployed to the laptop, and when? | No. They stay on branches; deploy needs the owner present. | §3, §8 #1 |
| Q-5 | Were the 6 ms / 16 ms numbers from the Moonlight overlay or from the Sunbeam panel's latency tile? | Assumed Moonlight overlay: 16 ms ≈ one frame period (pacer/compositor), 6 ms ≈ encode. If it was the panel, it is a defect in `telemetry/collectors/latency.py`, not a stream metric. | §4.1 |
| Q-6 | Is 10-bit/HDR wanted on the iPad stream? Can we default to 8-bit SDR? | Assume 8-bit SDR is acceptable (−2.9 ms/frame encode). Not applied tonight. | §4.4 #2 |
| Q-7 | Are other clients (Android, desktop, non-iPad) in scope for native-resolution profiles and multi-client? | iPad (stock Moonlight iOS) is the primary client; profiles are keyed by cert so others work, but only the iPad is planned and tested. | §6a, §6b |
| Q-8 | Clipboard and mic need a client that sends them. Accept that they're out of scope while the iPad client is stock Moonlight? | Yes, parked. | §6c F12, §5b |
| Q-9 | May `sunbeam-guard.timer` (5 s) be replaced or slowed on the live laptop? | Not touched. Repo fix proposed as event-driven or ≥30 s. | B06 |
| Q-10 | Do we want a live screen preview in the web dashboard at all? | Not before B02–B05 and B14 are fixed, and off by default if built. | §6d.4 |
| Q-11 | Who owns pairing-related uncommitted changes deployed on the laptop (6 `app/` files differing from the repo)? | They are treated as work to be diffed and merged by the owner before any redeploy; no redeploy done. | §1.1 |
| Q-12 | Sunshine admin UI (47990) and ufw: keep LAN access (`origin_web_ui_allowed = lan`, 10.0.0.0/24 rule)? | Assume it is not needed; recommendation is `pc` only. No firewall change made. | B18, B21 |
| Q-13 | Is the fork repo location `/root/projects/sunbeam-sunshine-fork` the home, and is the hosting target a private remote or local only? | Local only, no push. Fork base `caed55d` / `v2026.1202.222431`. | §9 |
| Q-14 | P1 reports 3 sunshine core dumps in 3 days; P3 reports 3 in 7 minutes (04:15–04:22) and a one-boot journal. Are these the same events, and do older dumps exist (`coredumpctl`)? | Assumed the same three events. P1's "3 days" window is not reconciled with P3's one-boot journal. Needs `coredumpctl list sunshine` on the laptop. | §2, §4.4 #1 |
| Q-15 | May `usb0` MTU, qdisc, governor and the ASIX driver binding be changed? | No root/system tuning applied. Only listed as measured options. | §4.4 #5–#9 |
| Q-16 | Fork scope: is the goal a long-lived fork (rebase per release) or a short patch series to upstream? | Long-lived fork with an upstream-first policy for S patches. | §9.3, §9.4 |
