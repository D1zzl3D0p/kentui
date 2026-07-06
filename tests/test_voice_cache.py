"""Tests for wizard-session voice-list cache in voice_selection module."""

from __future__ import annotations

from unittest.mock import MagicMock, patch, call


def _make_voice(vid: str, gender: str = "Male"):
    v = MagicMock()
    v.voice_id = vid
    v.gender = gender
    return v


class TestSessionVoiceCacheMiss:
    """First call to get_all() must hit the API exactly once."""

    def test_first_call_invokes_list_voices(self):
        import kentui.cli.voice_selection as vs

        vs.invalidate_voice_cache()

        fake_voices = [_make_voice("alba"), _make_voice("cori", "Female")]

        with patch("kentui.cli.voice_selection.kenkui") as mock_kenkui:
            mock_kenkui.list_voices.return_value = fake_voices

            result = vs._SessionVoiceCache.get_all()

        assert result == fake_voices
        mock_kenkui.list_voices.assert_called_once_with()


class TestSessionVoiceCacheHit:
    """Second call to get_all() must not call the API again."""

    def test_second_call_uses_cache(self):
        import kentui.cli.voice_selection as vs

        vs.invalidate_voice_cache()

        fake_voices = [_make_voice("alba"), _make_voice("cori", "Female")]

        with patch("kentui.cli.voice_selection.kenkui") as mock_kenkui:
            mock_kenkui.list_voices.return_value = fake_voices

            first = vs._SessionVoiceCache.get_all()
            second = vs._SessionVoiceCache.get_all()

        assert first is second
        mock_kenkui.list_voices.assert_called_once_with()

    def test_returns_same_list_object(self):
        import kentui.cli.voice_selection as vs

        vs.invalidate_voice_cache()

        fake_voices = [_make_voice("alba")]

        with patch("kentui.cli.voice_selection.kenkui") as mock_kenkui:
            mock_kenkui.list_voices.return_value = fake_voices

            first = vs._SessionVoiceCache.get_all()
            second = vs._SessionVoiceCache.get_all()

        assert first is second


class TestSessionVoiceCacheInvalidation:
    """After invalidate_voice_cache(), next get_all() must re-call the API."""

    def test_invalidate_causes_re_fetch(self):
        import kentui.cli.voice_selection as vs

        vs.invalidate_voice_cache()

        batch1 = [_make_voice("alba")]
        batch2 = [_make_voice("alba"), _make_voice("cori", "Female")]

        with patch("kentui.cli.voice_selection.kenkui") as mock_kenkui:
            mock_kenkui.list_voices.side_effect = [batch1, batch2]

            first = vs._SessionVoiceCache.get_all()
            vs.invalidate_voice_cache()
            second = vs._SessionVoiceCache.get_all()

        assert first == batch1
        assert second == batch2
        assert mock_kenkui.list_voices.call_count == 2

    def test_invalidate_resets_to_none(self):
        import kentui.cli.voice_selection as vs

        vs.invalidate_voice_cache()

        with patch("kentui.cli.voice_selection.kenkui") as mock_kenkui:
            mock_kenkui.list_voices.return_value = [_make_voice("alba")]
            vs._SessionVoiceCache.get_all()

        vs.invalidate_voice_cache()
        assert vs._voice_cache is None


class TestGetByGender:
    """get_by_gender() must filter from cache without extra API calls."""

    def test_filters_male_voices(self):
        import kentui.cli.voice_selection as vs

        vs.invalidate_voice_cache()

        male = _make_voice("alba", "Male")
        female = _make_voice("cori", "Female")
        other = _make_voice("bot", "Other")

        with patch("kentui.cli.voice_selection.kenkui") as mock_kenkui:
            mock_kenkui.list_voices.return_value = [male, female, other]

            result = vs._SessionVoiceCache.get_by_gender("Male")

        assert result == [male]
        mock_kenkui.list_voices.assert_called_once_with()

    def test_filters_female_voices(self):
        import kentui.cli.voice_selection as vs

        vs.invalidate_voice_cache()

        male = _make_voice("alba", "Male")
        female = _make_voice("cori", "Female")

        with patch("kentui.cli.voice_selection.kenkui") as mock_kenkui:
            mock_kenkui.list_voices.return_value = [male, female]

            result = vs._SessionVoiceCache.get_by_gender("Female")

        assert result == [female]

    def test_get_by_gender_no_extra_api_call(self):
        import kentui.cli.voice_selection as vs

        vs.invalidate_voice_cache()

        voices = [_make_voice("alba", "Male"), _make_voice("cori", "Female")]

        with patch("kentui.cli.voice_selection.kenkui") as mock_kenkui:
            mock_kenkui.list_voices.return_value = voices

            # populate cache first
            vs._SessionVoiceCache.get_all()
            # then filter by gender — no additional API call
            vs._SessionVoiceCache.get_by_gender("Male")
            vs._SessionVoiceCache.get_by_gender("Female")

        mock_kenkui.list_voices.assert_called_once_with()

    def test_get_by_gender_case_insensitive(self):
        import kentui.cli.voice_selection as vs

        vs.invalidate_voice_cache()

        male = _make_voice("alba", "Male")

        with patch("kentui.cli.voice_selection.kenkui") as mock_kenkui:
            mock_kenkui.list_voices.return_value = [male]

            result_lower = vs._SessionVoiceCache.get_by_gender("male")
            result_upper = vs._SessionVoiceCache.get_by_gender("MALE")

        assert male in result_lower
        assert male in result_upper
