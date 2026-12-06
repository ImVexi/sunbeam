# RNNoise microphone suppression (PipeWire)

Status: **config generator only** — `app/core/rnnoise_filter.py`. No binary, model or
service is shipped by Sunbeam. The reasoning and the "build this" verdict are in
`docs/research/P5B-ai-npu.md` §2.9.

## What it does

RNNoise is a hybrid DSP/ML full-band speech enhancer that runs on 48 kHz PCM on the CPU
(`P5B` §2.9; upstream <https://github.com/xiph/rnnoise>). In PipeWire it is loaded as a
LADSPA plugin inside `libpipewire-module-filter-chain`:

```
real microphone ──► filter-chain capture ──► RNNoise ──► new Audio/Source "sunbeam-mic"
```

The new source is **passive**: it is not made the default microphone, and it disappears
when the config is removed. That makes the feature optional and reversible, which is the
shape `P5B` asks for.

This does **not** implement microphone pass-through to the tablet. That needs a protocol
extension and a client that sends audio (`SunshineStream/Sunshine#4078`, closed
unmerged). What this does is clean the host-side microphone — for calls, recordings, and
the eventual mic path — without touching Sunshine's audio code.

## Host prerequisites

1. PipeWire with user config support (`~/.config/pipewire/pipewire.conf.d/`).
2. A package that provides `librnnoise_ladspa.so` (commonly
   `noise-suppression-for-voice`; the LADSPA plugin is sometimes split out). Find it:

   ```bash
   find /usr/lib /usr/lib64 -name 'librnnoise_ladspa.so' 2>/dev/null
   ```

3. The name of the microphone node to filter:

   ```bash
   pw-cli ls Node | grep -A2 -i 'alsa_input\|source'
   # or: pactl list short sources
   ```

## Generate and install

```python
from app.core.rnnoise_filter import RnnoiseSettings, diagnose, install, default_config_path

settings = RnnoiseSettings(
    source_node="alsa_input.pci-0000_00_1f.3.analog-stereo",
    output_name="sunbeam-mic",
    plugin="/usr/lib/ladspa/librnnoise_ladspa.so",
    channels=1,
)
print(diagnose(settings))          # [] when the plugin and source are usable
install(settings)                  # writes ~/.config/pipewire/pipewire.conf.d/99-sunbeam-rnnoise.conf
print(default_config_path())
```

Then reload PipeWire and pick the source:

```bash
systemctl --user restart pipewire pipewire-pulse wireplumber
pactl list short sources | grep sunbeam-mic
```

Set `sunbeam-mic` as the input in the app that records or transmits. To undo, delete the
drop-in (`uninstall()`) and restart PipeWire; the original microphone is untouched.

## Tuning

| Field | Default | Meaning |
|---|---|---|
| `vad_threshold` | 50 % | Voice-activity threshold. Lower keeps more quiet speech; higher cuts more noise. |
| `grace_ms` | 200 | How long a voice stays "active" after it stops. |
| `retroactive_ms` | 0 | Re-open the gate for audio just before detection. |
| `channels` | 1 | Use 2 only if the source is genuinely stereo; the plugin label follows. |
| `sample_rate` | 48000 | RNNoise is 48 kHz-native. 44.1 kHz is accepted by the graph but resampled by PipeWire. |

The generator validates ranges, names and the plugin path. It refuses `source_node ==
output_name` because that is a feedback loop, not a filter. It also refuses unsafe node
names rather than quoting arbitrary config syntax.

## Costs and limits

- One extra 48 kHz stream and a small CPU load (single-digit percent of one core,
  vendor-independent). `P5B` measured nothing here; that is the order of magnitude the
  project documents.
- Latency is roughly one RNNoise frame (~10 ms) plus PipeWire buffers. Do not put this
  in the video path; it is only audio.
- It cleans the host microphone. It does not make the tablet's microphone reach the
  host, and it does not change what Moonlight sends.
- No network access, no model download, no telemetry.

## Verification

Unit tests cover the generated text (module, labels, node names, balanced blocks),
validation and feedback refusal, dry-run, install/uninstall and the missing-plugin
diagnosis:

```bash
QT_QPA_PLATFORM=offscreen python -m pytest -q tests/test_rnnoise_filter.py
```

Not verified in this environment: loading the graph in a live PipeWire session. There is
no audio hardware or RNNoise plugin here, so `diagnose()` is expected to report the
plugin as missing until the package is installed.
