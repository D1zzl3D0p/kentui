"""
kentui — Ebook to Audiobook Converter (local, in-process)
Entry point / sub-command dispatcher.

Public commands
---------------
  kentui book.epub                    Interactive wizard → run_job() in-process
  kentui book.epub -c config.toml     Headless: run_job() → Rich progress → exit 0/1
  kentui config [name]                Create/edit a named config
  kentui system                       Interactive system manager (cache + voices)
"""

from __future__ import annotations

import logging
import multiprocessing
import argparse
import sys
from pathlib import Path

import warnings

warnings.filterwarnings(
    "ignore",
    category=SyntaxWarning,
    message=r".*invalid escape sequence.*",
    module=r"pydub(\..*)?$",
)
warnings.filterwarnings(
    "ignore",
    category=SyntaxWarning,
    module=r"pydub(\..*)?$",
)

# MUST set multiprocessing start method BEFORE any multiprocessing usage.
if __name__ == "__main__":
    try:
        multiprocessing.set_start_method("spawn", force=True)
    except RuntimeError:
        pass

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 45365


# ---------------------------------------------------------------------------
# Argument parser
# ---------------------------------------------------------------------------


def _add_common_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--verbose", action="store_true", help="Enable DEBUG logging.")
    parser.add_argument(
        "--advanced-models",
        action="store_true",
        help=(
            "Show non-JSON OpenRouter models and advanced attribution tuning "
            "options in the interactive wizard."
        ),
    )
    parser.add_argument(
        "-c",
        "--config",
        default=None,
        metavar="PATH_OR_NAME",
        help="Config file path or bare name. With a book path, this runs headlessly.",
    )
    parser.add_argument("-o", "--output", default=None, metavar="DIR")


def _build_parser() -> argparse.ArgumentParser:
    from . import __version__

    parser = argparse.ArgumentParser(
        prog="kentui",
        description=(
            "kentui — Ebook to Audiobook Converter (local, in-process).\n\n"
            "Pass an ebook path directly to run the interactive wizard.\n\n"
            "Commands: config, system"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    _add_common_flags(parser)

    sub = parser.add_subparsers(dest="command")

    # ---- kentui config -----------------------------------------------------
    cfg_p = sub.add_parser("config", help="Create or edit a config file.")
    cfg_p.add_argument(
        "path",
        nargs="?",
        default=None,
        metavar="PATH_OR_NAME",
        help="Destination name (no .toml) or full path. Defaults to 'default'.",
    )
    cfg_p.add_argument(
        "--set",
        dest="set_values",
        action="append",
        default=None,
        metavar="KEY=VALUE",
        help="Set a config value non-interactively. May be repeated.",
    )
    cfg_p.add_argument(
        "--advanced-models",
        action="store_true",
        default=argparse.SUPPRESS,
        help=(
            "Show non-JSON OpenRouter models and advanced attribution tuning "
            "options in the config wizard."
        ),
    )

    # ---- kentui system -------------------------------------------------------
    system_p = sub.add_parser(
        "system",
        help="System manager — interactive TUI or non-interactive flags for cache/voice management.",
    )
    system_p.add_argument(
        "--clear-nlp",
        action="store_true",
        dest="clear_nlp",
        help="Clear the entire NLP cache directory (no prompt).",
    )
    system_p.add_argument(
        "--clear-all",
        action="store_true",
        dest="clear_all",
        help="Clear all caches (NLP, book parse, series, BookNLP) (no prompt).",
    )
    system_p.add_argument(
        "--rm-book",
        default=None,
        metavar="ID_OR_TITLE",
        dest="rm_book",
        help="Remove all NLP cache files for one book (by hash prefix or title substring).",
    )
    system_p.add_argument(
        "--rm-provider",
        default=None,
        metavar="NAME",
        dest="rm_provider",
        help="Remove all NLP cache files for a given provider.",
    )
    system_p.add_argument(
        "--list-books",
        action="store_true",
        dest="list_books",
        help="Print the NLP book cache table and exit.",
    )
    system_p.add_argument(
        "--list-voices",
        action="store_true",
        dest="list_voices",
        help="Print the voice table and exit.",
    )

    return parser


def _build_book_parser() -> argparse.ArgumentParser:
    from . import __version__

    parser = argparse.ArgumentParser(
        prog="kentui",
        description="Convert an ebook to an audiobook.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    _add_common_flags(parser)
    parser.add_argument("book", type=Path, help="Path to the ebook file.")
    parser.set_defaults(command="book", apostrophe_mode=None)
    return parser


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def _is_bare_book_invocation() -> bool:
    command_names = {
        "config",
        "system",
        "add",
        "cache",
        "discover",
        "parse",
        "attribute",
        "generate",
    }
    skip_next_value = False

    for arg in sys.argv[1:]:
        if skip_next_value:
            skip_next_value = False
            continue
        if arg.startswith("-"):
            if arg in {"-c", "--config", "-o", "--output"}:
                skip_next_value = True
            continue
        if arg in command_names:
            return False
        return True
    return False


def _ensure_voices() -> None:
    """Download compiled voices on first run if not present."""
    from rich.panel import Panel
    from kentui.console import console
    from . import kenkui_api

    try:
        if not kenkui_api.compiled_voices_available():
            console.print(Panel(
                "[bold]Voice files not found.[/bold]\n"
                "Downloading compiled voices from HuggingFace (~440 MB)…\n"
                "[dim]This only happens once. Use 'kentui system' for voice management.[/dim]",
                title="First Run Setup",
                border_style="cyan",
            ))
            result = kenkui_api.download_voice()
            if not result.success:
                raise RuntimeError(result.message)
            console.print("[green]✓ Voices downloaded successfully.[/green]")
    except Exception as exc:
        console.print(f"[yellow]Warning: Could not download voices: {exc}[/yellow]")
        console.print("[dim]8 built-in voices are still available. Run 'kentui system' later.[/dim]")


def main() -> None:
    if _is_bare_book_invocation():
        parser = _build_book_parser()
        args = parser.parse_args()
    else:
        parser = _build_parser()
        args = parser.parse_args()

    import os
    from rich.logging import RichHandler
    from kentui.console import console

    # Step 1: Activate kenkui rotating file logging ($XDG_STATE_HOME/kenkui/kenkui-tui.log)
    if not os.environ.get("KENKUI_LOG_FILE"):
        os.environ["KENKUI_LOG_FILE"] = "1"

    # Step 2: Initialize kenkui file logging first — it removes all existing handlers
    # and installs the RotatingFileHandler on the root logger at DEBUG level.
    try:
        from kentui.kenkui_api import setup_logging as _kenkui_setup_logging
        _kenkui_setup_logging("tui")
    except Exception:
        # If kenkui logging init fails, fall back to a null handler
        logging.getLogger().addHandler(logging.NullHandler())

    logging.captureWarnings(True)

    # Step 3: Add RichHandler on top of kenkui's file handler.
    # Root is already at DEBUG (set by kenkui). RichHandler filters to WARNING
    # (or DEBUG in --verbose mode) so only important messages reach the terminal.
    level = logging.DEBUG if getattr(args, "verbose", False) else logging.ERROR
    rich_handler = RichHandler(
        console=console,
        show_path=False,
        rich_tracebacks=True,
        tracebacks_show_locals=False,
        log_time_format="[%H:%M:%S]",
    )
    rich_handler.setLevel(level)
    logging.getLogger().addHandler(rich_handler)

    command = getattr(args, "command", None)

    if command == "book":
        _ensure_voices()
        from .cli.add import cmd_add

        sys.exit(cmd_add(args))

    if command is None:
        parser.print_help()
        sys.exit(0)

    if command == "config":
        from .cli.config import cmd_config

        sys.exit(cmd_config(args))

    if command == "system":
        from .cli.system import dispatch_system

        dispatch_system(args)
        sys.exit(0)


if __name__ == "__main__":
    main()
