"""Tests for the kentui CLI entry point (help, version, subcommands)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).parent.parent
_SRC_DIR = _PROJECT_ROOT / "src"


def _run(*args, **kwargs) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{_SRC_DIR}:{existing}" if existing else str(_SRC_DIR)
    return subprocess.run(
        [sys.executable, "-m", "kentui", *args],
        capture_output=True, text=True,
        env=env,
        cwd=str(_PROJECT_ROOT),
        **kwargs,
    )


class TestHelpAndVersion:
    def test_help_exits_0(self):
        r = _run("--help")
        assert r.returncode == 0
        assert "kentui" in r.stdout.lower()

    def test_help_shows_key_flags(self):
        r = _run("--help")
        for flag in ("--config", "--output", "--verbose"):
            assert flag in r.stdout, f"{flag} missing from --help"

    def test_version_exits_0(self):
        r = _run("--version")
        assert r.returncode == 0
        combined = r.stdout + r.stderr
        assert "kentui" in combined.lower()

    def test_subcommands_shown_in_help(self):
        r = _run("--help")
        for cmd in ("config", "system"):
            assert cmd in r.stdout, f"Sub-command '{cmd}' missing from --help"

    def test_removed_subcommands_not_shown_in_help(self):
        r = _run("--help")
        for cmd in ("add", "discover", "parse", "attribute", "generate"):
            assert cmd not in r.stdout, f"Removed sub-command '{cmd}' shown in --help"

    def test_config_help_exits_0(self):
        r = _run("config", "--help")
        assert r.returncode == 0

    def test_config_help_shows_set_flag(self):
        r = _run("config", "--help")
        assert r.returncode == 0
        assert "--set" in r.stdout

    def test_system_help_exits_0(self):
        r = _run("system", "--help")
        assert r.returncode == 0

    def test_removed_subcommands_fail_cleanly(self):
        for cmd in ("add", "cache", "discover", "parse", "attribute", "generate"):
            r = _run(cmd, "--help")
            assert r.returncode == 2
            assert "invalid choice" in r.stderr

    def test_non_conversion_commands_do_not_ensure_voices(self, monkeypatch):
        import sys
        from unittest.mock import patch
        import kentui.__main__ as main

        calls = []
        monkeypatch.setattr(main, "_ensure_voices", lambda: calls.append("ensure"))

        for argv in (
            ["kentui", "--help"],
            ["kentui", "--version"],
            ["kentui", "config", "--help"],
            ["kentui", "system", "--help"],
        ):
            with patch.object(sys, "argv", argv):
                try:
                    main.main()
                except SystemExit:
                    pass

        assert calls == []


class TestEbookExtensions:
    def test_ebook_extension_set(self):
        from kentui import kenkui_api

        ebook_extensions = kenkui_api.supported_ebook_extensions()
        assert ".epub" in ebook_extensions
        assert ".mobi" in ebook_extensions
        assert ".pdf" in ebook_extensions

    def test_bare_epub_detected_as_book_invocation(self):
        import sys
        from unittest.mock import patch
        from kentui.__main__ import _is_bare_book_invocation

        with patch.object(sys, "argv", ["kentui", "book.epub"]):
            assert _is_bare_book_invocation() is True

    def test_bare_pdf_detected_as_book_invocation(self):
        import sys
        from unittest.mock import patch
        from kentui.__main__ import _is_bare_book_invocation

        with patch.object(sys, "argv", ["kentui", "book.pdf"]):
            assert _is_bare_book_invocation() is True

    def test_bare_epub_detected_after_config_flag(self):
        import sys
        from unittest.mock import patch
        from kentui.__main__ import _is_bare_book_invocation

        with patch.object(sys, "argv", ["kentui", "-c", "fast", "book.epub"]):
            assert _is_bare_book_invocation() is True

    def test_bare_pdf_detected_after_config_flag(self):
        import sys
        from unittest.mock import patch
        from kentui.__main__ import _is_bare_book_invocation

        with patch.object(sys, "argv", ["kentui", "-c", "fast", "book.pdf"]):
            assert _is_bare_book_invocation() is True

    def test_subcommand_not_detected_as_book_invocation(self):
        import sys
        from unittest.mock import patch
        from kentui.__main__ import _is_bare_book_invocation

        with patch.object(sys, "argv", ["kentui", "add", "book.epub"]):
            assert _is_bare_book_invocation() is False

    def test_txt_file_detected_as_book_invocation(self):
        import sys
        from unittest.mock import patch
        from kentui.__main__ import _is_bare_book_invocation

        with patch.object(sys, "argv", ["kentui", "notes.txt"]):
            assert _is_bare_book_invocation() is True


def test_main_logging_uses_rich_handler(monkeypatch):
    """main() must configure a RichHandler, not a plain StreamHandler."""
    import logging
    import sys
    from unittest.mock import patch

    # Reset root logger handlers before test
    root = logging.getLogger()
    for h in list(root.handlers):
        root.removeHandler(h)

    monkeypatch.setattr(sys, "argv", ["kentui", "--help"])
    with patch("sys.exit"):
        try:
            from kentui.__main__ import main
            main()
        except (SystemExit, Exception):
            pass

    from rich.logging import RichHandler
    rich_handlers = [h for h in logging.getLogger().handlers if isinstance(h, RichHandler)]
    assert rich_handlers, "Expected at least one RichHandler on root logger after main()"


def test_main_captures_warnings_into_logging():
    import subprocess
    import textwrap

    script = textwrap.dedent(
        f"""
        import logging
        import sys
        import warnings

        sys.path.insert(0, {str(_SRC_DIR)!r})

        import kentui.__main__ as main
        from kentui import kenkui_api
        from kentui.cli import config

        class Capture(logging.Handler):
            def emit(self, record):
                print(f"{{record.name}}:{{record.getMessage()}}")

        root = logging.getLogger()
        root.handlers[:] = [Capture()]
        root.setLevel(logging.WARNING)

        kenkui_api.setup_logging = lambda name="tui": None
        config.cmd_config = lambda args: (warnings.warn("startup warning", UserWarning), 0)[1]
        sys.argv = ["kentui", "config"]

        main.main()
        """
    )

    r = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        cwd=str(_PROJECT_ROOT),
    )

    assert r.returncode == 0
    combined = r.stdout + r.stderr
    assert "py.warnings" in combined
    assert "startup warning" in combined


def test_main_suppresses_pydub_syntaxwarning():
    import subprocess
    import textwrap

    script = textwrap.dedent(
        f"""
        import sys
        import warnings

        sys.path.insert(0, {str(_SRC_DIR)!r})

        import kentui.__main__  # noqa: F401

        warnings.warn_explicit(
            "invalid escape sequence '\\\\('",
            SyntaxWarning,
            "/fake/site-packages/pydub/utils.py",
            300,
            module="pydub.utils",
        )
        """
    )

    r = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        cwd=str(_PROJECT_ROOT),
    )

    assert r.returncode == 0
    assert "invalid escape sequence" not in (r.stderr + r.stdout)


class TestSharedConsole:
    def test_shared_console_is_singleton(self):
        """All imports of kentui.console.console return the same object."""
        from kentui.console import console as c1
        from kentui.console import console as c2
        assert c1 is c2

    def test_shared_console_writes_to_stderr(self):
        """Shared console targets stderr so it doesn't pollute stdout pipelines."""
        from rich.console import Console
        from kentui.console import console
        assert isinstance(console, Console)
        # Console with stderr=True should target stderr, not stdout
        assert console.file is not sys.stdout
