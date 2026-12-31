"""Exercise the Ethnicolr PR against a loopback-only Worker with synthetic data."""

import argparse
import csv
import io
import json
import subprocess
from contextlib import redirect_stderr
from dataclasses import dataclass
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import ethnicolr
import pandas as pd
from ethnicolr._reporting import reporter
from ethnicolr.census_surname import _load_census_surname_table

ROOT = Path(__file__).resolve().parent
NAME = "SyntheticPilotSurname"
DATA = pd.DataFrame({"surname": [NAME]})


def request(method, payload=None):
    connection = HTTPConnection("127.0.0.1", 8793, timeout=3)
    try:
        connection.request(
            method,
            "/v1/ethnicolr",
            json.dumps(payload),
            {"Content-Type": "application/json"},
        )
        return connection.getresponse().status
    finally:
        connection.close()


def counts():
    result = subprocess.run(
        [
            "wrangler",
            "d1",
            "execute",
            "pratfall-local",
            "--local",
            "--command",
            "SELECT * FROM counts ORDER BY day_utc, version, fingerprint",
            "--json",
        ],
        cwd=ROOT,
        capture_output=True,
        check=True,
        text=True,
    )
    return json.loads(result.stdout)[0]["results"]


def check_feedback():
    opened = []
    with redirect_stderr(io.StringIO()):
        ethnicolr.lookup_census_surname(DATA, "surname", year=2020)
        draft = ethnicolr.feedback("The test lookup returned no match.", review=False)
        draft.review(input_fn=lambda _: "o", open_fn=opened.append)
    (url,) = opened
    parsed = urlsplit(url)
    assert parsed.netloc == "github.com"
    assert parsed.path == "/appeler/ethnicolr/issues/new"
    fields = parse_qs(parsed.query)
    assert set(fields) == {"title", "body"}
    assert NAME not in fields["body"][0]
    assert "lookup_census_surname" in fields["body"][0]
    print("Intercepted GitHub draft", parsed.path, fields["title"][0])
    print(draft.breadcrumbs[-1])


def simulate_crash():
    # A failed table reader makes the actual package raise at table.set_index().
    _load_census_surname_table.cache_clear()
    reporter.last_report = None
    with (
        patch("ethnicolr.census_surname.read_runtime_table", return_value=None),
        redirect_stderr(io.StringIO()),
    ):
        try:
            ethnicolr.lookup_census_surname(DATA, "surname", year=2020)
        except AttributeError as error:
            assert "set_index" in str(error)
        else:
            raise AssertionError("The deliberate failure did not occur")
    report = reporter.last_report
    assert report is not None
    return {
        "schema": 1,
        "version": report.version,
        "operation": report.breadcrumbs[-1]["step"],
        "error": report.exc_type,
        "fingerprint": report.fingerprint,
    }


@dataclass
class Session:
    enabled: bool = False

    def record(self, event, choice):
        if choice == "session":
            self.enabled = True
        elif choice == "off":
            self.enabled = False
        elif choice not in (None, "once"):
            raise ValueError("Unknown choice")
        if self.enabled or choice == "once":
            status = request("POST", event)
            if status != 204:
                raise RuntimeError(f"Counter returned HTTP {status}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--interactive", action="store_true", help="Try the choices")
    modes.add_argument("--exercise", action="store_true", help="Send local test counts")
    parser.add_argument("--export", type=Path, help="Save local D1 totals as CSV")
    args = parser.parse_args()
    check_feedback()
    payload = simulate_crash()
    print("Proposed count", json.dumps(payload))
    if not args.exercise and not args.interactive and not args.export:
        print("No count sent. Use --exercise to run the local checks.")
        return

    def total():
        return sum(
            r["reports"] for r in counts() if r["fingerprint"] == payload["fingerprint"]
        )

    session = Session()
    if args.interactive:
        print("Synthetic crashes only. Destination: http://127.0.0.1:8793/v1/ethnicolr")
        print("Each choice exercises one crash. Session consent expires on exit.")
        while True:
            choice = input(
                "[o] once, [s] session, [n] next crash, [d] disable, [q] quit: "
            )
            if choice not in ("o", "s", "n", "d"):
                break
            mode = {"o": "once", "s": "session", "n": None, "d": "off"}[choice]
            session.record(simulate_crash(), mode)
            print("Session enabled", session.enabled, "Total", total())
    if args.exercise:
        start = total()
        assert request("GET") == 405
        assert request("POST", {**payload, "surname": NAME}) == 400
        assert total() == start
        for choice, expected in [
            ("off", 0),
            ("once", 1),
            (None, 1),
            ("session", 2),
            (None, 3),
            ("off", 3),
        ]:
            session.record(simulate_crash(), choice)
            observed = total() - start
            print(choice or "next crash", observed)
            assert observed == expected
    rows = counts()
    assert NAME not in json.dumps(rows)
    if args.export and rows:
        with args.export.open("x", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    main()
