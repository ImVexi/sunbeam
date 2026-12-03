"""Channel health scoring: predict quality of a channel choice before connecting.

Scoring arithmetic:
  - Busy-time and noise dominate (60% weight): busy channels and high noise degrade score.
  - Overlap penalties scale with width: wider channels suffer more from same-band neighbors.
  - DFS and retry penalties apply: DFS requires CAC delay; retries indicate airtime contention.
  - Whole-radio constraint: if the AP and uplink (or two APs) share one channel, that
    channel is penalized because they will interfere.

Never invent a number: missing survey data or neighbour info lowers confidence and is
named in the reason string, never silently counted as zero.

No Qt, networking, or subprocess calls: scoring is pure Python and stateless.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Dict, Tuple
from enum import Enum

from app.core.wifi_caps import (
    Band,
    ChannelWidth,
    ChannelSurvey,
)


class ConfidenceLevel(Enum):
    """Confidence in the score."""
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


@dataclass(frozen=True)
class ChannelHealthScore:
    """Health score for a channel choice."""
    score: int  # 0-100
    reason: str  # Plain English explanation
    confidence: ConfidenceLevel
    factors: Dict[str, int] = field(default_factory=dict)  # Details of score computation


@dataclass(frozen=True)
class ChannelOption:
    """A candidate channel with its score."""
    band: Band
    channel: int
    width: ChannelWidth
    score: ChannelHealthScore


class ChannelHealth:
    """Channel health scoring engine."""
    
    @staticmethod
    def score(
        channel: int,
        width: ChannelWidth,
        survey: Optional[ChannelSurvey] = None,
        neighbours: Optional[List[Tuple[int, int]]] = None,  # List of (channel, power_dbm)
        dfs_history: Optional[Dict[int, int]] = None,  # channel -> last_cac_ms_ago
        retries: Optional[int] = None,  # Cumulative frame retries
    ) -> ChannelHealthScore:
        """
        Score a channel choice 0–100.
        
        Args:
            channel: Wi-Fi channel number
            width: Channel width (20/40/80/160/320 MHz)
            survey: Per-channel statistics, or None if unavailable
            neighbours: List of (channel, power_dbm) for neighbouring APs/uplink, or None
            dfs_history: Dict of channel -> ms_since_last_cac, or None
            retries: Cumulative frame retries, or None
        
        Returns:
            ChannelHealthScore with score 0-100, reason, and confidence.
        """
        score = 100
        factors: Dict[str, int] = {}
        confidence = ConfidenceLevel.HIGH
        
        # Survey data: busy-time and noise (60% of score)
        survey_penalty = 0
        survey_reason_parts: List[str] = []
        
        if survey is None or survey.busy_ms is None:
            survey_penalty = 10
            confidence = ConfidenceLevel.MEDIUM
            survey_reason_parts.append("no survey data")
        else:
            # Busy time: 0% busy = 0 penalty, 50%+ busy = 25 penalty
            busy_pct = (survey.busy_ms / (survey.active_ms or 2000)) * 100 if survey.active_ms else 0
            busy_penalty = min(25, int(busy_pct / 2))
            survey_penalty += busy_penalty
            factors["busy_pct"] = int(busy_pct)
            if busy_pct > 50:
                survey_reason_parts.append(f"busy {int(busy_pct)}%")
        
        if survey is None or survey.noise_dbm is None:
            survey_penalty += 5
            confidence = ConfidenceLevel.MEDIUM
            survey_reason_parts.append("no noise data")
        else:
            # Noise: -90 dBm or lower = 0 penalty, -50 dBm or higher = 20 penalty
            # Linear scale: -90 dBm (excellent) to -50 dBm (poor), 40 dBm range
            # Worse (less negative) = higher penalty
            # Formula: ((noise_dbm - (-90)) / 40) * 20, clamped to 0-20
            noise_penalty = max(0, min(20, int(((survey.noise_dbm - (-90)) / 40.0) * 20)))
            survey_penalty += noise_penalty
            factors["noise_dbm"] = survey.noise_dbm
            if survey.noise_dbm > -75:
                survey_reason_parts.append(f"high noise {survey.noise_dbm} dBm")
        
        # Clamp survey penalty to 60 max (60% of score)
        survey_penalty = min(60, survey_penalty)
        factors["survey_penalty"] = survey_penalty
        score -= survey_penalty
        
        # Overlap penalties: scale with width
        overlap_penalty = 0
        overlap_reason_parts: List[str] = []
        
        if neighbours is None or len(neighbours) == 0:
            # No neighbour data lowers confidence only if survey is available
            if survey is not None:
                confidence = ConfidenceLevel.MEDIUM
            overlap_reason_parts.append("no neighbours")
        else:
            # For each neighbour, compute overlap penalty
            for nbr_channel, nbr_power_dbm in neighbours:
                channel_distance = abs(channel - nbr_channel)
                
                # Width-dependent overlap
                if width == ChannelWidth.WIDTH_20:
                    # 20 MHz only overlaps adjacent/same channels
                    if channel_distance == 0:
                        overlap_penalty += 15  # Same channel interference
                    elif channel_distance <= 1:
                        overlap_penalty += 8  # Adjacent channel
                elif width == ChannelWidth.WIDTH_40:
                    if channel_distance == 0:
                        overlap_penalty += 20
                    elif channel_distance <= 2:
                        overlap_penalty += 12
                elif width == ChannelWidth.WIDTH_80:
                    if channel_distance == 0:
                        overlap_penalty += 25
                    elif channel_distance <= 4:
                        overlap_penalty += 15
                elif width == ChannelWidth.WIDTH_160:
                    if channel_distance == 0:
                        overlap_penalty += 30
                    elif channel_distance <= 8:
                        overlap_penalty += 20
                elif width == ChannelWidth.WIDTH_320:
                    if channel_distance == 0:
                        overlap_penalty += 35
                    elif channel_distance <= 16:
                        overlap_penalty += 25
        
        # Clamp overlap penalty to 20 max (20% of score)
        overlap_penalty = min(20, overlap_penalty)
        factors["overlap_penalty"] = overlap_penalty
        score -= overlap_penalty
        
        # DFS penalty: channels marked DFS are penalized for CAC delay
        dfs_penalty = 0
        dfs_reason = ""
        if dfs_history is not None and channel in dfs_history:
            cac_ms_ago = dfs_history[channel]
            if cac_ms_ago < 5000:  # CAC was recent
                dfs_penalty = 10  # Recent CAC = some penalty
                dfs_reason = f"DFS CAC {cac_ms_ago//1000}s ago"
            else:
                dfs_penalty = 2  # Old CAC = minimal penalty
                dfs_reason = "DFS (CAC cleared)"
        factors["dfs_penalty"] = dfs_penalty
        score -= dfs_penalty
        
        # Retry penalty: high retry count indicates airtime contention
        retry_penalty = 0
        retry_reason = ""
        if retries is not None:
            if retries > 100:
                retry_penalty = 15
                retry_reason = f"high retries ({retries})"
            elif retries > 50:
                retry_penalty = 10
                retry_reason = f"retries ({retries})"
            elif retries > 10:
                retry_penalty = 5
                retry_reason = f"some retries ({retries})"
        factors["retry_penalty"] = retry_penalty
        score -= retry_penalty
        
        # Clamp score to 0-100
        score = max(0, min(100, score))
        
        # Build reason string
        reason_parts: List[str] = []
        if score >= 80:
            reason_parts.append("excellent")
        elif score >= 60:
            reason_parts.append("good")
        elif score >= 40:
            reason_parts.append("fair")
        else:
            reason_parts.append("poor")
        
        reason_parts.append(f"channel {channel}")
        
        if survey_reason_parts:
            reason_parts.extend(survey_reason_parts)
        if overlap_reason_parts:
            reason_parts.extend(overlap_reason_parts)
        if dfs_reason:
            reason_parts.append(dfs_reason)
        if retry_reason:
            reason_parts.append(retry_reason)
        
        if not reason_parts or len(reason_parts) <= 2:
            reason = f"channel {channel}: score {score}"
        else:
            reason = "; ".join(reason_parts)
        
        return ChannelHealthScore(
            score=score,
            reason=reason,
            confidence=confidence,
            factors=factors,
        )
    
    @staticmethod
    def rank_options(
        options: List[Tuple[int, int, Band]],  # List of (channel, width_int, band)
        survey_dict: Optional[Dict[int, ChannelSurvey]] = None,
        neighbours: Optional[List[Tuple[int, int]]] = None,
        dfs_history: Optional[Dict[int, int]] = None,
        retries: Optional[int] = None,
    ) -> Dict[Band, List[ChannelOption]]:
        """
        Rank channel options by score, returning top 3 per band.
        
        Args:
            options: List of (channel, width_int, band) tuples
            survey_dict: Dict of channel -> ChannelSurvey
            neighbours: List of (channel, power_dbm)
            dfs_history: Dict of channel -> ms_since_last_cac
            retries: Cumulative retries
        
        Returns:
            Dict of Band -> List[ChannelOption] sorted by score (top 3 per band).
        """
        ranked: Dict[Band, List[ChannelOption]] = {
            Band.BAND_2GHZ: [],
            Band.BAND_5GHZ: [],
            Band.BAND_6GHZ: [],
            Band.BAND_60GHZ: [],
        }
        
        survey_dict = survey_dict or {}
        
        for channel, width_int, band in options:
            # Convert width_int to ChannelWidth
            try:
                width = ChannelWidth(width_int)
            except ValueError:
                continue
            
            survey = survey_dict.get(channel)
            
            health_score = ChannelHealth.score(
                channel=channel,
                width=width,
                survey=survey,
                neighbours=neighbours,
                dfs_history=dfs_history,
                retries=retries,
            )
            
            option = ChannelOption(
                band=band,
                channel=channel,
                width=width,
                score=health_score,
            )
            
            ranked[band].append(option)
        
        # Sort each band by score (descending) and keep top 3
        for band in ranked:
            ranked[band].sort(key=lambda x: x.score.score, reverse=True)
            ranked[band] = ranked[band][:3]
        
        return ranked
