"""B12: only one process runs the service loops."""
import os
import subprocess
import sys
from pathlib import Path

from app.core import instance_lock

ROOT = Path(__file__).resolve().parent.parent


def test_acquire_is_idempotent_in_process():
    assert instance_lock.acquire() is True
    assert instance_lock.acquire() is True


def test_second_process_is_refused_then_succeeds_after_release(tmp_path):
    assert instance_lock.acquire() is True
    code = "from app.core import instance_lock as l; print(l.acquire())"
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True,
                         text=True, cwd=ROOT).stdout.strip()
    assert out == "False"
    instance_lock.release()
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True,
                         text=True, cwd=ROOT).stdout.strip()
    assert out == "True"


def test_lock_holds_pid():
    instance_lock.acquire()
    assert Path(instance_lock.lock_path()).read_text() == str(os.getpid())


def test_non_owner_service_starts_no_loops(monkeypatch):
    from app.core.service import AppService
    started = []
    monkeypatch.setattr(instance_lock, "acquire", lambda: False)
    for name in ("_install_pairing_watch", "_install_touch_watch", "_install_vdisplay_watch"):
        monkeypatch.setattr(AppService, name, lambda self, n=name: started.append(n))

    class C:
        def __getattr__(self, n):
            return lambda *a, **k: None

    svc = AppService(C(), theme=None, sunshine=None, audit_path="/dev/null")
    assert svc.owns_loops is False
    assert started == []


def test_owner_service_starts_loops(monkeypatch):
    from app.core.service import AppService
    started = []
    monkeypatch.setattr(instance_lock, "acquire", lambda: True)
    for name in ("_install_pairing_watch", "_install_touch_watch", "_install_vdisplay_watch"):
        monkeypatch.setattr(AppService, name, lambda self, n=name: started.append(n))
    monkeypatch.setattr(AppService, "_restore_leftover_profile", lambda self: None)

    class C:
        def __getattr__(self, n):
            return lambda *a, **k: None

    AppService(C(), theme=None, sunshine=None, audit_path="/dev/null")
    assert "_install_pairing_watch" in started and "_install_touch_watch" in started
