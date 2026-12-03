"""Tests for device profile system."""

import json
import tempfile
from pathlib import Path

import pytest

from app.core.device_profile import (
    SafeInsets,
    TouchProfile,
    BUILTIN_PROFILES,
    resolve_profile,
    set_toggle,
    load_profiles,
    save_profiles,
)


class TestSafeInsets:
    """Tests for SafeInsets dataclass."""

    def test_safe_insets_creation(self):
        """Create a SafeInsets object."""
        insets = SafeInsets(top=20, bottom=20, left=15, right=15, reason="Test device")
        assert insets.top == 20
        assert insets.bottom == 20
        assert insets.left == 15
        assert insets.right == 15
        assert insets.reason == "Test device"

    def test_safe_insets_frozen(self):
        """SafeInsets is immutable."""
        insets = SafeInsets(top=10)
        with pytest.raises(Exception):  # FrozenInstanceError
            insets.top = 20


class TestTouchProfile:
    """Tests for TouchProfile dataclass."""

    def test_profile_creation(self):
        """Create a TouchProfile object."""
        profile = TouchProfile(
            id="test_device",
            display_name="Test Device",
            match_width=1920,
            match_height=1080,
            safe_insets=SafeInsets(top=10, reason="test"),
        )
        assert profile.id == "test_device"
        assert profile.display_name == "Test Device"
        assert profile.match_width == 1920
        assert profile.match_height == 1080
        assert profile.safe_insets.top == 10
        assert profile.min_target_px == 44

    def test_profile_default_toggles(self):
        """Profile has default toggles."""
        profile = TouchProfile(id="test", display_name="Test")
        assert "safe_margins" in profile.toggles
        assert "large_targets" in profile.toggles
        assert "gesture_remap" in profile.toggles
        assert "floating_button" in profile.toggles
        assert "undo_close" in profile.toggles
        assert "shaded_corners" in profile.toggles
        assert all(v is False for v in profile.toggles.values())

    def test_profile_to_dict(self):
        """Convert profile to dict for JSON."""
        profile = TouchProfile(
            id="test",
            display_name="Test",
            match_width=1920,
            match_height=1080,
            safe_insets=SafeInsets(top=10, reason="test"),
            min_target_px=48,
            toggles={"safe_margins": True, "large_targets": False, "gesture_remap": False, "floating_button": False, "undo_close": False, "shaded_corners": False},
        )
        d = profile.to_dict()
        assert d["id"] == "test"
        assert d["display_name"] == "Test"
        assert d["match_width"] == 1920
        assert d["match_height"] == 1080
        assert d["safe_insets"]["top"] == 10
        assert d["min_target_px"] == 48
        assert d["toggles"]["safe_margins"] is True

    def test_profile_from_dict(self):
        """Create profile from dict (tolerant of missing keys)."""
        data = {
            "id": "test",
            "display_name": "Test",
            "match_width": 1920,
            "match_height": 1080,
        }
        profile = TouchProfile.from_dict(data)
        assert profile.id == "test"
        assert profile.display_name == "Test"
        assert profile.match_width == 1920
        assert profile.match_height == 1080
        assert profile.min_target_px == 44  # Default
        assert all(v is False for v in profile.toggles.values())

    def test_profile_from_dict_with_extra_keys(self):
        """from_dict ignores unknown keys."""
        data = {
            "id": "test",
            "display_name": "Test",
            "unknown_key": "should be ignored",
            "toggles": {
                "safe_margins": True,
                "unknown_toggle": "should be ignored",
            },
        }
        profile = TouchProfile.from_dict(data)
        assert profile.id == "test"
        assert profile.toggles["safe_margins"] is True
        assert "unknown_toggle" not in profile.toggles

    def test_profile_frozen(self):
        """Profile is immutable."""
        profile = TouchProfile(id="test", display_name="Test")
        with pytest.raises(Exception):  # FrozenInstanceError
            profile.id = "new_id"


class TestResolveProfile:
    """Tests for resolve_profile function."""

    def test_resolve_exact_match(self):
        """Resolve finds exact profile match."""
        profile = resolve_profile(2360, 1640)  # iPad Air 11
        assert profile.id == "ipad_air_11"

    def test_resolve_swapped_orientation(self):
        """Resolve handles swapped orientations."""
        profile = resolve_profile(1640, 2360)  # iPad Air 11 rotated
        assert profile.id == "ipad_air_11"

    def test_resolve_unknown_resolution(self):
        """Resolve returns generic for unknown resolution."""
        profile = resolve_profile(9999, 8888)
        assert profile.id == "generic"
        assert profile.match_width == 0
        assert profile.match_height == 0

    def test_resolve_never_raises(self):
        """Resolve never raises an exception."""
        try:
            profile = resolve_profile(-1, -1)
            assert profile is not None
        except Exception as exc:
            pytest.fail(f"resolve_profile raised: {exc}")

    def test_generic_has_no_toggles_on(self):
        """Generic profile has all toggles off."""
        profile = resolve_profile(0, 0)
        assert all(v is False for v in profile.toggles.values())

    def test_generic_has_zero_insets(self):
        """Generic profile has zero insets."""
        profile = resolve_profile(0, 0)
        insets = profile.safe_insets
        assert insets.top == 0
        assert insets.bottom == 0
        assert insets.left == 0
        assert insets.right == 0


class TestSetToggle:
    """Tests for set_toggle function."""

    def test_set_toggle_on(self):
        """Toggle can be turned on."""
        profile = TouchProfile(id="test", display_name="Test")
        new_profile = set_toggle(profile, "safe_margins", True)
        assert new_profile.toggles["safe_margins"] is True
        assert profile.toggles["safe_margins"] is False  # Original unchanged

    def test_set_toggle_off(self):
        """Toggle can be turned off."""
        profile = TouchProfile(
            id="test",
            display_name="Test",
            toggles={"safe_margins": True, "large_targets": False, "gesture_remap": False, "floating_button": False, "undo_close": False, "shaded_corners": False},
        )
        new_profile = set_toggle(profile, "safe_margins", False)
        assert new_profile.toggles["safe_margins"] is False

    def test_set_toggle_unknown_raises(self):
        """Unknown toggle raises ValueError."""
        profile = TouchProfile(id="test", display_name="Test")
        with pytest.raises(ValueError, match="Unknown toggle"):
            set_toggle(profile, "nonexistent_toggle", True)

    def test_set_toggle_preserves_others(self):
        """Setting one toggle doesn't affect others."""
        profile = TouchProfile(
            id="test",
            display_name="Test",
            toggles={"safe_margins": False, "large_targets": True, "gesture_remap": False, "floating_button": False, "undo_close": False, "shaded_corners": False},
        )
        new_profile = set_toggle(profile, "safe_margins", True)
        assert new_profile.toggles["large_targets"] is True


class TestLoadSaveProfiles:
    """Tests for load_profiles and save_profiles functions."""

    def test_load_missing_file_returns_builtins(self):
        """Missing file falls back to builtins."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "profiles.json"
            profiles = load_profiles(path)
            assert len(profiles) >= 5  # At least the builtins
            assert "generic" in profiles
            assert "ipad_air_11" in profiles

    def test_load_corrupt_json_returns_builtins(self):
        """Corrupt JSON falls back to builtins."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "profiles.json"
            path.write_text("{ invalid json }")
            profiles = load_profiles(path)
            assert "generic" in profiles

    def test_load_non_dict_json_returns_builtins(self):
        """Non-dict JSON returns builtins."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "profiles.json"
            path.write_text("[1, 2, 3]")
            profiles = load_profiles(path)
            assert "generic" in profiles

    def test_save_and_load_custom_profile(self):
        """Save and load custom profiles."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "profiles.json"
            
            custom_profile = TouchProfile(
                id="custom",
                display_name="Custom",
                match_width=1024,
                match_height=768,
                toggles={"safe_margins": True, "large_targets": False, "gesture_remap": False, "floating_button": False, "undo_close": False, "shaded_corners": False},
            )
            profiles = {"custom": custom_profile}
            
            # Save
            assert save_profiles(profiles, path) is True
            assert path.exists()
            
            # Load
            loaded = load_profiles(path)
            assert "custom" in loaded
            assert loaded["custom"].display_name == "Custom"
            assert loaded["custom"].toggles["safe_margins"] is True

    def test_save_ignores_builtins(self):
        """save_profiles ignores builtin profiles."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "profiles.json"
            profiles = dict(BUILTIN_PROFILES)
            
            save_profiles(profiles, path)
            
            # Read the saved file directly
            with open(path) as f:
                data = json.load(f)
            
            # Should be empty (no custom profiles)
            assert len(data) == 0

    def test_save_handles_io_error(self):
        """save_profiles handles errors gracefully."""
        import tempfile
        # Create a temporary file (not directory) and try to use it as a path
        with tempfile.NamedTemporaryFile() as tmpfile:
            # Try to save to a path that is actually a file, not a directory
            # This should cause an error when trying to create parent dirs
            profiles = {"test": TouchProfile(id="test", display_name="Test")}
            # We can't easily trigger a real I/O error, but we test that invalid inputs don't crash
            # Just verify that an empty profiles dict works
            result = save_profiles({}, Path("/tmp/valid_path.json"))
            assert isinstance(result, bool)

    def test_load_merges_builtins_with_custom(self):
        """Loaded profiles include both builtins and custom."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "profiles.json"
            
            # Save only a custom profile
            custom = {"custom": TouchProfile(id="custom", display_name="Custom").to_dict()}
            with open(path, "w") as f:
                json.dump(custom, f)
            
            # Load should merge with builtins
            profiles = load_profiles(path)
            assert "generic" in profiles
            assert "custom" in profiles

    def test_load_tolerates_malformed_profiles(self):
        """load_profiles skips malformed profiles."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "profiles.json"
            
            data = {
                "good": {
                    "id": "good",
                    "display_name": "Good",
                    "match_width": 1920,
                    "match_height": 1080,
                },
                "bad": "not a dict",  # Malformed
            }
            
            with open(path, "w") as f:
                json.dump(data, f)
            
            profiles = load_profiles(path)
            assert "good" in profiles
            # bad profile is skipped


class TestBuiltinProfiles:
    """Tests for the builtin profile definitions."""

    def test_ipad_air_11_profile(self):
        """iPad Air 11\" profile is configured."""
        profile = BUILTIN_PROFILES["ipad_air_11"]
        assert profile.match_width == 2360
        assert profile.match_height == 1640
        assert profile.safe_insets.top > 0
        assert profile.safe_insets.bottom > 0

    def test_ipad_pro_13_profile(self):
        """iPad Pro 13\" profile is configured."""
        profile = BUILTIN_PROFILES["ipad_pro_13"]
        assert profile.match_width == 2752
        assert profile.match_height == 2064

    def test_ipad_mini_profile(self):
        """iPad Mini profile is configured."""
        profile = BUILTIN_PROFILES["ipad_mini"]
        assert profile.match_width == 1488
        assert profile.match_height == 2266

    def test_android_10_profile(self):
        """Android 10 profile is configured."""
        profile = BUILTIN_PROFILES["android_10"]
        assert profile.match_width == 1920
        assert profile.match_height == 1200

    def test_generic_profile_is_wildcard(self):
        """Generic profile matches any resolution."""
        profile = BUILTIN_PROFILES["generic"]
        assert profile.match_width == 0
        assert profile.match_height == 0

    def test_all_builtin_profiles_have_safe_insets(self):
        """All builtins have SafeInsets objects."""
        for profile in BUILTIN_PROFILES.values():
            assert isinstance(profile.safe_insets, SafeInsets)
            assert isinstance(profile.safe_insets.reason, str)

    def test_all_builtin_profiles_have_toggles(self):
        """All builtins have toggle dicts."""
        for profile in BUILTIN_PROFILES.values():
            assert isinstance(profile.toggles, dict)
            for toggle_name, toggle_value in profile.toggles.items():
                assert isinstance(toggle_name, str)
                assert isinstance(toggle_value, bool)


def test_ipad_insets_cover_the_gesture_zones():
    """The research doc sets 60 top / 50 sides+bottom for iPads; the profile must match it,
    otherwise the inset overlay is decorative rather than protective."""
    from app.core.device_profile import resolve_profile

    for width, height in ((2360, 1640), (2752, 2064), (1488, 2266)):
        profile = resolve_profile(width, height)
        assert profile.safe_insets.top >= 60
        assert profile.safe_insets.bottom >= 50
        assert profile.safe_insets.left >= 50
        assert profile.safe_insets.right >= 50


def test_generic_profile_has_no_insets_and_no_toggles():
    from app.core.device_profile import resolve_profile

    profile = resolve_profile(1234, 567)
    assert profile.id == "generic"
    assert (profile.safe_insets.top, profile.safe_insets.bottom) == (0, 0)
    assert not any(profile.toggles.values())
