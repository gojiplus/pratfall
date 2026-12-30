"""pratfall: Zero-dependency GitHub Issue crash reports for Python packages."""

from .profile import profile
from .reporter import CrashReport, Reporter
from .scrub import scrub, truncate_traceback

__version__ = "0.1.0"
__all__ = [
    "CrashReport",
    "Reporter",
    "__version__",
    "profile",
    "scrub",
    "truncate_traceback",
]
