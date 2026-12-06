# Run log — round 2 ideas and modules

Branch: `auto/r2-ideas`, worktree `/root/projects/r2-ideas`.
Runner: `QT_QPA_PLATFORM=offscreen nice -n 10 /root/.hermes/cache/scratch/sbvenv-qml/bin/python -m pytest -q`
Baseline supplied by the coordinator: **1449 passed, 2 skipped**.

## Commands and results

| # | Command | Result |
|---|---|---|
| 1 | `pytest -q tests/test_power_presets.py` | 22 passed (first run had 3 failures from treating small test timestamps as epoch ms; tests fixed, code unchanged) |
| 2 | `pytest -q tests/test_session_history.py` | 21 passed (3 failures from the same seconds-vs-ms test data; fixed) |
| 3 | `pytest -q tests/test_i18n.py` | 21 passed |
| 4 | `pytest -q tests/test_config_bundle.py` | 37 passed (first run: fixture typo, `True` accepted as version 1, `auth` matched `author`; all three fixed) |
| 5 | `pytest -q tests/test_autostart_usb.py` | 35 passed (one debounce/re-arm bug found and fixed: a blocked event must not mark the link as up) |
| 6 | `pytest -q tests/test_rnnoise_filter.py` | 28 passed |
| 7 | `pytest -q tests/test_qr.py` | 52 passed (first run: two wrong test expectations — v6 capacity, SVG width; plus a format-bit placement off-by-one fixed in the encoder) |
| 8 | full suite, `pytest -q` | **1665 passed, 2 skipped**, 2 warnings, 42.65 s |
| 9 | `python -m ruff check ...` | ruff not installed in the venv; no lint result. No lint errors were reported by the editor's inline checks. |

## Commits

```
a3427db power_presets: battery/AC cap table with injectable sysfs reader
342922e session_history: fold fork events into rotated local JSONL
82f9727 i18n: catalog translator with English fallback and pseudo-locale
7709883 config_bundle: versioned export/import with redaction and preview
372157d autostart_usb: ip-monitor parser and debounced USB link trigger
38d5cc4 rnnoise_filter: PipeWire filter-chain generator and docs
4f826f8 qr: dependency-free QR encoder and pairing deep link
```

Docs committed separately after the modules: `docs/research/IDEAS-ROUND2.md`,
`docs/HOOKS-ROUND2.md`.

## What was not run

- No real tablet, no camera/QR decoder, no PipeWire/RNNoise plugin, no battery sysfs
  beyond the host's own tree. Those limits are stated in `IDEAS-ROUND2.md` and
  `docs/RNNOISE.md`.
- No network access, no remote hosts, no subagents, no pushes/rebases.
