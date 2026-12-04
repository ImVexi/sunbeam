# Contributing to Sunbeam

Sunbeam is a Python 3 + PySide6 application for using an iPad as a display on KDE
Plasma 6 Wayland. The default branch is `host-app`; branch from it and open pull
requests against it.

## Development setup

You need Python 3.10–3.13, Git, and the system libraries Qt needs. On Debian/Ubuntu:

```bash
sudo apt install libegl1 libgl1 libxkbcommon-x11-0 libdbus-1-3 libfontconfig1
```

Clone and create an environment:

```bash
git clone https://github.com/ImVexi/sunbeam
cd sunbeam
git checkout host-app
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[test]"
```

`pip install -e ".[test]"` installs PySide6, aiohttp, pytest, pytest-asyncio, and
pytest-timeout. The `sunbeam` console script points at `app.main:main`.

You do not need Sunshine, NetworkManager, or a compositor to run the test suite.
Tests that need PySide6 run with the offscreen platform; tests that call system tools
inject the output.

## Tests

Run the full suite the way CI does:

```bash
QT_QPA_PLATFORM=offscreen python -m pytest tests/ -q -p no:cacheprovider --timeout=60 -o addopts=''
```

`pytest.ini` adds `-v --tb=short`; `-o addopts=''` removes it for a compact run. A
single file or test:

```bash
QT_QPA_PLATFORM=offscreen python -m pytest tests/test_remote_security.py -q
QT_QPA_PLATFORM=offscreen python -m pytest tests/test_vdisplay.py -k panel -q
```

The web client has a separate jsdom test. It resolves jsdom from
`/tmp/domtest/node_modules`, so install it there once:

```bash
mkdir -p /tmp/domtest
npm install --prefix /tmp/domtest jsdom
node tests/web/client.test.mjs
```

It prints `ok`/`FAIL` per check and exits non-zero on failure.

Tests live in `tests/`; fixtures from real command output are in `tests/fixtures/`.
Add a fixture when you fix a parser: a synthetic string proves the code matches your
assumption, real output proves it matches the machine.

## What to test

- Parsers: feed real output and check the fields the UI depends on.
- Display and network changes: assert the planned argv or sysfs writes, not the
  machine's current state.
- HTTP: use `aiohttp.test_utils`; the security middleware (Host, Origin, body limit,
  auth) has its own tests.
- Shell helpers: `scripts/vdisplay` is covered through `tests/test_vdisplay.py` with a
  stub runner. Keep the script's output stable; the app parses it.

## Style

- Python 3.10+ syntax, type hints on public functions, dataclasses for data.
- Module and function docstrings that say why the code exists, not what the syntax
  does. Comments explain a non-obvious decision or a past failure.
- No formatter is enforced. Match the file you are editing: four spaces, double
  quotes, lines kept readable.
- Imports: standard library, third-party, then `app`.
- QML: keep controls at least 44 px tall; the accessibility tests check this.
- Do not add a dependency without a reason recorded in the pull request. The runtime
  dependencies are PySide6 and aiohttp only.

## Commit messages

```
<type>: <subject>

<body>
```

Types: `feat`, `fix`, `test`, `docs`, `refactor`, `perf`, `chore`. Imperative mood,
lowercase subject, no trailing period, about 50 characters. The body explains what
changed and why; wrap at 72 characters.

Examples:

```
fix: keep ufw port ranges when parsing status

The parser matched a single port and dropped 47998:48000/udp, so the
firewall card reported a closed port that was open.
```

```
docs: document the panel restore order
```

## Pull requests

1. Branch from `host-app`:

```bash
git checkout host-app
git pull
git checkout -b fix/short-description
```

2. Keep the change to one concern. Separate a refactor from a behaviour change.
3. Run the Python suite and, if you touched `app/web/`, the jsdom test.
4. Open the pull request against `host-app` with:
   - what the change does;
   - how it was tested (command output or the test name);
   - anything not verified on real hardware.
5. Do not force-push a branch someone else is reviewing, and do not rewrite
   `host-app`.

CI runs on `host-app` for pushes and pull requests, on Python 3.10, 3.11, 3.12, and
3.13. It installs `.[test]` and runs the same pytest command.

## Design notes

Architectural decisions and their rationale are in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/DESIGN.md](docs/DESIGN.md).
Read them before changing display or network behaviour. If a change contradicts a
documented rule, say so in the pull request instead of silently working around it.

Hardware claims belong in [docs/SUPPORTED-HARDWARE.md](docs/SUPPORTED-HARDWARE.md)
and must distinguish "run on this machine" from "covered by a fixture".

## Questions

Open an issue for a bug or a proposed feature. Include the output of:

```bash
~/.local/bin/sunbeam --self-check
~/.local/bin/vdisplay status
```

and the relevant part of `~/.config/sunshine/vdisplay.log`, with addresses, MACs, and
SSIDs removed.
