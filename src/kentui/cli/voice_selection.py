"""Voice selection: voice choices, narrator/character assignment, series, multi-voice."""

from __future__ import annotations

import random
from typing import TYPE_CHECKING

from rich.table import Table

from .. import kenkui_api as kenkui
from ..console import console
from .nlp_configuration import _prompt_nlp_provider
from .wizard_flow import _wizard_execute

if TYPE_CHECKING:
    from .state import WizardState

# ---------------------------------------------------------------------------
# Session-scoped voice-list cache
# ---------------------------------------------------------------------------

_voice_cache: list | None = None


class _SessionVoiceCache:
    """Cache kenkui.list_voices() for the duration of one wizard session."""

    @staticmethod
    def get_all() -> list:
        global _voice_cache
        if _voice_cache is None:
            _voice_cache = kenkui.list_voices()
        return _voice_cache

    @staticmethod
    def get_by_gender(gender: str) -> list:
        voices = _SessionVoiceCache.get_all()
        gender_lower = gender.lower()
        return [v for v in voices if (getattr(v, "gender", None) or "").lower() == gender_lower]


def invalidate_voice_cache() -> None:
    """Reset the session voice cache so the next call re-fetches from the API."""
    global _voice_cache
    _voice_cache = None


# ---------------------------------------------------------------------------


def _build_voice_choices() -> list[dict]:
    """Return InquirerPy-compatible choice list for voice selection (local registry)."""
    from .voice_metadata import voice_id, voice_label, voice_source_group

    choices: list[dict] = []
    voices = _SessionVoiceCache.get_all()

    def _by_source(source: str):
        return [v for v in voices if voice_source_group(v) == source]

    compiled = _by_source("compiled")
    if compiled:
        choices.append({"name": "── Compiled voices ──────────────────────", "value": "__sep__", "disabled": True})
        for v in compiled:
            choices.append({"name": voice_label(v), "value": voice_id(v)})

    builtins = _by_source("builtin")
    if builtins:
        choices.append({"name": "── Built-in voices ──────────────────────", "value": "__sep__", "disabled": True})
        for v in builtins:
            choices.append({"name": voice_label(v), "value": voice_id(v)})

    custom = _by_source("custom")
    if custom:
        choices.append({"name": "── Custom voices ────────────────────────", "value": "__sep__", "disabled": True})
        for v in custom:
            choices.append({"name": voice_label(v), "value": voice_id(v)})

    choices.append({"name": "Custom path or hf:// URL…", "value": "__custom__"})
    return choices


def _prompt_voice(default: str = "alba", message: str = "Select voice:") -> str:
    """Prompt the user to select a voice; returns voice string."""
    from InquirerPy import inquirer

    choices = _build_voice_choices()
    voice = _wizard_execute(inquirer.fuzzy(
        message=message,
        choices=choices,
        default=default,
        max_height="40%",
    ))

    if voice == "__custom__":
        voice = _wizard_execute(
            inquirer.text(message="Enter file path or hf:// URL:")
        ).strip()

    return voice


def _check_hf_auth(voice: str) -> None:
    """If the voice requires HuggingFace auth, prompt for token if needed."""
    from InquirerPy import inquirer
    from .. import kenkui_api as kenkui

    if not kenkui.is_custom_voice(voice):
        return

    HF_TOKEN_URL = "https://huggingface.co/settings/tokens"

    try:
        status = kenkui.get_huggingface_status()
        if status.authenticated:
            return

        console.print()
        console.print("[yellow]This voice requires a free HuggingFace account.[/yellow]")
        console.print(f"  Token page: [link={HF_TOKEN_URL}]{HF_TOKEN_URL}[/link]")
        console.print()

        for attempt in range(3):
            token = _wizard_execute(inquirer.secret(message="Paste your HuggingFace token (hf_…):")).strip()
            result = kenkui.authenticate_huggingface(token)
            if getattr(result, "authenticated", False):
                username = getattr(result, "username", "")
                console.print(f"[green]Logged in as {username}[/green]")
                return
            err = getattr(result, "error", "Authentication failed.")
            console.print(f"[red]{err}[/red]")
            if attempt < 2:
                console.print("Please try again.")

        console.print("[red]Could not authenticate. Custom voices may not work.[/red]")
    except Exception as exc:
        console.print(f"[yellow]HuggingFace auth check failed ({exc}). Continuing without auth.[/yellow]")


def _top_gender_matched_voice(characters, default_voice: str) -> str:
    """Return a voice that matches the gender dominant in the top roles."""
    from .. import kenkui_api as kenkui
    return kenkui.recommend_narrator(characters, excluded=[], default_voice=default_voice)


def _character_prominence(character) -> int:
    for attr in ("quote_count", "mention_count", "prominence"):
        value = getattr(character, attr, 0) or 0
        if value:
            return int(value)
    return 0


def _gender_bucket(pronoun: str | None) -> str:
    raw = (pronoun or "").strip().lower()
    for segment in raw.split("/"):
        segment = segment.strip()
        if segment in {"he", "him", "his", "male"}:
            return "male"
        if segment in {"she", "her", "hers", "female"}:
            return "female"
    return "other"


def _assignment_voice_pools(excluded_voices: list[str] | None = None) -> dict[str, list[str]]:
    from .voice_metadata import voice_excluded, voice_id

    excluded = set(excluded_voices or [])
    pools: dict[str, list[str]] = {"male": [], "female": [], "other": []}
    for voice in _SessionVoiceCache.get_all():
        vid = voice_id(voice)
        if not vid or vid in excluded or voice_excluded(voice):
            continue
        gender = _gender_bucket(getattr(voice, "gender", None))
        pools[gender].append(vid)
    return pools


def _shuffled_pool(voices: list[str], rng: random.Random) -> list[str]:
    shuffled = list(dict.fromkeys(voices))
    rng.shuffle(shuffled)
    return shuffled


def _assign_from_pool(
    characters: list,
    pool: list[str],
    *,
    fallback_voice: str,
    rng: random.Random,
) -> dict[str, str]:
    assigned: dict[str, str] = {}
    if not characters:
        return assigned
    if not pool:
        return {
            getattr(ch, "character_id", getattr(ch, "display_name", "")): fallback_voice
            for ch in characters
            if getattr(ch, "character_id", getattr(ch, "display_name", ""))
        }

    current_pool = _shuffled_pool(pool, rng)
    for index, ch in enumerate(characters):
        if index > 0 and index % len(current_pool) == 0:
            current_pool = _shuffled_pool(pool, rng)
        character_id = getattr(ch, "character_id", None) or getattr(ch, "display_name", "")
        if character_id:
            assigned[character_id] = current_pool[index % len(current_pool)]
    return assigned


def _auto_assign_voices(
    characters,
    narrator_voice: str,
    excluded_voices: "list[str] | None" = None,
) -> "tuple[dict[str, str], list[tuple[str, str]]]":
    """Auto-assign voices by prominence, with randomized gender-matched pools."""
    try:
        rng = random.SystemRandom()
        excluded = [narrator_voice, *(excluded_voices or [])]
        pools = _assignment_voice_pools(excluded)
        combined_pool = _shuffled_pool(
            [*pools["male"], *pools["female"], *pools["other"]],
            rng,
        )
        by_gender: dict[str, list] = {"male": [], "female": [], "other": []}
        for ch in sorted(characters, key=_character_prominence, reverse=True):
            by_gender[_gender_bucket(getattr(ch, "gender_pronoun", None))].append(ch)

        speaker_voices: dict[str, str] = {}
        speaker_voices.update(
            _assign_from_pool(
                by_gender["male"],
                pools["male"] or combined_pool,
                fallback_voice=narrator_voice,
                rng=rng,
            )
        )
        speaker_voices.update(
            _assign_from_pool(
                by_gender["female"],
                pools["female"] or combined_pool,
                fallback_voice=narrator_voice,
                rng=rng,
            )
        )
        speaker_voices.update(
            _assign_from_pool(
                by_gender["other"],
                combined_pool,
                fallback_voice=narrator_voice,
                rng=rng,
            )
        )
        return speaker_voices, []
    except Exception as exc:
        console.print(f"[red]Could not auto-assign voices: {exc}[/red]")
        return {}, []


def _make_character_review_label(
    ch,
    voice: str,
    pinned: "set[str]",
    series_name: "str | None" = None,
) -> str:
    """Build a display label for the character review list."""
    from .. import kenkui_api as kenkui
    format_character_review_label = kenkui.format_character_review_label
    return format_character_review_label(ch, voice, pinned=pinned, series_name=series_name)


def _prompt_character_voice_review(
    speaker_voices: dict[str, str],
    characters,
    narrator_voice: str,
    pinned: "set[str] | None" = None,
    series_name: "str | None" = None,
    unresolved_conflicts: "list[tuple[str, str]] | None" = None,
) -> dict[str, str]:
    """Show a reference table, then review each character via an InquirerPy list."""
    from InquirerPy import inquirer
    from .. import kenkui_api as kenkui

    annotate_voice_choices = kenkui.annotate_voice_choices
    build_character_review_choices = kenkui.build_character_review_choices
    format_character_review_label = kenkui.format_character_review_label
    build_voice_users = kenkui.build_voice_users
    format_unresolved_conflict_warnings = kenkui.format_unresolved_conflict_warnings

    _pinned = pinned or set()
    for warning in format_unresolved_conflict_warnings(unresolved_conflicts, _pinned):
        console.print(f"[yellow]⚠ {warning}[/yellow]")
    if unresolved_conflicts:
        console.print()

    all_voice_choices = _build_voice_choices()
    voice_choices = [c for c in all_voice_choices if c.get("value") != narrator_voice]
    if not voice_choices:
        voice_choices = all_voice_choices

    tbl = Table(title="Characters", show_header=True)
    tbl.add_column("Character ID", style="dim")
    tbl.add_column("Name")
    tbl.add_column("Mentions", justify="right")
    tbl.add_column("Gender")
    tbl.add_column("Voice", style="bold cyan")

    def _annotated_voice_choices(exclude_char_name: str | None = None) -> list[dict]:
        voice_users = build_voice_users(speaker_voices, characters)
        return annotate_voice_choices(
            voice_choices,
            voice_users,
            exclude_char_name=exclude_char_name,
        )

    review_choices = build_character_review_choices(
        characters,
        speaker_voices,
        narrator_voice,
        pinned=_pinned,
        series_name=series_name,
    )

    while True:
        accept = _wizard_execute(inquirer.confirm(
            message="Accept these voice assignments?",
            default=True,
        ))
        if accept:
            break

        chosen = _wizard_execute(inquirer.select(
            message="Select a character to re-assign:",
            choices=review_choices,
            max_height="40%",
        ))

        ch = next((c for c in characters if c.character_id == chosen), None)
        exclude_name = ch.display_name if ch else chosen

        new_voice = _wizard_execute(inquirer.fuzzy(
            message=f"Voice for {chosen}:",
            choices=_annotated_voice_choices(exclude_char_name=exclude_name),
            default=speaker_voices.get(chosen, narrator_voice),
            max_height="40%",
        ))

        if new_voice == "__custom__":
            new_voice = _wizard_execute(
                inquirer.text(message="Enter path or hf:// URL:")
            ).strip()

        speaker_voices[chosen] = new_voice

        for rc in review_choices:
            if rc["value"] == chosen:
                if ch is not None:
                    rc["name"] = format_character_review_label(
                        ch,
                        new_voice,
                        pinned=_pinned,
                        series_name=series_name,
                    )
                break

    return speaker_voices


def _print_voice_assignment_summary(speaker_voices: dict[str, str], characters) -> None:
    """Print a compact assignment summary before attribution starts."""
    rows = []
    for ch in characters:
        character_id = getattr(ch, "character_id", "")
        if not character_id:
            continue
        name = getattr(ch, "display_name", None) or character_id
        rows.append(f"{name} → {speaker_voices.get(character_id, speaker_voices.get(name, ''))}")
    if not rows:
        return
    shown = rows[:8]
    suffix = f" (+{len(rows) - len(shown)} more)" if len(rows) > len(shown) else ""
    console.print(f"[dim]Voice assignments: {', '.join(shown)}{suffix}[/dim]")


def _prompt_multivoice_character_voices(
    scan_result,
    default_voice: str,
    inherited_voices: "dict[str, str] | None" = None,
    pinned: "set[str] | None" = None,
    series_name: "str | None" = None,
    excluded_voices: "list[str] | None" = None,
    mode: "str | None" = None,
    simple_male_voice: "str | None" = None,
    simple_female_voice: "str | None" = None,
) -> dict[str, str]:
    """Run the full multi-voice character assignment flow.

    If *mode* is provided (collected upfront in the wizard), the
    Simple/Advanced prompt is skipped. For simple mode, if both
    *simple_male_voice* and *simple_female_voice* are provided the
    per-gender voice prompts are also skipped.

    Returns a dict mapping character_id (including "NARRATOR") to voice name.
    """
    from InquirerPy import inquirer
    from .. import kenkui_api as kenkui
    merge_speaker_voices = kenkui.merge_speaker_voices

    characters = scan_result.characters
    if not characters:
        console.print(
            "[yellow]No characters found by the NLP pipeline. Using narrator voice for all.[/yellow]"
        )
        narrator_voice = _prompt_voice(default=default_voice, message="Fallback voice for NARRATOR:")
        return {"NARRATOR": narrator_voice}

    narrator_voice = default_voice
    _check_hf_auth(narrator_voice)

    # Determine assignment mode — use pre-collected value if available.
    if mode is None:
        mode = _wizard_execute(inquirer.select(
            message="Character voice assignment mode:",
            choices=[
                {
                    "name": "Simple   — all males → one voice, all females → another",
                    "value": "simple",
                },
                {
                    "name": "Advanced — individual voice per character",
                    "value": "advanced",
                },
            ],
        ))

    if mode == "simple":
        if simple_male_voice and simple_female_voice:
            from .. import kenkui_api as kenkui
            assign_simple_cast = kenkui.assign_simple_cast
            return assign_simple_cast(
                roster=characters,
                narrator_voice=narrator_voice,
                male_voice=simple_male_voice,
                female_voice=simple_female_voice,
            )
        return _prompt_simple_voice_assignment(characters, narrator_voice)

    speaker_voices, unresolved_conflicts = _auto_assign_voices(
        characters, narrator_voice, excluded_voices=excluded_voices
    )

    speaker_voices = merge_speaker_voices(speaker_voices, inherited_voices)
    _print_voice_assignment_summary(speaker_voices, characters)
    return speaker_voices


def _run_series_setup(
    fast_result=None,
    mode: str = "multi",
    prompts: "list | None" = None,
    _roster_candidates: "list | None" = None,
) -> "tuple":
    """Prompt for series selection and compute inherited voice assignments.

    Returns (manifest, inherited_voices, pinned).
    """
    from .. import kenkui_api as kenkui

    SeriesManifest = kenkui.SeriesManifest
    build_manifest_from_predecessor = kenkui.build_manifest_from_predecessor
    list_roster_candidates = kenkui.list_roster_candidates
    load_series = kenkui.load_local_series
    match_characters = kenkui.match_characters
    save_series = kenkui.save_local_series
    slugify = kenkui.slugify

    if mode != "multi":
        return None, {}, set()

    if prompts is None:
        from InquirerPy import inquirer

        console.print()
        wants_series = _wizard_execute(inquirer.confirm(
            message="Is this book part of a series?",
            default=False,
        ))
        if not wants_series:
            return None, {}, set()

        series_choices = [{"name": s.name, "value": s.slug} for s in kenkui.list_local_series()]
        series_choices.append({"name": "[ + New series ]", "value": "__new__"})

        chosen_slug = _wizard_execute(inquirer.select(
            message="Select series:",
            choices=series_choices,
        ))

        if chosen_slug != "__new__":
            manifest = load_series(chosen_slug)
        else:
            candidates = list_roster_candidates()
            seed_idx: int | None = None
            if candidates:
                candidate_choices = [
                    {"name": "[ Fresh start — no predecessor ]", "value": -1},
                ] + [
                    {"name": c["title"] or c["hash"][:8], "value": i}
                    for i, c in enumerate(candidates)
                ]
                seed_idx = _wizard_execute(inquirer.select(
                    message="Seed from a previously processed book? (optional)",
                    choices=candidate_choices,
                ))

            series_name = _wizard_execute(inquirer.text(
                message="Series name:",
                default=candidates[seed_idx]["title"] if seed_idx is not None and seed_idx >= 0 else "",
            )).strip()

            if seed_idx is not None and seed_idx >= 0:
                manifest = build_manifest_from_predecessor(candidates[seed_idx], series_name)
            else:
                manifest = SeriesManifest(
                    name=series_name,
                    slug=slugify(series_name),
                    updated_at="",
                    characters=[],
                )

        save_series(manifest)

    else:
        _p = iter(prompts)
        wants_series_val = next(_p, None)
        if wants_series_val != "yes":
            return None, {}, set()

        chosen = next(_p, None)
        if chosen == "new":
            candidates = _roster_candidates or list_roster_candidates()
            idx = next(_p, -1)
            series_name = next(_p, "Test Series")
            if candidates and idx >= 0:
                manifest = build_manifest_from_predecessor(candidates[idx], series_name)
            else:
                manifest = SeriesManifest(
                    name=series_name,
                    slug=slugify(series_name),
                    updated_at="",
                    characters=[],
                )
        else:
            manifest = load_series(chosen)

        if manifest is None:
            return None, {}, set()
        save_series(manifest)

    if fast_result is not None:
        inherited_voices, pinned = match_characters(fast_result.characters, fast_result, manifest)
    else:
        inherited_voices, pinned = {}, set()
    return manifest, inherited_voices, pinned


def _check_multivoice_requirements(app_config=None) -> bool:
    """Check multivoice readiness locally and show status table.

    Returns True if all requirements are met or the user chooses to continue anyway.
    """
    from InquirerPy import inquirer
    from rich.table import Table
    from rich.text import Text

    nlp_provider = getattr(app_config, "nlp_provider", "ollama") if app_config else "ollama"

    if nlp_provider != "ollama":
        import os

        from .. import kenkui_api as kenkui
        creds = kenkui.load_provider_credentials()
        provider_cred = creds.get(nlp_provider)
        env_var = {
            "anthropic": "ANTHROPIC_API_KEY",
            "google": "GEMINI_API_KEY",
            "openai": "OPENAI_API_KEY",
            "openrouter": "OPENROUTER_API_KEY",
        }.get(nlp_provider)
        override_var = {
            "anthropic": "KENKUI_ANTHROPIC_API_KEY",
            "google": "KENKUI_GOOGLE_API_KEY",
            "openai": "KENKUI_OPENAI_API_KEY",
            "openrouter": "KENKUI_OPENROUTER_API_KEY",
        }.get(nlp_provider)
        cred_ok = bool(
            (provider_cred and provider_cred.api_key)
            or (env_var and os.environ.get(env_var))
            or (override_var and os.environ.get(override_var))
        )

        checks: list[tuple[str, bool, str]] = [
            (
                f"{nlp_provider} runnable API key",
                cred_ok,
                "Run: kentui config" if not cred_ok else "",
            ),
        ]
        tbl = Table(title=f"Multi-Voice Requirements ({nlp_provider})", show_header=True, header_style="bold")
        tbl.add_column("Requirement", min_width=30)
        tbl.add_column("Status", width=10)
        tbl.add_column("Fix", overflow="fold")
        for name, ok, fix in checks:
            row_status = Text("✓ Ready", style="green") if ok else Text("✗ Missing", style="red bold")
            tbl.add_row(name, row_status, fix)
        console.print(tbl)

        all_ok = all(ok for _, ok, _ in checks)
        if all_ok:
            return True

        proceed = _wizard_execute(inquirer.confirm(
            message="Continue anyway? (will fail at runtime if the provider cannot authenticate)",
            default=False,
        ))
        return proceed

    # Ollama provider: check spaCy + Ollama server locally.
    spacy_ok = False
    ollama_ok = False
    message = ""

    try:
        import spacy
        spacy.load("en_core_web_sm")
        spacy_ok = True
    except Exception:
        pass

    try:
        import urllib.request
        urllib.request.urlopen("http://localhost:11434/api/tags", timeout=2)
        ollama_ok = True
    except Exception:
        pass

    ollama_checks: list[tuple[str, bool, str]] = [
        (
            "spaCy model (en_core_web_sm)",
            spacy_ok,
            "python -m spacy download en_core_web_sm" if not spacy_ok else "",
        ),
        (
            "Ollama server",
            ollama_ok,
            "Start with: ollama serve" if not ollama_ok else "",
        ),
    ]

    tbl = Table(title="Multi-Voice Requirements", show_header=True, header_style="bold")
    tbl.add_column("Requirement", min_width=30)
    tbl.add_column("Status", width=10)
    tbl.add_column("Fix", overflow="fold")
    for name, ok, fix in ollama_checks:
        row_status = Text("✓ Ready", style="green") if ok else Text("✗ Missing", style="red bold")
        tbl.add_row(name, row_status, fix)
    console.print(tbl)

    if message:
        console.print(f"[dim]{message}[/dim]")

    all_ok = all(ok for _, ok, _ in ollama_checks)
    if all_ok:
        return True

    proceed = _wizard_execute(inquirer.confirm(
        message="Continue anyway? (the job will attempt to satisfy missing requirements at runtime)",
        default=False,
    ))
    return proceed


def _prompt_simple_voice_assignment(characters, narrator_voice: str) -> dict[str, str]:
    """Simple mode: all males → one voice, all females → another."""
    from .. import kenkui_api as kenkui

    male_voice, female_voice = _prompt_simple_voice_pair(narrator_voice)
    return kenkui.assign_simple_cast(
        roster=characters,
        narrator_voice=narrator_voice,
        male_voice=male_voice,
        female_voice=female_voice,
    )


def _prompt_simple_voice_pair(narrator_voice: str, defaults: dict | None = None) -> tuple[str, str]:
    """Prompt for the two simple-mode character voices before roster discovery."""
    from .voice_metadata import voice_id

    male_voices = [voice_id(v) for v in _SessionVoiceCache.get_by_gender("Male")]
    female_voices = [voice_id(v) for v in _SessionVoiceCache.get_by_gender("Female")]

    male_pool = [v for v in male_voices if v != narrator_voice] or male_voices
    female_pool = [v for v in female_voices if v != narrator_voice] or female_voices

    male_voice = _prompt_voice(
        default=(defaults or {}).get("simple_male_voice") or (male_pool[0] if male_pool else "alba"),
        message="Voice for all male characters:",
    )
    female_voice = _prompt_voice(
        default=(defaults or {}).get("simple_female_voice") or (female_pool[0] if female_pool else "alba"),
        message="Voice for all female characters:",
    )

    return male_voice, female_voice


def _setup_multi_voice(state: WizardState, app_config) -> WizardState:
    """Configure multi-voice mode with deferred NLP scan. Returns updated state.

    The character scan and voice assignment happen at job submission time (after
    the wizard) in cmd_add. This function only collects NLP provider/model,
    narrator fallback voice, and optional series slug.
    """
    from .state import apply_multi_voice_setup

    provider, nlp_model = _prompt_nlp_provider(app_config)
    scan_config = app_config.model_copy(update={"nlp_provider": provider, "nlp_model": nlp_model})

    if not _check_multivoice_requirements(scan_config):
        return state

    voice = state.get("voice", getattr(app_config, "default_voice", "alba"))
    console.print()
    console.print("[bold]Select fallback narrator voice:[/bold]")
    narrator_voice = _prompt_voice(default=voice, message="NARRATOR fallback voice:")
    _check_hf_auth(narrator_voice)

    manifest, series_slug = _prompt_series_slug()

    return apply_multi_voice_setup(
        {**state, "voice": narrator_voice},
        speaker_voices={"NARRATOR": narrator_voice},
        roster_cache_path=None,
        manifest=manifest,
        nlp_provider=provider,
        nlp_model=nlp_model,
    )


def _prompt_series_slug() -> "tuple[object | None, str | None]":
    """Prompt for series membership without running a character scan.

    Returns (manifest_or_None, slug_or_None).
    """
    from InquirerPy import inquirer
    from .. import kenkui_api as kenkui

    console.print()
    wants_series = _wizard_execute(inquirer.confirm(
        message="Is this book part of a series?",
        default=False,
    ))
    if not wants_series:
        return None, None

    series_choices = [{"name": s.name, "value": s.slug} for s in kenkui.list_local_series()]
    series_choices.append({"name": "[ + New series ]", "value": "__new__"})

    chosen_slug = _wizard_execute(inquirer.select(
        message="Select series:",
        choices=series_choices,
    ))

    if chosen_slug == "__new__":
        series_name = _wizard_execute(inquirer.text(message="Series name:")).strip()
        if not series_name:
            return None, None
        slug = kenkui.slugify(series_name)
        manifest = kenkui.SeriesManifest(name=series_name, slug=slug, updated_at="", characters=[])
        return manifest, slug

    return None, chosen_slug


def _edit_series(state: WizardState) -> WizardState:
    """Top-level series editor for the confirmation screen."""
    from InquirerPy import inquirer

    current_slug = state.get("series_slug")
    current_manifest = state.get("_series_manifest")
    current_name = getattr(current_manifest, "name", None) or current_slug or "None"

    choices = []
    if current_slug:
        choices.extend([
            {"name": f"Keep current ({current_name})", "value": "keep"},
            {"name": "Change series…", "value": "change"},
            {"name": "Remove series link", "value": "clear"},
            {"name": "Back", "value": "back"},
        ])
    else:
        choices.extend([
            {"name": "Set series…", "value": "change"},
            {"name": "Back", "value": "back"},
        ])

    action = _wizard_execute(inquirer.select(
        message="Series",
        choices=choices,
    ))

    if action == "clear":
        return {**state, "series_slug": None, "_series_manifest": None}
    if action == "change":
        manifest, series_slug = _prompt_series_slug()
        return {**state, "series_slug": series_slug, "_series_manifest": manifest}
    return state


def _edit_narrator_voice(state: WizardState, app_config) -> WizardState:
    """Prompt for the job's narrator/fallback voice and update state."""
    from .state import set_job_value

    voice = _prompt_voice(
        default=state.get("voice", app_config.default_voice),
        message="Select narrator / fallback voice:",
    )
    new_state = set_job_value(state, "voice", voice)
    if state.get("narration_mode") == "multi":
        speaker_voices = dict(state.get("speaker_voices") or {})
        speaker_voices["NARRATOR"] = voice
        new_state["speaker_voices"] = speaker_voices
    return new_state


def _edit_voice_assignment_mode(state: WizardState, app_config) -> WizardState:
    """Prompt for voice assignment mode (simple/advanced) and, if simple, pick male/female voices."""
    from InquirerPy import inquirer

    narrator_voice = state.get("voice", getattr(app_config, "default_voice", "alba"))
    current_mode = state.get("voice_assignment_mode", "advanced")

    mode = _wizard_execute(inquirer.select(
        message="Character voice assignment mode:",
        choices=[
            {"name": "Simple   — all males → one voice, all females → another", "value": "simple"},
            {"name": "Advanced — individual voice per character", "value": "advanced"},
        ],
        default=current_mode,
    ))
    if mode is None:
        return state

    state = {**state, "voice_assignment_mode": mode}

    if mode == "simple":
        male_voice, female_voice = _prompt_simple_voice_pair(narrator_voice, state)
        state = {**state, "simple_male_voice": male_voice, "simple_female_voice": female_voice}
    else:
        # Clear any stale simple-mode voices when switching to advanced.
        state = {k: v for k, v in state.items() if k not in ("simple_male_voice", "simple_female_voice")}

    return state
