# Changelog

All notable changes to kentui will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0] - 2026-05-12

### Added

- Initial release as a standalone package extracted from the kenkui monorepo
- Interactive wizard (`kentui book.epub`) — hub-and-spoke confirmation screen with live settings panel
- Headless mode (`kentui book.epub -c config.toml`) — config-driven, no wizard
- `kentui add` — queue a book conversion interactively
- `kentui config` — interactive config editor covering all kenkui settings
- `kentui voices` — interactive TUI: browse, audition, exclude/include, cast lookup
- `kentui voices list / audition / exclude / include / download / fetch / cast` — non-interactive subcommands
- `kentui cache` — clear kenkui cache files
- `kentui parse / attribute / generate` — pipeline step commands (Stage 1-4 NLP and TTS)
- Multi-voice wizard: deferred NLP scan with provider/model selection, character voice assignment
- Chapter-voice wizard: per-chapter voice assignment
- Series support: link books to a series manifest for cross-book voice consistency
- Per-job quality overrides: temp, LSD steps, noise clamp, EOS threshold, bitrate, pauses
- Audio post-processing settings exposed in `kentui config`
- Credits chapter settings exposed in `kentui config`
- Cloud NLP provider configuration (Anthropic, OpenAI, Google) inline in `kentui config`
- Last-job profile persistence (`~/.config/kenkui/last_job_profile.toml`)
- Rich progress bars for TTS jobs and voice downloads
