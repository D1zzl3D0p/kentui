# NLP Backend Picker — Design Spec

**Date:** 2026-05-12  
**Status:** Approved

## Problem

The Characters and Attribution steps in the step wizard present three sequential prompts:

1. Provider (Ollama / Anthropic / …)
2. Model
3. Execution mode (local / modal / litellm)

This is confusing because (a) the execution mode is implied by the provider choice for cloud APIs, and (b) `"litellm"` is offered as a choice but is not a valid `NlpExecutionMode` enum value, causing a crash at job submission.

## Goal

Replace the provider + execution mode prompts with a single "backend" picker that folds execution location into the provider label. Users should think in terms of *where the compute runs and whether it costs money*, not implementation details.

## Design

### New helper: `_prompt_nlp_backend(app_config)`

Signature: `(app_config) -> tuple[str, str, str]` — returns `(provider, execution_mode, model)`.

Presents a flat InquirerPy `select` list:

```
  Ollama — this machine  (local · free)
  Ollama — Modal         (remote GPU · paid)
  ─── Cloud APIs ─────────────────────────
  Anthropic
  OpenAI
  Google
```

Cloud entries only appear when a configured API key exists for that provider (same gate as the current `_prompt_nlp_provider`).

**Value mapping:**

| Choice | provider | execution_mode |
|---|---|---|
| Ollama — this machine | `"ollama"` | `"local"` |
| Ollama — Modal | `"ollama"` | `"modal"` |
| Anthropic | `"anthropic"` | `"local"` |
| OpenAI | `"openai"` | `"local"` |
| Google | `"google"` | `"local"` |

Cloud providers always use `execution_mode="local"` because Modal is GPU/CPU compute only — kenkui always runs from the local machine.

After the backend selection, the model prompt follows unchanged (`_prompt_nlp_model`).

**Default selection:** Derived from `app_config.nlp_provider` + current state execution mode. Falls back to `"ollama:local"` if unresolvable.

### Changes to `_step_characters`

- Replace `_prompt_nlp_provider(app_config)` + separate `_EXECUTION_MODES` select with a single call to `_prompt_nlp_backend(app_config)`.
- Remove the `_EXECUTION_MODES` list and the execution mode `inquirer.select` prompt.

### Changes to `_step_attribution`

- Same replacement as `_step_characters`.

### `_prompt_nlp_provider` — unchanged

This function is still used by `_setup_multi_voice` (the non-step wizard path), which doesn't surface execution mode. No changes needed there.

### Summary line updates

`_step_summary_characters` and `_step_summary_attribution` currently render `method · provider · model · exec_mode` as four separate tokens. New format:

- Ollama local: `auto · Ollama (local) · llama3.2`
- Ollama Modal: `llm · Ollama (Modal) · llama3.2`
- Cloud: `auto · Anthropic · claude-haiku`

Logic: if `provider == "ollama"`, append `(local)` or `(Modal)` based on execution mode. For cloud providers, omit the mode label since it is always local and not meaningful to the user.

## Bug Fix

The `ValueError: 'litellm' is not a valid NlpExecutionMode` crash is eliminated because `"litellm"` is never presented as a choice and never stored in state.

## Out of Scope

- Adding `NlpExecutionMode.LITELLM` to kenkui — the enum is correct; the wizard was wrong.
- Changing `_setup_multi_voice` or the headless/config path.
- Adding Modal support for cloud API calls.
