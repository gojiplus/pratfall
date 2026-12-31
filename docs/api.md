# API

## Where to start

Package developers create one `Reporter` per package. Package users call
the two methods the developer exposes. Both methods work independently.

| Package user calls | Developer exposes | What leaves Python |
|---|---|---|
| `my_pkg.feedback(message)` | `feedback = reporter.feedback` | Opening GitHub sends the draft. The user submits it there. |
| `my_pkg.crash_reporting()` | `crash_reporting = reporter.crash_reporting` | Nothing. This returns the setting, destination and pending count. |
| `my_pkg.crash_reporting("once")` | Same method | At most one pending count. |
| `my_pkg.crash_reporting("always")` | Same method | Future eligible counts. The pending count stays local. |
| `my_pkg.crash_reporting("off")` | Same method | Nothing. Clears pending and saved consent. Environment settings take priority. |

## How a failure moves through the code

1. In `pratfall/reporter.py`, a developer wraps a function with
   `@reporter.guard`. If it raises, the guard builds a local `CrashReport`
   and re-raises the original exception. A user can also create a
   `FeedbackReport` without any exception. Both reports support review,
   local export and GitHub drafts.
2. `pratfall/repository.py` finds the issue tracker in installed metadata.
   `profile.py` summarizes objects and `scrub.py` masks common secrets.
   The user reviews the text before sharing it.
3. If the developer set a counter URL, `pratfall/counter.py` checks where
   the exception originated and builds a separate five-field count.
   It checks consent before sending. It never sends the report body.
4. Maintainers run `scripts/setup_counter.py` to deploy the receiver in
   `scripts/worker/`. The Worker validates counts and updates daily totals
   in Cloudflare D1. Maintainers read these totals with `scripts/report.py`.
   The scripts run from the source checkout. The Python package runs
   independently of these tools.

## Python reference

```{eval-rst}
.. automodule:: pratfall
   :members:
```
