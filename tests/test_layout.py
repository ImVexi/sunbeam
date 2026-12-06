import pytest

from app.core.layout import kscreen_args, logical_size, plan_layout


def P(r):
    return {p.name: (p.x, p.y) for p in r}


def test_one_right():
    r = plan_layout(1920, 1080, [{"name": "A", "width": 2360, "height": 1640, "position": "right"}])
    assert P(r) == {"A": (1920, 0)}


def test_one_left_top_aligned():
    r = plan_layout(1920, 1080, [{"name": "A", "width": 1000, "height": 700, "position": "left"}])
    assert P(r) == {"A": (-1000, 0)}


def test_one_above():
    r = plan_layout(1920, 1080, [{"name": "A", "width": 1000, "height": 700, "position": "above"}])
    assert P(r) == {"A": (0, -700)}


def test_two_triple_monitor_left_and_right():
    r = plan_layout(1536, 864, [{"name": "L", "width": 1920, "height": 1080, "position": "left"},
                                {"name": "R", "width": 2360, "height": 1640, "position": "right"}])
    assert P(r) == {"L": (-1920, 0), "R": (1536, 0)}


def test_three_two_right_stack_outward_no_overlap():
    r = plan_layout(1920, 1080, [{"name": "A", "width": 1920, "height": 1080},
                                 {"name": "B", "width": 1280, "height": 800, "position": "right"},
                                 {"name": "C", "width": 1000, "height": 500, "position": "left"}])
    assert P(r) == {"A": (1920, 0), "B": (3840, 0), "C": (-1000, 0)}


def test_mixed_scales_use_logical_size():
    assert logical_size(2360, 1640, 1.5) == (1573, 1093)
    r = plan_layout(1600, 900, [{"name": "A", "width": 2360, "height": 1640, "scale": 2, "position": "right"},
                                {"name": "B", "width": 1920, "height": 1080, "scale": 1.25, "position": "right"}])
    assert P(r) == {"A": (1600, 0), "B": (1600 + 1180, 0)}


def test_two_above_stack_upwards():
    r = plan_layout(1920, 1080, [{"name": "A", "width": 800, "height": 600, "position": "above"},
                                 {"name": "B", "width": 800, "height": 400, "position": "above"}])
    assert P(r) == {"A": (0, -600), "B": (0, -1000)}


def test_unknown_side_defaults_right_and_dupes_rejected():
    r = plan_layout(100, 100, [{"name": "A", "width": 10, "height": 10, "position": "diag"}])
    assert P(r) == {"A": (100, 0)}
    with pytest.raises(ValueError):
        plan_layout(100, 100, [{"name": "A", "width": 1, "height": 1}] * 2)


def test_kscreen_args_single_call():
    r = plan_layout(100, 100, [{"name": "A", "width": 10, "height": 10}])
    assert kscreen_args(r) == ["kscreen-doctor", "output.A.position.100,0"]
