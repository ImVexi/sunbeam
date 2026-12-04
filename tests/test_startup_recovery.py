"""Startup recovery must reach the code that actually undoes things."""

import json
from types import SimpleNamespace

from app.core.service import AppService
from app.core.touch_profile import TouchProfile


def _stub(profile):
    audits = []
    return SimpleNamespace(
        _remove_leftover_vdisplay=lambda: None,
        touch_profile=lambda: profile,
        _audit=lambda *a, **k: audits.append(a),
        audits=audits,
    ), audits


def test_real_touch_profile_is_reconciled_at_startup(tmp_path):
    (tmp_path / "touch-profile.json").write_text(json.dumps({"active": True, "saved": []}))
    calls = []
    profile = TouchProfile(data_dir=tmp_path, runner=lambda argv: (calls.append(argv) or (0, "")))
    assert profile.active
    stub, audits = _stub(profile)
    AppService._restore_leftover_profile(stub)
    assert not profile.active
    assert not any("reconcile_missing" in str(a) for a in audits)


def test_touch_profile_exposes_reconcile(tmp_path):
    assert callable(getattr(TouchProfile(data_dir=tmp_path), "reconcile", None))


def test_shared_ap_stale_cleanup_runs_when_available(monkeypatch, tmp_path):
    from app.core import service as svc_mod

    calls = []
    monkeypatch.setattr(svc_mod.shared_ap, "reconcile_stale", lambda: calls.append(1), raising=False)
    stub, _ = _stub(TouchProfile(data_dir=tmp_path, runner=lambda argv: (0, "")))
    AppService._restore_leftover_profile(stub)
    assert calls == [1]


def test_shared_ap_cleanup_failure_is_audited_not_raised(monkeypatch, tmp_path):
    from app.core import service as svc_mod

    def boom():
        raise RuntimeError("iptables gone")

    monkeypatch.setattr(svc_mod.shared_ap, "reconcile_stale", boom, raising=False)
    stub, audits = _stub(TouchProfile(data_dir=tmp_path, runner=lambda argv: (0, "")))
    AppService._restore_leftover_profile(stub)
    assert any("shared_ap.reconcile_failed" in str(a) for a in audits)


def test_missing_shared_ap_cleanup_is_fine(monkeypatch, tmp_path):
    from app.core import service as svc_mod

    monkeypatch.delattr(svc_mod.shared_ap, "reconcile_stale", raising=False)
    stub, _ = _stub(TouchProfile(data_dir=tmp_path, runner=lambda argv: (0, "")))
    AppService._restore_leftover_profile(stub)
