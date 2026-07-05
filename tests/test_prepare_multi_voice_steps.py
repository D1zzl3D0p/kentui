"""Unit tests for the pure step functions extracted from _prepare_multi_voice.

These functions carry no side effects: they resolve parameters and produce
new job_kwargs / call-kwargs values. The orchestrating _prepare_multi_voice
threads them together and performs the actual IO (prompts, scans).
"""

from __future__ import annotations

from types import SimpleNamespace

from kentui.cli.job_execution import (
    MultiVoiceParams,
    as_single_voice,
    assignment_source,
    attribution_only_kwargs,
    fast_scan_kwargs,
    full_analysis_kwargs,
    resolve_multi_voice_params,
    with_annotated_path,
    with_simple_voices,
    with_speaker_voices,
    with_voice_assignment_mode,
)


def _app_config(**overrides):
    base = dict(
        nlp_provider="ollama",
        nlp_model="llama3.2",
        nlp_openrouter_attribution_concurrency=4,
        nlp_openrouter_discovery_concurrency=4,
        nlp_attribution_max_quotes_per_call=0,
        nlp_attribution_review_confidence=False,
        nlp_review_model="",
    )
    base.update(overrides)
    return SimpleNamespace(**base)


class TestResolveMultiVoiceParams:
    def test_defaults_from_app_config(self):
        params = resolve_multi_voice_params({}, _app_config())
        assert isinstance(params, MultiVoiceParams)
        assert params.nlp_provider == "ollama"
        assert params.nlp_model == "llama3.2"
        assert params.discovery_method == "auto"
        # attribution provider/model fall back to nlp provider/model
        assert params.attribution_provider == "ollama"
        assert params.attribution_model == "llama3.2"
        assert params.openrouter_attribution_concurrency == 4
        assert params.openrouter_discovery_concurrency == 4
        assert params.narrator_voice == "alba"
        assert params.advanced_attribution_active is False

    def test_job_kwargs_override_config(self):
        job_kwargs = {
            "job_nlp_provider": "litellm",
            "job_nlp_model": "gpt-4.1-mini",
            "job_character_discovery_method": "booknlp",
            "job_attribution_provider": "anthropic",
            "job_attribution_model": "claude-sonnet-4",
            "job_openrouter_attribution_concurrency": 11,
            "job_openrouter_discovery_concurrency": 13,
            "job_attribution_max_quotes_per_call": 20,
            "job_attribution_review_confidence": True,
            "job_attribution_review_model": "reviewer",
            "series_slug": "the-books",
            "voice": "cosette",
        }
        params = resolve_multi_voice_params(job_kwargs, _app_config())
        assert params.nlp_provider == "litellm"
        assert params.nlp_model == "gpt-4.1-mini"
        assert params.discovery_method == "booknlp"
        assert params.attribution_provider == "anthropic"
        assert params.attribution_model == "claude-sonnet-4"
        assert params.openrouter_attribution_concurrency == 11
        assert params.openrouter_discovery_concurrency == 13
        assert params.attribution_max_quotes_per_call == 20
        assert params.attribution_review_confidence is True
        assert params.review_model == "reviewer"
        assert params.series_slug == "the-books"
        assert params.narrator_voice == "cosette"
        assert params.advanced_attribution_active is True

    def test_attribution_falls_back_to_nlp(self):
        params = resolve_multi_voice_params(
            {"job_nlp_provider": "openai", "job_nlp_model": "gpt-4o"},
            _app_config(),
        )
        assert params.attribution_provider == "openai"
        assert params.attribution_model == "gpt-4o"


class TestJobKwargsTransforms:
    def test_with_voice_assignment_mode_is_pure(self):
        original = {"a": 1}
        updated = with_voice_assignment_mode(original, "simple")
        assert updated["voice_assignment_mode"] == "simple"
        assert "voice_assignment_mode" not in original

    def test_with_simple_voices(self):
        updated = with_simple_voices({}, "jean", "cosette")
        assert updated == {"simple_male_voice": "jean", "simple_female_voice": "cosette"}

    def test_with_speaker_voices(self):
        original = {"x": 1}
        updated = with_speaker_voices(original, {"Alice": "cosette"})
        assert updated["speaker_voices"] == {"Alice": "cosette"}
        assert "speaker_voices" not in original

    def test_with_annotated_path_stringifies(self, tmp_path):
        p = tmp_path / "cache.json"
        updated = with_annotated_path({}, p)
        assert updated["annotated_chapters_path"] == str(p)

    def test_as_single_voice_drops_speaker_voices(self):
        updated = as_single_voice({"narration_mode": "multi", "speaker_voices": {"A": "b"}})
        assert updated["narration_mode"] == "single"
        assert "speaker_voices" not in updated

    def test_assignment_source_prefers_attributed(self):
        assert assignment_source("attr", "scan") == "attr"
        assert assignment_source(None, "scan") == "scan"


class TestCallKwargBuilders:
    def test_fast_scan_kwargs(self):
        params = resolve_multi_voice_params(
            {
                "job_nlp_provider": "litellm",
                "job_character_discovery_method": "booknlp",
                "job_openrouter_discovery_concurrency": 13,
                "series_slug": "s",
            },
            _app_config(),
        )
        kw = fast_scan_kwargs(params)
        assert kw == {
            "nlp_provider": "litellm",
            "series_slug": "s",
            "discovery_method": "booknlp",
            "openrouter_discovery_concurrency": 13,
        }

    def test_attribution_only_kwargs(self):
        params = resolve_multi_voice_params(
            {
                "job_attribution_provider": "anthropic",
                "job_attribution_model": "claude-sonnet-4",
                "job_openrouter_attribution_concurrency": 11,
                "job_attribution_max_quotes_per_call": 20,
                "job_attribution_review_confidence": True,
                "job_attribution_review_model": "reviewer",
            },
            _app_config(),
        )
        kw = attribution_only_kwargs(params)
        assert kw["nlp_provider"] == "ollama"
        assert kw["attribution_provider"] == "anthropic"
        assert kw["attribution_model"] == "claude-sonnet-4"
        assert kw["openrouter_attribution_concurrency"] == 11
        assert kw["attribution_max_quotes_per_call"] == 20
        assert kw["attribution_review_confidence"] is True
        assert kw["review_model"] == "reviewer"
        assert "use_cache" not in kw

    def test_full_analysis_kwargs(self):
        params = resolve_multi_voice_params(
            {"job_openrouter_discovery_concurrency": 6},
            _app_config(),
        )
        kw = full_analysis_kwargs(params)
        assert kw["openrouter_discovery_concurrency"] == 6
        assert kw["discovery_method"] == "auto"
        assert kw["series_slug"] is None
        assert "use_cache" not in kw
