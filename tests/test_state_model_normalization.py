from __future__ import annotations

from pathlib import Path

from kentui.cli.state import build_job_kwargs_from_state


def test_build_job_kwargs_normalizes_openrouter_saved_model_ids(tmp_path: Path):
    state = {
        "_book_path": tmp_path / "book.epub",
        "job_nlp_provider": "openrouter",
        "job_nlp_model": "anthropic/claude-4.5-sonnet-20250929",
        "job_attribution_provider": "openrouter",
        "job_attribution_model": "anthropic/claude-4.5-sonnet-20250929",
        "job_attribution_review_model": "anthropic/claude-4.5-sonnet-20250929",
    }

    result = build_job_kwargs_from_state(state)

    assert result["job_nlp_model"] == "anthropic/claude-sonnet-4.5"
    assert result["job_attribution_model"] == "anthropic/claude-sonnet-4.5"
    assert result["job_attribution_review_model"] == "anthropic/claude-sonnet-4.5"


def test_build_job_kwargs_normalizes_anthropic_saved_model_ids(tmp_path: Path):
    state = {
        "_book_path": tmp_path / "book.epub",
        "job_nlp_provider": "anthropic",
        "job_nlp_model": "claude-4.5-sonnet-20250929",
    }

    result = build_job_kwargs_from_state(state)

    assert result["job_nlp_model"] == "claude-sonnet-4-5-20250929"
