"""Crash and feedback reports for pratfall."""

from __future__ import annotations

import datetime
import functools
import hashlib
import json
import os
import platform
import shlex
import sys
import tempfile
import traceback
import urllib.parse
import webbrowser
from collections import deque
from contextlib import AbstractContextManager
from dataclasses import dataclass, field, replace
from importlib import metadata
from pathlib import Path, PureWindowsPath
from subprocess import run as run_editor
from typing import TYPE_CHECKING, Any, ParamSpec, TypeVar, overload
from uuid import uuid4

from .counter import CrashCounter, frame_module
from .profile import profile as profile_value
from .repository import discover_repo
from .scrub import scrub, truncate_traceback

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from types import TracebackType

P = ParamSpec("P")
R = TypeVar("R")

COMMON_DATA_DEPS: tuple[str, ...] = (
    "numpy",
    "pandas",
    "scipy",
    "scikit-learn",
    "polars",
    "pyarrow",
    "torch",
    "requests",
    "httpx",
)


def _safe_pkg_version(pkg: str) -> str:
    try:
        return metadata.version(pkg)
    except metadata.PackageNotFoundError, OSError, ValueError:
        return "unknown"


def _installed_common_deps(
    candidates: Iterable[str] = COMMON_DATA_DEPS,
) -> dict[str, str]:
    found: dict[str, str] = {}
    for pkg in candidates:
        ver = _safe_pkg_version(pkg)
        if ver != "unknown":
            found[pkg] = ver
    return found


def _utc_now_iso() -> str:
    return datetime.datetime.now(datetime.UTC).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class _Report:
    """Local report with shared environment, export, and review controls."""

    repo: str
    package: str
    version: str
    python: str
    os_name: str
    os_platform: str
    deps: dict[str, str]
    fingerprint: str
    breadcrumbs: list[dict[str, Any]] = field(default_factory=list, kw_only=True)
    timestamp: str = field(default_factory=_utc_now_iso, kw_only=True)

    def _default_labels(self) -> tuple[str, ...]:
        return ()

    def _full_markdown(self) -> str:
        return self.to_markdown()

    def _title(self) -> str:
        raise NotImplementedError

    def _intro(self) -> str:
        return ""

    def _details(self, max_tb_chars: int) -> str:
        return ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-safe dict (compatible with Worker/D1 transport)."""
        return {
            "repo": self.repo,
            "package": self.package,
            "version": self.version,
            "python": self.python,
            "os": self.os_name,
            "platform": self.os_platform,
            "deps": self.deps,
            "fingerprint": self.fingerprint,
            "breadcrumbs": self.breadcrumbs,
            "timestamp": self.timestamp,
        }

    def to_markdown(self, *, max_tb_chars: int = 2800) -> str:
        """Render the report as GitHub-flavored Markdown."""
        dep_lines = (
            "\n".join(f"  - `{k}`: `{v}`" for k, v in self.deps.items())
            if self.deps
            else "  - *(none declared)*"
        )
        crumb_block = ""
        if self.breadcrumbs:
            crumb_json = json.dumps(self.breadcrumbs, indent=2, default=str)
            crumb_block = (
                f"\n### Breadcrumbs & Data Context\n```json\n{crumb_json}\n```\n"
            )

        return (
            f"{self._intro()}"
            "### Environment\n"
            f"- Package: `{self.package}` (`{self.version}`)\n"
            f"- Python: `{self.python}`\n"
            f"- OS: `{self.os_platform}`\n"
            f"- Fingerprint: `{self.fingerprint[:12]}`\n"
            f"- Dependencies:\n{dep_lines}\n"
            f"{crumb_block}\n"
            f"{self._details(max_tb_chars)}"
            "### Steps to reproduce\n"
            "*(Please add a minimal snippet or note what you ran.)*\n"
        )

    def issue_url(
        self,
        *,
        labels: Iterable[str] | None = None,
        max_url_length: int = 7500,
    ) -> str:
        """Return a pre-filled GitHub new-issue URL guaranteed under max_url_length."""
        return self.issue_url_from_body(
            self.to_markdown(), labels=labels, max_url_length=max_url_length
        )

    def save_bundle(self, path: str | Path | None = None, *, fmt: str = "md") -> Path:
        """Write the full scrubbed report to a local file for inspection."""
        ext = "json" if fmt == "json" else "md"
        target = (
            Path(path)
            if path is not None
            else Path(f"pratfall_{self.fingerprint[:10]}.{ext}")
        )
        if fmt == "json":
            target.write_text(
                json.dumps(self.to_dict(), indent=2) + "\n", encoding="utf-8"
            )
        else:
            target.write_text(self._full_markdown(), encoding="utf-8")
        return target

    def render_preview(self, *, body: str | None = None) -> str:
        """Preview the local draft before any URL length limits apply."""
        content = body if body is not None else self.to_markdown()
        bar = "=" * 72
        return (
            f"{bar}\n"
            f"PRATFALL REPORT PREVIEW  [{self.package} {self.version}]  "
            f"(fingerprint: {self.fingerprint[:12]})\n"
            f"{bar}\n"
            f"{content.rstrip()}\n"
            f"{bar}\n"
        )

    def issue_url_from_body(
        self,
        body: str,
        *,
        labels: Iterable[str] | None = None,
        max_url_length: int = 7500,
    ) -> str:
        """Build a pre-filled GitHub new-issue URL from user-edited Markdown."""
        if not self.repo:
            raise ValueError("No GitHub issue tracker configured")
        title = self._title()
        label_str = ",".join(self._default_labels() if labels is None else labels)
        base = f"https://github.com/{self.repo}/issues/new?"

        cleaned_body = scrub(body)
        params: dict[str, str] = {"title": title, "body": cleaned_body}
        if label_str:
            params["labels"] = label_str
        url = base + urllib.parse.urlencode(params)
        if len(url) <= max_url_length:
            return url

        # Metadata should never crowd out the report itself.
        if len(urllib.parse.quote_plus(label_str)) > max_url_length // 2:
            return self.issue_url_from_body(
                body, labels=(), max_url_length=max_url_length
            )

        # Trim body smoothly to stay under URL limit
        lo, hi = 0, len(cleaned_body)
        suffix = "\n\n*(Truncated to fit GitHub URL limit.)*\n"
        while lo < hi:
            mid = (lo + hi + 1) // 2
            candidate = cleaned_body[:mid] + suffix
            params["body"] = candidate
            if len(base + urllib.parse.urlencode(params)) <= max_url_length:
                lo = mid
            else:
                hi = mid - 1
        params["body"] = cleaned_body[:lo] + suffix
        shortened = base + urllib.parse.urlencode(params)
        if len(shortened) > max_url_length:
            if label_str:
                return self.issue_url_from_body(
                    body, labels=(), max_url_length=max_url_length
                )
            raise ValueError("URL budget too small for GitHub issue metadata")
        return shortened

    def review(
        self,
        *,
        labels: Iterable[str] | None = None,
        stream: Any = None,
        input_fn: Callable[[str], str] | None = None,
        open_fn: Callable[[str], Any] | None = None,
        editor: str | None = None,
    ) -> str:
        """Consultatively preview, optionally edit, and approve a bug report.

        Returns one of: 'opened', 'printed', 'saved', 'canceled', or 'non_interactive'.
        """
        out = stream if stream is not None else sys.stderr
        if input_fn is None and not (sys.stdin and sys.stdin.isatty()):
            return "non_interactive"

        ask = input_fn if input_fn is not None else input
        opener = open_fn if open_fn is not None else webbrowser.open
        labels = self._default_labels() if labels is None else tuple(labels)
        body = self._full_markdown()
        url = self.issue_url(labels=labels) if self.repo else None
        while True:
            actions = "[e]dit, [s]ave locally, [q]uit (default q): "
            if url:
                query = urllib.parse.urlsplit(url).query
                draft = urllib.parse.parse_qs(query, keep_blank_values=True)["body"][0]
                print(self.render_preview(body=draft), file=out)
                print(f"Issue tracker: https://github.com/{self.repo}/issues", file=out)
                print(f"Issue title: {self._title()}", file=out)
                print("Submitted issues are public on public repositories.", file=out)
                print(
                    "Opening sends the draft to GitHub. Submit there to post.", file=out
                )
                if draft != scrub(body):
                    print(
                        "GitHub draft shortened. Save to keep the full report.",
                        file=out,
                    )
                actions = "[o]pen GitHub issue draft, [p]rint URL, " + actions
            else:
                print(self.render_preview(body=body), file=out)
                print("Local draft. No GitHub tracker configured.", file=out)
            choice = ask(actions).strip().lower() or "q"
            if choice == "e":
                cmd = editor or os.environ.get("VISUAL") or os.environ.get("EDITOR")
                if not cmd:
                    print("Set $EDITOR or choose [s] to save a local copy.", file=out)
                    continue
                with tempfile.NamedTemporaryFile(
                    mode="w+", suffix=".md", delete=False, encoding="utf-8", newline=""
                ) as tmp:
                    tmp.write(body)
                    tmp_path = Path(tmp.name)
                try:
                    # POSIX shell parsing strips backslashes from Windows paths.
                    if Path(cmd).is_file():
                        args = [cmd]
                    elif PureWindowsPath(cmd.lstrip('"')).is_absolute():
                        lexer = shlex.shlex(cmd, posix=True)
                        lexer.quotes = '"'
                        lexer.whitespace_split = True
                        lexer.escape = lexer.commenters = ""
                        args = list(lexer)
                    else:
                        args = shlex.split(cmd)
                    result = run_editor([*args, str(tmp_path)], check=False)
                    if result.returncode:
                        print("Editor failed. Draft unchanged.", file=out)
                        continue
                    edited = scrub(tmp_path.read_bytes().decode("utf-8"))
                    if edited != body:
                        body = edited
                        if self.repo:
                            url = self.issue_url_from_body(body, labels=labels)
                except (OSError, ValueError) as exc:
                    print(f"Could not edit report: {exc}", file=out)
                finally:
                    tmp_path.unlink(missing_ok=True)
                continue
            if choice == "o" and url:
                if opener(url) is False:
                    print(
                        "Could not open browser. Choose [p] to copy the URL.", file=out
                    )
                    continue
                print("Opened GitHub draft.", file=out)
                return "opened"
            if choice == "p" and url:
                print(f"GitHub Issue URL:\n{url}", file=out)
                return "printed"
            if choice == "s":
                saved = Path(f"pratfall_{self.fingerprint[:10]}.md")
                saved.write_text(scrub(body), encoding="utf-8")
                print(f"Saved report to: {saved}", file=out)
                return "saved"
            return "canceled"


@dataclass(frozen=True)
class CrashReport(_Report):
    """Report of a Python exception."""

    exc_type: str
    exc_message: str
    top_frame: str
    traceback_text: str
    labels: tuple[str, ...] = ("bug",)

    def _default_labels(self) -> tuple[str, ...]:
        return self.labels

    def _full_markdown(self) -> str:
        return self.to_markdown(max_tb_chars=len(self.traceback_text))

    def to_dict(self) -> dict[str, Any]:
        return {
            **super().to_dict(),
            "exc_type": self.exc_type,
            "exc_message": self.exc_message,
            "top_frame": self.top_frame,
            "traceback": self.traceback_text,
        }

    def _title(self) -> str:
        return f"Crash: {self.exc_type}"

    def _details(self, max_tb_chars: int) -> str:
        tb = truncate_traceback(self.traceback_text, max_chars=max_tb_chars)
        return f"### Traceback\n```python\n{tb}\n```\n\n"

    def issue_url(
        self,
        *,
        labels: Iterable[str] | None = None,
        max_url_length: int = 7500,
    ) -> str:
        """Return a pre-filled GitHub new-issue URL guaranteed under max_url_length."""
        if not self.repo:
            raise ValueError("No GitHub issue tracker configured")
        title = self._title()
        labels = self.labels if labels is None else tuple(labels)
        label_str = ",".join(labels)
        if len(urllib.parse.quote_plus(label_str)) > max_url_length // 2:
            labels = ()
            label_str = ""

        base = f"https://github.com/{self.repo}/issues/new?"

        # Progressively tighten traceback budget so the encoded URL never hits HTTP 414.
        for tb_budget in (2800, 1600, 900, 400):
            body = self.to_markdown(max_tb_chars=tb_budget)
            params: dict[str, str] = {"title": title, "body": body}
            if label_str:
                params["labels"] = label_str
            url = base + urllib.parse.urlencode(params)
            if len(url) <= max_url_length:
                return url

        # Final fallback: drop breadcrumbs from URL body (save locally instead).
        minimal = replace(self, breadcrumbs=[])
        body = (
            minimal.to_markdown(max_tb_chars=600)
            + "\n*(Breadcrumbs omitted to fit URL limit; "
            "attach local bundle if saved.)*\n"
        )
        return self.issue_url_from_body(
            body, labels=labels, max_url_length=max_url_length
        )

    def search_url(self) -> str:
        """Return a 1-click GitHub Issues search URL to check for duplicate reports."""
        if not self.repo:
            raise ValueError("No GitHub issue tracker configured")
        func_part = self.top_frame.split(":")[-1] if ":" in self.top_frame else ""
        query = f"is:issue {self.exc_type} {func_part}".strip()
        params = urllib.parse.urlencode({"q": query})
        return f"https://github.com/{self.repo}/issues?{params}"


@dataclass(frozen=True)
class FeedbackReport(_Report):
    """A user observation without an exception or traceback."""

    observation: str

    def __repr__(self) -> str:
        return f"FeedbackReport(repo={self.repo!r})"

    def to_dict(self) -> dict[str, Any]:
        return {**super().to_dict(), "observation": self.observation}

    def _title(self) -> str:
        # Editing the body must also remove any sensitive wording from the URL.
        return f"Feedback on {self.package}"

    def _intro(self) -> str:
        return f"### What looked wrong?\n{self.observation}\n\n"


def _clean_context(value: Any, depth: int = 0) -> Any:
    if isinstance(value, str):
        return scrub(value)[:200]
    if value is None or isinstance(value, (int, float, bool)):
        return value
    # Profiles contain nested dictionaries and lists. Bound cyclic inputs too.
    if depth >= 8:
        return "[truncated]"
    if isinstance(value, dict):
        return {scrub(str(k)): _clean_context(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple)) and depth:
        return [_clean_context(v, depth + 1) for v in value]
    return _clean_context(profile_value(value), depth + 1)


class _Guard(AbstractContextManager[None]):
    """Track active callers by identity without retaining frames or local data."""

    def __init__(self, reporter: Reporter):
        self.reporter = reporter
        self.key: int | None = None

    def __enter__(self) -> None:
        if self.key is not None:
            raise RuntimeError("Use a fresh reporter.guard() for each with block")
        if hasattr(sys, "_getframe"):
            self.key = id(sys._getframe(1))
            active = self.reporter._active
            active[self.key] = active.get(self.key, 0) + 1

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        active = self.reporter._active
        if self.key is not None:
            active[self.key] -= 1
            if not active[self.key]:
                del active[self.key]
        if exc is None or isinstance(exc, GeneratorExit):
            return
        # A suspended generator can share a context with unrelated calls.
        # Defer only to a guard that can actually catch this exception.
        if active and hasattr(sys, "_getframe"):
            caller = sys._getframe(1)
            while caller is not None:
                if id(caller) in active:
                    return
                caller = caller.f_back
        self.reporter._handle_exception(exc)


class Reporter:
    """Package-scoped bug-report helper with breadcrumb ring buffer and guard."""

    def __init__(
        self,
        repo: str | None = None,
        pkg: str = "",
        *,
        counter_url: str | None = None,
        operations: Iterable[str] = (),
        module: str | None = None,
        version: str | None = None,
        deps: Iterable[str] = (),
        include_common_deps: bool = True,
        max_crumbs: int = 20,
        labels: Iterable[str] = ("bug",),
        ignore_exceptions: tuple[type[BaseException], ...] = (
            KeyboardInterrupt,
            SystemExit,
        ),
        only_internal_frames: bool = False,
        stream: Any = None,
    ) -> None:
        if not pkg:
            raise ValueError("Specify the distribution name with pkg=")
        self.repo = discover_repo(pkg) if repo is None else repo.strip("/")
        self.module = module or pkg.replace("-", "_")
        self._counter = (
            CrashCounter(pkg, counter_url, operations, self.module)
            if counter_url
            else None
        )
        self._active: dict[int, int] = {}
        self._marker = "_pratfall_" + uuid4().hex
        self.pkg = pkg
        self.version = version or _safe_pkg_version(pkg)
        self.deps = tuple(deps)
        self.include_common_deps = include_common_deps
        self.labels = tuple(labels)
        self.ignore_exceptions = ignore_exceptions
        self.only_internal_frames = only_internal_frames
        self._stream = stream
        self._crumbs: deque[dict[str, Any]] = deque(maxlen=max_crumbs)
        self.last_report: CrashReport | None = None

    def profile(self, obj: Any, *, max_cols: int = 20) -> dict[str, Any]:
        """Compute a privacy-safe structural summary of a data object."""
        return profile_value(obj, max_cols=max_cols)

    def crumb(self, step: str, **context: Any) -> None:
        """Record a lightweight breadcrumb step with scrubbed/profiled metadata."""
        entry: dict[str, Any] = {
            "step": scrub(step),
            "ts": _utc_now_iso(),
        }
        if context:
            entry["context"] = {
                scrub(key): _clean_context(val) for key, val in context.items()
            }
        self._crumbs.append(entry)

    def clear_crumbs(self) -> None:
        """Clear recorded breadcrumbs (e.g., at the start of a new top-level run)."""
        self._crumbs.clear()

    def _is_internal_exception(self, exc: BaseException) -> bool:
        origin = ""
        for frame, _ in traceback.walk_tb(exc.__traceback__):
            origin = frame_module(frame)
        return origin == self.module or origin.startswith(self.module + ".")

    def _environment(self) -> dict[str, Any]:
        dep_versions = _installed_common_deps() if self.include_common_deps else {}
        for dep in self.deps:
            dep_versions[dep] = _safe_pkg_version(dep)
        return {
            "repo": self.repo,
            "package": self.pkg,
            "version": self.version,
            "python": sys.version.split()[0],
            "os_name": platform.system(),
            "os_platform": platform.platform(),
            "deps": dep_versions,
            "breadcrumbs": list(self._crumbs),
        }

    def crash_reporting(self, mode: str | None = None) -> dict[str, object]:
        """Inspect consent or choose once, always, or off for internal crashes."""
        if self._counter is None:
            if mode not in (None, "off"):
                raise ValueError("No counter_url configured for this package")
            return {
                "mode": "off",
                "source": "unconfigured",
                "destination": None,
                "preview": None,
                "sent": None,
            }
        return self._counter.control(mode)

    def feedback(self, message: str, *, review: bool = True) -> FeedbackReport:
        """Describe unexpected behavior and review locally in a terminal."""
        observation = scrub(message.strip())
        source = f"{self.pkg}|{self.version}|feedback|{observation}"
        report = FeedbackReport(
            **self._environment(),
            observation=observation,
            fingerprint=hashlib.sha256(source.encode("utf-8")).hexdigest(),
        )
        if review:
            report.review(stream=self._stream)
        return report

    def build_report(self, exc: BaseException) -> CrashReport:
        """Build a scrubbed CrashReport from an exception and current breadcrumbs."""
        tb_raw = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        tb_clean = scrub(tb_raw)
        frames = traceback.extract_tb(exc.__traceback__)
        if frames:
            last = frames[-1]
            top_frame = f"{Path(last.filename).name}:{last.lineno}:{last.name}"
        else:
            top_frame = "unknown"

        exc_type = type(exc).__name__
        exc_message = scrub(str(exc))
        fp_src = f"{self.pkg}|{self.version}|{exc_type}|{top_frame}"
        fingerprint = hashlib.sha256(fp_src.encode("utf-8")).hexdigest()

        report = CrashReport(
            **self._environment(),
            labels=self.labels,
            exc_type=exc_type,
            exc_message=exc_message,
            top_frame=top_frame,
            fingerprint=fingerprint,
            traceback_text=tb_clean,
        )
        self.last_report = report
        return report

    def emit(self, report: CrashReport) -> None:
        """Print duplicate-search and pre-filled GitHub Issue URLs to stderr."""
        out = self._stream if self._stream is not None else sys.stderr
        print(
            f"\n[{self.pkg}] Unexpected {report.exc_type} occurred.",
            file=out,
        )
        if not self.repo:
            return
        print(f"  Search existing issues: {report.search_url()}", file=out)
        print(
            f"  Report this bug:        {report.issue_url(labels=self.labels)}",
            file=out,
        )

    def _handle_exception(self, exc: BaseException) -> None:
        if isinstance(exc, self.ignore_exceptions):
            return
        # Reporting failures must never replace the exception being diagnosed.
        try:
            if self.only_internal_frames and not self._is_internal_exception(exc):
                return
            # A failure can leave one task and be re-raised by another.
            # Keep no exception or traceback references on the reporter.
            seen = BaseException.__getattribute__(exc, "__dict__")
            if self._marker in seen:
                return
            seen[self._marker] = True
            report = self.build_report(exc)
            self.emit(report)
            if self._counter is not None and isinstance(exc, Exception):
                pending = self._counter.record(exc, report)
                out = self._stream if self._stream is not None else sys.stderr
                if pending and getattr(out, "isatty", lambda: False)():
                    print(
                        f"  Count not sent. Preview with {self._counter.module}"
                        ".crash_reporting()",
                        file=out,
                    )
        except Exception:  # noqa: BLE001 - a broken formatter can raise any error
            return

    @overload
    def guard(self, fn: Callable[P, R]) -> Callable[P, R]: ...

    @overload
    def guard(self, fn: None = None) -> AbstractContextManager[None]: ...

    def guard(self, fn: Callable[P, R] | None = None) -> Any:
        """Use as `@reporter.guard` or `with reporter.guard():` to emit a bug link."""
        if fn is None:
            return _Guard(self)

        @functools.wraps(fn)
        def _wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
            with _Guard(self):
                return fn(*args, **kwargs)

        return _wrapped
