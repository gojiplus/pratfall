"""Per-package crash counts. No network activity until the user opts in."""

from __future__ import annotations

import json
import os
import re
import traceback
from collections import deque
from contextlib import closing
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from collections.abc import Iterable
    from types import FrameType

    from .reporter import CrashReport

_SCHEMA = 1
_ERRORS = {
    "ArithmeticError",
    "AssertionError",
    "AttributeError",
    "IndexError",
    "OSError",
    "RuntimeError",
}


def frame_module(frame: FrameType) -> str:
    name = frame.f_globals.get("__name__", "")
    if name == "__main__":
        return getattr(frame.f_globals.get("__spec__"), "name", name)
    return name


class CrashCounter:
    """Keep only the latest eligible event in memory and persist consent separately."""

    def __init__(self, pkg: str, url: str, operations: Iterable[str], module: str):
        target = urlsplit(url)
        if (
            target.scheme != "https"
            or not target.hostname
            or target.username is not None
            or target.query
            or target.fragment
            or not target.path.startswith("/")
            or target.port not in (None, 443)
        ):
            raise ValueError(
                "Use HTTPS without credentials, query or fragment for counter_url"
            )
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", pkg):
            raise ValueError("Expected a distribution name for pkg")
        self.pkg = pkg
        self.module = module
        self.target = target
        self.host = target.hostname
        self.operations = frozenset(operations)
        self.env = re.sub(r"[^A-Z0-9]", "_", pkg.upper()) + "_CRASH_REPORTING"
        self.pending: deque[dict[str, str | int]] = deque(maxlen=1)

    def _path(self) -> Path:
        return Path.home() / ".config" / self.pkg / "crash-reporting.json"

    def _consent(self) -> dict[str, str | int]:
        return {"destination": self.target.geturl(), "schema": _SCHEMA}

    def _setting(self) -> tuple[str, str]:
        override = os.getenv(self.env)
        if override is not None:
            return ("always" if override == "always" else "off", "environment")
        try:
            consent = json.loads(self._path().read_text(encoding="utf-8"))
        except OSError, ValueError, RuntimeError:
            return "off", "default"
        if consent == self._consent() and type(consent["schema"]) is int:
            return "always", "config"
        return "off", "default"

    def _enable(self) -> None:
        path = self._path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(
            mode="w", dir=path.parent, encoding="utf-8", delete_on_close=False
        ) as temp:
            json.dump(self._consent(), temp)
            temp.close()
            Path(temp.name).replace(path)

    def _send(self, event: dict[str, str | int]) -> bool:
        # A single HTTPS connection never follows redirects or retries a POST.
        try:
            with closing(HTTPSConnection(self.host, timeout=1)) as conn:
                conn.request(
                    "POST",
                    self.target.path,
                    json.dumps(event).encode(),
                    {"Content-Type": "application/json"},
                )
                return conn.getresponse().status == 204
        except HTTPException, OSError:
            return False

    def control(self, mode: str | None) -> dict[str, object]:
        sent = None
        if mode == "always" and self.env not in os.environ:
            self._enable()
        elif mode == "off":
            self.pending.clear()
            self._path().unlink(missing_ok=True)
        elif mode not in (None, "once", "always"):
            raise ValueError("Choose 'once', 'always' or 'off'.")
        setting, source = self._setting()
        if mode == "once" and (source, setting) != ("environment", "off"):
            try:
                event = self.pending.pop()
            except IndexError:
                pass
            else:
                sent = self._send(event)
        try:
            preview = self.pending[-1].copy()
        except IndexError:
            preview = None
        return {
            **self._consent(),
            "mode": setting,
            "source": source,
            "preview": preview,
            "sent": sent,
        }

    def record(self, exc: BaseException, report: CrashReport) -> bool:
        """Return whether an unsent event is available for user review."""
        # Only the actual raising module establishes origin. Paths can also
        # contain package names when the failure came from a user callback.
        internal = False
        operation = "other"
        for frame, _ in traceback.walk_tb(exc.__traceback__):
            module = frame_module(frame)
            internal = module == self.module or module.startswith(self.module + ".")
            if internal and frame.f_code.co_name in self.operations:
                operation = frame.f_code.co_name
        if not internal:
            return False
        self.pending.clear()
        if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", report.version):
            return False
        event: dict[str, str | int] = {
            "schema": _SCHEMA,
            "version": report.version,
            "operation": operation,
            "error": report.exc_type if report.exc_type in _ERRORS else "Other",
            "fingerprint": report.fingerprint,
        }
        if self._setting()[0] == "always":
            self._send(event)
            return False
        self.pending.append(event)
        return True
