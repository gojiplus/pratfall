# pratfall

Pratfall gives Python packages two ways to hear about failures. Users can describe unexpected results in a GitHub issue or send a small count of an internal crash. Developers can configure either or both. Counting is off by default. Pratfall has no runtime dependencies.

## For package users

Use the functions exposed by your package. You do not need to install Pratfall separately or have a Cloudflare account. For a working example, substitute `ethnicolr` for `my_pkg` below.

### Report an unexpected result

```python
import my_pkg

my_pkg.feedback("Every prediction was zero.")
```

Call this in the same Python session as the unexpected result. Anyone who can read the repository can see a submitted issue. Leave out personal details and use the project’s security reporting process for vulnerabilities.

In a terminal, you see your observation, package and Python versions, operating system, dependencies, and recent steps the package recorded. Check the draft for anything private. Press **e** to edit, **s** to save locally, **o** to open GitHub, or **Enter** to quit. **Opening sends the draft to GitHub** in a URL that may remain in browser history. Click **Submit** on GitHub to publish the issue. **p** prints the URL locally, including the draft.

In a notebook or job without an interactive terminal, Pratfall returns a report without prompting. Use `report = my_pkg.feedback("Every prediction was zero.")` and `print(report.to_markdown())` to inspect it or `report.save_bundle("feedback.md")` to save it.

If the package has no GitHub tracker, you can still preview, edit, and save a local report.

### Decide which crashes to count

After an unexpected internal error, run `my_pkg.crash_reporting()` to see the destination, current setting, and latest pending count. No data leaves your machine when you check. Choose one action.

| Call | Effect |
|---|---|
| `my_pkg.crash_reporting("once")` | Send the pending count once. Keep your current setting. |
| `my_pkg.crash_reporting("always")` | Remember your choice for future internal errors in this package. |
| `my_pkg.crash_reporting("off")` | Forget the pending count and remove saved consent. |

A count contains five fields. These are the schema version, package version, operation name, error category, and a fingerprint that groups failures at the same location. No message, input values, traceback, or installation identifier is included. The receiving service sees connection details such as your IP address. Sending a count never files a GitHub issue. Sending feedback never turns on counting.

Only the latest unsent count stays in memory. A one-time send returns `sent=True` on acknowledgment, `False` on failure, and `None` when no send was attempted. A failed send is never retried. Pratfall stores consent in `~/.config/<package>/crash-reporting.json`. Changing the destination or schema invalidates saved consent.

For unattended jobs, `MY_PKG_CRASH_REPORTING=off` blocks all sends, even one-time sends. The value `always` enables future counts. Use the distribution name in uppercase with punctuation replaced by underscores. An environment setting overrides the file until you unset it.

## For package developers

Install Pratfall on Python 3.13 or later and declare it in your package’s dependencies.

```bash
pip install pratfall
```

### Configure GitHub feedback

Pratfall reads the installed distribution’s project URLs from the metadata built from `pyproject.toml`. It prefers an Issues URL and falls back to a Repository URL if no tracker was specified. Use `repo="owner/project"` to override discovery or `repo=""` to disable GitHub links. Missing or ambiguous destinations keep the draft local.

Expose a shared reporter in `my_pkg/__init__.py` and guard the entry points you want to diagnose.

```python
from pratfall import Reporter

reporter = Reporter(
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

When guards nest on one call stack, only errors that escape the outer guard are reported. A separate task or thread can report an error before its caller catches it. The same reporter handles each exception object once. The guard re-raises the original error. With a GitHub tracker it also prints a duplicate search and a prefilled issue link. Feedback drafts start unlabeled. Crash reports default to the `bug` label. The context manager form is `with reporter.guard():`. Use `reporter.last_report.review()` after catching a crash, or save the original report with `reporter.last_report.save_bundle("bug_report.json", fmt="json")` if a report exists.

### Configure crash counts

Use the [Pratfall repository](https://github.com/gojiplus/pratfall) for the maintainer scripts. They run from the checkout. Python package users do not need them. To preview a deployment, run this from the Pratfall root with the path to your project.

```bash
python scripts/setup_counter.py ../my_pkg --operations fit
```

The preview uses the static project name and three-part version from your `pyproject.toml`. It makes no network requests. For a live deployment you need Node.js with npm and a Cloudflare account on [Workers Free](https://developers.cloudflare.com/workers/platform/pricing/). Check the plan in your account. The script uses Wrangler, Cloudflare’s command-line tool, through npx. It does not need billing permissions. Replace the account ID variable with your account’s ID.

```bash
python scripts/setup_counter.py ../my_pkg --operations fit \
  --account-id "$CLOUDFLARE_ACCOUNT_ID" --confirm-workers-free --login --apply
```

The command creates the database and Worker, checks the endpoint, and prints the configuration for your package. Omit `--login` if already signed in. Rerun setup when releasing a new version or adding operation names. Keep its local deployment records under `~/.config/pratfall/counters/`.

Add the printed `counter_url` and `operations` arguments to your existing reporter. Expose `crash_reporting = reporter.crash_reporting` alongside `feedback = reporter.feedback`. Set `module=` if the import name differs from the distribution name with hyphens replaced by underscores. Only errors originating inside that module qualify. Operations outside the configured list appear as `other`. A reporter without a counter URL never posts counts.

### Review and export private counts

```bash
python scripts/report.py my-pkg
python scripts/report.py my-pkg --days 30 --format csv > counts.csv
```

Use the project slug printed by setup. The public endpoint accepts counts and rejects reads. Reports summarize accepted submissions over UTC days. Repeat submissions and forged events are possible. There is no denominator for calculating a crash rate or unique user count. The Worker accepts up to 2,000 reports per day, with a 90-day retention window. Invalid traffic can exhaust [Cloudflare’s free limits](https://developers.cloudflare.com/workers/platform/limits/) before then. GitHub feedback continues to work independently.

## What goes into a report

- Pratfall keeps the last 20 recorded steps by default. It does not collect application logs or install a global exception handler.
- `reporter.profile(df)` summarizes structure such as shape, column names, types, and missing counts. Pass profiles instead of raw records. Text, dictionary values, and column names can identify people.
- Pratfall masks common home paths and recognizable credentials, including in nested step details. It cannot recognize every secret or personal detail. Review the draft before sharing.
- The GitHub URL includes the draft. If a draft is too long, the review menu previews the shortened version. Saving locally keeps the longer text.
