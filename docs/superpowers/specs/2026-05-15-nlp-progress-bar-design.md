# NLP Pipeline Progress Bar

**Date:** 2026-05-15  
**Repos:** kenkui (library), kentui (CLI)

## Goal

Show a real progress bar with ETA for both NLP phases — character extraction and quote attribution — instead of the current spinner that discards the percentage value. Each phase runs 0→100% independently. Each LLM call counts as one step; the total step count is determined before processing begins.

## Scope

Two phases, two separate progress bars:

| Phase | Steps | Known upfront? |
|-------|-------|----------------|
| Extraction (character discovery) | 3–4 LLM calls (method-dependent) | Yes — from method name |
| Attribution (quote assignment) | `len(chapters)` LLM calls | Yes — after ebook parse |

## kenkui Changes

### 1. `ProgressTracker` in `nlp_service.py`

Small dataclass, ~15 lines. Tracks total steps, completed steps, and calls the caller's callback with an accurate percentage.

```python
@dataclass
class ProgressTracker:
    total: int
    callback: Callable[[int, str], None] | None
    _done: int = field(default=0, init=False)

    def advance(self, msg: str) -> None:
        self._done = min(self._done + 1, self.total)
        if self.callback:
            pct = int(self._done / self.total * 100) if self.total else 100
            self.callback(pct, msg)
```

### 2. Extraction step count helper in `nlp_service.py`

```python
def _extraction_step_count(method: str) -> int:
    if method == "spacy":
        return 1   # one synthetic step at completion
    if method == "booknlp":
        return 3   # deduplicate + resolve_epithets + normalize
    return 4       # worst-case upper bound: initial extract + 3 cleanup passes
                   # "auto" uses this too — BookNLP path only fires 3, but we
                   # force 100% explicitly at completion regardless
```

### 3. `entities.py::build_roster_with_llm()`

Add `step_callback: Callable[[str], None] | None = None` parameter. Call it after each LLM call:

- After BookNLP extraction (or initial LLM extract pass)
- After `deduplicate_roster_with_llm()`
- After `resolve_epithets_with_llm()`
- After `normalize_canonical_names_with_llm()`

The spaCy-only path calls it once at the end.

### 4. `nlp/pipeline.py::NLPPipeline.extract()`

Currently creates its own internal `_adapt` closure that bumps `+5` per call regardless of total steps — this conflicts with the tracker. Add a `step_callback: Callable[[str], None] | None = None` parameter that is threaded directly into the extraction provider's `build_roster()` call. When `step_callback` is provided, skip the internal `_adapt` bump-logic for the step portion (the `progress_callback` int+str version can still fire at the phase level).

### 5. `nlp/__init__.py::run_fast_scan()`

Add `step_callback: Callable[[str], None] | None = None` parameter and thread it into `build_roster_with_llm(step_callback=step_callback)`.

The extraction adapters (`OllamaExtractionAdapter`, `LiteLLMExtractionAdapter`) also need `step_callback` threaded from `build_roster()` → `run_fast_scan()`.

### 6. `nlp_service.py::fast_scan()`

Before calling the pipeline:
1. Determine `method` from config
2. Pre-count extraction steps: `total = _extraction_step_count(method)`
3. Construct `ProgressTracker(total, progress_callback)`
4. Emit `progress_callback(0, "Starting extraction")` immediately
5. Pass `tracker.advance` as `step_callback` into `pipeline.extract()`
6. Emit `progress_callback(100, "Extraction complete")` on success

### 6. `nlp_service.py::full_analysis()`

Replace the single `progress_callback` parameter with two:

```python
def full_analysis(
    ...
    extraction_progress_callback: Callable[[int, str], None] | None = None,
    attribution_progress_callback: Callable[[int, str], None] | None = None,
    ...
)
```

- Extraction phase: same tracker approach as `fast_scan()`, uses `extraction_progress_callback`
- Attribution phase: `ProgressTracker(total=len(chapters), callback=attribution_progress_callback)`, advances once per chapter in the existing attribution loop

### 7. `nlp_service.py::attribute_only()`

Keep `progress_callback` signature. Replace the current artificial bump with a proper tracker:
- Read `len(chapters)` before the loop starts
- `ProgressTracker(len(chapters), progress_callback)`, advance per chapter

## kentui Changes

### `add.py::_run_fast_scan()`

Replace:
```python
with Progress(SpinnerColumn(), TextColumn(...), TimeElapsedColumn(), ...) as prog:
    task = prog.add_task("Scanning characters…", total=None)
    ...
    progress_callback=lambda pct, msg: prog.update(task, description=msg or "Scanning…")
```

With:
```python
with Progress(
    TextColumn("[bold blue]{task.description}"),
    BarColumn(),
    TextColumn("{task.percentage:>3.0f}%"),
    TimeRemainingColumn(),
    console=console,
) as prog:
    task = prog.add_task("Extracting characters…", total=100)
    ...
    progress_callback=lambda pct, msg: prog.update(task, completed=pct, description=msg or "Extracting…")
```

### `add.py::_run_full_analysis()`

Two tasks in one `Progress` context (extraction task starts visible; attribution task stays at 0 until extraction completes):

```python
with Progress(
    TextColumn("[bold blue]{task.description}"),
    BarColumn(),
    TextColumn("{task.percentage:>3.0f}%"),
    TimeRemainingColumn(),
    console=console,
) as prog:
    extract_task = prog.add_task("Extracting characters…", total=100)
    attrib_task  = prog.add_task("Attributing dialogue…",  total=100)

    result = kenkui.full_analysis(
        ...,
        extraction_progress_callback=lambda pct, msg: prog.update(extract_task, completed=pct, description=msg or "Extracting…"),
        attribution_progress_callback=lambda pct, msg: prog.update(attrib_task, completed=pct, description=msg or "Attributing…"),
    )
```

### `steps.py` (`_cmd_discover`, `_cmd_parse`, `_cmd_attribute`)

`_cmd_discover` and `_cmd_parse`: same spinner→bar swap as `_run_fast_scan()` (single bar, extraction only).

`_cmd_attribute`: calls `full_analysis()`, so uses two tasks in one `Progress` block, same as `_run_full_analysis()` above.

## Files Changed

| File | Change |
|------|--------|
| `kenkui/src/kenkui/services/nlp_service.py` | `ProgressTracker`, `_extraction_step_count`, update `fast_scan`, `full_analysis`, `attribute_only` |
| `kenkui/src/kenkui/nlp/entities.py` | Add `step_callback` param to `build_roster_with_llm()` |
| `kenkui/src/kenkui/nlp/__init__.py` | Add `step_callback` param to `run_fast_scan()`, thread to `build_roster_with_llm()` |
| `kenkui/src/kenkui/nlp/pipeline.py` | Add `step_callback` param to `NLPPipeline.extract()`, remove internal bump adapter |
| `kenkui/src/kenkui/nlp/providers/ollama.py` | Thread `step_callback` through `OllamaExtractionAdapter.build_roster()` |
| `kenkui/src/kenkui/nlp/providers/litellm.py` | Thread `step_callback` through `LiteLLMExtractionAdapter.build_roster()` |
| `kenkui/src/kenkui/__init__.py` | Forward `extraction_progress_callback` + `attribution_progress_callback` in `full_analysis()` |
| `kentui/src/kentui/cli/add.py` | Replace spinner with bar in `_run_fast_scan`, `_run_full_analysis` |
| `kentui/src/kentui/cli/steps.py` | Replace spinner with bar in `_cmd_discover`, `_cmd_parse`, `_cmd_attribute` |

## What Does Not Change

- `progress_callback` signature on `fast_scan()` and `attribute_only()` — unchanged, kenkui-server continues to work
- `NLPJob`, `NLPPipeline`, provider adapters — no changes needed
- `full_analysis()` in `kenkui/__init__.py` — update to forward the two new callback params
