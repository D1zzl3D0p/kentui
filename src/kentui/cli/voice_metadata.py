"""Compatibility re-exports for kenkui voice catalog metadata helpers.

These formatting helpers now live in kenkui's ``voice_metadata`` module (public
API added for the next kenkui release, 2.3.0). They are re-exported here through
the ``kenkui_api`` boundary so existing kentui call sites keep a stable import
path while the duplicated logic is removed.
"""

from __future__ import annotations

from ..kenkui_api import (
    voice_excluded,
    voice_id,
    voice_label,
    voice_source,
    voice_source_group,
)

__all__ = [
    "voice_id",
    "voice_source",
    "voice_source_group",
    "voice_excluded",
    "voice_label",
]
