"""Interactive wizard and in-process job runner for bare ebook conversion.

Entry points
------------
cmd_add(args)   kentui book.epub [-c config]

Modes
-----
Interactive  book given, no -c:
    Wizard walks through chapters → narration mode → voice → output dir,
    then runs the job in-process with a Rich progress bar.

Headless  book given AND -c given:
    Loads config, runs job using defaults with a Rich progress bar.
    Exit 0 on success, 1 on failure.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import random
from types import SimpleNamespace
from typing import Literal

from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn, TimeRemainingColumn
from rich.table import Table

from ..console import console
from .progress import KentuiEtaColumn, KentuiEtaEstimator, progress_percent, update_task_from_event


# ---------------------------------------------------------------------------
# Back-navigation support
# ---------------------------------------------------------------------------


def _wizard_execute(prompt):
    """Execute an InquirerPy prompt and return its value."""
    return prompt.execute()


# ---------------------------------------------------------------------------
# Validator (replaces InquirerPy NumberValidator to fix cursor-positioning bug)
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# Config loading
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# Voice helpers
# ---------------------------------------------------------------------------


def _build_voice_choices() -> list[dict]:
    """Return InquirerPy-compatible choice list for voice selection (local registry)."""
    from .. import kenkui_api as kenkui
    from .voice_metadata import voice_id, voice_label, voice_source_group

    choices: list[dict] = []
    voices = kenkui.list_voices()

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


# ---------------------------------------------------------------------------
# Chapter selection
# ---------------------------------------------------------------------------


def _prompt_chapter_preset_and_selection(book_path: Path) -> dict:
    """Return a ChapterSelection.to_dict() based on user input (local ebook reader)."""
    from InquirerPy import inquirer
    from .. import kenkui_api as kenkui
    ChapterPreset = kenkui.ChapterPreset
    ChapterSelection = kenkui.ChapterSelection

    preset_choices = [
        {"name": "Content Only  (body chapters, skip front/back matter)", "value": "content-only"},
        {"name": "Main Chapters  (titled chapters only)", "value": "chapters-only"},
        {"name": "With Parts  (chapters + part headings)", "value": "with-parts"},
        {"name": "All  (every item in the ebook)", "value": "all"},
        {"name": "None  (skip all chapters)", "value": "none"},
    ]

    preset_val = _wizard_execute(inquirer.select(
        message="Chapter selection:",
        choices=preset_choices,
    ))

    try:
        preset_enum = ChapterPreset(preset_val)
    except ValueError:
        preset_enum = ChapterPreset.CONTENT_ONLY

    from .. import kenkui_api as kenkui
    ChapterFilter = kenkui.ChapterFilter

    console.print("Loading chapters…", end=" ")
    try:
        parsed = kenkui.parse_book(book_path)
        raw_chapters = parsed.get("chapters") if isinstance(parsed, dict) else getattr(parsed, "chapters", [])
        chapters = [SimpleNamespace(**ch) if isinstance(ch, dict) else ch for ch in raw_chapters]
        console.print(f"[green]{len(chapters)} found[/green]")
    except Exception as exc:
        console.print(f"[red]Failed to load chapters: {exc}[/red]")
        return ChapterSelection(preset=preset_enum).to_dict()

    if preset_val == "none":
        default_included: set[int] = set()
    else:
        filtered = ChapterFilter.apply_preset(chapters, preset_val)
        default_included = {ch.index for ch in filtered}

    chapter_choices = [
        {
            "name": f"[{ch.index:>3}]  {ch.title or '(untitled)'}",
            "value": ch.index,
            "enabled": ch.index in default_included,
        }
        for ch in chapters
    ]

    included = _wizard_execute(inquirer.checkbox(
        message=f"Select chapters to include (preset: {preset_val}):",
        choices=chapter_choices,
        instruction="(Space to toggle, Enter to confirm)",
    ))

    return ChapterSelection(
        preset=ChapterPreset.MANUAL if set(included) != default_included else preset_enum,
        included=included,
    ).to_dict()


# ---------------------------------------------------------------------------
# NLP scan helpers
# ---------------------------------------------------------------------------


_WIZARD_TO_KENKUI_METHOD: dict[str, str] = {
    "auto": "auto",
    "llm": "llm",
    "booknlp": "booknlp",
    "spacy": "spacy",
}


@dataclass(frozen=True)
class CacheRestoreDecision:
    """Upfront NLP cache decision for the multi-voice workflow."""

    kind: Literal["none", "fresh", "roster", "attribution"]
    result: object | None = None
    cache_path: Path | None = None

    @property
    def disables_later_cache_reads(self) -> bool:
        return self.kind in {"fresh", "roster", "attribution"}


def _run_fast_scan(
    book_path: Path,
    nlp_model: str,
    nlp_provider: str | None = None,
    series_slug: str | None = None,
    discovery_method: str | None = None,
    openrouter_discovery_concurrency: int | None = None,
    use_cache: bool = True,
):
    """Run Stage 1-2 NLP character scan. Returns FastScanResult or None.

    Checks for existing cached rosters first and prompts the user to reuse one
    or run a fresh scan (enabling side-by-side comparison of discovery methods).
    Pass use_cache=False to skip the internal cache-restore prompt entirely
    (e.g. when the caller already handled cache restoration via an upfront picker).
    """
    from .. import kenkui_api as kenkui
    list_cached_rosters = kenkui.list_cached_rosters

    _use_cache = use_cache  # local mutable alias
    if _use_cache:
        cached_rosters = list_cached_rosters(book_path)
        if cached_rosters:
            from InquirerPy import inquirer

            choices = []
            for meta in cached_rosters:
                label = meta.description or f"{meta.method} · {meta.provider}"
                ts = f"  [{meta.created_at[:19]}]" if meta.created_at else ""
                choices.append({"name": f"Reuse:  {label}{ts}", "value": ("reuse", meta)})
            choices.append({"name": "Run fresh character discovery", "value": ("fresh", None)})

            action, meta = _wizard_execute(inquirer.select(
                message="Character discovery cache found — reuse or run fresh?",
                choices=choices,
            ))

            if action == "reuse" and meta is not None:
                try:
                    return meta.load()
                except Exception as exc:
                    console.print(f"[yellow]Could not load cache ({exc}). Running fresh.[/yellow]")
            _use_cache = False  # user chose fresh (or cache load failed)

    kenkui_method = _WIZARD_TO_KENKUI_METHOD.get(discovery_method or "auto", "auto")
    console.print(f"[cyan]Scanning characters in '{book_path.name}'…[/cyan]")

    with Progress(
        TextColumn("[bold blue]{task.description}"),
        BarColumn(),
        TextColumn("{task.percentage:>3.0f}%"),
        TimeRemainingColumn(),
        console=console,
    ) as prog:
        prog_task = prog.add_task("Extracting characters…", total=100)
        try:
            result = kenkui.fast_scan(
                str(book_path),
                nlp_model=nlp_model,
                nlp_provider=nlp_provider,
                series_slug=series_slug,
                discovery_method=kenkui_method,
                openrouter_discovery_concurrency=openrouter_discovery_concurrency,
                use_cache=_use_cache,
                progress_event_callback=lambda event: update_task_from_event(
                    prog,
                    prog_task,
                    event,
                    fallback="Extracting characters…",
                ),
            )
            return result
        except Exception as exc:
            console.print(f"[red]Character scan failed: {exc}[/red]")
            return None


def _run_full_analysis(
    book_path: Path,
    nlp_model: str,
    nlp_provider: str | None = None,
    series_slug: str | None = None,
    attribution_provider: str | None = None,
    attribution_model: str | None = None,
    openrouter_discovery_concurrency: int | None = None,
    openrouter_attribution_concurrency: int | None = None,
    attribution_max_quotes_per_call: int | None = None,
    attribution_review_confidence: bool | None = None,
    review_model: str | None = None,
    discovery_method: str | None = None,
    use_cache: bool = True,
) -> "tuple[object | None, Path | None]":
    """Run full NLP attribution pipeline. Returns (NLPResult, cache_path) or (None, None).

    Checks for an existing cached attribution result first and prompts the user
    to reuse it or run fresh.  Pass use_cache=False to skip the cache-restore
    prompt entirely (e.g. when the caller already handled cache restoration).
    """
    import datetime
    from .. import kenkui_api as kenkui
    attribution_cache_path = kenkui.nlp_attribution_cache_path
    cache_result = kenkui.cache_nlp_result
    get_cached_result = kenkui.get_cached_nlp_result

    cache_provider = attribution_provider or nlp_provider
    cache_model = attribution_model or nlp_model
    _use_cache = use_cache and not (
        (attribution_max_quotes_per_call or 0) > 0
        or bool(attribution_review_confidence)
        or bool((review_model or "").strip())
    )

    cache_file = attribution_cache_path(book_path, cache_provider, cache_model)
    if _use_cache and cache_file.exists():
        cached = get_cached_result(book_path, provider=cache_provider, model=cache_model)
        if cached is not None:
            ts = datetime.datetime.fromtimestamp(
                cache_file.stat().st_mtime
            ).strftime("%Y-%m-%d %H:%M:%S")
            from InquirerPy import inquirer

            action = _wizard_execute(inquirer.select(
                message=f"Quote attribution cache found [{ts}] — reuse or run fresh?",
                choices=[
                    {"name": f"Reuse cached attribution  [{ts}]", "value": "reuse"},
                    {"name": "Run fresh attribution (overwrites cache)", "value": "fresh"},
                ],
            ))
            if action == "reuse":
                return cached, cache_file
            _use_cache = False  # user chose fresh

    kenkui_method = _WIZARD_TO_KENKUI_METHOD.get(discovery_method or "auto", "auto")
    console.print(f"[cyan]Running NLP attribution on '{book_path.name}'…[/cyan]")

    with Progress(
        TextColumn("[bold blue]{task.description}"),
        BarColumn(),
        TextColumn("{task.percentage:>3.0f}%"),
        TimeRemainingColumn(),
        console=console,
    ) as prog:
        extract_task = prog.add_task("Extracting characters…", total=100)
        attrib_task  = prog.add_task("Attributing dialogue…",  total=100)
        try:
            result = kenkui.full_analysis(
                str(book_path),
                nlp_model=nlp_model,
                nlp_provider=nlp_provider,
                series_slug=series_slug,
                discovery_method=kenkui_method,
                openrouter_discovery_concurrency=openrouter_discovery_concurrency,
                attribution_provider=attribution_provider,
                attribution_model=attribution_model,
                openrouter_attribution_concurrency=openrouter_attribution_concurrency,
                attribution_max_quotes_per_call=attribution_max_quotes_per_call,
                attribution_review_confidence=attribution_review_confidence,
                review_model=review_model,
                use_cache=_use_cache,
                extraction_progress_event_callback=lambda event: update_task_from_event(
                    prog,
                    extract_task,
                    event,
                    fallback="Extracting characters…",
                ),
                attribution_progress_event_callback=lambda event: update_task_from_event(
                    prog,
                    attrib_task,
                    event,
                    fallback="Attributing dialogue…",
                ),
            )
        except Exception as exc:
            console.print(f"[red]NLP attribution failed: {exc}[/red]")
            return None, None

    try:
        new_cache_path = cache_result(result, book_path, provider=cache_provider, model=cache_model)
        return result, new_cache_path
    except Exception as exc:
        console.print(f"[yellow]Could not cache NLP result: {exc}[/yellow]")
        return result, None


def _run_attribution_only(
    book_path: Path,
    roster,
    job_kwargs: dict,
    nlp_model: str,
    nlp_provider: str | None = None,
    attribution_provider: str | None = None,
    attribution_model: str | None = None,
    openrouter_attribution_concurrency: int | None = None,
    attribution_max_quotes_per_call: int | None = None,
    attribution_review_confidence: bool | None = None,
    review_model: str | None = None,
    use_cache: bool = True,
) -> "tuple[object | None, Path | None]":
    """Run quote attribution using a previously discovered roster."""
    import time

    from .job_config import chapter_filters_from_selection
    from .. import kenkui_api as kenkui

    chapter_filters, _included_indices = chapter_filters_from_selection(
        job_kwargs.get("chapter_selection") or {}
    )
    cache_provider = attribution_provider or nlp_provider
    cache_model = attribution_model or nlp_model
    provider_label = cache_provider or "default"
    model_label = attribution_model or nlp_model or "default"

    console.print(f"[cyan]Attributing dialogue with {provider_label}/{model_label}…[/cyan]")

    with Progress(
        TextColumn("[bold blue]{task.description}"),
        BarColumn(),
        TextColumn("{task.percentage:>3.0f}%"),
        TimeRemainingColumn(),
        console=console,
    ) as prog:
        attrib_task = prog.add_task("Attributing dialogue…", total=100)
        try:
            chapters = kenkui.load_chapters(book_path, chapter_filters=chapter_filters)
            started = time.monotonic()
            result = kenkui.attribute_only(
                roster=roster,
                chapters=chapters,
                ebook_path=book_path,
                nlp_model=nlp_model,
                nlp_provider=nlp_provider,
                attribution_provider=attribution_provider,
                attribution_model=attribution_model,
                openrouter_attribution_concurrency=openrouter_attribution_concurrency,
                attribution_max_quotes_per_call=attribution_max_quotes_per_call,
                attribution_review_confidence=attribution_review_confidence,
                review_model=review_model,
                use_cache=use_cache,
                progress_event_callback=lambda event: update_task_from_event(
                    prog,
                    attrib_task,
                    event,
                    fallback="Attributing dialogue…",
                ),
            )
            elapsed = time.monotonic() - started
        except Exception as exc:
            console.print(f"[red]NLP attribution failed: {exc}[/red]")
            return None, None

    attributed_quotes = sum(
        1
        for chapter in getattr(result, "chapters", [])
        for segment in (getattr(chapter, "segments", None) or [])
        if getattr(segment, "speaker", "") not in {"", "NARRATOR", "Unknown"}
        and not getattr(segment, "is_scene_break", False)
    )
    chapter_count = len(getattr(result, "chapters", []) or [])
    console.print(
        "[dim]Attribution "
        f"{provider_label}/{model_label}: {elapsed:.1f}s, "
        f"{chapter_count} chapters, {attributed_quotes} attributed quote segments.[/dim]"
    )
    if chapter_count and attributed_quotes == 0:
        console.print("[yellow]Warning: attribution returned zero quote assignments.[/yellow]")

    try:
        cache_path = kenkui.cache_nlp_result(
            result,
            book_path,
            provider=cache_provider,
            model=cache_model,
        )
        verified = kenkui.get_cached_nlp_result(
            book_path,
            provider=cache_provider,
            model=cache_model,
        )
    except Exception as exc:
        console.print(f"[yellow]Could not verify NLP cache: {exc}[/yellow]")
        return result, None

    if verified is None or not cache_path.exists():
        console.print("[yellow]Could not verify NLP cache. Per-segment generation disabled.[/yellow]")
        return result, None

    return result, cache_path


# ---------------------------------------------------------------------------
# Cache discovery + restore helpers
# ---------------------------------------------------------------------------


def _find_all_caches(book_path: Path) -> list:
    """Return a flat list of typed cache entries for *book_path*, newest-first.

    Returns a combined list: roster 2-tuples ``("roster", meta)`` first (newest
    first), then attribution 4-tuples ``("attribution", path, provider,
    mtime_str)`` (newest first).  Returns an empty list when the nlp_cache dir
    does not exist or contains no matching files.
    """
    from .. import kenkui_api as kenkui
    list_cached_rosters = kenkui.list_cached_rosters
    attribution_cache_path = kenkui.nlp_attribution_cache_path
    book_hash = kenkui.book_hash

    # -- Roster entries -------------------------------------------------------
    roster_entries: list = []
    for meta in list_cached_rosters(book_path):
        roster_entries.append(("roster", meta))

    # -- Attribution entries --------------------------------------------------
    cache_dir = attribution_cache_path(book_path).parent
    if not cache_dir.exists():
        return roster_entries  # may already be empty

    h = book_hash(book_path)
    import datetime

    attribution_raw: list = []
    for f in cache_dir.glob(f"{h}*.json"):
        stem = f.stem
        # Exclude roster, chunk, and extraction step files
        if "-roster" in stem or "-chunk-" in stem or "-extraction-" in stem:
            continue
        # Infer provider/model from filename stem:
        # "{hash}" → ollama, "{hash}-{provider}" → provider, "{hash}-{provider}-{model}" → provider/model
        suffix = stem[len(h):]  # everything after the hash
        if suffix == "":
            provider = "ollama"
            model = ""
        elif suffix.startswith("-"):
            provider_model = suffix[1:]
            provider, _, model = provider_model.partition("-")
        else:
            continue  # unexpected format — skip
        mtime = f.stat().st_mtime
        mtime_str = datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
        attribution_raw.append((mtime, f, provider, model, mtime_str))

    attribution_raw.sort(key=lambda t: t[0], reverse=True)
    attribution_entries = [
        ("attribution", f, provider, model, mtime_str)
        for _, f, provider, model, mtime_str in attribution_raw
    ]

    return roster_entries + attribution_entries


def _prompt_restore_from_cache(
    book_path: Path,
    *,
    allow_attribution_restore: bool = True,
) -> CacheRestoreDecision:
    """Show an InquirerPy picker to restore NLP data from cache or run fresh.

    Returns one of:
    - ``CacheRestoreDecision("roster", fast_scan_result)`` when a roster cache is chosen
    - ``CacheRestoreDecision("attribution", nlp_result, path)`` when an attribution cache is chosen
    - ``CacheRestoreDecision("fresh")`` when the user picks "Run fresh"
    - ``CacheRestoreDecision("none")`` when no caches exist
    """
    entries = _find_all_caches(book_path)
    if not entries:
        return CacheRestoreDecision("none")

    from InquirerPy import inquirer
    from InquirerPy.separator import Separator
    from .. import kenkui_api as kenkui
    get_cached_result = kenkui.get_cached_nlp_result

    roster_entries = [e for e in entries if e[0] == "roster"]
    attribution_entries = [
        e for e in entries if e[0] == "attribution" and allow_attribution_restore
    ]

    choices: list = []

    for entry in roster_entries:
        _, meta = entry
        label = f"[Roster]    {meta.method} · {meta.provider} · {meta.model}  [{meta.created_at[:16]}]"
        choices.append({"name": label, "value": entry})

    if roster_entries and attribution_entries:
        choices.append(Separator("────────────────────────────────────"))

    for entry in attribution_entries:
        _, path, provider, model, mtime_str = entry
        label = f"[Complete]  {provider}{f' · {model}' if model else ''}  [{mtime_str}]"
        choices.append({"name": label, "value": entry})

    choices.append(Separator("────────────────────────────────────"))
    choices.append({"name": "Run fresh character discovery", "value": None})

    selected = _wizard_execute(
        inquirer.select(
            message="Restore from NLP cache — or run fresh?",
            choices=choices,
        )
    )

    if selected is None:
        return CacheRestoreDecision("fresh")

    kind = selected[0]

    if kind == "roster":
        _, meta = selected
        try:
            fast_scan_result = meta.load()
            return CacheRestoreDecision("roster", fast_scan_result)
        except Exception as exc:
            console.print(f"[yellow]Could not load roster cache ({exc}). Running fresh.[/yellow]")
            return CacheRestoreDecision("fresh")

    if kind == "attribution":
        _, path, provider, model, mtime_str = selected
        try:
            nlp_result = get_cached_result(book_path, provider=provider, model=model)
        except Exception:
            nlp_result = None
        if nlp_result is not None:
            return CacheRestoreDecision("attribution", nlp_result, path)
        console.print("[yellow]Could not load attribution cache. Running fresh.[/yellow]")
        return CacheRestoreDecision("fresh")

    return CacheRestoreDecision("fresh")  # unexpected — treat as fresh


# ---------------------------------------------------------------------------
# Multi-voice helpers
# ---------------------------------------------------------------------------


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
    from .. import kenkui_api as kenkui
    from .voice_metadata import voice_excluded, voice_id

    excluded = set(excluded_voices or [])
    pools: dict[str, list[str]] = {"male": [], "female": [], "other": []}
    for voice in kenkui.list_voices():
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


# ---------------------------------------------------------------------------
# Multi-voice requirements check
# ---------------------------------------------------------------------------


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
    from .. import kenkui_api as kenkui
    from .voice_metadata import voice_id

    male_voices = [voice_id(v) for v in kenkui.list_voices(gender="Male")]
    female_voices = [voice_id(v) for v in kenkui.list_voices(gender="Female")]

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


def _prompt_chapter_voices(chapters, default_voice: str) -> dict[str, str]:
    """Chapter-voice mode: assign a voice per chapter.

    Returns {str(chapter_index): voice_name}.
    """
    from rich.rule import Rule

    console.print()
    console.print(Rule("[bold]Chapter Voice Assignment[/bold]"))
    console.print("[dim]Assign a voice for each chapter. Press Enter to accept the default.[/dim]")
    console.print()

    chapter_voices: dict[str, str] = {}
    for ch in chapters:
        voice = _prompt_voice(
            default=default_voice,
            message=f"Voice for '{ch.title[:50]}':",
        )
        chapter_voices[str(ch.index)] = voice

    return chapter_voices


def _prompt_quality_overrides(app_config) -> dict:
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


# ---------------------------------------------------------------------------
# Hub-and-spoke confirmation screen
# ---------------------------------------------------------------------------


def _init_state_from_profile(
    book_path,
    app_config,
    profile: dict,
    cli_overrides: dict[str, str] | None = None,
) -> dict:
    """Build initial wizard state from last profile, falling back to app_config defaults."""
    from .state import init_confirmation_state
    _VALID_EXEC = {"local", "modal"}
    profile = {
        **profile,
        "job_nlp_execution_mode": profile.get("job_nlp_execution_mode") if profile.get("job_nlp_execution_mode") in _VALID_EXEC else None,
        "job_attribution_execution_mode": profile.get("job_attribution_execution_mode") if profile.get("job_attribution_execution_mode") in _VALID_EXEC else None,
    }
    return init_confirmation_state(book_path, app_config, profile, cli_overrides=cli_overrides)


def _state_to_profile(state: dict) -> dict:
    """Extract saveable profile keys from wizard state."""
    from .state import confirmation_state_to_profile
    return confirmation_state_to_profile(state)


def _submenu_chapters(state: dict, app_config) -> dict:
    """Chapter selection submenu. Returns updated state."""
    from InquirerPy import inquirer
    from .state import reset_chapter_selection

    action = _wizard_execute(inquirer.select(
        message="Chapters",
        choices=[
            {"name": f"Keep current ({state['chapter_selection'].get('preset', 'content-only')})", "value": "keep"},
            {"name": "Select chapters...", "value": "select"},
            {"name": "Reset to defaults", "value": "reset"},
            {"name": "Back", "value": "back"},
        ],
    ))
    if action == "reset":
        state = reset_chapter_selection(state, app_config)
    elif action == "select":
        book_path = state["_book_path"]
        try:
            chapter_selection = _prompt_chapter_preset_and_selection(book_path)
            sources = dict(state.get("_sources") or {})
            sources["chapter_preset"] = "this job"
            state = {**state, "chapter_selection": chapter_selection, "_sources": sources}
        except (KeyboardInterrupt, EOFError):
            raise
        except Exception as exc:
            console.print(f"[yellow]Could not load chapter list: {exc}[/yellow]")
    return state


def _edit_narrator_voice(state: dict, app_config) -> dict:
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


def _setup_multi_voice(state: dict, app_config) -> dict:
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


def _edit_series(state: dict) -> dict:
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


def _setup_chapter_voice(state: dict) -> dict:
    """Run chapter-voice assignment flow. Returns updated state."""
    from types import SimpleNamespace
    from .. import kenkui_api as kenkui
    from .state import apply_chapter_voice_setup

    book_path = state["_book_path"]
    voice = state.get("voice", "alba")

    try:
        parsed = kenkui.parse_book(str(book_path))
    except Exception as exc:
        console.print(f"[red]Could not load chapter list: {exc}[/red]")
        return state

    raw_chapters = parsed.get("chapters") if isinstance(parsed, dict) else getattr(parsed, "chapters", [])
    chapters = [SimpleNamespace(**chapter) if isinstance(chapter, dict) else chapter for chapter in raw_chapters]
    if not chapters:
        console.print("[yellow]No chapters found.[/yellow]")
        return state

    chapter_voices = _prompt_chapter_voices(chapters, default_voice=voice)
    return apply_chapter_voice_setup(state, chapter_voices)


def _step_narration(state: dict, app_config) -> dict:
    """Narration mode menu: pick single, chapter, or multi-voice once."""
    from InquirerPy import inquirer
    from InquirerPy.base.control import Choice, Separator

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


def _submenu_tts_quality(state: dict, app_config) -> dict:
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


def _submenu_audio_encoding(state: dict, app_config) -> dict:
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


def _submenu_post_processing(state: dict, app_config) -> dict:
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


def _submenu_text_preprocessing(state: dict, app_config) -> dict:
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


def _submenu_output_location(state: dict, app_config) -> dict:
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


def _submenu_manage_voices(state: dict, app_config) -> None:
    """Voice management submenu (list/filter voices). Does not modify job state."""
    from InquirerPy import inquirer
    from .voices import _voices_interactive

    _voices_interactive()
    _wizard_execute(inquirer.text(message="Press Enter to return to job setup..."))


def _state_to_job_kwargs(state: dict) -> dict:
    """Convert wizard state dict to job kwargs."""
    from .state import build_job_kwargs_from_state
    return build_job_kwargs_from_state(state)


# ---------------------------------------------------------------------------
# Step sub-screens (mode-first wizard)
# ---------------------------------------------------------------------------


def _step_parse(state: dict, app_config) -> dict:
    """Parse step: chapter selection."""
    book_path = state["_book_path"]
    try:
        chapter_selection = _prompt_chapter_preset_and_selection(book_path)
        return {**state, "chapter_selection": chapter_selection}
    except (KeyboardInterrupt, EOFError):
        raise
    except Exception as exc:
        console.print(f"[yellow]Could not load chapter list: {exc}[/yellow]")
        return state


def _step_voice(state: dict, app_config) -> dict:
    """Voice step (single-voice): narrator voice selection."""
    return _edit_narrator_voice(state, app_config)


def _edit_voice_assignment_mode(state: dict, app_config) -> dict:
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


def _step_voices(state: dict, app_config) -> dict:
    """Voices step (multi/chapter-voice): narrator voice, series, and chapter assignment."""
    from InquirerPy import inquirer
    from InquirerPy.base.control import Choice, Separator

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


def _step_characters(state: dict, app_config) -> dict:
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


def _step_attribution(state: dict, app_config) -> dict:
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


def _step_generate(state: dict, app_config) -> dict:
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


# ---------------------------------------------------------------------------
# Step overview helpers
# ---------------------------------------------------------------------------


def _step_summary_parse(state: dict, app_config) -> str:
    chapter_sel = state.get("chapter_selection", {})
    preset = chapter_sel.get("preset", getattr(app_config, "default_chapter_preset", "content-only"))
    included = chapter_sel.get("included", [])
    return f"{preset} · {len(included)} chapters" if included else preset


def _step_summary_characters(state: dict, app_config) -> str:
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


def _step_summary_attribution(state: dict, app_config) -> str:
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


def _step_summary_generate(state: dict, app_config) -> str:
    tts_exec = state.get("tts_execution_mode") or "local"
    bitrate = (state.get("quality_overrides") or {}).get("job_m4b_bitrate") or getattr(app_config, "m4b_bitrate", "96k")
    temp = (state.get("quality_overrides") or {}).get("job_temp") or getattr(app_config, "temp", 0.7)
    return f"{tts_exec} · {bitrate} · temp {temp}"


def _build_step_choices(state: dict, app_config, mode: str | None = None) -> list:
    """Build InquirerPy select choices for the step overview screen."""
    from InquirerPy.base.control import Choice, Separator
    from .state import state_source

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


# ---------------------------------------------------------------------------
# Step wizard entry point
# ---------------------------------------------------------------------------


def _run_step_wizard(
    book_path: Path,
    app_config,
    cli_overrides: dict[str, str] | None = None,
) -> "dict | None":
    """Grouped review hub. Returns job kwargs or None if cancelled."""
    from InquirerPy import inquirer
    from .add_profile import load_last_profile, save_last_profile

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


# ---------------------------------------------------------------------------
# ProcessingConfig builder
# ---------------------------------------------------------------------------


def _build_processing_config(job_kwargs: dict, app_config):
    """Convert wizard job_kwargs + AppConfig into a ProcessingConfig for kenkui.run_job()."""
    from .job_config import build_processing_config

    return build_processing_config(job_kwargs, app_config)


# ---------------------------------------------------------------------------
# Job runner
# ---------------------------------------------------------------------------


def _run_job_with_progress(config) -> int:
    """Call kenkui.run_job() with a Rich progress bar. Returns 0 on success, 1 on failure."""
    from .. import kenkui_api as kenkui

    with Progress(
        SpinnerColumn(),
        BarColumn(),
        TextColumn("[progress.percentage]{task.percentage:>5.1f}%"),
        TextColumn("{task.description}"),
        KentuiEtaColumn(),
        TimeElapsedColumn(),
        console=console,
    ) as prog:
        task = prog.add_task("Starting…", total=100)
        chapter_tasks: dict[int, int] = {}
        eta_estimator = KentuiEtaEstimator()

        def _on_progress(event):
            desc = event.message[:60] if event.message else "Processing…"
            prog.update(
                task,
                completed=progress_percent(event),
                description=desc,
                eta_seconds=eta_estimator.estimate(event),
            )
            active = tuple(
                sorted(
                    getattr(event, "active_chapters", ()) or (),
                    key=lambda chapter: chapter.index,
                )
            )
            active_indices = {chapter.index for chapter in active}
            for chapter in active:
                chapter_task = chapter_tasks.get(chapter.index)
                total = chapter.total_units if chapter.total_units > 0 else 1
                completed = min(chapter.completed_units, total)
                description = f"  [{chapter.index:>3}] {chapter.title or '(untitled)'}"
                if chapter_task is None:
                    chapter_task = prog.add_task(
                        description[:80],
                        total=total,
                        completed=completed,
                        eta_seconds=None,
                    )
                    chapter_tasks[chapter.index] = chapter_task
                else:
                    prog.update(
                        chapter_task,
                        total=total,
                        completed=completed,
                        description=description[:80],
                        eta_seconds=None,
                        visible=True,
                    )
            for chapter_index, chapter_task in list(chapter_tasks.items()):
                if chapter_index not in active_indices:
                    prog.update(chapter_task, visible=False, eta_seconds=None)

        try:
            ok = kenkui.run_job(config, progress_callback=_on_progress)
        except Exception as exc:
            console.print(f"\n[red]Job failed: {exc}[/red]")
            return 1

    if ok:
        out = str(config.output_path) if config.output_path else "(see output dir)"
        console.print(f"\n[green]Done! Output: {out}[/green]")
        return 0
    else:
        console.print("\n[red]Job failed.[/red]")
        return 1


# ---------------------------------------------------------------------------
# Multi-voice pre-processing (scan + assignment before job)
# ---------------------------------------------------------------------------


def _prepare_multi_voice(job_kwargs: dict, book_path: Path, app_config) -> dict:
    """For multi-voice jobs: check NLP caches upfront, run fast_scan, prompt voice assignments, run attribution.

    If cached roster or attribution data exists for the book, prompts the user to restore from it.
    Restoring from attribution skips both NLP steps. Restoring from a roster skips only fast_scan.

    Returns updated job_kwargs with speaker_voices and annotated_chapters_path set.
    Falls back to single-voice on failure.
    """
    nlp_provider = job_kwargs.get("job_nlp_provider") or getattr(app_config, "nlp_provider", "ollama")
    nlp_model = job_kwargs.get("job_nlp_model") or getattr(app_config, "nlp_model", "llama3.2")
    discovery_method = job_kwargs.get("job_character_discovery_method") or "auto"
    attribution_provider = job_kwargs.get("job_attribution_provider") or nlp_provider
    attribution_model = job_kwargs.get("job_attribution_model") or nlp_model
    openrouter_concurrency = job_kwargs.get("job_openrouter_attribution_concurrency") or getattr(
        app_config,
        "nlp_openrouter_attribution_concurrency",
        4,
    )
    attribution_max_quotes_per_call = job_kwargs.get("job_attribution_max_quotes_per_call")
    if attribution_max_quotes_per_call is None:
        attribution_max_quotes_per_call = getattr(app_config, "nlp_attribution_max_quotes_per_call", 0)
    attribution_review_confidence = job_kwargs.get("job_attribution_review_confidence")
    if attribution_review_confidence is None:
        attribution_review_confidence = getattr(app_config, "nlp_attribution_review_confidence", False)
    review_model = job_kwargs.get("job_attribution_review_model")
    if review_model is None:
        review_model = getattr(app_config, "nlp_review_model", "")
    advanced_attribution_active = _has_advanced_attribution_settings(job_kwargs, app_config)
    series_slug = job_kwargs.get("series_slug")
    narrator_voice = job_kwargs.get("voice", "alba")
    voice_assignment_mode = job_kwargs.get("voice_assignment_mode")
    simple_male_voice = job_kwargs.get("simple_male_voice")
    simple_female_voice = job_kwargs.get("simple_female_voice")

    if voice_assignment_mode is None:
        from InquirerPy import inquirer

        voice_assignment_mode = _wizard_execute(inquirer.select(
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
            default="advanced",
        ))
        if voice_assignment_mode is not None:
            job_kwargs = {**job_kwargs, "voice_assignment_mode": voice_assignment_mode}

    if voice_assignment_mode == "simple" and not (simple_male_voice and simple_female_voice):
        simple_male_voice, simple_female_voice = _prompt_simple_voice_pair(
            narrator_voice,
            {
                "simple_male_voice": simple_male_voice,
                "simple_female_voice": simple_female_voice,
            },
        )
        job_kwargs = {
            **job_kwargs,
            "simple_male_voice": simple_male_voice,
            "simple_female_voice": simple_female_voice,
        }

    # Upfront cache check — may skip NLP steps entirely
    cache_decision = _prompt_restore_from_cache(
        book_path,
        allow_attribution_restore=not advanced_attribution_active,
    )
    scan_result = None

    if cache_decision.kind in {"roster", "attribution"} and cache_decision.result is not None:
        result = cache_decision.result
        if cache_decision.kind == "attribution" and cache_decision.cache_path:
            # Full restoration: skip both character scan and attribution
            speaker_voices = _prompt_multivoice_character_voices(
                result,
                narrator_voice,
                excluded_voices=[narrator_voice],
                mode=voice_assignment_mode,
                simple_male_voice=simple_male_voice,
                simple_female_voice=simple_female_voice,
            )
            job_kwargs = {**job_kwargs, "speaker_voices": speaker_voices}
            job_kwargs = {**job_kwargs, "annotated_chapters_path": str(cache_decision.cache_path)}
            return job_kwargs
        # Roster restoration skips character scan, then runs attribution-only below.
        scan_result = result
    else:
        # No cache restored — run Stage 1-2 character scan
        scan_result = _run_fast_scan(
            book_path, nlp_model,
            nlp_provider=nlp_provider,
            series_slug=series_slug,
            discovery_method=discovery_method,
            openrouter_discovery_concurrency=job_kwargs.get("job_openrouter_discovery_concurrency")
            or getattr(app_config, "nlp_openrouter_discovery_concurrency", 4),
            use_cache=False,  # upfront picker already showed all caches
        )
        if scan_result is None:
            from InquirerPy import inquirer
            from InquirerPy.base.control import Choice

            console.print("[red]Character scan failed.[/red]")
            action = _wizard_execute(inquirer.select(
                message="How do you want to proceed?",
                choices=[
                    Choice("single", "Continue in single-voice mode"),
                    Choice("cancel", "Cancel — abort the job"),
                ],
            ))
            if action == "cancel" or action is None:
                raise KeyboardInterrupt("User cancelled after scan failure")
            job_kwargs = {**job_kwargs, "narration_mode": "single"}
            job_kwargs.pop("speaker_voices", None)
            return job_kwargs

    roster = getattr(scan_result, "roster", None)
    attributed_result = None
    if roster is not None:
        attributed_result, cache_path = _run_attribution_only(
            book_path,
            roster,
            job_kwargs,
            nlp_model,
            nlp_provider=nlp_provider,
            attribution_provider=attribution_provider,
            attribution_model=attribution_model,
            openrouter_attribution_concurrency=openrouter_concurrency,
            attribution_max_quotes_per_call=attribution_max_quotes_per_call,
            attribution_review_confidence=attribution_review_confidence,
            review_model=review_model,
            use_cache=cache_decision.kind != "fresh",
        )
    else:
        attributed_result, cache_path = _run_full_analysis(
            book_path, nlp_model,
            nlp_provider=nlp_provider,
            series_slug=series_slug,
            attribution_provider=attribution_provider,
            attribution_model=attribution_model,
            openrouter_discovery_concurrency=job_kwargs.get("job_openrouter_discovery_concurrency")
            or getattr(app_config, "nlp_openrouter_discovery_concurrency", 4),
            openrouter_attribution_concurrency=openrouter_concurrency,
            attribution_max_quotes_per_call=attribution_max_quotes_per_call,
            attribution_review_confidence=attribution_review_confidence,
            review_model=review_model,
            discovery_method=discovery_method,
            use_cache=not cache_decision.disables_later_cache_reads,
        )
    if cache_path:
        assignment_source = attributed_result or scan_result
        speaker_voices = _prompt_multivoice_character_voices(
            assignment_source,
            narrator_voice,
            excluded_voices=[narrator_voice],
            mode=voice_assignment_mode,
            simple_male_voice=simple_male_voice,
            simple_female_voice=simple_female_voice,
        )
        job_kwargs = {**job_kwargs, "speaker_voices": speaker_voices}
        job_kwargs = {**job_kwargs, "annotated_chapters_path": str(cache_path)}
    else:
        from InquirerPy import inquirer
        from InquirerPy.base.control import Choice

        console.print("[yellow]Quote attribution failed — per-segment voice switching will be disabled.[/yellow]")
        speaker_voices = _prompt_multivoice_character_voices(
            scan_result,
            narrator_voice,
            excluded_voices=[narrator_voice],
            mode=voice_assignment_mode,
            simple_male_voice=simple_male_voice,
            simple_female_voice=simple_female_voice,
        )
        job_kwargs = {**job_kwargs, "speaker_voices": speaker_voices}
        action = _wizard_execute(inquirer.select(
            message="Attribution failed. How do you want to proceed?",
            choices=[
                Choice("continue", "Continue (voices assigned by character, not per quote)"),
                Choice("cancel", "Cancel"),
            ],
        ))
        if action == "cancel" or action is None:
            raise KeyboardInterrupt("User cancelled after attribution failure")

    return job_kwargs


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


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
