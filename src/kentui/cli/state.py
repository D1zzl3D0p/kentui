"""Pure state transforms for kentui wizard/profile flows."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .. import kenkui_api


def quality_overrides_from_profile(profile: dict[str, Any]) -> dict[str, Any]:
    return dict(profile.get("quality_overrides") or {})


def init_confirmation_state(book_path: Path, app_config, profile: dict[str, Any]) -> dict[str, Any]:
    return {
        "_book_path": book_path,
        "_app_config": app_config,
        "voice": profile.get("voice") or app_config.default_voice,
        "narration_mode": profile.get("narration_mode", "single"),
        "job_nlp_provider": profile.get("job_nlp_provider") or getattr(app_config, "nlp_provider", "ollama"),
        "job_nlp_model": profile.get("job_nlp_model") or getattr(app_config, "nlp_model", "llama3.2"),
        "job_character_discovery_method": profile.get("job_character_discovery_method") or getattr(app_config, "nlp_discovery_method", "auto") or "auto",
        "job_attribution_provider": profile.get("job_attribution_provider"),
        "job_attribution_model": profile.get("job_attribution_model"),
        "job_attribution_execution_mode": profile.get("job_attribution_execution_mode"),
        "job_openrouter_attribution_concurrency": profile.get(
            "job_openrouter_attribution_concurrency",
            getattr(app_config, "nlp_openrouter_attribution_concurrency", 4),
        ),
        "tts_execution_mode": profile.get("tts_execution_mode", "local"),
        "chapter_selection": {
            "preset": profile.get("chapter_preset", app_config.default_chapter_preset),
            "included": [],
            "excluded": [],
        },
        "output_dir": profile.get("output_dir") or str(
            getattr(app_config, "default_output_dir", None) or book_path.parent
        ),
        "quality_overrides": quality_overrides_from_profile(profile),
        "pp_overrides": dict(profile.get("pp_overrides") or {}),
        "pp_enabled_override": profile.get("pp_enabled_override"),
        "speaker_voices": {},
        "chapter_voices": {},
        "roster_cache_path": None,
        "series_slug": None,
        "_series_manifest": None,
    }


def confirmation_state_to_profile(state: dict[str, Any]) -> dict[str, Any]:
    chapter_selection = state.get("chapter_selection", {})
    profile: dict[str, Any] = {
        "voice": state.get("voice", ""),
        "narration_mode": state.get("narration_mode", "single"),
        "chapter_preset": chapter_selection.get("preset", "content-only"),
        "output_dir": state.get("output_dir", ""),
        "quality_overrides": state.get("quality_overrides") or {},
        "pp_overrides": state.get("pp_overrides") or {},
    }
    for key in (
        "pp_enabled_override",
        "job_nlp_provider",
        "job_nlp_model",
        "job_character_discovery_method",
        "job_attribution_provider",
        "job_attribution_model",
        "job_attribution_execution_mode",
        "job_openrouter_attribution_concurrency",
        "tts_execution_mode",
    ):
        if state.get(key) is not None:
            profile[key] = state[key]
    return profile


def reset_chapter_selection(state: dict[str, Any], app_config) -> dict[str, Any]:
    return {
        **state,
        "chapter_selection": {
            "preset": getattr(app_config, "default_chapter_preset", "content-only"),
            "included": [],
            "excluded": [],
        },
    }


def apply_multi_voice_setup(
    state: dict[str, Any],
    *,
    speaker_voices: dict[str, str],
    roster_cache_path: str | None,
    manifest=None,
    nlp_provider: str | None = None,
    nlp_model: str | None = None,
) -> dict[str, Any]:
    update: dict[str, Any] = {
        **state,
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


def apply_chapter_voice_setup(state: dict[str, Any], chapter_voices: dict[str, str]) -> dict[str, Any]:
    return {**state, "narration_mode": "single", "chapter_voices": chapter_voices, "speaker_voices": {}}


def reset_quality_overrides(state: dict[str, Any]) -> dict[str, Any]:
    return {**state, "quality_overrides": {}}


def reset_output_location(state: dict[str, Any], app_config) -> dict[str, Any]:
    default = str(getattr(app_config, "default_output_dir", None) or Path(state["_book_path"]).parent)
    return {**state, "output_dir": default}


def set_characters_config(
    state: dict[str, Any],
    method: str | None,
    provider: str | None,
    model: str | None,
    execution_mode: str | None,
) -> dict[str, Any]:
    update = dict(state)
    if method is not None:
        update["job_character_discovery_method"] = method
    if provider is not None:
        update["job_nlp_provider"] = provider
    if model is not None:
        update["job_nlp_model"] = model
    if execution_mode is not None:
        update["job_nlp_execution_mode"] = execution_mode
    return update


def set_attribution_config(
    state: dict[str, Any],
    provider: str | None,
    model: str | None,
    execution_mode: str | None,
    openrouter_concurrency: int | None = None,
) -> dict[str, Any]:
    update = dict(state)
    if provider is not None:
        update["job_attribution_provider"] = provider
    if model is not None:
        update["job_attribution_model"] = model
    if execution_mode is not None:
        update["job_attribution_execution_mode"] = execution_mode
    if openrouter_concurrency is not None:
        update["job_openrouter_attribution_concurrency"] = openrouter_concurrency
    return update


def set_tts_execution_mode(state: dict[str, Any], mode: str) -> dict[str, Any]:
    return {**state, "tts_execution_mode": mode}


def build_job_kwargs_from_state(state: dict[str, Any]) -> dict[str, Any]:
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
        ("job_attribution_provider", "job_attribution_provider"),
        ("job_attribution_model", "job_attribution_model"),
        ("job_openrouter_attribution_concurrency", "job_openrouter_attribution_concurrency"),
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
    if state.get("job_attribution_execution_mode") is not None:
        kwargs["job_attribution_execution_mode"] = state["job_attribution_execution_mode"]
    if state.get("tts_execution_mode") is not None:
        kwargs["tts_execution_mode"] = state["tts_execution_mode"]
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
        else str(app_config.default_output_dir or args.book.parent)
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
