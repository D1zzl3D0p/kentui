from __future__ import annotations

from types import SimpleNamespace


def test_format_eta_seconds_handles_unknown_and_seconds():
    from kentui.cli.progress import format_eta_seconds

    assert format_eta_seconds(None) == "--:--"
    assert format_eta_seconds(0) == "--:--"
    assert format_eta_seconds(65) == "01:05"
    assert format_eta_seconds(3661) == "1:01:01"


def _event(**overrides):
    data = {
        "stage": "tts_synthesis",
        "status": "advanced",
        "message": "Chapter 1",
        "completed_units": 0,
        "total_units": 0,
        "unit": "chars",
        "timestamp": 0.0,
        "provider": "kokoro",
        "model": "",
    }
    data.update(overrides)
    return SimpleNamespace(**data)


def _record(**overrides):
    data = {
        "stage": "tts_synthesis",
        "duration_seconds": 100.0,
        "success": True,
        "provider": "kokoro",
        "model": "",
        "chars_per_second": 0.0,
    }
    data.update(overrides)
    return SimpleNamespace(**data)


def test_eta_estimator_returns_unknown_without_usable_data():
    from kentui.cli.progress import KentuiEtaEstimator

    estimator = KentuiEtaEstimator(records=[])

    assert estimator.estimate(_event(completed_units=0, total_units=1000)) is None


def test_eta_estimator_computes_live_eta_from_event_units():
    from kentui.cli.progress import KentuiEtaEstimator

    estimator = KentuiEtaEstimator(records=[])

    assert estimator.estimate(_event(status="started", timestamp=10, total_units=1000)) is None
    assert estimator.estimate(_event(timestamp=20, completed_units=250, total_units=1000)) == 30


def test_eta_estimator_uses_historical_tts_chars_per_second():
    from kentui.cli.progress import KentuiEtaEstimator

    estimator = KentuiEtaEstimator(records=[_record(chars_per_second=50.0)])

    assert estimator.estimate(_event(completed_units=0, total_units=1000)) == 20


def test_eta_estimator_returns_unknown_for_overreported_incomplete_progress():
    from kentui.cli.progress import KentuiEtaEstimator

    estimator = KentuiEtaEstimator(records=[_record(duration_seconds=100.0, chars_per_second=50.0)])

    assert estimator.estimate(_event(completed_units=1200, total_units=1000)) is None


def test_progress_percent_does_not_show_complete_before_completed_event():
    from kentui.cli.progress import progress_percent

    assert progress_percent(_event(completed_units=1200, total_units=1000)) == 99.9
    assert progress_percent(_event(status="completed", completed_units=1000, total_units=1000)) == 100.0


def test_update_task_from_event_uses_structured_units():
    from kentui.cli.progress import update_task_from_event

    updates = []

    class FakeProgress:
        def update(self, task_id, **kwargs):
            updates.append((task_id, kwargs))

    update_task_from_event(
        FakeProgress(),
        7,
        _event(
            stage="nlp_attribution",
            message="Attributing [2/4] Two",
            completed_units=2,
            total_units=4,
            unit="chapters",
        ),
        fallback="Attributing dialogue…",
    )

    assert updates == [
        (
            7,
            {
                "completed": 50.0,
                "description": "Attributing [2/4] Two",
            },
        )
    ]


def test_add_job_progress_computes_eta_from_progress_event(fake_epub, monkeypatch):
    from kentui import kenkui_api
    from kentui.cli import add, job_execution

    config = type("Config", (), {"output_path": fake_epub.parent})()
    updates = []

    class FakeProgress:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def add_task(self, *args, **kwargs):
            return 1

        def update(self, *args, **kwargs):
            updates.append(kwargs)

    def fake_run_job(config, progress_callback=None):
        progress_callback(
            _event(
                message="Chapter 1",
                completed_units=250,
                total_units=1000,
                timestamp=10,
            )
        )
        return True

    monkeypatch.setattr(kenkui_api, "load_stage_records", lambda: [_record(chars_per_second=50.0)])
    monkeypatch.setattr(job_execution, "Progress", FakeProgress)
    monkeypatch.setattr(kenkui_api, "run_job", fake_run_job)

    assert add._run_job_with_progress(config) == 0
    assert updates == [{"completed": 25.0, "description": "Chapter 1", "eta_seconds": 15.0}]


def test_add_job_progress_renders_active_chapters_sorted(fake_epub, monkeypatch):
    from kentui import kenkui_api
    from kentui.cli import add, job_execution

    config = type("Config", (), {"output_path": fake_epub.parent})()
    added = []
    updates = []

    class FakeProgress:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def add_task(self, *args, **kwargs):
            task_id = len(added) + 1
            added.append((task_id, args, kwargs))
            return task_id

        def update(self, *args, **kwargs):
            updates.append((args, kwargs))

    def fake_run_job(config, progress_callback=None):
        progress_callback(
            _event(
                message="Working",
                completed_units=100,
                total_units=1000,
                active_chapters=(
                    SimpleNamespace(index=4, title="Four", completed_units=10, total_units=100),
                    SimpleNamespace(index=2, title="Two", completed_units=20, total_units=100),
                ),
            )
        )
        progress_callback(
            _event(
                message="Still working",
                completed_units=200,
                total_units=1000,
                active_chapters=(
                    SimpleNamespace(index=2, title="Two", completed_units=40, total_units=100),
                ),
            )
        )
        return True

    monkeypatch.setattr(kenkui_api, "load_stage_records", lambda: [])
    monkeypatch.setattr(job_execution, "Progress", FakeProgress)
    monkeypatch.setattr(kenkui_api, "run_job", fake_run_job)

    assert add._run_job_with_progress(config) == 0

    child_descriptions = [entry[1][0] for entry in added[1:]]
    assert child_descriptions == ["  [  2] Two", "  [  4] Four"]
    assert any(args == (3,) and kwargs.get("visible") is False for args, kwargs in updates)
