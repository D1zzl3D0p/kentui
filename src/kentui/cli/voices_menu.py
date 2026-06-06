"""kentui voices section entry point — called from the top-level system menu.

Wraps the existing voice TUI functions from ``voices.py`` with a Back-aware
loop so the system menu can return cleanly when the user exits.

Used by the top-level system menu via ``cmd_voices_menu()``.
"""

from __future__ import annotations

from rich.console import Console

console = Console()


# ---------------------------------------------------------------------------
# TUI execution wrapper — monkeypatched in tests
# ---------------------------------------------------------------------------


def _tui_execute(prompt):
    """Execute an InquirerPy prompt.  Monkeypatch this in tests."""
    return prompt.execute()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def cmd_voices_menu() -> None:
    """Entry point: launch the voice manager TUI, return when done.

    Delegates to the interactive voice TUI functions in ``voices.py``.
    """
    from InquirerPy import inquirer
    from InquirerPy.base.control import Choice, Separator

    from .voices import (
        _tui_browse,
        _tui_pool,
        _tui_cast_lookup,
    )

    console.rule("[bold]Voice Manager[/bold]")

    while True:
        action = _tui_execute(
            inquirer.select(
                message="Voice Manager",
                choices=[
                    Choice(value="browse", name="Browse & audition voices"),
                    Choice(value="pool", name="Manage exclusion pool"),
                    Choice(value="cast", name="Look up book cast"),
                    Separator("────────────────────────────────────────────"),
                    Choice(value="back", name="← Back"),
                ],
                instruction="(↑↓ to move, Enter to confirm)",
            )
        )

        if action == "back":
            return

        if action == "browse":
            _tui_browse()
        elif action == "pool":
            _tui_pool()
        elif action == "cast":
            _tui_cast_lookup()
