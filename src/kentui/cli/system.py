"""kentui system command — interactive system manager with non-interactive flag shortcuts.

Running ``kentui system`` bare launches the interactive menu.
Flags provide non-interactive shortcuts for scripting.

Flag operations (one flag per invocation, non-interactive):
  --clear-nlp          Clear entire nlp_cache directory
  --clear-all          Clear all caches (NLP, book parse, series, BookNLP)
  --rm-book <id>       Remove all NLP cache files for one book (by hash prefix or title)
  --rm-provider <name> Remove all NLP files matching a provider suffix
  --list-books         Print book cache table and exit
  --list-voices        Print voice table and exit
"""

from __future__ import annotations

import json
import shutil

from rich.console import Console
from rich.table import Table

from .. import kenkui_api

console = Console()

_NLP_CACHE_DIR = kenkui_api.CACHE_DIR / "nlp_cache"
_BOOK_CACHE_FILE = kenkui_api.CACHE_DIR / "book_cache.json"
_SERIES_DIR = kenkui_api.CONFIG_DIR / "series"       # user-configured, not regeneratable
_BOOKNLP_CACHE_DIR = kenkui_api.CACHE_DIR / "booknlp_cache"


# ---------------------------------------------------------------------------
# Non-interactive flag handlers
# ---------------------------------------------------------------------------


def _op_clear_nlp() -> None:
    """Clear the entire nlp_cache directory."""
    if _NLP_CACHE_DIR.exists():
        shutil.rmtree(_NLP_CACHE_DIR)
        console.print("[green]NLP cache cleared.[/green]")
    else:
        console.print("[dim]NLP cache directory does not exist — nothing to clear.[/dim]")


def _op_clear_all() -> None:
    """Clear all caches (NLP, book parse, series, BookNLP)."""
    cleared: list[str] = []
    for target in [_NLP_CACHE_DIR, _SERIES_DIR, _BOOKNLP_CACHE_DIR]:
        if target.exists():
            shutil.rmtree(target)
            cleared.append(target.name)
    if _BOOK_CACHE_FILE.exists():
        _BOOK_CACHE_FILE.unlink()
        cleared.append(_BOOK_CACHE_FILE.name)
    if cleared:
        console.print(f"[green]Cleared: {', '.join(cleared)}[/green]")
    else:
        console.print("[dim]No caches found — nothing to clear.[/dim]")


def _load_book_titles() -> dict[str, str]:
    """Return hash → title mapping from book_cache.json (best-effort)."""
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


def _op_rm_book(identifier: str) -> None:
    """Remove all NLP cache files for one book identified by hash prefix or title."""
    if not _NLP_CACHE_DIR.exists():
        console.print("[dim]NLP cache directory does not exist — nothing to remove.[/dim]")
        return

    identifier = identifier.strip()
    if not identifier:
        console.print("[red]--rm-book requires a non-empty identifier.[/red]")
        return
    hashes = _nlp_book_hashes()
    titles = _load_book_titles()

    matched_hash: str | None = None

    for h in hashes:
        if h.startswith(identifier) or h == identifier:
            matched_hash = h
            break

    if matched_hash is None:
        ident_lower = identifier.lower()
        for h, title in titles.items():
            if ident_lower in title.lower():
                matched_hash = h
                break

    if matched_hash is None:
        console.print(f"[red]No NLP cache entry found matching '{identifier}'.[/red]")
        return

    title = titles.get(matched_hash, "[unknown]")
    files = list(_NLP_CACHE_DIR.glob(f"{matched_hash}*.json"))
    if not files:
        console.print(f"[dim]No files found for '{title}' ({matched_hash[:8]}…).[/dim]")
        return

    for f in files:
        f.unlink()
    console.print(
        f"[green]Removed {len(files)} file(s) for '{title}' ({matched_hash[:8]}…).[/green]"
    )


def _op_rm_provider(provider_name: str) -> None:
    """Remove all NLP cache files whose names contain the provider suffix."""
    if not _NLP_CACHE_DIR.exists():
        console.print("[dim]NLP cache directory does not exist — nothing to remove.[/dim]")
        return

    provider_name = provider_name.strip()
    pattern = f"*-{provider_name}.json"
    files = list(_NLP_CACHE_DIR.glob(pattern))
    if not files:
        console.print(f"[dim]No NLP cache files found for provider '{provider_name}'.[/dim]")
        return

    for f in files:
        f.unlink()
    console.print(f"[green]Removed {len(files)} file(s) for provider '{provider_name}'.[/green]")


def _op_list_books() -> None:
    """Print a table of cached books and exit."""
    hashes = _nlp_book_hashes()
    titles = _load_book_titles()

    if not hashes:
        console.print("[dim]No books in NLP cache.[/dim]")
        return

    table = Table(title="NLP Cache — Books", show_header=True, header_style="bold cyan")
    table.add_column("Title", min_width=30)
    table.add_column("Hash (short)", min_width=10)
    table.add_column("Files", justify="right", min_width=6)
    table.add_column("Size", justify="right", min_width=10)

    for h in hashes:
        title = titles.get(h, "[unknown]")
        files = list(_NLP_CACHE_DIR.glob(f"{h}*.json"))
        size = sum(f.stat().st_size for f in files)
        if size >= 1_048_576:
            size_str = f"{size / 1_048_576:.1f} MB"
        elif size >= 1_024:
            size_str = f"{size / 1_024:.1f} KB"
        else:
            size_str = f"{size} B"
        table.add_row(title, h[:8], str(len(files)), size_str)

    console.print(table)


def _op_list_voices() -> None:
    """Print a voice table and exit."""
    from .voices import cmd_voices_list
    from argparse import Namespace

    cmd_voices_list(Namespace())


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def dispatch_system(args) -> None:
    """Dispatch the ``kentui system`` command.

    Checks for non-interactive flags first; if none are set, launches the
    interactive system menu.
    """
    if getattr(args, "clear_nlp", False):
        _op_clear_nlp()
        return

    if getattr(args, "clear_all", False):
        _op_clear_all()
        return

    rm_book = getattr(args, "rm_book", None)
    if rm_book is not None:
        _op_rm_book(rm_book)
        return

    rm_provider = getattr(args, "rm_provider", None)
    if rm_provider is not None:
        _op_rm_provider(rm_provider)
        return

    if getattr(args, "list_books", False):
        _op_list_books()
        return

    if getattr(args, "list_voices", False):
        _op_list_voices()
        return

    from .system_menu import cmd_system_menu

    cmd_system_menu()
