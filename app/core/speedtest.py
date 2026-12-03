"""Speed test utilities: payload generation, throughput calculation, and configuration ranking.

Provides deterministic payload generation (cached, capped at 64 MiB), throughput/jitter math,
test result summarization, and Wi-Fi configuration ranking for channel measurement planning.
"""

from __future__ import annotations

import random
from typing import Optional


# Cache for generated payloads to avoid regenerating the same size
_payload_cache: dict[int, bytes] = {}


def payload(size: int) -> bytes:
    """Generate deterministic pseudo-random bytes of given size.

    Uses random.Random(seed) so it is reproducible. Cached by size, capped at 64 MiB.

    Args:
        size: Number of bytes to generate

    Returns:
        Deterministic random bytes
    """
    # Cap at 64 MiB
    size = min(size, 64 * 1024 * 1024)
    
    if size in _payload_cache:
        return _payload_cache[size]
    
    rng = random.Random(size)
    data = bytes(rng.randint(0, 255) for _ in range(size))
    _payload_cache[size] = data
    return data


def throughput_mbps(total_bytes: int, seconds: float) -> float:
    """Calculate throughput in megabits per second.

    Args:
        total_bytes: Total bytes transferred
        seconds: Duration in seconds

    Returns:
        Megabits per second (0.0 for non-positive durations)
    """
    if seconds <= 0:
        return 0.0
    
    bits = total_bytes * 8
    mbps = bits / seconds / 1_000_000
    # Round but preserve small values (don't round to 0)
    rounded = round(mbps, 2)
    return rounded if rounded > 0.0 or mbps == 0 else mbps


def jitter(rtts_ms: list[float]) -> float:
    """Calculate jitter using RFC 3550 style: mean absolute difference between consecutive RTTs.

    Args:
        rtts_ms: List of round-trip times in milliseconds

    Returns:
        Jitter in milliseconds, rounded to 2 decimals (0.0 for fewer than 2 samples)
    """
    if len(rtts_ms) < 2:
        return 0.0
    
    diffs = []
    for i in range(1, len(rtts_ms)):
        diffs.append(abs(rtts_ms[i] - rtts_ms[i-1]))
    
    jitter_val = sum(diffs) / len(diffs)
    return round(jitter_val, 2)


def summarise(samples: list[dict]) -> dict:
    """Summarize speed test samples.

    Each sample dict must have: "down_mbps", "up_mbps", "latency_ms", "jitter_ms", "method", "at"

    Args:
        samples: List of test result dicts

    Returns:
        {
            "samples": the input samples,
            "best": the sample with highest down_mbps,
            "average": {"down_mbps", "up_mbps", "latency_ms", "jitter_ms"},
            "by_method": {method_name: average_dict}
        }
    """
    if not samples:
        return {
            "samples": [],
            "best": None,
            "average": {
                "down_mbps": 0.0,
                "up_mbps": 0.0,
                "latency_ms": 0.0,
                "jitter_ms": 0.0,
            },
            "by_method": {},
        }
    
    # Find best (highest down_mbps)
    best = max(samples, key=lambda s: s.get("down_mbps", 0))
    
    # Calculate overall average
    avg_down = sum(s.get("down_mbps", 0) for s in samples) / len(samples)
    avg_up = sum(s.get("up_mbps", 0) for s in samples) / len(samples)
    avg_latency = sum(s.get("latency_ms", 0) for s in samples) / len(samples)
    avg_jitter = sum(s.get("jitter_ms", 0) for s in samples) / len(samples)
    
    # Group by method
    by_method = {}
    for sample in samples:
        method = sample.get("method", "unknown")
        if method not in by_method:
            by_method[method] = []
        by_method[method].append(sample)
    
    # Calculate average per method
    for method, method_samples in by_method.items():
        by_method[method] = {
            "down_mbps": round(sum(s.get("down_mbps", 0) for s in method_samples) / len(method_samples), 2),
            "up_mbps": round(sum(s.get("up_mbps", 0) for s in method_samples) / len(method_samples), 2),
            "latency_ms": round(sum(s.get("latency_ms", 0) for s in method_samples) / len(method_samples), 2),
            "jitter_ms": round(sum(s.get("jitter_ms", 0) for s in method_samples) / len(method_samples), 2),
        }
    
    return {
        "samples": samples,
        "best": best,
        "average": {
            "down_mbps": round(avg_down, 2),
            "up_mbps": round(avg_up, 2),
            "latency_ms": round(avg_latency, 2),
            "jitter_ms": round(avg_jitter, 2),
        },
        "by_method": by_method,
    }


def rank_configs(candidates: list[dict]) -> list[dict]:
    """Rank Wi-Fi configurations for testing.

    Candidates are {"band", "width", "channel", "score"}. Returns them ordered by score
    descending, but dropping any candidate whose (band, width) already appeared at a
    higher score. Always keep the first candidate per band.

    Purpose: return a shortlist of configurations the UI should actually measure.

    Args:
        candidates: List of configuration dicts with band, width, channel, score

    Returns:
        Ranked list with duplicates (band, width) removed, keeping highest score per pair
    """
    if not candidates:
        return []
    
    # Sort by score descending
    sorted_candidates = sorted(candidates, key=lambda c: c.get("score", 0), reverse=True)
    
    # Track which (band, width) pairs we've seen
    seen_pairs = set()
    # Track first candidate per band (always keep)
    first_per_band = {}
    
    result = []
    for candidate in sorted_candidates:
        band = candidate.get("band")
        width = candidate.get("width")
        
        # Always keep the first candidate per band
        if band not in first_per_band:
            first_per_band[band] = True
            result.append(candidate)
            seen_pairs.add((band, width))
            continue
        
        # For other candidates, skip if we've seen this (band, width) pair already
        pair = (band, width)
        if pair not in seen_pairs:
            result.append(candidate)
            seen_pairs.add(pair)
    
    return result


def build_plan(
    bands: list[str],
    widths: list[int],
    channels_by_band: dict[str, list[dict]],
) -> list[dict]:
    """Build a test plan from supported bands, channel widths, and channel health data.

    Each channel dict in channels_by_band should have: "channel", "score" (0-100)

    Args:
        bands: List of supported band strings (e.g. ["2.4 GHz", "5 GHz", "6 GHz"])
        widths: List of supported widths in MHz (e.g. [20, 40, 80, 160])
        channels_by_band: Dict mapping band name to list of {"channel", "score"} dicts

    Returns:
        Deterministically ordered list of {"band", "width", "channel", "score", "why"}
        entries ready for measurement, keeping structure deterministic.
    """
    if not bands or not widths or not channels_by_band:
        return []
    
    candidates = []
    
    # Build candidates: for each band, all width/channel combos from the health table
    for band in bands:
        channels = channels_by_band.get(band, [])
        if not channels:
            continue
        
        for width in widths:
            for channel_entry in channels:
                channel = channel_entry.get("channel")
                score = channel_entry.get("score", 0)
                
                candidates.append({
                    "band": band,
                    "width": width,
                    "channel": channel,
                    "score": score,
                    "why": _reason_for_config(band, width, channels, channel_entry),
                })
    
    # Rank to get the shortlist
    ranked = rank_configs(candidates)
    return ranked


def _reason_for_config(
    band: str,
    width: int,
    all_channels: list[dict],
    channel_entry: dict,
) -> str:
    """Generate a human-readable reason for why this config was selected."""
    score = channel_entry.get("score", 0)
    
    # Find the best channel in the band
    best_channel = max(all_channels, key=lambda c: c.get("score", 0)) if all_channels else None
    is_best = best_channel and channel_entry.get("channel") == best_channel.get("channel")
    
    if is_best:
        return "highest scoring channel"
    
    if score >= 70:
        return "quiet channel"
    
    if width >= 80:
        return "widest legal width"
    
    return "fallback"
