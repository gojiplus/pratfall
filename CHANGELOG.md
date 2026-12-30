# Changelog

All notable changes to this project will be documented in this file.

## [Unreleased]

## [0.1.0] - 2026-12-30

### Added
- Zero-dependency `Reporter` and `CrashReport` with `@reporter.guard` and context-manager support.
- Privacy scrubbing (`scrub`, `truncate_traceback`) for home paths and common credentials/tokens.
- Duck-typed structural data profiler (`profile`) for DataFrames, arrays, mappings, and sequences.
- Consultative terminal review/edit workflow (`CrashReport.review`), pre-filled GitHub Issue URLs with URL-length budgeting, duplicate-issue search links, and local `.md`/`.json` bundle saving.
