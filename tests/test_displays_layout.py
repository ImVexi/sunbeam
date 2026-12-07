

def test_moving_a_display_across_the_panel_parks_it_first():
    """KWin drops a reposition that would overlap anything, and exits 0 anyway: moving a
    display from the right side to the left must clear the space before the real move."""
    from app.core import displays

    state = {"outputs": [
        {"name": "Virtual-Monitor", "kind": "virtual", "enabled": True, "x": 1349, "y": 0,
         "width": 1349, "height": 938, "mode_width": 1349, "mode_height": 938, "scale": 1.0},
        {"name": "eDP-1", "kind": "panel", "enabled": True, "x": 0, "y": 0,
         "width": 1536, "height": 960},
    ]}
    calls = []

    def runner(argv):
        calls.append(list(argv))
        return 0, ""

    result = displays.apply_layout(state, {"Virtual-Monitor": "left"}, runner=runner)
    assert result["applied"] is True
    # Three calls: park, panel, then the display. KWin drops a panel+display pair.
    assert len(calls) == 3, calls
    assert any("position.2885,0" in arg for arg in calls[0])
    assert calls[1] == ["kscreen-doctor", "output.eDP-1.position.1349,0"]
    assert calls[2] == ["kscreen-doctor", "output.Virtual-Monitor.position.0,0"]


def test_a_move_that_does_not_collide_is_a_single_call():
    from app.core import displays

    state = {"outputs": [
        {"name": "Virtual-Monitor", "kind": "virtual", "enabled": True, "x": 1349, "y": 0,
         "width": 1349, "height": 938, "mode_width": 1349, "mode_height": 938, "scale": 1.0},
        {"name": "eDP-1", "kind": "panel", "enabled": True, "x": 0, "y": 0,
         "width": 1536, "height": 960},
    ]}
    calls = []
    displays.apply_layout(state, {"Virtual-Monitor": "right"},
                          runner=lambda argv: (calls.append(list(argv)), (0, ""))[1])
    assert len(calls) == 1


def test_a_left_request_is_refused_plainly_when_the_panel_cannot_move():
    """This compositor pins the laptop screen at 0,0. Reporting success while both sit on
    0,0 is what made the client mirror the panel; refuse and fall back to the right."""
    from app.core import displays

    state = {"outputs": [
        {"name": "Virtual-Monitor", "kind": "virtual", "enabled": True, "x": 1536, "y": 0,
         "width": 1349, "height": 938, "mode_width": 1349, "mode_height": 938, "scale": 1.0},
        {"name": "eDP-1", "kind": "panel", "enabled": True, "x": 0, "y": 0,
         "width": 1536, "height": 960},
    ]}
    calls = []
    result = displays.apply_layout(
        state, {"Virtual-Monitor": "left"},
        runner=lambda argv: (calls.append(list(argv)), (0, ""))[1],
        verify=lambda: state,  # panel never moved
    )
    assert result["applied"] is False
    assert "keeps the laptop screen at 0,0" in result["reason"]
    assert any("position.1536,0" in arg for call in calls for arg in call)
