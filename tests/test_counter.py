import asyncio
import io
import json
from contextvars import Context
from email.message import Message
from unittest.mock import Mock

import pytest

from pratfall import Reporter

URL = "https://example.invalid/v1/demo"


@pytest.fixture
def transport(monkeypatch, tmp_path):
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    monkeypatch.delenv("DEMO_CRASH_REPORTING", raising=False)
    connection = Mock()
    connection.return_value.getresponse.return_value.status = 204
    monkeypatch.setattr("pratfall.counter.HTTPSConnection", connection)
    return connection


def configured(**kwargs):
    return Reporter(
        pkg="demo",
        version="1.2.3",
        repo="",
        module=__name__,
        counter_url=URL,
        operations=["fit"],
        stream=io.StringIO(),
        include_common_deps=False,
        **kwargs,
    )


def fit():
    raise RuntimeError("sensitive text")


def fail(reporter):
    with pytest.raises(RuntimeError, match="sensitive text"), reporter.guard():
        fit()


def test_user_consent_and_exact_payload(transport, tmp_path):
    reporter = configured()
    reporter.crumb("private", user="Jane")
    fail(reporter)
    preview = reporter.crash_reporting()
    assert preview["mode"] == "off"
    assert preview["destination"] == URL
    assert reporter.last_report is not None
    assert preview["preview"] == {
        "schema": 1,
        "operation": "fit",
        "error": "RuntimeError",
        "version": "1.2.3",
        "fingerprint": reporter.last_report.fingerprint,
    }
    reporter.feedback("secret", review=False)
    transport.assert_not_called()
    assert reporter.crash_reporting("once")["sent"] is True
    assert reporter.crash_reporting("once")["sent"] is None
    transport.assert_called_once_with("example.invalid", timeout=1)
    method, path, body, headers = transport.return_value.request.call_args.args
    assert (method, path, headers) == (
        "POST",
        "/v1/demo",
        {"Content-Type": "application/json"},
    )
    assert json.loads(body) == preview["preview"]
    assert not list(tmp_path.iterdir())
    fail(reporter)
    assert transport.call_count == 1


def test_always_is_prospective_scoped_and_revocable(transport, monkeypatch):
    reporter = configured()
    fail(reporter)
    reporter.crash_reporting("always")
    transport.assert_not_called()
    assert configured().crash_reporting()["mode"] == "always"
    assert (
        Reporter(pkg="demo", counter_url=URL + "2").crash_reporting()["mode"] == "off"
    )
    assert Reporter(pkg="other", counter_url=URL).crash_reporting()["mode"] == "off"
    fail(configured())
    transport.assert_called_once()
    monkeypatch.setattr("pratfall.counter._SCHEMA", 2)
    assert reporter.crash_reporting()["mode"] == "off"
    fail(reporter)
    assert reporter.crash_reporting("off")["preview"] is None
    monkeypatch.setattr("pratfall.counter._SCHEMA", 1)
    fail(reporter)
    transport.assert_called_once()


def test_unknown_env_and_corrupt_consent_block_automatic_send(
    transport, monkeypatch, tmp_path
):
    reporter = configured()
    path = tmp_path / ".config/demo/crash-reporting.json"
    path.parent.mkdir(parents=True)
    path.write_text("{")
    fail(reporter)
    monkeypatch.setenv("DEMO_CRASH_REPORTING", "maybe")
    assert reporter.crash_reporting("always")["mode"] == "off"
    assert reporter.crash_reporting("once")["sent"] is None
    transport.assert_not_called()
    monkeypatch.setenv("DEMO_CRASH_REPORTING", "always")
    fail(reporter)
    transport.assert_called_once()
    assert path.read_text() == "{"
    with pytest.raises(ValueError):
        reporter.crash_reporting("maybe")


def test_failed_counter_never_retries_or_redirects(transport):
    reporter = configured()
    fail(reporter)
    transport.return_value.getresponse.return_value.status = 307
    assert reporter.crash_reporting("once")["sent"] is False
    transport.return_value.request.assert_called_once()
    reporter.crash_reporting("always")
    transport.side_effect = TimeoutError
    fail(reporter)
    assert transport.call_count == 2


def test_external_and_private_versions_are_not_sent(transport):
    reporter = configured()
    reporter.crash_reporting("always")
    with pytest.raises(ValueError), reporter.guard():
        json.loads("{")
    reporter.version = "1.2.3+internal"
    fail(reporter)
    transport.assert_not_called()


@pytest.mark.parametrize(
    "url",
    [
        "http://example.invalid/path",
        "https://a:b@example.invalid/path",
        "https://example.invalid/path?x=y",
    ],
)
def test_bad_destinations(url):
    with pytest.raises(ValueError, match="HTTPS"):
        Reporter(pkg="demo", counter_url=url)


def test_no_tracker_no_counter(monkeypatch, transport):
    monkeypatch.setattr("pratfall.repository.metadata.metadata", lambda _: Message())
    reporter = Reporter(pkg="demo", version="1.0")
    report = reporter.feedback("local", review=False)
    assert reporter.crash_reporting()["source"] == "unconfigured"
    with pytest.raises(ValueError):
        reporter.crash_reporting("always")
    with pytest.raises(ValueError):
        report.issue_url()
    assert report.review(input_fn=lambda _: "o", open_fn=pytest.fail) == "canceled"
    transport.assert_not_called()


@pytest.mark.parametrize(
    ("urls", "target"),
    [
        (["Repository, https://github.com/org/project.git"], "org/project"),
        (
            [
                "Source, https://github.com/org/a",
                "Issues, https://github.com/org/b/issues",
            ],
            "org/b",
        ),
        (
            ["Repository, https://github.com/org/a", "Issues, https://tracker.invalid"],
            "",
        ),
        (["Issues, https://github.com/org/a", "Bugs, https://github.com/org/b"], ""),
        (["Issues, https://github.com.invalid/org/a"], ""),
        (["Issues, https://github.com/org/.."], ""),
    ],
)
def test_repository_inference(monkeypatch, urls, target):
    info = Message()
    for url in urls:
        info["Project-URL"] = url
    monkeypatch.setattr("pratfall.repository.metadata.metadata", lambda _: info)
    assert Reporter(pkg="demo").repo == target
    assert Reporter(repo="custom/path", pkg="demo").repo == "custom/path"
    assert Reporter(repo="", pkg="demo").repo == ""


def test_nested_guards_count_a_failure_once(transport):
    reporter = configured()
    reporter.crash_reporting("always")

    @reporter.guard
    def inner():
        fit()

    @reporter.guard
    def outer():
        inner()

    with pytest.raises(RuntimeError):
        outer()
    transport.assert_called_once()


def test_terminal_shows_how_to_preview_without_sending(transport, monkeypatch):
    out = io.StringIO()
    monkeypatch.setattr(out, "isatty", lambda: True)
    reporter = Reporter(
        pkg="demo",
        version="1.0.0",
        repo="",
        module=__name__,
        counter_url=URL,
        stream=out,
    )
    fail(reporter)
    assert f"{__name__}.crash_reporting()" in out.getvalue()
    transport.assert_not_called()


def test_generator_resumed_in_a_different_context(transport):
    reporter = configured()

    def generate():
        with reporter.guard():
            yield 1
            fit()

    source = generate()
    assert Context().run(next, source) == 1
    with pytest.raises(RuntimeError, match="sensitive text"):
        Context().run(next, source)


def test_internal_filter_uses_module_override(transport):
    reporter = configured(only_internal_frames=True)
    fail(reporter)
    assert reporter.crash_reporting()["preview"] is not None


@pytest.mark.parametrize("label", ["Tracker", "Issue"])
def test_external_tracker_blocks_repository_fallback(monkeypatch, label):
    info = Message()
    info["Project-URL"] = f"{label}, https://tracker.invalid"
    info["Project-URL"] = "Source, https://github.com/org/a"
    monkeypatch.setattr("pratfall.repository.metadata.metadata", lambda _: info)
    assert Reporter(pkg="demo").repo == ""


def test_nested_guard_keeps_outer_operation(transport):
    reporter = configured()

    @reporter.guard
    def helper():
        raise RuntimeError("failed")

    @reporter.guard
    def fit():
        helper()

    with pytest.raises(RuntimeError):
        fit()
    preview = reporter.crash_reporting()["preview"]
    assert isinstance(preview, dict) and preview["operation"] == "fit"


def test_nested_failure_caught_by_package_is_not_counted(transport):
    reporter = configured()
    reporter.crash_reporting("always")
    with reporter.guard():
        fail(reporter)
    transport.assert_not_called()


def test_suspended_generator_does_not_suppress_other_calls(transport):
    reporter = configured()

    def generate():
        with reporter.guard():
            yield 1

    source = generate()
    assert next(source) == 1
    try:
        fail(reporter)
        assert reporter.last_report is not None
    finally:
        source.close()


def test_nested_generator_resumes_in_another_context(transport):
    reporter = configured()
    reporter.crash_reporting("always")
    guarded_fit = reporter.guard(fit)

    def generate():
        with reporter.guard():
            yield 1
            guarded_fit()

    source = generate()
    assert Context().run(next, source) == 1
    with pytest.raises(RuntimeError):
        Context().run(next, source)
    transport.assert_called_once()


def test_module_entry_point(transport, monkeypatch):
    from importlib.machinery import ModuleSpec

    reporter = configured(only_internal_frames=True)
    monkeypatch.setitem(globals(), "__spec__", ModuleSpec(__name__ + ".__main__", None))
    monkeypatch.setitem(globals(), "__name__", "__main__")
    fail(reporter)
    assert reporter.crash_reporting()["preview"] is not None


def test_task_exception_crosses_guards_only_once(transport):
    reporter = configured()
    reporter.crash_reporting("always")

    async def inner():
        with reporter.guard():
            fit()

    async def outer():
        with reporter.guard():
            await asyncio.create_task(inner())

    with pytest.raises(RuntimeError):
        asyncio.run(outer())
    transport.assert_called_once()


def test_normal_generator_close_is_not_a_crash(transport):
    reporter = configured()

    def generate():
        with reporter.guard():
            yield 1

    source = generate()
    next(source)
    source.close()
    assert reporter.last_report is None
