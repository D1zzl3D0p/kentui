"""Steps CLI — parse / attribute / generate pipeline commands calling kenkui directly."""
from __future__ import annotations

import sys
from pathlib import Path


def cmd_step(command: str, args) -> int:
    """Dispatch a single pipeline step command."""
    book: Path = args.book
    if not book.exists():
        print(f"Error: file not found: {book}", file=sys.stderr)
        return 1

    config_path = getattr(args, "config", None)
    output = getattr(args, "output", None)

    if command == "discover":
        return _cmd_discover(book, args)
    elif command == "parse":
        return _cmd_parse(book, config_path)
    elif command == "attribute":
        return _cmd_attribute(book, config_path)
    elif command == "generate":
        return _cmd_generate(book, config_path, output)
    else:
        print(f"Unknown step: {command}", file=sys.stderr)
        return 1


_DISCOVER_METHOD_MAP = {"llm": "ollama", "auto": "auto", "booknlp": "booknlp", "spacy": "spacy"}


def _cmd_discover(book: Path, args) -> int:
    """Discover characters and cache the roster. Shows a picker if multiple rosters exist."""
    from rich.console import Console
    from rich.progress import BarColumn, Progress, TextColumn, TimeRemainingColumn
    from .. import kenkui_api as kenkui
    from .progress import update_task_from_event

    console = Console()
    config_path = getattr(args, "config", None)
    method = getattr(args, "method", "auto") or "auto"
    kenkui_method = _DISCOVER_METHOD_MAP.get(method, method)
    provider = getattr(args, "provider", None)
    model = getattr(args, "model", None)
    description = getattr(args, "description", None)
    force = getattr(args, "force", False)

    if not force:
        rosters = kenkui.list_cached_rosters(book)
        cached = None
        for meta in rosters:
            if (
                (kenkui_method == "auto" or meta.method == kenkui_method)
                and (provider is None or meta.provider == provider)
            ):
                cached = meta.load()
                break
        if cached is not None:
            console.print("[dim]Using cached roster[/dim]")
            return 0

    with Progress(
        TextColumn("[bold blue]{task.description}"),
        BarColumn(),
        TextColumn("{task.percentage:>3.0f}%"),
        TimeRemainingColumn(),
        console=console,
    ) as prog:
        task = prog.add_task("Extracting characters…", total=100)
        try:
            result = kenkui.fast_scan(
                str(book),
                config_path=config_path,
                discovery_method=kenkui_method,
                nlp_provider=provider,
                nlp_model=model,
                progress_callback=lambda pct, msg: prog.update(
                    task,
                    completed=pct,
                    description=(msg or "Extracting…")[:80],
                ),
                progress_event_callback=lambda event: update_task_from_event(
                    prog,
                    task,
                    event,
                    fallback="Extracting characters…",
                ),
            )
        except FileNotFoundError as exc:
            console.print(f"[red]{exc}[/red]")
            return 1

    if description and kenkui_method != "auto":
        kenkui.cache_roster(result, book, method=kenkui_method, provider=provider, model=model, description=description)

    console.print(f"[bold]Characters found:[/bold] {len(result.characters)}")
    for c in result.characters[:10]:
        console.print(f"  {c.display_name} ({c.mention_count} mentions)")
    if len(result.characters) > 10:
        console.print(f"  … and {len(result.characters) - 10} more")
    return 0


def _cmd_parse(book: Path, config_path: str | None) -> int:
    """Stage 1-2: scan entities and cache the character roster."""
    from rich.console import Console
    from rich.progress import BarColumn, Progress, TextColumn, TimeRemainingColumn
    from .. import kenkui_api as kenkui
    from .progress import update_task_from_event

    console = Console()

    with Progress(
        TextColumn("[bold blue]{task.description}"),
        BarColumn(),
        TextColumn("{task.percentage:>3.0f}%"),
        TimeRemainingColumn(),
        console=console,
    ) as prog:
        task = prog.add_task("Extracting characters…", total=100)
        try:
            result = kenkui.fast_scan(
                str(book),
                config_path=config_path,
                progress_callback=lambda pct, msg: prog.update(
                    task,
                    completed=pct,
                    description=(msg or "Extracting…")[:80],
                ),
                progress_event_callback=lambda event: update_task_from_event(
                    prog,
                    task,
                    event,
                    fallback="Extracting characters…",
                ),
            )
        except FileNotFoundError as exc:
            console.print(f"[red]{exc}[/red]")
            return 1

    console.print(f"[bold]Characters found:[/bold] {len(result.characters)}")
    for c in result.characters[:10]:
        console.print(f"  {c.display_name} ({c.mention_count} mentions)")
    if len(result.characters) > 10:
        console.print(f"  … and {len(result.characters) - 10} more")
    return 0


def _cmd_attribute(book: Path, config_path: str | None) -> int:
    """Stage 3-4: run quote attribution using a cached roster."""
    from rich.console import Console
    from rich.progress import BarColumn, Progress, TextColumn, TimeRemainingColumn
    from .. import kenkui_api as kenkui
    from .progress import update_task_from_event

    console = Console()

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
                str(book),
                config_path=config_path,
                extraction_progress_callback=lambda pct, msg: prog.update(
                    extract_task,
                    completed=pct,
                    description=(msg or "Extracting…")[:80],
                ),
                attribution_progress_callback=lambda pct, msg: prog.update(
                    attrib_task,
                    completed=pct,
                    description=(msg or "Attributing…")[:80],
                ),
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
        except FileNotFoundError as exc:
            console.print(f"[red]{exc}[/red]")
            return 1

    console.print(f"[bold]Characters attributed:[/bold] {len(result.characters)}")
    console.print(f"[bold]Chapters processed:[/bold] {len(result.chapters)}")
    return 0


def _cmd_generate(book: Path, config_path: str | None, output: str | None) -> int:
    """TTS + stitch: generate the audiobook from a cached NLP result."""
    from rich.console import Console
    from rich.progress import Progress, BarColumn, TextColumn
    from .. import kenkui_api as kenkui
    from .job_config import build_processing_config
    from .progress import KentuiEtaColumn, KentuiEtaEstimator, progress_percent
    from .state import default_output_dir_for_book

    console = Console()
    config = kenkui.load_config(config_path)
    output_path = (
        str(Path(output).expanduser().resolve())
        if output
        else default_output_dir_for_book(book, config).value
    )

    cfg = build_processing_config(
        {
            "ebook_path": str(book),
            "voice": config.default_voice,
            "chapter_selection": {"preset": config.default_chapter_preset, "included": []},
            "output_path": output_path,
        },
        config,
    )

    with Progress(
        TextColumn("[bold blue]{task.description}"),
        BarColumn(),
        TextColumn("{task.percentage:>3.0f}%"),
        KentuiEtaColumn(),
        console=console,
    ) as prog:
        task = prog.add_task("Generating audiobook…", total=100)
        eta_estimator = KentuiEtaEstimator()

        def _progress(event) -> None:
            prog.update(
                task,
                completed=progress_percent(event),
                description=event.message or "Processing…",
                eta_seconds=eta_estimator.estimate(event),
            )

        success = kenkui.run_job(cfg, progress_callback=_progress)

    if success:
        console.print("[bold green]✓ Audiobook generated successfully.[/bold green]")
        return 0
    else:
        console.print("[red]✗ Generation failed.[/red]")
        return 1
