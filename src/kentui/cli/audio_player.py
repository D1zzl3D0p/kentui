"""Isolated WAV preview playback entry point."""

from __future__ import annotations

import sys


def play(audio_path: str) -> None:
    """Play a WAV file and wait for completion."""
    import simpleaudio

    wave = simpleaudio.WaveObject.from_wave_file(audio_path)
    play_obj = wave.play()
    play_obj.wait_done()


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("usage: python -m kentui.cli.audio_player PATH", file=sys.stderr)
        return 2
    play(args[0])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
