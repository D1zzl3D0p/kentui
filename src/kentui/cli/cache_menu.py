"""kentui cache manager — two-level interactive TUI for cache management.

Level 1: Cache type picker (NLP Cache, Book Parse Cache, Series, BookNLP Cache).
Level 2: NLP book fuzzy picker (per-book cache management).

Used by the top-level system menu via ``cmd_cache_menu()``.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from rich.console import Console

from .. import kenkui_api

console = Console()


# ---------------------------------------------------------------------------
# TUI execution wrapper — monkeypatched in tests
# ---------------------------------------------------------------------------


def _tui_execute(prompt):
    """Execute an InquirerPy prompt.  Monkeypatch this in tests."""
    return prompt.execute()


# ---------------------------------------------------------------------------
# Filesystem helpers
# ---------------------------------------------------------------------------

_NLP_CACHE_DIR = kenkui_api.CACHE_DIR / "nlp_cache"
_BOOK_CACHE_FILE = kenkui_api.CACHE_DIR / "book_cache.json"
_SERIES_DIR = kenkui_api.CONFIG_DIR / "series"
_BOOKNLP_CACHE_DIR = kenkui_api.CACHE_DIR / "booknlp_cache"


def _fmt_bytes(n: int) -> str:
    """Human-readable byte size (KB / MB / B)."""
    if n >= 1_048_576:
        return f"{n / 1_048_576:.1f} MB"
    if n >= 1_024:
        return f"{n / 1_024:.1f} KB"
    return f"{n} B"


def _dir_size(d: Path) -> int:
    """Total byte size of all files directly or recursively under *d*."""
    if not d.exists():
        return 0
    return sum(f.stat().st_size for f in d.rglob("*") if f.is_file())


def _nlp_book_hashes() -> list[str]:
    """Return sorted list of distinct 32-char book hashes in nlp_cache/."""
    if not _NLP_CACHE_DIR.exists():
        return []
    seen: set[str] = set()
    for f in _NLP_CACHE_DIR.glob("*.json"):
        h = f.name[:32]
        if len(h) == 32:
            seen.add(h)
    return sorted(seen)


def _nlp_cache_summary() -> str:
    """Return label suffix like ``(2 books, 105.7 KB)``."""
    hashes = _nlp_book_hashes()
    size = _dir_size(_NLP_CACHE_DIR)
    n = len(hashes)
    book_word = "book" if n == 1 else "books"
    return f"({n} {book_word}, {_fmt_bytes(size)})"


def _book_cache_summary() -> str:
    """Return label suffix like ``(3 entries)``."""
    if not _BOOK_CACHE_FILE.exists():
        return "(0 entries)"
    try:
        raw = json.loads(_BOOK_CACHE_FILE.read_text(encoding="utf-8"))
        entries = raw.get("entries") if isinstance(raw, dict) else None
        n = len(entries) if isinstance(entries, dict) else 0
    except Exception:
        n = 0
    entry_word = "entry" if n == 1 else "entries"
    return f"({n} {entry_word})"


def _series_summary() -> str:
    """Return label suffix like ``(2 series)``."""
    if not _SERIES_DIR.exists():
        return "(0 series)"
    n = len(list(_SERIES_DIR.glob("*.toml")))
    return f"({n} series)"


def _booknlp_summary() -> str:
    """Return label suffix like ``(1.2 MB)``."""
    size = _dir_size(_BOOKNLP_CACHE_DIR)
    return f"({_fmt_bytes(size)})"


def _load_book_titles() -> dict[str, str]:
    """Return mapping of hash → title from book_cache.json (best-effort)."""
    if not _BOOK_CACHE_FILE.exists():
        return {}
    try:
        raw = json.loads(_BOOK_CACHE_FILE.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return {}
        entries = raw.get("entries") or {}
        if not isinstance(entries, dict):
            return {}
        titles: dict[str, str] = {}
        for book_hash, entry in entries.items():
            if not isinstance(entry, dict):
                continue
            meta = entry.get("metadata") or {}
            title = (meta.get("title") if isinstance(meta, dict) else None) or ""
            if title:
                titles[book_hash[:32]] = title
        return titles
    except Exception:
        return {}


# ---------------------------------------------------------------------------
# Level 2 — NLP book picker
# ---------------------------------------------------------------------------


def _level2_nlp_cache() -> None:
    """Interactive loop: pick a book to clear, or clear all NLP cache."""
    from InquirerPy import inquirer
    from InquirerPy.base.control import Choice, Separator

    while True:
        console.rule("[bold]NLP Cache[/bold]")

        hashes = _nlp_book_hashes()
        titles = _load_book_titles()

        book_choices: list[Choice] = []
        for h in hashes:
            title = titles.get(h, "[unknown]")
            files = list(_NLP_CACHE_DIR.glob(f"{h}*.json"))
            size = sum(f.stat().st_size for f in files)
            file_word = "file" if len(files) == 1 else "files"
            label = f"{title:<30} {h[:8]}  {len(files)} {file_word}  {_fmt_bytes(size)}"
            book_choices.append(Choice(value=("book", h), name=label))

        choices: list = list(book_choices)
        choices.append(Separator("────────────────────────────────────────────"))
        choices.append(Choice(value="clear_all_nlp", name="Clear all NLP cache"))
        choices.append(Choice(value="back", name="← Back"))

        selection = _tui_execute(
            inquirer.fuzzy(
                message="NLP Cache — select a book",
                choices=choices,
                instruction="(type to filter, Enter to select, Ctrl-C to cancel)",
            )
        )

        if selection == "back":
            return

        if selection == "clear_all_nlp":
            confirmed = _tui_execute(
                inquirer.confirm(
                    message="Remove entire NLP cache directory?",
                    default=False,
                )
            )
            if confirmed:
                if _NLP_CACHE_DIR.exists():
                    shutil.rmtree(_NLP_CACHE_DIR)
                console.print("[green]NLP cache cleared.[/green]")
                return
            else:
                console.print("[dim]Cancelled.[/dim]")
            continue

        if isinstance(selection, tuple) and selection[0] == "book":
            _, book_hash = selection
            title = titles.get(book_hash, "[unknown]")
            confirmed = _tui_execute(
                inquirer.confirm(
                    message=f"Remove all cache files for '{title}' ({book_hash[:8]}…)?",
                    default=False,
                )
            )
            if confirmed:
                removed = 0
                for f in list(_NLP_CACHE_DIR.glob(f"{book_hash}*.json")):
                    f.unlink()
                    removed += 1
                console.print(f"[green]Removed {removed} file(s) for '{title}'.[/green]")
            else:
                console.print("[dim]Cancelled.[/dim]")


# ---------------------------------------------------------------------------
# Level 1 — cache type picker
# ---------------------------------------------------------------------------


def cmd_cache_menu() -> None:
    """Entry point: run the Level 1 cache manager TUI.

    Returns when user selects Back.
    """
    from InquirerPy import inquirer
    from InquirerPy.base.control import Choice, Separator

    while True:
        console.rule("[bold]Cache Manager[/bold]")

        nlp_label = f"NLP Cache         {_nlp_cache_summary()}"
        book_label = f"Book Parse Cache  {_book_cache_summary()}"
        series_label = f"Series            {_series_summary()}"
        booknlp_label = f"BookNLP Cache     {_booknlp_summary()}"

        choices = [
            Choice(value="nlp", name=nlp_label),
            Choice(value="book_cache", name=book_label),
            Choice(value="series", name=series_label),
            Choice(value="booknlp", name=booknlp_label),
            Separator("────────────────────────────────────────────"),
            Choice(value="clear_all", name="Clear all caches"),
            Choice(value="back", name="← Back"),
        ]

        selection = _tui_execute(
            inquirer.select(
                message="Cache Manager",
                choices=choices,
                instruction="(↑↓ to move, Enter to confirm)",
            )
        )

        if selection == "back":
            return

        if selection == "nlp":
            _level2_nlp_cache()
            continue

        if selection == "book_cache":
            confirmed = _tui_execute(
                inquirer.confirm(
                    message="Remove book_cache.json?",
                    default=False,
                )
            )
            if confirmed:
                if _BOOK_CACHE_FILE.exists():
                    _BOOK_CACHE_FILE.unlink()
                console.print("[green]Book parse cache cleared.[/green]")
            else:
                console.print("[dim]Cancelled.[/dim]")
            continue

        if selection == "series":
            confirmed = _tui_execute(
                inquirer.confirm(
                    message="Remove all series manifests?",
                    default=False,
                )
            )
            if confirmed:
                if _SERIES_DIR.exists():
                    shutil.rmtree(_SERIES_DIR)
                console.print("[green]Series cache cleared.[/green]")
            else:
                console.print("[dim]Cancelled.[/dim]")
            continue

        if selection == "booknlp":
            confirmed = _tui_execute(
                inquirer.confirm(
                    message="Remove BookNLP cache directory?",
                    default=False,
                )
            )
            if confirmed:
                if _BOOKNLP_CACHE_DIR.exists():
                    shutil.rmtree(_BOOKNLP_CACHE_DIR)
                console.print("[green]BookNLP cache cleared.[/green]")
            else:
                console.print("[dim]Cancelled.[/dim]")
            continue

        if selection == "clear_all":
            confirmed = _tui_execute(
                inquirer.confirm(
                    message="Clear ALL caches (NLP, book parse, series, BookNLP)?",
                    default=False,
                )
            )
            if confirmed:
                for target in [_NLP_CACHE_DIR, _SERIES_DIR, _BOOKNLP_CACHE_DIR]:
                    if target.exists():
                        shutil.rmtree(target)
                if _BOOK_CACHE_FILE.exists():
                    _BOOK_CACHE_FILE.unlink()
                console.print("[green]All caches cleared.[/green]")
            else:
                console.print("[dim]Cancelled.[/dim]")
            continue
