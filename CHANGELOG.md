# Changelog

All notable changes to this project will be documented in this file.

## [Unreleased]

## [0.4.0] - 2027-01-02

- Require Python 3.14 or later. Python 3.13 users can stay on 0.3.0.

## [0.3.0] - 2026-12-30

- Package users can preview a crash count, send it once, enable future counts, or turn counting off. No report is sent by default.
- Developers can configure a counter on `Reporter` and use the setup and reporting scripts in the repository. No runtime dependencies were added.
- Infer a GitHub tracker from installed package metadata. Keep drafts local when the tracker is missing or ambiguous.
- Preserve decorated function signatures, avoid duplicate reports from nested guards, and handle missing home directories when scrubbing.

## [0.2.0] - 2026-12-30

- Require Python 3.13 or later to match the shared package standard.
- Added `Reporter.feedback(message)` for reviewing, saving, or sharing unexpected results without an exception.
- Scrub nested breadcrumb metadata and show the GitHub draft before opening it.
- Keep exception messages out of issue titles, preserve configured crash labels during review, and save the full traceback locally.
- Support editor arguments and preserve Windows editor paths.

## [0.1.0] - 2026-12-30

### Added
- Zero-dependency `Reporter` and `CrashReport` with `@reporter.guard` and context-manager support.
- Privacy scrubbing (`scrub`, `truncate_traceback`) for home paths and common credentials/tokens.
- Duck-typed structural data profiler (`profile`) for DataFrames, arrays, mappings, and sequences.
- Consultative terminal review/edit workflow (`CrashReport.review`), pre-filled GitHub Issue URLs with URL-length budgeting, duplicate-issue search links, and local `.md`/`.json` bundle saving.
