# TUI Navigation Refactor — Design Spec

**Date:** 2026-06-10
**Status:** Approved for implementation

---

## Problem

Two bugs make the `kentui system` menus unescapable:

1. **Audition exits to browse instead of staying in the per-voice sub-menu.**
   In `_tui_voice_actions`, selecting "Audition" calls `_do_tui_audition` then immediately
   `return`s, dropping the user back at the fuzzy browse list. Toggle and Back both loop
   correctly; audition is the outlier.

2. **Ctrl-C crashes the process instead of going back one level.**
   Every `while True` menu loop lacks `KeyboardInterrupt`/`EOFError` handling. InquirerPy
   raises `KeyboardInterrupt` on Ctrl-C; nothing catches it so the process dies.

Additionally, each menu module contains a duplicated `_tui_execute` monkeypatch-stub, which
is the only mechanism tests have for driving menu flows. This invites hidden state and makes
test failures hard to diagnose.

---

## Approach: DI-based executor + `tui/` package

- A new `src/kentui/tui/` package holds all interactive-menu code and shared TUI utilities.
- A `BACK` sentinel and an `execute()` wrapper live in `tui/shared.py`.
- Every TUI entry function accepts an `_execute` keyword argument (defaults to
  `shared.execute`). Sub-functions receive it via threading. Tests pass a scripted callable
  directly — no `monkeypatch.setattr` on module attributes required.
- The three menu files and the TUI internals of `voices.py` move from `cli/` to `tui/`.

---

## Package structure (after)

```
src/kentui/
├── cli/
│   ├── __init__.py
│   ├── add.py                  # unchanged
│   ├── add_profile.py          # unchanged
│   ├── audio_player.py         # unchanged
│   ├── cache.py                # unchanged
│   ├── config.py               # unchanged
│   ├── job_config.py           # unchanged
│   ├── model_discovery.py      # unchanged
│   ├── progress.py             # unchanged
│   ├── state.py                # unchanged
│   ├── steps.py                # unchanged
│   ├── system.py               # import path update only
│   ├── voice_metadata.py       # unchanged
│   └── voices.py               # non-interactive commands only after split
└── tui/
    ├── __init__.py
    ├── shared.py               # BACK, execute(), MENU_SEPARATOR
    ├── voices.py               # TUI internals (moved from cli/voices.py)
    ├── voices_menu.py          # moved from cli/
    ├── system_menu.py          # moved from cli/
    └── cache_menu.py           # moved from cli/
```

---

## `tui/shared.py`

```python
class _BackSentinel:
    """Falsy: confirm dialogs treat a cancelled prompt as 'No'."""
    def __bool__(self): return False
    def __repr__(self): return "BACK"
    def __eq__(self, other): return other is self
    def __hash__(self): return hash(id(self))

BACK = _BackSentinel()
MENU_SEPARATOR = "────────────────────────────────────────────"

def execute(prompt):
    """Execute an InquirerPy prompt; return BACK on Ctrl-C or EOF."""
    try:
        return prompt.execute()
    except (KeyboardInterrupt, EOFError):
        return BACK
```

`BACK` is falsy so `if confirmed:` guards on confirm dialogs silently treat a cancelled
prompt as "No" — no destructive action fires.

---

## Menu style guide

All TUI entry functions follow this pattern:

```python
from .shared import execute as _default_execute, BACK, MENU_SEPARATOR

def cmd_some_menu(*, _execute=_default_execute) -> None:
    while True:
        action = _execute(
            inquirer.select(
                message="...",
                choices=[
                    Choice(value="thing", name="Do a thing"),
                    Separator(MENU_SEPARATOR),
                    Choice(value=BACK, name="← Back"),
                ],
                instruction="(↑↓ to move, Enter to confirm)",
            )
        )
        if action is BACK:
            return
        if action == "thing":
            _do_thing(_execute=_execute)
```

Rules:
- Back/Quit choices always use `value=BACK`.
- Loop check is always `if action is BACK: return` (or `break` at a top-level quit).
- Sub-menus receive `_execute` explicitly: `_do_thing(_execute=_execute)`.
- Confirm dialogs: `if confirmed:` — `BACK` is falsy so cancel = no action.
- Single-shot prompts (text, checkbox): `result = _execute(...); if result is BACK: return`.
- No local `_tui_execute` stub anywhere; no module-level monkeypatching.

---

## `cli/voices.py` split

**Stays in `cli/voices.py`** (non-interactive commands and shared helpers):
- `_play_audio`, `_play_audio_with_*`, `_system_audio_command`, `_playback_failure_message`
- `_ensure_compiled_voice_catalog`
- `_voice_table`
- `DEFAULT_AUDITION_TEXT`
- `cmd_voices_list`, `cmd_voices_fetch`, `cmd_voices_download`
- `cmd_voices_exclude`, `cmd_voices_include`
- `cmd_voices_cast`
- `cmd_voices_audition`
- `_voices_interactive`

**Moves to `tui/voices.py`** (TUI internals):
- `_do_tui_audition`
- `_tui_voice_actions`
- `_tui_browse`
- `_tui_pool`
- `_tui_cast_lookup`
- `cmd_voices_tui`

`tui/voices.py` imports from `cli/voices.py`:
`_ensure_compiled_voice_catalog`, `_play_audio`, `DEFAULT_AUDITION_TEXT`, `cmd_voices_cast`.

---

## Audition fix

In `tui/voices.py`, the audition branch drops the premature `return` so the
per-voice sub-menu loop continues after playback:

```python
# Before (drops user to browse list):
if action == "audition":
    _do_tui_audition(voice_name, _execute=_execute)
    return                   # ← removed

# After (stays in per-voice sub-menu):
if action == "audition":
    _do_tui_audition(voice_name)
    # loop continues — user can then toggle, audition again, or choose ← Back
```

---

## Import chain

```
__main__.py
  └── cli/system.py                  (dispatch_system)
        └── tui/system_menu.py       (cmd_system_menu)
              ├── tui/cache_menu.py  (cmd_cache_menu)
              └── tui/voices_menu.py (cmd_voices_menu)
                    └── tui/voices.py (_tui_browse, _tui_pool, _tui_cast_lookup)
                          └── cli/voices.py (_ensure_compiled_voice_catalog, etc.)
```

`cli/system.py` import change:
```python
# before
from .system_menu import cmd_system_menu
# after
from ..tui.system_menu import cmd_system_menu
```

---

## Testing approach

No `monkeypatch.setattr(module, "_tui_execute", ...)` anywhere.

Tests drive menus by passing a scripted callable:

```python
from kentui.tui.shared import BACK

def test_browse_returns_on_back(monkeypatch):
    from kentui.tui import voices as tui_voices

    responses = iter([BACK])
    monkeypatch.setattr("kentui.kenkui_api.list_voices", lambda: [])

    tui_voices._tui_browse(_execute=lambda _: next(responses))
    # completes without error
```

For tests that need to inspect what choices were passed to a prompt, the executor
captures the prompt object before returning:

```python
captured = []
def scripted(prompt):
    captured.append(prompt)
    return BACK

tui_voices._tui_browse(_execute=scripted)
# inspect captured[0].kwargs["choices"] etc.
```

InquirerPy is only mocked (via `_fake_inquirer`) in tests that need to inspect the
kwargs on the prompt object itself; tests that only care about navigation flow do not
need it.

**New tests to add:**
- `_tui_execute` (i.e., `shared.execute`) returns `BACK` on `KeyboardInterrupt`
- Each menu loop returns cleanly when `BACK` is the first result
- After "Audition" in `_tui_voice_actions`, the loop re-prompts (does not return to browse)

**Existing tests to update:**
- Replace `monkeypatch.setattr(module, "_tui_execute", ...)` with `_execute=...` kwarg
- Update import paths: `kentui.cli.{system_menu,voices_menu,cache_menu}` → `kentui.tui.*`
- `_fake_inquirer` can be removed from tests that no longer need to inspect prompt kwargs

---

## Out of scope

- `add.py` / `add_profile.py` TUI code — separate concern, separate pass
- `cli/voices.py` non-interactive commands — no changes beyond removing the TUI block
