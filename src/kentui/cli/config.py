"""kentui config — interactive config editor.

Usage
-----
    kentui config
    kentui config my-profile   # named config profile

The wizard reads the current config via the kenkui library, prompts the user
to edit every field, then saves the updated config locally.
"""

from __future__ import annotations

import multiprocessing

from rich.table import Table

from ..console import console


def _cmd_config_set(args) -> int:
    """Non-interactive: apply KEY=VALUE pairs to the active config file."""
    import os
    from .. import kenkui_api as kenkui

    raw_path = getattr(args, "path", None) or os.environ.get("KENKUI_CONFIG")
    config = kenkui.load_config(raw_path)

    overrides: dict = {}
    for pair in args.set_values:
        if "=" not in pair:
            console.print(f"[red]Invalid format: {pair!r}. Expected KEY=VALUE.[/red]")
            return 1
        key, val = pair.split("=", 1)
        overrides[key.strip()] = val.strip()

    base = config.to_dict()
    base.update(overrides)
    try:
        updated = kenkui.AppConfig.from_dict(base)
    except Exception as exc:
        console.print(f"[red]Invalid config value: {exc}[/red]")
        return 1

    save_path = kenkui.save_config(updated, raw_path)
    console.print(f"[green]Config saved: {save_path}[/green]")
    for pair in args.set_values:
        console.print(f"  {pair}")
    return 0


def cmd_config(args) -> int:
    """Handle 'kenkui config [profile] [--set key=val ...]'."""
    if getattr(args, "set_values", None):
        return _cmd_config_set(args)

    class _RangeValidator:
        """Validate numeric text input within optional min/max bounds.

        Implements both __call__ (so InquirerPy 0.3.x's Validator.from_callable
        path works) and validate(document) for prompt_toolkit duck-typing.
        """

        def __init__(self, min_val=None, max_val=None, float_ok=False):
            self._min = min_val
            self._max = max_val
            self._float_ok = float_ok

        def __call__(self, value: str) -> bool:
            from prompt_toolkit.validation import ValidationError as _PTKValidationError
            text = (value or "").strip()
            if not text:
                raise _PTKValidationError(message="Value is required.", cursor_position=0)
            try:
                val = float(text) if self._float_ok else int(text)
            except ValueError:
                raise _PTKValidationError(
                    message=f"Enter a {'decimal' if self._float_ok else 'whole'} number.",
                    cursor_position=len(value or ""),
                )
            if self._min is not None and val < self._min:
                raise _PTKValidationError(message=f"Minimum value is {self._min}.", cursor_position=len(value or ""))
            if self._max is not None and val > self._max:
                raise _PTKValidationError(message=f"Maximum value is {self._max}.", cursor_position=len(value or ""))
            return True

        def validate(self, document) -> None:
            self(document.text)

    # ---- Load current config and available voices -----------------------
    from .. import kenkui_api as kenkui

    try:
        cfg = kenkui.load_config(getattr(args, "path", None)).to_dict()
    except Exception as exc:
        console.print(f"[red]Error loading config: {exc}[/red]")
        return 1
    advanced_models = bool(getattr(args, "advanced_models", False))

    try:
        voices = kenkui.list_voices()
    except Exception as exc:
        console.print(f"[yellow]Warning: Could not list voices: {exc}[/yellow]")
        voices = []

    from InquirerPy import inquirer
    from .voice_metadata import voice_id, voice_label

    # ---- Voice choices ------------------------------------------------
    voice_choices = []
    for v in voices:
        voice_choices.append({"name": voice_label(v), "value": voice_id(v)})

    # ---- AI / NLP ------------------------------------------------------
    console.print("\n[bold cyan]── AI / NLP ──[/bold cyan]")

    ProviderCredentials = kenkui.ProviderCredentials
    load_provider_credentials = kenkui.load_provider_credentials
    save_provider_credentials = kenkui.save_provider_credentials
    from .model_discovery import default_model_for_provider, model_choices, normalize_model_for_provider
    existing_creds = load_provider_credentials()

    def _openrouter_strict_json(provider: str) -> bool:
        if provider != "openrouter":
            return False
        if not advanced_models:
            return True
        show_all = inquirer.confirm(
            message="Show OpenRouter models without strict JSON schema support?",
            default=False,
        ).execute()
        return not show_all

    def _pick_model(provider: str, api_key: str) -> str:
        require_strict_json_schema = _openrouter_strict_json(provider)
        choices = model_choices(
            provider,
            api_key,
            require_strict_json_schema=require_strict_json_schema,
        )
        default_model = default_model_for_provider(provider)
        if choices:
            choices.append({"name": "Enter model ID manually…", "value": "__custom__"})
            selected_model = inquirer.select(
                message="Default model:",
                choices=choices,
                default=default_model,
            ).execute()
            if selected_model != "__custom__":
                return normalize_model_for_provider(provider, selected_model)
        model = inquirer.text(
            message="Default model:",
            default=default_model,
        ).execute().strip() or default_model
        return normalize_model_for_provider(provider, model)

    def _pick_review_model(provider: str, api_key: str, current_model: str) -> str:
        choices = [{"name": "Disable resolver review", "value": ""}]
        choices.extend(
            model_choices(
                provider,
                api_key,
                require_strict_json_schema=_openrouter_strict_json(provider),
            )
        )
        if choices:
            choices.append({"name": "Enter model ID manually…", "value": "__custom__"})
            values = {choice["value"] for choice in choices}
            selected_model = inquirer.fuzzy(
                message="Attribution review model:",
                choices=choices,
                default=current_model if current_model in values else "",
                instruction="(type to filter, Enter to select)",
            ).execute()
            if selected_model != "__custom__":
                return normalize_model_for_provider(provider, selected_model)
        model = inquirer.text(
            message="Attribution review model (blank disables resolver review):",
            default=current_model,
        ).execute().strip()
        return normalize_model_for_provider(provider, model)

    while True:
        configured = ", ".join(
            f"{provider} ({cred.default_model or default_model_for_provider(provider)})"
            for provider, cred in sorted(existing_creds.items())
        ) or "none configured"
        console.print(f"[dim]Configured providers: {configured}[/dim]")
        action = inquirer.select(
            message="Provider credentials:",
            choices=[
                {"name": "List configured providers", "value": "list"},
                {"name": "Add/update provider", "value": "upsert"},
                {"name": "Remove provider", "value": "remove"},
                {"name": "Set default provider/model", "value": "default"},
                {"name": "Back", "value": "back"},
            ],
            default="back",
        ).execute()

        if action == "back":
            break
        if action == "list":
            table = Table(title="Configured NLP Providers", show_header=True)
            table.add_column("Provider")
            table.add_column("Default model")
            for provider, cred in sorted(existing_creds.items()):
                table.add_row(provider, cred.default_model or default_model_for_provider(provider))
            console.print(table)
            continue
        if action == "upsert":
            api_provider = inquirer.select(
                message="Select provider:",
                choices=["anthropic", "openai", "google", "litellm", "openrouter"],
                default=cfg.get("nlp_provider", "openrouter"),
            ).execute()
            api_key = inquirer.secret(
                message=f"Enter {api_provider} API key:",
            ).execute()
            api_model = _pick_model(api_provider, api_key)
            existing_creds[api_provider] = ProviderCredentials(
                api_key=api_key,
                default_model=api_model,
            )
            save_provider_credentials(existing_creds)
            console.print(f"[green]✓ Credentials for '{api_provider}' saved.[/green]")
            continue
        if action == "remove":
            if not existing_creds:
                console.print("[dim]No providers configured.[/dim]")
                continue
            api_provider = inquirer.select(
                message="Remove provider:",
                choices=sorted(existing_creds),
            ).execute()
            existing_creds.pop(api_provider, None)
            save_provider_credentials(existing_creds)
            console.print(f"[green]Removed '{api_provider}'.[/green]")
            continue
        if action == "default":
            provider_choices = ["ollama", *sorted(existing_creds)]
            api_provider = inquirer.select(
                message="Default NLP provider:",
                choices=provider_choices,
                default=cfg.get("nlp_provider", "ollama"),
            ).execute()
            if api_provider == "ollama":
                api_model = inquirer.text(
                    message="Default NLP model:",
                    default=cfg.get("nlp_model", "llama3.2"),
                ).execute().strip() or "llama3.2"
            else:
                cred = existing_creds[api_provider]
                api_model = _pick_model(api_provider, cred.api_key)
                existing_creds[api_provider] = ProviderCredentials(
                    api_key=cred.api_key,
                    default_model=api_model,
                )
                save_provider_credentials(existing_creds)
            cfg["nlp_provider"] = api_provider
            cfg["nlp_model"] = api_model
            console.print(f"[green]Default NLP provider set to '{api_provider}'.[/green]")

    # ---- Prompt each field --------------------------------------------

    console.print("\n[bold cyan]── System / Voice Library ──[/bold cyan]")

    workers = inquirer.text(
        message="Parallel TTS workers:",
        default=str(cfg.get("workers", max(2, multiprocessing.cpu_count() - 2))),
        validate=_RangeValidator(min_val=1, max_val=multiprocessing.cpu_count()),
        filter=lambda x: int(x.strip()),
    ).execute()

    console.print("\n[bold cyan]── Book & Output ──[/bold cyan]")

    default_output_dir = (
        inquirer.text(
            message="Default output directory (blank = same as ebook):",
            default=cfg.get("default_output_dir") or "",
        )
        .execute()
        .strip()
        or None
    )

    console.print("\n[bold cyan]── Narration ──[/bold cyan]")

    default_voice = inquirer.fuzzy(
        message="Default voice:",
        choices=voice_choices,
        default=cfg.get("default_voice", "alba"),
        max_height="40%",
    ).execute()

    console.print("\n[bold cyan]── Chapters ──[/bold cyan]")

    preset_choices = [
        {"name": "Content Only  (body chapters, skip front/back matter)", "value": "content-only"},
        {"name": "Main Chapters  (titled chapters only)", "value": "chapters-only"},
        {"name": "With Parts  (chapters + part headings)", "value": "with-parts"},
        {"name": "All  (every item in the ebook)", "value": "all"},
        {"name": "None  (skip all chapters)", "value": "none"},
    ]
    default_chapter_preset = inquirer.select(
        message="Default chapter preset:",
        choices=preset_choices,
        default=cfg.get("default_chapter_preset", "content-only"),
    ).execute()

    console.print("\n[bold cyan]── Generation & Audio ──[/bold cyan]")
    console.print("\n[bold cyan]── pocket-tts Quality ──[/bold cyan]")

    temp = inquirer.text(
        message="Temperature: 0.3=conservative/robotic, 0.7=balanced, 0.9=expressive/unstable [0.0–1.5]:",
        default=str(cfg.get("temp", 0.7)),
        validate=_RangeValidator(min_val=0.0, max_val=1.5, float_ok=True),
        filter=lambda x: float(x.strip()),
    ).execute()

    lsd_decode_steps = inquirer.text(
        message="Generation steps — higher = better quality, prosody & clarity (slower) [1–50]:",
        default=str(cfg.get("lsd_decode_steps", 1)),
        validate=_RangeValidator(min_val=1, max_val=50),
        filter=lambda x: int(x.strip()),
    ).execute()

    eos_threshold = inquirer.text(
        message=(
            "EOS threshold — cut-off sensitivity. "
            "Higher (e.g. -2.0) = later cut-off, good if audio truncates. "
            "Lower (e.g. -6.0) = earlier cut-off, use if there is babbling/silence. "
            "Default -4.0 [-10.0–0.0]:"
        ),
        default=str(cfg.get("eos_threshold", -4.0)),
        validate=_RangeValidator(min_val=-10.0, max_val=0.0, float_ok=True),
        filter=lambda x: float(x.strip()),
    ).execute()

    frames_after_eos_default = cfg.get("frames_after_eos") or 0
    frames_after_eos_raw = inquirer.text(
        message="Frames after EOS (0=auto ~3–20 frames, each frame=80ms; recommended: leave as 0=auto):",
        default=str(frames_after_eos_default),
        validate=_RangeValidator(min_val=0, max_val=50),
        filter=lambda x: int(x.strip()),
    ).execute()
    frames_after_eos: int | None = None if int(frames_after_eos_raw) == 0 else int(frames_after_eos_raw)

    noise_clamp_default = cfg.get("noise_clamp") or 0.0
    noise_clamp_raw = inquirer.text(
        message="Noise clamp (0=disabled, ~3.0 reduces audio glitches) [0.0–10.0]:",
        default=str(noise_clamp_default),
        validate=_RangeValidator(min_val=0.0, max_val=10.0, float_ok=True),
        filter=lambda x: float(x.strip()),
    ).execute()
    noise_clamp_val: float | None = None if noise_clamp_raw == 0.0 else noise_clamp_raw

    console.print("\n[bold cyan]── Timing & Pauses ──[/bold cyan]")

    pause_line_ms = inquirer.text(
        message="Pause between lines (ms):",
        default=str(cfg.get("pause_line_ms", 800)),
        validate=_RangeValidator(min_val=0),
        filter=lambda x: int(x.strip()),
    ).execute()

    pause_chapter_ms = inquirer.text(
        message="Pause between chapters (ms):",
        default=str(cfg.get("pause_chapter_ms", 2000)),
        validate=_RangeValidator(min_val=0),
        filter=lambda x: int(x.strip()),
    ).execute()

    pause_scene_break_ms = inquirer.text(
        message="Pause at scene breaks (ms) [0+]:",
        default=str(cfg.get("pause_scene_break_ms", 4000)),
        validate=_RangeValidator(min_val=0),
        filter=lambda x: int(x.strip()),
    ).execute()

    speak_chapter_titles = inquirer.confirm(
        message="Speak chapter titles aloud?",
        default=cfg.get("speak_chapter_titles", True),
    ).execute()

    pause_before_chapter_title_ms = cfg.get("pause_before_chapter_title_ms", 2000)
    pause_after_chapter_title_ms = cfg.get("pause_after_chapter_title_ms", 3000)
    if speak_chapter_titles:
        pause_before_chapter_title_ms = inquirer.text(
            message="Pause before chapter title (ms) [0+]:",
            default=str(cfg.get("pause_before_chapter_title_ms", 2000)),
            validate=_RangeValidator(min_val=0),
            filter=lambda x: int(x.strip()),
        ).execute()
        pause_after_chapter_title_ms = inquirer.text(
            message="Pause after chapter title (ms) [0+]:",
            default=str(cfg.get("pause_after_chapter_title_ms", 3000)),
            validate=_RangeValidator(min_val=0),
            filter=lambda x: int(x.strip()),
        ).execute()

    bitrate_choices = [
        {"name": "64k  (small files, lower quality)", "value": "64k"},
        {"name": "96k  (default)", "value": "96k"},
        {"name": "128k", "value": "128k"},
        {"name": "192k", "value": "192k"},
        {"name": "256k  (large files, high quality)", "value": "256k"},
    ]
    m4b_bitrate = inquirer.select(
        message="M4B output bitrate:",
        choices=bitrate_choices,
        default=cfg.get("m4b_bitrate", "96k"),
    ).execute()

    console.print("\n[bold cyan]── NLP / Speaker Attribution ──[/bold cyan]")

    nlp_model = (
        inquirer.text(
            message="Ollama model for speaker attribution (e.g. llama3.2, phi3:mini):",
            default=cfg.get("nlp_model", "llama3.2"),
        )
        .execute()
        .strip()
        or cfg.get("nlp_model", "llama3.2")
    )
    nlp_roster_model = (
        inquirer.text(
            message="Model for character discovery / roster extraction (leave blank to use attribution model):",
            default=cfg.get("nlp_roster_model", ""),
        )
        .execute()
        .strip()
    )

    execution_mode_choices = [
        {"name": "local   — run on this machine (spaCy/BookNLP + Ollama)", "value": "local"},
        {"name": "modal   — offload to Modal GPU cloud", "value": "modal"},
        {"name": "litellm — use configured cloud LLM API", "value": "litellm"},
    ]

    nlp_execution_mode = inquirer.select(
        message="NLP execution mode (entity clustering):",
        choices=execution_mode_choices,
        default=cfg.get("nlp_execution_mode", "local"),
    ).execute()

    openrouter_discovery_concurrency = inquirer.text(
        message="OpenRouter discovery concurrency [1-32]:",
        default=str(cfg.get("nlp_openrouter_discovery_concurrency", 4)),
        validate=_RangeValidator(min_val=1, max_val=32),
        filter=lambda x: int(x.strip()),
    ).execute()

    attribution_execution_mode = inquirer.select(
        message="Attribution execution mode (speaker attribution):",
        choices=execution_mode_choices,
        default=cfg.get("attribution_execution_mode", "local"),
    ).execute()

    openrouter_attribution_concurrency = inquirer.text(
        message="OpenRouter attribution concurrency [1-32]:",
        default=str(cfg.get("nlp_openrouter_attribution_concurrency", 4)),
        validate=_RangeValidator(min_val=1, max_val=32),
        filter=lambda x: int(x.strip()),
    ).execute()

    attribution_max_quotes_per_call = 0
    attribution_review_confidence = False
    review_model = ""
    nlp_confidence_threshold = 0
    if advanced_models:
        attribution_max_quotes_per_call = inquirer.text(
            message="Max quotes per attribution call [0 = disabled]:",
            default=str(cfg.get("nlp_attribution_max_quotes_per_call", 0)),
            validate=_RangeValidator(min_val=0),
            filter=lambda x: int(x.strip()),
        ).execute()

        attribution_review_confidence = inquirer.confirm(
            message="Request/preserve confidence in attribution review schema?",
            default=cfg.get("nlp_attribution_review_confidence", False),
        ).execute()

        review_provider = (
            cfg.get("nlp_attribution_provider")
            or cfg.get("nlp_provider")
            or "ollama"
        )
        review_api_key = ""
        if review_provider in existing_creds:
            review_api_key = existing_creds[review_provider].api_key
        review_model = _pick_review_model(
            review_provider,
            review_api_key,
            cfg.get("nlp_review_model", ""),
        )

        nlp_confidence_threshold = inquirer.text(
            message=(
                "Attribution confidence threshold [0–5] "
                "(0=disabled; >0 re-attributes quotes below this confidence level):"
            ),
            default=str(cfg.get("nlp_confidence_threshold", 0)),
            validate=_RangeValidator(min_val=0, max_val=5),
            filter=lambda x: int(x.strip()),
        ).execute()

    console.print("\n[bold cyan]── Text Preprocessing ──[/bold cyan]")

    apostrophe_mode_choices = [
        {"name": "expand_contractions  (expand all contractions — default)", "value": "expand_contractions"},
        {"name": "keep  (pass text unchanged — TTS handles it natively)", "value": "keep"},
        {"name": "remove_contractions  (strip apostrophe from contractions only)", "value": "remove_contractions"},
        {"name": "always_remove  (strip every apostrophe, including names)", "value": "always_remove"},
    ]
    apostrophe_mode = inquirer.select(
        message="Apostrophe/contraction mode:",
        choices=apostrophe_mode_choices,
        default=cfg.get("apostrophe_mode", "expand_contractions"),
    ).execute()

    # ---- Post-processing effects chain --------------------------------
    console.print("\n[bold cyan]── Audio Post-Processing ──[/bold cyan]")
    console.print("[dim](broadcast-quality effects chain)[/dim]")
    pp = cfg.get("post_processing") or {}

    enable_pp = inquirer.confirm(
        message="Enable audio post-processing?",
        default=pp.get("enabled", True),
    ).execute()

    if enable_pp:
        noise_reduce = inquirer.confirm(
            message="Enable noise reduction?",
            default=pp.get("noise_reduce", True),
        ).execute()

        noise_prop = pp.get("noise_reduce_prop_decrease", 0.8)
        if noise_reduce:
            noise_prop = inquirer.text(
                message="Noise reduction strength (0.0–1.0):",
                default=str(pp.get("noise_reduce_prop_decrease", 0.8)),
                validate=_RangeValidator(min_val=0.0, max_val=1.0, float_ok=True),
                filter=lambda x: float(x.strip()),
            ).execute()

        highpass_hz = inquirer.text(
            message="High-pass cutoff Hz (removes low-end rumble) [0–500]:",
            default=str(pp.get("highpass_hz", 80)),
            validate=_RangeValidator(min_val=0, max_val=500),
            filter=lambda x: int(x.strip()),
        ).execute()

        lowshelf_hz = inquirer.text(
            message="Low shelf Hz (boominess control) [50–1000]:",
            default=str(pp.get("lowshelf_hz", 250)),
            validate=_RangeValidator(min_val=50, max_val=1000),
            filter=lambda x: int(x.strip()),
        ).execute()
        lowshelf_db = inquirer.text(
            message="Low shelf gain dB (negative = cut) [-12.0–6.0]:",
            default=str(pp.get("lowshelf_db", -3.0)),
            validate=_RangeValidator(min_val=-12.0, max_val=6.0, float_ok=True),
            filter=lambda x: float(x.strip()),
        ).execute()

        presence_hz = inquirer.text(
            message="Presence boost Hz (speech clarity) [0–10000]:",
            default=str(pp.get("presence_hz", 3500)),
            validate=_RangeValidator(min_val=0, max_val=10000),
            filter=lambda x: int(x.strip()),
        ).execute()
        presence_db = inquirer.text(
            message="Presence boost dB [-6.0–9.0]:",
            default=str(pp.get("presence_db", 2.0)),
            validate=_RangeValidator(min_val=-6.0, max_val=9.0, float_ok=True),
            filter=lambda x: float(x.strip()),
        ).execute()

        deesser = inquirer.confirm(
            message="Enable de-esser (reduces harsh 'S' sounds)?",
            default=pp.get("deesser", True),
        ).execute()

        autogain = inquirer.confirm(
            message="Enable autogain (normalize each clip to a common volume level)?",
            default=pp.get("autogain", True),
        ).execute()

        autogain_target_lufs = pp.get("autogain_target_lufs", -23.0)
        if autogain:
            autogain_target_lufs = inquirer.text(
                message="Autogain target level (EBU R128 LUFS, e.g. -23.0) [-40.0 – -6.0]:",
                default=str(pp.get("autogain_target_lufs", -23.0)),
                validate=_RangeValidator(min_val=-40.0, max_val=-6.0, float_ok=True),
                filter=lambda x: float(x.strip()),
            ).execute()

        comp_thresh = inquirer.text(
            message="Compressor threshold dB [-40.0–0.0]:",
            default=str(pp.get("compressor_threshold_db", -18.0)),
            validate=_RangeValidator(min_val=-40.0, max_val=0.0, float_ok=True),
            filter=lambda x: float(x.strip()),
        ).execute()
        comp_ratio = inquirer.text(
            message="Compressor ratio (e.g. 3.0 = 3:1) [1.0–20.0]:",
            default=str(pp.get("compressor_ratio", 3.0)),
            validate=_RangeValidator(min_val=1.0, max_val=20.0, float_ok=True),
            filter=lambda x: float(x.strip()),
        ).execute()

        limiter_thresh = inquirer.text(
            message="Limiter threshold dB (safety ceiling) [-12.0–0.0]:",
            default=str(pp.get("limiter_threshold_db", -1.0)),
            validate=_RangeValidator(min_val=-12.0, max_val=0.0, float_ok=True),
            filter=lambda x: float(x.strip()),
        ).execute()

        normalize = inquirer.confirm(
            message="Normalize final output loudness? (Audible/ACX publishing)",
            default=pp.get("normalize", False),
        ).execute()

        normalize_target = pp.get("normalize_target_db", -3.0)
        normalize_lufs = pp.get("normalize_lufs")
        if normalize:
            norm_mode = inquirer.select(
                message="Normalization mode:",
                choices=[
                    {"name": "Peak  (-3.0 dBFS ceiling — good for M4B)", "value": "peak"},
                    {"name": "EBU R128  (-23 LUFS broadcast standard — Audible recommended)", "value": "ebu"},
                ],
                default="peak" if pp.get("normalize_lufs") is None else "ebu",
            ).execute()
            if norm_mode == "peak":
                normalize_target = inquirer.text(
                    message="Peak target dBFS (e.g. -3.0) [-12.0–0.0]:",
                    default=str(pp.get("normalize_target_db", -3.0)),
                    validate=_RangeValidator(min_val=-12.0, max_val=0.0, float_ok=True),
                    filter=lambda x: float(x.strip()),
                ).execute()
                normalize_lufs = None
            else:
                normalize_lufs = inquirer.text(
                    message="LUFS target (e.g. -23.0 for Audible) [-40.0 – -5.0]:",
                    default=str(pp.get("normalize_lufs") if pp.get("normalize_lufs") is not None else -23.0),
                    validate=_RangeValidator(min_val=-40.0, max_val=-5.0, float_ok=True),
                    filter=lambda x: float(x.strip()),
                ).execute()

        post_processing = {
            "enabled": True,
            "noise_reduce": noise_reduce,
            "noise_reduce_prop_decrease": float(noise_prop),
            "highpass_hz": int(highpass_hz),
            "lowshelf_hz": int(lowshelf_hz),
            "lowshelf_db": float(lowshelf_db),
            "presence_hz": int(presence_hz),
            "presence_db": float(presence_db),
            "deesser": deesser,
            "deesser_hz": pp.get("deesser_hz", 6500),
            "deesser_db": pp.get("deesser_db", -4.0),
            "autogain": autogain,
            "autogain_target_lufs": float(autogain_target_lufs),
            "compressor_threshold_db": float(comp_thresh),
            "compressor_ratio": float(comp_ratio),
            "compressor_attack_ms": pp.get("compressor_attack_ms", 5.0),
            "compressor_release_ms": pp.get("compressor_release_ms", 50.0),
            "limiter_threshold_db": float(limiter_thresh),
            "normalize": normalize,
            "normalize_target_db": normalize_target,
            "normalize_lufs": normalize_lufs,
        }
    else:
        post_processing = {**pp, "enabled": False}

    # ---- Credits chapter -----------------------------------------------
    console.print("\n[bold cyan]── Credits Chapter ──[/bold cyan]")
    console.print("[dim](synthesized audio appended to each audiobook)[/dim]")

    credits_enabled = inquirer.confirm(
        message="Append a credits chapter at the end of each audiobook?",
        default=cfg.get("credits_enabled", True),
    ).execute()

    credits_acknowledgements = ""
    credits_license = ""
    if credits_enabled:
        credits_acknowledgements = (
            inquirer.text(
                message="Acknowledgements text (blank = none):",
                default=cfg.get("credits_acknowledgements", ""),
            )
            .execute()
            .strip()
        )
        credits_license = (
            inquirer.text(
                message="License text (blank = none):",
                default=cfg.get("credits_license", ""),
            )
            .execute()
            .strip()
        )

    # ---- Confirmation summary -----------------------------------------
    console.print()
    tbl = Table(title="Config Summary", show_header=False, box=None)
    tbl.add_column("Field", style="bold", width=28)
    tbl.add_column("Value")
    tbl.add_row("Workers", str(workers))
    tbl.add_row("Default output dir", default_output_dir or "(same as ebook)")
    tbl.add_row("Default voice", default_voice)
    tbl.add_row("Default chapter preset", default_chapter_preset)
    tbl.add_row("Temperature", str(temp))
    tbl.add_row("Generation steps", str(lsd_decode_steps))
    tbl.add_row("EOS threshold", str(eos_threshold))
    tbl.add_row("Frames after EOS", "auto" if frames_after_eos is None else str(frames_after_eos))
    tbl.add_row("Noise clamp", "disabled" if noise_clamp_val is None else str(noise_clamp_val))
    tbl.add_row("Pause between lines", f"{pause_line_ms} ms")
    tbl.add_row("Pause between chapters", f"{pause_chapter_ms} ms")
    tbl.add_row("Pause at scene breaks", f"{pause_scene_break_ms} ms")
    tbl.add_row("Speak chapter titles", "yes" if speak_chapter_titles else "no")
    if speak_chapter_titles:
        tbl.add_row("  Pause before title", f"{pause_before_chapter_title_ms} ms")
        tbl.add_row("  Pause after title", f"{pause_after_chapter_title_ms} ms")
    tbl.add_row("M4B bitrate", m4b_bitrate)
    tbl.add_row("NLP model", nlp_model)
    tbl.add_row("NLP roster model", nlp_roster_model or f"(same as NLP model: {nlp_model})")
    tbl.add_row("NLP execution mode", nlp_execution_mode)
    tbl.add_row("OpenRouter discovery concurrency", str(openrouter_discovery_concurrency))
    tbl.add_row("Attribution execution mode", attribution_execution_mode)
    tbl.add_row("OpenRouter concurrency", str(openrouter_attribution_concurrency))
    if advanced_models:
        tbl.add_row("Attribution quote cap", str(attribution_max_quotes_per_call))
        tbl.add_row("Attribution confidence", "yes" if attribution_review_confidence else "no")
        tbl.add_row("Attribution review model", review_model or "(disabled)")
        tbl.add_row("Attribution confidence threshold", str(nlp_confidence_threshold) if nlp_confidence_threshold else "0 (disabled)")
    tbl.add_row("Apostrophe mode", apostrophe_mode)
    tbl.add_row("Credits chapter", "on" if credits_enabled else "off")
    tbl.add_row("Post-processing", "on" if post_processing["enabled"] else "off")
    if post_processing["enabled"]:
        tbl.add_row("  Noise reduction", "on" if post_processing["noise_reduce"] else "off")
        tbl.add_row("  De-esser", "on" if post_processing["deesser"] else "off")
        tbl.add_row("  Autogain", "on" if post_processing["autogain"] else "off")
        tbl.add_row("  Normalize output", "on" if post_processing["normalize"] else "off")
    console.print(tbl)
    console.print()

    confirmed = inquirer.confirm(message="Save this config?", default=True).execute()
    if not confirmed:
        console.print("Cancelled.")
        return 0

    # ---- Build updated config and save locally -----------------
    updated = {
        **cfg,
        "workers": int(workers),
        "m4b_bitrate": m4b_bitrate,
        "pause_line_ms": int(pause_line_ms),
        "pause_chapter_ms": int(pause_chapter_ms),
        "pause_scene_break_ms": int(pause_scene_break_ms),
        "speak_chapter_titles": speak_chapter_titles,
        "pause_before_chapter_title_ms": int(pause_before_chapter_title_ms),
        "pause_after_chapter_title_ms": int(pause_after_chapter_title_ms),
        "temp": float(temp),
        "lsd_decode_steps": int(lsd_decode_steps),
        "noise_clamp": noise_clamp_val,
        "eos_threshold": float(eos_threshold),
        "frames_after_eos": frames_after_eos,
        "default_voice": default_voice,
        "default_chapter_preset": default_chapter_preset,
        "default_output_dir": default_output_dir,
        "nlp_model": nlp_model,
        "nlp_roster_model": nlp_roster_model,
        "nlp_execution_mode": nlp_execution_mode,
        "nlp_openrouter_discovery_concurrency": int(openrouter_discovery_concurrency),
        "attribution_execution_mode": attribution_execution_mode,
        "nlp_openrouter_attribution_concurrency": int(openrouter_attribution_concurrency),
        "nlp_attribution_max_quotes_per_call": int(attribution_max_quotes_per_call),
        "nlp_attribution_review_confidence": bool(attribution_review_confidence),
        "nlp_review_model": review_model,
        "nlp_confidence_threshold": int(nlp_confidence_threshold),
        "apostrophe_mode": apostrophe_mode,
        "credits_enabled": credits_enabled,
        "credits_acknowledgements": credits_acknowledgements,
        "credits_license": credits_license,
        "post_processing": post_processing,
    }

    try:
        updated_config = kenkui.AppConfig.from_dict(updated)
    except Exception as exc:
        console.print(f"[red]Invalid config value: {exc}[/red]")
        return 1

    try:
        kenkui.save_config(updated_config, getattr(args, "path", None))
    except Exception as exc:
        console.print(f"[red]Error saving config: {exc}[/red]")
        return 1

    console.print("[green]Config saved.[/green]")
    return 0
