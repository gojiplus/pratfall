"""Run the actual Ethnicolr client against the local Worker, never the internet."""

import io
import json
import os
from contextlib import redirect_stderr
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import ethnicolr
import pandas as pd
from ethnicolr import _reporting
from ethnicolr.census_surname import _load_census_surname_table


def crash():
    _load_census_surname_table.cache_clear()
    data = pd.DataFrame({"surname": ["SyntheticPilotSurname"]})
    with (
        patch("ethnicolr.census_surname.read_runtime_table", return_value=None),
        redirect_stderr(io.StringIO()),
    ):
        try:
            ethnicolr.lookup_census_surname(data, "surname", year=2020)
        except AttributeError as error:
            assert "set_index" in str(error)
        else:
            raise AssertionError("Expected a table-loading error")


def main():
    observed = []

    class LocalConnection(HTTPConnection):
        def __init__(self, host, timeout):
            assert host == "ethnicolr-crashes.soodoku.workers.dev"
            super().__init__("127.0.0.1", 8794, timeout=timeout)

        def getresponse(self):
            response = super().getresponse()
            observed.append(response.status)
            return response

    with (
        TemporaryDirectory() as tmp,
        patch.object(_reporting, "_config_path", return_value=Path(tmp) / "test.json"),
        patch.object(_reporting, "HTTPSConnection", LocalConnection),
        patch.dict(os.environ),
    ):
        os.environ.pop("ETHNICOLR_CRASH_REPORTING", None)
        crash()
        status = ethnicolr.crash_reporting()
        print(json.dumps(status))
        assert status["mode"] == "off" and not observed
        assert "SyntheticPilotSurname" not in json.dumps(status)
        sent = ethnicolr.crash_reporting("once")
        assert sent["sent"] and observed == [204]
        crash()
        assert observed == [204]
        ethnicolr.crash_reporting("always")
        assert ethnicolr.crash_reporting()["source"] == "config"
        crash()
        assert observed == [204, 204]
        ethnicolr.crash_reporting("off")
        crash()
        assert observed == [204, 204]
        print("HTTP responses from the local Worker", observed)


if __name__ == "__main__":
    main()
