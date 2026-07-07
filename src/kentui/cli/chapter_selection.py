"""Chapter selection: presets, per-chapter voices, and the chapters submenu."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from ..console import console
from .voice_selection import _prompt_voice
from .wizard_flow import _wizard_execute

if TYPE_CHECKING:
    from .state import WizardState


def _prompt_chapter_preset_and_selection(book_path: Path) -> dict[str, Any]:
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


def _setup_chapter_voice(state: WizardState) -> WizardState:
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


def _submenu_chapters(state: WizardState, app_config) -> WizardState:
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
