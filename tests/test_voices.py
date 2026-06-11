"""Tests for kentui.cli.voices — voice subcommands (mocking kenkui library)."""

from __future__ import annotations

from argparse import Namespace
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest


@pytest.fixture(autouse=True)
def _compiled_voices_available(monkeypatch):
    from kentui import kenkui_api

    monkeypatch.setattr(kenkui_api, "compiled_voices_available", lambda: True)


def _fake_inquirer(monkeypatch):
    fake = SimpleNamespace(
        fuzzy=lambda **kwargs: SimpleNamespace(kind="fuzzy", kwargs=kwargs),
        select=lambda **kwargs: SimpleNamespace(kind="select", kwargs=kwargs),
        checkbox=lambda **kwargs: SimpleNamespace(kind="checkbox", kwargs=kwargs),
    )
    monkeypatch.setitem(sys.modules, "InquirerPy", SimpleNamespace(inquirer=fake))


def _make_voice_info(name="alba", source="builtin", gender="Female", accent="British",
                     dataset=None, speaker_id=None, excluded=False, description=None):
    from kenkui.services.voice_service import VoiceInfo
    return VoiceInfo(
        voice_id=name,
        display_name=name,
        origin=source,
        asset_kind="builtin",
        gender=gender,
        pool_enabled=not excluded,
        status="available",
        path=None,
        preview_path=None,
        preview_url=None,
        accent=accent,
        dataset=dataset,
        speaker_id=speaker_id,
        license=None,
        tags=(),
        notes=None,
        description=description or f"{name} ({source})",
        display_label=f"{name} ({source})",
    )


# ---------------------------------------------------------------------------
# cmd_voices_list
# ---------------------------------------------------------------------------


class TestCmdVoicesList:
    def test_prints_table_with_voices(self, capsys):
        from kentui.cli.voices import cmd_voices_list

        voices = [
            _make_voice_info("alba", "builtin", "Female", "British"),
            _make_voice_info("cosette", "builtin", "Female", "American"),
        ]

        with patch("kentui.kenkui_api.list_voices", return_value=voices):
            cmd_voices_list(Namespace(gender=None, accent=None, dataset=None, source=None))

        _, err = capsys.readouterr()
        assert "alba" in err
        assert "cosette" in err

    def test_no_voices_prints_warning(self, capsys):
        from kentui.cli.voices import cmd_voices_list

        with patch("kentui.kenkui_api.list_voices", return_value=[]):
            cmd_voices_list(Namespace(gender=None, accent=None, dataset=None, source=None))

        _, err = capsys.readouterr()
        assert "No voices match" in err

    def test_passes_filters_to_kenkui(self):
        from kentui.cli.voices import cmd_voices_list

        with patch("kentui.kenkui_api.list_voices", return_value=[]) as mock_list:
            cmd_voices_list(Namespace(gender="Female", accent="British", dataset=None, source="builtin"))

        mock_list.assert_called_once_with(gender="Female", accent="British", dataset=None, origin="builtin")


# ---------------------------------------------------------------------------
# cmd_voices_exclude / include
# ---------------------------------------------------------------------------


class TestCmdVoicesExclude:
    def test_exclude_prints_confirmation(self, capsys):
        from kentui.cli.voices import cmd_voices_exclude

        mock_result = SimpleNamespace(voice_id="alba", pool_enabled=False, warning=None)

        with patch("kentui.kenkui_api.set_voice_pool_enabled", return_value=mock_result):
            cmd_voices_exclude(Namespace(voice="alba"))

        _, err = capsys.readouterr()
        assert "alba" in err
        assert "excluded" in err.lower()

    def test_exclude_prints_warning_when_pool_depleted(self, capsys):
        from kentui.cli.voices import cmd_voices_exclude

        mock_result = SimpleNamespace(
            voice_id="alba",
            pool_enabled=False,
            warning="All Female voices have been excluded from the pool.",
        )

        with patch("kentui.kenkui_api.set_voice_pool_enabled", return_value=mock_result):
            cmd_voices_exclude(Namespace(voice="alba"))

        _, err = capsys.readouterr()
        assert "Warning" in err or "warning" in err.lower() or "All Female" in err


class TestCmdVoicesInclude:
    def test_include_prints_confirmation(self, capsys):
        from kentui.cli.voices import cmd_voices_include

        mock_result = SimpleNamespace(voice_id="alba", pool_enabled=True)

        with patch("kentui.kenkui_api.set_voice_pool_enabled", return_value=mock_result):
            cmd_voices_include(Namespace(voice="alba"))

        _, err = capsys.readouterr()
        assert "alba" in err
        assert "restored" in err.lower()


# ---------------------------------------------------------------------------
# cmd_voices_audition
# ---------------------------------------------------------------------------


class TestCmdVoicesAudition:
    def test_audition_calls_kenkui_and_plays_preview(self):
        from kentui.cli.voices import cmd_voices_audition
        from kenkui.services.voice_service import AudioPreviewResult

        mock_result = AudioPreviewResult(voice_id="alba", audio_path="/tmp/preview.wav", duration_ms=3000)

        with (
            patch("kentui.kenkui_api.prepare_voice_preview", return_value=mock_result) as mock_prep,
            patch("kentui.cli.voices._play_audio") as mock_play,
        ):
            cmd_voices_audition(Namespace(voice="alba", text=None))

        mock_play.assert_called_once_with("/tmp/preview.wav")
        assert mock_prep.call_args[1].get("force") is True

    def test_audition_repairs_missing_compiled_catalog(self, monkeypatch):
        from kentui import kenkui_api
        from kentui.cli.voices import cmd_voices_audition
        from kenkui.services.download_service import DownloadResult
        from kenkui.services.voice_service import AudioPreviewResult

        mock_result = AudioPreviewResult(voice_id="compiled_voice", audio_path="/tmp/preview.wav", duration_ms=1000)
        download_result = DownloadResult(success=True, path="/voices", message="Download complete")
        calls = []

        monkeypatch.setattr(kenkui_api, "compiled_voices_available", lambda: False)
        monkeypatch.setattr(
            kenkui_api,
            "download_voice",
            lambda progress_callback=None: calls.append(progress_callback) or download_result,
        )
        monkeypatch.setattr(kenkui_api, "prepare_voice_preview", lambda voice, text=None, force=False: mock_result)

        with patch("kentui.cli.voices._play_audio") as mock_play:
            cmd_voices_audition(Namespace(voice="compiled_voice", text=None))

        assert calls
        mock_play.assert_called_once_with("/tmp/preview.wav")

    def test_audition_uses_custom_text(self):
        from kentui.cli.voices import cmd_voices_audition
        from kenkui.services.voice_service import AudioPreviewResult

        mock_result = AudioPreviewResult(voice_id="cosette", audio_path="/tmp/preview.wav", duration_ms=1000)
        custom_text = "Hello world, this is a test."

        with (
            patch("kentui.kenkui_api.prepare_voice_preview", return_value=mock_result) as mock_aud,
            patch("kentui.cli.voices._play_audio"),
        ):
            cmd_voices_audition(Namespace(voice="cosette", text=custom_text))

        mock_aud.assert_called_once()
        assert mock_aud.call_args[1]["text"] == custom_text or mock_aud.call_args[0][1] == custom_text
        assert mock_aud.call_args[1].get("force") is True

    def test_play_audio_uses_simpleaudio(self, monkeypatch):
        from kentui.cli.audio_player import play

        calls = []

        class FakePlayObject:
            def wait_done(self):
                calls.append("wait_done")

        class FakeWaveObject:
            def play(self):
                calls.append("play")
                return FakePlayObject()

        fake_simpleaudio = SimpleNamespace(
            WaveObject=SimpleNamespace(
                from_wave_file=lambda path: calls.append(("from_wave_file", path))
                or FakeWaveObject()
            )
        )
        monkeypatch.setitem(sys.modules, "simpleaudio", fake_simpleaudio)

        play("/tmp/preview.wav")

        assert calls == [("from_wave_file", "/tmp/preview.wav"), "play", "wait_done"]

    def test_play_audio_uses_system_command(self):
        from kentui.cli.voices import _play_audio

        with (
            patch("subprocess.run", return_value=SimpleNamespace(returncode=0, stderr="", stdout="")) as mock_run,
            patch("kentui.cli.voices._system_audio_command", return_value=["afplay", "/tmp/preview.wav"]),
        ):
            _play_audio("/tmp/preview.wav")

        command = mock_run.call_args[0][0]
        assert command == ["afplay", "/tmp/preview.wav"]

    def test_play_audio_falls_back_to_helper_when_system_fails(self):
        from kentui.cli.voices import _play_audio

        results = [
            SimpleNamespace(returncode=-11, stderr="", stdout=""),  # system command fails
            SimpleNamespace(returncode=0, stderr="", stdout=""),    # Python helper succeeds
        ]

        with (
            patch("subprocess.run", side_effect=results) as mock_run,
            patch("kentui.cli.voices._system_audio_command", return_value=["afplay", "/tmp/preview.wav"]),
        ):
            _play_audio("/tmp/preview.wav")

        assert mock_run.call_count == 2
        assert mock_run.call_args_list[0][0][0] == ["afplay", "/tmp/preview.wav"]
        helper_cmd = mock_run.call_args_list[1][0][0]
        assert helper_cmd[1:4] == ["-m", "kentui.cli.audio_player", "/tmp/preview.wav"]

    def test_play_audio_reports_when_helper_and_fallback_fail(self):
        from kentui.cli.voices import _play_audio

        with (
            patch("subprocess.run", return_value=SimpleNamespace(returncode=-11, stderr="", stdout="")),
            patch("kentui.cli.voices._system_audio_command", return_value=None),
        ):
            try:
                _play_audio("/tmp/preview.wav")
            except RuntimeError as exc:
                message = str(exc)
            else:
                raise AssertionError("expected playback helper failure")

        assert "signal 11" in message
        assert "no supported system audio player found" in message


# ---------------------------------------------------------------------------
# _voices_interactive
# ---------------------------------------------------------------------------


class TestVoicesInteractive:
    def test_displays_table_without_client_arg(self, capsys):
        from kentui.cli.voices import _voices_interactive

        voices = [_make_voice_info("alba"), _make_voice_info("cosette")]

        with patch("kentui.kenkui_api.list_voices", return_value=voices):
            _voices_interactive()

        _, err = capsys.readouterr()
        assert "alba" in err

    def test_shows_dim_message_when_no_voices(self, capsys):
        from kentui.cli.voices import _voices_interactive

        with patch("kentui.kenkui_api.list_voices", return_value=[]):
            _voices_interactive()

        _, err = capsys.readouterr()
        assert "No voices available" in err

    def test_handles_kenkui_exception_gracefully(self, capsys):
        from kentui.cli.voices import _voices_interactive

        with patch("kentui.kenkui_api.list_voices", side_effect=RuntimeError("disk failure")):
            _voices_interactive()

        _, err = capsys.readouterr()
        assert "Could not load voices" in err or "disk failure" in err


# ---------------------------------------------------------------------------
# System voice TUI compatibility with current kenkui VoiceInfo
# ---------------------------------------------------------------------------


class TestSystemVoiceTui:
    def test_summary_counts_pool_disabled_voices(self, monkeypatch):
        from kentui.cli.system_menu import _voices_summary

        voices = [
            _make_voice_info("alba", excluded=False),
            _make_voice_info("cosette", excluded=True),
        ]

        monkeypatch.setattr("kentui.kenkui_api.list_voices", lambda: voices)

        assert _voices_summary() == "(2 voices · 1 excluded)"

    def test_browse_uses_voice_id_without_legacy_name(self, monkeypatch):
        from kentui.cli import voices as voices_module

        _fake_inquirer(monkeypatch)
        catalog = [_make_voice_info("alba"), _make_voice_info("cosette", excluded=True)]
        captured_choices = []

        monkeypatch.setattr("kentui.kenkui_api.list_voices", lambda: catalog)

        def fake_execute(prompt):
            captured_choices.extend(prompt.kwargs["choices"])
            return "__back__"

        monkeypatch.setattr(voices_module, "_tui_execute", fake_execute)

        voices_module._tui_browse()

        values = [choice["value"] for choice in captured_choices]
        assert "alba" in values
        assert "cosette" in values
        assert any("[excl]" in choice["name"] for choice in captured_choices)

    def test_browse_repairs_missing_compiled_catalog(self, monkeypatch):
        from kentui import kenkui_api
        from kentui.cli import voices as voices_module
        from kenkui.services.download_service import DownloadResult

        _fake_inquirer(monkeypatch)
        catalog = [_make_voice_info("compiled_voice", source="kenkui_compiled")]
        download_result = DownloadResult(success=True, path="/voices", message="Download complete")
        calls = []

        monkeypatch.setattr(kenkui_api, "compiled_voices_available", lambda: False)
        monkeypatch.setattr(
            kenkui_api,
            "download_voice",
            lambda progress_callback=None: calls.append(progress_callback) or download_result,
        )
        monkeypatch.setattr("kentui.kenkui_api.list_voices", lambda: catalog)
        monkeypatch.setattr(voices_module, "_tui_execute", lambda prompt: "__back__")

        voices_module._tui_browse()

        assert calls

    def test_pool_restores_excluded_voice_with_current_api(self, monkeypatch):
        from kentui.cli import voices as voices_module

        _fake_inquirer(monkeypatch)
        catalog = [_make_voice_info("alba", excluded=True)]
        calls = []

        monkeypatch.setattr("kentui.kenkui_api.list_voices", lambda: catalog)
        monkeypatch.setattr(
            "kentui.kenkui_api.set_voice_pool_enabled",
            lambda voice_id, enabled: calls.append((voice_id, enabled)),
        )
        monkeypatch.setattr(voices_module, "_tui_execute", lambda prompt: ["alba"])

        voices_module._tui_pool()

        assert calls == [("alba", True)]

    def test_voice_actions_toggle_uses_set_voice_pool_enabled(self, monkeypatch):
        from kentui.cli import voices as voices_module

        _fake_inquirer(monkeypatch)
        selected_actions = iter(["toggle", "back"])
        calls = []

        monkeypatch.setattr("kentui.kenkui_api.get_voice", lambda voice_id: _make_voice_info(voice_id))
        monkeypatch.setattr(
            "kentui.kenkui_api.set_voice_pool_enabled",
            lambda voice_id, enabled: calls.append((voice_id, enabled))
            or SimpleNamespace(voice_id=voice_id, pool_enabled=enabled),
        )
        monkeypatch.setattr(voices_module, "_tui_execute", lambda prompt: next(selected_actions))

        voices_module._tui_voice_actions("alba")

        assert calls == [("alba", False)]


# ---------------------------------------------------------------------------
# cmd_voices_download
# ---------------------------------------------------------------------------


class TestCmdVoicesDownload:
    def test_returns_0_on_success(self):
        from kentui.cli.voices import cmd_voices_download
        from kenkui.services.download_service import DownloadResult

        mock_result = DownloadResult(success=True, path="/voices", message="Download complete")

        with patch("kentui.kenkui_api.download_voice", return_value=mock_result):
            result = cmd_voices_download(Namespace(force=False))

        assert result == 0

    def test_returns_1_on_failure(self, capsys):
        from kentui.cli.voices import cmd_voices_download
        from kenkui.services.download_service import DownloadResult

        mock_result = DownloadResult(success=False, path="/voices", message="Network error")

        with patch("kentui.kenkui_api.download_voice", return_value=mock_result):
            result = cmd_voices_download(Namespace(force=False))

        assert result == 1
        _, err = capsys.readouterr()
        assert "Network error" in err
