"""Display geometry: kscreen JSON/text parsing, cache, usage, layout command."""

from __future__ import annotations

import json

from app.core import displays

# Shape captured from the owner's laptop (kscreen-doctor -j on Plasma 6 / KWin 6),
# trimmed to the fields the dashboard uses.
KS_JSON = {
    "outputs": [
        {
            "id": 1, "name": "eDP-1", "connected": True, "enabled": True,
            "priority": 1, "currentModeId": "1", "pos": {"x": 0, "y": 0},
            "scale": 1.25, "rotation": 1,
            "size": {"width": 1920, "height": 1200},
            "modes": [
                {"id": "1", "name": "1920x1200@60", "refreshRate": 60.00199,
                 "size": {"width": 1920, "height": 1200}},
                {"id": "2", "name": "1600x1200@60", "refreshRate": 59.86,
                 "size": {"width": 1600, "height": 1200}},
            ],
        },
        {
            "id": 4, "name": "Virtual-Monitor", "connected": True, "enabled": True,
            "priority": 2, "currentModeId": "70", "pos": {"x": 1536, "y": 0},
            "scale": 1.5, "rotation": 1,
            "size": {"width": 2360, "height": 1640},
            "modes": [
                {"id": "70", "name": "2360x1640@60", "refreshRate": 60.0,
                 "size": {"width": 2360, "height": 1640}},
            ],
        },
    ]
}

KS_TEXT = """Output: 1 eDP-1 92a86287
\tenabled
\tconnected
\tpriority 1
\tModes:  1:1920x1200@60.00*!
\tGeometry: 0,0 1536x960
\tScale: 1.25

Output: 4 Virtual-Monitor 11111111
\tenabled
\tconnected
\tpriority 2
\tModes:  70:2360x1640@60.00*!
\tGeometry: 1536,0 1573x1093
\tScale: 1.5
"""


def payload_from_json():
    return displays.build_payload(displays.parse_json(json.dumps(KS_JSON)),
                                  source="kscreen-doctor -j")


def test_json_parse_uses_logical_geometry_and_current_mode():
    rows = displays.parse_json(json.dumps(KS_JSON))
    panel, virtual = rows
    assert panel.name == "eDP-1" and panel.kind == "panel"
    assert (panel.x, panel.y) == (0, 0)
    assert (panel.width, panel.height) == (1536, 960)  # 1920/1.25
    assert panel.mode_label == "1920×1200@60"
    assert virtual.kind == "virtual"
    assert (virtual.width, virtual.height) == (1573, 1093)  # 2360/1.5 rounded
    assert virtual.x == 1536


def test_text_fallback_matches_json_for_the_same_desktop():
    text_rows = displays.parse_text(KS_TEXT)
    json_rows = displays.parse_json(json.dumps(KS_JSON))
    assert [(r.name, r.x, r.y, r.width, r.height) for r in text_rows] == \
        [(r.name, r.x, r.y, r.width, r.height) for r in json_rows]


def test_payload_reports_panel_bounds_and_enabled_virtuals():
    payload = payload_from_json()
    assert payload["available"] is True
    assert payload["panel"] == "eDP-1" and payload["panel_enabled"] is True
    assert payload["enabled_virtuals"] == ["Virtual-Monitor"]
    assert payload["layout"] == {"x": 0, "y": 0, "width": 1536 + 1573, "height": 1093}


def test_reader_prefers_json_then_falls_back_to_text():
    calls = []

    def both(argv):
        calls.append(list(argv))
        if argv[-1] == "-j":
            return 0, json.dumps(KS_JSON)
        return 0, KS_TEXT

    payload = displays.read_outputs(both)
    assert payload["source"] == "kscreen-doctor -j"
    assert calls == [["kscreen-doctor", "-j"]]

    def only_text(argv):
        return (1, "unknown option") if argv[-1] == "-j" else (0, KS_TEXT)

    payload = displays.read_outputs(only_text)
    assert payload["source"] == "kscreen-doctor -o"
    assert payload["panel"] == "eDP-1"


def test_reader_says_why_when_neither_source_works():
    payload = displays.read_outputs(lambda argv: (127, "not found"))
    assert payload["available"] is False
    assert "could not report the outputs" in payload["reason"]
    assert payload["outputs"] == []


def test_probe_cache_is_short_and_forceable():
    now = [100.0]
    calls = []

    def runner(argv):
        calls.append(1)
        return 0, json.dumps(KS_JSON)

    probe = displays.DisplayProbe(runner=runner, ttl=2.0, clock=lambda: now[0])
    first = probe.read()
    now[0] += 1.0
    assert probe.read() is first
    assert len(calls) == 1
    now[0] += 2.5
    probe.read()
    assert len(calls) == 2
    probe.invalidate()
    probe.read()
    assert len(calls) == 3


def test_usage_attributes_a_slot_instance_and_the_main_stream():
    payload = payload_from_json()
    instances = [{"slot": 1, "output": "Sunbeam-1", "client": "iPad mini",
                  "active": True, "mode": "1920x1080@60"}]
    second = dict(KS_JSON["outputs"][1])
    second["name"] = "Virtual-Sunbeam-1"
    second["id"] = 5
    state = displays.build_payload(
        displays.parse_json(json.dumps({"outputs": KS_JSON["outputs"] + [second]})),
        source="test")
    annotated = displays.annotate_usage(
        state, instances=instances,
        stream={"active": True, "session": {"client": "iPad Pro", "codec": "h264",
                                            "width": 2360, "height": 1640, "fps": 60}})
    by_name = {row["name"]: row for row in annotated["outputs"]}
    assert by_name["Virtual-Sunbeam-1"]["usage"]["kind"] == "instance"
    assert by_name["Virtual-Sunbeam-1"]["usage"]["label"] == "iPad mini"
    # One unclaimed virtual left, so the main session is attributed to it.
    assert by_name["Virtual-Monitor"]["usage"]["kind"] == "stream"
    assert by_name["Virtual-Monitor"]["usage"]["session"]["codec"] == "h264"


def test_usage_refuses_to_guess_the_stream_output_when_two_are_free():
    second = dict(KS_JSON["outputs"][1])
    second["name"] = "Virtual-Second"
    second["id"] = 9
    state = displays.build_payload(
        displays.parse_json(json.dumps({"outputs": KS_JSON["outputs"] + [second]})),
        source="test")
    annotated = displays.annotate_usage(
        state, stream={"active": True, "session": {"client": "iPad"}})
    assert annotated.get("stream_unassigned") is True
    assert not any(row.get("usage") for row in annotated["outputs"])


def test_apply_layout_moves_the_panel_instead_of_going_negative():
    calls = []
    result = displays.apply_layout(
        payload_from_json(), {"Virtual-Monitor": "left"},
        runner=lambda argv: (calls.append(list(argv)) or (0, "")))
    assert result["applied"] is True
    assert calls, "kscreen-doctor was actually invoked"
    argv = calls[0]
    # Both outputs are positioned in one call, and no coordinate is negative.
    assert any(arg.startswith("output.Virtual-Monitor.position.") for arg in argv)
    for arg in argv:
        if ".position." in arg:
            x, y = arg.split(".position.", 1)[1].split(",")
            assert int(x) >= 0 and int(y) >= 0
    panel = result["panel"]
    assert panel["x"] == 1573 and panel["y"] == 0
    assert result["layout"][0]["x"] == 0


def test_apply_layout_refuses_when_the_panel_is_off_without_running_anything():
    state = payload_from_json()
    for row in state["outputs"]:
        if row["kind"] == "panel":
            row["enabled"] = False
    calls = []
    result = displays.apply_layout(state, {"Virtual-Monitor": "right"},
                                   runner=lambda argv: (calls.append(argv) or (0, "")))
    assert result["applied"] is False
    assert "panel is off" in result["reason"]
    assert calls == []


def test_apply_layout_rejects_a_disabled_or_unknown_output():
    state = payload_from_json()
    result = displays.apply_layout(state, {"Virtual-Nope": "right"},
                                   runner=lambda argv: (0, ""))
    assert result["applied"] is False
    assert "unknown output" in result["reason"]

    for row in state["outputs"]:
        if row["kind"] == "virtual":
            row["enabled"] = False
    result = displays.apply_layout(state, {"Virtual-Monitor": "right"},
                                   runner=lambda argv: (0, ""))
    assert result["applied"] is False
    assert "is off" in result["reason"]


def test_apply_layout_reports_the_compositor_refusal_verbatim():
    result = displays.apply_layout(
        payload_from_json(), {"Virtual-Monitor": "above"},
        runner=lambda argv: (1, "Output does not exist"))
    assert result["applied"] is False
    assert "Output does not exist" in result["reason"]
