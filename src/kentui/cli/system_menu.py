"""kentui system manager — top-level two-item interactive menu.

Presents Cache and Voices sections with summary counts/sizes.
Used by ``dispatch_system`` in ``system.py`` when no flags are given.
"""

from __future__ import annotations

import json

from rich.console import Console

console = Console()


# ---------------------------------------------------------------------------
# TUI execution wrapper — monkeypatched in tests
# ---------------------------------------------------------------------------


def _tui_execute(prompt):
    """Execute an InquirerPy prompt.  Monkeypatch this in tests."""
    return prompt.execute()


# ---------------------------------------------------------------------------
# Summary helpers
# ---------------------------------------------------------------------------


def _cache_summary() -> str:
    """Return a one-line summary of all cache types for the top-level label.

    Format: ``(NLP: 2 books · Book: 0 · Series: 0 · BookNLP: 1.2 MB)``
    """
    from .cache_menu import (
        _nlp_book_hashes,
        _booknlp_summary,
        _BOOK_CACHE_FILE,
        _SERIES_DIR,
    )

    nlp_n = len(_nlp_book_hashes())

    book_n = 0
    if _BOOK_CACHE_FILE.exists():
        try:
            raw = json.loads(_BOOK_CACHE_FILE.read_text(encoding="utf-8"))
            entries = raw.get("entries") if isinstance(raw, dict) else None
            book_n = len(entries) if isinstance(entries, dict) else 0
        except Exception:
            pass

    series_n = 0
    if _SERIES_DIR.exists():
        series_n = len(list(_SERIES_DIR.glob("*.toml")))

    booknlp_str = _booknlp_summary().strip("()")

    return f"(NLP: {nlp_n} books · Book: {book_n} · Series: {series_n} · BookNLP: {booknlp_str})"


def _voices_summary() -> str:
    """Return a one-line summary of voice counts for the top-level label.

    Format: ``(142 voices · 3 excluded)``
    """
    try:
        from .. import kenkui_api as kenkui
        from .voice_metadata import voice_excluded

        voices = kenkui.list_voices()
        total = len(voices)
        excluded = sum(1 for v in voices if voice_excluded(v))
        return f"({total} voices · {excluded} excluded)"
    except Exception:
        return "(unavailable)"


# ---------------------------------------------------------------------------
# Top-level menu
# ---------------------------------------------------------------------------


def cmd_system_menu() -> None:
    """Entry point: run the top-level System Manager TUI.

    Returns when user selects Quit.
    """
    from InquirerPy import inquirer
    from InquirerPy.base.control import Choice, Separator

    from .cache_menu import cmd_cache_menu
    from .voices_menu import cmd_voices_menu

    console.rule("[bold]System Manager[/bold]")

    while True:
        cache_label = f"Cache    {_cache_summary()}"
        voices_label = f"Voices   {_voices_summary()}"

        choices = [
            Choice(value="cache", name=cache_label),
            Choice(value="voices", name=voices_label),
            Separator("────────────────────────────────────────────"),
            Choice(value="quit", name="Quit"),
        ]

        selection = _tui_execute(
            inquirer.select(
                message="System Manager",
                choices=choices,
                instruction="(↑↓ to move, Enter to confirm)",
            )
        )

        if selection == "quit":
            return

        if selection == "cache":
            cmd_cache_menu()
            continue

        if selection == "voices":
            cmd_voices_menu()
            continue
