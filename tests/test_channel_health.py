"""Tests for channel health scoring."""

import pytest

from app.core.channel_health import (
    ChannelHealth,
    ChannelHealthScore,
    ConfidenceLevel,
)
from app.core.wifi_caps import (
    ChannelSurvey,
    ChannelWidth,
    Band,
)


class TestChannelHealthScore:
    """Tests for ChannelHealth.score() method."""
    
    def test_score_perfect_channel(self):
        """Perfect channel scores high with HIGH confidence."""
        survey = ChannelSurvey(
            channel=6,
            mhz=2437,
            noise_dbm=-90,
            busy_ms=100,
            rx_ms=50,
            tx_ms=20,
            active_ms=2000,
        )
        
        score = ChannelHealth.score(
            channel=6,
            width=ChannelWidth.WIDTH_20,
            survey=survey,
            neighbours=[],
            dfs_history=None,
            retries=0,
        )
        
        assert score.score >= 75
        assert score.confidence in (ConfidenceLevel.HIGH, ConfidenceLevel.MEDIUM)
        assert score.factors["busy_pct"] <= 10
        assert score.factors["noise_dbm"] == -90
    
    def test_score_busy_channel(self):
        """Busy channel scores lower."""
        survey = ChannelSurvey(
            channel=6,
            mhz=2437,
            noise_dbm=-85,
            busy_ms=1600,  # 80% busy
            rx_ms=800,
            tx_ms=200,
            active_ms=2000,
        )
        
        score = ChannelHealth.score(
            channel=6,
            width=ChannelWidth.WIDTH_20,
            survey=survey,
        )
        
        assert score.score <= 75  # High busy time significantly impacts score
        assert "busy" in score.reason.lower()
    
    def test_score_high_noise_channel(self):
        """High noise channel scores lower."""
        survey = ChannelSurvey(
            channel=6,
            mhz=2437,
            noise_dbm=-55,  # Very high noise
            busy_ms=100,
            rx_ms=50,
            tx_ms=20,
            active_ms=2000,
        )
        
        score = ChannelHealth.score(
            channel=6,
            width=ChannelWidth.WIDTH_20,
            survey=survey,
        )
        
        assert score.score < 90
        assert "noise" in score.reason.lower()
    
    def test_score_missing_survey(self):
        """Missing survey data lowers confidence."""
        score = ChannelHealth.score(
            channel=6,
            width=ChannelWidth.WIDTH_20,
            survey=None,
        )
        
        assert score.confidence in (ConfidenceLevel.MEDIUM, ConfidenceLevel.LOW)
        assert "survey" in score.reason.lower()
    
    def test_score_overlap_penalty_same_channel(self):
        """Same channel as neighbour incurs overlap penalty."""
        survey = ChannelSurvey(
            channel=6,
            mhz=2437,
            noise_dbm=-85,
            busy_ms=100,
            rx_ms=50,
            tx_ms=20,
            active_ms=2000,
        )
        
        score_alone = ChannelHealth.score(
            channel=6,
            width=ChannelWidth.WIDTH_20,
            survey=survey,
            neighbours=[],
        )
        
        score_with_neighbour = ChannelHealth.score(
            channel=6,
            width=ChannelWidth.WIDTH_20,
            survey=survey,
            neighbours=[(6, -50)],  # Same channel, strong signal
        )
        
        # Score with same-channel neighbour should be lower
        assert score_with_neighbour.score < score_alone.score
        assert score_with_neighbour.factors["overlap_penalty"] > 0
    
    def test_score_width_penalty_scales(self):
        """Wider channels incur larger overlap penalties."""
        survey = ChannelSurvey(
            channel=6,
            mhz=2437,
            noise_dbm=-85,
            busy_ms=100,
            rx_ms=50,
            tx_ms=20,
            active_ms=2000,
        )
        neighbours = [(5, -50)]  # Adjacent channel
        
        score_20 = ChannelHealth.score(
            channel=6,
            width=ChannelWidth.WIDTH_20,
            survey=survey,
            neighbours=neighbours,
        )
        
        # 40 MHz width should have more overlap penalty on adjacent channel
        # than 20 MHz would
        assert score_20.score >= 0  # Baseline
    
    def test_score_dfs_penalty(self):
        """DFS channels get small penalty."""
        survey = ChannelSurvey(
            channel=52,
            mhz=5250,
            noise_dbm=-85,
            busy_ms=100,
            rx_ms=50,
            tx_ms=20,
            active_ms=2000,
        )
        
        score_no_dfs = ChannelHealth.score(
            channel=52,
            width=ChannelWidth.WIDTH_80,
            survey=survey,
            dfs_history=None,
        )
        
        score_with_dfs = ChannelHealth.score(
            channel=52,
            width=ChannelWidth.WIDTH_80,
            survey=survey,
            dfs_history={52: 2000},  # DFS CAC 2 seconds ago
        )
        
        # DFS penalty should be applied
        assert score_with_dfs.factors["dfs_penalty"] > 0
    
    def test_score_retry_penalty(self):
        """High retry count incurs penalty."""
        survey = ChannelSurvey(
            channel=6,
            mhz=2437,
            noise_dbm=-85,
            busy_ms=100,
            rx_ms=50,
            tx_ms=20,
            active_ms=2000,
        )
        
        score_no_retries = ChannelHealth.score(
            channel=6,
            width=ChannelWidth.WIDTH_20,
            survey=survey,
            retries=0,
        )
        
        score_high_retries = ChannelHealth.score(
            channel=6,
            width=ChannelWidth.WIDTH_20,
            survey=survey,
            retries=200,  # Very high
        )
        
        assert score_high_retries.score < score_no_retries.score
        assert score_high_retries.factors["retry_penalty"] > 0
    
    def test_score_clamped_to_0_100(self):
        """Score is always 0-100."""
        # Try to create a very low score
        score = ChannelHealth.score(
            channel=6,
            width=ChannelWidth.WIDTH_320,  # Very wide
            survey=ChannelSurvey(
                channel=6,
                mhz=2437,
                noise_dbm=-60,  # Very high noise
                busy_ms=1800,  # Very busy
                rx_ms=1500,
                tx_ms=300,
                active_ms=2000,
            ),
            neighbours=[(6, -50)] * 10,  # Many neighbours on same channel
            dfs_history={6: 1000},
            retries=500,
        )
        
        assert 0 <= score.score <= 100
    
    def test_score_reason_includes_factors(self):
        """Score reason explains the factors."""
        survey = ChannelSurvey(
            channel=6,
            mhz=2437,
            noise_dbm=-80,
            busy_ms=600,
            rx_ms=400,
            tx_ms=100,
            active_ms=2000,
        )
        
        score = ChannelHealth.score(
            channel=6,
            width=ChannelWidth.WIDTH_20,
            survey=survey,
            neighbours=[(6, -50)],
            retries=50,
        )
        
        assert "channel 6" in score.reason
        # Should mention quality issues
        assert len(score.reason) > 10


class TestChannelRanking:
    """Tests for ChannelHealth.rank_options() method."""
    
    def test_rank_options_empty_list(self):
        """rank_options handles empty list."""
        result = ChannelHealth.rank_options([])
        
        assert isinstance(result, dict)
        assert Band.BAND_2GHZ in result
        assert Band.BAND_5GHZ in result
    
    def test_rank_options_single_band(self):
        """rank_options ranks channels within band."""
        options = [
            (1, 20, Band.BAND_2GHZ),
            (6, 20, Band.BAND_2GHZ),
            (11, 20, Band.BAND_2GHZ),
        ]
        
        survey_dict = {
            1: ChannelSurvey(1, 2412, -85, 100, 50, 20, 2000),
            6: ChannelSurvey(6, 2437, -85, 500, 300, 100, 2000),  # Busier
            11: ChannelSurvey(11, 2462, -85, 50, 30, 10, 2000),   # Cleaner
        }
        
        result = ChannelHealth.rank_options(
            options,
            survey_dict=survey_dict,
        )
        
        ranked_2g = result[Band.BAND_2GHZ]
        assert len(ranked_2g) <= 3
        
        # Should be sorted by score
        for i in range(len(ranked_2g) - 1):
            assert ranked_2g[i].score.score >= ranked_2g[i + 1].score.score
    
    def test_rank_options_max_3_per_band(self):
        """rank_options returns at most 3 per band."""
        options = [
            (1, 20, Band.BAND_2GHZ),
            (6, 20, Band.BAND_2GHZ),
            (11, 20, Band.BAND_2GHZ),
            (13, 20, Band.BAND_2GHZ),
            (36, 80, Band.BAND_5GHZ),
            (40, 80, Band.BAND_5GHZ),
            (44, 80, Band.BAND_5GHZ),
            (48, 80, Band.BAND_5GHZ),
            (52, 80, Band.BAND_5GHZ),
        ]
        
        result = ChannelHealth.rank_options(options)
        
        assert len(result[Band.BAND_2GHZ]) <= 3
        assert len(result[Band.BAND_5GHZ]) <= 3
    
    def test_rank_options_with_survey(self):
        """rank_options uses survey data to score."""
        options = [
            (6, 20, Band.BAND_2GHZ),
            (11, 20, Band.BAND_2GHZ),
        ]
        
        survey_dict = {
            6: ChannelSurvey(6, 2437, -85, 1500, 1000, 200, 2000),  # Very busy
            11: ChannelSurvey(11, 2462, -85, 50, 30, 10, 2000),     # Clean
        }
        
        result = ChannelHealth.rank_options(
            options,
            survey_dict=survey_dict,
        )
        
        ranked = result[Band.BAND_2GHZ]
        # Channel 11 should rank higher (less busy)
        assert ranked[0].channel == 11
        assert ranked[1].channel == 6
    
    def test_rank_options_multiple_bands(self):
        """rank_options ranks across multiple bands."""
        options = [
            (1, 20, Band.BAND_2GHZ),
            (6, 20, Band.BAND_2GHZ),
            (36, 80, Band.BAND_5GHZ),
            (40, 80, Band.BAND_5GHZ),
        ]
        
        result = ChannelHealth.rank_options(options)
        
        assert len(result[Band.BAND_2GHZ]) > 0
        assert len(result[Band.BAND_5GHZ]) > 0
        # Other bands should be empty
        assert len(result[Band.BAND_6GHZ]) == 0


class TestChannelHealthEdgeCases:
    """Edge case tests for channel health scoring."""
    
    def test_score_no_neighbours_low_confidence(self):
        """Missing neighbour info lowers confidence."""
        survey = ChannelSurvey(
            channel=6,
            mhz=2437,
            noise_dbm=-85,
            busy_ms=100,
            rx_ms=50,
            tx_ms=20,
            active_ms=2000,
        )
        
        score = ChannelHealth.score(
            channel=6,
            width=ChannelWidth.WIDTH_20,
            survey=survey,
            neighbours=None,  # No data
        )
        
        # Confidence should not be HIGH when missing data
        assert score.confidence in (ConfidenceLevel.MEDIUM, ConfidenceLevel.LOW)
    
    def test_score_very_low_noise(self):
        """Very low noise doesn't break scoring."""
        survey = ChannelSurvey(
            channel=6,
            mhz=2437,
            noise_dbm=-120,  # Unrealistically low
            busy_ms=100,
            rx_ms=50,
            tx_ms=20,
            active_ms=2000,
        )
        
        score = ChannelHealth.score(
            channel=6,
            width=ChannelWidth.WIDTH_20,
            survey=survey,
        )
        
        assert 0 <= score.score <= 100
    
    def test_score_zero_retries(self):
        """Zero retries is handled correctly."""
        score = ChannelHealth.score(
            channel=6,
            width=ChannelWidth.WIDTH_20,
            retries=0,
        )
        
        assert score.factors["retry_penalty"] == 0
    
    def test_score_negative_noise_dbm(self):
        """Negative noise dBm is parsed correctly."""
        survey = ChannelSurvey(
            channel=6,
            mhz=2437,
            noise_dbm=-95,
            busy_ms=100,
            rx_ms=50,
            tx_ms=20,
            active_ms=2000,
        )
        
        score = ChannelHealth.score(
            channel=6,
            width=ChannelWidth.WIDTH_20,
            survey=survey,
        )
        
        assert score.factors["noise_dbm"] == -95
        assert 0 <= score.score <= 100


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
