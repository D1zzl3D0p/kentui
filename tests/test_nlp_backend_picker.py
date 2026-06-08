"""Tests for NLP backend picker helpers."""
from __future__ import annotations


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
