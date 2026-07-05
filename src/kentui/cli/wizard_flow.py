"""Wizard flow orchestration, step screens, config loading, and CLI entry points.

Shared primitives (_wizard_execute, _RangeValidator) live here and are imported
by the concern modules. This module orchestrates them; cross-module calls into
the concern modules are imported lazily to keep imports one-directional.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..console import console

if TYPE_CHECKING:
    from .state import WizardState


def _wizard_execute(prompt):
    """Execute an InquirerPy prompt and return its value."""
    return prompt.execute()


class _RangeValidator:
    """Validate numeric text input within optional min/max bounds.

    Implements both __call__ (so InquirerPy 0.3.x's Validator.from_callable
    path works) and validate(document) for prompt_toolkit duck-typing.
    prompt_toolkit re-raises ValidationError raised inside from_callable, so
    custom per-value messages are preserved.
    """

    def __init__(self, min_val=None, max_val=None, float_ok=False, allow_blank=False):
        self._min = min_val
        self._max = max_val
        self._float_ok = float_ok
        self._allow_blank = allow_blank

    def __call__(self, value: str) -> bool:
        from prompt_toolkit.validation import ValidationError as _PTKValidationError
        text = (value or "").strip()
        if not text:
            if self._allow_blank:
                return True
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


def _load_config(args):
    """Load AppConfig from args, applying any CLI flag overrides."""
    from .. import kenkui_api as kenkui

    config_name = getattr(args, "config", None)
    cfg = kenkui.load_config(config_name)

    output = getattr(args, "output", None)
    if output:
        cfg = cfg.model_copy(update={"default_output_dir": Path(output).expanduser().resolve()})

    apostrophe_mode = getattr(args, "apostrophe_mode", None)
    if apostrophe_mode is not None:
        cfg = cfg.model_copy(update={"apostrophe_mode": kenkui.ApostropheMode(apostrophe_mode)})

    return cfg


def _prompt_quality_overrides(app_config) -> dict[str, Any]:
    """Optionally override TTS quality settings for this specific job.

    Returns a dict of job_* override fields (only keys where user changed the value).
    """
    from InquirerPy import inquirer

    want = _wizard_execute(inquirer.confirm(
        message="Customize audio quality for this job? (defaults come from your config)",
        default=False,
    ))
    if not want:
        return {}

    overrides: dict = {}

    temp = _wizard_execute(inquirer.text(
        message=f"Temperature (0.0–1.5, current default {app_config.temp}):",
        default=str(app_config.temp),
        validate=_RangeValidator(min_val=0.0, max_val=1.5, float_ok=True),
        filter=lambda x: float(x.strip()),
    ))
    if float(temp) != app_config.temp:
        overrides["job_temp"] = float(temp)

    lsd = _wizard_execute(inquirer.text(
        message=f"LSD decode steps (1–50, current default {app_config.lsd_decode_steps}):",
        default=str(app_config.lsd_decode_steps),
        validate=_RangeValidator(min_val=1, max_val=50),
        filter=lambda x: int(x.strip()),
    ))
    if int(lsd) != app_config.lsd_decode_steps:
        overrides["job_lsd_decode_steps"] = int(lsd)

    noise_default = app_config.noise_clamp or 0.0
    noise = _wizard_execute(inquirer.text(
        message=f"Noise clamp (0=off, ~3.0=reduce glitches, current default {noise_default}):",
        default=str(noise_default),
        validate=_RangeValidator(min_val=0.0, max_val=10.0, float_ok=True),
        filter=lambda x: float(x.strip()),
    ))
    noise_val = float(noise)
    if noise_val != noise_default:
        overrides["job_noise_clamp"] = noise_val if noise_val > 0 else None

    fae = _wizard_execute(inquirer.text(
        message=f"Frames after EoS cutoff (0=suppress noise, current default {app_config.frames_after_eos}):",
        default=str(app_config.frames_after_eos),
        validate=_RangeValidator(min_val=0, max_val=50),
        filter=lambda x: int(x.strip()),
    ))
    if int(fae) != app_config.frames_after_eos:
        overrides["job_frames_after_eos"] = int(fae)

    bitrate_choices = [
        {"name": "64k  (small file, lower quality)", "value": "64k"},
        {"name": "96k  (default)", "value": "96k"},
        {"name": "128k", "value": "128k"},
        {"name": "192k", "value": "192k"},
        {"name": "256k  (large file, higher quality)", "value": "256k"},
    ]
    bitrate = _wizard_execute(inquirer.select(
        message=f"Output bitrate (current default {app_config.m4b_bitrate}):",
        choices=bitrate_choices,
        default=app_config.m4b_bitrate,
    ))
    if bitrate != app_config.m4b_bitrate:
        overrides["job_m4b_bitrate"] = bitrate

    pause_line = _wizard_execute(inquirer.text(
        message=f"Silence between lines in ms (current default {app_config.pause_line_ms}):",
        default=str(app_config.pause_line_ms),
        validate=_RangeValidator(min_val=0, max_val=5000),
        filter=lambda x: int(x.strip()),
    ))
    if int(pause_line) != app_config.pause_line_ms:
        overrides["job_pause_line_ms"] = int(pause_line)

    pause_chapter = _wizard_execute(inquirer.text(
        message=f"Silence between chapters in ms (current default {app_config.pause_chapter_ms}):",
        default=str(app_config.pause_chapter_ms),
        validate=_RangeValidator(min_val=0, max_val=30000),
        filter=lambda x: int(x.strip()),
    ))
    if int(pause_chapter) != app_config.pause_chapter_ms:
        overrides["job_pause_chapter_ms"] = int(pause_chapter)

    apostrophe_default = getattr(app_config, "apostrophe_mode", None)
    apostrophe_default_val = apostrophe_default.value if apostrophe_default is not None else "expand_contractions"
    apostrophe_choices = [
        {"name": "expand_contractions  (expand contractions — default)", "value": "expand_contractions"},
        {"name": "keep  (pass text unchanged)", "value": "keep"},
        {"name": "remove_contractions  (strip apostrophe from contractions only)", "value": "remove_contractions"},
        {"name": "always_remove  (strip every apostrophe, including names)", "value": "always_remove"},
    ]
    apostrophe = _wizard_execute(inquirer.select(
        message=f"Apostrophe/contraction mode (current default {apostrophe_default_val}):",
        choices=apostrophe_choices,
        default=apostrophe_default_val,
    ))
    if apostrophe != apostrophe_default_val:
        from .. import kenkui_api as kenkui
        ApostropheMode = kenkui.ApostropheMode
        overrides["job_apostrophe_mode"] = ApostropheMode(apostrophe)

    return overrides


def _init_state_from_profile(
    book_path,
    app_config,
    profile: dict,
    cli_overrides: dict[str, str] | None = None,
) -> WizardState:
    """Build initial wizard state from last profile, falling back to app_config defaults."""
    from .state import init_confirmation_state
    _VALID_EXEC = {"local", "modal"}
    profile = {
        **profile,
        "job_nlp_execution_mode": profile.get("job_nlp_execution_mode") if profile.get("job_nlp_execution_mode") in _VALID_EXEC else None,
        "job_attribution_execution_mode": profile.get("job_attribution_execution_mode") if profile.get("job_attribution_execution_mode") in _VALID_EXEC else None,
    }
    return init_confirmation_state(book_path, app_config, profile, cli_overrides=cli_overrides)


def _state_to_profile(state: WizardState) -> dict[str, Any]:
    """Extract saveable profile keys from wizard state."""
    from .state import confirmation_state_to_profile
    return confirmation_state_to_profile(state)


def _submenu_tts_quality(state: WizardState, app_config) -> WizardState:
    """pocket-tts quality overrides: temp, LSD steps, EOS threshold, noise clamp, frames after EOS."""
    from InquirerPy import inquirer
    from .state import reset_quality_overrides

    action = _wizard_execute(inquirer.select(
        message="pocket-tts Quality",
        choices=[
            {"name": f"Keep current ({'custom' if state.get('quality_overrides') else 'defaults'})", "value": "keep"},
            {"name": "Edit quality overrides…", "value": "edit"},
            {"name": "Reset to defaults (clear overrides)", "value": "reset"},
            {"name": "Back", "value": "back"},
        ],
    ))
    if action == "reset":
        state = reset_quality_overrides(state)
    elif action == "edit":
        overrides = dict(state.get("quality_overrides") or {})

        cfg_temp = getattr(app_config, "temp", 0.7)
        cfg_steps = getattr(app_config, "lsd_decode_steps", 1)
        cfg_eos = getattr(app_config, "eos_threshold", -4.0)
        cfg_noise = getattr(app_config, "noise_clamp", None)
        cfg_frames = getattr(app_config, "frames_after_eos", None)

        temp_str = _wizard_execute(inquirer.text(
            message=f"Temperature [0.0-1.5] (blank = {cfg_temp}, inherited from config):",
            default=str(overrides.get("job_temp", "")),
            validate=_RangeValidator(min_val=0.0, max_val=1.5, float_ok=True, allow_blank=True),
        )).strip()
        if temp_str:
            overrides["job_temp"] = float(temp_str)
        elif "job_temp" in overrides:
            del overrides["job_temp"]

        steps_str = _wizard_execute(inquirer.text(
            message=f"Generation steps [1-50] (blank = {cfg_steps}, inherited from config):",
            default=str(overrides.get("job_lsd_decode_steps", "")),
            validate=_RangeValidator(min_val=1, max_val=50, float_ok=False, allow_blank=True),
        )).strip()
        if steps_str:
            overrides["job_lsd_decode_steps"] = int(steps_str)
        elif "job_lsd_decode_steps" in overrides:
            del overrides["job_lsd_decode_steps"]

        eos_str = _wizard_execute(inquirer.text(
            message=f"EOS threshold [-10.0–0.0] (blank = {cfg_eos}, inherited from config; -2.0=later cutoff, -6.0=earlier):",
            default=str(overrides.get("job_eos_threshold", "")),
            validate=_RangeValidator(min_val=-10.0, max_val=0.0, float_ok=True, allow_blank=True),
        )).strip()
        if eos_str:
            overrides["job_eos_threshold"] = float(eos_str)
        elif "job_eos_threshold" in overrides:
            del overrides["job_eos_threshold"]

        noise_cfg_label = "disabled" if cfg_noise is None else str(cfg_noise)
        noise_str = _wizard_execute(inquirer.text(
            message=f"Noise clamp [0.0–10.0] (0=disabled, ~3.0 reduces glitches; blank = {noise_cfg_label}, inherited from config):",
            default=str(overrides.get("job_noise_clamp", "")),
            validate=_RangeValidator(min_val=0.0, max_val=10.0, float_ok=True, allow_blank=True),
        )).strip()
        if noise_str:
            val = float(noise_str)
            if val == 0.0:
                if "job_noise_clamp" in overrides:
                    del overrides["job_noise_clamp"]
            else:
                overrides["job_noise_clamp"] = val
        elif "job_noise_clamp" in overrides:
            del overrides["job_noise_clamp"]

        frames_cfg_label = "auto" if cfg_frames is None else str(cfg_frames)
        frames_str = _wizard_execute(inquirer.text(
            message=f"Frames after EOS [0–50] (0=auto; blank = {frames_cfg_label}, inherited from config):",
            default=str(overrides.get("job_frames_after_eos", "")),
            validate=_RangeValidator(min_val=0, max_val=50, float_ok=False, allow_blank=True),
        )).strip()
        if frames_str:
            overrides["job_frames_after_eos"] = int(frames_str)
        elif "job_frames_after_eos" in overrides:
            del overrides["job_frames_after_eos"]

        state = {**state, "quality_overrides": overrides}
    return state


def _submenu_audio_encoding(state: WizardState, app_config) -> WizardState:
    """Audio encoding overrides: bitrate, pauses, chapter title speech."""
    from InquirerPy import inquirer

    overrides = dict(state.get("quality_overrides") or {})
    has_overrides = any(k in overrides for k in ("job_m4b_bitrate", "job_pause_line_ms", "job_pause_chapter_ms"))

    action = _wizard_execute(inquirer.select(
        message="Audio Encoding",
        choices=[
            {"name": f"Keep current ({'custom' if has_overrides else 'defaults'})", "value": "keep"},
            {"name": "Edit encoding settings…", "value": "edit"},
            {"name": "Back", "value": "back"},
        ],
    ))
    if action == "edit":
        cfg_bitrate = getattr(app_config, "m4b_bitrate", "96k")
        cfg_pause_line = getattr(app_config, "pause_line_ms", 800)
        cfg_pause_chap = getattr(app_config, "pause_chapter_ms", 2000)

        bitrate_choices = [
            {"name": f"{cfg_bitrate}  (inherited from config)", "value": None},
            {"name": "64k  (small files)", "value": "64k"},
            {"name": "96k", "value": "96k"},
            {"name": "128k", "value": "128k"},
            {"name": "192k", "value": "192k"},
            {"name": "256k  (high quality)", "value": "256k"},
        ]
        bitrate = _wizard_execute(inquirer.select(
            message="M4B bitrate:",
            choices=bitrate_choices,
            default=overrides.get("job_m4b_bitrate"),
        ))
        if bitrate is not None:
            overrides["job_m4b_bitrate"] = bitrate
        elif "job_m4b_bitrate" in overrides:
            del overrides["job_m4b_bitrate"]

        pause_line_str = _wizard_execute(inquirer.text(
            message=f"Pause between lines ms [0–5000] (blank = {cfg_pause_line}, inherited from config):",
            default=str(overrides.get("job_pause_line_ms", "")),
            validate=_RangeValidator(min_val=0, max_val=5000, allow_blank=True),
        )).strip()
        if pause_line_str:
            overrides["job_pause_line_ms"] = int(pause_line_str)
        elif "job_pause_line_ms" in overrides:
            del overrides["job_pause_line_ms"]

        pause_chap_str = _wizard_execute(inquirer.text(
            message=f"Pause between chapters ms [0–30000] (blank = {cfg_pause_chap}, inherited from config):",
            default=str(overrides.get("job_pause_chapter_ms", "")),
            validate=_RangeValidator(min_val=0, max_val=30000, allow_blank=True),
        )).strip()
        if pause_chap_str:
            overrides["job_pause_chapter_ms"] = int(pause_chap_str)
        elif "job_pause_chapter_ms" in overrides:
            del overrides["job_pause_chapter_ms"]

        state = {**state, "quality_overrides": overrides}
    return state


def _submenu_post_processing(state: WizardState, app_config) -> WizardState:
    """Per-job post-processing: enable or disable the effects chain for this job."""
    from InquirerPy import inquirer

    current_override = state.get("pp_enabled_override")
    pp_cfg = getattr(app_config, "post_processing", None)
    global_enabled = getattr(pp_cfg, "enabled", True) if pp_cfg else True

    if current_override is False:
        current_label = "disabled for this job"
    elif current_override is True:
        current_label = "enabled for this job"
    else:
        current_label = f"inherit from config ({'on' if global_enabled else 'off'})"

    action = _wizard_execute(inquirer.select(
        message=f"Audio Post-Processing  [{current_label}]",
        choices=[
            {"name": f"Keep current ({current_label})", "value": "keep"},
            {"name": "Enable for this job (override config)", "value": "enable"},
            {"name": "Disable for this job (override config)", "value": "disable"},
            {"name": f"{'on' if global_enabled else 'off'}  (inherited from config, clear override)", "value": "inherit"},
            {"name": "Back", "value": "back"},
        ],
    ))
    if action == "enable":
        state = {**state, "pp_enabled_override": True}
    elif action == "disable":
        state = {**state, "pp_enabled_override": False}
    elif action == "inherit":
        state = {**state, "pp_enabled_override": None}
    return state


def _submenu_text_preprocessing(state: WizardState, app_config) -> WizardState:
    """Text preprocessing overrides: apostrophe/contraction handling."""
    from InquirerPy import inquirer

    overrides = dict(state.get("quality_overrides") or {})

    cfg_apostrophe = getattr(app_config, "apostrophe_mode", "expand_contractions")
    cfg_apostrophe_str = cfg_apostrophe.value if hasattr(cfg_apostrophe, "value") else str(cfg_apostrophe)
    apostrophe_choices = [
        {"name": f"{cfg_apostrophe_str}  (inherited from config)", "value": None},
        {"name": "expand_contractions  (expand: don’t → do not)", "value": "expand_contractions"},
        {"name": "keep  (pass text unchanged)", "value": "keep"},
        {"name": "remove_contractions  (strip apostrophe from contractions only)", "value": "remove_contractions"},
        {"name": "always_remove  (strip every apostrophe, including names)", "value": "always_remove"},
    ]
    apostrophe_mode = _wizard_execute(inquirer.select(
        message="Apostrophe/contraction mode:",
        choices=apostrophe_choices,
        default=overrides.get("job_apostrophe_mode"),
    ))
    if apostrophe_mode is not None:
        from .. import kenkui_api as kenkui
        ApostropheMode = kenkui.ApostropheMode
        overrides["job_apostrophe_mode"] = ApostropheMode(apostrophe_mode)
    elif "job_apostrophe_mode" in overrides:
        del overrides["job_apostrophe_mode"]
    return {**state, "quality_overrides": overrides}


def _submenu_output_location(state: WizardState, app_config) -> WizardState:
    """Set per-job output directory."""
    from InquirerPy import inquirer
    from .state import reset_output_location, set_job_value, state_source

    current = state.get("output_dir") or str(Path(state["_book_path"]).parent)
    source = state_source(state, "output_dir", "fallback")

    action = _wizard_execute(inquirer.select(
        message=f"Output Location  [{current} · {source}]",
        choices=[
            {"name": f"Keep current ({current})", "value": "keep"},
            {"name": "Edit output directory…", "value": "edit"},
            {"name": "Reset to default", "value": "reset"},
            {"name": "Back", "value": "back"},
        ],
    ))
    if action == "reset":
        state = reset_output_location(state, app_config)
    elif action == "edit":
        new_dir = _wizard_execute(inquirer.text(
            message="Output directory (absolute path, or blank to reset to default):",
            default=current,
        )).strip()
        if new_dir:
            state = set_job_value(state, "output_dir", new_dir)
        else:
            state = reset_output_location(state, app_config)
    return state


def _submenu_manage_voices(state: WizardState, app_config) -> None:
    """Voice management submenu (list/filter voices). Does not modify job state."""
    from InquirerPy import inquirer
    from .voices import _voices_interactive

    _voices_interactive()
    _wizard_execute(inquirer.text(message="Press Enter to return to job setup..."))


def _state_to_job_kwargs(state: WizardState) -> dict[str, Any]:
    """Convert wizard state dict to job kwargs."""
    from .state import build_job_kwargs_from_state
    return build_job_kwargs_from_state(state)


def _step_parse(state: WizardState, app_config) -> WizardState:
    """Parse step: chapter selection."""
    from .chapter_selection import _prompt_chapter_preset_and_selection

    book_path = state["_book_path"]
    try:
        chapter_selection = _prompt_chapter_preset_and_selection(book_path)
        return {**state, "chapter_selection": chapter_selection}
    except (KeyboardInterrupt, EOFError):
        raise
    except Exception as exc:
        console.print(f"[yellow]Could not load chapter list: {exc}[/yellow]")
        return state


def _step_voice(state: WizardState, app_config) -> WizardState:
    """Voice step (single-voice): narrator voice selection."""
    from .voice_selection import _edit_narrator_voice

    return _edit_narrator_voice(state, app_config)


def _step_voices(state: WizardState, app_config) -> WizardState:
    """Voices step (multi/chapter-voice): narrator voice, series, and chapter assignment."""
    from InquirerPy import inquirer
    from InquirerPy.base.control import Choice, Separator

    from .chapter_selection import _setup_chapter_voice
    from .voice_selection import (
        _edit_narrator_voice,
        _edit_series,
        _edit_voice_assignment_mode,
    )

    mode = state.get("narration_mode", "multi")

    if mode == "chapter":
        return _setup_chapter_voice(state)

    # Multi-voice: narrator voice + series + voice assignment mode
    while True:
        voice = state.get("voice", getattr(app_config, "default_voice", "alba"))
        series_slug = state.get("series_slug")
        series_manifest = state.get("_series_manifest")
        series_name = getattr(series_manifest, "name", None) or series_slug or "None"
        assignment_mode = state.get("voice_assignment_mode", "advanced")
        if assignment_mode == "simple":
            _m = state.get("simple_male_voice", "?")
            _f = state.get("simple_female_voice", "?")
            assignment_label = f"Simple (♂ {_m} / ♀ {_f})"
        else:
            assignment_label = "Advanced"

        action = _wizard_execute(inquirer.select(
            message="Voices",
            choices=[
                Choice("voice",      f"  Narrator / fallback voice   {voice} →"),
                Choice("series",     f"  Series                      {series_name} →"),
                Choice("assignment", f"  Voice assignment            {assignment_label} →"),
                Separator("────────────────────────────────────────────"),
                Choice("back",       "  ← Back"),
            ],
        ))
        if action == "back" or action is None:
            break
        elif action == "voice":
            state = _edit_narrator_voice(state, app_config)
        elif action == "series":
            state = _edit_series(state)
        elif action == "assignment":
            state = _edit_voice_assignment_mode(state, app_config)
    return state


def _step_narration(state: WizardState, app_config) -> WizardState:
    """Narration mode menu: pick single, chapter, or multi-voice once."""
    from InquirerPy import inquirer
    from InquirerPy.base.control import Choice, Separator

    from .chapter_selection import _setup_chapter_voice

    while True:
        mode = state.get("narration_mode", "single")
        action = _wizard_execute(inquirer.select(
            message="Narration",
            choices=[
                Choice("single", "  Single narrator"),
                Choice("chapter", "  Chapter voice"),
                Choice("multi", "  Multi-voice"),
                Separator("────────────────────────────────────────────"),
                Choice("back", "  ← Back"),
            ],
            default=mode,
        ))
        if action == "back" or action is None:
            return state
        if action == "single":
            return {
                **state,
                "narration_mode": "single",
                "speaker_voices": {},
                "chapter_voices": {},
            }
        if action == "chapter":
            return _setup_chapter_voice(
                {**state, "narration_mode": "chapter", "speaker_voices": {}}
            )
        if action == "multi":
            return _step_voices(
                {**state, "narration_mode": "multi", "chapter_voices": {}},
                app_config,
            )


def _step_generate(state: WizardState, app_config) -> WizardState:
    """Generate step: TTS execution, quality, encoding, post-processing, text prep, output."""
    from InquirerPy import inquirer
    from InquirerPy.base.control import Choice, Separator
    from .state import set_tts_execution_mode

    _TTS_EXECUTION = [
        Choice("local", "  local   — run pocket-tts on this machine"),
        Choice("modal", "  modal   — run via Modal cloud"),
    ]

    while True:
        current_tts_exec = state.get("tts_execution_mode") or "local"
        has_quality = bool(state.get("quality_overrides"))
        current_bitrate = (state.get("quality_overrides") or {}).get("job_m4b_bitrate") or getattr(app_config, "m4b_bitrate", "96k")
        current_temp = (state.get("quality_overrides") or {}).get("job_temp") or getattr(app_config, "temp", 0.7)

        action = _wizard_execute(inquirer.select(
            message="Generate",
            choices=[
                Choice("tts_exec",      f"  TTS Execution           {current_tts_exec} →"),
                Choice("tts_quality",   f"  pocket-tts Quality      {'custom' if has_quality else 'defaults'} · temp {current_temp} →"),
                Choice("encoding",      f"  Audio Encoding          {current_bitrate} →"),
                Choice("postproc",      "  Post-Processing →"),
                Choice("textprep",      "  Text Preprocessing →"),
                Choice("output",        "  Output Location →"),
                Choice("voices",        "  Voice Management →"),
                Separator("────────────────────────────────────────────"),
                Choice("back",          "  ← Back"),
            ],
        ))
        if action == "back" or action is None:
            break
        elif action == "tts_exec":
            mode = _wizard_execute(inquirer.select(
                message="TTS execution mode:",
                choices=_TTS_EXECUTION,
                default=current_tts_exec,
            ))
            state = set_tts_execution_mode(state, mode)
        elif action == "tts_quality":
            state = _submenu_tts_quality(state, app_config)
        elif action == "encoding":
            state = _submenu_audio_encoding(state, app_config)
        elif action == "postproc":
            state = _submenu_post_processing(state, app_config)
        elif action == "textprep":
            state = _submenu_text_preprocessing(state, app_config)
        elif action == "output":
            state = _submenu_output_location(state, app_config)
        elif action == "voices":
            _submenu_manage_voices(state, app_config)
    return state


def _step_summary_parse(state: WizardState, app_config) -> str:
    chapter_sel = state.get("chapter_selection", {})
    preset = chapter_sel.get("preset", getattr(app_config, "default_chapter_preset", "content-only"))
    included = chapter_sel.get("included", [])
    return f"{preset} · {len(included)} chapters" if included else preset


def _step_summary_generate(state: WizardState, app_config) -> str:
    tts_exec = state.get("tts_execution_mode") or "local"
    bitrate = (state.get("quality_overrides") or {}).get("job_m4b_bitrate") or getattr(app_config, "m4b_bitrate", "96k")
    temp = (state.get("quality_overrides") or {}).get("job_temp") or getattr(app_config, "temp", 0.7)
    return f"{tts_exec} · {bitrate} · temp {temp}"


def _build_step_choices(state: WizardState, app_config, mode: str | None = None) -> list:
    """Build InquirerPy select choices for the step overview screen."""
    from InquirerPy.base.control import Choice, Separator
    from .state import state_source
    from .nlp_configuration import _step_summary_attribution, _step_summary_characters

    voice = state.get("voice", getattr(app_config, "default_voice", "alba"))
    series_slug = state.get("series_slug")
    series_manifest = state.get("_series_manifest")
    series_label = getattr(series_manifest, "name", None) or series_slug
    narration_mode = state.get("narration_mode", "single")
    output_dir = state.get("output_dir") or str(Path(state["_book_path"]).parent)
    output_source = state_source(state, "output_dir", "fallback")
    voice_source = state_source(state, "voice", "fallback")
    chapter_source = state_source(state, "chapter_preset", "fallback")

    parse_summary = _step_summary_parse(state, app_config)
    gen_summary = _step_summary_generate(state, app_config)
    chapter_voices = state.get("chapter_voices") or {}
    if narration_mode == "chapter":
        cast_summary = f"{len(chapter_voices)} chapters assigned" if chapter_voices else "not configured"
    elif narration_mode == "multi":
        assignment_mode = state.get("voice_assignment_mode", "advanced")
        cast_summary = f"{voice} · {assignment_mode}"
        if series_label:
            cast_summary += f" · series: {series_label}"
    else:
        cast_summary = f"{voice} ({voice_source})"

    choices = [
        Choice("submit", "  Submit Job"),
        Separator("────────────────────────────────────────────"),
        Choice("book_output", f"  Book & Output           {state['_book_path'].name} · {output_dir} ({output_source}) →"),
        Choice("narration",   f"  Narration               {narration_mode} →"),
        Choice("voices_cast", f"  Voices & Cast           {cast_summary} →"),
        Choice("chapters",    f"  Chapters                {parse_summary} ({chapter_source}) →"),
        Choice("generation",  f"  Generation & Audio      {gen_summary} →"),
    ]
    if narration_mode == "multi":
        choices.extend([
            Choice("characters", f"  Character Discovery     {_step_summary_characters(state, app_config)} →"),
            Choice("attribution", f"  Quote Attribution       {_step_summary_attribution(state, app_config)} →"),
        ])
    else:
        choices.extend([
            Choice("characters", "  AI / NLP                available for multi-voice →"),
        ])
    choices.extend([
        Choice("system_voice_library", "  System / Voice Library  voices, cache, local library →"),
        Separator("────────────────────────────────────────────"),
        Choice("cancel", "  Cancel"),
    ])
    return choices


def _run_step_wizard(
    book_path: Path,
    app_config,
    cli_overrides: dict[str, str] | None = None,
) -> "dict | None":
    """Grouped review hub. Returns job kwargs or None if cancelled."""
    from InquirerPy import inquirer
    from .add_profile import load_last_profile, save_last_profile
    from .chapter_selection import _submenu_chapters
    from .nlp_configuration import _step_attribution, _step_characters

    profile = load_last_profile()
    state = _init_state_from_profile(
        book_path,
        app_config,
        profile,
        cli_overrides=cli_overrides,
    )

    while True:
        action = _wizard_execute(inquirer.select(
            message=f"kentui — {book_path.name}",
            choices=_build_step_choices(state, app_config),
            default="submit",
            max_height="70%",
        ))

        if action == "submit":
            save_last_profile(_state_to_profile(state))
            return _state_to_job_kwargs(state)
        elif action is None or action == "cancel":
            return None
        elif action == "book_output":
            state = _submenu_output_location(state, app_config)
        elif action == "narration":
            state = _step_narration(state, app_config)
        elif action == "voices_cast":
            if state.get("narration_mode") == "single":
                state = _step_voice(state, app_config)
            else:
                state = _step_voices(state, app_config)
        elif action == "chapters":
            state = _submenu_chapters(state, app_config)
        elif action == "generation":
            state = _step_generate(state, app_config)
        elif action == "characters":
            if state.get("narration_mode") == "multi":
                state = _step_characters(state, app_config)
            else:
                console.print("[dim]AI / NLP settings are used by multi-voice narration.[/dim]")
        elif action == "attribution":
            if state.get("narration_mode") == "multi":
                state = _step_attribution(state, app_config)
            else:
                console.print("[dim]Quote attribution settings are used by multi-voice narration.[/dim]")
        elif action == "system_voice_library":
            _submenu_manage_voices(state, app_config)

