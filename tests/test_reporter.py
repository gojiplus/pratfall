import io
import json
from pathlib import Path
from typing import get_type_hints

import pytest

from pratfall import Reporter


def test_guard_decorator_emits_links_and_reraises():
    buf = io.StringIO()
    reporter = Reporter("gojiplus/demo", "demo", version="1.2.3", stream=buf)

    @reporter.guard
    def boom(x):
        reporter.crumb("start", n=x, secret_path=f"{Path.home()}/private.csv")
        raise ValueError(f"bad token sk-secret1234567890abcdef at {Path.home()}/x.csv")

    with pytest.raises(ValueError, match="bad token"):
        boom(42)

    out = buf.getvalue()
    assert "[demo] Unexpected ValueError occurred." in out
    assert "https://github.com/gojiplus/demo/issues?q=" in out
    assert "https://github.com/gojiplus/demo/issues/new?" in out
    assert str(Path.home()) not in out
    assert "sk-secret" not in out

    report = reporter.last_report
    assert report is not None
    assert report.exc_type == "ValueError"
    assert report.version == "1.2.3"
    assert len(report.breadcrumbs) == 1
    assert report.breadcrumbs[0]["context"]["n"] == 42
    assert str(Path.home()) not in report.breadcrumbs[0]["context"]["secret_path"]


def test_guard_context_manager_and_ignore_exceptions():
    buf = io.StringIO()
    reporter = Reporter(
        "gojiplus/demo",
        "demo",
        ignore_exceptions=(KeyboardInterrupt, KeyError),
        stream=buf,
    )

    with pytest.raises(KeyError), reporter.guard():
        raise KeyError("ignored")

    assert buf.getvalue() == ""
    assert reporter.last_report is None


def test_issue_url_respects_max_length_on_huge_report():
    reporter = Reporter("gojiplus/demo", "demo", version="9.9.9", max_crumbs=50)
    for i in range(50):
        reporter.crumb(f"step_{i}", note="x" * 180)

    def recurse(depth):
        if depth == 0:
            raise RuntimeError("deep failure")
        return recurse(depth - 1)

    report = None
    try:
        recurse(60)
    except RuntimeError as exc:
        report = reporter.build_report(exc)

    assert report is not None
    url = report.issue_url(max_url_length=7500)
    assert len(url) <= 7500
    assert url.startswith("https://github.com/gojiplus/demo/issues/new?")


def test_save_bundle_md_and_json(tmp_path):
    reporter = Reporter("gojiplus/demo", "demo", version="9.9.9")
    reporter.crumb("load", rows=100)
    report = None
    try:
        _ = 1 / 0
    except ZeroDivisionError as exc:
        report = reporter.build_report(exc)

    assert report is not None
    md_path = report.save_bundle(tmp_path / "report.md", fmt="md")
    json_path = report.save_bundle(tmp_path / "report.json", fmt="json")

    assert "ZeroDivisionError" in md_path.read_text(encoding="utf-8")
    parsed = json.loads(json_path.read_text(encoding="utf-8"))
    assert parsed["exc_type"] == "ZeroDivisionError"
    assert parsed["package"] == "demo"
    assert len(parsed["fingerprint"]) == 64


def test_review_consultative_open_and_cancel():
    reporter = Reporter("gojiplus/demo", "demo", version="9.9.9")
    reporter.crumb("step1", n=10)
    report = None
    try:
        _ = 1 / 0
    except ZeroDivisionError as exc:
        report = reporter.build_report(exc)

    assert report is not None
    opened_urls = []
    buf = io.StringIO()
    status = report.review(
        stream=buf,
        input_fn=lambda _: "o",
        open_fn=opened_urls.append,
    )
    assert status == "opened"
    assert len(opened_urls) == 1
    assert opened_urls[0].startswith("https://github.com/gojiplus/demo/issues/new?")
    assert "PRATFALL REPORT PREVIEW" in buf.getvalue()

    buf2 = io.StringIO()
    assert report.review(stream=buf2, input_fn=lambda _: "q") == "canceled"


def test_review_print_and_url_length_from_edited_body():
    reporter = Reporter("gojiplus/demo", "demo", version="9.9.9")
    report = None
    try:
        _ = 1 / 0
    except ZeroDivisionError as exc:
        report = reporter.build_report(exc)

    assert report is not None
    huge_edited = "User note with /Users/alice/secret.csv\n" + ("a" * 12000)
    url = report.issue_url_from_body(huge_edited, max_url_length=7500)
    assert len(url) <= 7500
    assert "alice" not in url

    buf = io.StringIO()
    assert report.review(stream=buf, input_fn=lambda _: "p") == "printed"
    assert "GitHub Issue URL:" in buf.getvalue()


def test_review_keeps_full_traceback_on_disk(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    report = Reporter("org/demo", "demo").build_report(
        ValueError("X" * 5000 + "middle" + "Y" * 8000)
    )
    assert report.review(input_fn=lambda _: "s", stream=io.StringIO()) == "saved"
    urls = []
    report.review(input_fn=lambda _: "o", open_fn=urls.append, stream=io.StringIO())
    assert urls == [report.issue_url()]
    assert "YYYYYYYY" in urls[0]
    (saved,) = tmp_path.glob("*.md")
    assert report.traceback_text in saved.read_text()
    assert report.traceback_text in report.save_bundle("bundle.md").read_text()


def test_crash_review_respects_labels_and_keeps_message_out_of_title():
    from urllib.parse import parse_qs, urlsplit

    report = Reporter("org/demo", "demo", labels=["crash"]).build_report(
        ValueError("patient Jane Doe")
    )
    opened = []
    report.review(input_fn=lambda _: "o", open_fn=opened.append, stream=io.StringIO())
    query = parse_qs(urlsplit(opened[0]).query)
    assert query["labels"] == ["crash"]
    assert query["title"] == ["Crash: ValueError"]
    assert "Jane" not in report.issue_url_from_body("Edited")


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        ("", []),
        (" --wait", ["--wait"]),
        (' --cmd="set ft=markdown"', ["--cmd=set ft=markdown"]),
    ],
)
def test_windows_editor_path(monkeypatch, flags, expected):
    from subprocess import CompletedProcess

    editor = r"C:\Users\O'Brien\notepad.exe"
    calls = []

    def run(args, **kwargs):
        calls.append(args[:-1])
        return CompletedProcess(args, 0)

    monkeypatch.setattr("pratfall.reporter.run_editor", run)
    report = Reporter("org/demo", "demo").build_report(ValueError("bad"))
    actions = iter(["e", "q"])
    report.review(
        editor=editor + flags, input_fn=lambda _: next(actions), stream=io.StringIO()
    )
    assert calls == [[editor, *expected]]


def test_review_large_dependency_list():
    from dataclasses import replace

    report = Reporter("org/demo", "demo").build_report(RuntimeError("failure"))
    report = replace(report, deps={f"package{i}": "1.2.3" for i in range(250)})
    urls = []
    report.review(input_fn=lambda _: "o", open_fn=urls.append, stream=io.StringIO())
    assert len(urls[0]) <= 7500


def test_unchanged_editor_preserves_windows_line_endings(monkeypatch):
    from subprocess import CompletedProcess

    monkeypatch.setattr(
        "pratfall.reporter.run_editor",
        lambda args, **kwargs: CompletedProcess(args, 0),
    )
    report = Reporter("org/demo", "demo").build_report(
        RuntimeError("start\r\n" + "x" * 9000 + "end")
    )
    actions = iter(["e", "o"])
    urls = []
    report.review(
        editor="editor",
        input_fn=lambda _: next(actions),
        open_fn=urls.append,
        stream=io.StringIO(),
    )
    assert urls == [report.issue_url()]


def test_oversized_labels_do_not_mask_crash():
    reporter = Reporter("org/demo", "demo", labels=["a" * 8000], stream=io.StringIO())
    reporter.crumb("keep_this_step")
    with pytest.raises(RuntimeError, match="original"), reporter.guard():
        raise RuntimeError("original")
    report = reporter.last_report
    assert report is not None
    assert len(report.issue_url()) <= 7500
    assert "keep_this_step" in report.issue_url()
    assert report.review(input_fn=lambda _: "q") == "canceled"


def test_guard_preserves_unprintable_exception():
    class BrokenError(Exception):
        def __str__(self):
            raise AttributeError("broken formatter")

    reporter = Reporter("org/demo", "demo")
    with pytest.raises(BrokenError), reporter.guard():
        raise BrokenError()


def test_long_labels_do_not_displace_report():
    report = Reporter("org/demo", "demo", labels=["a" * 7000]).build_report(
        RuntimeError("failure")
    )
    assert "z" * 1000 in report.issue_url_from_body("z" * 1000)


def test_reporter_annotations_resolve_at_runtime():
    assert "operations" in get_type_hints(Reporter.__init__)
    assert "fn" in get_type_hints(Reporter.guard)
