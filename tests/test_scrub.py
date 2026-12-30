from pathlib import Path

from pratfall.scrub import scrub, truncate_traceback


def test_scrub_removes_home_and_user_paths():
    home = str(Path.home())
    raw = (
        f"File '{home}/secret_project/run.py' and "
        "/Users/alice/data.csv and /home/bob/x.py"
    )
    cleaned = scrub(raw)
    assert home not in cleaned
    assert "/Users/alice" not in cleaned
    assert "/home/bob" not in cleaned
    assert "~/secret_project/run.py" in cleaned
    assert "~/data.csv" in cleaned
    assert "~/x.py" in cleaned


def test_scrub_redacts_secrets():
    raw = (
        "tok=ghp_1234567890abcdefghij1234567890 "
        "key=sk-proj-abcdef1234567890abcdef "
        "auth=Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig "
        "url=https://admin:supersecret@example.com/api"
    )
    cleaned = scrub(raw)
    assert "ghp_" not in cleaned
    assert "sk-proj-" not in cleaned
    assert "eyJhbGci" not in cleaned
    assert "supersecret" not in cleaned
    assert "[REDACTED_GITHUB_TOKEN]" in cleaned
    assert "[REDACTED_API_KEY]" in cleaned
    assert "[REDACTED_TOKEN]" in cleaned
    assert "[REDACTED_CREDENTIALS]" in cleaned


def test_truncate_traceback_preserves_head_and_tail():
    tb = (
        "Traceback (most recent call last):\n"
        + ("  File 'a.py', line 1\n" * 200)
        + "ValueError: boom"
    )
    short = truncate_traceback(tb, max_chars=600)
    assert len(short) <= 600
    assert short.startswith("Traceback (most recent call last):")
    assert short.endswith("ValueError: boom")
    assert "middle frames truncated" in short
