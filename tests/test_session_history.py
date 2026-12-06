"""Session history: event folding, tolerant reads, rotation, bounded size."""

import json
import os
import stat

import pytest

from app.core import session_history as sh


def ev(kind, ts, **fields):
    payload = {"v": 1, "type": kind, "ts": ts}
    payload.update(fields)
    return payload


def test_full_session_record():
    tracker = sh.SessionTracker()
    assert tracker.feed(ev("session.launch", 1_700_000_000_000, client_name="iPad",
                           unique_id="U1", width=2360, height=1640, fps=60)) is None
    assert tracker.feed(ev("session.start", 1_700_000_002_000)) is None
    record = tracker.feed(ev("session.stop", 1_700_000_062_000, reason="client_closed"))
    assert record["client"] == "iPad"
    assert record["unique_id"] == "U1"
    assert (record["width"], record["height"], record["fps"]) == (2360, 1640, 60)
    assert record["duration_s"] == 60
    assert record["outcome"] == "client_closed"
    assert record["ended_iso"] == "2023-11-14T22:14:22Z"
    assert tracker.open_session is None


def test_duration_falls_back_to_launch_when_start_is_missing():
    tracker = sh.SessionTracker()
    tracker.feed(ev("session.launch", 1_700_000_000_000))
    record = tracker.feed(ev("session.stop", 1_700_000_015_000))
    assert record["duration_s"] == 15


def test_stop_without_a_session_is_ignored():
    assert sh.SessionTracker().feed(ev("session.stop", 1_000_000)) is None


def test_start_without_launch_still_opens_a_session():
    tracker = sh.SessionTracker()
    tracker.feed(ev("session.start", 1_700_000_000_000, client_name="Phone"))
    record = tracker.feed(ev("session.stop", 1_700_000_004_000))
    assert record["client"] == "Phone" and record["duration_s"] == 4


def test_new_launch_closes_previous_as_replaced():
    tracker = sh.SessionTracker()
    tracker.feed(ev("session.launch", 1_700_000_000_000, client_name="A"))
    tracker.feed(ev("session.start", 1_700_000_001_000))
    replaced = tracker.feed(ev("session.launch", 1_700_000_010_000, client_name="B"))
    assert replaced["client"] == "A" and replaced["outcome"] == "replaced"
    assert tracker.open_session["client"] == "B"


def test_timestamps_in_seconds_are_normalised():
    tracker = sh.SessionTracker()
    tracker.feed(ev("session.launch", 1_700_000_000, client_name="Old"))
    record = tracker.feed(ev("session.stop", 1_700_000_030))
    assert record["duration_s"] == 30


def test_junk_timestamp_and_fields_do_not_raise():
    tracker = sh.SessionTracker()
    tracker.feed({"type": "session.launch", "ts": "soon", "width": "wide", "fps": -1})
    record = tracker.feed({"type": "session.stop", "ts": None})
    assert record["width"] is None and record["fps"] is None
    assert isinstance(record["duration_s"], int)


def test_unknown_events_are_ignored():
    tracker = sh.SessionTracker()
    assert tracker.feed(ev("client.paired", 1)) is None
    assert tracker.feed({"nope": 1}) is None
    assert tracker.feed("not a dict") is None


def test_parse_line_accepts_ours_and_rejects_junk():
    good = {"v": 1, "ended_at": 123, "client": "iPad"}
    assert sh.parse_line(json.dumps(good))["client"] == "iPad"
    assert sh.parse_line("not json") is None
    assert sh.parse_line(json.dumps({"v": 2, "ended_at": 1})) is None
    assert sh.parse_line(json.dumps({"v": 1, "ended_at": "x"})) is None
    assert sh.parse_line(json.dumps(["v", 1])) is None


def test_append_and_load_newest_last(tmp_path):
    store = sh.SessionHistory(str(tmp_path / "h.jsonl"))
    for index in range(3):
        assert store.append({"v": 1, "ended_at": index, "client": f"C{index}"})
    loaded = store.load()
    assert [item["client"] for item in loaded] == ["C0", "C1", "C2"]
    assert store.load(limit=1)[0]["client"] == "C2"


def test_file_is_private(tmp_path):
    path = tmp_path / "h.jsonl"
    sh.SessionHistory(str(path)).append({"v": 1, "ended_at": 1})
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_rotation_keeps_both_generations(tmp_path):
    store = sh.SessionHistory(str(tmp_path / "h.jsonl"), max_bytes=1024)
    record = {"v": 1, "ended_at": 1, "client": "x" * 100}
    for _ in range(40):
        assert store.append(record)
    assert os.path.exists(store.rotated_path)
    assert os.path.getsize(store.path) <= 1024
    assert os.path.getsize(store.rotated_path) <= 1024
    loaded = store.load(limit=0)
    assert len(loaded) >= 2
    assert all(item["client"].startswith("x") for item in loaded)


def test_oversize_record_is_rejected_without_writing(tmp_path):
    path = tmp_path / "h.jsonl"
    store = sh.SessionHistory(str(path), max_bytes=1024)
    assert store.append({"v": 1, "ended_at": 1, "blob": "z" * 5000}) is False
    assert not path.exists()


def test_append_rejects_non_dict(tmp_path):
    with pytest.raises(TypeError):
        sh.SessionHistory(str(tmp_path / "h.jsonl")).append(["not", "a", "dict"])


def test_malformed_lines_are_skipped(tmp_path):
    path = tmp_path / "h.jsonl"
    path.write_text('{"v":1,"ended_at":2}\nnot json\n{"v":9,"ended_at":3}\n')
    loaded = sh.SessionHistory(str(path)).load()
    assert len(loaded) == 1 and loaded[0]["ended_at"] == 2


def test_summary_counts_and_clients(tmp_path):
    store = sh.SessionHistory(str(tmp_path / "h.jsonl"))
    store.append({"v": 1, "ended_at": 10, "started_at": 0, "duration_s": 30, "client": "iPad"})
    store.append({"v": 1, "ended_at": 20, "started_at": 10, "duration_s": 5, "client": "iPad"})
    store.append({"v": 1, "ended_at": 30, "started_at": 20, "duration_s": 5, "client": "Phone"})
    summary = store.summary()
    assert summary["sessions"] == 3 and summary["seconds"] == 40
    assert summary["clients"][0] == ("iPad", 2)


def test_empty_summary(tmp_path):
    assert sh.SessionHistory(str(tmp_path / "none.jsonl")).summary()["sessions"] == 0


def test_clear_removes_both_files(tmp_path):
    store = sh.SessionHistory(str(tmp_path / "h.jsonl"), max_bytes=1024)
    for _ in range(20):
        store.append({"v": 1, "ended_at": 1, "client": "x" * 100})
    store.clear()
    assert not os.path.exists(store.path) and not os.path.exists(store.rotated_path)
    assert store.load() == []


def test_export_copies_newest(tmp_path):
    store = sh.SessionHistory(str(tmp_path / "h.jsonl"))
    for index in range(3):
        store.append({"v": 1, "ended_at": index})
    target = tmp_path / "out" / "export.jsonl"
    assert store.export(str(target), limit=2) == 2
    lines = target.read_text().strip().splitlines()
    assert len(lines) == 2
    assert stat.S_IMODE(os.stat(target).st_mode) == 0o600


def test_records_from_events_helper():
    records = sh.records_from_events([
        ev("session.launch", 1_700_000_000_000, client_name="iPad"),
        ev("session.stop", 1_700_000_030_000),
    ])
    assert len(records) == 1 and records[0]["duration_s"] == 30


def test_store_survives_unwritable_directory(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("")
    store = sh.SessionHistory(str(blocker / "nested" / "h.jsonl"))
    with pytest.raises(OSError):
        store.append({"v": 1, "ended_at": 1})
    assert store.load() == []
