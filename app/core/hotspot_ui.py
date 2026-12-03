"""Shape the hotspot capability data for the UI.

The QML card needs plain lists of {value, label, allowed, reason}; the domain module
speaks in enums and ValidatedOption objects. This is the only place that translation
happens, so the card never has to know about Band or ChannelWidth.

Nothing here invents data: every option comes from the capability matrix built out of
`iw list` and `iw reg get` on the machine.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from app.core.hotspot_config import HotspotConfig, ValidatedOption
from app.core.wifi_caps import Band, CapabilityMatrix, ChannelSurvey, ChannelWidth


def _option_label(value) -> str:
    if isinstance(value, ChannelWidth):
        return f"{value.value} MHz"
    if isinstance(value, Band):
        return value.value
    if isinstance(value, bool):
        return "on" if value else "off"
    return str(value)


def _options(validated: List[ValidatedOption]) -> List[Dict]:
    return [
        {
            "value": opt.value.value if isinstance(opt.value, (Band, ChannelWidth)) else opt.value,
            "label": _option_label(opt.value),
            "allowed": bool(opt.allowed),
            "reason": opt.reason,
        }
        for opt in validated
    ]


def _reasons(validated: List[ValidatedOption]) -> Dict[str, str]:
    """Refusals keyed by value, for the card's disabled-option tooltips."""
    return {
        str(opt.value.value if isinstance(opt.value, (Band, ChannelWidth)) else opt.value): opt.reason
        for opt in validated
        if not opt.allowed
    }


def _recommendations(ranked: Dict) -> List[Dict]:
    """Top three channels per band, one entry per channel.

    The ranking returns the same channel once per width it was scored at, which is how
    channel 1 appeared twice in the picker. Keep the best score per (band, channel).
    """
    seen: Dict = {}
    for band, entries in ranked.items():
        for entry in entries:
            channel = getattr(entry, "channel", entry)
            score = getattr(entry, "score", None)
            score = getattr(score, "score", score)
            key = (band.value, channel)
            if key not in seen or (score is not None and score > (seen[key]["score"] or -1)):
                seen[key] = {"band": band.value, "channel": channel, "score": score}

    return sorted(seen.values(), key=lambda row: (-(row["score"] or 0), row["band"], row["channel"]))[:9]


def build_state(
    cfg: HotspotConfig,
    matrix: CapabilityMatrix,
    survey: Optional[Dict[int, ChannelSurvey]] = None,
    neighbours: Optional[List] = None,
    legal_max_dbm: Optional[int] = None,
) -> Dict:
    """Everything the hotspot card renders, in one dict."""
    valid, reason = cfg.validate_against_matrix(matrix)
    health = cfg.health(survey_dict=survey, neighbours=neighbours or [], matrix=matrix)
    channels = cfg.get_legal_channels(cfg.band, matrix)
    widths = cfg.get_legal_widths(cfg.band, cfg.channel, matrix)

    return {
        "band": cfg.band.value,
        "channel": cfg.channel,
        "width": cfg.width.value,
        "security": cfg.security.value if hasattr(cfg.security, "value") else str(cfg.security),
        "txPower": cfg.tx_power_dbm,
        "hiddenSSID": cfg.hidden_ssid,
        "ssid": cfg.ssid,
        "valid": valid,
        "reason": reason,
        "bands": _options(cfg.get_legal_bands(matrix)),
        "channels": _options(channels),
        "widths": [dict(opt, label=f"{opt['value']} MHz") for opt in _options(widths)],
        "securityModes": _options(cfg.get_legal_security_modes()),
        "txPowers": _options(cfg.get_legal_tx_powers(matrix, legal_max_dbm)),
        "reasons": {
            "bands": _reasons(cfg.get_legal_bands(matrix)),
            "channels": _reasons(channels),
            "widths": _reasons(widths),
        },
        "health": {
            "score": health.score,
            "reason": health.reason,
            "recommendations": _recommendations(health.top_channels_per_band),
        },
    }
