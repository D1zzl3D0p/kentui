# AI Guide for `kentui`

This file is the working contract for AI agents editing this repository.

## Product Direction

`kentui` is the interactive CLI client for `kenkui`. Keep this package small,
modular, and reusable enough to act as a blueprint for future interfaces.

- `kenkui` owns ebook parsing, config models, NLP, voice catalogs, rendering,
  workers, post-processing, and cache schemas.
- `kentui` owns command parsing, prompts, terminal presentation, local user
  workflow policy, and translation from UI state into `kenkui` dataclasses.
- Do not copy core business logic from `kenkui` into this repo.
- Do not import `kenkui` directly outside `src/kentui/kenkui_api.py`.

## Architecture Rules

- Keep `src/kentui/kenkui_api.py` as the only upstream library boundary.
- Keep state transforms pure and testable in `src/kentui/cli/state.py`.
- Keep job/dataclass assembly in `src/kentui/cli/job_config.py`.
- Keep command handlers thin: validate CLI args, call reusable helpers, return
  process exit codes.
- New interactive screens should live in focused menu modules instead of
  expanding `cli/add.py` further.
- Prefer typed dataclasses, enums, or small pure functions over unstructured
  dictionaries when introducing new state.
- Preserve existing command names, config keys, cache paths, and serialized
  profile fields unless a migration is intentional and tested.

## 12-Factor Expectations

- Configuration is environment/config-file driven. Do not hard-code secrets,
  API keys, user paths, or machine-specific defaults.
- Logging goes to stderr by default. File logging is opt-in only.
- Commands must work non-interactively when flags/config are provided.
- Avoid import-time side effects other than cheap constant setup. Network,
  model, cache, and voice downloads must happen inside command execution.
- Keep subprocess and multiprocessing entry points import-safe.

## Testing Expectations

Add or update tests when changing:

- the `kenkui_api` boundary
- command dispatch or CLI flags
- profile/state serialization
- `ProcessingConfig` assembly
- cache deletion/listing behavior
- voice selection, assignment, and review formatting
- any behavior that touches both `kentui` and `kenkui`

Run before handing off:

```bash
rtk python -m ruff check .
PYTHONPATH=/Users/dizzler/Projects/Repos/kenkui/src:/Users/dizzler/Projects/Repos/kentui/src python -m pytest -q
```

## Practical Rules

- Read the owning module before editing.
- Make narrow changes and leave unrelated dirty worktree changes alone.
- When asked to commit, stage and commit all requested changes before handing
  off; do not leave intended work uncommitted.
- Keep helpers boring and explicit. Hidden global state is a bug magnet here.
- When an upstream `kenkui` change is needed, make the boundary expectation
  explicit in tests before changing the library.
