# HOOKS — round 2

One integration point per module built tonight, for the workers who own
`app/core/service.py`, `app/core/remote.py`, `app/web/**` and `scripts/vdisplay`.
Nothing in this round touched those files. Each hook below is deliberately small and
can be applied independently; the modules are already tested.

`AppService` has two useful seams: `state()` composes sections through
`self._section(name, callable, fallback)` (so a failing hook degrades to the fallback and
is reported in `section_errors`), and `execute()` dispatches through `self._handlers`.
Adding a command automatically makes it reachable from the web panel's generic command
endpoint and pushes a state broadcast; no route is needed for the command itself.

---

## 1. `power_presets` — status now, clamping later

**State row (one line, inside the `snapshot` dict in `state()`):**

```python
"power": self._section("power", lambda: power_presets.choose_preset(
    power_presets.read_power_state()).to_dict(), {}),
```

with `from app.core import power_presets` at the top. This gives QML/web a status row
("battery 18% → Battery low: <= 10 Mbps, <= 30 fps") without changing any stream
behaviour.

**Enforcement (one line, in `_stream_start`):**

```python
self._power_cap = power_presets.cap_settings(
    power_presets.choose_preset(power_presets.read_power_state()))
```

Then pass `self._power_cap["bitrate_mbps"]` / `["fps"]` wherever the stream request is
built. That place is `Controller.start_stream()` / the Sunshine settings writer, not
this module; do not clamp inside `power_presets` at call time, because the UI needs to
show the uncapped user choice next to the cap.

Suggested commands (optional, for a Settings toggle "follow power state"):
`"power.preset"` returning `choose_preset(...).to_dict()` and `describe(...)`.
No background thread is needed; power state changes slowly and `state()` is polled.

---

## 2. `session_history` — one callback next to the existing event hook

In `_start_events()`, immediately after `events.add_callback(self._on_session_launch)`:

```python
events.add_callback(self._history_event)
```

and the method (the only new code in `service.py`):

```python
def _history_event(self, event):
    record = self._history_tracker.feed(event)
    if record is not None:
        self._history.append(record)
        self._live_cache = (0.0, None)
```

Initialise both in `__init__`:

```python
from app.core.session_history import SessionHistory, SessionTracker
self._history = SessionHistory()
self._history_tracker = SessionTracker()
```

**State (one line in `state()`):**

```python
"history": self._section("history", lambda: self._history.summary(), {}),
```

For a full list, add a command `"history.list"` returning `self._history.load(limit=50)`.
The store is thread-safe; appending from the event reader thread is its intended use.

---

## 3. `config_bundle` — two commands, no state changes

Register in `self._handlers`:

```python
"config.export": self._config_export,
"config.import": self._config_import,
```

Handlers (paths come from the payload; never accept a path outside the user's choice —
this is a local desktop app, the file dialog is the trust boundary):

```python
def _config_export(self, payload):
    from app.core.config_bundle import export_bundle
    return export_bundle(str(payload["path"]), app_version=VERSION)["sections"].keys()

def _config_import(self, payload):
    from app.core.config_bundle import import_bundle, preview_bundle
    if payload.get("preview"):
        return preview_bundle(str(payload["path"]))
    return import_bundle(str(payload["path"]), dry_run=bool(payload.get("dry_run")))
```

A UI button belongs on the Settings page (QML `SettingsPage.qml` and
`app/web/js/pages/settings.js`), calling `controller.execute("config.export", {...})`.
Import changes files on disk; the UI should say "restart Sunbeam to apply" rather than
pretending the running process reloaded. Do not auto-restart.

---

## 4. `qr` — a Controller property, not a service command

The pairing code lives in `RemoteRuntime` (`main.py:1394`, `remoteCode` property), not in
`AppService.pairing_state()`. Put the QR where the code already is, in `app/main.py`:

```python
from urllib.parse import urlparse
from app.core.qr import pairing_qr

remoteQr = Property(str, lambda self: (
    pairing_qr(urlparse(self._remote.url).hostname or "",
               urlparse(self._remote.url).port or 8787,
               self._remote.pairing_code).svg()
    if self._remote.running and self._remote.pairing_code else ""),
    notify=themeChanged)
```

Cache it by `(url, code)` if profiling shows the property is read often; QR generation is
a few milliseconds for a short URL. `PairingPage.qml` renders the string directly (QML
`Image` needs a data URL, so wrap as `"data:image/svg+xml;utf8," + remoteQr` or draw the
matrix with a `Repeater`; the web panel can inject the SVG into the existing code card).

For the web panel the same two values are already on the pairing page; generate the SVG
in `pairing_state()` only if the code is passed in — do not duplicate code generation in
`service.py`. **Do not** put the QR in a URL or log it; it contains the short-lived
pairing code. The numeric code stays visible: stock Moonlight cannot pair from a QR, and
the QR is for Sunbeam's own pairing screen / a future companion app.

---

## 5. `autostart_usb` — start the watcher only when the user asked for it

In `__init__`, after `self._events = self._start_events()`:

```python
self._usb_watch = None
if self._settings.get("autostart_usb"):
    self._start_usb_watch()
```

```python
def _start_usb_watch(self):
    from app.core.autostart_usb import LinkWatcher
    self._usb_watch = LinkWatcher(
        lambda event: self.execute("stream.start", {}, "usb"),
        ready=lambda: bool(self.sunshine_live()) and not self.stream_running())
    self._usb_watch.start()
```

Stop it in the same place the events reader is stopped (service shutdown / `close()`):
`if self._usb_watch: self._usb_watch.stop()`.

Two cautions:
- The callback runs on the watcher thread. `execute()` is safe there, but do not add
  blocking work in the lambda.
- `ready` is not optional in practice: `link.up` can precede DHCP and Sunshine
  listening. Without it the first start races the network and fails.

The command path is the same as a button press, so audit, state push and error handling
come for free. Default the setting to off; this is a behavioural automation.

---

## 6. `rnnoise_filter` — a command and a status row, no audio code

Register `"audio.rnnoise"` in `self._handlers`:

```python
def _audio_rnnoise(self, payload):
    from app.core import rnnoise_filter as rn
    settings = rn.RnnoiseSettings(
        source_node=str(payload.get("source", "")),
        channels=int(payload.get("channels", 1)),
        plugin=str(payload.get("plugin") or rn.DEFAULT_PLUGIN),
    )
    if payload.get("uninstall"):
        return {"removed": rn.uninstall()}
    if payload.get("dry_run"):
        return rn.install(settings, dry_run=True, exists=os.path.exists)
    return rn.install(settings, exists=os.path.exists)
```

State (one line): `"audio": self._section("audio", self._audio_section, {})` where
`_audio_section` returns `{"path": default_config_path(), "installed": os.path.exists(...),
"issues": diagnose(settings, exists=os.path.exists)}`.

This writes a PipeWire drop-in; it does not restart PipeWire. The UI must say "restart
PipeWire or log in again", not claim the filter is live. Sunshine itself is untouched.

---

## 7. `i18n` — install the locale at startup, then replace strings gradually

In `main()` (desktop entry) and `app/remote_main.py`, one line each:

```python
from app.core.i18n import set_locale
set_locale(os.environ.get("SUNBEAM_LOCALE", "en"),
           catalog_dir=os.path.join(os.path.dirname(__file__), "locale"))
```

For QML, expose one slot on `Controller`:

```python
@Slot(str, result=str)
def tr(self, key):
    from app.core.i18n import t
    return t(key)
```

QML then uses `controller.tr("action.start")` in place of a literal. This is a bridge,
not a rewrite: migrate strings page by page. Run with `SUNBEAM_LOCALE=qps` to see which
literals never went through the catalog (they stay unbracketed).

Number/unit formatting is not solved by `t()`; keep units as symbols (`Mbps`, `fps`)
until a locale actually needs different separators.

---

## Ordering

Nothing here blocks anything else. Suggested order for the coordinator:

1. `session_history` (one callback, no behaviour change, feeds diagnostics).
2. `power_presets` state row (read-only).
3. `qr` field in `pairing_state()` (read-only, visible win).
4. `config_bundle` commands (file I/O, needs a UI button).
5. `rnnoise_filter` command (writes a config file, needs a UI card).
6. `autostart_usb` (behavioural; keep default off).
7. `i18n` (large surface, no urgency).

Do not wire `autostart_usb` and `power_presets` enforcement in the same change: if a
stream starts on plug-in at a capped bitrate, a failure is ambiguous between the trigger
and the cap.
