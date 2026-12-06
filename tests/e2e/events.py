#!/usr/bin/env python3
"""Collect the fork's NDJSON event stream into a file on the host.

    events.py <seconds> <output-path>

Connects to Sunshine's sunbeam_events_socket, copies every line into the output
file (line buffered, so a poller can tail it) and exits after <seconds>. A missing
socket is reported on stderr and is not fatal: the harness decides what that
means.
"""
from __future__ import annotations

import os
import socket
import sys
import time


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: events.py <seconds> <output-path>", file=sys.stderr)
        return 2
    seconds = float(sys.argv[1])
    out_path = sys.argv[2]
    path = os.environ.get("SUNBEAM_EVENTS_SOCKET", "/run/user/1000/sunshine-events.sock")
    deadline = time.time() + seconds
    # Create the file before connecting: a caller polling it must see "empty",
    # never "missing", when the socket is briefly unavailable.
    with open(out_path, "a", encoding="utf-8", buffering=1) as out:
        try:
            sock = socket.socket(socket.AF_UNIX)
            sock.connect(path)
        except OSError as exc:
            print(f"events: cannot connect to {path}: {exc}", file=sys.stderr)
            return 3
        sock.settimeout(1.0)
        while time.time() < deadline:
            try:
                chunk = sock.recv(65536)
            except socket.timeout:
                continue
            except OSError as exc:
                print(f"events: {exc}", file=sys.stderr)
                break
            if not chunk:
                break
            out.write(chunk.decode("utf-8", "replace"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
