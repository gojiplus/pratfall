"""pratfall: Zero-dependency GitHub crash reports and feedback for Python packages."""

from importlib import metadata

from .profile import profile
from .reporter import CrashReport, FeedbackReport, Reporter
from .scrub import scrub, truncate_traceback


def _package_version() -> str:
    try:
        return metadata.version("pratfall")
    except metadata.PackageNotFoundError:
        return "0.0.0.dev0"


__version__ = _package_version()

__all__ = [
    "CrashReport",
    "FeedbackReport",
    "Reporter",
    "__version__",
    "profile",
    "scrub",
    "truncate_traceback",
]
