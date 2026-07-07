"""Tests for kentui.cli.add — _build_processing_config, _load_config, _run_job_with_progress."""

from __future__ import annotations

from argparse import Namespace
from types import SimpleNamespace
import sys
from unittest.mock import MagicMock, patch



# ---------------------------------------------------------------------------
# _load_config
# ---------------------------------------------------------------------------


class TestLoadConfig:
    def test_returns_app_config(self, default_app_config, fake_epub):
        from kentui.cli.add import _load_config

        with patch("kentui.kenkui_api.load_config", return_value=default_app_config):
            args = Namespace(config=None, output=None, apostrophe_mode=None)
            cfg = _load_config(args)

        assert cfg is default_app_config

    def test_output_override_updates_default_output_dir(self, default_app_config, tmp_path):
        from kentui.cli.add import _load_config

        with patch("kentui.kenkui_api.load_config", return_value=default_app_config):
            args = Namespace(config=None, output=str(tmp_path), apostrophe_mode=None)
            cfg = _load_config(args)

        assert cfg.default_output_dir == tmp_path

    def test_apostrophe_mode_override(self, default_app_config):
        from kentui.cli.add import _load_config
        from kenkui.utils import ApostropheMode

        with patch("kentui.kenkui_api.load_config", return_value=default_app_config):
            args = Namespace(config=None, output=None, apostrophe_mode="keep")
            cfg = _load_config(args)

        assert cfg.apostrophe_mode == ApostropheMode.KEEP

    def test_no_override_leaves_config_unchanged(self, default_app_config):
        from kentui.cli.add import _load_config

        with patch("kentui.kenkui_api.load_config", return_value=default_app_config) as mock_load:
            args = Namespace(config="myconfig", output=None, apostrophe_mode=None)
            _load_config(args)

        mock_load.assert_called_once_with("myconfig")


# ---------------------------------------------------------------------------
# CLI state output defaults
# ---------------------------------------------------------------------------


class TestOutputDefaults:
    def test_interactive_state_defaults_to_config_default_output_dir(
        self, fake_epub, tmp_path
    ):
        from kenkui.models import AppConfig
        from kentui.cli.state import init_confirmation_state, state_source

        configured_output = tmp_path / "configured-output"
        app_config = AppConfig(default_output_dir=configured_output)

        state = init_confirmation_state(fake_epub, app_config, {})

        assert state["output_dir"] == str(configured_output)
        assert state_source(state, "output_dir") == "config"

    def test_interactive_state_ignores_profile_output_dir(self, fake_epub, tmp_path):
        from kenkui.models import AppConfig
        from kentui.cli.state import init_confirmation_state, state_source

        state = init_confirmation_state(
            fake_epub,
            AppConfig(default_output_dir=tmp_path / "configured-output"),
            {"output_dir": str(tmp_path / "profile-output")},
        )

        assert state["output_dir"] == str(tmp_path / "configured-output")
        assert state_source(state, "output_dir") == "config"

    def test_cli_output_override_wins_over_profile_and_config(self, fake_epub, tmp_path):
        from kenkui.models import AppConfig
        from kentui.cli.state import init_confirmation_state, state_source

        cli_output = tmp_path / "cli-output"
        state = init_confirmation_state(
            fake_epub,
            AppConfig(default_output_dir=tmp_path / "configured-output"),
            {"output_dir": str(tmp_path / "profile-output")},
            cli_overrides={"output_dir": str(cli_output)},
        )

        assert state["output_dir"] == str(cli_output)
        assert state_source(state, "output_dir") == "CLI"

    def test_reset_output_location_returns_config_default_when_config_default_exists(
        self, fake_epub, tmp_path
    ):
        from kenkui.models import AppConfig
        from kentui.cli.state import reset_output_location, state_source

        state = {
            "_book_path": fake_epub,
            "output_dir": str(tmp_path / "custom-output"),
            "_sources": {"output_dir": "this job"},
        }
        configured_output = tmp_path / "configured-output"
        app_config = AppConfig(default_output_dir=configured_output)

        updated = reset_output_location(state, app_config)

        assert updated["output_dir"] == str(configured_output)
        assert state_source(updated, "output_dir") == "config"

    def test_headless_defaults_to_config_default_output_dir(
        self, fake_epub, tmp_path
    ):
        from kenkui.models import AppConfig
        from kentui.cli.state import build_headless_job_kwargs

        configured_output = tmp_path / "configured-output"
        app_config = AppConfig(default_output_dir=configured_output)
        args = Namespace(output=None, book=fake_epub, apostrophe_mode=None)

        kwargs = build_headless_job_kwargs(args, app_config)

        assert kwargs["output_path"] == str(configured_output)

    def test_headless_uses_cli_output_as_explicit_override(self, fake_epub, tmp_path):
        from kenkui.models import AppConfig
        from kentui.cli.state import build_headless_job_kwargs

        cli_output = tmp_path / "cli-output"
        app_config = AppConfig(default_output_dir=tmp_path / "configured-output")
        args = Namespace(output=str(cli_output), book=fake_epub, apostrophe_mode=None)

        kwargs = build_headless_job_kwargs(args, app_config)

        assert kwargs["output_path"] == str(cli_output.resolve())


class TestAttributionConcurrencyState:
    def test_state_defaults_to_config_openrouter_discovery_concurrency(self, fake_epub):
        from kenkui.models import AppConfig
        from kentui.cli.state import init_confirmation_state

        app_config = AppConfig(nlp_openrouter_discovery_concurrency=7)
        state = init_confirmation_state(fake_epub, app_config, {})

        assert state["job_openrouter_discovery_concurrency"] == 7

    def test_state_defaults_to_config_openrouter_concurrency(self, fake_epub):
        from kenkui.models import AppConfig
        from kentui.cli.state import init_confirmation_state

        app_config = AppConfig(nlp_openrouter_attribution_concurrency=9)
        state = init_confirmation_state(fake_epub, app_config, {})

        assert state["job_openrouter_attribution_concurrency"] == 9

    def test_profile_openrouter_concurrency_round_trips_to_job_kwargs(self, fake_epub):
        from kenkui.models import AppConfig
        from kentui.cli.state import (
            build_job_kwargs_from_state,
            confirmation_state_to_profile,
            init_confirmation_state,
        )

        state = init_confirmation_state(
            fake_epub,
            AppConfig(),
            {"job_openrouter_attribution_concurrency": 12},
        )
        profile = confirmation_state_to_profile(state)
        kwargs = build_job_kwargs_from_state(state)

        assert profile["job_openrouter_attribution_concurrency"] == 12
        assert kwargs["job_openrouter_attribution_concurrency"] == 12

    def test_profile_openrouter_discovery_concurrency_round_trips_to_job_kwargs(self, fake_epub):
        from kenkui.models import AppConfig
        from kentui.cli.state import (
            build_job_kwargs_from_state,
            confirmation_state_to_profile,
            init_confirmation_state,
        )

        state = init_confirmation_state(
            fake_epub,
            AppConfig(),
            {"job_openrouter_discovery_concurrency": 6},
        )
        profile = confirmation_state_to_profile(state)
        kwargs = build_job_kwargs_from_state(state)

        assert profile["job_openrouter_discovery_concurrency"] == 6
        assert kwargs["job_openrouter_discovery_concurrency"] == 6

    def test_advanced_attribution_state_defaults_are_safe(self, fake_epub):
        from kenkui.models import AppConfig
        from kentui.cli.state import init_confirmation_state

        app_config = AppConfig(
            nlp_attribution_max_quotes_per_call=20,
            nlp_attribution_review_confidence=True,
            nlp_review_model="reviewer",
        )
        state = init_confirmation_state(fake_epub, app_config, {})

        assert state["job_attribution_max_quotes_per_call"] == 0
        assert state["job_attribution_review_confidence"] is False
        assert state["job_attribution_review_model"] == ""

    def test_advanced_attribution_profile_round_trips_to_job_kwargs(self, fake_epub):
        from kenkui.models import AppConfig
        from kentui.cli.state import (
            build_job_kwargs_from_state,
            confirmation_state_to_profile,
            init_confirmation_state,
        )

        state = init_confirmation_state(
            fake_epub,
            AppConfig(),
            {
                "job_attribution_max_quotes_per_call": 12,
                "job_attribution_review_confidence": True,
                "job_attribution_review_model": "reviewer-small",
            },
        )
        profile = confirmation_state_to_profile(state)
        kwargs = build_job_kwargs_from_state(state)

        assert profile["job_attribution_max_quotes_per_call"] == 12
        assert profile["job_attribution_review_confidence"] is True
        assert profile["job_attribution_review_model"] == "reviewer-small"
        assert kwargs["job_attribution_max_quotes_per_call"] == 12
        assert kwargs["job_attribution_review_confidence"] is True
        assert kwargs["job_attribution_review_model"] == "reviewer-small"

    def test_series_profile_round_trips_to_job_kwargs(self, fake_epub, monkeypatch):
        from kenkui.models import AppConfig
        from kentui.cli.state import (
            build_job_kwargs_from_state,
            confirmation_state_to_profile,
            init_confirmation_state,
        )

        monkeypatch.setattr(
            "kentui.kenkui_api.load_local_series",
            lambda slug: SimpleNamespace(name="The Books", slug=slug),
        )

        state = init_confirmation_state(
            fake_epub,
            AppConfig(),
            {"series_slug": "the-books"},
        )
        profile = confirmation_state_to_profile(state)
        kwargs = build_job_kwargs_from_state(state)

        assert state["series_slug"] == "the-books"
        assert state["_series_manifest"].name == "The Books"
        assert profile["series_slug"] == "the-books"
        assert profile["series_name"] == "The Books"
        assert kwargs["series_slug"] == "the-books"

    def test_series_profile_preserves_unsaved_series_name(self, fake_epub, monkeypatch):
        from kenkui.models import AppConfig
        from kentui.cli.state import init_confirmation_state

        def missing_series(_slug):
            raise FileNotFoundError

        monkeypatch.setattr("kentui.kenkui_api.load_local_series", missing_series)

        state = init_confirmation_state(
            fake_epub,
            AppConfig(),
            {"series_slug": "new-series", "series_name": "New Series"},
        )

        assert state["series_slug"] == "new-series"
        assert state["_series_manifest"].name == "New Series"

    def test_step_characters_prompts_and_saves_openrouter_discovery_concurrency(self, fake_epub, monkeypatch):
        from kenkui.models import AppConfig
        from kentui.cli.add import _step_characters
        from kentui.cli.state import init_confirmation_state

        app_config = AppConfig(
            nlp_provider="openrouter",
            nlp_model="openai/gpt-4.1-mini",
            nlp_openrouter_discovery_concurrency=5,
        )
        state = init_confirmation_state(fake_epub, app_config, {})

        monkeypatch.setattr(
            "kentui.cli.nlp_configuration._prompt_nlp_backend",
            lambda app_config, default_execution_mode="local", **_kwargs: (
                "openrouter",
                default_execution_mode,
                "openai/gpt-4.1-mini",
            ),
        )
        monkeypatch.setitem(
            sys.modules,
            "InquirerPy",
            SimpleNamespace(
                inquirer=SimpleNamespace(
                    select=lambda **_kwargs: SimpleNamespace(value="llm"),
                    text=lambda **_kwargs: SimpleNamespace(value=11),
                )
            ),
        )
        monkeypatch.setitem(
            sys.modules,
            "InquirerPy.base.control",
            SimpleNamespace(Choice=lambda *args, **kwargs: SimpleNamespace(args=args, kwargs=kwargs)),
        )
        monkeypatch.setattr("kentui.cli.nlp_configuration._wizard_execute", lambda prompt: prompt.value)

        updated = _step_characters(state, app_config)

        assert updated["job_character_discovery_method"] == "llm"
        assert updated["job_openrouter_discovery_concurrency"] == 11


    def test_attribution_step_normal_mode_disables_advanced_options(self, fake_epub, monkeypatch):
        from kenkui.models import AppConfig
        from kentui.cli.add import _step_attribution
        from kentui.cli.state import init_confirmation_state

        app_config = AppConfig(
            nlp_provider="openrouter",
            nlp_model="openai/gpt-4.1-mini",
            nlp_openrouter_attribution_concurrency=9,
            nlp_attribution_max_quotes_per_call=20,
            nlp_attribution_review_confidence=True,
            nlp_review_model="reviewer",
        )
        state = init_confirmation_state(fake_epub, app_config, {})

        monkeypatch.setattr(
            "kentui.cli.nlp_configuration._prompt_nlp_backend",
            lambda app_config, default_execution_mode="local", **_kwargs: (
                "openrouter",
                default_execution_mode,
                "openai/gpt-4.1-mini",
            ),
        )
        monkeypatch.setattr(
            "kentui.cli.nlp_configuration._prompt_openrouter_attribution_concurrency",
            lambda app_config, current_value=None: current_value,
        )
        monkeypatch.setattr(
            "kentui.cli.nlp_configuration._prompt_attribution_review_model",
            lambda app_config, current_value=None, **_kwargs: current_value or "",
        )

        updated = _step_attribution(state, app_config)

        assert updated["job_openrouter_attribution_concurrency"] == 9
        assert updated["job_attribution_max_quotes_per_call"] == 0
        assert updated["job_attribution_review_confidence"] is False
        assert updated["job_attribution_review_model"] == ""

    def test_attribution_step_normal_mode_prompts_for_review_model(self, fake_epub, monkeypatch):
        from kenkui.models import AppConfig
        from kentui.cli.add import _step_attribution
        from kentui.cli.state import init_confirmation_state

        app_config = AppConfig(
            nlp_provider="openrouter",
            nlp_model="openai/gpt-4.1-mini",
            nlp_openrouter_attribution_concurrency=9,
            nlp_attribution_max_quotes_per_call=20,
            nlp_attribution_review_confidence=True,
            nlp_review_model="config-reviewer",
        )
        state = init_confirmation_state(fake_epub, app_config, {})

        monkeypatch.setattr(
            "kentui.cli.nlp_configuration._prompt_nlp_backend",
            lambda app_config, default_execution_mode="local", **_kwargs: (
                "openrouter",
                default_execution_mode,
                "openai/gpt-4.1-mini",
            ),
        )
        monkeypatch.setattr(
            "kentui.cli.nlp_configuration._prompt_openrouter_attribution_concurrency",
            lambda app_config, current_value=None: current_value,
        )
        monkeypatch.setattr(
            "kentui.cli.nlp_configuration._prompt_attribution_review_model",
            lambda app_config, current_value=None, **_kwargs: "job-reviewer",
        )

        updated = _step_attribution(state, app_config)

        assert updated["job_attribution_max_quotes_per_call"] == 0
        assert updated["job_attribution_review_confidence"] is False
        assert updated["job_attribution_review_model"] == "job-reviewer"


# ---------------------------------------------------------------------------
# _build_processing_config
# ---------------------------------------------------------------------------


def _make_job_kwargs(ebook_path, **overrides) -> dict:
    """Minimal valid job_kwargs for _build_processing_config."""
    base = {
        "ebook_path": str(ebook_path),
        "output_path": None,
        "voice": "alba",
        "chapter_selection": {"preset": "content-only", "included": []},
        "speaker_voices": {},
        "annotated_chapters_path": None,
        "chapter_voices": {},
    }
    base.update(overrides)
    return base


class TestBuildProcessingConfig:
    def test_basic_single_voice_job(self, default_app_config, fake_epub):
        from kentui.cli.add import _build_processing_config

        job_kwargs = _make_job_kwargs(fake_epub)
        cfg = _build_processing_config(job_kwargs, default_app_config)

        assert cfg.voice == "alba"
        assert cfg.ebook_path == fake_epub
        assert cfg.speaker_voices == {}
        assert cfg.annotated_chapters_path is None

    def test_voice_from_job_kwargs(self, default_app_config, fake_epub):
        from kentui.cli.add import _build_processing_config

        job_kwargs = _make_job_kwargs(fake_epub, voice="cosette")
        cfg = _build_processing_config(job_kwargs, default_app_config)

        assert cfg.voice == "cosette"

    def test_voice_falls_back_to_app_config_default(self, tmp_path):
        from kentui.cli.add import _build_processing_config
        from kenkui.models import AppConfig

        ebook = tmp_path / "book.epub"
        ebook.write_bytes(b"fake")
        app_config = AppConfig(default_voice="fantine")
        job_kwargs = _make_job_kwargs(ebook, voice=None)
        cfg = _build_processing_config(job_kwargs, app_config)

        assert cfg.voice == "fantine"

    def test_preset_chapter_filter_content_only(self, default_app_config, fake_epub):
        from kentui.cli.add import _build_processing_config

        job_kwargs = _make_job_kwargs(fake_epub, chapter_selection={"preset": "content-only", "included": []})
        cfg = _build_processing_config(job_kwargs, default_app_config)

        assert len(cfg.chapter_filters) == 1
        assert cfg.chapter_filters[0].type == "preset"
        assert cfg.chapter_filters[0].value == "content-only"


class TestAttributionRuntimeKwargs:
    def test_run_fast_scan_passes_openrouter_discovery_kwargs(self, fake_epub, monkeypatch):
        from kentui import kenkui_api
        from kentui.cli.add import _run_fast_scan

        result = MagicMock(characters=[])
        mock_scan = MagicMock(return_value=result)

        monkeypatch.setattr(kenkui_api, "list_cached_rosters", MagicMock(return_value=[]))
        monkeypatch.setattr(kenkui_api, "fast_scan", mock_scan)

        _run_fast_scan(
            fake_epub,
            "llama3.2",
            nlp_provider="openrouter",
            discovery_method="llm",
            openrouter_discovery_concurrency=6,
            use_cache=False,
        )

        assert mock_scan.call_args.kwargs["openrouter_discovery_concurrency"] == 6

    def test_run_full_analysis_passes_advanced_attribution_kwargs(self, fake_epub, tmp_path, monkeypatch):
        from kentui import kenkui_api
        from kentui.cli.add import _run_full_analysis

        cache_path = tmp_path / "attr.json"
        result = MagicMock(chapters=[])
        mock_full = MagicMock(return_value=result)
        mock_cache_path = MagicMock(return_value=cache_path)
        mock_cache_result = MagicMock(return_value=cache_path)

        monkeypatch.setattr(kenkui_api, "nlp_attribution_cache_path", mock_cache_path)
        monkeypatch.setattr(kenkui_api, "get_cached_nlp_result", MagicMock(return_value=None))
        monkeypatch.setattr(kenkui_api, "cache_nlp_result", mock_cache_result)
        monkeypatch.setattr(kenkui_api, "full_analysis", mock_full)

        _run_full_analysis(
            fake_epub,
            "llama3.2",
            attribution_provider="openrouter",
            attribution_model="gpt-4.1-mini",
            openrouter_discovery_concurrency=6,
            attribution_max_quotes_per_call=20,
            attribution_review_confidence=True,
            review_model="reviewer",
        )

        assert mock_full.call_args.kwargs["openrouter_discovery_concurrency"] == 6
        assert mock_full.call_args.kwargs["attribution_max_quotes_per_call"] == 20
        assert mock_full.call_args.kwargs["attribution_review_confidence"] is True
        assert mock_full.call_args.kwargs["review_model"] == "reviewer"
        assert mock_cache_path.call_args.args[1] == "openrouter"
        assert mock_cache_path.call_args.args[2] == "gpt-4.1-mini"
        assert mock_cache_result.call_args.kwargs["provider"] == "openrouter"
        assert mock_cache_result.call_args.kwargs["model"] == "gpt-4.1-mini"

    def test_run_attribution_only_passes_advanced_attribution_kwargs(
        self, fake_epub, monkeypatch
    ):
        from kentui import kenkui_api
        from kentui.cli.add import _run_attribution_only

        result = MagicMock(chapters=[])
        mock_attribute = MagicMock(return_value=result)
        cache_path = fake_epub.with_suffix(".json")
        cache_path.write_text("{}", encoding="utf-8")
        mock_cache = MagicMock(return_value=cache_path)
        mock_get = MagicMock(return_value=result)

        monkeypatch.setattr(kenkui_api, "load_chapters", MagicMock(return_value=[]))
        monkeypatch.setattr(kenkui_api, "attribute_only", mock_attribute)
        monkeypatch.setattr(kenkui_api, "cache_nlp_result", mock_cache)
        monkeypatch.setattr(kenkui_api, "get_cached_nlp_result", mock_get)

        result_obj, cache_path = _run_attribution_only(
            fake_epub,
            MagicMock(),
            {"chapter_selection": {"preset": "content-only", "included": []}},
            "llama3.2",
            attribution_provider="openrouter",
            attribution_model="gpt-4.1-mini",
            attribution_max_quotes_per_call=12,
            attribution_review_confidence=True,
            review_model="reviewer-small",
        )

        assert mock_attribute.call_args.kwargs["attribution_max_quotes_per_call"] == 12
        assert mock_attribute.call_args.kwargs["attribution_review_confidence"] is True
        assert mock_attribute.call_args.kwargs["review_model"] == "reviewer-small"
        assert mock_attribute.call_args.kwargs["attribution_model"] == "gpt-4.1-mini"
        assert mock_attribute.call_args.kwargs["use_cache"] is True
        assert mock_cache.call_args.kwargs["provider"] == "openrouter"
        assert mock_cache.call_args.kwargs["model"] == "gpt-4.1-mini"
        assert mock_get.call_args.kwargs["provider"] == "openrouter"
        assert mock_get.call_args.kwargs["model"] == "gpt-4.1-mini"
        assert result_obj == result
        assert cache_path == fake_epub.with_suffix(".json")

    def test_run_attribution_only_returns_no_path_when_cache_verification_fails(
        self, fake_epub, monkeypatch
    ):
        from kentui import kenkui_api
        from kentui.cli.add import _run_attribution_only

        result = MagicMock(chapters=[])

        monkeypatch.setattr(kenkui_api, "load_chapters", MagicMock(return_value=[]))
        monkeypatch.setattr(kenkui_api, "attribute_only", MagicMock(return_value=result))
        monkeypatch.setattr(
            kenkui_api,
            "cache_nlp_result",
            MagicMock(return_value=fake_epub.with_suffix(".json")),
        )
        monkeypatch.setattr(kenkui_api, "get_cached_nlp_result", MagicMock(return_value=None))

        result_obj, cache_path = _run_attribution_only(
            fake_epub,
            MagicMock(),
            {"chapter_selection": {"preset": "content-only", "included": []}},
            "llama3.2",
        )

        assert result_obj == result
        assert cache_path is None


class TestAutoAssignVoices:
    def test_advanced_assignment_uses_gender_pools_without_repeats_until_needed(
        self, monkeypatch
    ):
        from kentui import kenkui_api
        from kentui.cli import add, voice_selection

        voices = [
            SimpleNamespace(voice_id="narrator", gender="Female", pool_enabled=True),
            SimpleNamespace(voice_id="m1", gender="Male", pool_enabled=True),
            SimpleNamespace(voice_id="m2", gender="Male", pool_enabled=True),
            SimpleNamespace(voice_id="f1", gender="Female", pool_enabled=True),
            SimpleNamespace(voice_id="f2", gender="Female", pool_enabled=True),
        ]
        characters = [
            SimpleNamespace(character_id="top_male", gender_pronoun="he", quote_count=100),
            SimpleNamespace(character_id="second_male", gender_pronoun="he", quote_count=50),
            SimpleNamespace(character_id="third_male", gender_pronoun="he", quote_count=1),
            SimpleNamespace(character_id="top_female", gender_pronoun="she", quote_count=80),
            SimpleNamespace(character_id="second_female", gender_pronoun="she", quote_count=40),
        ]

        class StableSystemRandom:
            def shuffle(self, value):
                return None

        monkeypatch.setattr(kenkui_api, "list_voices", lambda: voices)
        monkeypatch.setattr(voice_selection.random, "SystemRandom", StableSystemRandom)

        assigned, conflicts = add._auto_assign_voices(characters, "narrator")

        assert conflicts == []
        assert assigned["top_male"] == "m1"
        assert assigned["second_male"] == "m2"
        assert assigned["third_male"] in {"m1", "m2"}
        assert assigned["top_female"] == "f1"
        assert assigned["second_female"] == "f2"

    def test_manual_chapter_selection_uses_index_filters(self, default_app_config, fake_epub):
        from kentui.cli.add import _build_processing_config

        job_kwargs = _make_job_kwargs(fake_epub, chapter_selection={
            "preset": "custom",
            "included": [0, 2, 5],
        })
        cfg = _build_processing_config(job_kwargs, default_app_config)

        assert all(f.type == "index" for f in cfg.chapter_filters)
        values = {f.value for f in cfg.chapter_filters}
        assert values == {"0", "2", "5"}

    def test_annotated_chapters_path_set(self, default_app_config, fake_epub, tmp_path):
        from kentui.cli.add import _build_processing_config

        cache_file = tmp_path / "nlp.json"
        cache_file.write_text("{}")
        job_kwargs = _make_job_kwargs(fake_epub, annotated_chapters_path=str(cache_file))
        cfg = _build_processing_config(job_kwargs, default_app_config)

        assert cfg.annotated_chapters_path == cache_file

    def test_speaker_voices_passed_through(self, default_app_config, fake_epub):
        from kentui.cli.add import _build_processing_config

        job_kwargs = _make_job_kwargs(fake_epub, speaker_voices={"Alice": "cosette", "Bob": "jean"})
        cfg = _build_processing_config(job_kwargs, default_app_config)

        assert cfg.speaker_voices == {"Alice": "cosette", "Bob": "jean"}

    def test_job_quality_overrides_app_config(self, fake_epub):
        from kentui.cli.add import _build_processing_config
        from kenkui.models import AppConfig

        app_config = AppConfig(pause_line_ms=800, temp=0.7)
        job_kwargs = _make_job_kwargs(fake_epub, job_pause_line_ms=1200, job_temp=0.9)
        cfg = _build_processing_config(job_kwargs, app_config)

        assert cfg.pause_line_ms == 1200
        assert cfg.temp == 0.9

    def test_apostrophe_mode_from_job_kwargs(self, default_app_config, fake_epub):
        from kentui.cli.add import _build_processing_config
        from kenkui.utils import ApostropheMode

        job_kwargs = _make_job_kwargs(fake_epub, job_apostrophe_mode="keep")
        cfg = _build_processing_config(job_kwargs, default_app_config)

        assert cfg.apostrophe_mode == ApostropheMode.KEEP

    def test_apostrophe_mode_defaults_to_expand_contractions(self, default_app_config, fake_epub):
        from kentui.cli.add import _build_processing_config
        from kenkui.utils import ApostropheMode

        job_kwargs = _make_job_kwargs(fake_epub)
        cfg = _build_processing_config(job_kwargs, default_app_config)

        assert cfg.apostrophe_mode == ApostropheMode.EXPAND_CONTRACTIONS

    def test_output_path_defaults_to_ebook_parent(self, default_app_config, fake_epub):
        from kentui.cli.add import _build_processing_config

        job_kwargs = _make_job_kwargs(fake_epub, output_path=None)
        cfg = _build_processing_config(job_kwargs, default_app_config)

        assert cfg.output_path == fake_epub.parent

    def test_explicit_output_path_used(self, default_app_config, fake_epub, tmp_path):
        from kentui.cli.add import _build_processing_config

        out_dir = tmp_path / "audiobooks"
        job_kwargs = _make_job_kwargs(fake_epub, output_path=str(out_dir))
        cfg = _build_processing_config(job_kwargs, default_app_config)

        assert cfg.output_path == out_dir


# ---------------------------------------------------------------------------
# _run_job_with_progress
# ---------------------------------------------------------------------------


class TestRunJobWithProgress:
    def _make_config(self, fake_epub):
        config = MagicMock()
        config.output_path = fake_epub.parent
        return config

    def test_returns_0_on_success(self, fake_epub):
        from kentui.cli.add import _run_job_with_progress

        config = self._make_config(fake_epub)

        with patch("kentui.kenkui_api.run_job", return_value=True) as mock_run:
            result = _run_job_with_progress(config)

        assert result == 0
        mock_run.assert_called_once()

    def test_returns_1_on_failure(self, fake_epub):
        from kentui.cli.add import _run_job_with_progress

        config = self._make_config(fake_epub)

        with patch("kentui.kenkui_api.run_job", return_value=False):
            result = _run_job_with_progress(config)

        assert result == 1

    def test_returns_1_on_exception(self, fake_epub):
        from kentui.cli.add import _run_job_with_progress

        config = self._make_config(fake_epub)

        with patch("kentui.kenkui_api.run_job", side_effect=RuntimeError("TTS failed")):
            result = _run_job_with_progress(config)

        assert result == 1


# ---------------------------------------------------------------------------
# cmd_add — headless mode
# ---------------------------------------------------------------------------


class TestCmdAddHeadless:
    def test_headless_runs_job_and_returns_exit_code(self, tmp_path, default_app_config):
        from kentui.cli.add import cmd_add

        ebook = tmp_path / "book.epub"
        ebook.write_bytes(b"fake")
        args = Namespace(config="myconfig", output=None, apostrophe_mode=None, book=ebook)

        with (
            patch("kentui.kenkui_api.load_config", return_value=default_app_config),
            patch("kentui.cli.state.build_headless_job_kwargs", return_value={
                "ebook_path": str(ebook),
                "output_path": None,
                "voice": "alba",
                "chapter_selection": {"preset": "content-only", "included": []},
                "speaker_voices": {},
                "annotated_chapters_path": None,
                "chapter_voices": {},
            }),
            patch("kentui.kenkui_api.run_job", return_value=True),
        ):
            result = cmd_add(args)

        assert result == 0

    def test_headless_returns_1_on_failure(self, tmp_path, default_app_config):
        from kentui.cli.add import cmd_add

        ebook = tmp_path / "book.epub"
        ebook.write_bytes(b"fake")
        args = Namespace(config="myconfig", output=None, apostrophe_mode=None, book=ebook)

        with (
            patch("kentui.kenkui_api.load_config", return_value=default_app_config),
            patch("kentui.cli.state.build_headless_job_kwargs", return_value={
                "ebook_path": str(ebook),
                "output_path": None,
                "voice": "alba",
                "chapter_selection": {"preset": "content-only", "included": []},
                "speaker_voices": {},
                "annotated_chapters_path": None,
                "chapter_voices": {},
            }),
            patch("kentui.kenkui_api.run_job", return_value=False),
        ):
            result = cmd_add(args)

        assert result == 1


class TestCmdAddFileTypeValidation:
    def test_unsupported_filetype_returns_clear_error(self, tmp_path):
        from kentui.cli.add import cmd_add

        book = tmp_path / "notes.txt"
        book.write_text("plain text", encoding="utf-8")
        args = Namespace(config=None, output=None, apostrophe_mode=None, book=book)

        with patch("kentui.cli.add.console.print") as mock_print:
            result = cmd_add(args)

        assert result == 1
        rendered = " ".join(str(call.args[0]) for call in mock_print.call_args_list)
        assert "unsupported filetype" in rendered
        assert ".txt" in rendered

    def test_pdf_passes_filetype_validation(self, tmp_path, default_app_config):
        from kentui.cli.add import cmd_add

        book = tmp_path / "manual.pdf"
        book.write_bytes(b"%PDF-1.4\n%fake")
        args = Namespace(config=None, output=None, apostrophe_mode=None, book=book)

        with (
            patch("kentui.cli.add._load_config", return_value=default_app_config),
            patch("kentui.cli.add._run_step_wizard", return_value={"narration_mode": "single"}),
            patch("kentui.cli.add._build_processing_config", return_value=object()),
            patch("kentui.cli.add._run_job_with_progress", return_value=0),
        ):
            result = cmd_add(args)

        assert result == 0
