from __future__ import annotations


def test_openai_model_discovery_parses_data(monkeypatch):
    from kentui.cli import model_discovery

    def fake_request(url, headers):
        assert url == "https://api.openai.com/v1/models"
        assert headers["Authorization"] == "Bearer key"
        return {"data": [{"id": "gpt-test"}, {"id": "gpt-test"}]}

    monkeypatch.setattr(model_discovery, "_request_json", fake_request)

    result = model_discovery.discover_models("openai", "key")

    assert [entry.id for entry in result] == ["gpt-test"]


def test_anthropic_model_discovery_sets_required_headers(monkeypatch):
    from kentui.cli import model_discovery

    def fake_request(url, headers):
        assert url == "https://api.anthropic.com/v1/models"
        assert headers["x-api-key"] == "key"
        assert headers["anthropic-version"] == "2023-06-01"
        return {"data": [{"id": "claude-test"}]}

    monkeypatch.setattr(model_discovery, "_request_json", fake_request)

    result = model_discovery.discover_models("anthropic", "key")

    assert [entry.id for entry in result] == ["claude-test"]


def test_google_model_discovery_strips_models_prefix(monkeypatch):
    from kentui.cli import model_discovery

    def fake_request(url, headers):
        assert url == "https://generativelanguage.googleapis.com/v1beta/models?key=key"
        assert headers == {}
        return {"models": [{"name": "models/gemini-test"}]}

    monkeypatch.setattr(model_discovery, "_request_json", fake_request)

    result = model_discovery.discover_models("google", "key")

    assert [entry.id for entry in result] == ["gemini-test"]


def test_openrouter_model_discovery_includes_pricing_in_label(monkeypatch):
    from kentui.cli import model_discovery

    def fake_request(url, headers):
        assert url == "https://openrouter.ai/api/v1/models"
        assert headers["Authorization"] == "Bearer key"
        return {
            "data": [
                {
                    "id": "anthropic/claude-test",
                    "name": "Claude Test",
                    "pricing": {"prompt": "0.000003", "completion": "0.000015"},
                }
            ]
        }

    monkeypatch.setattr(model_discovery, "_request_json", fake_request)

    result = model_discovery.discover_models("openrouter", "key")

    assert result[0].id == "anthropic/claude-test"
    assert "Claude Test" in result[0].label
    assert "$0.000003/in $0.000015/out" in result[0].label


def test_model_choices_falls_back_when_discovery_fails(monkeypatch):
    from kentui.cli import model_discovery

    def fake_discover(provider, api_key):
        raise model_discovery.ModelDiscoveryError("no network")

    monkeypatch.setattr(model_discovery, "discover_models", fake_discover)

    result = model_discovery.model_choices("openai", "key")

    assert result[0] == {"name": "gpt-4o-mini", "value": "gpt-4o-mini"}
