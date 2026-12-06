# Decisions made tonight (2026-12-06)

Each decision lists the reason. Reverse any of them by telling the agent; nothing here is irreversible.

| # | Decision | Reason |
|---|---|---|
| D-1 | **Branch naming.** Work goes on `auto/<area>` branches (`auto/overnight-2026-12-06`, `auto/feat-sec`, `auto/feat-web`, `auto/feat-qml`). Nothing is committed to `host-app`. | The repo has no `main`. `host-app` is the default branch and is treated as protected. |
| D-2 | **No push, no PRs.** All work stays local. | STATUS.md safety rules; no remote action was authorised. |
| D-3 | **No laptop deploy of security-sensitive changes** (B01–B05, trusted_link, cert adoption, config validation, firewall, sudoers) without the owner present. | These change who may control the machine. A wrong deploy could lock the owner out or break pairing on a live system. Also, the deployed `app/` differs from the repo in 6 files, so a plain redeploy would regress uncommitted pairing work. |
| D-4 | **Laptop probing was read-only.** No restart of sunshine/sunbeam, no ufw, no display-priv, no sudo password, no POST to panel or Sunshine. | STATUS.md safety rules. The live stream path must stay untouched. |
| D-5 | **No Moonlight client VM was created.** Phases needing a client (6A mode-matching table, 6C multi-stream measurements, Moonlight regression runs, `Frame processing latency` samples) are not done. Test plans are in ROADMAP §6a.3 and §6b.4. | No VM is documented (P3 §10); creating VMs on Proxmox was out of scope. Therefore **no end-to-end test of any Sunshine-facing change was possible tonight**. |
| D-6 | **Fork base is `caed55d` / tag `v2026.1202.222431`**, not the CachyOS string `2026.1127.15710`. | `2026.1127.15710` is a distro build stamp with no upstream tag (P6 §0). All source references in P6 are valid for `caed55d` only. |
| D-7 | **Sunshine changes are additive modules with config flags, default-off where behaviour changes.** Fork scaffold at `/root/projects/sunbeam-sunshine-fork` with S-size patches only (prep/undo timeout, strict `output_name`, local NDJSON events). | Keeps merge risk low and stock Moonlight behaviour identical. Multi-session and per-client state schema (High merge risk) are deferred. |
| D-8 | **Stock Moonlight compatibility and offline operation are hard constraints.** Features needing a client change (clipboard, mic, upscaling, pen pressure) are parked. No cloud inference. | Owner constraints; the iOS client has no fork ecosystem (P5 §8). |
| D-9 | **Multi-client: stage C (one app, N viewers) before A (full multi-session); B (N processes) not used as the design.** | P6: B duplicates input and fights over audio and display state. C is the smallest change giving a second stock-client viewer. |
| D-10 | **Native resolution via a launch hook plus a per-device profile keyed by client cert fingerprint**, not a client-sent field. | Stock clients send no native resolution or scale (P5 §7.2, P6 §2). |
| D-11 | **Dashboard: SVG for ≤10 nodes, Canvas only for particles.** Marked unmeasured; confirm on the iPad before building D3. | Native hit-testing, crisp scaling, CSS theming at the expected node count. No performance measurement was possible. |
| D-12 | **Do not rank webhooks/events on demand.** They are justified by Sunbeam's own need (removing scraping/polling workarounds). | P5 found no demand evidence. |
| D-13 | **AI/NPU: build rules, not models.** Rejected: ML adaptive bitrate, upscaling, frame interpolation, denoise. Maybe: ROI, palm rejection, local LLM phrasing layer. | P5B. MACCA PR #6181 already covers adaptive bitrate; interpolation adds ≥1 frame. |
| D-14 | **Evidence labels are kept separate** (OBSERVED / CODE / WEB / INFERRED). Items nobody verified are labelled UNVERIFIED. No numbers or links were added beyond what the P-reports contain. | Owner request: no invented links, numbers or counts. |
| D-15 | **README "not a Sunshine fork" is recorded as inaccurate in practice**, with the refinement that upstream source already has `kwingrab` (PR #5009, merged 2026-05-05). Whether the local binary has any other patches is unverified. | P1 §7 plus P5/P6 cross-check. |
| D-16 | **Security gate comes before exposure-widening work** (preview, new APIs, wider bind). | B02 + B03 + B04 chain into code execution as the user from the LAN on this laptop (OBSERVED facts + CODE). |
| D-17 | **Only three files were written for this synthesis**: ROADMAP.md, QUESTIONS.md, DECISIONS.md. Nothing committed. No subagents. | Task brief. |
| D-18 | **Reddit evidence was unavailable** (blocked from this host); demand counts are GitHub and KDE Bugzilla only, a lower bound for consumer demand. | P5 §1. |
