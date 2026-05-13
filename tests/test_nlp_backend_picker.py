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
