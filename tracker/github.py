"""The only module that talks to GitHub. Cache complete, successful results."""

import os
from dataclasses import dataclass
from datetime import datetime, timedelta

import requests
from django.core.cache import cache
from django.utils import timezone
from django.utils.dateparse import parse_datetime

API = "https://api.github.com/repos"
TTL = 10 * 60


class GitHubError(Exception):
    """A user-facing error. No partial history should be used for grading."""


@dataclass(frozen=True)
class Commit:
    date: datetime
    message: str
    login: str | None


def _access_error(response):
    """Use GitHub's response headers to display a local retry time."""
    headers = response.headers
    retry = headers.get("Retry-After")
    reset = headers.get("X-RateLimit-Reset")
    wait_until = None
    try:
        if isinstance(retry, str) and retry.isdecimal():
            wait_until = timezone.now() + timedelta(seconds=int(retry))
        elif headers.get("X-RateLimit-Remaining") == "0" and isinstance(reset, str):
            wait_until = datetime.fromtimestamp(int(reset), tz=timezone.get_current_timezone())
    except (ValueError, OverflowError, OSError):
        pass
    if wait_until is not None:
        local = timezone.localtime(wait_until).strftime("%d %b %Y, %I:%M:%S %p %Z")
        return f"GitHub request limit reached. Try again after {local}."
    return "GitHub denied access or the API limit was reached. Try again later."


def _get(url, *, history=False):
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "Student-Project-Tracker-Lab",
    }
    # Optional for public repositories. Never put an actual token in the file.
    token = os.environ.get("TRACKER_GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        response = requests.get(url, timeout=(10, 18), headers=headers)
    except requests.RequestException as exc:
        raise GitHubError("Cannot reach GitHub. Check your connection and retry.") from exc

    if response.status_code == 401:
        raise GitHubError(
            "GitHub rejected the token. Check its value or expiration and restart."
        )
    if response.status_code in (403, 429):
        raise GitHubError(_access_error(response))
    if response.status_code == 404:
        raise GitHubError("Repository not found or private. Check the owner/repo spelling.")
    try:
        data = response.json()
    except ValueError as exc:
        raise GitHubError("GitHub returned an unreadable response.") from exc

    # GitHub returns 409 for an initialized repository with no commits.
    if (
        history
        and response.status_code == 409
        and isinstance(data, dict)
        and "repository is empty" in str(data.get("message", "")).lower()
    ):
        return [], False
    if response.status_code != 200:
        raise GitHubError(f"GitHub error {response.status_code}. Try again later.")
    return data, "next" in response.links


def public_repo(repo):
    """Validate the repository and return its canonical name, including after a rename."""
    key = "repo:" + repo.lower()
    name = cache.get(key)
    if name is not None:
        return name
    data, _ = _get(f"{API}/{repo}")
    if not isinstance(data, dict) or data.get("private") is not False:
        raise GitHubError("Choose a public GitHub repository.")
    name = data.get("full_name")
    if not isinstance(name, str) or not name:
        raise GitHubError("GitHub did not return a valid repository name.")
    cache.set(key, name, TTL)
    cache.set("repo:" + name.lower(), name, TTL)
    return name


def get_commits(repo):
    """Read every page of the default branch, including unlinked Git authors."""
    key = "commits:" + repo.lower()
    saved = cache.get(key)
    if saved is not None:
        return saved

    commits = {}
    page = 1
    while True:
        url = f"{API}/{repo}/commits?per_page=100"
        if page > 1:
            url += f"&page={page}"
        rows, more = _get(url, history=True)
        if not isinstance(rows, list) or (not rows and (page > 1 or more)):
            raise GitHubError("GitHub returned an incomplete commit list. Please retry.")
        try:
            for item in rows:
                details = item["commit"]
                date = parse_datetime(details["author"]["date"])
                author = item["author"]
                login = None if author is None else author["login"]
                sha, message = item["sha"], details["message"]
                if (
                    date is None
                    or timezone.is_naive(date)
                    or not isinstance(message, str)
                    or not isinstance(sha, str)
                    or not sha
                    or (login is not None and not isinstance(login, str))
                ):
                    raise ValueError
                commits[sha] = Commit(date, message, login)
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise GitHubError(
                "GitHub returned incomplete commit details. Please retry."
            ) from exc
        if not more:
            break
        page += 1

    result = sorted(commits.values(), key=lambda c: c.date, reverse=True)
    cache.set(key, result, TTL)
    return result


def run_with_token():
    """Optional local lab shortcut. Run from the folder containing manage.py."""
    import subprocess
    import sys
    from getpass import getpass
    from pathlib import Path

    manage = Path(__file__).resolve().parents[1] / "manage.py"
    if not manage.is_file():
        raise SystemExit("Place this file inside the tracker folder next to views.py.")
    if not sys.stdin.isatty():
        raise SystemExit("Use a local interactive terminal to enter your GitHub token.")
    token = getpass("GitHub token (hidden, Enter for anonymous mode): ").strip()
    env = os.environ.copy()
    if token:
        env["TRACKER_GITHUB_TOKEN"] = token
    else:
        env.pop("TRACKER_GITHUB_TOKEN", None)
    try:
        return subprocess.run([sys.executable, str(manage), "runserver"], env=env).returncode
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(run_with_token())
