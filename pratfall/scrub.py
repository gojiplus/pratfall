"""Privacy scrubbing and URL-safe truncation for crash reports."""

from __future__ import annotations

import re
from pathlib import Path

_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"github_pat_[A-Za-z0-9_]{20,}"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"sk-[A-Za-z0-9_-]{16,}"), "[REDACTED_API_KEY]"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "[REDACTED_AWS_KEY]"),
    (
        re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._\-+/=]{12,}"),
        r"\1[REDACTED_TOKEN]",
    ),
    (
        re.compile(r"(https?://)([^/\s:@]+):([^/\s@]+)@"),
        r"\1[REDACTED_CREDENTIALS]@",
    ),
)

_HOME_DIR_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"/Users/[^/\s\"']+"), "~"),
    (re.compile(r"/home/[^/\s\"']+"), "~"),
    (re.compile(r"[A-Za-z]:\\Users\\[^\\\s\"']+"), "~"),
)


def scrub(text: str) -> str:
    """Remove local home paths and common secret/token patterns from text."""
    if not text:
        return text

    try:
        home = str(Path.home())
    except RuntimeError:
        home = ""
    cleaned = text.replace(home, "~") if home else text

    for pattern, replacement in _HOME_DIR_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)

    for pattern, replacement in _SECRET_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)

    return cleaned


def truncate_traceback(tb_text: str, max_chars: int = 2800) -> str:
    """Keep the header, first frame, and tail of a traceback within max_chars."""
    if len(tb_text) <= max_chars:
        return tb_text

    head_budget = max(200, max_chars // 4)
    marker = "\n... [middle frames truncated for URL length] ...\n"
    tail_budget = max(200, max_chars - head_budget - len(marker))

    head = tb_text[:head_budget].rstrip("\n")
    tail = tb_text[-tail_budget:].lstrip("\n")
    return f"{head}{marker}{tail}"
