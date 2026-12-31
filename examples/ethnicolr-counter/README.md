# Try crash counting with Ethnicolr locally

Run this from the Pratfall repository with Bash, curl, Wrangler and the Python environment for [Ethnicolr PR 214](https://github.com/appeler/ethnicolr/pull/214). The launcher looks for the sibling checkout at `../../appeler/ethnicolr` relative to the Pratfall repository. For another layout set `ETHNICOLR_PYTHON` to the absolute path of that environment's Python executable. The environment needs the PR code and Pratfall 0.2.0. Run Python with assertions enabled.

```sh
bash examples/ethnicolr-counter/demo.sh
```

The launcher starts a local Worker with a simulated D1 database on 127.0.0.1:8793 and stops it on exit. No Cloudflare login is needed. A synthetic Census lookup exercises the installed Ethnicolr package. The script intercepts its GitHub issue draft before a browser opens. It then substitutes an invalid table reader result in memory to trigger an internal error. No installed file or Census table is modified.

Try **n o n s n d q**, pressing Enter after each letter. Compare the count with its starting value.

| Key | What happens | Change since start |
|---|---|---:|
| n | Simulate a crash with counting off | 0 |
| o | Send one local count | 1 |
| n | Simulate the next crash | 1 |
| s | Enable counting for this session and simulate a crash | 2 |
| n | Simulate another crash | 3 |
| d | Disable counting and simulate a crash | 3 |
| q | Quit and stop the Worker | 3 |

The session policy lives in the demo. Neither published Pratfall 0.2.0 nor the Ethnicolr PR sends counts automatically. The local database retains totals between runs under `.wrangler/`. Each key exercises the same synthetic failure. The counter measures accepted reports, so three runs can yield nine reports for one bug.

## Verify and export

```sh
bash examples/ethnicolr-counter/demo.sh --exercise
bash examples/ethnicolr-counter/demo.sh --export "$HOME/ethnicolr-pilot.csv"
```

The first command checks all six count transitions, verifies that HTTP reads fail, and submits a deliberately invalid request with a synthetic surname to check that the Worker rejects it. The second runs the lookup and failure locally and reads stored totals through Wrangler without adding reports. Use a new file path for each export. Times use the UTC day. No rows means no CSV file.

This is a local experiment. The Worker accepts only this operation and exception category and rejects non-loopback hostnames. Do not deploy it publicly. A public service needs abuse limits, authenticated administration, retention rules, and a separate consent implementation. See the [Cloudflare local development guide](https://developers.cloudflare.com/d1/best-practices/local-development/).
