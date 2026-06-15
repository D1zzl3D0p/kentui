"""Shared Rich progress helpers for kentui CLI screens."""

from __future__ import annotations

from dataclasses import dataclass
from statistics import median
from typing import Any

from rich.progress import ProgressColumn, Task
from rich.text import Text


def format_eta_seconds(seconds: int | float | None) -> str:
    """Format an ETA value in seconds."""
    if seconds is None or seconds <= 0:
        return "--:--"

    total = int(seconds)
    hours = total // 3600
    minutes = (total % 3600) // 60
    secs = total % 60
    if hours:
        return f"{hours:d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


@dataclass
class _LiveStageState:
    timestamp: float
    completed_units: float


class KentuiEtaEstimator:
    """Estimate generation ETA from ProgressEvent facts and analytics history."""

    def __init__(self, records: list[Any] | None = None):
        if records is None:
            from .. import kenkui_api as kenkui

            try:
                records = kenkui.load_stage_records()
            except Exception:
                records = []
        self._records = records
        self._live_starts: dict[str, _LiveStageState] = {}

    def estimate(self, event: Any) -> float | None:
        """Return ETA seconds for a progress event, or None when unknown."""
        if event.status == "started":
            self._live_starts[event.stage] = _LiveStageState(
                timestamp=event.timestamp,
                completed_units=event.completed_units,
            )
            return self._historical_eta(event)

        if event.status == "completed":
            return None

        live_eta = self._live_eta(event)
        if live_eta is not None:
            return live_eta
        return self._historical_eta(event)

    def _live_eta(self, event: Any) -> float | None:
        if event.status != "advanced":
            return None
        if event.total_units <= 0 or event.completed_units <= 0:
            return None

        start = self._live_starts.get(event.stage)
        if start is None:
            start = _LiveStageState(timestamp=event.timestamp, completed_units=0.0)
            self._live_starts[event.stage] = start

        elapsed = event.timestamp - start.timestamp
        completed = event.completed_units - start.completed_units
        if elapsed <= 0 or completed <= 0:
            return None

        remaining = event.total_units - event.completed_units
        if remaining <= 0:
            return None

        rate = completed / elapsed
        if rate <= 0:
            return None
        return remaining / rate

    def _historical_eta(self, event: Any) -> float | None:
        remaining_units = event.total_units - event.completed_units
        if event.total_units > 0 and remaining_units <= 0:
            return None
        if event.stage == "tts_synthesis" and event.unit == "chars" and remaining_units > 0:
            tts_rate = self._historical_tts_rate(event)
            if tts_rate is not None:
                return remaining_units / tts_rate

        durations = self._matching_durations(event, require_provider_model=True)
        if not durations:
            durations = self._matching_durations(event, require_provider_model=False)
        if not durations:
            return None

        duration = median(durations)
        if event.total_units > 0 and remaining_units >= 0:
            return duration * (remaining_units / event.total_units)
        return duration

    def _historical_tts_rate(self, event: Any) -> float | None:
        rates = [
            record.chars_per_second
            for record in self._matching_records(event, require_provider_model=True)
            if getattr(record, "chars_per_second", 0) > 0
        ]
        if not rates:
            rates = [
                record.chars_per_second
                for record in self._matching_records(event, require_provider_model=False)
                if getattr(record, "chars_per_second", 0) > 0
            ]
        if not rates:
            return None
        return median(rates)

    def _matching_durations(self, event: Any, *, require_provider_model: bool) -> list[float]:
        return [
            record.duration_seconds
            for record in self._matching_records(event, require_provider_model=require_provider_model)
            if getattr(record, "duration_seconds", 0) > 0 and getattr(record, "success", True)
        ]

    def _matching_records(self, event: Any, *, require_provider_model: bool) -> list[Any]:
        matches = [
            record
            for record in self._records
            if getattr(record, "stage", "") == event.stage and getattr(record, "success", True)
        ]
        if not require_provider_model:
            return matches
        provider = getattr(event, "provider", "")
        model = getattr(event, "model", "")
        return [
            record
            for record in matches
            if provider
            and getattr(record, "provider", "") == provider
            and getattr(record, "model", "") == model
        ]


def progress_percent(event: Any) -> float:
    """Convert structured work units to a Rich task percentage."""
    if event.total_units <= 0:
        if event.status == "completed":
            return 100.0
        return 0.0
    percent = max(0.0, min(100.0, event.completed_units / event.total_units * 100))
    if event.status != "completed" and percent >= 100.0:
        return 99.9
    return percent


def update_task_from_event(progress: Any, task_id: Any, event: Any, *, fallback: str) -> None:
    """Update a Rich task from a structured ProgressEvent."""
    progress.update(
        task_id,
        completed=progress_percent(event),
        description=(event.message or fallback)[:80],
    )


class KentuiEtaColumn(ProgressColumn):
    """Render ETA seconds computed by kentui."""

    def render(self, task: Task) -> Text:
        eta = task.fields.get("eta_seconds")
        return Text(f"ETA {format_eta_seconds(eta)}", style="progress.remaining")
