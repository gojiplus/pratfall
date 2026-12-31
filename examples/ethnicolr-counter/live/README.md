# Ethnicolr deployment

The manually configured Worker accepts only POST requests to `/v1/ethnicolr` for Ethnicolr 2.2.0. The client and Worker must agree on the version and allowed operation names. When adding a release, extend the allowlist before publishing the package. Requests carry the schema version, package version, operation, error category and crash fingerprint. D1 stores daily UTC totals by those fields. No report text or IP address is written to D1. Cloudflare still sees network metadata.

Keep this on Workers Free. A paid account can incur charges even if D1 accepts no reports because incoming requests count separately. [Workers limits](https://developers.cloudflare.com/workers/platform/limits/) and [D1 limits](https://developers.cloudflare.com/d1/platform/pricing/) are shared with other applications on the account. The Worker limits requests per location and caps accepted submissions at 2,000 per UTC day across locations. Clients can forge submissions. Treat reports as a triage aid. They never measure unique users or the probability of a crash.

## Private reports

For Ethnicolr, from this directory, use Wrangler with the account ID in the ignored `deploy.toml` file. Read-only maintainers can use a D1 read credential. No public read endpoint exists. Never put an API token into Git or the package.

```sh
python3 ../../../scripts/report.py ethnicolr --config deploy.toml
python3 ../../../scripts/report.py ethnicolr --config deploy.toml --days 30 --format csv > counts.csv
python3 ../../../scripts/report.py ethnicolr --config deploy.toml --days 30 --format json > counts.json
```

The summary ranks the top 20 groups. Each export includes the full fingerprint. Check `daily` in the D1 console for days with 2,000 reports. The daily scheduled job removes rows older than the 90-day window. No usage denominator is collected.

## Local checks

Use Node with npm, Python and Ethnicolr 2.2.0. Run from this directory.

```sh
npx --yes wrangler@4.177.0 d1 execute ethnicolr-counts --local --file=../../../scripts/worker/schema.sql
npx --yes wrangler@4.177.0 dev --local --ip 127.0.0.1 --port 8794
```

In another shell, run `python3 check_client.py` with the Ethnicolr environment and `python3 ../../../scripts/report.py ethnicolr --config wrangler.toml --local`. The test replaces the HTTPS transport with loopback HTTP, simulates table loading failures, and saves its consent file in a temporary directory. Expect two accepted reports. Confirm real HTTPS delivery separately after deployment.

## Deployment and recovery

The checked-in Wrangler configuration has a dummy local database ID and public deployment switched off. Keep the account-specific copy in ignored `deploy.toml`. Add the top-level `account_id` setting. Use the D1 ID for `ethnicolr-counts` and set `workers_dev = true` in that copy only. Apply `../../../scripts/worker/schema.sql` using Wrangler D1 execute with `--remote --config deploy.toml` before deploying. Inspect the Worker and database names first to avoid replacing another project. Publish with `npx --yes wrangler@4.177.0 deploy --config deploy.toml`. Use the same command after changing `PAUSED` to `"true"` to suspend intake. Pausing leaves stored counts intact and incoming requests still count toward the Worker quota.
