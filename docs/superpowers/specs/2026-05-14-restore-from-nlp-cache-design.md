---
title: Restore from NLP Cache
date: 2026-05-14
status: approved
---

## Problem

When a user runs a multi-voice job for a book they have already processed, kentui re-runs the full NLP pipeline (character discovery + quote attribution) with no way to skip either step from the wizard entry point. Cached roster and attribution results exist on disk but are only surfaced mid-flight, via separate prompts inside `_run_fast_scan` and `_run_full_analysis`, rather than upfront as a unified choice.

Additionally, `cache_menu.py` uses `CONFIG_DIR` (`~/.config/kenkui/`) for all cache directory constants, but the NLP cache, book parse cache, and BookNLP cache all live in `CACHE_DIR` (`~/.cache/kenkui/`). This causes the interactive cache TUI to show "(0 books, 0 B)" everywhere even when populated caches exist.

---

## Goals

- Present a single upfront picker at the start of multi-voice processing that surfaces all available roster and attribution caches for the current book.
- Allow the user to restore from a **roster cache** (skip character discovery; attribution still runs) or a **full attribution cache** (skip both discovery and attribution).
- Show timestamp, method, provider, and model for roster entries; provider and timestamp for attribution entries.
- Fix the `cache_menu.py` directory bug so the cache TUI correctly reads from `CACHE_DIR`.

---

## Architecture

All feature code lives in `src/kentui/cli/add.py`. No changes to kenkui are required.

The integration point is `_prepare_multi_voice`. A new upfront cache check runs before any NLP steps:

```
_prepare_multi_voice
  └─ _prompt_restore_from_cache(book_path)
       └─ _find_all_caches(book_path)
            ├─ list_cached_rosters(book_path)        # kenkui.nlp — returns RosterCacheMeta list
            └─ scan nlp_cache dir for {hash}*.json   # excludes *-roster* and *-chunk-* files
```

Return values and resulting behavior:

| Return value | Characters step | Attribution step |
|---|---|---|
| `("roster", FastScanResult, None)` | Skip `_run_fast_scan`; use cached characters | Still calls `_run_full_analysis` as before |
| `("attribution", NLPResult, Path)` | Skip; use `NLPResult.characters` | Skip; `annotated_chapters_path` set directly |
| `None` | `_run_fast_scan` as before | `_run_full_analysis` as before |

---

## Components

### `_find_all_caches(book_path: Path) -> list`

Returns a combined list of typed cache entries, sorted newest-first within each group.

**Roster entries** — from `kenkui.nlp.list_cached_rosters(book_path)`. Each `RosterCacheMeta` provides `method`, `provider`, `model`, `created_at`. Wrapped as `("roster", meta)`.

**Attribution entries** — discovered by scanning the nlp_cache dir for files matching `{hash}*.json`, excluding names containing `-roster` or `-chunk-`. Provider is inferred from the filename stem (`{hash}.json` → "ollama", `{hash}-{provider}.json` → that provider). Timestamp comes from `file.stat().st_mtime`. Wrapped as `("attribution", path, provider, mtime_str)`.

The nlp_cache dir path is obtained from `kenkui.nlp.attribution_cache_path(book_path).parent`, which resolves correctly via kenkui's `_get_config_dir()`.

### `_prompt_restore_from_cache(book_path: Path) -> tuple | None`

If `_find_all_caches` returns nothing, returns `None` immediately — no prompt is shown, first-time users see no change.

Otherwise builds an InquirerPy `select` with two labeled groups separated by a `Separator`:

```
Restore from NLP cache — or run fresh?
  [Roster]    llm · ollama · gpt-oss:latest  [2026-05-12 14:23]
  [Roster]    booknlp                         [2026-05-10 09:15]
  ─────────────────────────────────────────────────────────────
  [Complete]  ollama  [2026-05-12 15:30]
  [Complete]  anthropic  [2026-05-10 10:00]
  ─────────────────────────────────────────────────────────────
  Run fresh character discovery
```

On selection:
- Roster entry: calls `meta.load()`, returns `("roster", FastScanResult, None)`
- Attribution entry: calls `get_cached_result(book_path, provider)`, returns `("attribution", NLPResult, cache_path)`
- "Run fresh": returns `None`

Load errors (corrupt file, missing data) print a yellow warning and return `None`.

### `_prepare_multi_voice` changes

At the top of the function, before `_run_fast_scan`:

```python
restored = _prompt_restore_from_cache(book_path)

if restored is not None:
    kind, result, cache_path = restored
    # Voice assignment uses result.characters for both roster and attribution
    speaker_voices = _prompt_multivoice_character_voices(result, narrator_voice, ...)
    job_kwargs = {**job_kwargs, "speaker_voices": speaker_voices}

    if kind == "attribution" and cache_path:
        job_kwargs = {**job_kwargs, "annotated_chapters_path": str(cache_path)}
        return job_kwargs
    # kind == "roster": fall through to _run_full_analysis below

if restored is None or kind == "roster":
    # Original attribution step (handles its own cache prompt as before)
    _, cache_path = _run_full_analysis(...)
    ...
```

`_prompt_multivoice_character_voices` accesses only `scan_result.characters` (a `list[CharacterInfo]`), which both `FastScanResult` and `NLPResult` provide. No interface changes needed.

---

## Error handling

| Condition | Behavior |
|---|---|
| Cache file unreadable or corrupt | Yellow warning, fall through to "run fresh" |
| Roster `meta.load()` raises | Yellow warning, fall through to `_run_fast_scan` |
| `get_cached_result` returns None | Yellow warning, fall through to `_run_full_analysis` |
| No caches at all | Picker not shown; existing behavior unchanged |

---

## Bug fix: `cache_menu.py` directory constants

In `src/kentui/cli/cache_menu.py`, change the import and three constants:

```python
# Before
from kenkui.config import CONFIG_DIR

_NLP_CACHE_DIR   = CONFIG_DIR / "nlp_cache"
_BOOK_CACHE_FILE = CONFIG_DIR / "book_cache.json"
_BOOKNLP_CACHE_DIR = CONFIG_DIR / "booknlp_cache"
_SERIES_DIR      = CONFIG_DIR / "series"   # unchanged — series live in config

# After
from kenkui.config import CACHE_DIR, CONFIG_DIR

_NLP_CACHE_DIR   = CACHE_DIR / "nlp_cache"
_BOOK_CACHE_FILE = CACHE_DIR / "book_cache.json"
_BOOKNLP_CACHE_DIR = CACHE_DIR / "booknlp_cache"
_SERIES_DIR      = CONFIG_DIR / "series"   # unchanged
```

---

## Tests

**`cache_menu.py` fix** — update fixture paths in `tests/test_cache_menu.py` from `config_dir / "nlp_cache"` to `cache_dir / "nlp_cache"` (and same for `book_cache.json`, `booknlp_cache`).

**`_find_all_caches`** — unit tests with a temp nlp_cache dir:
- Empty dir → empty list
- Roster files only → roster entries, no attribution entries
- Attribution files only → attribution entries, no roster entries
- Mixed → both groups returned, sorted newest-first within each group
- Chunk and roster files are excluded from attribution scan

**`_prompt_restore_from_cache`** — using monkeypatched `_wizard_execute`:
- No caches → returns `None` without showing prompt
- User selects roster → returns `("roster", FastScanResult, None)`
- User selects attribution → returns `("attribution", NLPResult, Path)`
- User selects "run fresh" → returns `None`
- Load error → yellow warning printed, returns `None`

**`_prepare_multi_voice` integration** — monkeypatch `_prompt_restore_from_cache` to return each case; assert that `_run_fast_scan` / `_run_full_analysis` are called or skipped appropriately and that `job_kwargs` is populated correctly.
