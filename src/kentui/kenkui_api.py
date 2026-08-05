"""Kentui's single import boundary for the kenkui library.

Every production import of the ``kenkui`` package must go through this module.
Keep this file intentionally boring: it is the compatibility contract between
the UI package and the reusable library core.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

import kenkui as _kenkui

_EXPORTS = frozenset(
    {
        "AppConfig",
        "ApostropheMode",
        "CACHE_DIR",
        "CONFIG_DIR",
        "ChapterFilter",
        "ChapterPreset",
        "ChapterSelection",
        "FilterOperation",
        "ProcessingConfig",
        "PostProcessingConfig",
        "ChapterProgress",
        "ProviderCredentials",
        "ProgressEvent",
        "SeriesManifest",
        "StageRecord",
        "authenticate_huggingface",
        "annotate_voice_choices",
        "assign_simple_cast",
        "attribute_only",
        "book_hash",
        "build_character_review_choices",
        "build_manifest_from_predecessor",
        "build_voice_users",
        "cache_nlp_result",
        "cache_roster",
        "compiled_voices_available",
        "download_voice",
        "fast_scan",
        "fetch_voice",
        "format_character_review_label",
        "format_unresolved_conflict_warnings",
        "full_analysis",
        "get_cached_nlp_result",
        "get_huggingface_status",
        "get_voice",
        "is_custom_voice",
        "list_cached_rosters",
        "list_local_series",
        "list_roster_candidates",
        "list_voices",
        "load_config",
        "load_chapters",
        "load_local_series",
        "load_stage_records",
        "load_provider_credentials",
        "match_characters",
        "merge_speaker_voices",
        "nlp_attribution_cache_path",
        "nlp_cache_dir",
        "normalize_model_for_provider",
        "parse_book",
        "prepare_voice_preview",
        "recommend_narrator",
        "run_job",
        "save_config",
        "save_local_series",
        "save_provider_credentials",
        "search_openrouter_models",
        "set_voice_pool_enabled",
        "slugify",
        "suggest_cast",
        "supported_ebook_extensions",
        "voice_excluded",
        "voice_id",
        "voice_label",
        "voice_source",
        "voice_source_group",
    }
)

__all__ = sorted(_EXPORTS)


@lru_cache(maxsize=1)
def supported_ebook_extensions() -> frozenset[str]:
    """Return the ebook extensions registered by upstream kenkui readers."""
    from kenkui.readers import Registry

    return frozenset(Registry.supported_extensions())


def recommended_workers() -> int:
    """Return kenkui's shared parallel-worker recommendation.

    Thin wrapper so callers get the same default kenkui core uses, without
    importing ``kenkui.models`` directly (which would violate the
    single-boundary rule enforced by test_kenkui_api_boundary). Not part of
    kenkui's top-level public facade, so it can't be resolved via
    ``__getattr__`` like the ``_EXPORTS`` entries.
    """
    from kenkui.models import recommended_workers as _recommended_workers  # noqa: PLC0415

    return _recommended_workers()


def setup_logging(name: str = "tui") -> None:
    """Initialise kenkui's rotating file logger.

    Thin wrapper so that ``__main__`` can call kenkui's log initialisation
    without importing ``kenkui.log`` directly (which would violate the
    single-boundary rule enforced by test_kenkui_api_boundary).
    """
    from kenkui.log import setup_logging as _setup  # noqa: PLC0415

    _setup(name)


def __getattr__(name: str) -> Any:
    """Resolve supported kenkui exports lazily.

    Lazy resolution keeps unrelated CLI commands importable when a future
    ``kenkui`` release changes a feature-specific symbol. The affected command
    still fails loudly with a boundary-level error.
    """
    if name not in _EXPORTS:
        raise AttributeError(f"kentui.kenkui_api does not expose {name!r}")
    try:
        value = getattr(_kenkui, name)
    except AttributeError as exc:
        raise AttributeError(
            f"kentui requires kenkui.{name}, but the installed kenkui package "
            "does not expose it. Update kentui's adapter or pin a compatible "
            "kenkui version."
        ) from exc
    globals()[name] = value
    return value
