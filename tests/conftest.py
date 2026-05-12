"""Shared fixtures for kentui tests."""

from __future__ import annotations

import pytest
from pathlib import Path
from unittest.mock import MagicMock


@pytest.fixture()
def default_app_config():
    """Return a real AppConfig with default values."""
    from kenkui.models import AppConfig
    return AppConfig()


@pytest.fixture()
def fake_epub(tmp_path) -> Path:
    """Create a minimal fake ebook file."""
    p = tmp_path / "book.epub"
    p.write_bytes(b"PK\x03\x04fake epub content")
    return p
