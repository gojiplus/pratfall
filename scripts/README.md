# Private crash counters for Python packages

## Set up a new package

Use a Pratfall source checkout, Python 3.14 or later and Node with npm.
From the Pratfall repository root, point the setup script at the directory
containing your package's `pyproject.toml`. It reads the static distribution
name and three-part version. List public functions that can appear in the
counts. Other functions are grouped under `other`.

```sh
python scripts/setup_counter.py ../my-package --operations fit predict
```

This prints a plan and Python example without writing files or contacting
Cloudflare. To proceed, check **Workers Free** in the Cloudflare dashboard
for the intended account, copy its account ID and make sure the account has
a workers.dev subdomain. The confirmation flag records your check for this
run. Wrangler's limited permissions do not include billing access.

```sh
python scripts/setup_counter.py ../my-package --operations fit predict \
  --apply --account-id "$CLOUDFLARE_ACCOUNT_ID" --confirm-workers-free --login
```

`--login` starts Wrangler OAuth for `workers_scripts:write` and `d1:write`.
Omit it if you already have a suitable Wrangler login. Setup checks for
conflicts, validates the Worker locally, creates D1, applies the schema and
deploys the Worker. A GET checks the response header on the package endpoint
without recording a crash. Copy the printed Python into your package. Use
the same reporter for `@reporter.guard` and `crash_reporting`. Pratfall looks
up the issue tracker in installed package metadata. No package file is edited.

The private setup record lives under
`~/.config/pratfall/counters/<normalized-package-name>/`. Keep this
directory for future releases. It includes the Wrangler config, Worker
source and deployment receipt. Keep it out of Git. Rerun the same command
without `--login` after updating your project version. Setup keeps the
previous versions and operation names so older clients can still report.

If schema setup or endpoint verification fails, rerun the command. Setup
compares the saved database ID and active Worker version before reusing
resources. It stops on unmanaged names, external Worker updates and split
deployments. If the deployment result is uncertain, inspect Cloudflare
and the saved receipt before retrying. Never delete an existing database
just to bypass a conflict. Manual deployments use their original workflow.

```sh
python scripts/report.py my-package
python scripts/report.py my-package --days 30 --format csv > counts.csv
python scripts/report.py my-package --days 30 --format json > counts.json
```
