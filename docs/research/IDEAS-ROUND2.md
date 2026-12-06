# IDEAS — round 2

Second demand/UX pass for Sunbeam, and the shortlist that was actually built tonight.
Evidence is limited to what the research files already contain: `P5-demand-research.md`,
`P5B-ai-npu.md`, `P6B-ui-audit.md`, `P3-latency-usb.md`, `P1-current-state.md`,
`ROADMAP.md` §6c/§7/§8. No new links were fetched, and no count is invented. Where an
idea has no upstream issue behind it, that is stated instead of dressed up as demand.
"Effort" is engineering effort for a contained change (S ≤ 1 day, M ≤ 3 days,
L > 3 days), not user effort.

Scoring: rank = demand strength × fit for an iPad-as-second-display host on KDE
Wayland with stock Moonlight. Ties break toward "works without touching Sunshine".

## Ranked list

| Rank | Idea | Value | Demand evidence | Effort | Side | Testability |
|---|---|---|---|---|---|---|
| 1 | **Own the KWin virtual output per session** | Core product; everything else (resolution, rotation, per-device mode) falls out of it | [Sunshine #2955](https://github.com/SunshineStream/Sunshine/issues/2955) 45 reactions; [#2250](https://github.com/SunshineStream/Sunshine/issues/2250) open 2 yrs / 56 comments; KDE [454645](https://bugs.kde.org/show_bug.cgi?id=454645) literally "iPad as second screen" | L | Sunbeam + fork | Fake `kscreen-doctor`/`vdisplay` argv; golden mode table (already partly done) |
| 2 | **Per-device profiles keyed by client identity** | Each tablet remembers its size, scale, position; no re-picking | [Sunshine #3865](https://github.com/SunshineStream/Sunshine/issues/3865) (second client inherits first's 120 fps); [#2042](https://github.com/SunshineStream/Sunshine/issues/2042) name/unpair clients | M | Sunbeam | Pure planner tests (exists); store round-trip |
| 3 | **Match client resolution and refresh** | Removes the #1 "why does it look wrong" step; stock clients already send it | [moonlight-qt #784](https://github.com/moonlight-stream/moonlight-qt/issues/784) 71 reactions, open since 2022 | S once #1 exists | Sunbeam | Mode planner table; client-refresh parsing |
| 4 | **Correct touch/pen mapping onto the virtual output** | Table stakes; a second display you cannot tap is a monitor, not a display | [Sunshine #3696](https://github.com/SunshineStream/Sunshine/issues/3696) 35 comments + four repeat fixes; KDE [521788](https://bugs.kde.org/show_bug.cgi?id=521788) | M | Sunbeam + fork | Geometry unit tests; needs a real client for the end-to-end check |
| 5 | **Plain-rule diagnostics** ("why is my stream bad?") | Highest support-cost reducer; no AI, uses signals already present | `P5B` §2.6/§4 (rules, not a model); `P6B` §3 (values exist but are scattered); `ROADMAP` F11 | M | Sunbeam | Decision-table tests with synthetic snapshots |
| 6 | **Battery/AC-aware stream presets** | Stops a 4K60 stream from eating the laptop on a train; one less setting to understand | No upstream issue found. Product-fit only: `P5B` rejects GPU/NPU work for battery reasons; `P3` measures encode cost | S | Sunbeam | Pure function over injected sysfs tree |
| 7 | **One-tap QR pairing** | Kills the two-device PIN dance; the phone camera is already in the user's hand | No upstream issue; UI friction documented in `P6B` §1.4 (two PIN entry points, neither cross-refreshes) | M | Sunbeam | QR matrix round-trip; URL parse; golden SVG |
| 8 | **RNNoise mic suppression (PipeWire filter-chain)** | Cheapest real audio win; also cleans the host mic before mic pass-through exists | `P5B` §2.9 "BUILD (cheapest real win)"; mic demand: [#4078](https://github.com/SunshineStream/Sunshine/pull/4078) 5-year ask | S (generator + docs) | Sunbeam | Golden config text; parameter validation; no binary needed |
| 9 | **Config export/import (secrets excluded)** | Makes "move to a new laptop", support and rollback one file; no cloud account | No upstream issue. `P6B` §1.8 shows settings scattered across files and pages; `P1` §1.3 documents config drift | S/M | Sunbeam | Round-trip, schema rejection, redaction tests |
| 10 | **Session history (local JSONL, rotated)** | Answers "was it bad last night too?" and feeds diagnostics; replaces log scraping | Product fit: `P5` §4.8 found no webhook demand; `ROADMAP` F3/F5 argue for local events, F10 session list ([PR #5137](https://github.com/SunshineStream/Sunshine/pull/5137)) | S | Sunbeam | Append/rotate/parse tests; event-folding table |
| 11 | **Audio: never hijack the default sink** | The most annoying non-video bug; music suddenly comes out of the tablet | [Sunshine #4950](https://github.com/SunshineStream/Sunshine/issues/4950) 13 reactions; PR [#5935](https://github.com/SunshineStream/Sunshine/pull/5935) closed unmerged | M | fork | PipeWire target selection tests; needs live audio to confirm |
| 12 | **Auto-start session when the tablet link appears** | Plug in / join hotspot → stream starts; matches "dock and go" expectation | `P3` §2 (USB link observed as the stable path); spacedesk markets USB extend ([spacedesk.net](https://www.spacedesk.net/)); no Sunshine issue | M | Sunbeam | Pure `ip monitor` parser; debounce unit tests |
| 13 | **Portrait/rotation end to end** | iPad in portrait is a normal posture, not an edge case | [Sunshine #3203](https://github.com/SunshineStream/Sunshine/issues/3203) 48 comments, open; KDE [525308](https://bugs.kde.org/show_bug.cgi?id=525308) | M | fork + KWin | Matrix transform tests; needs device |
| 14 | **Cursor shape/visibility on Wayland** | Missing cursor makes desktop use feel broken | [Sunshine #93](https://github.com/SunshineStream/Sunshine/issues/93) 101 comments; PR [#6200](https://github.com/SunshineStream/Sunshine/pull/6200) | L | fork/KWin | Hard to unit test; visual check |
| 15 | **Session list and kick** | Multi-client visibility; one place to see who is connected | [PR #5137](https://github.com/SunshineStream/Sunshine/pull/5137); [#2042](https://github.com/SunshineStream/Sunshine/issues/2042) | S given events | Sunbeam | State-shape tests; UI test |
| 16 | **Strict capture-by-name** | Prevents "streamed the wrong monitor" instead of silently falling back | [Sunshine #221](https://github.com/SunshineStream/Sunshine/issues/221) 46 comments; [#3696](https://github.com/SunshineStream/Sunshine/issues/3696) | S | fork | Backend selection tests |
| 17 | **Adaptive bitrate (carry MACCA)** | Better tail latency on Wi-Fi without a protocol change | [PR #6181](https://github.com/SunshineStream/Sunshine/pull/6181) (RTT-only), [#5460](https://github.com/SunshineStream/Sunshine/pull/5460) | S to carry | fork | Upstream's own tests; A/B needs two links |
| 18 | **Per-device hotkeys** | Tablet-specific shortcuts (toggle panel, disconnect) without a global grab | [moonlight-qt #1126](https://github.com/moonlight-stream/moonlight-qt/issues/1126) 29 reactions | M | Sunbeam (+client for true capture) | Binding parser; conflict detection |
| 19 | **Touch targets and accessibility pass** | 36 px buttons and 34 px fields are unusable on a tablet; the app's own profile says 44 | `P6B` §5.3 (measured); `ROADMAP` §7 quick wins | S | Sunbeam (QML/web) | QML accessibility test exists; CSS metric test |
| 20 | **Localization hooks (English default)** | Every string is currently hard-coded; retrofitting later is expensive | No demand count. `P6B` §5.2 shows terminology drift ("iPad" vs client, "PIN" vs pairing code) that a catalog would expose | S | Sunbeam | Catalog fallback/format tests; pseudo-locale |
| 21 | **Installer/uninstaller polish** | First-run failure is the worst failure; uninstall must not leave root files | `P1` §1.3 (config drift); `ROADMAP` §9.6 (packaging, side-by-side unit); `P1` notes unpackaged `/usr/local/bin/sunshine` | M | Sunbeam | Shell tests with a temp prefix; dry-run |
| 22 | **HDR policy per device (force SDR)** | Avoids the "very dark" class and 8-bit saves encode time | [Sunshine #3298](https://github.com/SunshineStream/Sunshine/issues/3298) 42 comments; KDE [522928](https://bugs.kde.org/show_bug.cgi?id=522928) (virtual outputs cannot advertise HDR) | S/M | Sunbeam | Config generator tests |
| 23 | **Input-only / companion mode** | Use the tablet as a controller while the TV shows the game | [moonlight-qt #1146](https://github.com/moonlight-stream/moonlight-qt/issues/1146) 14 reactions; Sunshine [PR #6104](https://github.com/SunshineStream/Sunshine/pull/6104) | M | fork | Protocol-level; needs client |
| 24 | **4:4:4 / text sharpness mode** | Desktop text is the main content for a second display | [PR #5570](https://github.com/SunshineStream/Sunshine/pull/5570) draft; `P5B` §2.2 ROI discussion | M | fork | VMAF/SSIM measurement needed |
| 25 | **Quiet hours / no-notification window** | Notifications on the host become toast on the tablet mid-meeting | No upstream issue found; inferred from `P6B` §1.8 notification surfaces. Weak demand | S | Sunbeam | Clock-window tests |
| 26 | **Soft-keyboard aware viewport** | The iPad keyboard covers the bottom of the streamed desktop | Sunshine [PR #5513](https://github.com/SunshineStream/Sunshine/pull/5513) ("where is the user typing") | M | both | Geometry tests; client needed |
| 27 | **Pen pressure** | Real differentiator for notes/sketching | [moonlight-qt #1247](https://github.com/moonlight-stream/moonlight-qt/issues/1247) 15 reactions; Sunshine [#5693](https://github.com/SunshineStream/Sunshine/pull/5693) still fixing init | L | client fork | Blocked: stock iOS client has no pen pressure |
| 28 | **Multi-display stream to one client** | One tablet showing two host displays | [moonlight-qt #1904](https://github.com/moonlight-stream/moonlight-qt/issues/1904) 28 reactions | L | fork + client | Blocked by stock client |
| 29 | **Clipboard sync (text, opt-in)** | High demand, but stock iPad Moonlight never sends the packet | [moonlight-qt #1103](https://github.com/moonlight-stream/moonlight-qt/issues/1103) **101 reactions**; Sunshine [PR #5782](https://github.com/SunshineStream/Sunshine/pull/5782) draft | M | fork + client | Protocol tests only; **does not work for this owner** |
| 30 | **Mic pass-through** | Five-year ask; needs both ends | [PR #4078](https://github.com/SunshineStream/Sunshine/pull/4078) closed unmerged; Apollo [#1428](https://github.com/ClassicOldSong/Apollo/issues/1428) | L | fork + client | Blocked by stock client; RNNoise (#8) is the usable half |
| 31 | **Per-client permissions / guest access** | "Invite a friend" without giving them the desktop | [PR #5947](https://github.com/SunshineStream/Sunshine/pull/5947); Apollo permission system (`P5` §4.2) | M | fork | Policy table tests |
| 32 | **Outbound webhook / automation API** | Stream Deck / Home Assistant integration | **No demand evidence** (`P5` §4.8: 48 hits, none a request). Product-fit only | M | Sunbeam | Parser tests; honestly low priority |

Ideas deliberately **not** pursued, with reasons already in the research: ML adaptive
bitrate (`P5B` §2.1 — MACCA wins), client-side upscaling (`P5B` §2.3 — no MetalFX in
moonlight-ios), frame interpolation (`P5B` §2.4 — adds a frame), video denoise (`P5B`
§2.5 — digital source), cloud anything (hard rule), and "polish the log scraper"
(`ROADMAP` §7 — replace it with events/stats).

## What was built tonight

Only S/M items that fit in **new** modules (service.py, remote.py, web/**, and
`scripts/vdisplay` were off limits). All are pure Python with injected I/O, so they can
be unit-tested offscreen and wired later by the owner of those files. Hooks are in
`docs/HOOKS-ROUND2.md`.

| Module | Idea | Why this one |
|---|---|---|
| `app/core/power_presets.py` | #6 battery/AC presets | Pure decision table, zero system coupling, immediate value on a laptop |
| `app/core/session_history.py` | #10 session history | Uses the fork event schema that already exists; makes diagnostics possible offline |
| `app/core/i18n.py` | #20 localization hooks | Cheapest time to add is before more strings exist; also surfaces terminology drift |
| `app/core/config_bundle.py` | #9 config export/import | Support/rollback value; forces an explicit secret policy |
| `app/core/autostart_usb.py` | #12 link-triggered start | The parser is the risky part; the rest is a callback |
| `app/core/rnnoise_filter.py` | #8 RNNoise config generator | `P5B` calls it the cheapest real win; generator + docs, no binaries |
| `app/core/qr.py` | #7 QR pairing | Removes the PIN dance; pure encoder, no dependency, testable by round-trip |

Deliberately left alone tonight: #1 (owned by another worker), #3/#4 (need the
virtual-output work), #5 (needs real stats), #11/#13/#14 (fork or KWin).

Small extras that came out of the implementations (not separate modules):

- `config_bundle` has a `preview_bundle()` diff and a `redacted` path list, so an import
  can be inspected before it writes and secret removal is visible rather than silent.
- `qr` refuses malformed pairing payloads and keeps the numeric code as the fallback.
- `autostart_usb` takes an optional `ready` predicate, so a link-up does not fire before
  Sunshine is listening.
- `rnnoise_filter` refuses a graph whose input and output are the same node, which would
  be a feedback loop rather than a filter.
- `i18n` ships the `qps` pseudo-locale, so untranslated literals are visible in a
  screenshot.

---

# Second pass — after building

These are the ideas that only became visible while implementing the seven modules. They
are new, not renumbered from above. Rank is within this section.

| Rank | Idea | Why it appeared | Effort | Side |
|---|---|---|---|---|
| A | **Bundle preview + diff before import** | The importer can validate, but a user cannot see *what* will change. A dry-run summary ("3 device profiles, 1 theme; settings: 4 keys") is the difference between trust and a blind overwrite. | S | Sunbeam |
| B | **Redaction report in the bundle** | Secret stripping is silent. Users will assume their hotspot password was exported, or worse, assume it wasn't and share the file. The bundle should carry a `redacted: [paths]` list (names only, never values). | S | Sunbeam |
| C | **QR pairing URL must expire with the code** | A QR is a screenshot away from being a permanent credential. The payload needs the same TTL/rotation as the numeric code, and the UI must show the remaining time. | S | Sunbeam |
| D | **History retention policy, user-visible** | A JSONL of every session is behavioral data on disk. Rotation is not a privacy policy: show "last 200 sessions / 256 KB, local only" and offer "clear history" next to it. | S | Sunbeam |
| E | **Preset hysteresis + manual override memory** | Flipping AC↔battery on a flaky barrel jack would re-cap mid-stream. Require the state to hold for N seconds, and never override a user who set a bitrate manually this session. | S | Sunbeam |
| F | **Link debounce is not enough: require a Moonlight-ready host** | `link.up` on a USB NIC fires before DHCP and before Sunshine is listening. The trigger needs a readiness predicate (address assigned + port open), not just carrier. | S | Sunbeam |
| G | **RNNoise feedback-loop guard** | A filter-chain whose playback sink is also its capture source howls. Refuse to generate a config where source and sink resolve to the same node, and document the virtual-source name the client must select. | S | Sunbeam |
| H | **Pseudo-locale in CI** | The fastest way to find hard-coded strings is a `qps` locale that brackets every translated string. Requires the catalog to be the only path, which is why the hook matters more than any translation. | S | Sunbeam |
| I | **Localized number/bitrate units** | `t()` handles words; `40 Mbps` and `2360×1640` do not. Units need a formatting helper or every locale invents its own separators. | S | Sunbeam |
| J | **Session history as the diagnostics input** | Once records exist, "your last five sessions all dropped at 120 fps" is a rule over history, not over live stats. This is the cheapest path to #5 without the fork's stats API. | M | Sunbeam |

After J the returns fall off sharply. The remaining candidates are either blocked by the
stock iOS client (pen, clipboard, mic, multi-display), owned by other workers tonight
(virtual output, display mode), or require hardware this environment does not have
(cursor capture, HDR, real Wi-Fi). I ran out of *good* ideas at ten in this pass; adding
more would mean restating the first list with different nouns.

## Honest gaps

- No Reddit/consumer numbers exist in the research (`P5` §1), so "what an iPad user
  wants" is inferred from GitHub issues, the KDE bugs and the UI audit. Treat the
  consumer-side ranking as a hypothesis.
- Nothing here was tested against a real tablet tonight. The modules are unit-tested;
  the QR code has never been scanned by a camera in this environment (no camera, no
  decoder installed). Its correctness rests on spec tables plus a round-trip decoder.
- Billing/power behaviour differs per laptop. `power_presets` reads standard sysfs only;
  a laptop with two batteries or a charge threshold may report `Unknown`, which is why
  "unknown" has its own preset instead of guessing.
