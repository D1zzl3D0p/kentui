"""NLP configuration: provider/model/backend pickers and character/attribution steps."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .wizard_flow import _RangeValidator, _wizard_execute

if TYPE_CHECKING:
    from .state import WizardState


def _backend_default(provider: str, execution_mode: str) -> str:
    """Return compound backend key, e.g. 'ollama:local'."""
    return f"{provider}:{execution_mode}"


def _parse_backend(value: str) -> tuple[str, str]:
    """Split 'ollama:modal' into ('ollama', 'modal')."""
    provider, _, mode = value.partition(":")
    return provider, mode or "local"


def _prompt_nlp_model(
    provider: str,
    current_model: str,
    *,
    purpose: str = "NLP",
    allow_non_json_models: bool = False,
) -> str:
    """Prompt the user to pick or enter an NLP model for *provider*."""
    from InquirerPy import inquirer
    from .. import kenkui_api as kenkui
    from .model_discovery import model_choices, normalize_model_for_provider

    if provider == "ollama":
        try:
            import ollama as _ollama
            raw_models = [
                m.model.split(":")[0] + (":" + m.model.split(":")[1] if ":" in m.model else "")
                for m in _ollama.list().models
            ]
            if raw_models:
                choices = [{"name": m, "value": m} for m in raw_models]
                choices.append({"name": "Enter model name manually…", "value": "__custom__"})
                default = current_model if current_model in raw_models else raw_models[0]
                selected = _wizard_execute(inquirer.fuzzy(
                    message=f"{purpose} Ollama model:",
                    choices=choices,
                    default=default,
                    instruction="(type to filter, Enter to select)",
                ))
                if selected == "__custom__":
                    return _wizard_execute(inquirer.text(
                        message="Ollama model name:",
                        default=current_model,
                    )).strip() or current_model
                return selected
        except Exception:
            pass
        return _wizard_execute(inquirer.text(
            message=f"{purpose} Ollama model (current: {current_model}):",
            default=current_model,
        )).strip() or current_model

    creds = kenkui.load_provider_credentials()
    api_key = creds.get(provider).api_key if provider in creds else ""
    require_strict_json_schema = _prompt_openrouter_strict_json_filter(
        provider,
        allow_non_json_models=allow_non_json_models,
    )
    choices = model_choices(
        provider,
        api_key,
        require_strict_json_schema=require_strict_json_schema,
    )
    choices.append({"name": "Custom model ID…", "value": "__custom__"})

    known = [choice["value"] for choice in choices]
    default_choice = current_model if current_model in known else (known[0] if known else current_model)
    selected = _wizard_execute(inquirer.fuzzy(
        message=f"{purpose} model for {provider}:",
        choices=choices,
        default=default_choice,
        instruction="(type to filter, Enter to select)",
    ))

    if selected == "__custom__":
        model = _wizard_execute(inquirer.text(
            message="Enter model ID:",
            default=current_model,
        )).strip() or current_model
        return normalize_model_for_provider(provider, model)

    return normalize_model_for_provider(provider, selected)


def _prompt_openrouter_strict_json_filter(
    provider: str,
    *,
    allow_non_json_models: bool = False,
) -> bool:
    """Ask whether OpenRouter model discovery should require strict JSON support."""
    if provider != "openrouter":
        return False
    if not allow_non_json_models:
        return True

    from InquirerPy import inquirer

    show_all = bool(_wizard_execute(inquirer.confirm(
        message="Show OpenRouter models without strict JSON schema support?",
        default=False,
    )))
    return not show_all


def _prompt_nlp_provider(app_config) -> tuple[str, str]:
    """Let the user pick an NLP provider and model. Returns (provider_name, model_name)."""
    from InquirerPy import inquirer
    from .. import kenkui_api as kenkui
    from .model_discovery import default_model_for_provider

    default_provider = getattr(app_config, "nlp_provider", "ollama")
    default_model = getattr(app_config, "nlp_model", "llama3.2")

    creds = kenkui.load_provider_credentials()
    provider_choices = [{"name": "Ollama (local)", "value": "ollama"}]
    model_defaults: dict[str, str] = {"ollama": default_model}
    for provider, c in creds.items():
        if c.api_key:
            provider_choices.append({"name": provider, "value": provider})
            model_defaults[provider] = c.default_model or default_model_for_provider(provider)

    if len(provider_choices) == 1:
        chosen_provider = provider_choices[0]["value"]
    else:
        current_provider = default_provider if default_provider in model_defaults else "ollama"
        chosen_provider = _wizard_execute(inquirer.select(
            message="NLP provider for this scan:",
            choices=provider_choices,
            default=current_provider,
        ))

    current_model = model_defaults.get(chosen_provider, default_model)
    chosen_model = _prompt_nlp_model(chosen_provider, current_model, purpose="Character discovery")
    return chosen_provider, chosen_model


def _prompt_nlp_backend(
    app_config,
    default_execution_mode: str = "local",
    *,
    purpose: str = "NLP",
    allow_non_json_models: bool = False,
    allow_keep_current: bool = False,
) -> tuple[str, str, str]:
    """Prompt for NLP backend in one step. Returns (provider, execution_mode, model)."""
    from InquirerPy import inquirer
    from InquirerPy.base.control import Choice, Separator
    from .. import kenkui_api as kenkui
    from .model_discovery import default_model_for_provider, provider_display_name

    default_provider = getattr(app_config, "nlp_provider", "ollama")
    default_model = getattr(app_config, "nlp_model", "llama3.2")

    creds = kenkui.load_provider_credentials()
    model_defaults: dict[str, str] = {"ollama": default_model}
    cloud_choices: list = []
    for provider, c in creds.items():
        if c.api_key:
            cloud_choices.append(Choice(f"{provider}:local", f"  {provider_display_name(provider)}"))
            model_defaults[provider] = c.default_model or default_model_for_provider(provider)

    choices: list = []
    if allow_keep_current:
        choices.append(Choice("__keep__", "  Keep current"))
        choices.append(Separator("────────────────────────────────────────────"))
    choices.extend([
        Choice("ollama:local", "  Ollama — this machine  (local · free)"),
        Choice("ollama:modal", "  Ollama — Modal         (remote GPU · paid)"),
    ])
    if cloud_choices:
        choices.append(Separator("── Cloud APIs ──────────────────────────────"))
        choices.extend(cloud_choices)

    resolved_provider = default_provider if default_provider in model_defaults else "ollama"
    resolved_exec = default_execution_mode if resolved_provider == "ollama" else "local"
    default_backend = _backend_default(resolved_provider, resolved_exec)

    selected = _wizard_execute(inquirer.select(
        message=f"{purpose} backend:",
        choices=choices,
        default="__keep__" if allow_keep_current else default_backend,
    ))
    if selected == "__keep__":
        return default_provider, default_execution_mode, default_model

    provider, execution_mode = _parse_backend(selected)
    current_model = model_defaults.get(provider, default_model)
    model = _prompt_nlp_model(
        provider,
        current_model,
        purpose=purpose,
        allow_non_json_models=allow_non_json_models,
    )

    return provider, execution_mode, model


def _prompt_openrouter_attribution_concurrency(app_config, current_value: int | None = None) -> int:
    from InquirerPy import inquirer

    default_value = current_value or getattr(app_config, "nlp_openrouter_attribution_concurrency", 4)
    value = _wizard_execute(inquirer.text(
        message="OpenRouter attribution concurrency [1-32]:",
        default=str(default_value),
        validate=_RangeValidator(min_val=1, max_val=32),
        filter=lambda x: int(x.strip()),
    ))
    return int(value)


def _prompt_openrouter_discovery_concurrency(app_config, current_value: int | None = None) -> int:
    from InquirerPy import inquirer

    default_value = current_value or getattr(app_config, "nlp_openrouter_discovery_concurrency", 4)
    value = _wizard_execute(inquirer.text(
        message="OpenRouter discovery concurrency [1-32]:",
        default=str(default_value),
        validate=_RangeValidator(min_val=1, max_val=32),
        filter=lambda x: int(x.strip()),
    ))
    return int(value)


def _prompt_attribution_max_quotes_per_call(app_config, current_value: int | None = None) -> int:
    from InquirerPy import inquirer

    default_value = (
        current_value
        if current_value is not None
        else getattr(app_config, "nlp_attribution_max_quotes_per_call", 0)
    )
    value = _wizard_execute(inquirer.text(
        message="Max quotes per attribution call [0 = disabled]:",
        default=str(default_value),
        validate=_RangeValidator(min_val=0),
        filter=lambda x: int(x.strip()),
    ))
    return int(value)


def _prompt_attribution_review_confidence(app_config, current_value: bool | None = None) -> bool:
    from InquirerPy import inquirer

    default_value = (
        bool(current_value)
        if current_value is not None
        else bool(getattr(app_config, "nlp_attribution_review_confidence", False))
    )
    return bool(_wizard_execute(inquirer.confirm(
        message="Request/preserve confidence in attribution review schema?",
        default=default_value,
    )))


def _prompt_attribution_review_model(
    app_config,
    current_value: str | None = None,
    *,
    provider: str | None = None,
    allow_non_json_models: bool = False,
) -> str:
    from InquirerPy import inquirer

    default_value = (
        current_value
        if current_value is not None
        else getattr(app_config, "nlp_review_model", "")
    )
    if not provider:
        provider = getattr(app_config, "nlp_attribution_provider", "") or getattr(app_config, "nlp_provider", "")
    if not provider:
        return _wizard_execute(inquirer.text(
            message="Attribution review model (blank disables resolver review):",
            default=default_value or "",
        )).strip()

    choices = [{"name": "Disable resolver review", "value": ""}]
    try:
        from .. import kenkui_api as kenkui
        from .model_discovery import model_choices, normalize_model_for_provider

        creds = kenkui.load_provider_credentials()
        api_key = creds.get(provider).api_key if provider in creds else ""
        choices.extend(
            model_choices(
                provider,
                api_key,
                require_strict_json_schema=_prompt_openrouter_strict_json_filter(
                    provider,
                    allow_non_json_models=allow_non_json_models,
                ),
            )
        )
    except Exception:
        choices = []

    if choices:
        choices.append({"name": "Custom model ID…", "value": "__custom__"})
        known = [choice["value"] for choice in choices]
        selected = _wizard_execute(inquirer.fuzzy(
            message="Attribution resolver review model:",
            choices=choices,
            default=default_value if default_value in known else "",
            instruction="(type to filter, Enter to select)",
        ))
        if selected != "__custom__":
            return normalize_model_for_provider(provider, selected)

    model = _wizard_execute(inquirer.text(
        message="Attribution review model (blank disables resolver review):",
        default=default_value or "",
    )).strip()
    return normalize_model_for_provider(provider, model)


def _step_characters(state: WizardState, app_config) -> WizardState:
    """Characters step: discovery method, provider, model, execution mode."""
    from InquirerPy import inquirer
    from InquirerPy.base.control import Choice
    from .state import set_characters_config

    _METHODS = [
        Choice("auto",     "  auto       — try BookNLP, fall back to LLM"),
        Choice("llm",      "  llm        — use LLM provider directly"),
        Choice("booknlp",  "  booknlp    — BookNLP only (must be installed)"),
        Choice("spacy",    "  spacy      — spaCy NER only"),
    ]

    current_method = state.get("job_character_discovery_method") or "auto"
    current_provider = state.get("job_nlp_provider") or getattr(app_config, "nlp_provider", "ollama")
    current_model = state.get("job_nlp_model") or getattr(app_config, "nlp_model", "llama3.2")
    current_exec = state.get("job_nlp_execution_mode") or "local"

    method = _wizard_execute(inquirer.select(
        message="Characters — discovery method:",
        choices=_METHODS,
        default=current_method,
    ))

    provider, execution_mode, model = current_provider, current_exec, current_model
    openrouter_concurrency = state.get("job_openrouter_discovery_concurrency") or getattr(
        app_config,
        "nlp_openrouter_discovery_concurrency",
        4,
    )
    if method in ("auto", "llm"):
        overridden = app_config.model_copy(update={"nlp_provider": current_provider, "nlp_model": current_model})
        provider, execution_mode, model = _prompt_nlp_backend(
            overridden,
            default_execution_mode=current_exec,
            purpose="Character discovery",
            allow_non_json_models=bool(state.get("_advanced_models")),
            allow_keep_current=True,
        )
        if provider == "openrouter":
            openrouter_concurrency = _prompt_openrouter_discovery_concurrency(app_config, openrouter_concurrency)
    elif method in ("booknlp", "spacy") and current_provider != "ollama":
        # LLM cleanup passes use the Ollama client; reset stale cloud provider/model.
        provider = "ollama"
        execution_mode = "local"
        model = getattr(app_config, "nlp_model", "llama3.2")

    return set_characters_config(
        state,
        method=method,
        provider=provider,
        model=model,
        execution_mode=execution_mode,
        openrouter_concurrency=openrouter_concurrency if provider == "openrouter" else None,
    )


def _step_attribution(state: WizardState, app_config) -> WizardState:
    """Attribution step: provider, model, execution mode (independent of discovery)."""
    from .state import set_attribution_config

    advanced_models = bool(state.get("_advanced_models"))
    current_exec = state.get("job_attribution_execution_mode") or "local"
    current_concurrency = state.get("job_openrouter_attribution_concurrency") or getattr(
        app_config,
        "nlp_openrouter_attribution_concurrency",
        4,
    )
    current_max_quotes = state.get("job_attribution_max_quotes_per_call")
    if current_max_quotes is None:
        current_max_quotes = getattr(app_config, "nlp_attribution_max_quotes_per_call", 0)
    current_review_confidence = state.get("job_attribution_review_confidence")
    if current_review_confidence is None:
        current_review_confidence = getattr(app_config, "nlp_attribution_review_confidence", False)
    current_review_model = state.get("job_attribution_review_model")
    if current_review_model is None:
        current_review_model = getattr(app_config, "nlp_review_model", "")
    attr_provider = (
        state.get("job_attribution_provider")
        or state.get("job_nlp_provider")
        or getattr(app_config, "nlp_provider", "ollama")
    )
    attr_model = (
        state.get("job_attribution_model")
        or state.get("job_nlp_model")
        or getattr(app_config, "nlp_model", "llama3.2")
    )

    overridden = app_config.model_copy(update={"nlp_provider": attr_provider, "nlp_model": attr_model})
    provider, execution_mode, model = _prompt_nlp_backend(
        overridden,
        default_execution_mode=current_exec,
        purpose="Quote attribution",
        allow_non_json_models=advanced_models,
        allow_keep_current=True,
    )
    concurrency = current_concurrency
    if provider == "openrouter":
        concurrency = _prompt_openrouter_attribution_concurrency(app_config, current_concurrency)
    max_quotes = 0
    review_confidence = False
    review_model = _prompt_attribution_review_model(
        app_config,
        current_review_model,
        provider=provider,
        allow_non_json_models=advanced_models,
    )
    if advanced_models:
        max_quotes = _prompt_attribution_max_quotes_per_call(app_config, current_max_quotes)
        review_confidence = _prompt_attribution_review_confidence(app_config, current_review_confidence)

    return set_attribution_config(
        state,
        provider=provider,
        model=model,
        execution_mode=execution_mode,
        openrouter_concurrency=concurrency,
        max_quotes_per_call=max_quotes,
        review_confidence=review_confidence,
        review_model=review_model,
    )


def _step_summary_characters(state: WizardState, app_config) -> str:
    method = state.get("job_character_discovery_method") or "auto"
    provider = state.get("job_nlp_provider") or getattr(app_config, "nlp_provider", "ollama")
    model = (state.get("job_nlp_model") or getattr(app_config, "nlp_model", "llama3.2")).split("/")[-1]
    exec_mode = state.get("job_nlp_execution_mode") or "local"
    if method in ("booknlp", "spacy"):
        return f"{method} · {exec_mode}"
    backend_label = f"Ollama ({exec_mode})" if provider == "ollama" else provider.capitalize()
    parts = [method, backend_label, model]
    if provider == "openrouter":
        concurrency = state.get("job_openrouter_discovery_concurrency") or getattr(
            app_config,
            "nlp_openrouter_discovery_concurrency",
            4,
        )
        parts.append(f"x{concurrency}")
    return " · ".join(parts)


def _step_summary_attribution(state: WizardState, app_config) -> str:
    provider = (
        state.get("job_attribution_provider")
        or state.get("job_nlp_provider")
        or getattr(app_config, "nlp_provider", "ollama")
    )
    model = (
        state.get("job_attribution_model")
        or state.get("job_nlp_model")
        or getattr(app_config, "nlp_model", "llama3.2")
    ).split("/")[-1]
    exec_mode = state.get("job_attribution_execution_mode") or "local"
    backend_label = f"Ollama ({exec_mode})" if provider == "ollama" else provider.capitalize()
    parts = [backend_label, model]
    if provider == "openrouter":
        concurrency = state.get("job_openrouter_attribution_concurrency") or getattr(
            app_config,
            "nlp_openrouter_attribution_concurrency",
            4,
        )
        parts.append(f"x{concurrency}")
    max_quotes, review_confidence, review_model = _advanced_attribution_settings(state, app_config)
    if review_model:
        parts.append(f"review {review_model.split('/')[-1]}")
    if max_quotes > 0:
        parts.append(f"cap {max_quotes}")
    if review_confidence:
        parts.append("confidence")
    return " · ".join(parts)


def _advanced_attribution_settings(
    source: dict,
    app_config=None,
) -> tuple[int, bool, str]:
    max_quotes = source.get("job_attribution_max_quotes_per_call")
    if max_quotes is None and app_config is not None:
        max_quotes = getattr(app_config, "nlp_attribution_max_quotes_per_call", 0)
    review_confidence = source.get("job_attribution_review_confidence")
    if review_confidence is None and app_config is not None:
        review_confidence = getattr(app_config, "nlp_attribution_review_confidence", False)
    review_model = source.get("job_attribution_review_model")
    if review_model is None and app_config is not None:
        review_model = getattr(app_config, "nlp_review_model", "")
    try:
        resolved_max_quotes = int(max_quotes or 0)
    except (TypeError, ValueError):
        resolved_max_quotes = 0
    return resolved_max_quotes, bool(review_confidence), str(review_model or "").strip()


def _has_advanced_attribution_settings(source: dict, app_config=None) -> bool:
    max_quotes, review_confidence, review_model = _advanced_attribution_settings(source, app_config)
    return max_quotes > 0 or review_confidence or bool(review_model)
