"""Thin entry module for the ``kentui add`` command.

The wizard implementation was split into focused concern modules:

- ``wizard_flow``       — shared prompt primitives, submenus, and the step
                          overview flow (``_run_step_wizard``).
- ``nlp_configuration`` — NLP provider/backend pickers and character/attribution
                          steps.
- ``voice_selection``   — voice choices, narrator/character assignment, series.
- ``chapter_selection`` — chapter presets and per-chapter voices.
- ``job_execution``     — NLP scans, cache restore, multi-voice prep, job runner.

This module keeps the public CLI surface (``cmd_add`` / ``configure_provider``)
and re-exports the wizard helpers so existing import sites keep working.
"""

from __future__ import annotations

import random  # noqa: F401  (re-exported; patched by some tests via voice_selection)
from pathlib import Path

from ..console import console

# --- Re-exported wizard surface -------------------------------------------
from .wizard_flow import (  # noqa: F401
    _RangeValidator,
    _load_config,
    _wizard_execute,
    _init_state_from_profile,
    _state_to_profile,
    _state_to_job_kwargs,
    _submenu_tts_quality,
    _submenu_audio_encoding,
    _submenu_post_processing,
    _submenu_text_preprocessing,
    _submenu_output_location,
    _submenu_manage_voices,
    _prompt_quality_overrides,
    _step_parse,
    _step_voice,
    _step_voices,
    _step_narration,
    _step_generate,
    _step_summary_parse,
    _step_summary_generate,
    _build_step_choices,
    _run_step_wizard,
)
from .nlp_configuration import (  # noqa: F401
    _backend_default,
    _parse_backend,
    _prompt_nlp_model,
    _prompt_nlp_provider,
    _prompt_nlp_backend,
    _prompt_openrouter_strict_json_filter,
    _prompt_openrouter_attribution_concurrency,
    _prompt_openrouter_discovery_concurrency,
    _prompt_attribution_max_quotes_per_call,
    _prompt_attribution_review_confidence,
    _prompt_attribution_review_model,
    _step_characters,
    _step_attribution,
    _step_summary_characters,
    _step_summary_attribution,
    _advanced_attribution_settings,
    _has_advanced_attribution_settings,
)
from .voice_selection import (  # noqa: F401
    _build_voice_choices,
    _prompt_voice,
    _check_hf_auth,
    _top_gender_matched_voice,
    _character_prominence,
    _gender_bucket,
    _assignment_voice_pools,
    _shuffled_pool,
    _assign_from_pool,
    _auto_assign_voices,
    _make_character_review_label,
    _prompt_character_voice_review,
    _print_voice_assignment_summary,
    _prompt_multivoice_character_voices,
    _run_series_setup,
    _check_multivoice_requirements,
    _prompt_simple_voice_assignment,
    _prompt_simple_voice_pair,
    _setup_multi_voice,
    _prompt_series_slug,
    _edit_series,
    _edit_narrator_voice,
    _edit_voice_assignment_mode,
)
from .chapter_selection import (  # noqa: F401
    _prompt_chapter_preset_and_selection,
    _prompt_chapter_voices,
    _setup_chapter_voice,
    _submenu_chapters,
)
from .job_execution import (  # noqa: F401
    CacheRestoreDecision,
    _run_fast_scan,
    _run_full_analysis,
    _run_attribution_only,
    _find_all_caches,
    _prompt_restore_from_cache,
    _prepare_multi_voice,
    _build_processing_config,
    _run_job_with_progress,
)


def cmd_add(args) -> int:
    """Handle ebook conversion from the public bare-book command."""
    from .. import kenkui_api as kenkui

    book_path: Path = args.book
    supported_extensions = kenkui.supported_ebook_extensions()
    if not book_path.exists():
        console.print(f"[red]Error: file not found: {book_path}[/red]")
        return 1

    if book_path.suffix.lower() not in supported_extensions:
        suffix = book_path.suffix or "(no extension)"
        supported = ", ".join(sorted(supported_extensions))
        console.print(f"[red]Error: unsupported filetype: {suffix}[/red]")
        console.print(f"[dim]Supported ebook formats: {supported}[/dim]")
        return 1

    try:
        app_config = _load_config(args)

        if getattr(args, "config", None):
            # Headless mode: run with config defaults, no wizard.
            from .state import build_headless_job_kwargs
            job_kwargs = build_headless_job_kwargs(args, app_config)
            console.print(f"[bold]Book:[/bold]    {book_path}")
            config = _build_processing_config(job_kwargs, app_config)
            return _run_job_with_progress(config)

        # Interactive wizard
        cli_overrides = {}
        if getattr(args, "output", None):
            cli_overrides["output_dir"] = str(Path(args.output).expanduser().resolve())
        if getattr(args, "advanced_models", False):
            cli_overrides["advanced_models"] = True
        job_kwargs = _run_step_wizard(book_path, app_config, cli_overrides=cli_overrides)
        if job_kwargs is None:
            return 0  # User cancelled

        # Multi-voice: run NLP scan + voice assignment + attribution before main job
        if job_kwargs.get("narration_mode") == "multi":
            job_kwargs = _prepare_multi_voice(job_kwargs, book_path, app_config)

        config = _build_processing_config(job_kwargs, app_config)
        return _run_job_with_progress(config)

    except (KeyboardInterrupt, EOFError):
        console.print("\n[dim]Cancelled.[/dim]")
        return 0


# Backwards-compat alias
cmd_convert = cmd_add


def configure_provider() -> None:
    """Interactive wizard to configure a cloud NLP provider and save credentials."""
    from InquirerPy import inquirer
    from .. import kenkui_api as kenkui
    from .model_discovery import default_model_for_provider, model_choices

    provider = inquirer.select(
        message="Select NLP provider:",
        choices=["anthropic", "openai", "google", "litellm", "openrouter"],
    ).execute()

    api_key = inquirer.secret(
        message=f"Enter your {provider} API key:",
    ).execute()

    fallback_model = default_model_for_provider(provider)
    require_strict_json_schema = _prompt_openrouter_strict_json_filter(provider)
    choices = model_choices(
        provider,
        api_key,
        require_strict_json_schema=require_strict_json_schema,
    )
    if choices:
        choices.append({"name": "Enter model ID manually…", "value": "__custom__"})
        selected_model = inquirer.fuzzy(
            message="Default model:",
            choices=choices,
            default=fallback_model,
            instruction="(type to filter, Enter to select)",
        ).execute()
        if selected_model == "__custom__":
            default_model = inquirer.text(
                message="Default model:",
                default=fallback_model,
            ).execute()
        else:
            default_model = selected_model
    else:
        default_model = inquirer.text(
            message="Default model:",
            default=fallback_model,
        ).execute()

    existing = kenkui.load_provider_credentials()
    existing[provider] = kenkui.ProviderCredentials(
        api_key=api_key,
        default_model=default_model or fallback_model,
    )
    kenkui.save_provider_credentials(existing)

    print(f"\nCredentials for '{provider}' saved.")
    print(f"  Set nlp_provider = \"{provider}\" in your kenkui config to use it.\n")
