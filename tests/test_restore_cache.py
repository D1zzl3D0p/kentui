"""Tests for _find_all_caches and _prompt_restore_from_cache in kentui.cli.add."""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest


# ---------------------------------------------------------------------------
# InquirerPy stub — injected so tests can run without the package installed
# ---------------------------------------------------------------------------

def _ensure_inquirerpy_stub():
    """Insert minimal InquirerPy stubs into sys.modules if not already present."""
    if "InquirerPy" in sys.modules:
        return
    # Build a minimal stub: InquirerPy.inquirer.select returns a MagicMock
    inquirer_mod = types.ModuleType("InquirerPy.inquirer")
    inquirer_mod.select = MagicMock(return_value=MagicMock())  # noqa: E501

    separator_mod = types.ModuleType("InquirerPy.separator")

    class _Separator:
        def __init__(self, line: str = ""):
            self.line = line

    separator_mod.Separator = _Separator

    root_mod = types.ModuleType("InquirerPy")
    root_mod.inquirer = inquirer_mod

    sys.modules["InquirerPy"] = root_mod
    sys.modules["InquirerPy.inquirer"] = inquirer_mod
    sys.modules["InquirerPy.separator"] = separator_mod


_ensure_inquirerpy_stub()


# ---------------------------------------------------------------------------
# TestFindAllCaches
# ---------------------------------------------------------------------------


class TestFindAllCaches:
    """Tests for _find_all_caches(book_path)."""

    @pytest.fixture()
    def setup(self, tmp_path, monkeypatch):
        """Create a fake epub and nlp_cache dir; patch CONFIG_DIR seam."""
        import kenkui.nlp

        monkeypatch.setattr(kenkui.nlp, "CONFIG_DIR", tmp_path)

        book_path = tmp_path / "book.epub"
        book_path.write_bytes(b"PK\x03\x04fake epub content")

        cache_dir = tmp_path / "nlp_cache"
        cache_dir.mkdir()

        return book_path, cache_dir

    def _make_roster_file(self, cache_dir: Path, h: str, suffix: str = "llm-ollama") -> Path:
        """Write a minimal roster JSON file and return its path."""
        p = cache_dir / f"{h}-roster-{suffix}.json"
        p.write_text(
            json.dumps({
                "method": "llm",
                "provider": "ollama",
                "model": "llama3.2",
                "created_at": "2026-05-12T14:23:00",
                "description": "",
                "roster_data": {"characters": [], "book_hash": "abc"},
            }),
            encoding="utf-8",
        )
        return p

    # ------------------------------------------------------------------

    def test_empty_dir_returns_empty(self, setup):
        from kentui.cli.add import _find_all_caches

        book_path, cache_dir = setup
        result = _find_all_caches(book_path)
        assert result == []

    def test_roster_only(self, setup):
        from kenkui.nlp import book_hash
        from kentui.cli.add import _find_all_caches

        book_path, cache_dir = setup
        h = book_hash(book_path)
        self._make_roster_file(cache_dir, h)

        result = _find_all_caches(book_path)
        assert len(result) == 1
        assert result[0][0] == "roster"
        _, meta = result[0]
        assert meta.method == "llm"
        # Confirm no attribution entries
        assert all(e[0] == "roster" for e in result)

    def test_attribution_only(self, setup):
        from kenkui.nlp import book_hash
        from kentui.cli.add import _find_all_caches

        book_path, cache_dir = setup
        h = book_hash(book_path)
        (cache_dir / f"{h}.json").write_text(json.dumps({"characters": []}), encoding="utf-8")

        result = _find_all_caches(book_path)
        assert len(result) == 1
        kind, path, provider, model, mtime_str = result[0]
        assert kind == "attribution"
        assert provider == "ollama"
        assert model == ""
        assert path.name == f"{h}.json"

    def test_mixed_both_groups(self, setup):
        from kenkui.nlp import book_hash
        from kentui.cli.add import _find_all_caches

        book_path, cache_dir = setup
        h = book_hash(book_path)
        self._make_roster_file(cache_dir, h)
        (cache_dir / f"{h}.json").write_text(json.dumps({"characters": []}), encoding="utf-8")

        result = _find_all_caches(book_path)
        assert len(result) == 2
        assert result[0][0] == "roster"
        assert result[1][0] == "attribution"

    def test_excludes_roster_files_from_attribution(self, setup):
        from kenkui.nlp import book_hash
        from kentui.cli.add import _find_all_caches

        book_path, cache_dir = setup
        h = book_hash(book_path)
        self._make_roster_file(cache_dir, h)
        # Plain attribution file — should appear as attribution entry
        (cache_dir / f"{h}.json").write_text(json.dumps({"characters": []}), encoding="utf-8")

        result = _find_all_caches(book_path)
        attribution_entries = [e for e in result if e[0] == "attribution"]
        assert len(attribution_entries) == 1
        assert attribution_entries[0][1].name == f"{h}.json"

    def test_excludes_chunk_files(self, setup):
        from kenkui.nlp import book_hash
        from kentui.cli.add import _find_all_caches

        book_path, cache_dir = setup
        h = book_hash(book_path)
        (cache_dir / f"{h}-chunk-0.json").write_text(json.dumps({}), encoding="utf-8")

        result = _find_all_caches(book_path)
        attribution_entries = [e for e in result if e[0] == "attribution"]
        assert attribution_entries == []

    def test_attribution_provider_inferred(self, setup):
        from kenkui.nlp import book_hash
        from kentui.cli.add import _find_all_caches

        book_path, cache_dir = setup
        h = book_hash(book_path)
        (cache_dir / f"{h}-anthropic.json").write_text(json.dumps({}), encoding="utf-8")

        result = _find_all_caches(book_path)
        assert len(result) == 1
        kind, path, provider, model, mtime_str = result[0]
        assert kind == "attribution"
        assert provider == "anthropic"
        assert model == ""

    def test_attribution_sorted_newest_first(self, setup):
        import os
        import time as _time
        from kenkui.nlp import book_hash
        from kentui.cli.add import _find_all_caches

        book_path, cache_dir = setup
        h = book_hash(book_path)

        old_file = cache_dir / f"{h}.json"          # will map to "ollama"
        new_file = cache_dir / f"{h}-anthropic.json"  # will map to "anthropic"

        old_file.write_text(json.dumps({"characters": [], "chapters": [], "book_hash": h}), encoding="utf-8")
        new_file.write_text(json.dumps({"characters": [], "chapters": [], "book_hash": h}), encoding="utf-8")

        now = _time.time()
        os.utime(old_file, (now - 3600, now - 3600))  # 1 hour ago
        os.utime(new_file, (now, now))                  # now

        result = _find_all_caches(book_path)
        attr_entries = [e for e in result if e[0] == "attribution"]
        assert len(attr_entries) == 2
        assert attr_entries[0][2] == "anthropic"  # newer file first
        assert attr_entries[0][3] == ""
        assert attr_entries[1][2] == "ollama"     # older file second
        assert attr_entries[1][3] == ""

    def test_missing_dir_returns_empty(self, tmp_path, monkeypatch):
        import kenkui.nlp

        # Point CONFIG_DIR to a subdir so nlp_cache won't exist
        monkeypatch.setattr(kenkui.nlp, "CONFIG_DIR", tmp_path)

        book_path = tmp_path / "book.epub"
        book_path.write_bytes(b"PK\x03\x04fake epub content")
        # nlp_cache dir is NOT created

        from kentui.cli.add import _find_all_caches

        result = _find_all_caches(book_path)
        assert result == []


# ---------------------------------------------------------------------------
# TestPromptRestoreFromCache
# ---------------------------------------------------------------------------


class TestPromptRestoreFromCache:
    """Tests for _prompt_restore_from_cache(book_path)."""

    @pytest.fixture()
    def book_path(self, tmp_path):
        p = tmp_path / "book.epub"
        p.write_bytes(b"PK\x03\x04fake epub content")
        return p

    def _make_roster_entry(self) -> tuple:
        mock_meta = MagicMock()
        mock_meta.method = "llm"
        mock_meta.provider = "ollama"
        mock_meta.model = "llama3.2"
        mock_meta.created_at = "2026-05-12T14:23:00"
        return ("roster", mock_meta)

    def _make_attribution_entry(
        self,
        path: Path = Path("/tmp/x.json"),
        provider: str = "ollama",
        model: str = "",
    ) -> tuple:
        return ("attribution", path, provider, model, "2026-05-12 14:23")

    # ------------------------------------------------------------------

    def test_no_caches_returns_none(self, book_path, monkeypatch):
        monkeypatch.setattr("kentui.cli.job_execution._find_all_caches", lambda _: [])
        wizard_called = []
        monkeypatch.setattr("kentui.cli.job_execution._wizard_execute", lambda p: wizard_called.append(p) or None)

        from kentui.cli.add import _prompt_restore_from_cache

        result = _prompt_restore_from_cache(book_path)
        assert result.kind == "none"
        assert wizard_called == [], "_wizard_execute should not be called when there are no caches"

    def test_run_fresh_returns_none(self, book_path, monkeypatch):
        roster_entry = self._make_roster_entry()
        monkeypatch.setattr("kentui.cli.job_execution._find_all_caches", lambda _: [roster_entry])
        monkeypatch.setattr("kentui.cli.job_execution._wizard_execute", lambda _: None)

        from kentui.cli.add import _prompt_restore_from_cache

        result = _prompt_restore_from_cache(book_path)
        assert result.kind == "fresh"

    def test_roster_selection_returns_roster_tuple(self, book_path, monkeypatch):
        mock_meta = MagicMock()
        mock_meta.method = "llm"
        mock_meta.provider = "ollama"
        mock_meta.model = "llama3.2"
        mock_meta.created_at = "2026-05-12T14:23:00"
        fast_scan = MagicMock(characters=[])
        mock_meta.load.return_value = fast_scan

        roster_entry = ("roster", mock_meta)
        monkeypatch.setattr("kentui.cli.job_execution._find_all_caches", lambda _: [roster_entry])
        monkeypatch.setattr("kentui.cli.job_execution._wizard_execute", lambda _: roster_entry)

        from kentui.cli.add import _prompt_restore_from_cache

        result = _prompt_restore_from_cache(book_path)
        assert result.kind == "roster"
        assert result.result is fast_scan
        assert result.cache_path is None

    def test_attribution_selection_returns_attribution_tuple(self, book_path, monkeypatch, tmp_path):
        attr_path = tmp_path / "x.json"
        attr_entry = self._make_attribution_entry(path=attr_path, provider="ollama")
        monkeypatch.setattr("kentui.cli.job_execution._find_all_caches", lambda _: [attr_entry])
        monkeypatch.setattr("kentui.cli.job_execution._wizard_execute", lambda _: attr_entry)

        mock_nlp_result = MagicMock()
        monkeypatch.setattr(
            "kentui.kenkui_api.get_cached_nlp_result",
            lambda book_path, provider=None, model=None: mock_nlp_result,
        )

        from kentui.cli.add import _prompt_restore_from_cache

        result = _prompt_restore_from_cache(book_path)
        assert result.kind == "attribution"
        assert result.result is mock_nlp_result
        assert result.cache_path is attr_path

    def test_attribution_restore_can_be_disabled_while_roster_remains_available(
        self, book_path, monkeypatch, tmp_path
    ):
        roster_entry = self._make_roster_entry()
        attr_entry = self._make_attribution_entry(path=tmp_path / "x.json")
        roster_entry[1].load.return_value = MagicMock(characters=[])

        monkeypatch.setattr(
            "kentui.cli.job_execution._find_all_caches",
            lambda _: [roster_entry, attr_entry],
        )

        selected_choices = {}

        def fake_select(**kwargs):
            selected_choices["choices"] = kwargs["choices"]
            return object()

        monkeypatch.setattr("InquirerPy.inquirer.select", fake_select)
        monkeypatch.setattr("kentui.cli.job_execution._wizard_execute", lambda _: roster_entry)

        from kentui.cli.add import _prompt_restore_from_cache

        result = _prompt_restore_from_cache(book_path, allow_attribution_restore=False)

        assert result.kind == "roster"
        choice_values = [
            choice.get("value")
            for choice in selected_choices["choices"]
            if isinstance(choice, dict)
        ]
        assert roster_entry in choice_values
        assert attr_entry not in choice_values

    def test_roster_load_error_returns_none(self, book_path, monkeypatch):
        mock_meta = MagicMock()
        mock_meta.method = "llm"
        mock_meta.provider = "ollama"
        mock_meta.model = "llama3.2"
        mock_meta.created_at = "2026-05-12T14:23:00"
        mock_meta.load.side_effect = ValueError("corrupt")

        roster_entry = ("roster", mock_meta)
        monkeypatch.setattr("kentui.cli.job_execution._find_all_caches", lambda _: [roster_entry])
        monkeypatch.setattr("kentui.cli.job_execution._wizard_execute", lambda _: roster_entry)

        from kentui.cli.add import _prompt_restore_from_cache

        result = _prompt_restore_from_cache(book_path)
        assert result.kind == "fresh"

    def test_attribution_not_found_returns_none(self, book_path, monkeypatch, tmp_path):
        attr_path = tmp_path / "x.json"
        attr_entry = self._make_attribution_entry(path=attr_path)
        monkeypatch.setattr("kentui.cli.job_execution._find_all_caches", lambda _: [attr_entry])
        monkeypatch.setattr("kentui.cli.job_execution._wizard_execute", lambda _: attr_entry)

        monkeypatch.setattr(
            "kentui.kenkui_api.get_cached_nlp_result",
            lambda book_path, provider=None, model=None: None,
        )

        from kentui.cli.add import _prompt_restore_from_cache

        result = _prompt_restore_from_cache(book_path)
        assert result.kind == "fresh"

    def test_attribution_load_exception_returns_none(self, book_path, monkeypatch, tmp_path):
        from unittest.mock import MagicMock

        attr_path = tmp_path / "x.json"
        attr_entry = self._make_attribution_entry(path=attr_path)
        monkeypatch.setattr("kentui.cli.job_execution._find_all_caches", lambda _: [attr_entry])
        monkeypatch.setattr("kentui.cli.job_execution._wizard_execute", lambda _: attr_entry)

        mock_get = MagicMock(side_effect=RuntimeError("disk error"))
        monkeypatch.setattr("kentui.kenkui_api.get_cached_nlp_result", mock_get)

        from kentui.cli.add import _prompt_restore_from_cache

        result = _prompt_restore_from_cache(book_path)
        assert result.kind == "fresh"


# ---------------------------------------------------------------------------
# TestPrepareMultiVoiceRestore
# ---------------------------------------------------------------------------


class TestPrepareMultiVoiceRestore:
    """Integration tests for _prepare_multi_voice cache-restore branching."""

    @pytest.fixture()
    def job_kwargs(self):
        return {
            "voice": "alba",
            "job_nlp_provider": "ollama",
            "job_nlp_model": "llama3.2",
            "job_character_discovery_method": "auto",
            "job_attribution_provider": "ollama",
            "job_attribution_model": "llama3.2",
            "voice_assignment_mode": "advanced",
        }

    @pytest.fixture()
    def app_config(self):
        cfg = MagicMock()
        cfg.nlp_provider = "ollama"
        cfg.nlp_model = "llama3.2"
        return cfg

    @pytest.fixture()
    def book_path(self, tmp_path):
        p = tmp_path / "book.epub"
        p.write_bytes(b"PK\x03\x04fake epub content")
        return p

    def test_attribution_restored_skips_both_nlp_steps(
        self, job_kwargs, book_path, app_config, monkeypatch
    ):
        mock_nlp_result = MagicMock()
        cache_path = Path("/tmp/cache.json")

        from kentui.cli.add import CacheRestoreDecision

        monkeypatch.setattr(
            "kentui.cli.job_execution._prompt_restore_from_cache",
            lambda *a, **kw: CacheRestoreDecision("attribution", mock_nlp_result, cache_path),
        )
        monkeypatch.setattr(
            "kentui.cli.job_execution._prompt_multivoice_character_voices",
            lambda result, narrator_voice, excluded_voices=None, **kw: {"Alice": "cosette"},
        )
        monkeypatch.setattr(
            "kentui.cli.job_execution._run_fast_scan",
            lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not be called")),
        )
        monkeypatch.setattr(
            "kentui.cli.job_execution._run_full_analysis",
            lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not be called")),
        )
        monkeypatch.setattr(
            "kentui.cli.job_execution._run_attribution_only",
            lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not be called")),
        )

        from kentui.cli.add import _prepare_multi_voice

        result = _prepare_multi_voice(job_kwargs, book_path, app_config)

        assert result["speaker_voices"] == {"Alice": "cosette"}
        assert result["annotated_chapters_path"] == "/tmp/cache.json"

    def test_roster_restored_skips_scan_runs_attribution(
        self, job_kwargs, book_path, app_config, tmp_path, monkeypatch
    ):
        mock_roster_result = MagicMock()
        mock_roster = object()
        mock_roster_result.roster = mock_roster

        from kentui.cli.add import CacheRestoreDecision

        monkeypatch.setattr(
            "kentui.cli.job_execution._prompt_restore_from_cache",
            lambda *a, **kw: CacheRestoreDecision("roster", mock_roster_result),
        )
        monkeypatch.setattr(
            "kentui.cli.job_execution._prompt_multivoice_character_voices",
            lambda result, narrator_voice, excluded_voices=None, **kw: {"Bob": "jean"},
        )
        monkeypatch.setattr(
            "kentui.cli.job_execution._run_fast_scan",
            lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not be called")),
        )

        mock_cache = tmp_path / "attr_cache.json"
        mock_cache.write_text("{}")
        mock_run_attribution = MagicMock(return_value=(MagicMock(), mock_cache))
        monkeypatch.setattr(
            "kentui.cli.job_execution._run_attribution_only",
            mock_run_attribution,
        )
        monkeypatch.setattr(
            "kentui.cli.job_execution._run_full_analysis",
            lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not be called")),
        )

        from kentui.cli.add import _prepare_multi_voice

        result = _prepare_multi_voice(job_kwargs, book_path, app_config)

        assert result["speaker_voices"] == {"Bob": "jean"}
        assert result["annotated_chapters_path"] == str(mock_cache)
        mock_run_attribution.assert_called_once()
        assert mock_run_attribution.call_args.args[1] is mock_roster

    def test_no_cache_runs_scan_then_attribution_only(
        self, job_kwargs, book_path, app_config, tmp_path, monkeypatch
    ):
        from kentui.cli.add import CacheRestoreDecision

        monkeypatch.setattr(
            "kentui.cli.job_execution._prompt_restore_from_cache",
            lambda *a, **kw: CacheRestoreDecision("none"),
        )

        mock_scan = MagicMock()
        mock_scan.characters = []
        mock_scan.roster = object()
        mock_attributed = MagicMock()
        mock_attributed.characters = [
            MagicMock(character_id="Alice", quote_count=12),
        ]
        mock_cache = tmp_path / "attr_cache.json"
        mock_cache.write_text("{}")
        assignment_sources = []

        monkeypatch.setattr(
            "kentui.cli.job_execution._run_fast_scan",
            lambda *a, **kw: mock_scan,
        )
        monkeypatch.setattr(
            "kentui.cli.job_execution._prompt_multivoice_character_voices",
            lambda result, narrator_voice, excluded_voices=None, **kw: (
                assignment_sources.append(result) or {"Alice": "cosette"}
            ),
        )
        monkeypatch.setattr(
            "kentui.cli.job_execution._run_attribution_only",
            lambda *a, **kw: (mock_attributed, mock_cache),
        )
        monkeypatch.setattr(
            "kentui.cli.job_execution._run_full_analysis",
            lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not be called")),
        )

        from kentui.cli.add import _prepare_multi_voice

        result = _prepare_multi_voice(job_kwargs, book_path, app_config)

        assert result["speaker_voices"] == {"Alice": "cosette"}
        assert result["annotated_chapters_path"] == str(mock_cache)
        assert assignment_sources == [mock_attributed]

    def test_no_cache_passes_use_cache_false_to_fast_scan(
        self, job_kwargs, book_path, app_config, tmp_path, monkeypatch
    ):
        from kentui.cli.add import CacheRestoreDecision

        monkeypatch.setattr(
            "kentui.cli.job_execution._prompt_restore_from_cache",
            lambda *a, **kw: CacheRestoreDecision("none"),
        )

        mock_run_fast = MagicMock(return_value=MagicMock(characters=[], roster=object()))
        monkeypatch.setattr(
            "kentui.cli.job_execution._run_fast_scan",
            mock_run_fast,
        )
        monkeypatch.setattr(
            "kentui.cli.job_execution._prompt_multivoice_character_voices",
            lambda result, narrator_voice, excluded_voices=None, **kw: {"Alice": "cosette"},
        )
        mock_cache = tmp_path / "attr_cache.json"
        mock_cache.write_text("{}")
        monkeypatch.setattr(
            "kentui.cli.job_execution._run_attribution_only",
            lambda *a, **kw: (MagicMock(), mock_cache),
        )

        from kentui.cli.add import _prepare_multi_voice

        _prepare_multi_voice(job_kwargs, book_path, app_config)

        mock_run_fast.assert_called_once()
        assert mock_run_fast.call_args.kwargs.get("use_cache") is False

    def test_selected_provider_and_model_pass_to_scan_and_attribution(
        self, job_kwargs, book_path, app_config, tmp_path, monkeypatch
    ):
        from kentui.cli.add import CacheRestoreDecision

        job_kwargs = {
            **job_kwargs,
            "job_character_discovery_method": "booknlp",
            "job_nlp_provider": "litellm",
            "job_nlp_model": "gpt-4.1-mini",
            "job_openrouter_discovery_concurrency": 13,
            "job_attribution_provider": "anthropic",
            "job_attribution_model": "claude-sonnet-4",
            "job_openrouter_attribution_concurrency": 11,
            "job_attribution_max_quotes_per_call": 20,
            "job_attribution_review_confidence": True,
            "job_attribution_review_model": "reviewer",
        }
        monkeypatch.setattr(
            "kentui.cli.job_execution._prompt_restore_from_cache",
            lambda *a, **kw: CacheRestoreDecision("none"),
        )

        mock_scan = MagicMock(characters=[], roster=object())
        mock_run_fast = MagicMock(return_value=mock_scan)
        mock_cache = tmp_path / "attr_cache.json"
        mock_cache.write_text("{}")
        mock_run_attribution = MagicMock(return_value=(MagicMock(), mock_cache))

        monkeypatch.setattr("kentui.cli.job_execution._run_fast_scan", mock_run_fast)
        monkeypatch.setattr(
            "kentui.cli.job_execution._prompt_multivoice_character_voices",
            lambda result, narrator_voice, excluded_voices=None, **kw: {"Alice": "cosette"},
        )
        monkeypatch.setattr("kentui.cli.job_execution._run_attribution_only", mock_run_attribution)

        from kentui.cli.add import _prepare_multi_voice

        _prepare_multi_voice(job_kwargs, book_path, app_config)

        assert mock_run_fast.call_args.kwargs["nlp_provider"] == "litellm"
        assert mock_run_fast.call_args.kwargs["discovery_method"] == "booknlp"
        assert mock_run_fast.call_args.kwargs["openrouter_discovery_concurrency"] == 13
        assert mock_run_attribution.call_args.args[3] == "gpt-4.1-mini"
        assert mock_run_attribution.call_args.kwargs["nlp_provider"] == "litellm"
        assert mock_run_attribution.call_args.kwargs["attribution_provider"] == "anthropic"
        assert mock_run_attribution.call_args.kwargs["attribution_model"] == "claude-sonnet-4"
        assert mock_run_attribution.call_args.kwargs["openrouter_attribution_concurrency"] == 11
        assert mock_run_attribution.call_args.kwargs["attribution_max_quotes_per_call"] == 20
        assert mock_run_attribution.call_args.kwargs["attribution_review_confidence"] is True
        assert mock_run_attribution.call_args.kwargs["review_model"] == "reviewer"

    def test_advanced_attribution_settings_disable_attribution_restore_only(
        self, job_kwargs, book_path, app_config, tmp_path, monkeypatch
    ):
        from kentui.cli.add import CacheRestoreDecision

        job_kwargs = {
            **job_kwargs,
            "job_attribution_review_model": "reviewer",
        }
        restore_calls = []

        def fake_restore(*args, **kwargs):
            restore_calls.append(kwargs)
            return CacheRestoreDecision("roster", MagicMock(characters=[], roster=object()))

        monkeypatch.setattr("kentui.cli.job_execution._prompt_restore_from_cache", fake_restore)
        monkeypatch.setattr(
            "kentui.cli.job_execution._prompt_multivoice_character_voices",
            lambda result, narrator_voice, excluded_voices=None, **kw: {"Alice": "cosette"},
        )
        mock_cache = tmp_path / "attr_cache.json"
        mock_cache.write_text("{}")
        monkeypatch.setattr(
            "kentui.cli.job_execution._run_attribution_only",
            MagicMock(return_value=(MagicMock(), mock_cache)),
        )

        from kentui.cli.add import _prepare_multi_voice

        result = _prepare_multi_voice(job_kwargs, book_path, app_config)

        assert result["annotated_chapters_path"] == str(mock_cache)
        assert restore_calls == [{"allow_attribution_restore": False}]

    def test_run_fresh_disables_later_full_analysis_cache_read(
        self, job_kwargs, book_path, app_config, tmp_path, monkeypatch
    ):
        from kentui.cli.add import CacheRestoreDecision

        monkeypatch.setattr(
            "kentui.cli.job_execution._prompt_restore_from_cache",
            lambda *a, **kw: CacheRestoreDecision("fresh"),
        )
        monkeypatch.setattr(
            "kentui.cli.job_execution._run_fast_scan",
            MagicMock(return_value=MagicMock(characters=[], roster=None)),
        )
        monkeypatch.setattr(
            "kentui.cli.job_execution._prompt_multivoice_character_voices",
            lambda result, narrator_voice, excluded_voices=None, **kw: {"Alice": "cosette"},
        )
        mock_cache = tmp_path / "attr_cache.json"
        mock_cache.write_text("{}")
        mock_run_full = MagicMock(return_value=(MagicMock(), mock_cache))
        monkeypatch.setattr("kentui.cli.job_execution._run_full_analysis", mock_run_full)

        from kentui.cli.add import _prepare_multi_voice

        _prepare_multi_voice(job_kwargs, book_path, app_config)

        assert mock_run_full.call_args.kwargs["use_cache"] is False

    def test_assignment_mode_prompt_happens_before_scan(
        self, job_kwargs, book_path, app_config, tmp_path, monkeypatch
    ):
        _ensure_inquirerpy_stub()
        job_kwargs = {k: v for k, v in job_kwargs.items() if k != "voice_assignment_mode"}
        events = []

        class _Prompt:
            def execute(self):
                events.append("mode_prompt")
                return "advanced"

        import InquirerPy

        monkeypatch.setattr(InquirerPy.inquirer, "select", lambda **kw: _Prompt())
        from kentui.cli.add import CacheRestoreDecision

        monkeypatch.setattr("kentui.cli.job_execution._prompt_restore_from_cache", lambda *a, **kw: CacheRestoreDecision("none"))

        def fake_scan(*args, **kwargs):
            events.append("scan")
            return MagicMock(characters=[], roster=object())

        monkeypatch.setattr("kentui.cli.job_execution._run_fast_scan", fake_scan)
        monkeypatch.setattr(
            "kentui.cli.job_execution._prompt_multivoice_character_voices",
            lambda result, narrator_voice, excluded_voices=None, **kw: {"Alice": "cosette"},
        )
        mock_cache = tmp_path / "attr_cache.json"
        mock_cache.write_text("{}")
        monkeypatch.setattr(
            "kentui.cli.job_execution._run_attribution_only",
            lambda *a, **kw: (MagicMock(), mock_cache),
        )

        from kentui.cli.add import _prepare_multi_voice

        _prepare_multi_voice(job_kwargs, book_path, app_config)

        assert events[:2] == ["mode_prompt", "scan"]


def test_advanced_voice_assignment_returns_without_confirmation(monkeypatch):
    from kentui import kenkui_api
    from kentui.cli.add import _prompt_multivoice_character_voices

    character = SimpleNamespace(character_id="alice", display_name="Alice")
    scan_result = SimpleNamespace(characters=[character])

    monkeypatch.setattr("kentui.cli.voice_selection._check_hf_auth", lambda voice: None)
    monkeypatch.setattr(
        "kentui.cli.voice_selection._auto_assign_voices",
        lambda characters, narrator_voice, excluded_voices=None: ({"alice": "cosette"}, []),
    )
    monkeypatch.setattr(
        kenkui_api,
        "merge_speaker_voices",
        lambda speaker_voices, inherited_voices: speaker_voices,
    )
    monkeypatch.setattr(
        "kentui.cli.voice_selection._wizard_execute",
        lambda prompt: (_ for _ in ()).throw(AssertionError("confirmation prompt should not run")),
    )

    assert _prompt_multivoice_character_voices(scan_result, "alba", mode="advanced") == {
        "alice": "cosette"
    }
