# pratfall

Zero-dependency, privacy-safe GitHub Issue crash reports with structural data context for Python packages.

When a research or data package hits an unexpected internal error, a bare traceback is rarely enough to reproduce the bug, and silently phoning home breaks user trust. `pratfall` makes **zero network calls** and has **zero runtime dependencies**: it records a ring buffer of lightweight breadcrumbs and privacy-safe structural data profiles (shape, dtypes, missingness—never raw values), scrubs local home paths and credentials, and prints a 1-click duplicate-search link and pre-filled GitHub Issue URL so the user can review and submit the report themselves.

## Installation

```bash
pip install pratfall
```

Or vendor the `pratfall/` directory directly if you want zero external dependencies.

## Quick Start

```python
from pratfall import Reporter

reporter = Reporter(
    repo="gojiplus/my_pkg",
    pkg="my_pkg",
    deps=["numpy", "pandas"],
)


@reporter.guard
def fit(df, alpha=0.1):
    reporter.crumb("fit_start", alpha=alpha, data=reporter.profile(df))
    # ... internal code that unexpectedly raises ...
    raise RuntimeError("Singular design matrix")
```

When an unexpected error occurs, `pratfall` re-raises the original exception and prints two links to `stderr`:

```text
[my_pkg] Unexpected RuntimeError occurred.
  Search existing issues: https://github.com/gojiplus/my_pkg/issues?q=is%3Aissue+RuntimeError+fit
  Report this bug:        https://github.com/gojiplus/my_pkg/issues/new?title=...&body=...&labels=bug
```

You can also use `reporter.guard()` as a context manager or save the full report to disk for inspection:

```python
with reporter.guard():
    run_pipeline(df)

# After a caught or logged crash, preview / edit / approve interactively:
if reporter.last_report is not None:
    # Shows boxed preview; prompts [o]pen in GitHub, [e]dit in $EDITOR,
    # [s]ave local file, [p]rint URL, or [q]uit (no-op in non-TTY/HPC jobs)
    reporter.last_report.review()

    # Or save directly to disk:
    reporter.last_report.save_bundle("bug_report.md")
    reporter.last_report.save_bundle("bug_report.json", fmt="json")
```

## Design Guarantees

- **Zero network requests**: Safe for CRAN/PyPI packaging policies, air-gapped HPC clusters, and IRB-restricted environments.
- **No global state hijacking**: Never modifies `sys.excepthook` on import; only fires inside `@reporter.guard` or `with reporter.guard():`.
- **Structural profiles, never raw data**: `profile(df)` inspects pandas/polars DataFrames and NumPy arrays via duck-typing (shape, dtypes, NA counts, NaN/Inf flags) without importing those libraries or emitting raw rows.
- **Automatic scrubbing & URL budget**: Strips `HOME` paths (`/Users/...`, `/home/...`, `C:\Users\...`), redacts tokens (`ghp_`, `github_pat_`, `sk-`, `AKIA...`, `Bearer ...`, URL credentials), and keeps GitHub Issue URLs under 7,500 characters so they never hit HTTP 414.
- **Transport-ready schema**: `CrashReport.to_dict()` emits a clean JSON payload with a stable SHA-256 `fingerprint` ready for an opt-in serverless aggregator (e.g., Cloudflare Worker + D1) if you ever add one later.
