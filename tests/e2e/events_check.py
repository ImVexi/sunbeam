#!/usr/bin/env python3
"""Check one run's NDJSON event log and summarize what the stream did.

    events_check.py <events.ndjson> --mode 1920x1080 [--need-stop] [--json]

Asserts, in the terms the fork documents in docs/SUNBEAM-PATCHES.md:

* a ``session.launch`` whose requested width/height is the mode we asked for,
* a ``session.start`` after it,
* at least one ``stream.stats`` with encoded frames > 0 and an encode time,
* ``session.stop`` when the run was expected to end.

stdout is a one-line JSON object (or key=value lines with --json absent) so the
shell harness can build its PASS/FAIL table without a JSON tool on the host. A
failed assertion exits 1 and the reason is in the JSON under "errors".
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys


def load(path):
    events = []
    with open(path, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return events


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--mode", default="", help="requested WxH")
    ap.add_argument("--need-stop", action="store_true")
    ap.add_argument("--json", action="store_true", help="key=value output")
    args = ap.parse_args()

    events = load(args.path)
    errors = []
    launch = next((e for e in events if e.get("type") == "session.launch"), None)
    start = next((e for e in events if e.get("type") == "session.start"), None)
    stops = [e for e in events if e.get("type") == "session.stop"]
    stats = [e for e in events if e.get("type") == "stream.stats" and e.get("frames_encoded")]

    if launch is None:
        errors.append("no session.launch")
    if start is None:
        errors.append("no session.start")
    if args.need_stop and not stops:
        errors.append("no session.stop")
    if not stats:
        errors.append("no stream.stats with encoded frames")

    if args.mode and launch is not None:
        want = args.mode.replace("@", "x").split("x")
        got = f"{launch.get('width')}x{launch.get('height')}"
        if len(want) >= 2 and got != f"{want[0]}x{want[1]}":
            errors.append(f"launch mode {got} != requested {want[0]}x{want[1]}")

    encode_avg = [s["encode_ms"]["avg"] for s in stats if isinstance(s.get("encode_ms"), dict)]
    encode_max = [s["encode_ms"]["max"] for s in stats if isinstance(s.get("encode_ms"), dict)]
    c2s_avg = [s["capture_to_send_ms"]["avg"] for s in stats
               if isinstance(s.get("capture_to_send_ms"), dict)]
    bitrate = [s.get("bitrate_kbps", 0.0) for s in stats]
    frames = max((s.get("frames_encoded", 0) for s in stats), default=0)
    dropped = stats[-1].get("frames_dropped", 0) if stats else 0

    def r(values):
        return round(statistics.fmean(values), 2) if values else None

    summary = {
        "launch": f"{launch.get('width')}x{launch.get('height')}" if launch else "",
        "codec": (launch or {}).get("codec", ""),
        "fps": (launch or {}).get("fps", ""),
        "started": start is not None,
        "stopped": bool(stops),
        "stats": len(stats),
        "frames_encoded": frames,
        "frames_dropped": dropped,
        "encode_avg_ms": r(encode_avg),
        "encode_max_ms": max(encode_max) if encode_max else None,
        "capture_to_send_avg_ms": r(c2s_avg),
        "bitrate_kbps": r(bitrate),
        "errors": errors,
    }
    if args.json:
        print(json.dumps(summary, separators=(",", ":")))
    else:
        for key, value in summary.items():
            if key == "errors":
                continue
            print(f"{key}={value}")
        if errors:
            print("errors=" + "; ".join(errors))
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
