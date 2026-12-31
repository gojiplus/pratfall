# pratfall

Pratfall helps Python package users report crashes and unexpected results on GitHub. It has no runtime dependencies and makes no network requests. Users decide whether to share a report.

## When something looks wrong

If a package exposes Pratfall, run this in the same Python session:

```python
my_pkg.feedback("Every prediction was zero.")
```

Feedback goes to the package’s shared GitHub issue tracker. It does not start a private conversation with a maintainer. Anyone who can read the repository can see a submitted issue. For a public repository, that includes everyone. Leave out personal details and use the project’s security reporting process for vulnerabilities.

In a terminal, you see your observation, package and Python versions, operating system, dependencies, and recent steps the package recorded. Check the draft for anything private. Press **e** to edit, **s** to save locally, **o** to open GitHub, or **Enter** to quit. **Opening sends the draft to GitHub** in a URL that may remain in browser history. Click **Submit** on GitHub to publish the issue. **p** prints the URL locally, including the draft.

In a notebook or job without an interactive terminal, Pratfall returns a report without prompting. Use `report = my_pkg.feedback("Every prediction was zero.")` and `print(report.to_markdown())` to inspect it or `report.save_bundle("feedback.md")` to save it.

## Installation

Pratfall requires Python 3.12 or later.

```bash
pip install pratfall
```

You can also copy the `pratfall/` directory into your project.

## For package authors

Set `repo` to the shared issue tracker you want users to reach. Feedback drafts start without a label so maintainers can classify them. Crash reports default to `bug`.

Expose the same reporter your package uses to record recent steps. In `my_pkg/__init__.py`:

```python
from pratfall import Reporter

reporter = Reporter(
    repo="gojiplus/my_pkg",
    pkg="my_pkg",
    deps=["numpy", "pandas"],
)

feedback = reporter.feedback


@reporter.guard
def fit(df, alpha=0.1):
    reporter.crumb("fit_start", alpha=alpha, data=reporter.profile(df))
    # ... internal code that unexpectedly raises ...
    raise RuntimeError("Singular design matrix")
```

Calling `feedback(message)` works even when nothing raised an exception. It returns a `FeedbackReport` of the original observation. Edits apply to the draft in the review menu. Use `review=False` to build a report without prompting. Call `reporter.clear_crumbs()` at the start of a new run to exclude steps from earlier runs.

When an unexpected error occurs, `pratfall` re-raises the original exception and prints two links to `stderr`:

```text
[my_pkg] Unexpected RuntimeError occurred.
  Search existing issues: https://github.com/gojiplus/my_pkg/issues?q=is%3Aissue+RuntimeError+fit
  Report this bug:        https://github.com/gojiplus/my_pkg/issues/new?title=...&body=...&labels=bug
```

You can also use `reporter.guard()` as a context manager or save the full report to disk for inspection:

```python
try:
    with reporter.guard():
        run_pipeline(df)
except RuntimeError:
    if reporter.last_report is not None:
        reporter.last_report.review()

# Save a copy of the original crash report.
if reporter.last_report is not None:
    reporter.last_report.save_bundle("bug_report.md")
    reporter.last_report.save_bundle("bug_report.json", fmt="json")
```

## What goes into a report

- Pratfall keeps the last 20 recorded steps by default. It does not collect application logs or install a global exception handler.
- `reporter.profile(df)` summarizes structure such as shape, column names, types, and missing counts. Pass profiles instead of raw records. Text, dictionary values, and column names can identify people.
- Pratfall masks common home paths and recognizable credentials, including in nested step details. It cannot recognize every secret or personal detail. Review the draft before sharing.
- The GitHub URL includes the draft. If a draft is too long, the review menu previews the shortened version. Saving locally keeps the longer text.
