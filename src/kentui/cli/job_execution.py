"""Job execution: NLP scans, cache restore, multi-voice preparation, and the job runner."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from rich.progress import (
    BarColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeElapsedColumn,
    TimeRemainingColumn,
)

from ..console import console
from .progress import KentuiEtaColumn, KentuiEtaEstimator, progress_percent, update_task_from_event
from .wizard_flow import _wizard_execute
from .nlp_configuration import _has_advanced_attribution_settings
from .voice_selection import (
    _prompt_multivoice_character_voices,
    _prompt_simple_voice_pair,
)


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

    return CacheRestoreDecision("fresh")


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


def _build_processing_config(job_kwargs: dict, app_config):
    """Convert wizard job_kwargs + AppConfig into a ProcessingConfig for kenkui.run_job()."""
    from .job_config import build_processing_config

    return build_processing_config(job_kwargs, app_config)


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
