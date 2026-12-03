"""The UI adapter must not invent or duplicate what the matrix already decided."""

import json
from pathlib import Path

import pytest

from app.core import hotspot_plan
from app.core.hotspot_config import HotspotConfig
from app.core.hotspot_ui import build_state
from app.core.wifi_caps import CapabilityMatrixBuilder, parse_iw_list, parse_iw_reg_get

FIXTURE = Path(__file__).parent / "fixtures" / "wifi" / "real-capture-20261130.txt"


def _sections() -> dict:
    sections, current, lines = {}, None, []
    for line in FIXTURE.read_text().splitlines():
        stripped = line.strip()
        if stripped.startswith("=") and stripped.strip("= ").isupper():
            if current:
                sections[current] = "\n".join(lines)
            current, lines = stripped.strip("= ").strip(), []
        else:
            lines.append(line)
    if current:
        sections[current] = "\n".join(lines)
    return sections


@pytest.fixture(scope="module")
def matrix():
    sections = _sections()
    return CapabilityMatrixBuilder.build(
        parse_iw_list(sections.get("IW_LIST", "")),
        parse_iw_reg_get(sections.get("IW_REG", "")),
        [],
    )


def test_state_is_json_serialisable(matrix):
    state = build_state(HotspotConfig(), matrix, legal_max_dbm=20)
    json.dumps(state)


def test_channels_match_the_matrix_for_the_chosen_band(matrix):
    state = build_state(HotspotConfig(), matrix, legal_max_dbm=20)
    legal = {
        c.channel
        for c in matrix.choices
        if c.band.value == state["band"] and c.allowed
    }
    offered = {row["value"] for row in state["channels"] if row["allowed"]}
    assert offered <= legal
    assert offered, "the 2.4 GHz band has legal channels in this capture"


def test_widths_are_labelled_in_mhz(matrix):
    state = build_state(HotspotConfig(), matrix, legal_max_dbm=20)
    assert all(row["label"].endswith("MHz") for row in state["widths"])


def test_recommendations_are_unique_per_band_and_channel(matrix):
    state = build_state(HotspotConfig(), matrix, legal_max_dbm=20)
    keys = [(r["band"], r["channel"]) for r in state["health"]["recommendations"]]
    assert len(keys) == len(set(keys))


def test_recommendation_scores_are_plain_numbers(matrix):
    state = build_state(HotspotConfig(), matrix, legal_max_dbm=20)
    for row in state["health"]["recommendations"]:
        assert row["score"] is None or isinstance(row["score"], (int, float))


def test_tx_power_never_exceeds_the_stated_limit(matrix):
    state = build_state(HotspotConfig(), matrix, legal_max_dbm=14)
    assert max(row["value"] for row in state["txPowers"]) <= 14


def test_every_refused_band_carries_a_reason(matrix):
    state = build_state(HotspotConfig(), matrix, legal_max_dbm=20)
    for row in state["bands"]:
        if not row["allowed"]:
            assert row["reason"]


def test_width_picker_keeps_narrow_widths_under_an_ap_ceiling():
    """A card that can beacon at 160 also runs 20; the picker must offer it."""
    caps = {"bands": {"5 GHz": {"channels": [36, 40], "widths": [20, 40, 80, 160],
                                "ap_widths": [80, 160]}}}
    widths = hotspot_plan.bandwidth_options(caps, "5", 36)
    assert widths == [20, 40, 80, 160]


def test_width_picker_stops_at_the_ap_ceiling():
    caps = {"bands": {"5 GHz": {"channels": [36], "widths": [20, 40, 80, 160],
                                "ap_widths": [80]}}}
    assert hotspot_plan.bandwidth_options(caps, "5", 36) == [20, 40, 80]
