from __future__ import annotations

import ast
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock


def test_production_code_imports_kenkui_only_from_adapter():
    src_root = Path(__file__).resolve().parents[1] / "src" / "kentui"
    offenders: list[str] = []

    for path in src_root.rglob("*.py"):
        rel = path.relative_to(src_root)
        if rel.as_posix() == "kenkui_api.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "kenkui" or alias.name.startswith("kenkui."):
                        offenders.append(f"{rel}:{node.lineno}:import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if module == "kenkui" or module.startswith("kenkui."):
                    offenders.append(f"{rel}:{node.lineno}:from {module}")

    assert offenders == []


def test_generate_builds_complete_processing_config(tmp_path, monkeypatch):
    from kentui.cli import steps
    from kentui import kenkui_api

    book = tmp_path / "book.epub"
    book.write_bytes(b"fake")
    app_config = kenkui_api.AppConfig(default_voice="alba", workers=2)
    captured = {}

    monkeypatch.setattr(kenkui_api, "load_config", lambda path: app_config)

    def fake_run_job(config, progress_callback=None):
        captured["config"] = config
        return True

    monkeypatch.setattr(kenkui_api, "run_job", fake_run_job)

    assert steps._cmd_generate(book, None, None) == 0
    cfg = captured["config"]
    assert cfg.pause_line_ms == app_config.pause_line_ms
    assert cfg.pause_chapter_ms == app_config.pause_chapter_ms
    assert cfg.keep_temp == app_config.keep_temp
    assert cfg.chapter_filters[0].value == app_config.default_chapter_preset


def test_check_hf_auth_uses_dataclass_status(monkeypatch):
    from kentui.cli import add, voice_selection
    from kentui import kenkui_api

    monkeypatch.setitem(
        sys.modules,
        "InquirerPy",
        SimpleNamespace(inquirer=SimpleNamespace(secret=lambda **kwargs: object())),
    )
    monkeypatch.setattr(voice_selection, "_wizard_execute", lambda prompt: "hf_token")
    monkeypatch.setattr(kenkui_api, "is_custom_voice", lambda voice: True)
    monkeypatch.setattr(
        kenkui_api,
        "get_huggingface_status",
        lambda: SimpleNamespace(authenticated=True),
    )
    auth = MagicMock()
    monkeypatch.setattr(kenkui_api, "authenticate_huggingface", auth)

    add._check_hf_auth("hf://voice")
    auth.assert_not_called()


def test_ensure_voices_uses_public_download(monkeypatch):
    import kentui.__main__ as main
    from kentui import kenkui_api

    calls = []
    monkeypatch.setattr(kenkui_api, "compiled_voices_available", lambda: False)
    monkeypatch.setattr(
        kenkui_api,
        "download_voice",
        lambda: calls.append("download") or SimpleNamespace(success=True, message="ok"),
    )

    main._ensure_voices()
    assert calls == ["download"]


def test_kenkui_api_reports_missing_upstream_export_lazily(monkeypatch):
    from kentui import kenkui_api

    monkeypatch.delitem(kenkui_api.__dict__, "parse_book", raising=False)
    monkeypatch.delattr(kenkui_api._kenkui, "parse_book")

    try:
        kenkui_api.parse_book
    except AttributeError as exc:
        message = str(exc)
    else:
        raise AssertionError("expected missing upstream export to raise AttributeError")

    assert "kenkui.parse_book" in message
    assert "compatible kenkui version" in message


def test_supported_ebook_extensions_match_upstream_registry():
    from kentui import kenkui_api
    from kenkui.readers import Registry

    assert kenkui_api.supported_ebook_extensions() == frozenset(Registry.supported_extensions())
    assert ".pdf" in kenkui_api.supported_ebook_extensions()


def test_generate_uses_shared_processing_config_builder(tmp_path, monkeypatch):
    from kentui.cli import steps
    from kentui.cli import job_config
    from kentui import kenkui_api

    book = tmp_path / "book.epub"
    book.write_bytes(b"fake")
    app_config = kenkui_api.AppConfig(default_voice="alba")
    captured = {}

    monkeypatch.setattr(kenkui_api, "load_config", lambda path: app_config)
    monkeypatch.setattr(kenkui_api, "run_job", lambda config, progress_callback=None: True)

    def fake_builder(job_kwargs, app_config_arg):
        captured["job_kwargs"] = job_kwargs
        captured["app_config"] = app_config_arg
        return SimpleNamespace(output_path=tmp_path)

    monkeypatch.setattr(job_config, "build_processing_config", fake_builder)

    assert steps._cmd_generate(book, None, None) == 0
    assert captured["app_config"] is app_config
    assert captured["job_kwargs"]["ebook_path"] == str(book)
    assert captured["job_kwargs"]["chapter_selection"]["preset"] == "content-only"


def test_generate_uses_configured_default_output_dir(tmp_path, monkeypatch):
    from kentui.cli import steps
    from kentui.cli import job_config
    from kentui import kenkui_api

    book = tmp_path / "book.epub"
    book.write_bytes(b"fake")
    output_dir = tmp_path / "configured-output"
    app_config = kenkui_api.AppConfig(default_voice="alba", default_output_dir=output_dir)
    captured = {}

    monkeypatch.setattr(kenkui_api, "load_config", lambda path: app_config)
    monkeypatch.setattr(kenkui_api, "run_job", lambda config, progress_callback=None: True)

    def fake_builder(job_kwargs, app_config_arg):
        captured["job_kwargs"] = job_kwargs
        return SimpleNamespace(output_path=tmp_path)

    monkeypatch.setattr(job_config, "build_processing_config", fake_builder)

    assert steps._cmd_generate(book, None, None) == 0
    assert captured["job_kwargs"]["output_path"] == str(output_dir)


def test_cmd_step_reports_missing_book_via_shared_console(tmp_path, monkeypatch):
    from kentui.cli import steps

    book = tmp_path / "missing.epub"
    calls = []
    monkeypatch.setattr(steps.console, "print", lambda *args, **kwargs: calls.append((args, kwargs)))

    args = SimpleNamespace(book=book, config=None, output=None)

    assert steps.cmd_step("parse", args) == 1
    assert calls
    assert "Error: file not found:" in str(calls[0][0][0])


def test_cmd_step_reports_unknown_step_via_shared_console(tmp_path, monkeypatch):
    from kentui.cli import steps

    book = tmp_path / "book.epub"
    book.write_bytes(b"fake")
    calls = []
    monkeypatch.setattr(steps.console, "print", lambda *args, **kwargs: calls.append((args, kwargs)))

    args = SimpleNamespace(book=book, config=None, output=None)

    assert steps.cmd_step("bogus", args) == 1
    assert calls
    assert "Unknown step: bogus" in str(calls[0][0][0])
