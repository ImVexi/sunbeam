"""The lock-state watcher must stop promptly and never leave zombie children."""

import os
import stat
import subprocess
import time

from app.core import apple


def test_stop_watch_ends_a_silent_child_and_reaps_it(tmp_path, monkeypatch):
    fake = tmp_path / "idevicenotificationproxy"
    fake.write_text("#!/bin/sh\nexec sleep 60\n")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")

    device = apple.AppleDevice()
    monkeypatch.setattr(device, "_udid", lambda: "UDID")
    device.start_watch()
    for _ in range(50):
        if getattr(device, "_watch_proc", None) is not None:
            break
        time.sleep(0.05)
    proc = device._watch_proc
    assert proc is not None
    start = time.monotonic()
    device.stop_watch()
    device._watcher.join(timeout=10)
    assert not device._watcher.is_alive()
    assert time.monotonic() - start < 8
    assert proc.poll() is not None  # reaped, not a zombie
