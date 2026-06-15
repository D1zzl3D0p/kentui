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
                    "supported_parameters": ["response_format", "structured_outputs", "max_tokens"],
                }
            ]
        }

    monkeypatch.setattr(model_discovery, "_request_json", fake_request)

    result = model_discovery.discover_models("openrouter", "key")

    assert result[0].id == "anthropic/claude-test"
    assert "Claude Test" in result[0].label
    assert "$3/MTok in $15/MTok out" in result[0].label


def test_openrouter_model_choices_can_require_strict_json(monkeypatch):
    from kentui.cli import model_discovery

    def fake_request(url, headers):
        return {
            "data": [
                {
                    "id": "openai/gpt-4o",
                    "name": "GPT-4o",
                    "pricing": {"prompt": "0.0000025", "completion": "0.00001"},
                    "supported_parameters": ["response_format", "structured_outputs", "max_tokens"],
                },
                {
                    "id": "legacy/model",
                    "name": "Legacy",
                    "pricing": {"prompt": "0.000001", "completion": "0.000002"},
                    "supported_parameters": ["max_tokens"],
                },
            ]
        }

    monkeypatch.setattr(model_discovery, "_request_json", fake_request)

    result = model_discovery.model_choices(
        "openrouter",
        "key",
        require_strict_json_schema=True,
    )

    assert result == [
        {
            "name": "GPT-4o (openai/gpt-4o)  $2.5/MTok in $10/MTok out  strict JSON",
            "value": "openai/gpt-4o",
        }
    ]


def test_model_choices_falls_back_when_discovery_fails(monkeypatch):
    from kentui.cli import model_discovery

    def fake_discover(provider, api_key):
        raise model_discovery.ModelDiscoveryError("no network")

    monkeypatch.setattr(model_discovery, "discover_models", fake_discover)

    result = model_discovery.model_choices("openai", "key")

    assert result[0] == {"name": "gpt-4o-mini", "value": "gpt-4o-mini"}


def test_model_choices_sorts_discovered_models_by_namespace(monkeypatch):
    from kentui.cli import model_discovery

    monkeypatch.setattr(
        model_discovery,
        "discover_models",
        lambda provider, api_key: [
            model_discovery.ModelCatalogEntry("openai/gpt-4o"),
            model_discovery.ModelCatalogEntry("anthropic/claude-sonnet"),
            model_discovery.ModelCatalogEntry("google/gemini-pro"),
            model_discovery.ModelCatalogEntry("anthropic/claude-haiku"),
        ],
    )

    result = model_discovery.model_choices("litellm", "key")

    assert [choice["value"] for choice in result] == [
        "anthropic/claude-haiku",
        "anthropic/claude-sonnet",
        "google/gemini-pro",
        "openai/gpt-4o",
    ]


def test_normalize_openrouter_anthropic_canonical_slug():
    from kentui.cli import model_discovery

    result = model_discovery.normalize_model_for_provider(
        "openrouter",
        "anthropic/claude-4.5-sonnet-20250929",
    )

    assert result == "anthropic/claude-sonnet-4.5"


def test_normalize_openrouter_litellm_canonical_slug():
    from kentui.cli import model_discovery

    result = model_discovery.normalize_model_for_provider(
        "litellm",
        "openrouter/anthropic/claude-4.5-sonnet-20250929",
    )

    assert result == "openrouter/anthropic/claude-sonnet-4.5"


def test_normalize_litellm_direct_anthropic_snapshot_id():
    from kentui.cli import model_discovery

    result = model_discovery.normalize_model_for_provider(
        "litellm",
        "anthropic/claude-4.5-sonnet-20250929",
    )

    assert result == "anthropic/claude-sonnet-4-5-20250929"


def test_normalize_anthropic_first_party_snapshot_id():
    from kentui.cli import model_discovery

    result = model_discovery.normalize_model_for_provider(
        "anthropic",
        "claude-4.5-sonnet-20250929",
    )

    assert result == "claude-sonnet-4-5-20250929"
