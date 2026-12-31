"""Discover a GitHub issue tracker from installed distribution metadata."""

import re
from importlib import metadata
from urllib.parse import urlsplit


def _github_repo(url: str) -> str:
    try:
        target = urlsplit(url.strip())
    except ValueError:
        return ""
    if target.scheme != "https" or target.netloc.lower() != "github.com":
        return ""
    if target.query or target.fragment:
        return ""
    match = re.fullmatch(
        r"/([\w.-]+/[\w.-]+?)(?:\.git)?(?:/issues)?/?",
        target.path,
        re.ASCII | re.IGNORECASE,
    )
    if not match or any(part in {".", ".."} for part in match[1].split("/")):
        return ""
    return match[1]


def discover_repo(pkg: str) -> str:
    try:
        urls = metadata.metadata(pkg).get_all("Project-URL") or []
    except (metadata.PackageNotFoundError, OSError, ValueError):
        return ""
    choices: dict[str, set[str]] = {"issues": set(), "repository": set()}
    for field in urls:
        label, _, url = field.partition(",")
        key = re.sub("[^a-z]", "", label.lower())
        if key in {
            "issue",
            "issues",
            "tracker",
            "issuetracker",
            "bugs",
            "bugtracker",
            "bugreports",
        }:
            group = "issues"
        elif key in {"source", "sourcecode", "repository", "repo"}:
            group = "repository"
        else:
            continue
        # A declared external tracker takes precedence over a source mirror.
        choices[group].add(_github_repo(url))
    targets = choices["issues"] or choices["repository"]
    return next(iter(targets)) if len(targets) == 1 else ""
