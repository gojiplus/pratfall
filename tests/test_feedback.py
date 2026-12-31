import io
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from pratfall import FeedbackReport, Reporter


def terminal(monkeypatch, *choices):
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    answers = iter(choices)
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    return opened


def test_feedback_quit(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    opened = terminal(monkeypatch, "")
    out = io.StringIO()
    reporter = Reporter("org/demo", "demo", stream=out, include_common_deps=False)
    reporter.crumb("predict", rows=100)
    feedback = reporter.feedback
    report = feedback("Every prediction was zero.")
    assert isinstance(report, FeedbackReport)
    preview = out.getvalue()
    assert "Every prediction was zero." in preview
    assert '"rows": 100' in preview
    assert "Issue tracker: https://github.com/org/demo/issues" in preview
    assert "public on public repositories" in preview
    assert "Opening sends the draft to GitHub" in preview
    assert "Traceback" not in preview and "Crash" not in preview
    assert not opened and not list(tmp_path.iterdir())


def test_edit_before_open(monkeypatch):
    opened = terminal(monkeypatch, "e", "o")
    monkeypatch.setenv("VISUAL", "editor --wait")

    def edit(args, *, check):
        assert args[:2] == ["editor", "--wait"]
        path = Path(args[2])
        assert "private detail" in path.read_text()
        path.write_text("New observation /Users/alice/input.csv")
        return type("Result", (), {"returncode": 0})()

    monkeypatch.setattr("pratfall.reporter.subprocess.run", edit)
    reporter = Reporter("org/demo", "demo", labels=["crash"])
    reporter.feedback("private detail")
    (url,) = opened
    assert urlsplit(url).path == "/org/demo/issues/new"
    assert parse_qs(urlsplit(url).query) == {
        "title": ["Feedback on demo"],
        "body": ["New observation ~/input.csv"],
    }


def test_feedback_noninteractive(monkeypatch, tmp_path):
    opened = terminal(monkeypatch)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    out = io.StringIO()
    reporter = Reporter("org/demo", "demo", stream=out, deps=["pytest"])
    crash = reporter.build_report(ValueError("before"))
    report = reporter.feedback("Unexpected results " + "é" * 5000)
    assert not opened and not out.getvalue()
    assert reporter.last_report is crash
    assert len(report.issue_url()) <= 7500
    assert "labels" not in parse_qs(urlsplit(report.issue_url()).query)
    assert "labels=bug" in crash.issue_url()
    data = json.loads(
        report.save_bundle(tmp_path / "report.json", fmt="json").read_text()
    )
    assert data["observation"] == report.observation
    assert "pytest" in data["deps"]
    assert "exc_type" not in data and "traceback" not in data


def test_feedback_save(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    opened = terminal(monkeypatch, "s")
    reporter = Reporter("org/demo", "demo")
    reporter.feedback("Check sk-secret1234567890abcdef")
    (saved,) = tmp_path.glob("pratfall_*.md")
    assert "Check [REDACTED_API_KEY]" in saved.read_text()
    assert not opened


def test_nested_context_is_scrubbed_and_copied():
    reporter = Reporter("org/demo", "demo")
    nested = {"/home/alice/file": ["sk-secret1234567890abcdef", {"shape": [4, 5]}]}
    reporter.crumb("load", data=nested)
    nested.clear()
    report = reporter.feedback("Unexpected rows", review=False)
    for item in (report, reporter.build_report(ValueError("bad"))):
        assert item.breadcrumbs[0]["context"]["data"] == {
            "~/file": ["[REDACTED_API_KEY]", {"shape": [4, 5]}]
        }


def test_shortened_preview_matches_github_draft(monkeypatch):
    opened = terminal(monkeypatch, "o")
    out = io.StringIO()
    report = Reporter("org/demo", "demo", stream=out).feedback("private " * 2000)
    draft = parse_qs(urlsplit(opened[0]).query)["body"][0]
    assert draft.rstrip() in out.getvalue()
    assert "GitHub draft shortened" in out.getvalue()
    assert "private" not in repr(report)
