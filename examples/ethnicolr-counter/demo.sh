#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
export WRANGLER_SEND_METRICS=false
export ETHNICOLR_CRASH_REPORTING=off
python_bin="${ETHNICOLR_PYTHON:-../../../../appeler/ethnicolr/.venv/bin/python}"
if ! test -x "$python_bin"; then
  echo "Set ETHNICOLR_PYTHON to the absolute path of the Ethnicolr PR environment's Python." >&2
  exit 1
fi
if [ "$#" -eq 0 ]; then
  set -- --interactive
fi
wrangler d1 execute pratfall-local --local --file=schema.sql >/dev/null
wrangler dev --local --ip 127.0.0.1 --port 8793 --show-interactive-dev-session=false &
worker=$!
trap 'kill "$worker" 2>/dev/null || true; wait "$worker" || true' EXIT
for ((i=0; i<60; i++)); do
  kill -0 "$worker"
  if [ "$(curl -s --noproxy '*' -o /dev/null -w '%{http_code}' http://127.0.0.1:8793/v1/ethnicolr)" = 405 ]; then
    "$python_bin" -I pilot.py "$@"
    exit 0
  fi
  sleep 0.25
done
echo "Local Worker did not start on port 8793." >&2
exit 1
