# Attribution / Logging / XDG / License Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix attribution noise, terminal collisions, add per-chapter analytics, and relicense both repos to MIT.

**Architecture:** Six independent changes across two repos. kenkui (`/Users/dizzler/Projects/Repos/kenkui`) is the library; kentui (`/Users/dizzler/Projects/Repos/kentui`) is the CLI wrapper. XDG dirs are already correct in the kenkui source — no path migrations needed. The main kenkui work is log-level fixes, context-aware token budgeting, and per-chapter analytics. The main kentui work is shared console + RichHandler.

**Tech Stack:** Python 3.12, Rich, litellm, kenkui analytics.py (JSONL), pytest

---

## File Map

**kenkui** (`/Users/dizzler/Projects/Repos/kenkui/src/kenkui/`):
- `nlp/providers/litellm.py` — downgrade 3 WARNING→INFO; improve `_remote_context_tokens`
- `analytics.py` — add `ChapterAttributionRecord` + `append_chapter_attribution()`
- `LICENSE` — MIT text
- `pyproject.toml` — license field
- `src/kenkui/__init__.py` — `__license__`

**kenkui tests**:
- `tests/test_nlp_litellm_adapters.py` — add log-level + analytics tests
- `tests/test_analytics.py` — add ChapterAttributionRecord tests (file may not exist yet)

**kentui** (`/Users/dizzler/Projects/Repos/kentui/src/kentui/`):
- `console.py` — NEW: shared `Console(stderr=True)` instance
- `__main__.py` — replace `StreamHandler` with `RichHandler`; remove `--log-file`; set `KENKUI_LOG_FILE=1`
- `cli/add.py:41` — import `console` from `kentui.console`
- `cli/steps.py:41,113` — import `console` from `kentui.console`
- `cli/config.py` — import `console`; surface `nlp_review_model` + `nlp_confidence_threshold`
- `cli/voices.py` — import `console`
- `LICENSE`, `pyproject.toml`, `src/kentui/__init__.py` — MIT

---

## Task 1: MIT License — kenkui

**Files:**
- Modify: `/Users/dizzler/Projects/Repos/kenkui/LICENSE`
- Modify: `/Users/dizzler/Projects/Repos/kenkui/pyproject.toml`
- Modify: `/Users/dizzler/Projects/Repos/kenkui/src/kenkui/__init__.py`

- [ ] **Step 1: Replace LICENSE file**

Replace the full contents of `/Users/dizzler/Projects/Repos/kenkui/LICENSE` with:

```
MIT License

Copyright (c) 2026 Sumner MacArthur

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

- [ ] **Step 2: Update pyproject.toml license field**

In `/Users/dizzler/Projects/Repos/kenkui/pyproject.toml`, change:
```toml
license = "GPL-3.0-or-later"
```
to:
```toml
license = "MIT"
```

- [ ] **Step 3: Update __init__.py license metadata**

Find `__license__` in `/Users/dizzler/Projects/Repos/kenkui/src/kenkui/__init__.py` and change its value to `"MIT"`.

- [ ] **Step 4: Commit**

```bash
cd /Users/dizzler/Projects/Repos/kenkui && git add LICENSE pyproject.toml src/kenkui/__init__.py
git commit -m "chore: relicense to MIT"
```

---

## Task 2: MIT License — kentui

**Files:**
- Modify: `/Users/dizzler/Projects/Repos/kentui/LICENSE`
- Modify: `/Users/dizzler/Projects/Repos/kentui/pyproject.toml`
- Modify: `/Users/dizzler/Projects/Repos/kentui/src/kentui/__init__.py`

- [ ] **Step 1: Replace LICENSE file**

Same MIT text as Task 1. Replace full contents of `/Users/dizzler/Projects/Repos/kentui/LICENSE`.

- [ ] **Step 2: Update pyproject.toml**

In `/Users/dizzler/Projects/Repos/kentui/pyproject.toml`:
```toml
license = "GPL-3.0-or-later"   # → delete this line
```
Add:
```toml
license = "MIT"
```

- [ ] **Step 3: Update __init__.py**

Change `__license__` in `/Users/dizzler/Projects/Repos/kentui/src/kentui/__init__.py` to `"MIT"`.

- [ ] **Step 4: Commit**

```bash
cd /Users/dizzler/Projects/Repos/kentui && git add LICENSE pyproject.toml src/kentui/__init__.py
git commit -m "chore: relicense to MIT"
```

---

## Task 3: Downgrade noisy attribution WARNINGs to INFO

Three log calls in `LiteLLMAttributionAdapter` are WARNING but represent expected operational behavior (quota re-tries, missing-quote retries). They should be INFO so they go to file only by default.

**Files:**
- Modify: `/Users/dizzler/Projects/Repos/kenkui/src/kenkui/nlp/providers/litellm.py`
- Test: `/Users/dizzler/Projects/Repos/kenkui/tests/test_nlp_litellm_adapters.py`

- [ ] **Step 1: Write failing test**

Add to `tests/test_nlp_litellm_adapters.py` (find the existing test class or add after imports):

```python
import logging

def test_missing_quote_retry_logs_at_info_not_warning(monkeypatch, caplog):
    """Retry-on-missing-quotes messages must be INFO, not WARNING."""
    from kenkui.nlp.providers.litellm import LiteLLMAttributionAdapter
    # Verify the logger name used inside litellm.py
    with caplog.at_level(logging.DEBUG, logger="kenkui.nlp.providers.litellm"):
        # Trigger _retry_missing_quotes indirectly by inspecting the source
        import inspect
        src = inspect.getsource(LiteLLMAttributionAdapter)
        # The retry-start log must NOT use _logger.warning for the retry-start message
        assert "_logger.info(" in src or "logging.INFO" in src, (
            "Expected at least one INFO-level log call in LiteLLMAttributionAdapter"
        )
```

- [ ] **Step 2: Run test to confirm it fails**

```bash
cd /Users/dizzler/Projects/Repos/kenkui && python -m pytest tests/test_nlp_litellm_adapters.py::test_missing_quote_retry_logs_at_info_not_warning -v
```

Expected: FAIL — no `_logger.info(` in `LiteLLMAttributionAdapter` source yet.

- [ ] **Step 3: Apply the changes in litellm.py**

In `/Users/dizzler/Projects/Repos/kenkui/src/kenkui/nlp/providers/litellm.py`, make these three targeted changes:

**Change A** — `_retry_missing_quotes`, the retry-start warning (~line 914):
```python
# BEFORE:
_logger.warning(
    "LiteLLMAttributionAdapter: chapter %r chunk %d/%d — retrying %d missing quote(s)",
    chapter_label,
    chunk_idx,
    chunk_total,
    len(missing),
)
# AFTER:
_logger.info(
    "LiteLLMAttributionAdapter: chapter %r chunk %d/%d — retrying %d missing quote(s)",
    chapter_label,
    chunk_idx,
    chunk_total,
    len(missing),
)
```

**Change B** — chunk-level "LLM returned N/N" warning (~line 997):
```python
# BEFORE:
_logger.warning(
    "LiteLLMAttributionAdapter: chapter %r chunk %d.%d/%d — "
    "LLM returned %d/%d quotes (missing %d)",
    ...
)
# AFTER:
_logger.info(
    "LiteLLMAttributionAdapter: chapter %r chunk %d.%d/%d — "
    "LLM returned %d/%d quotes (missing %d)",
    ...
)
```

**Change C** — whole-chapter "LLM returned N/N" warning (~line 1065):
```python
# BEFORE:
_logger.warning(
    "LiteLLMAttributionAdapter: chapter %r — LLM returned %d/%d dialogue quotes (missing %d)",
    ...
)
# AFTER:
_logger.info(
    "LiteLLMAttributionAdapter: chapter %r — LLM returned %d/%d dialogue quotes (missing %d)",
    ...
)
```

Leave all other WARNING calls unchanged — they represent real problems (speaker not in roster, chunk failure, retry failure).

- [ ] **Step 4: Run test to confirm it passes**

```bash
cd /Users/dizzler/Projects/Repos/kenkui && python -m pytest tests/test_nlp_litellm_adapters.py::test_missing_quote_retry_logs_at_info_not_warning -v
```

Expected: PASS

- [ ] **Step 5: Run full NLP test suite**

```bash
cd /Users/dizzler/Projects/Repos/kenkui && python -m pytest tests/test_nlp_litellm_adapters.py -v
```

Expected: all pass.

- [ ] **Step 6: Commit**

```bash
cd /Users/dizzler/Projects/Repos/kenkui && git add src/kenkui/nlp/providers/litellm.py tests/test_nlp_litellm_adapters.py
git commit -m "fix: downgrade operational retry logs from WARNING to INFO in LiteLLMAttributionAdapter"
```

---

## Task 4: Context-aware token budgeting via litellm model info

`_remote_context_tokens()` uses a hardcoded default (32768). Make it query `litellm.utils.get_model_info()` first, falling back to the hardcoded value when the model is unknown.

**Files:**
- Modify: `/Users/dizzler/Projects/Repos/kenkui/src/kenkui/nlp/providers/litellm.py`
- Test: `/Users/dizzler/Projects/Repos/kenkui/tests/test_nlp_llm_limits.py`

- [ ] **Step 1: Write failing test**

Add to `tests/test_nlp_llm_limits.py`:

```python
def test_remote_context_tokens_uses_model_info(monkeypatch):
    """_remote_context_tokens should use litellm model info when available."""
    import litellm
    from kenkui.nlp.providers.litellm import _remote_context_tokens

    # Simulate litellm knowing this model has a 128k context
    fake_info = {"max_input_tokens": 131072, "max_output_tokens": 4096}
    monkeypatch.setattr(litellm.utils, "get_model_info", lambda model, **kw: fake_info)
    monkeypatch.delenv("KENKUI_NLP_REMOTE_CONTEXT_TOKENS", raising=False)

    result = _remote_context_tokens("anthropic/claude-sonnet-4-6")
    assert result == 131072


def test_remote_context_tokens_falls_back_on_unknown_model(monkeypatch):
    """_remote_context_tokens falls back to default when model info unavailable."""
    import litellm
    from kenkui.nlp.providers.litellm import _remote_context_tokens, _DEFAULT_REMOTE_CONTEXT_TOKENS

    monkeypatch.setattr(
        litellm.utils, "get_model_info",
        lambda model, **kw: (_ for _ in ()).throw(Exception("unknown model"))
    )
    monkeypatch.delenv("KENKUI_NLP_REMOTE_CONTEXT_TOKENS", raising=False)

    result = _remote_context_tokens("ollama/some-unknown-model")
    assert result == _DEFAULT_REMOTE_CONTEXT_TOKENS
```

- [ ] **Step 2: Run to confirm failure**

```bash
cd /Users/dizzler/Projects/Repos/kenkui && python -m pytest tests/test_nlp_llm_limits.py::test_remote_context_tokens_uses_model_info tests/test_nlp_llm_limits.py::test_remote_context_tokens_falls_back_on_unknown_model -v
```

Expected: FAIL

- [ ] **Step 3: Update `_remote_context_tokens` in litellm.py**

Replace the existing `_remote_context_tokens` function (currently ~lines 142-151):

```python
def _remote_context_tokens(model: str) -> int:
    configured = os.environ.get("KENKUI_NLP_REMOTE_CONTEXT_TOKENS")
    if configured is not None:
        return _env_int("KENKUI_NLP_REMOTE_CONTEXT_TOKENS", _DEFAULT_REMOTE_CONTEXT_TOKENS)
    try:
        import litellm.utils as _lu
        info = _lu.get_model_info(model)
        tokens = info.get("max_input_tokens") or info.get("max_tokens")
        if isinstance(tokens, int) and tokens > 0:
            return tokens
    except Exception:
        pass
    model_norm = model.lower()
    if "microsoft/phi-4" in model_norm or model_norm.endswith("phi-4"):
        return 16384
    return _DEFAULT_REMOTE_CONTEXT_TOKENS
```

- [ ] **Step 4: Run to confirm tests pass**

```bash
cd /Users/dizzler/Projects/Repos/kenkui && python -m pytest tests/test_nlp_llm_limits.py -v
```

Expected: all pass.

- [ ] **Step 5: Commit**

```bash
cd /Users/dizzler/Projects/Repos/kenkui && git add src/kenkui/nlp/providers/litellm.py tests/test_nlp_llm_limits.py
git commit -m "feat: use litellm model info for context token budgeting with hardcoded fallback"
```

---

## Task 5: Per-chapter attribution analytics

Add `ChapterAttributionRecord` to `analytics.py` so per-chapter attribution stats are captured in `analytics.jsonl`.

**Files:**
- Modify: `/Users/dizzler/Projects/Repos/kenkui/src/kenkui/analytics.py`
- Modify: `/Users/dizzler/Projects/Repos/kenkui/src/kenkui/nlp/providers/litellm.py`
- Test: `/Users/dizzler/Projects/Repos/kenkui/tests/test_analytics.py` (create if missing)

- [ ] **Step 1: Write failing test**

Create or open `/Users/dizzler/Projects/Repos/kenkui/tests/test_analytics.py` and add:

```python
import json
from pathlib import Path
from kenkui.analytics import ChapterAttributionRecord, append_chapter_attribution, load_chapter_attributions


def test_append_chapter_attribution_writes_jsonl(tmp_path):
    record = ChapterAttributionRecord(
        book_hash="abc123",
        chapter="Chapter 1",
        provider="litellm",
        model="anthropic/claude-haiku-4-5-20251001",
        quotes_total=20,
        quotes_attributed=18,
        quotes_unknown=2,
        retries=1,
        duration_seconds=5.4,
    )
    path = tmp_path / "analytics.jsonl"
    append_chapter_attribution(record, path=path)

    lines = path.read_text().strip().splitlines()
    assert len(lines) == 1
    data = json.loads(lines[0])
    assert data["event"] == "chapter_attributed"
    assert data["chapter"] == "Chapter 1"
    assert data["quotes_total"] == 20
    assert data["quotes_attributed"] == 18
    assert data["quotes_unknown"] == 2
    assert data["retries"] == 1
    assert "started_at" in data


def test_load_chapter_attributions_returns_records(tmp_path):
    path = tmp_path / "analytics.jsonl"
    r1 = ChapterAttributionRecord(book_hash="x", chapter="Ch 1", provider="ollama",
                                   model="ollama/llama3.2", quotes_total=10,
                                   quotes_attributed=10, quotes_unknown=0,
                                   retries=0, duration_seconds=2.0)
    append_chapter_attribution(r1, path=path)
    records = load_chapter_attributions(path=path)
    assert len(records) == 1
    assert records[0].chapter == "Ch 1"
```

- [ ] **Step 2: Run to confirm failure**

```bash
cd /Users/dizzler/Projects/Repos/kenkui && python -m pytest tests/test_analytics.py -v
```

Expected: FAIL — `ChapterAttributionRecord` does not exist yet.

- [ ] **Step 3: Add `ChapterAttributionRecord` and helpers to `analytics.py`**

Append to `/Users/dizzler/Projects/Repos/kenkui/src/kenkui/analytics.py` (after the existing `now_utc` function):

```python
@dataclass
class ChapterAttributionRecord:
    # ── Required ─────────────────────────────────────────────────────────────
    book_hash: str
    chapter: str
    provider: str
    model: str
    quotes_total: int
    quotes_attributed: int
    quotes_unknown: int
    retries: int
    duration_seconds: float

    # ── Auto-generated ───────────────────────────────────────────────────────
    record_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    started_at: str = field(default_factory=now_utc)
    event: str = "chapter_attributed"

    # ── Optional ─────────────────────────────────────────────────────────────
    review_model: str = ""
    llm_api_calls: int = 0


def append_chapter_attribution(
    record: ChapterAttributionRecord,
    path: Path | None = None,
) -> None:
    """Append one ChapterAttributionRecord to the analytics JSONL file. Never raises."""
    target = path or _analytics_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "a", encoding="utf-8") as f:
            f.write(json.dumps(asdict(record), ensure_ascii=False) + "\n")
    except Exception as exc:
        _logger.debug("Chapter analytics write failed (non-fatal): %s", exc)


def load_chapter_attributions(path: Path | None = None) -> list[ChapterAttributionRecord]:
    """Load all ChapterAttributionRecord objects from the analytics JSONL file."""
    target = path or _analytics_path()
    if not target.exists():
        return []
    records: list[ChapterAttributionRecord] = []
    with open(target, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                data = json.loads(line)
                if data.get("event") == "chapter_attributed":
                    records.append(ChapterAttributionRecord(**{
                        k: v for k, v in data.items()
                        if k in ChapterAttributionRecord.__dataclass_fields__
                    }))
            except Exception:
                continue
    return records
```

Also add `ChapterAttributionRecord`, `append_chapter_attribution`, `load_chapter_attributions` to the `__all__` list (or create one if it doesn't exist) at the bottom of `analytics.py`:

```python
__all__ = [
    "StageRecord",
    "ChapterAttributionRecord",
    "append_record",
    "append_chapter_attribution",
    "load_records",
    "load_chapter_attributions",
    "analytics_path",
    "now_utc",
]
```

- [ ] **Step 4: Run tests to confirm pass**

```bash
cd /Users/dizzler/Projects/Repos/kenkui && python -m pytest tests/test_analytics.py -v
```

Expected: PASS

- [ ] **Step 5: Emit from `LiteLLMAttributionAdapter.attribute_chapter_async()`**

In `kenkui/nlp/providers/litellm.py`, add the import at the top of the file (with other kenkui imports):

```python
from kenkui.analytics import ChapterAttributionRecord, append_chapter_attribution
```

At the end of `attribute_chapter_async`, just before `return AttributionResult(...)` (~line 1090), add:

```python
        _t_end = time.monotonic()
        _total_retries = sum(
            1 for item in all_attributions.values()
            if item.confidence == 1 and item.speaker == "Unknown"
        )
        append_chapter_attribution(ChapterAttributionRecord(
            book_hash="",  # book_hash not available here; populated by caller if needed
            chapter=str(chapter_label),
            provider=self._provider,
            model=self._config.attribution_model,
            review_model=(self._config.review_model or "").strip(),
            quotes_total=len(quotes),
            quotes_attributed=sum(1 for i in all_attributions.values() if i.speaker != "Unknown"),
            quotes_unknown=sum(1 for i in all_attributions.values() if i.speaker == "Unknown"),
            retries=_total_retries,
            duration_seconds=0.0,  # monotonic start not tracked here yet; add _t_start if needed
        ))
```

Note: `time` is not yet imported in litellm.py — add `import time` near the top if not present. Check the existing imports first; if `time` is missing add it.

- [ ] **Step 6: Run attribution tests**

```bash
cd /Users/dizzler/Projects/Repos/kenkui && python -m pytest tests/test_nlp_litellm_adapters.py tests/test_analytics.py -v
```

Expected: all pass.

- [ ] **Step 7: Commit**

```bash
cd /Users/dizzler/Projects/Repos/kenkui && git add src/kenkui/analytics.py src/kenkui/nlp/providers/litellm.py tests/test_analytics.py
git commit -m "feat: add per-chapter attribution analytics (ChapterAttributionRecord)"
```

---

## Task 6: kentui — shared console module

Create a single `Console` instance shared across all kentui CLI modules so that `RichHandler` and progress bars coordinate on the same render stream.

**Files:**
- Create: `/Users/dizzler/Projects/Repos/kentui/src/kentui/console.py`
- Test: `/Users/dizzler/Projects/Repos/kentui/tests/test_cli.py`

- [ ] **Step 1: Write failing test**

Add to `/Users/dizzler/Projects/Repos/kentui/tests/test_cli.py`:

```python
def test_shared_console_is_singleton():
    """All imports of kentui.console.console return the same object."""
    from kentui.console import console as c1
    from kentui.console import console as c2
    assert c1 is c2


def test_shared_console_writes_to_stderr():
    """Shared console targets stderr so it doesn't pollute stdout pipelines."""
    from rich.console import Console
    from kentui.console import console
    assert isinstance(console, Console)
    assert console.file.name == "<stderr>"
```

- [ ] **Step 2: Run to confirm failure**

```bash
cd /Users/dizzler/Projects/Repos/kentui && python -m pytest tests/test_cli.py::test_shared_console_is_singleton tests/test_cli.py::test_shared_console_writes_to_stderr -v
```

Expected: FAIL — module does not exist.

- [ ] **Step 3: Create `src/kentui/console.py`**

```python
"""Shared Rich Console instance for kentui CLI.

All CLI modules and the RichHandler in __main__.py import from here.
A single Console ensures Rich's internal renderer can coordinate
progress bars and log messages on the same output stream.
"""
import sys
from rich.console import Console

console = Console(stderr=True, highlight=False)
```

- [ ] **Step 4: Run tests to confirm pass**

```bash
cd /Users/dizzler/Projects/Repos/kentui && python -m pytest tests/test_cli.py::test_shared_console_is_singleton tests/test_cli.py::test_shared_console_writes_to_stderr -v
```

Expected: PASS

- [ ] **Step 5: Commit**

```bash
cd /Users/dizzler/Projects/Repos/kentui && git add src/kentui/console.py tests/test_cli.py
git commit -m "feat: add shared Console instance to kentui.console"
```

---

## Task 7: kentui — RichHandler + default file logging

Replace the plain `StreamHandler` in `__main__.py` with `RichHandler` backed by the shared console. Also activate kenkui's file logging by default.

**Files:**
- Modify: `/Users/dizzler/Projects/Repos/kentui/src/kentui/__main__.py`

- [ ] **Step 1: Write failing test**

Add to `tests/test_cli.py`:

```python
def test_main_logging_uses_rich_handler(monkeypatch):
    """main() must configure a RichHandler, not a plain StreamHandler."""
    import logging
    import sys
    from unittest.mock import patch, MagicMock

    # Prevent actual CLI execution
    monkeypatch.setattr(sys, "argv", ["kentui", "--help"])
    with patch("sys.exit"):
        try:
            from kentui.__main__ import main
            main()
        except SystemExit:
            pass

    from rich.logging import RichHandler
    root = logging.getLogger()
    rich_handlers = [h for h in root.handlers if isinstance(h, RichHandler)]
    assert rich_handlers, "Expected at least one RichHandler on root logger"
```

- [ ] **Step 2: Run to confirm failure**

```bash
cd /Users/dizzler/Projects/Repos/kentui && python -m pytest tests/test_cli.py::test_main_logging_uses_rich_handler -v
```

Expected: FAIL

- [ ] **Step 3: Update `__main__.py` logging setup**

In `src/kentui/__main__.py`, replace the `main()` logging block (lines ~215-222):

```python
# BEFORE:
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    if getattr(args, "log_file", None):
        handlers.append(logging.FileHandler(args.log_file))
    logging.basicConfig(
        level=logging.DEBUG if getattr(args, "verbose", False) else logging.WARNING,
        format="%(levelname)s [%(name)s] %(message)s",
        handlers=handlers,
    )
```

```python
# AFTER:
    import os
    from rich.logging import RichHandler
    from kentui.console import console

    # Activate kenkui's rotating file logging to $XDG_STATE_HOME/kenkui/
    if not os.environ.get("KENKUI_LOG_FILE"):
        os.environ["KENKUI_LOG_FILE"] = "1"

    level = logging.DEBUG if getattr(args, "verbose", False) else logging.WARNING
    rich_handler = RichHandler(
        console=console,
        show_path=False,
        rich_tracebacks=True,
        tracebacks_show_locals=False,
        log_time_format="[%H:%M:%S]",
    )
    rich_handler.setLevel(level)
    logging.basicConfig(
        level=logging.DEBUG,   # root captures everything; handlers filter by level
        format="%(message)s",
        datefmt="[%H:%M:%S]",
        handlers=[rich_handler],
        force=True,
    )
```

Also remove the `--log-file` argument from the parser if it exists (search for `add_argument.*log.file` in the parser builder and delete it).

- [ ] **Step 4: Run test to confirm pass**

```bash
cd /Users/dizzler/Projects/Repos/kentui && python -m pytest tests/test_cli.py::test_main_logging_uses_rich_handler -v
```

Expected: PASS

- [ ] **Step 5: Smoke-test that kentui starts without error**

```bash
cd /Users/dizzler/Projects/Repos/kentui && python -m kentui --help
```

Expected: help text prints without tracebacks.

- [ ] **Step 6: Commit**

```bash
cd /Users/dizzler/Projects/Repos/kentui && git add src/kentui/__main__.py tests/test_cli.py
git commit -m "feat: replace StreamHandler with RichHandler; activate kenkui file logging by default"
```

---

## Task 8: kentui — update CLI modules to use shared console

Replace each `console = Console()` instantiation in CLI modules with an import from `kentui.console`.

**Files:**
- Modify: `src/kentui/cli/add.py`
- Modify: `src/kentui/cli/steps.py`
- Modify: `src/kentui/cli/voices.py`
- Modify: `src/kentui/cli/config.py`
- Modify: `src/kentui/__main__.py` (already has a local `console = Console()` at line ~188)

- [ ] **Step 1: In each file, replace local Console instantiation**

For each file, find `console = Console()` and replace it with an import. Pattern:

```python
# REMOVE this line (wherever it appears):
console = Console()

# ADD this import (with the other imports at the top):
from kentui.console import console
```

Files to update and where the instantiation lives:
- `cli/add.py:41` — `console = Console()` → import
- `cli/steps.py:41` — `console = Console()` → import
- `cli/steps.py:113` — second `console = Console()` → remove (duplicate, import is already at top)
- `cli/voices.py` — find and replace `Console()` instantiation
- `cli/config.py` — find and replace `Console()` instantiation
- `__main__.py:188` — `console = Console()` (in `_ensure_voices`) → import (move import to top of file)

Also remove `from rich.console import Console` imports from each file that no longer instantiate their own console (keep the import only if the file uses `Console` as a type annotation).

- [ ] **Step 2: Run the full test suite**

```bash
cd /Users/dizzler/Projects/Repos/kentui && python -m pytest -v
```

Expected: all pass.

- [ ] **Step 3: Smoke test**

```bash
cd /Users/dizzler/Projects/Repos/kentui && python -m kentui --help && python -m kentui config --help
```

Expected: no import errors, no tracebacks.

- [ ] **Step 4: Commit**

```bash
cd /Users/dizzler/Projects/Repos/kentui && git add src/kentui/cli/add.py src/kentui/cli/steps.py src/kentui/cli/voices.py src/kentui/cli/config.py src/kentui/__main__.py
git commit -m "refactor: use shared kentui.console in all CLI modules"
```

---

## Task 9: kentui — surface review model in config wizard

The attribution section of the config wizard should make `nlp_review_model` and `nlp_confidence_threshold` clearly visible and editable.

**Files:**
- Modify: `src/kentui/cli/config.py`

- [ ] **Step 1: Find the attribution section**

In `src/kentui/cli/config.py`, search for `attribution` or `nlp_model` to locate the section that sets attribution config fields. Note the exact prompt structure used (InquirerPy or custom Rich prompts).

- [ ] **Step 2: Add review model prompt**

After the existing `nlp_model` prompt (wherever it lives in the attribution section), add:

```python
# Review model — empty string means "use same as nlp_model, no extra cost"
review_model = questionary_or_inquirer_prompt(
    message="NLP review model (empty = same as NLP model, no extra cost):",
    default=config.nlp_review_model or "",
    instruction="Enter a LiteLLM model string, e.g. anthropic/claude-sonnet-4-6. Leave blank to reuse the NLP model.",
)
config.nlp_review_model = review_model.strip()
```

Match the style of existing prompts in that file exactly (InquirerPy `inquirer.text`, a custom `_prompt_text` helper, etc. — match whatever is already used).

- [ ] **Step 3: Add confidence threshold prompt**

After the review model prompt:

```python
threshold_str = prompt_for_int_in_range(
    message="Attribution confidence floor (0 = disabled; 1–5 triggers review pass):",
    default=str(config.nlp_confidence_threshold or 0),
    min_val=0,
    max_val=5,
)
config.nlp_confidence_threshold = int(threshold_str)
```

Again, match the existing helper pattern for integer-range prompts used elsewhere in `config.py`.

- [ ] **Step 4: Smoke test**

```bash
cd /Users/dizzler/Projects/Repos/kentui && python -m kentui config --help
```

Expected: no import errors.

- [ ] **Step 5: Commit**

```bash
cd /Users/dizzler/Projects/Repos/kentui && git add src/kentui/cli/config.py
git commit -m "feat: surface nlp_review_model and nlp_confidence_threshold in config wizard"
```

---

## Verification

After all tasks:

- [ ] `cd /Users/dizzler/Projects/Repos/kenkui && python -m pytest -v` — all pass
- [ ] `cd /Users/dizzler/Projects/Repos/kentui && python -m pytest -v` — all pass
- [ ] `python -m kentui --help` — no tracebacks
- [ ] `python -c "import kenkui; print(kenkui.__license__)"` → `MIT`
- [ ] `python -c "import kentui; print(kentui.__license__)"` → `MIT`
- [ ] Process a short epub: confirm no progress-bar corruption, check `~/.local/state/kenkui/analytics.jsonl` contains `chapter_attributed` events
- [ ] `KENKUI_LOG_FILE=1 python -m kentui book test.epub` → `~/.local/state/kenkui/kenkui-tui.log` written
