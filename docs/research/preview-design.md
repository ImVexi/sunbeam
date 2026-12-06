# Screen previews: design and limits

The dashboard can show a small, slow thumbnail of the host's virtual output. It is
**opt-in, private, and off by default**.

## Contract

| Property | Value |
|---|---|
| Default | `previews_enabled: false` in `~/.config/sunbeam/remote.json` |
| Who may view | An authenticated paired session whose TCP peer is loopback **or** a link `AppService.trusted_link()` owns (USB, direct cable, Sunbeam's own hotspot). A paired client on ordinary Wi-Fi is refused with 403. |
| Rate | At most one capture per output per second (`PreviewBroker.MIN_INTERVAL_SECONDS`) |
| Size | JPEG, scaled to 320 px wide, quality 70 (`app/core/preview.py:make_thumbnail`) |
| Bandwidth | One 320 px JPEG per second per watching dashboard, ~10–30 KB in practice |
| Lifetime | No background capture task. A frame exists only because a dashboard requested one; the viewer entry expires after 3 s without requests. |
| Indicator | `state.preview.watching` in the pushed snapshot drives the "Preview on" badge. It is server truth, not a local guess. |
| Caching | `Cache-Control: no-store`; the client also cache-busts each request. |

Route: `GET /api/preview?output=<name>` → `image/jpeg`, or 401 (not paired),
403 (off, or not on our link), 400 (bad output name), 503 (capture failed, with a
human-readable reason).

The snapshot gains:

```json
"preview": {"enabled": true, "watching": 1, "max_fps": 1, "max_width": 320, "output": "eDP-1"}
```

`output` is `display.target`, else the first current entry of `display.targets` /
`display.outputs`, so the browser never invents an output name.

## Capture backend

`app/core/preview.py` defines a `Capture` protocol (`grab(output) -> PNG bytes`).
`SpectacleCapture` runs:

```sh
spectacle -b -n -f -o <temporary file>
```

`-b` background, `-n` no notification, `-f` full screen, `-o` file. That is
prompt-free, which is what an unattended preview needs.

### Why not KWin `ScreenShot2`

KWin's `org.kde.KWin.ScreenShot2.CaptureScreen` is the only API that names an
output, and using it requires the desktop entry to declare
`X-KDE-DBUS-Restricted-Interfaces=org.kde.KWin.ScreenShot2` (KDE 5.27+ refuses the
call otherwise). Its return value is a **file descriptor for a PipeWire stream**,
not an image, so a consumer has to decode PipeWire frames before it has a PNG.
That needs a PipeWire client library and a running `pipewire` session; it cannot be
reached with `gdbus` alone. It is therefore documented as the path for a future
per-output backend, not implemented here.

Consequence today: on a host with more than one physical output, the preview shows
the whole desktop, not one named head. The route validates and records the name
but spectacle has no output selector. This is stated in the code and here rather
than hidden.

## What was and was not tested

* **Tested:** broker rate limiting, viewer expiry, capture failure messages, the
  spectacle argv, output-name validation, JPEG width via Qt, the HTTP route's 401 /
  403 / 503 paths, the config round-trip, and the dashboard behaviour in a real
  Chromium (`tests/browser/test_panel.py`) with a fake capture backend.
* **Not tested live:** no real KDE/Wayland session is attached to this machine, so
  `spectacle` was not executed against a compositor, and `X-KDE-DBUS-Restricted-Interfaces`
  was not exercised. Treat the capture backend as unproven on hardware until run
  once on the laptop.
* **CPU cost: not measured.** There is no KDE session here, so a capture cost
  figure would be invented. Estimate only after measuring on the laptop: one
  spectacle spawn plus one Qt downscale per second per watching dashboard, on the
  order of tens of milliseconds of CPU, but that is a hypothesis, not a measurement.

## Enabling it

```json
{
  "enabled": true,
  "host": "auto",
  "port": 8787,
  "previews_enabled": true
}
```

Restart the service (the setting is read at startup). Then, on the dashboard, tick
**Screen preview**. The card appears with a "Preview on" badge and the image; untick
it, leave the page, or close the tab and the requests — and the captures — stop.
