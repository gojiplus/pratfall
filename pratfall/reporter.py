"""Core Reporter and CrashReport classes for pratfall."""

from __future__ import annotations

import datetime
import functools
import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
import traceback
import urllib.parse
import webbrowser
from collections import deque
from collections.abc import Callable, Iterable
from contextlib import contextmanager
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path
from typing import Any, ParamSpec, TypeVar

from .profile import profile as profile_value
from .scrub import scrub, truncate_traceback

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
    except metadata.PackageNotFoundError:
        return "unknown"
    except Exception:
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


@dataclass(frozen=True)
class CrashReport:
    """Structured, privacy-scrubbed crash report."""

    repo: str
    package: str
    version: str
    python: str
    os_name: str
    os_platform: str
    deps: dict[str, str]
    exc_type: str
    exc_message: str
    top_frame: str
    fingerprint: str
    traceback_text: str
    breadcrumbs: list[dict[str, Any]] = field(default_factory=list)
    timestamp: str = field(
        default_factory=lambda: datetime.datetime.now(datetime.timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )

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
            "exc_type": self.exc_type,
            "exc_message": self.exc_message,
            "top_frame": self.top_frame,
            "fingerprint": self.fingerprint,
            "breadcrumbs": self.breadcrumbs,
            "traceback": self.traceback_text,
            "timestamp": self.timestamp,
        }

    def to_markdown(self, *, max_tb_chars: int = 2800) -> str:
        """Render the crash report as GitHub-flavored Markdown."""
        tb_out = truncate_traceback(self.traceback_text, max_chars=max_tb_chars)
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
            "### Environment\n"
            f"- Package: `{self.package}` (`{self.version}`)\n"
            f"- Python: `{self.python}`\n"
            f"- OS: `{self.os_platform}`\n"
            f"- Fingerprint: `{self.fingerprint[:12]}`\n"
            f"- Dependencies:\n{dep_lines}\n"
            f"{crumb_block}\n"
            "### Traceback\n"
            f"```python\n{tb_out}\n```\n\n"
            "### Steps to reproduce\n"
            "*(Please add a minimal snippet or note what you ran.)*\n"
        )

    def search_url(self) -> str:
        """Return a 1-click GitHub Issues search URL to check for duplicate reports."""
        func_part = self.top_frame.split(":")[-1] if ":" in self.top_frame else ""
        query = f"is:issue {self.exc_type} {func_part}".strip()
        params = urllib.parse.urlencode({"q": query})
        return f"https://github.com/{self.repo}/issues?{params}"

    def issue_url(
        self,
        *,
        labels: Iterable[str] = ("bug",),
        max_url_length: int = 7500,
    ) -> str:
        """Return a pre-filled GitHub new-issue URL guaranteed under max_url_length."""
        short_msg = self.exc_message[:80].replace("\n", " ").strip()
        title = (
            f"Crash: {self.exc_type}: {short_msg}"
            if short_msg
            else f"Crash: {self.exc_type}"
        )
        label_str = ",".join(labels)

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
        minimal = CrashReport(
            repo=self.repo,
            package=self.package,
            version=self.version,
            python=self.python,
            os_name=self.os_name,
            os_platform=self.os_platform,
            deps=self.deps,
            exc_type=self.exc_type,
            exc_message=self.exc_message,
            top_frame=self.top_frame,
            fingerprint=self.fingerprint,
            traceback_text=self.traceback_text,
            breadcrumbs=[],
            timestamp=self.timestamp,
        )
        body = (
            minimal.to_markdown(max_tb_chars=600)
            + "\n*(Breadcrumbs omitted to fit URL limit; "
            "attach local bundle if saved.)*\n"
        )
        params = {"title": title, "body": body}
        if label_str:
            params["labels"] = label_str
        return base + urllib.parse.urlencode(params)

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
            target.write_text(self.to_markdown(max_tb_chars=12000), encoding="utf-8")
        return target

    def render_preview(self, *, body: str | None = None) -> str:
        """Render a readable terminal preview box of the exact text to be sent."""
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
        labels: Iterable[str] = ("bug",),
        max_url_length: int = 7500,
    ) -> str:
        """Build a pre-filled GitHub new-issue URL from user-edited Markdown."""
        short_msg = self.exc_message[:80].replace("\n", " ").strip()
        title = (
            f"Crash: {self.exc_type}: {short_msg}"
            if short_msg
            else f"Crash: {self.exc_type}"
        )
        label_str = ",".join(labels)
        base = f"https://github.com/{self.repo}/issues/new?"

        cleaned_body = scrub(body)
        params: dict[str, str] = {"title": title, "body": cleaned_body}
        if label_str:
            params["labels"] = label_str
        url = base + urllib.parse.urlencode(params)
        if len(url) <= max_url_length:
            return url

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
        return base + urllib.parse.urlencode(params)

    def review(
        self,
        *,
        labels: Iterable[str] = ("bug",),
        stream: Any = None,
        input_fn: Callable[[str], str] | None = None,
        open_fn: Callable[[str], Any] | None = None,
        editor: str | None = None,
    ) -> str:
        """Consultatively preview, optionally edit, and approve a bug report.

        Returns one of: 'opened', 'printed', 'saved', 'cancelled', or 'non_interactive'.
        """
        out = stream if stream is not None else sys.stderr
        if input_fn is None and not sys.stdin.isatty():
            return "non_interactive"

        ask = input_fn if input_fn is not None else input
        opener = open_fn if open_fn is not None else webbrowser.open
        body = self.to_markdown()

        while True:
            print(self.render_preview(body=body), file=out)
            choice = (
                ask(
                    "Action: [o]pen in GitHub, [e]dit first, [s]ave local file, "
                    "[p]rint URL, [q]uit (default q): "
                )
                .strip()
                .lower()
                or "q"
            )
            if choice == "e":
                cmd = editor or os.environ.get("VISUAL") or os.environ.get("EDITOR")
                if not cmd:
                    print("No $EDITOR/$VISUAL set; saving bundle instead.", file=out)
                    saved = self.save_bundle()
                    print(f"Saved editable report to: {saved}", file=out)
                    return "saved"
                with tempfile.NamedTemporaryFile(
                    mode="w+", suffix=".md", delete=False, encoding="utf-8"
                ) as tmp:
                    tmp.write(body)
                    tmp_path = Path(tmp.name)
                try:
                    subprocess.run([cmd, str(tmp_path)], check=False)
                    body = tmp_path.read_text(encoding="utf-8")
                finally:
                    tmp_path.unlink(missing_ok=True)
                continue
            if choice == "o":
                url = self.issue_url_from_body(body, labels=labels)
                opener(url)
                print(f"Opened: {url}", file=out)
                return "opened"
            if choice == "p":
                url = self.issue_url_from_body(body, labels=labels)
                print(f"GitHub Issue URL:\n{url}", file=out)
                return "printed"
            if choice == "s":
                saved = self.save_bundle()
                saved.write_text(scrub(body), encoding="utf-8")
                print(f"Saved report to: {saved}", file=out)
                return "saved"
            return "cancelled"


class Reporter:
    """Package-scoped bug-report helper with breadcrumb ring buffer and guard."""

    def __init__(
        self,
        repo: str,
        pkg: str,
        *,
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
        self.repo = repo.strip("/")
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
            "ts": datetime.datetime.now(datetime.timezone.utc)
            .isoformat()
            .replace("+00:00", "Z"),
        }
        if context:
            safe_ctx: dict[str, Any] = {}
            for key, val in context.items():
                if isinstance(val, (dict, int, float, bool)) or val is None:
                    safe_ctx[key] = val
                elif isinstance(val, str):
                    safe_ctx[key] = scrub(val)[:200]
                else:
                    safe_ctx[key] = profile_value(val)
            entry["context"] = safe_ctx
        self._crumbs.append(entry)

    def clear_crumbs(self) -> None:
        """Clear recorded breadcrumbs (e.g., at the start of a new top-level run)."""
        self._crumbs.clear()

    def _is_internal_exception(self, exc: BaseException) -> bool:
        frames = traceback.extract_tb(exc.__traceback__)
        if not frames:
            return False
        pkg_norm = self.pkg.replace("-", "_")
        deepest = frames[-1].filename.replace("\\", "/")
        return f"/{pkg_norm}/" in deepest or deepest.endswith(f"/{pkg_norm}.py")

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
        dep_versions = _installed_common_deps() if self.include_common_deps else {}
        for dep in self.deps:
            dep_versions[dep] = _safe_pkg_version(dep)
        fp_src = f"{self.pkg}|{self.version}|{exc_type}|{top_frame}"
        fingerprint = hashlib.sha256(fp_src.encode("utf-8")).hexdigest()

        report = CrashReport(
            repo=self.repo,
            package=self.pkg,
            version=self.version,
            python=sys.version.split()[0],
            os_name=platform.system(),
            os_platform=platform.platform(),
            deps=dep_versions,
            exc_type=exc_type,
            exc_message=exc_message,
            top_frame=top_frame,
            fingerprint=fingerprint,
            traceback_text=tb_clean,
            breadcrumbs=list(self._crumbs),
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
        print(f"  Search existing issues: {report.search_url()}", file=out)
        print(
            f"  Report this bug:        {report.issue_url(labels=self.labels)}",
            file=out,
        )

    def _handle_exception(self, exc: BaseException) -> None:
        if isinstance(exc, self.ignore_exceptions):
            return
        if self.only_internal_frames and not self._is_internal_exception(exc):
            return
        report = self.build_report(exc)
        self.emit(report)

    def guard(self, fn: Callable[P, R] | None = None) -> Any:
        """Use as `@reporter.guard` or `with reporter.guard():` to emit a bug link."""
        if fn is None:

            @contextmanager
            def _ctx():
                try:
                    yield
                except BaseException as exc:
                    self._handle_exception(exc)
                    raise

            return _ctx()

        @functools.wraps(fn)
        def _wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
            try:
                return fn(*args, **kwargs)
            except BaseException as exc:
                self._handle_exception(exc)
                raise

        return _wrapped
