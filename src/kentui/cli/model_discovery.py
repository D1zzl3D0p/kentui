"""Model discovery helpers for interactive NLP provider prompts."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ModelCatalogEntry:
    """One remotely discovered model option."""

    id: str
    label: str = ""


DEFAULT_PROVIDER_MODELS: dict[str, list[str]] = {
    "anthropic": [
        "claude-haiku-4-5-20251001",
        "claude-sonnet-4-6",
        "claude-opus-4-6",
    ],
    "openai": [
        "gpt-4o-mini",
        "gpt-4o",
        "gpt-4.1-mini",
        "gpt-4.1",
    ],
    "google": [
        "gemini/gemini-2.0-flash",
        "gemini/gemini-2.5-flash-preview-04-17",
        "gemini/gemini-2.5-pro-preview-03-25",
    ],
    "openrouter": [
        "anthropic/claude-sonnet-4-6",
        "openai/gpt-4o",
        "google/gemini-2.5-pro",
    ],
    "litellm": [
        "anthropic/claude-sonnet-4-6",
        "openai/gpt-4o",
        "gemini/gemini-2.0-flash",
    ],
}

_MODEL_LIST_TIMEOUT_SECONDS = 6


class ModelDiscoveryError(RuntimeError):
    """Raised when a provider's model list cannot be fetched or parsed."""


def provider_display_name(provider: str) -> str:
    """Return a readable provider name for menus."""
    return {
        "litellm": "LiteLLM",
        "openai": "OpenAI",
        "openrouter": "OpenRouter",
    }.get(provider, provider.capitalize())


def default_model_for_provider(provider: str) -> str:
    """Return the best local fallback default for *provider*."""
    return (DEFAULT_PROVIDER_MODELS.get(provider) or [provider])[0]


def fallback_models_for_provider(provider: str) -> list[str]:
    """Return curated defaults used when live discovery is unavailable."""
    return list(DEFAULT_PROVIDER_MODELS.get(provider, []))


def discover_models(provider: str, api_key: str = "") -> list[ModelCatalogEntry]:
    """Return live model IDs advertised by *provider*.

    The function intentionally performs no credential lookup; callers pass the
    key they already collected from config or interactive input.
    """
    normalized = provider.lower().strip()
    match normalized:
        case "openai":
            payload = _request_json(
                "https://api.openai.com/v1/models",
                {"Authorization": f"Bearer {api_key}"},
            )
            return _parse_model_entries(payload)
        case "anthropic":
            payload = _request_json(
                "https://api.anthropic.com/v1/models",
                {
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                },
            )
            return _parse_model_entries(payload)
        case "google":
            payload = _request_json(
                f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}",
                {},
            )
            return _parse_model_entries(payload, strip_prefix="models/")
        case "openrouter":
            headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
            payload = _request_json("https://openrouter.ai/api/v1/models", headers)
            return _parse_model_entries(payload, include_pricing=True)
        case "litellm":
            payload = _request_json("https://api.litellm.ai/models", {})
            return _parse_model_entries(payload, include_pricing=True)
        case _:
            return []


def model_choices(provider: str, api_key: str = "") -> list[dict[str, str]]:
    """Build InquirerPy choices from live discovery with curated fallback."""
    entries: list[ModelCatalogEntry]
    try:
        entries = discover_models(provider, api_key)
    except ModelDiscoveryError:
        entries = []

    if entries:
        return [{"name": entry.label or entry.id, "value": entry.id} for entry in entries]
    return [{"name": model, "value": model} for model in fallback_models_for_provider(provider)]


def _request_json(url: str, headers: dict[str, str]) -> Any:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            **{key: value for key, value in headers.items() if value},
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=_MODEL_LIST_TIMEOUT_SECONDS) as response:
            return json.loads(response.read().decode("utf-8"))
    except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
        raise ModelDiscoveryError(str(exc)) from exc


def _parse_model_entries(
    payload: Any,
    *,
    strip_prefix: str = "",
    include_pricing: bool = False,
) -> list[ModelCatalogEntry]:
    raw_models = _model_items(payload)
    entries: list[ModelCatalogEntry] = []
    seen: set[str] = set()
    for item in raw_models:
        model_id = _model_id(item)
        if not model_id:
            continue
        if strip_prefix and model_id.startswith(strip_prefix):
            model_id = model_id.removeprefix(strip_prefix)
        if model_id in seen:
            continue
        seen.add(model_id)
        label = _model_label(item, model_id, include_pricing=include_pricing)
        entries.append(ModelCatalogEntry(id=model_id, label=label))
    return entries


def _model_items(payload: Any) -> list[Any]:
    if isinstance(payload, dict):
        for key in ("data", "models"):
            value = payload.get(key)
            if isinstance(value, list):
                return value
    if isinstance(payload, list):
        return payload
    return []


def _model_id(item: Any) -> str:
    if isinstance(item, str):
        return item
    if not isinstance(item, dict):
        return ""
    value = item.get("id") or item.get("name") or item.get("model_name") or item.get("model")
    return value if isinstance(value, str) else ""


def _model_label(item: Any, model_id: str, *, include_pricing: bool) -> str:
    if not isinstance(item, dict):
        return model_id
    name = item.get("name")
    label = f"{name} ({model_id})" if isinstance(name, str) and name != model_id else model_id
    if include_pricing:
        pricing = item.get("pricing")
        if isinstance(pricing, dict):
            prompt = pricing.get("prompt")
            completion = pricing.get("completion")
            if isinstance(prompt, str) and isinstance(completion, str):
                label = f"{label}  ${prompt}/in ${completion}/out"
    return label
