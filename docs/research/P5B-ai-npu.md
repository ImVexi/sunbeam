# P5B — On-device AI/NPU: what is real on Lunar Lake, and what Sunbeam should not build

Research date: 2026-12-06. Target host: Intel Core Ultra 200V (Lunar Lake), Arc 140V iGPU,
NPU exposed as `/dev/accel0` with the `intel_vpu` kernel driver.

Rule applied throughout: **anything that requires a cloud service is rejected**, no exceptions.
A feature only survives if it runs on the host the user already owns, adds no round trip, and
does not steal encode throughput from the iGPU.

## 1. Platform reality check

### 1.1 Kernel driver

* The kernel module is `intel_vpu`, in `drivers/accel/ivpu` in the mainline tree —
  cited directly by Intel's driver README ("The kernel module driver `intel_vpu` can be found in
  drivers/accel tree in the kernel sources", linking `v6.8.1`).
  Source: <https://github.com/intel/linux-npu-driver/blob/main/docs/overview.md>
* `/dev/accel0` is the expected device node; the same doc gives the check
  (`lsmod | grep intel_vpu`, then look for the accel device).
* Lunar Lake and Arrow Lake support was added in **userspace driver v1.5.0**
  ("Support for Arrow Lake and Lunar Lake CPUs (from v1.5.0)"), Panther Lake in v1.28.0.
  Source: same `docs/overview.md`.
* Userspace library renamed `libze_intel_vpu.so` → `libze_intel_npu.so` in **v1.16.0**; Ubuntu
  24.04 PPA snapshot packages from **v1.32.0**. This matters for packaging: a Sunbeam build that
  hardcodes the old soname will break on current drivers.

**Verdict on the platform: real and upstream, but version-sensitive.** The stack is Level Zero →
openvino / OpenVINO GenAI. It is not a stable ABI; expect to pin a driver release.

### 1.2 What the NPU is good at (and what it is not)

OpenVINO's own GenAI-on-NPU page states the constraint plainly: the LLM pipeline on NPU
"leverages the static shape approach, optimizing execution performance, while potentially
introducing certain usage limitations. By default, the LLM pipeline supports input prompts up to
1024 tokens in length. It also ensures that the generated response contains at least 128 tokens".
Source: <https://docs.openvino.ai/2025/openvino-workflow-generative/inference-with-genai/inference-with-genai-on-npu.html>

That is the whole story for LLM-on-NPU: **fixed shapes, ≤1024-token prompts, compile-on-load,
no dynamic batching, no KV-cache growth tricks.** It is fine for a 1–3B model answering short
questions. It is wrong for anything that must react inside a frame budget.

**No first-party tokens/s number was found in this pass.** Neither the OpenVINO GenAI NPU page
nor the OpenVINO performance-benchmarks page returned a Lunar Lake NPU throughput figure for a
named model (the benchmarks page's NPU hits are navigation text, not a table). Any tokens/s claim
in a design doc should be treated as unmeasured until someone runs it on the actual unit.

### 1.3 Does NPU work compete with the encoder?

No, and that is its one structural advantage. Video encode runs on the Arc 140V media engine via
VAAPI (`h264_vaapi`/`hevc_vaapi`/`av1_vaapi` in FFmpeg); the NPU is a separate block. They share
**memory bandwidth** (LPDDR5X, unified) but not execution units. So an NPU workload degrades
encode only indirectly, through bandwidth contention — measurable, usually small for tiny models
with small working sets.

The iGPU is the thing to protect: any *GPU* inference (upscaling, frame interpolation, optical
flow) directly competes with encode and with the compositor.

## 2. Idea-by-idea judgement

Legend — **Where**: host / client / both. **Latency**: added to the stream path, not model
runtime. **iGPU?**: competes with encoder/compositor. **Fork?**: needs a Sunshine-fork change,
a client change, or neither.

### 2.1 ML adaptive bitrate — **REJECTED**

| | |
|---|---|
| Value | Marginal over a good control loop |
| Where | Host |
| Added latency | 0 if it only sets encoder bitrate; but inference cadence (≥100 ms) is slower than the RTT signal it consumes |
| iGPU? | No (NPU/CPU) |
| Fork? | Host only |
| Proven? | Control-loop version is proven; ML version speculative |
| Verdict | **Rejected** — build the control loop instead |

Evidence that the control-loop answer already exists and is cheap:

* Sunshine PR [#6181](https://github.com/SunshineStream/Sunshine/pull/6181) implements MACCA
  ("Multi-state AIMD with Cubic Convergence Adaptation"), opt-in `bitrate_mode = adaptive`, and
  its own description says it "only uses the ENet round-trip time Sunshine already measures on
  the control stream. It works with any Moonlight client and adds nothing to the protocol."
  Evaluated against fixed bitrate and a baseline AIMD on a Sunshine/Moonlight testbed (SBESC 2026).
* PR [#5460](https://github.com/SunshineStream/Sunshine/pull/5460) does the encoder-side variant
  (adaptive NVENC bitrate control).

Why ML loses here: the plant is a queue (delay-based congestion control), the signal is one
scalar RTT, and the action space is one scalar bitrate. This is textbook GCC/BBR territory where
a hand-tuned controller with a provable convergence property beats a learned policy that needs
per-network training data you do not have. An ML model would also have to be *better than MACCA
on tail latency*, which is exactly the metric a 1–3B model cannot be trusted on. If anything is
worth learning, it is offline: fit MACCA's constants per link type (Wi-Fi vs wired vs 5G) from
telemetry. That is a spreadsheet, not an NPU feature.

### 2.2 Content-aware / ROI encoding — **MAYBE (host-side, encoder-level, no NPU)**

| | |
|---|---|
| Value | Real at low bitrate: spend bits on text/UI, starve the wallpaper |
| Where | Host, inside the encode path |
| Added latency | ~0 if the ROI map is computed on the previous frame |
| iGPU? | Yes — any per-frame analysis on the iGPU steals from encode |
| Fork? | Host only (Sunshine fork) |
| Proven? | The *encoder API* is proven; the *ROI heuristic* is not |
| Verdict | **Maybe** — prototype only after the virtual-display work ships |

What is actually available:

* FFmpeg's VAAPI encoder path supports ROI side data: `libavcodec/vaapi_encode.c` contains
  `VAEncMiscParameterBufferROI param_roi;`, reads `AV_FRAME_DATA_REGIONS_OF_INTEREST`, and gates
  on `base_ctx->roi_allowed` / `ctx->roi_max_regions` (master, read 2026-12-06).
* The generic front-end is the `addroi` filter, and FFmpeg documents ROI side data for encoders
  that consume it (the libaom-av1 section describes `AV_FRAME_DATA_REGIONS_OF_INTEREST`, "for
  example from the addroi filter").
  Source: <https://ffmpeg.org/ffmpeg-codecs.html>

Caveats that keep this at "maybe":

1. ROI on VAAPI is driver-dependent: FFmpeg only enables it when the driver reports
   `roi_max_regions > 0`. **Intel iHD support was not verified in this pass** — a code search for
   `VAEncROI` in `intel/media-driver` returned 0 hits, which is inconclusive (code search coverage,
   not absence) but is not a green light.
2. "Content-aware" without ML, done well, is cheap: detect text/UI regions from the damage list
   the compositor already gives you, plus a static-region mask. That runs on CPU in microseconds.
3. Doing it *with* a segmentation model on the iGPU is the version that eats encode headroom, for
   a benefit a text mask already captures.

Recommendation: if Sunbeam wants this, implement `addroi`-driven static ROI (cursor region, text
region from KWin damage) and measure VMAF/SSIM at 8–15 Mbps on a 1440p tablet. No NPU.

### 2.3 Client-side upscaling — **REJECTED (for iOS), gimmick elsewhere**

| | |
|---|---|
| Value | Could let you stream 1080p and display 1440p |
| Where | Client |
| Added latency | ≥1 frame if temporal; 2–5 ms if spatial |
| iGPU? | No (client GPU) — but it is *client* battery and thermal |
| Fork? | Yes, client fork required |
| Proven? | MetalFX exists on Apple platforms; **Moonlight iOS does not use it** |
| Verdict | **Rejected** for now |

Hard evidence: a GitHub code search for `MetalFX` in `moonlight-stream/moonlight-ios` returned
`total_count: 0` (2026-12-06). Moonlight iOS decodes with VideoToolbox and presents via Metal, but
there is no spatial/temporal upscaler in the render path. Adding one means maintaining an iOS
client fork — and Sunbeam's whole premise is *stock Moonlight compatibility*. Also note the
bandwidth math: the reason to upscale is to save bitrate, but Moonlight's bitrate is chosen by the
client, so the host cannot force a lower resolution without the user changing settings anyway.

Where it *would* pay off is a Sunbeam-owned client (e.g. a future desktop/tablet app), not the
stock iOS client. Park it.

### 2.4 Frame interpolation (RIFE-style) — **REJECTED**

| | |
|---|---|
| Value | 30→60 fps illusion |
| Where | Host (encode side) or client (present side) |
| Added latency | ≥1 frame buffering by construction, plus 5–15 ms inference |
| iGPU? | Yes, heavily — optical flow + warp on the same GPU that encodes |
| Fork? | Host only if done pre-encode; client if post-decode |
| Proven? | Real-time RIFE exists; real-time *and* latency-neutral does not |
| Verdict | **Rejected** |

Interpolation cannot be latency-neutral: to synthesise frame N+0.5 you must hold frame N+1.
At 60 fps that is +16.7 ms minimum, which is more than Sunbeam's entire network budget on a good
LAN, and it doubles GPU load next to the encoder. For a *second display* use case (desktop, text,
video), interpolation also produces exactly the artifacts users hate (text ghosting, UI wobble).
This is a gaming-TV feature, not a productivity-display feature.

### 2.5 Denoise — **GIMMICK**

| | |
|---|---|
| Value | ~zero |
| Where | Host, pre-encode |
| Added latency | 2–10 ms |
| iGPU? | Yes |
| Fork? | Host only |
| Proven? | Denoisers work; the *need* does not exist |
| Verdict | **Rejected** |

The source is a digital framebuffer, not a camera sensor. There is no photon noise to remove.
The only "noise" in a game/desktop capture is encoder noise, which is fixed by bitrate and
preset, not by a CNN. Applying a denoiser before encode would soften text — the opposite of what
a tablet second display needs.

### 2.6 Telemetry auto-diagnosis — **MAYBE (rules first; LLM unnecessary)**

| | |
|---|---|
| Value | High — "why is my stream bad?" is the #1 support cost |
| Where | Host |
| Added latency | 0 (offline analysis of a session) |
| iGPU? | No |
| Fork? | Host only |
| Proven? | Rules: yes. LLM summariser: speculative |
| Verdict | **Maybe — ship deterministic rules, add an LLM only as a phrasing layer** |

The inputs already exist and are cheap: encode fps vs capture fps, encoder queue depth, RTT and
packet loss from ENet, dropped frames, audio xruns, PipeWire negotiation result, whether the
virtual output mode matched the client request. A decision table over ~15 signals will correctly
name "Wi-Fi retransmits", "encoder saturated at 4K60 HEVC", "client requested 120 fps but panel is
60", "HDR tone-map mismatch". That is a `switch`, not a model.

A small local LLM adds value only in *turning the rule output into prose* and answering
follow-ups ("what do I change?"). That is a 1–3B model, ≤1024-token prompt, one-shot, latency
irrelevant (user is already reading a dialog). It is the one LLM use here that is architecturally
sane. Do not let it make decisions; let it explain them.

### 2.7 Natural-language local assistant — **MAYBE / GIMMICK (config help only)**

| | |
|---|---|
| Value | Low for streaming itself; moderate for setup ("make my iPad 1440p120") |
| Where | Host |
| Added latency | 0 to the stream (separate UI path) |
| iGPU? | No if NPU/CPU |
| Fork? | Host only |
| Proven? | Small-model tool-calling is proven; NPU LLM throughput unmeasured here |
| Verdict | **Maybe**, scoped to config/setup, never in the stream path |

Constraints to design around, all from the OpenVINO GenAI NPU page cited above: static shapes,
prompt ≤1024 tokens, response ≥128 tokens, model compile at load (seconds, cache it). A 1–3B
instruct model with a JSON tool schema ("set_resolution", "set_bitrate", "create_virtual_output")
fits. A chat assistant that reasons about the user's GPU does not.

Cost check: the model must be shipped or downloaded (~1–2 GB for 1–3B at 4-bit). For a desktop
app whose installer is currently tens of MB, that is a product decision, not a technical one.
**Recommendation: do not bundle. Offer as an optional component, and only after telemetry rules
exist**, because the rules are what the assistant would call anyway.

### 2.8 Palm rejection — **MAYBE (heuristic, no model)**

| | |
|---|---|
| Value | Real for pen use on a tablet |
| Where | Client (touch event filtering) or host (input post-processing) |
| Added latency | 0 |
| iGPU? | No |
| Fork? | **Client** for best results — and iOS client is stock |
| Proven? | Heuristics are proven in every note-taking app |
| Verdict | **Maybe, host-side heuristic only** |

The classic heuristic needs no ML: if a `TOUCH` contact appears within N ms and within M mm of an
active `PEN` contact, drop the touch. libinput already exposes pen vs touch device classes, and
Sunshine receives them as separate input packets. Implementing it host-side keeps stock clients
working; implementing it client-side is better (you see raw events first) but requires an iOS fork.

A learned palm-rejection model would need per-user training data and would still be worse than the
geometric rule for the common case. **No NPU.**

### 2.9 Mic noise suppression (RNNoise) — **BUILD (cheapest real win)**

| | |
|---|---|
| Value | High if/when mic pass-through exists; also cleans the host's own mic |
| Where | Host (PipeWire filter-chain) |
| Added latency | ~10 ms algorithmic (one 48 kHz frame), plus buffer |
| iGPU? | **No — CPU, tiny** |
| Fork? | No |
| Proven? | **Yes** — shipping in browsers/WebRTC and in PipeWire chains |
| Verdict | **Build** |

RNNoise is the reference case for "tiny model that actually earns its place": a hybrid DSP +
deep-learning full-band speech enhancer operating on 48 kHz PCM, per
<https://github.com/xiph/rnnoise> (README: "A Hybrid DSP/Deep Learning Approach to Real-Time
Full-Band Speech Enhancement", input "PCM files sampled at 48 kHz"). It runs in single-digit
percent of one core, needs no NPU, and integrates as a PipeWire filter-chain sink
(`libpipewire-module-filter-chain` with the `librnnoise` plugin) — which means Sunbeam can enable
it *without touching Sunshine's audio path at all*.

This is the correct shape for every audio idea in this document: host-side, CPU, ~10 ms, optional,
reversible.

## 3. Scorecard

| Idea | Value | Runs on | Added latency | Fights encoder? | Needs fork/client | Proven? | Verdict |
|---|---|---|---|---|---|---|---|
| ML adaptive bitrate | Low (MACCA already good) | Host NPU/CPU | 0 (but slow cadence) | No | Host | Control loop proven, ML not | **rejected** |
| ROI / content-aware encode | Medium at low bitrate | Host encoder | ~0 | Yes (if GPU analysis) | Host | API proven, heuristic not | **maybe** |
| Client-side upscaling | Medium | Client GPU | 2–5 ms | No | **Client fork** | MetalFX exists; absent in moonlight-ios | **rejected** |
| Frame interpolation | Low for desktop | Host/client GPU | ≥16.7 ms | Yes | Host or client | Real-time exists, latency-neutral doesn't | **rejected** |
| Denoise | ~0 | Host GPU | 2–10 ms | Yes | Host | Works, unneeded | **gimmick** |
| Telemetry auto-diagnosis | High | Host CPU | 0 | No | Host | Rules yes, LLM no | **maybe (rules: build)** |
| NL local assistant | Low–medium | Host NPU/CPU | 0 | No | Host | Small models yes | **maybe (config only)** |
| Palm rejection | Medium | Client/host | 0 | No | Client for best | Heuristic yes | **maybe** |
| Mic noise suppression | High | Host CPU | ~10 ms | No | Neither | Yes | **build** |

## 4. What to actually do

**Build now, no AI involved:**

1. **RNNoise in the audio path** (PipeWire filter-chain). Ten lines of config, no model shipping,
   immediate quality win, and it makes mic pass-through usable if that ever lands.
2. **Deterministic telemetry diagnosis** over signals Sunbeam already has. Rules, not a model.
   This is the highest-value "AI-adjacent" feature and it contains no AI.

**Prototype behind a flag, measure before believing:**

3. **VAAPI ROI** via `addroi` + static masks (text/cursor regions from KWin damage). Kill it if
   iHD does not report `roi_max_regions`, or if VMAF gain at 10 Mbps is under ~2 points.
4. **Host-side palm rejection** by pen/touch proximity, stock-client compatible.

**Do not build:**

5. ML adaptive bitrate — superseded by MACCA-style delay-based control
   ([PR #6181](https://github.com/SunshineStream/Sunshine/pull/6181)).
6. Client-side upscaling — needs an iOS fork; `MetalFX` is absent from moonlight-ios.
7. Frame interpolation — structurally adds a frame of latency.
8. Denoise — digital source, no noise.
9. Any cloud inference — rejected by rule, and every idea above has a local equivalent that is
   cheaper and private.

## 5. If the owner still wants an NPU demo

The honest demo is not in the stream path. It is: **"explain this session's telemetry in English,
locally."** Concretely:

* Input: the rule engine's structured findings (JSON, <200 tokens).
* Model: 1–3B instruct, 4-bit, OpenVINO GenAI on NPU, prompt ≤1024 tokens (static shape,
  per the OpenVINO NPU page).
* Output: 3–5 sentences + a suggested setting change, streamed to the UI.
* Latency budget: 1–3 s is fine; the user is reading a dialog, not watching a frame.
* Fallback: if `/dev/accel0` is missing or the driver soname does not match, use the template
  strings. The feature must never be load-bearing.

That is defensible, local, and does not touch encode. Everything else in this document that says
"AI" is either a control loop, a heuristic, or a bad idea wearing a model.
