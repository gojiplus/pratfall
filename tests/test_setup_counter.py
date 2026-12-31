"""Exercise the command-line boundary without npm, credentials or a cloud account."""

import json
import runpy
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import urlunsplit

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
ACCOUNT = "a" * 32
ORIGIN = urlunsplit(("https", "test-pkg-crashes.team.workers.dev", "", "", ""))
DATABASE = "ff29553e-8ac5-4e07-9fe6-87ecf20a5ce0"
APPLY = ["--apply", "--confirm-workers-free", "--account-id", ACCOUNT]


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "test_pkg"\nversion = "1.0.0"\n'
        '[project.urls]\nIssues = "https://example.org"\n'
        'Repository = "https://github.com/gojiplus/pratfall"\n'
    )
    return tmp_path


@pytest.fixture
def cloud(monkeypatch):
    requests = []
    state = {"database": None, "active": None, "requests": requests}

    def run(command, **kwargs):
        assert kwargs["env"]["CLOUDFLARE_ACCOUNT_ID"] == ACCOUNT
        args = command[3:]
        requests.append(args)
        output = []
        if args[:2] == ["deployments", "list"]:
            if not state["active"]:
                return subprocess.CompletedProcess(command, 1, "", "[code: 10007]")
            output = [{"versions": [{"version_id": state["active"]}]}]
        elif args[:2] == ["d1", "list"]:
            if state["database"]:
                output = [{"name": "test-pkg-counts", "uuid": state["database"]}]
        elif args[:2] == ["d1", "create"]:
            assert not state["database"]
            state["database"] = DATABASE
        elif args[:2] == ["d1", "execute"]:
            assert "--remote" in args
            if state.get("race"):
                state["active"] = "changed"
            if "--file" in args and state.get("fail"):
                return subprocess.CompletedProcess(command, 1, "", "SECRET")
            if "--command" in args:
                output = [{"results": []}]
        elif args[:2] == ["deploy", "--strict"]:
            path = Path(kwargs["env"]["WRANGLER_OUTPUT_FILE_PATH"])
            state["active"] = "managed-version"
            path.write_text(
                json.dumps(
                    {
                        "type": "deploy",
                        "worker_name": "test-pkg-crashes",
                        "version_id": state["active"],
                        "targets": [ORIGIN],
                    }
                )
            )
        elif args[0] != "login":
            assert args[0] == "deploy" and "--dry-run" in args
        return subprocess.CompletedProcess(command, 0, json.dumps(output), "")

    connection = Mock()
    response = connection.return_value.getresponse.return_value
    response.status = 405
    response.getheader.return_value = "1"
    monkeypatch.setattr("http.client.HTTPSConnection", connection)
    monkeypatch.setattr(subprocess, "run", run)
    state["connection"] = connection
    return state


def setup(project, *options):
    command = runpy.run_path(str(SCRIPTS / "setup_counter.py"))
    command["main"]([str(project), *options])


def test_dry_run_and_apply_requirements(project, cloud, capsys):
    setup(project, "--operations", "fit")
    output = capsys.readouterr().out
    assert "pkg='test_pkg'" in output and "operations=('fit',)" in output
    assert "repo=" not in output and "gojiplus" not in output
    assert "reporter.crash_reporting" in output
    assert "feedback = reporter.feedback" in output
    for args in (["--apply"], APPLY[:-2], ["--login"], ["--operations", "bad/name"]):
        with pytest.raises(SystemExit):
            setup(project, *args)
    assert not cloud["requests"]
    assert not (project / ".config").exists()


def test_scoped_apply_and_rerun(project, cloud, monkeypatch, capsys):
    setup(project, *APPLY, "--login", "--operations", "fit")
    assert cloud["requests"][0] == [
        "login",
        "--scopes",
        "workers_scripts:write",
        "d1:write",
    ]
    assert f"{ORIGIN}/v1/test_pkg" in capsys.readouterr().out
    cloud["connection"].return_value.request.assert_called_once_with(
        "GET", "/v1/test_pkg"
    )
    cloud["requests"].clear()
    setup(project, *APPLY, "--operations", "fit")
    assert [args[:2] for args in cloud["requests"]] == [
        ["deployments", "list"],
        ["d1", "list"],
    ]
    (project / "pyproject.toml").write_text(
        '[project]\nname="test_pkg"\nversion="1.1.0"'
    )
    setup(project, *APPLY, "--operations", "predict")
    config = json.loads(
        (project / ".config/pratfall/counters/test-pkg/wrangler.json").read_text()
    )
    assert config["vars"]["VERSIONS"] == ["1.0.0", "1.1.0"]
    assert config["vars"]["OPERATIONS"] == ["fit", "other", "predict"]
    assert config["d1_databases"][0]["database_id"] == DATABASE
    capsys.readouterr()
    monkeypatch.setattr(sys, "argv", ["report.py", "test_pkg", "--format", "json"])
    runpy.run_path(str(SCRIPTS / "report.py"), run_name="__main__")
    assert json.loads(capsys.readouterr().out) == []
    assert cloud["requests"][-1][:3] == ["d1", "execute", "test-pkg-counts"]


@pytest.mark.parametrize("field", ["database", "active"])
def test_never_adopt_or_replace_unrelated_resources(project, cloud, field):
    cloud[field] = "unrelated"
    with pytest.raises(SystemExit):
        setup(project, *APPLY)
    cloud[field] = None
    setup(project, *APPLY)
    cloud["requests"].clear()
    cloud[field] = "changed"
    with pytest.raises(SystemExit):
        setup(project, *APPLY)
    assert all(args[1] == "list" for args in cloud["requests"])


def test_resume_after_schema_failure_and_recheck_after_probe_failure(
    project, cloud, capsys
):
    cloud["fail"] = True
    with pytest.raises(SystemExit):
        setup(project, *APPLY)
    assert "SECRET" not in capsys.readouterr().err
    cloud["fail"] = False
    response = cloud["connection"].return_value.getresponse.return_value
    response.status = 302
    with pytest.raises(SystemExit):
        setup(project, *APPLY)
    response.status = 405
    setup(project, *APPLY)
    assert len([a for a in cloud["requests"] if a[:2] == ["d1", "create"]]) == 1
    assert len([a for a in cloud["requests"] if a[:2] == ["deploy", "--strict"]]) == 1


def test_late_worker_conflict_stops_before_upload(project, cloud):
    cloud["race"] = True
    with pytest.raises(SystemExit):
        setup(project, *APPLY)
    assert not any(a[:2] == ["deploy", "--strict"] for a in cloud["requests"])
    cloud["connection"].assert_not_called()
