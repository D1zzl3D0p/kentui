"""Pure state transforms for kentui wizard/profile flows."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, TypedDict

from .. import kenkui_api
from .model_discovery import normalize_model_for_provider


class _WizardStateRequired(TypedDict):
    """Required keys always present after init_confirmation_state."""

    _book_path: Path
    _app_config: Any
    _sources: dict[str, str]
    _advanced_models: bool
    _series_manifest: Any
    voice: str
    narration_mode: str
    job_nlp_provider: str
    job_nlp_model: str
    job_character_discovery_method: str
    job_openrouter_discovery_concurrency: int
    job_attribution_provider: str | None
    job_attribution_model: str | None
    job_attribution_execution_mode: str | None
    job_openrouter_attribution_concurrency: int
    job_attribution_max_quotes_per_call: int
    job_attribution_review_confidence: bool
    job_attribution_review_model: str
    tts_execution_mode: str
    chapter_selection: dict[str, Any]
    output_dir: str
    quality_overrides: dict[str, Any]
    pp_overrides: dict[str, Any]
    pp_enabled_override: bool | None
    speaker_voices: dict[str, str]
    chapter_voices: dict[str, str]
    roster_cache_path: str | None
    series_slug: str | None


class WizardState(_WizardStateRequired, total=False):
    """Typed wizard state dict.  Optional keys are set by later wizard steps."""

    # Set by set_characters_config when execution mode is chosen
    job_nlp_execution_mode: str
    # Set by _edit_voice_assignment_mode / voice_selection step
    voice_assignment_mode: str
    simple_male_voice: str
    simple_female_voice: str
    # Set by set_attribution_config when attribution execution mode is chosen
    job_attribution_execution_mode_override: str


@dataclass(frozen=True)
class ResolvedValue:
    value: Any
    source: str


def _non_empty(value: Any) -> bool:
    return value is not None and value != ""


def resolve_layered_value(
    *,
    cli_override: Any = None,
    job_edit: Any = None,
    last_run: Any = None,
    config_default: Any = None,
    fallback: Any = None,
) -> ResolvedValue:
    """Resolve CLI > this job > last run > config > fallback with a source label."""
    for value, source in (
        (cli_override, "CLI"),
        (job_edit, "this job"),
        (last_run, "last run"),
        (config_default, "config"),
        (fallback, "fallback"),
    ):
        if _non_empty(value):
            return ResolvedValue(value, source)
    return ResolvedValue(fallback, "fallback")


def default_output_dir_for_book(book_path: Path, app_config) -> ResolvedValue:
    configured = getattr(app_config, "default_output_dir", None)
    return resolve_layered_value(
        config_default=str(Path(configured).expanduser()) if configured else None,
        fallback=str(book_path.parent),
    )


def quality_overrides_from_profile(profile: dict[str, Any]) -> dict[str, Any]:
    return dict(profile.get("quality_overrides") or {})


def init_confirmation_state(
    book_path: Path,
    app_config,
    profile: dict[str, Any],
    cli_overrides: dict[str, Any] | None = None,
) -> WizardState:
    cli_overrides = cli_overrides or {}
    series_slug = profile.get("series_slug")
    series_manifest = _profile_series_manifest(profile)
    output = resolve_layered_value(
        cli_override=cli_overrides.get("output_dir"),
        config_default=(
            str(Path(getattr(app_config, "default_output_dir")).expanduser())
            if getattr(app_config, "default_output_dir", None)
            else None
        ),
        fallback=str(book_path.parent),
    )
    voice = resolve_layered_value(
        cli_override=cli_overrides.get("voice"),
        last_run=profile.get("voice"),
        config_default=getattr(app_config, "default_voice", None),
        fallback="alba",
    )
    chapter_preset = resolve_layered_value(
        last_run=profile.get("chapter_preset"),
        config_default=getattr(app_config, "default_chapter_preset", None),
        fallback="content-only",
    )
    state = {
        "_book_path": book_path,
        "_app_config": app_config,
        "_sources": {
            "output_dir": output.source,
            "voice": voice.source,
            "chapter_preset": chapter_preset.source,
        },
        "voice": voice.value,
        "narration_mode": profile.get("narration_mode", "single"),
        "job_nlp_provider": profile.get("job_nlp_provider") or getattr(app_config, "nlp_provider", "ollama"),
        "job_nlp_model": profile.get("job_nlp_model") or getattr(app_config, "nlp_model", "llama3.2"),
        "job_character_discovery_method": profile.get("job_character_discovery_method") or getattr(app_config, "nlp_discovery_method", "auto") or "auto",
        "job_openrouter_discovery_concurrency": profile.get(
            "job_openrouter_discovery_concurrency",
            getattr(app_config, "nlp_openrouter_discovery_concurrency", 4),
        ),
        "job_attribution_provider": profile.get("job_attribution_provider"),
        "job_attribution_model": profile.get("job_attribution_model"),
        "job_attribution_execution_mode": profile.get("job_attribution_execution_mode"),
        "job_openrouter_attribution_concurrency": profile.get(
            "job_openrouter_attribution_concurrency",
            getattr(app_config, "nlp_openrouter_attribution_concurrency", 4),
        ),
        "job_attribution_max_quotes_per_call": profile.get("job_attribution_max_quotes_per_call", 0),
        "job_attribution_review_confidence": profile.get("job_attribution_review_confidence", False),
        "job_attribution_review_model": profile.get("job_attribution_review_model", ""),
        "_advanced_models": bool(cli_overrides.get("advanced_models", False)),
        "tts_execution_mode": profile.get("tts_execution_mode", "local"),
        "chapter_selection": {
            "preset": chapter_preset.value,
            "included": [],
            "excluded": [],
        },
        "output_dir": output.value,
        "quality_overrides": quality_overrides_from_profile(profile),
        "pp_overrides": dict(profile.get("pp_overrides") or {}),
        "pp_enabled_override": profile.get("pp_enabled_override"),
        "speaker_voices": {},
        "chapter_voices": {},
        "roster_cache_path": None,
        "series_slug": series_slug,
        "_series_manifest": series_manifest,
    }
    return state


def _profile_series_manifest(profile: dict[str, Any]) -> Any:
    slug = profile.get("series_slug")
    if not slug:
        return None
    try:
        return kenkui_api.load_local_series(slug)
    except Exception:
        name = str(profile.get("series_name") or "").strip()
        if name:
            return SimpleNamespace(name=name, slug=slug)
    return None


def state_source(state: WizardState, key: str, default: str = "") -> str:
    return (state.get("_sources") or {}).get(key, default)


def set_job_value(state: WizardState, key: str, value: Any, source: str = "this job") -> WizardState:
    sources = dict(state.get("_sources") or {})
    sources[key] = source
    return {**state, key: value, "_sources": sources}  # type: ignore[return-value]


def confirmation_state_to_profile(state: WizardState) -> dict[str, Any]:
    chapter_selection = state.get("chapter_selection", {})
    profile: dict[str, Any] = {
        "voice": state.get("voice", ""),
        "narration_mode": state.get("narration_mode", "single"),
        "chapter_preset": chapter_selection.get("preset", "content-only"),
        "quality_overrides": state.get("quality_overrides") or {},
        "pp_overrides": state.get("pp_overrides") or {},
    }
    for key in (
        "pp_enabled_override",
        "job_nlp_provider",
        "job_nlp_model",
        "job_character_discovery_method",
        "job_openrouter_discovery_concurrency",
        "job_attribution_provider",
        "job_attribution_model",
        "job_attribution_execution_mode",
        "job_openrouter_attribution_concurrency",
        "job_attribution_max_quotes_per_call",
        "job_attribution_review_confidence",
        "job_attribution_review_model",
        "tts_execution_mode",
        "series_slug",
    ):
        if state.get(key) is not None:
            profile[key] = state[key]
    series_name = getattr(state.get("_series_manifest"), "name", None)
    if series_name:
        profile["series_name"] = series_name
    return profile


def reset_chapter_selection(state: WizardState, app_config) -> WizardState:
    preset = resolve_layered_value(
        config_default=getattr(app_config, "default_chapter_preset", None),
        fallback="content-only",
    )
    sources = dict(state.get("_sources") or {})
    sources["chapter_preset"] = preset.source
    return {
        **state,  # type: ignore[misc]
        "_sources": sources,
        "chapter_selection": {
            "preset": preset.value,
            "included": [],
            "excluded": [],
        },
    }


def apply_multi_voice_setup(
    state: WizardState,
    *,
    speaker_voices: dict[str, str],
    roster_cache_path: str | None,
    manifest=None,
    nlp_provider: str | None = None,
    nlp_model: str | None = None,
) -> WizardState:
    update: WizardState = {
        **state,  # type: ignore[misc]
        "narration_mode": "multi",
        "speaker_voices": speaker_voices,
        "chapter_voices": {},
        "roster_cache_path": roster_cache_path,
        "_series_manifest": manifest,
        "series_slug": getattr(manifest, "slug", None) if manifest else None,
    }
    if nlp_provider is not None:
        update["job_nlp_provider"] = nlp_provider
    if nlp_model is not None:
        update["job_nlp_model"] = nlp_model
    return update


def apply_chapter_voice_setup(state: WizardState, chapter_voices: dict[str, str]) -> WizardState:
    return {**state, "narration_mode": "single", "chapter_voices": chapter_voices, "speaker_voices": {}}  # type: ignore[return-value]


def reset_quality_overrides(state: WizardState) -> WizardState:
    return {**state, "quality_overrides": {}}  # type: ignore[return-value]


def reset_output_location(state: WizardState, app_config) -> WizardState:
    resolved = default_output_dir_for_book(Path(state["_book_path"]), app_config)
    sources = dict(state.get("_sources") or {})
    sources["output_dir"] = resolved.source
    return {**state, "output_dir": resolved.value, "_sources": sources}  # type: ignore[return-value]


def set_characters_config(
    state: WizardState,
    method: str | None,
    provider: str | None,
    model: str | None,
    execution_mode: str | None,
    openrouter_concurrency: int | None = None,
) -> WizardState:
    update: WizardState = dict(state)  # type: ignore[assignment]
    if method is not None:
        update["job_character_discovery_method"] = method
    if provider is not None:
        update["job_nlp_provider"] = provider
    if model is not None:
        update["job_nlp_model"] = model
    if execution_mode is not None:
        update["job_nlp_execution_mode"] = execution_mode
    if openrouter_concurrency is not None:
        update["job_openrouter_discovery_concurrency"] = openrouter_concurrency
    return update


def set_attribution_config(
    state: WizardState,
    provider: str | None,
    model: str | None,
    execution_mode: str | None,
    openrouter_concurrency: int | None = None,
    max_quotes_per_call: int | None = None,
    review_confidence: bool | None = None,
    review_model: str | None = None,
) -> WizardState:
    update: WizardState = dict(state)  # type: ignore[assignment]
    if provider is not None:
        update["job_attribution_provider"] = provider
    if model is not None:
        update["job_attribution_model"] = model
    if execution_mode is not None:
        update["job_attribution_execution_mode"] = execution_mode
    if openrouter_concurrency is not None:
        update["job_openrouter_attribution_concurrency"] = openrouter_concurrency
    if max_quotes_per_call is not None:
        update["job_attribution_max_quotes_per_call"] = max_quotes_per_call
    if review_confidence is not None:
        update["job_attribution_review_confidence"] = review_confidence
    if review_model is not None:
        update["job_attribution_review_model"] = review_model
    return update


def set_tts_execution_mode(state: WizardState, mode: str) -> WizardState:
    return {**state, "tts_execution_mode": mode}  # type: ignore[return-value]


def build_job_kwargs_from_state(state: WizardState) -> dict[str, Any]:
    book_path = Path(state["_book_path"])
    kwargs: dict[str, Any] = {
        "ebook_path": str(book_path),
        "voice": state.get("voice", "alba"),
        "chapter_selection": state.get("chapter_selection", {}),
        "output_path": state.get("output_dir", str(book_path.parent)),
        "narration_mode": state.get("narration_mode", "single"),
        "speaker_voices": state.get("speaker_voices") or None,
        "annotated_chapters_path": None,
        "roster_cache_path": state.get("roster_cache_path"),
        "chapter_voices": state.get("chapter_voices") or None,
        "series_slug": state.get("series_slug"),
        **(state.get("quality_overrides") or {}),
    }
    for src, dest in (
        ("job_nlp_provider", "job_nlp_provider"),
        ("job_nlp_model", "job_nlp_model"),
        ("job_character_discovery_method", "job_character_discovery_method"),
        ("job_openrouter_discovery_concurrency", "job_openrouter_discovery_concurrency"),
        ("job_attribution_provider", "job_attribution_provider"),
        ("job_attribution_model", "job_attribution_model"),
        ("job_openrouter_attribution_concurrency", "job_openrouter_attribution_concurrency"),
        ("job_attribution_max_quotes_per_call", "job_attribution_max_quotes_per_call"),
        ("job_attribution_review_confidence", "job_attribution_review_confidence"),
        ("job_attribution_review_model", "job_attribution_review_model"),
        ("voice_assignment_mode", "voice_assignment_mode"),
        ("simple_male_voice", "simple_male_voice"),
        ("simple_female_voice", "simple_female_voice"),
    ):
        if state.get(src) is not None:
            kwargs[dest] = state[src]
    if state.get("pp_enabled_override") is not None:
        kwargs["job_post_processing_enabled"] = state["pp_enabled_override"]
    if state.get("job_nlp_execution_mode") is not None:
        kwargs["job_nlp_execution_mode"] = state["job_nlp_execution_mode"]
    if state.get("job_openrouter_discovery_concurrency") is not None:
        kwargs["job_openrouter_discovery_concurrency"] = state["job_openrouter_discovery_concurrency"]
    if state.get("job_attribution_execution_mode") is not None:
        kwargs["job_attribution_execution_mode"] = state["job_attribution_execution_mode"]
    if state.get("tts_execution_mode") is not None:
        kwargs["tts_execution_mode"] = state["tts_execution_mode"]
    _normalize_job_model_kwargs(kwargs)
    return kwargs


def build_headless_job_kwargs(args, app_config) -> dict[str, Any]:
    try:
        preset_enum = kenkui_api.ChapterPreset(app_config.default_chapter_preset)
    except ValueError:
        preset_enum = kenkui_api.ChapterPreset.CONTENT_ONLY
    chapter_selection = kenkui_api.ChapterSelection(preset=preset_enum).to_dict()
    output_dir = (
        str(Path(args.output).expanduser().resolve())
        if getattr(args, "output", None)
        else default_output_dir_for_book(args.book, app_config).value
    )
    kwargs: dict[str, Any] = {
        "ebook_path": str(args.book),
        "voice": app_config.default_voice,
        "chapter_selection": chapter_selection,
        "output_path": output_dir,
    }
    apostrophe_mode = getattr(args, "apostrophe_mode", None)
    if apostrophe_mode is not None:
        kwargs["job_apostrophe_mode"] = kenkui_api.ApostropheMode(apostrophe_mode)
    return kwargs


def _normalize_job_model_kwargs(kwargs: dict[str, Any]) -> None:
    nlp_provider = kwargs.get("job_nlp_provider")
    nlp_model = kwargs.get("job_nlp_model")
    if nlp_provider and nlp_model:
        kwargs["job_nlp_model"] = normalize_model_for_provider(str(nlp_provider), str(nlp_model))

    attribution_provider = kwargs.get("job_attribution_provider") or nlp_provider
    attribution_model = kwargs.get("job_attribution_model")
    if attribution_provider and attribution_model:
        kwargs["job_attribution_model"] = normalize_model_for_provider(
            str(attribution_provider),
            str(attribution_model),
        )

    review_model = kwargs.get("job_attribution_review_model")
    if attribution_provider and review_model:
        kwargs["job_attribution_review_model"] = normalize_model_for_provider(
            str(attribution_provider),
            str(review_model),
        )
