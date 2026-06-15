"""Tests for NLP backend picker helpers."""
from __future__ import annotations

import sys
from types import SimpleNamespace


class TestBackendDefault:
    def test_ollama_local(self):
        from kentui.cli.add import _backend_default
        assert _backend_default("ollama", "local") == "ollama:local"

    def test_ollama_modal(self):
        from kentui.cli.add import _backend_default
        assert _backend_default("ollama", "modal") == "ollama:modal"

    def test_cloud_provider(self):
        from kentui.cli.add import _backend_default
        assert _backend_default("anthropic", "local") == "anthropic:local"


class TestParseBackend:
    def test_ollama_local(self):
        from kentui.cli.add import _parse_backend
        assert _parse_backend("ollama:local") == ("ollama", "local")

    def test_ollama_modal(self):
        from kentui.cli.add import _parse_backend
        assert _parse_backend("ollama:modal") == ("ollama", "modal")

    def test_anthropic(self):
        from kentui.cli.add import _parse_backend
        assert _parse_backend("anthropic:local") == ("anthropic", "local")

    def test_openai(self):
        from kentui.cli.add import _parse_backend
        assert _parse_backend("openai:local") == ("openai", "local")

    def test_google(self):
        from kentui.cli.add import _parse_backend
        assert _parse_backend("google:local") == ("google", "local")

    def test_bare_value_no_colon(self):
        from kentui.cli.add import _parse_backend
        assert _parse_backend("ollama") == ("ollama", "local")


class TestStepSummaryCharacters:
    def _make_config(self, provider="ollama", model="llama3.2"):
        from unittest.mock import MagicMock
        cfg = MagicMock()
        cfg.nlp_provider = provider
        cfg.nlp_model = model
        cfg.default_chapter_preset = "content-only"
        return cfg

    def test_ollama_local_shows_local_label(self):
        from kentui.cli.add import _step_summary_characters
        state = {
            "job_character_discovery_method": "auto",
            "job_nlp_provider": "ollama",
            "job_nlp_model": "llama3.2",
            "job_nlp_execution_mode": "local",
        }
        result = _step_summary_characters(state, self._make_config())
        assert result == "auto · Ollama (local) · llama3.2"

    def test_ollama_modal_shows_modal_label(self):
        from kentui.cli.add import _step_summary_characters
        state = {
            "job_character_discovery_method": "llm",
            "job_nlp_provider": "ollama",
            "job_nlp_model": "llama3.2",
            "job_nlp_execution_mode": "modal",
        }
        result = _step_summary_characters(state, self._make_config())
        assert result == "llm · Ollama (modal) · llama3.2"

    def test_cloud_provider_omits_mode(self):
        from kentui.cli.add import _step_summary_characters
        state = {
            "job_character_discovery_method": "auto",
            "job_nlp_provider": "anthropic",
            "job_nlp_model": "claude-haiku-4-5-20251001",
            "job_nlp_execution_mode": "local",
        }
        result = _step_summary_characters(state, self._make_config())
        assert result == "auto · Anthropic · claude-haiku-4-5-20251001"

    def test_openrouter_shows_concurrency(self):
        from kentui.cli.add import _step_summary_characters
        state = {
            "job_character_discovery_method": "llm",
            "job_nlp_provider": "openrouter",
            "job_nlp_model": "openai/gpt-4.1-mini",
            "job_openrouter_discovery_concurrency": 6,
        }
        result = _step_summary_characters(state, self._make_config("openrouter", "openai/gpt-4.1-mini"))
        assert result == "llm · Openrouter · gpt-4.1-mini · x6"

    def test_booknlp_method(self):
        from kentui.cli.add import _step_summary_characters
        state = {
            "job_character_discovery_method": "booknlp",
            "job_nlp_execution_mode": "local",
        }
        result = _step_summary_characters(state, self._make_config())
        assert result == "booknlp · local"

    def test_spacy_method(self):
        from kentui.cli.add import _step_summary_characters
        state = {
            "job_character_discovery_method": "spacy",
            "job_nlp_execution_mode": "local",
        }
        result = _step_summary_characters(state, self._make_config())
        assert result == "spacy · local"


class TestStepSummaryAttribution:
    def _make_config(self, provider="ollama", model="llama3.2"):
        from unittest.mock import MagicMock
        cfg = MagicMock()
        cfg.nlp_provider = provider
        cfg.nlp_model = model
        cfg.nlp_attribution_max_quotes_per_call = 0
        cfg.nlp_attribution_review_confidence = False
        cfg.nlp_review_model = ""
        return cfg

    def test_ollama_local(self):
        from kentui.cli.add import _step_summary_attribution
        state = {
            "job_attribution_provider": "ollama",
            "job_attribution_model": "llama3.2",
            "job_attribution_execution_mode": "local",
        }
        result = _step_summary_attribution(state, self._make_config())
        assert result == "Ollama (local) · llama3.2"

    def test_ollama_modal(self):
        from kentui.cli.add import _step_summary_attribution
        state = {
            "job_attribution_provider": "ollama",
            "job_attribution_model": "llama3.2",
            "job_attribution_execution_mode": "modal",
        }
        result = _step_summary_attribution(state, self._make_config())
        assert result == "Ollama (modal) · llama3.2"

    def test_cloud_provider_omits_mode(self):
        from kentui.cli.add import _step_summary_attribution
        state = {
            "job_attribution_provider": "anthropic",
            "job_attribution_model": "claude-sonnet-4-6",
            "job_attribution_execution_mode": "local",
        }
        result = _step_summary_attribution(state, self._make_config())
        assert result == "Anthropic · claude-sonnet-4-6"

    def test_openrouter_shows_concurrency(self):
        from kentui.cli.add import _step_summary_attribution
        state = {
            "job_attribution_provider": "openrouter",
            "job_attribution_model": "openai/gpt-4.1-mini",
            "job_openrouter_attribution_concurrency": 8,
        }
        result = _step_summary_attribution(state, self._make_config())
        assert result == "Openrouter · gpt-4.1-mini · x8"

    def test_advanced_options_only_show_when_active(self):
        from kentui.cli.add import _step_summary_attribution
        state = {
            "job_attribution_provider": "openrouter",
            "job_attribution_model": "openai/gpt-4.1-mini",
            "job_openrouter_attribution_concurrency": 8,
            "job_attribution_max_quotes_per_call": 20,
            "job_attribution_review_confidence": True,
            "job_attribution_review_model": "anthropic/reviewer",
        }
        result = _step_summary_attribution(state, self._make_config())
        assert result == "Openrouter · gpt-4.1-mini · x8 · review reviewer · cap 20 · confidence"


def test_prompt_nlp_model_uses_fuzzy_catalog(monkeypatch):
    from kentui.cli import add
    from kentui import kenkui_api

    captured = {}
    confirms = []

    class _Prompt:
        def __init__(self, value):
            self.value = value

        def execute(self):
            return self.value

    def fake_fuzzy(**kwargs):
        captured.update(kwargs)
        return _Prompt("anthropic/claude-sonnet")

    def fake_confirm(**kwargs):
        confirms.append(kwargs)
        return _Prompt(False)

    monkeypatch.setitem(
        sys.modules,
        "InquirerPy",
        SimpleNamespace(inquirer=SimpleNamespace(fuzzy=fake_fuzzy, confirm=fake_confirm)),
    )
    monkeypatch.setattr(kenkui_api, "load_provider_credentials", lambda: {})

    catalog_call = {}

    def fake_model_choices(provider, api_key, *, require_strict_json_schema=False):
        catalog_call["provider"] = provider
        catalog_call["api_key"] = api_key
        catalog_call["require_strict_json_schema"] = require_strict_json_schema
        return [
            {"name": "Anthropic Claude Sonnet", "value": "anthropic/claude-sonnet"},
            {"name": "OpenAI GPT-4o", "value": "openai/gpt-4o"},
        ]

    monkeypatch.setattr(
        "kentui.cli.model_discovery.model_choices",
        fake_model_choices,
    )

    result = add._prompt_nlp_model(
        "openrouter",
        "openai/gpt-4o",
        purpose="Quote attribution",
        allow_non_json_models=True,
    )

    assert result == "anthropic/claude-sonnet"
    assert captured["message"] == "Quote attribution model for openrouter:"
    assert captured["default"] == "openai/gpt-4o"
    assert captured["instruction"] == "(type to filter, Enter to select)"
    assert captured["choices"][-1] == {"name": "Custom model ID…", "value": "__custom__"}
    assert confirms == [
        {
            "message": "Show OpenRouter models without strict JSON schema support?",
            "default": False,
        }
    ]
    assert catalog_call["require_strict_json_schema"] is True


def test_prompt_nlp_model_requires_openrouter_json_by_default(monkeypatch):
    from kentui.cli import add
    from kentui import kenkui_api

    captured = {}

    class _Prompt:
        def __init__(self, value):
            self.value = value

        def execute(self):
            return self.value

    def fake_fuzzy(**kwargs):
        return _Prompt("openai/gpt-4o")

    def fake_confirm(**kwargs):
        raise AssertionError("normal model picker should not ask to include non-JSON models")

    monkeypatch.setitem(
        sys.modules,
        "InquirerPy",
        SimpleNamespace(inquirer=SimpleNamespace(fuzzy=fake_fuzzy, confirm=fake_confirm)),
    )
    monkeypatch.setattr(kenkui_api, "load_provider_credentials", lambda: {})

    def fake_model_choices(provider, api_key, *, require_strict_json_schema=False):
        captured["require_strict_json_schema"] = require_strict_json_schema
        return [{"name": "OpenAI GPT-4o", "value": "openai/gpt-4o"}]

    monkeypatch.setattr("kentui.cli.model_discovery.model_choices", fake_model_choices)

    assert add._prompt_nlp_model("openrouter", "openai/gpt-4o") == "openai/gpt-4o"
    assert captured["require_strict_json_schema"] is True
