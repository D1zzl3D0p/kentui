# NLP Backend Picker Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the provider + execution-mode prompts in the Characters and Attribution wizard steps with a single flat "backend" picker that folds compute location into the label, eliminating the `ValueError: 'litellm' is not a valid NlpExecutionMode` crash.

**Architecture:** Add two pure helper functions (`_backend_default`, `_parse_backend`) and one prompt function (`_prompt_nlp_backend`) to `src/kentui/cli/add.py`. Update `_step_characters`, `_step_attribution`, and both summary renderers to use the new prompt. No changes to kenkui.

**Tech Stack:** Python 3.12, InquirerPy, pytest, kenkui (`NlpExecutionMode` only has `"local"` and `"modal"`)

---

### Task 1: Add pure helper functions and tests

**Files:**
- Modify: `src/kentui/cli/add.py` — insert after the `_CLOUD_PROVIDER_MODELS` dict (line ~1001)
- Create: `tests/test_nlp_backend_picker.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_nlp_backend_picker.py`:

```python
"""Tests for NLP backend picker helpers."""
from __future__ import annotations


class TestBackendDefault:
    def test_ollama_local(self):
        from kentui.cli.add import _backend_default
        assert _backend_default("ollama", "local") == "ollama:local"

    def test_ollama_modal(self):
        from kentui.cli.add import _backend_default
        assert _backend_default("ollama", "modal") == "ollama:modal"

    def test_cloud_provider(self):
        from kentui.cli.add import _backend_default
        assert _backend_default("anthropic", "local") == "anthropic:local"


class TestParseBackend:
    def test_ollama_local(self):
        from kentui.cli.add import _parse_backend
        assert _parse_backend("ollama:local") == ("ollama", "local")

    def test_ollama_modal(self):
        from kentui.cli.add import _parse_backend
        assert _parse_backend("ollama:modal") == ("ollama", "modal")

    def test_anthropic(self):
        from kentui.cli.add import _parse_backend
        assert _parse_backend("anthropic:local") == ("anthropic", "local")

    def test_openai(self):
        from kentui.cli.add import _parse_backend
        assert _parse_backend("openai:local") == ("openai", "local")

    def test_google(self):
        from kentui.cli.add import _parse_backend
        assert _parse_backend("google:local") == ("google", "local")
```

- [ ] **Step 2: Run tests to confirm they fail**

```bash
cd /Users/dizzler/Projects/Repos/kentui
python -m pytest tests/test_nlp_backend_picker.py -v
```

Expected: `ImportError` or `AttributeError` — `_backend_default` and `_parse_backend` do not exist yet.

- [ ] **Step 3: Add the two helper functions to `add.py`**

In `src/kentui/cli/add.py`, insert the following immediately after the closing `}` of the `_CLOUD_PROVIDER_MODELS` dict (after line 1001):

```python
def _backend_default(provider: str, execution_mode: str) -> str:
    """Return compound backend key, e.g. 'ollama:local'."""
    return f"{provider}:{execution_mode}"


def _parse_backend(value: str) -> tuple[str, str]:
    """Split 'ollama:modal' into ('ollama', 'modal')."""
    provider, _, mode = value.partition(":")
    return provider, mode or "local"
```

- [ ] **Step 4: Run tests to confirm they pass**

```bash
python -m pytest tests/test_nlp_backend_picker.py::TestBackendDefault tests/test_nlp_backend_picker.py::TestParseBackend -v
```

Expected: 8 PASSED.

- [ ] **Step 5: Commit**

```bash
git add src/kentui/cli/add.py tests/test_nlp_backend_picker.py
git commit -m "feat: add _backend_default and _parse_backend helpers"
```

---

### Task 2: Add `_prompt_nlp_backend` function

**Files:**
- Modify: `src/kentui/cli/add.py` — insert after `_prompt_nlp_provider` (after line ~1062)

- [ ] **Step 1: Add `_prompt_nlp_backend` to `add.py`**

Insert the following immediately after the closing `return chosen_provider, chosen_model` of `_prompt_nlp_provider`:

```python
def _prompt_nlp_backend(app_config, default_execution_mode: str = "local") -> tuple[str, str, str]:
    """Prompt for NLP backend in one step. Returns (provider, execution_mode, model)."""
    from InquirerPy import inquirer
    from InquirerPy.base.control import Choice, Separator
    from kenkui.config import load_provider_credentials

    default_provider = getattr(app_config, "nlp_provider", "ollama")
    default_model = getattr(app_config, "nlp_model", "llama3.2")

    creds = load_provider_credentials()
    model_defaults: dict[str, str] = {"ollama": default_model}
    cloud_choices: list = []
    for provider, c in creds.items():
        if c.api_key:
            cloud_choices.append(Choice(f"{provider}:local", f"  {provider.capitalize()}"))
            model_defaults[provider] = (
                c.default_model or (_CLOUD_PROVIDER_MODELS.get(provider) or [provider])[0]
            )

    choices: list = [
        Choice("ollama:local", "  Ollama — this machine  (local · free)"),
        Choice("ollama:modal", "  Ollama — Modal         (remote GPU · paid)"),
    ]
    if cloud_choices:
        choices.append(Separator("── Cloud APIs ──────────────────────────────"))
        choices.extend(cloud_choices)

    resolved_provider = default_provider if default_provider in model_defaults else "ollama"
    default_backend = _backend_default(resolved_provider, default_execution_mode)

    selected = _wizard_execute(inquirer.select(
        message="NLP backend:",
        choices=choices,
        default=default_backend,
    ))

    provider, execution_mode = _parse_backend(selected)
    current_model = model_defaults.get(provider, default_model)
    model = _prompt_nlp_model(provider, current_model)

    return provider, execution_mode, model
```

- [ ] **Step 2: Verify no import errors**

```bash
python -c "from kentui.cli.add import _prompt_nlp_backend; print('ok')"
```

Expected: `ok`

- [ ] **Step 3: Commit**

```bash
git add src/kentui/cli/add.py
git commit -m "feat: add _prompt_nlp_backend single-step backend picker"
```

---

### Task 3: Update `_step_characters` to use `_prompt_nlp_backend`

**Files:**
- Modify: `src/kentui/cli/add.py:1505-1544`

- [ ] **Step 1: Replace the body of `_step_characters`**

Find the current `_step_characters` function (around line 1505) and replace its body with:

```python
def _step_characters(state: dict, app_config) -> dict:
    """Characters step: discovery method, provider, model, execution mode."""
    from InquirerPy import inquirer
    from InquirerPy.base.control import Choice
    from kenkui.services.workflow_service import set_characters_config

    _METHODS = [
        Choice("auto",     "  auto       — try BookNLP, fall back to LLM"),
        Choice("llm",      "  llm        — use LLM provider directly"),
        Choice("booknlp",  "  booknlp    — BookNLP only (must be installed)"),
        Choice("spacy",    "  spacy      — spaCy NER only"),
    ]

    current_method = state.get("job_character_discovery_method") or "auto"
    current_provider = state.get("job_nlp_provider") or getattr(app_config, "nlp_provider", "ollama")
    current_model = state.get("job_nlp_model") or getattr(app_config, "nlp_model", "llama3.2")
    current_exec = state.get("job_nlp_execution_mode") or "local"

    method = _wizard_execute(inquirer.select(
        message="Characters — discovery method:",
        choices=_METHODS,
        default=current_method,
    ))

    provider, execution_mode, model = current_provider, current_exec, current_model
    if method in ("auto", "llm"):
        overridden = app_config.model_copy(update={"nlp_provider": current_provider, "nlp_model": current_model})
        provider, execution_mode, model = _prompt_nlp_backend(overridden, default_execution_mode=current_exec)

    return set_characters_config(state, method=method, provider=provider, model=model, execution_mode=execution_mode)
```

- [ ] **Step 2: Verify no import errors**

```bash
python -c "from kentui.cli.add import _step_characters; print('ok')"
```

Expected: `ok`

- [ ] **Step 3: Commit**

```bash
git add src/kentui/cli/add.py
git commit -m "feat: update _step_characters to use _prompt_nlp_backend"
```

---

### Task 4: Update `_step_attribution` to use `_prompt_nlp_backend`

**Files:**
- Modify: `src/kentui/cli/add.py:1547-1574`

- [ ] **Step 1: Replace the body of `_step_attribution`**

Find the current `_step_attribution` function (around line 1547) and replace its body with:

```python
def _step_attribution(state: dict, app_config) -> dict:
    """Attribution step: provider, model, execution mode (independent of discovery)."""
    from kenkui.services.workflow_service import set_attribution_config

    current_exec = state.get("job_attribution_execution_mode") or "local"
    attr_provider = (
        state.get("job_attribution_provider")
        or state.get("job_nlp_provider")
        or getattr(app_config, "nlp_provider", "ollama")
    )
    attr_model = (
        state.get("job_attribution_model")
        or state.get("job_nlp_model")
        or getattr(app_config, "nlp_model", "llama3.2")
    )

    overridden = app_config.model_copy(update={"nlp_provider": attr_provider, "nlp_model": attr_model})
    provider, execution_mode, model = _prompt_nlp_backend(overridden, default_execution_mode=current_exec)

    return set_attribution_config(state, provider=provider, model=model, execution_mode=execution_mode)
```

- [ ] **Step 2: Verify no import errors**

```bash
python -c "from kentui.cli.add import _step_attribution; print('ok')"
```

Expected: `ok`

- [ ] **Step 3: Commit**

```bash
git add src/kentui/cli/add.py
git commit -m "feat: update _step_attribution to use _prompt_nlp_backend"
```

---

### Task 5: Update summary renderers and add tests

**Files:**
- Modify: `src/kentui/cli/add.py:1637-1658`
- Modify: `tests/test_nlp_backend_picker.py`

- [ ] **Step 1: Write failing tests for the summary renderers**

Append to `tests/test_nlp_backend_picker.py`:

```python
class TestStepSummaryCharacters:
    def _make_config(self, provider="ollama", model="llama3.2"):
        from unittest.mock import MagicMock
        cfg = MagicMock()
        cfg.nlp_provider = provider
        cfg.nlp_model = model
        cfg.default_chapter_preset = "content-only"
        return cfg

    def test_ollama_local_shows_local_label(self):
        from kentui.cli.add import _step_summary_characters
        state = {
            "job_character_discovery_method": "auto",
            "job_nlp_provider": "ollama",
            "job_nlp_model": "llama3.2",
            "job_nlp_execution_mode": "local",
        }
        result = _step_summary_characters(state, self._make_config())
        assert result == "auto · Ollama (local) · llama3.2"

    def test_ollama_modal_shows_modal_label(self):
        from kentui.cli.add import _step_summary_characters
        state = {
            "job_character_discovery_method": "llm",
            "job_nlp_provider": "ollama",
            "job_nlp_model": "llama3.2",
            "job_nlp_execution_mode": "modal",
        }
        result = _step_summary_characters(state, self._make_config())
        assert result == "llm · Ollama (modal) · llama3.2"

    def test_cloud_provider_omits_mode(self):
        from kentui.cli.add import _step_summary_characters
        state = {
            "job_character_discovery_method": "auto",
            "job_nlp_provider": "anthropic",
            "job_nlp_model": "claude-haiku-4-5-20251001",
            "job_nlp_execution_mode": "local",
        }
        result = _step_summary_characters(state, self._make_config())
        assert result == "auto · Anthropic · claude-haiku-4-5-20251001"

    def test_booknlp_method(self):
        from kentui.cli.add import _step_summary_characters
        state = {
            "job_character_discovery_method": "booknlp",
            "job_nlp_execution_mode": "local",
        }
        result = _step_summary_characters(state, self._make_config())
        assert result == "booknlp · local"


class TestStepSummaryAttribution:
    def _make_config(self, provider="ollama", model="llama3.2"):
        from unittest.mock import MagicMock
        cfg = MagicMock()
        cfg.nlp_provider = provider
        cfg.nlp_model = model
        return cfg

    def test_ollama_local(self):
        from kentui.cli.add import _step_summary_attribution
        state = {
            "job_attribution_provider": "ollama",
            "job_attribution_model": "llama3.2",
            "job_attribution_execution_mode": "local",
        }
        result = _step_summary_attribution(state, self._make_config())
        assert result == "Ollama (local) · llama3.2"

    def test_ollama_modal(self):
        from kentui.cli.add import _step_summary_attribution
        state = {
            "job_attribution_provider": "ollama",
            "job_attribution_model": "llama3.2",
            "job_attribution_execution_mode": "modal",
        }
        result = _step_summary_attribution(state, self._make_config())
        assert result == "Ollama (modal) · llama3.2"

    def test_cloud_provider_omits_mode(self):
        from kentui.cli.add import _step_summary_attribution
        state = {
            "job_attribution_provider": "anthropic",
            "job_attribution_model": "claude-sonnet-4-6",
            "job_attribution_execution_mode": "local",
        }
        result = _step_summary_attribution(state, self._make_config())
        assert result == "Anthropic · claude-sonnet-4-6"
```

- [ ] **Step 2: Run tests to confirm they fail**

```bash
python -m pytest tests/test_nlp_backend_picker.py::TestStepSummaryCharacters tests/test_nlp_backend_picker.py::TestStepSummaryAttribution -v
```

Expected: FAILED — current summaries still render the old `provider · model · exec_mode` format.

- [ ] **Step 3: Update `_step_summary_characters`**

Replace the current `_step_summary_characters` function body (around line 1637):

```python
def _step_summary_characters(state: dict, app_config) -> str:
    method = state.get("job_character_discovery_method") or "auto"
    provider = state.get("job_nlp_provider") or getattr(app_config, "nlp_provider", "ollama")
    model = (state.get("job_nlp_model") or getattr(app_config, "nlp_model", "llama3.2")).split("/")[-1]
    exec_mode = state.get("job_nlp_execution_mode") or "local"
    if method == "booknlp":
        return f"booknlp · {exec_mode}"
    backend_label = f"Ollama ({exec_mode})" if provider == "ollama" else provider.capitalize()
    return f"{method} · {backend_label} · {model}"
```

- [ ] **Step 4: Update `_step_summary_attribution`**

Replace the current `_step_summary_attribution` function body (around line 1654):

```python
def _step_summary_attribution(state: dict, app_config) -> str:
    provider = (
        state.get("job_attribution_provider")
        or state.get("job_nlp_provider")
        or getattr(app_config, "nlp_provider", "ollama")
    )
    model = (
        state.get("job_attribution_model")
        or state.get("job_nlp_model")
        or getattr(app_config, "nlp_model", "llama3.2")
    ).split("/")[-1]
    exec_mode = state.get("job_attribution_execution_mode") or "local"
    backend_label = f"Ollama ({exec_mode})" if provider == "ollama" else provider.capitalize()
    return f"{backend_label} · {model}"
```

- [ ] **Step 5: Run all tests**

```bash
python -m pytest tests/test_nlp_backend_picker.py -v
```

Expected: all tests PASSED.

- [ ] **Step 6: Run the full test suite to check for regressions**

```bash
python -m pytest tests/ -v
```

Expected: all existing tests still PASSED.

- [ ] **Step 7: Commit**

```bash
git add src/kentui/cli/add.py tests/test_nlp_backend_picker.py
git commit -m "feat: update summary renderers for backend-picker UX"
```
