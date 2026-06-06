"""ProcessingConfig assembly for kentui commands.

This module is intentionally pure: it converts app config plus command/wizard
kwargs into the library dataclasses consumed by ``kenkui.run_job``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .. import kenkui_api as kenkui


def chapter_filters_from_selection(selection_dict: dict[str, Any]) -> tuple[list[Any], list[int]]:
    """Build kenkui chapter filter operations from a serialized selection."""
    chapter_selection = kenkui.ChapterSelection.from_dict(selection_dict or {})

    if (
        chapter_selection.preset in (kenkui.ChapterPreset.MANUAL, kenkui.ChapterPreset.CUSTOM)
        and chapter_selection.included
    ):
        filters = [
            kenkui.FilterOperation(type="index", value=str(idx))
            for idx in chapter_selection.included
        ]
    elif chapter_selection.preset.value in kenkui.ChapterFilter.PRESETS:
        filters = [kenkui.FilterOperation(type="preset", value=chapter_selection.preset.value)]
    else:
        filters = [kenkui.FilterOperation(type="preset", value="content-only")]

    return filters, list(chapter_selection.included or [])


def post_processing_from_app_config(app_config, enabled_override: bool | None = None):
    """Return a PostProcessingConfig copy with optional job-level enable override."""
    app_pp = getattr(app_config, "post_processing", None)
    if app_pp is not None:
        if hasattr(app_pp, "to_dict"):
            pp_dict = app_pp.to_dict()
        else:
            pp_dict = app_pp.model_dump(mode="json", exclude_none=True)
        pp_config = kenkui.PostProcessingConfig.from_dict(pp_dict)
    else:
        pp_config = kenkui.PostProcessingConfig()

    if enabled_override is None:
        return pp_config
    return kenkui.PostProcessingConfig.from_dict(
        {**pp_config.to_dict(), "enabled": enabled_override}
    )


def apostrophe_mode_from_sources(job_kwargs: dict[str, Any], app_config):
    """Resolve the effective apostrophe mode with a stable default."""
    apostrophe_mode = job_kwargs.get("job_apostrophe_mode") or getattr(
        app_config, "apostrophe_mode", None
    )
    if apostrophe_mode is None:
        return kenkui.ApostropheMode.EXPAND_CONTRACTIONS
    if isinstance(apostrophe_mode, str):
        return kenkui.ApostropheMode(apostrophe_mode)
    return apostrophe_mode


def build_processing_config(job_kwargs: dict[str, Any], app_config):
    """Convert command/wizard kwargs plus AppConfig into ProcessingConfig."""
    ebook_path = Path(job_kwargs["ebook_path"])
    output_path = Path(job_kwargs.get("output_path") or str(ebook_path.parent))
    chapter_filters, included_indices = chapter_filters_from_selection(
        job_kwargs.get("chapter_selection") or {}
    )

    def pick(job_key: str, cfg_attr: str, default=None):
        value = job_kwargs.get(job_key)
        return value if value is not None else getattr(app_config, cfg_attr, default)

    annotated_chapters_path = (
        Path(job_kwargs["annotated_chapters_path"])
        if job_kwargs.get("annotated_chapters_path")
        else None
    )

    return kenkui.ProcessingConfig(
        voice=job_kwargs.get("voice") or getattr(app_config, "default_voice", "alba"),
        ebook_path=ebook_path,
        output_path=output_path,
        pause_line_ms=pick("job_pause_line_ms", "pause_line_ms", 800),
        pause_chapter_ms=pick("job_pause_chapter_ms", "pause_chapter_ms", 2000),
        workers=getattr(app_config, "workers", 2),
        m4b_bitrate=job_kwargs.get("job_m4b_bitrate") or getattr(app_config, "m4b_bitrate", "96k"),
        keep_temp=getattr(app_config, "keep_temp", False),
        debug_html=False,
        chapter_filters=chapter_filters,
        speak_chapter_titles=pick("job_speak_chapter_titles", "speak_chapter_titles", True),
        pause_before_chapter_title_ms=pick(
            "job_pause_before_chapter_title_ms",
            "pause_before_chapter_title_ms",
            2000,
        ),
        pause_after_chapter_title_ms=pick(
            "job_pause_after_chapter_title_ms",
            "pause_after_chapter_title_ms",
            3000,
        ),
        temp=pick("job_temp", "temp", 0.7),
        lsd_decode_steps=pick("job_lsd_decode_steps", "lsd_decode_steps", 1),
        noise_clamp=pick("job_noise_clamp", "noise_clamp", None),
        eos_threshold=pick("job_eos_threshold", "eos_threshold", -4.0),
        frames_after_eos=pick("job_frames_after_eos", "frames_after_eos", None),
        speaker_voices=job_kwargs.get("speaker_voices") or {},
        annotated_chapters_path=annotated_chapters_path,
        chapter_voices=job_kwargs.get("chapter_voices") or {},
        post_processing=post_processing_from_app_config(
            app_config,
            enabled_override=job_kwargs.get("job_post_processing_enabled"),
        ),
        _included_indices=included_indices,
        apostrophe_mode=apostrophe_mode_from_sources(job_kwargs, app_config),
    )
