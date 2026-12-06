"""Deterministic telemetry diagnosis.

A rule table over the signals Sunbeam already collects. Every finding is derived
from a measurement that is present in the input: a signal that is missing never
produces a finding, and no rule guesses a value it was not given.

The module is intentionally a pure function plus a small registry so it can be
wired into the websocket snapshot without touching collection code:

    from app.core.diagnosis import diagnose
    findings = diagnose(samples, state)

`samples` is the telemetry history (oldest first) or a single sample mapping.
`state` is the regular Sunbeam snapshot, used only as a fallback for signals the
sample list does not carry (for example the live stream session).

See docs/DASHBOARD.md for the signal names and the hook.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

# Severity strings, most severe first. Clients sort on this order.
SEVERITY_ORDER = {"critical": 0, "warning": 1, "info": 2}

# Thresholds live here so a caller can document or test them without reading rules.
TEMP_WARN_C = 85.0
TEMP_CRITICAL_C = 95.0
LOSS_WARN_PCT = 1.0
LOSS_CRITICAL_PCT = 3.0
ENCODER_CRITICAL_RATIO = 1.5
# A link must carry the stream in both directions with a little room for headers
# and retransmits. The rule is still "below the stream bitrate": the margin only
# decides how far below counts as a problem.
LINK_HEADROOM = 1.1

_SEVERITY_LABELS = {
    "critical": "Critical",
    "warning": "Warning",
    "info": "Info",
}


def _as_mapping(sample: Any) -> Dict[str, Any]:
    if isinstance(sample, Mapping):
        return dict(sample)
    return {}


def _latest(samples: Any) -> Dict[str, Any]:
    """Return the newest sample.

    A list may contain gaps and failed reads; empty or non-mapping entries are
    skipped rather than turned into zeroes. `{}` means "nothing was measured",
    which is the honest input for a rule table that never invents values.
    """
    if isinstance(samples, Mapping):
        return dict(samples)
    if isinstance(samples, Sequence) and not isinstance(samples, (str, bytes)):
        for item in reversed(list(samples)):
            mapped = _as_mapping(item)
            if mapped:
                return mapped
    return {}


def _pick(sample: Mapping[str, Any], state: Mapping[str, Any], *names: str) -> Any:
    """First present value for any alias, sample before snapshot.

    `None` counts as absent: a collector that could not read a sensor reports
    null, and treating null as a measurement would fabricate a diagnosis.
    """
    for name in names:
        if name in sample and sample[name] is not None:
            return sample[name]
    signals = state.get("signals")
    if isinstance(signals, Mapping):
        for name in names:
            if name in signals and signals[name] is not None:
                return signals[name]
    for name in names:
        if name in state and state[name] is not None:
            return state[name]
    return None


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        try:
            number = float(value.strip())
        except ValueError:
            return None
    else:
        return None
    return number if math.isfinite(number) else None


def _truthy(value: Any) -> bool:
    """Interpret a flag the way the kernel and the UI spell it."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value > 0
    if isinstance(value, str):
        return value.strip().lower() in {
            "1", "true", "yes", "on", "enabled", "enable", "active", "powersave",
        }
    return False


def _session(state: Mapping[str, Any]) -> Mapping[str, Any]:
    stream = state.get("stream")
    if isinstance(stream, Mapping):
        session = stream.get("session")
        if isinstance(session, Mapping):
            return session
    return {}


def _fps(sample: Mapping[str, Any], state: Mapping[str, Any]) -> Optional[float]:
    explicit = _number(_pick(sample, state, "fps", "stream_fps"))
    if explicit is not None:
        return explicit
    session = _session(state)
    return _number(session.get("fps"))


def _findings() -> List[Dict[str, Any]]:
    return []


def _finding(code: str, severity: str, message: str, evidence: Dict[str, Any],
             suggestion: str) -> Dict[str, Any]:
    return {
        "code": code,
        "severity": severity,
        "message": message,
        "evidence": evidence,
        "suggestion": suggestion,
    }


def _thermal(sample: Mapping[str, Any], state: Mapping[str, Any],
             out: List[Dict[str, Any]]) -> None:
    throttled = _pick(sample, state, "thermal_throttled", "throttled")
    temp = _number(_pick(sample, state, "cpu_temp_c", "temperature_c", "temp_c"))
    if _truthy(throttled):
        out.append(_finding(
            "thermal_throttling", "critical",
            "The CPU reports that it is thermally throttled.",
            {"thermal_throttled": True, "cpu_temp_c": temp},
            "Improve airflow and clean the fan intake; check that the power profile "
            "is not holding a sustained boost. Streaming latency rises when the CPU "
            "clocks down.",
        ))
        return
    if temp is None:
        return
    if temp >= TEMP_CRITICAL_C:
        out.append(_finding(
            "thermal_throttling", "critical",
            f"CPU temperature is {temp:.0f} °C, at or above the "
            f"{TEMP_CRITICAL_C:.0f} °C limit.",
            {"cpu_temp_c": temp, "threshold_c": TEMP_CRITICAL_C},
            "Stop the stream and let the machine cool; check the fan curve and that "
            "the vents are clear.",
        ))
    elif temp >= TEMP_WARN_C:
        out.append(_finding(
            "thermal_throttling", "warning",
            f"CPU temperature is {temp:.0f} °C, close to the "
            f"{TEMP_CRITICAL_C:.0f} °C limit.",
            {"cpu_temp_c": temp, "threshold_c": TEMP_WARN_C},
            "Check airflow and the fan curve before a long session; sustained heat "
            "ends in throttling and dropped frames.",
        ))


def _wifi_power_save(sample: Mapping[str, Any], state: Mapping[str, Any],
                     out: List[Dict[str, Any]]) -> None:
    value = _pick(sample, state, "wifi_power_save", "wifi_power_save_enabled",
                  "power_save")
    if value is None or not _truthy(value):
        return
    out.append(_finding(
        "wifi_power_save", "warning",
        "Wi-Fi power save is enabled on the link carrying the stream.",
        {"wifi_power_save": value},
        "Disable power save on the Wi-Fi interface (iw dev <iface> set power_save off) "
        "or use the cable for streaming. Power save adds wake-up latency between "
        "packets and shows up as jitter and loss.",
    ))


def _encoder(sample: Mapping[str, Any], state: Mapping[str, Any],
             out: List[Dict[str, Any]]) -> None:
    frame_ms = _number(_pick(sample, state, "encoder_frame_ms", "encode_ms",
                             "frame_encode_ms"))
    if frame_ms is None:
        return
    budget = _number(_pick(sample, state, "frame_budget_ms"))
    if budget is None:
        fps = _fps(sample, state)
        budget = (1000.0 / fps) if fps and fps > 0 else None
    if budget is None or budget <= 0 or frame_ms <= budget:
        return
    ratio = frame_ms / budget
    severity = "critical" if ratio >= ENCODER_CRITICAL_RATIO else "warning"
    out.append(_finding(
        "encoder_over_budget", severity,
        f"Encoding takes {frame_ms:.1f} ms per frame; the frame budget is "
        f"{budget:.1f} ms.",
        {"encoder_frame_ms": frame_ms, "frame_budget_ms": budget,
         "ratio": round(ratio, 2)},
        "Lower the resolution, frame rate or quality preset, or choose a faster "
        "encoder. An encode that overruns its budget adds latency that no network "
        "fix can remove.",
    ))


def _packet_loss(sample: Mapping[str, Any], state: Mapping[str, Any],
                 out: List[Dict[str, Any]]) -> None:
    loss = _number(_pick(sample, state, "packet_loss_pct", "loss_pct", "loss_percent"))
    if loss is None or loss <= 0:
        return
    severity = "critical" if loss >= LOSS_CRITICAL_PCT else "warning"
    out.append(_finding(
        "packet_loss", severity,
        f"Packet loss is {loss:.1f}% on the client link.",
        {"packet_loss_pct": loss, "warn_threshold_pct": LOSS_WARN_PCT,
         "critical_threshold_pct": LOSS_CRITICAL_PCT},
        "Move closer to the access point or use the cable; check for interference "
        "and competing traffic. Moonlight hides loss with FEC until the budget is "
        "exhausted, then the picture breaks up.",
    ))


def _link_below_stream(sample: Mapping[str, Any], state: Mapping[str, Any],
                       out: List[Dict[str, Any]]) -> None:
    link_mbps = _number(_pick(sample, state, "link_speed_mbps", "negotiated_mbps",
                              "link_mbps"))
    bitrate_kbps = _number(_pick(sample, state, "stream_bitrate_kbps",
                                  "bitrate_kbps"))
    if bitrate_kbps is None:
        session = _session(state)
        bitrate_kbps = _number(session.get("bitrate_kbps"))
    if link_mbps is None or bitrate_kbps is None or link_mbps <= 0 or bitrate_kbps <= 0:
        return
    link_kbps = link_mbps * 1000.0
    if link_kbps >= bitrate_kbps * LINK_HEADROOM:
        return
    out.append(_finding(
        "link_below_stream", "warning",
        f"The link negotiates {link_mbps:.0f} Mb/s but the stream asks for "
        f"{bitrate_kbps:.0f} kb/s.",
        {"link_speed_mbps": link_mbps, "stream_bitrate_kbps": bitrate_kbps,
         "headroom": LINK_HEADROOM},
        "Lower the stream bitrate or move to a faster link. A link at or below the "
        "stream rate cannot carry the picture plus its own overhead.",
    ))


def _usb_autosuspend(sample: Mapping[str, Any], state: Mapping[str, Any],
                     out: List[Dict[str, Any]]) -> None:
    value = _pick(sample, state, "usb_autosuspend", "usb_autosuspend_enabled")
    delay = _number(_pick(sample, state, "usb_autosuspend_ms"))
    active = _truthy(value) or (delay is not None and delay > 0)
    if not active:
        return
    out.append(_finding(
        "usb_autosuspend", "warning",
        "USB autosuspend is enabled on the link carrying the client.",
        {"usb_autosuspend": value, "usb_autosuspend_ms": delay},
        "Disable autosuspend for that device (echo -1 > "
        "/sys/bus/usb/devices/<dev>/power/autosuspend_delay_ms) or keep the session "
        "awake. A suspended gadget link stalls and re-enumerates mid-stream.",
    ))


def _governor(sample: Mapping[str, Any], state: Mapping[str, Any],
              out: List[Dict[str, Any]]) -> None:
    governor = _pick(sample, state, "cpu_governor", "governor")
    if not isinstance(governor, str) or governor.strip().lower() != "powersave":
        return
    out.append(_finding(
        "cpu_governor_powersave", "warning",
        "The CPU governor is set to powersave.",
        {"cpu_governor": governor},
        "Switch to a performance or schedutil governor while streaming (cpupower "
        "frequency-set -g performance). Powersave holds clocks low and lengthens "
        "both capture and encode time.",
    ))


# Ordered rules. Order is the output order, so findings are deterministic.
_RULES = (
    _thermal,
    _wifi_power_save,
    _encoder,
    _packet_loss,
    _link_below_stream,
    _usb_autosuspend,
    _governor,
)


def diagnose(samples: Any, state: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
    """Return deterministic findings for the newest sample.

    Args:
        samples: telemetry samples oldest-first, or one sample mapping.
        state: optional snapshot used only as a fallback for missing signals.

    Returns:
        A list of ``{code, severity, message, evidence, suggestion}`` dicts in a
        stable order. Empty when every rule is satisfied or no signal is present.
    """
    sample = _latest(samples)
    snapshot: Dict[str, Any] = dict(state) if isinstance(state, Mapping) else {}
    findings: List[Dict[str, Any]] = _findings()
    seen = set()
    for rule in _RULES:
        produced: List[Dict[str, Any]] = []
        rule(sample, snapshot, produced)
        for item in produced:
            if item["code"] in seen:
                continue
            seen.add(item["code"])
            findings.append(item)
    return findings


def summarize(findings: Iterable[Mapping[str, Any]]) -> Dict[str, int]:
    """Count findings by severity, always including every severity key."""
    counts = {name: 0 for name in SEVERITY_ORDER}
    for finding in findings:
        severity = str(finding.get("severity", ""))
        if severity in counts:
            counts[severity] += 1
    return counts
