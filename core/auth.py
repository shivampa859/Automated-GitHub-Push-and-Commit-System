"""Secure GitHub Personal Access Token (PAT) storage via OS keyring."""

from __future__ import annotations

import json
import os
import tempfile
import urllib.error
import urllib.request
from contextlib import contextmanager
from typing import Iterator

import keyring

SERVICE_NAME = "AutomatedGitHubPushSync"
USERNAME_KEY = "github_username"
TOKEN_KEY = "github_pat"


def save_credentials(username: str, token: str) -> None:
    """Persist GitHub username and PAT in the OS credential store."""
    keyring.set_password(SERVICE_NAME, USERNAME_KEY, username.strip())
    keyring.set_password(SERVICE_NAME, TOKEN_KEY, token.strip())


def get_credentials() -> tuple[str | None, str | None]:
    """Retrieve stored GitHub username and PAT."""
    try:
        username = keyring.get_password(SERVICE_NAME, USERNAME_KEY)
        token = keyring.get_password(SERVICE_NAME, TOKEN_KEY)
        return username, token
    except Exception:
        return None, None


def clear_credentials() -> None:
    """Remove stored GitHub credentials."""
    for key in (USERNAME_KEY, TOKEN_KEY):
        try:
            keyring.delete_password(SERVICE_NAME, key)
        except keyring.errors.PasswordDeleteError:
            pass


def has_credentials() -> bool:
    """Return True if both username and PAT are stored."""
    username, token = get_credentials()
    return bool(username and token)


def verify_github_token(token: str) -> tuple[bool, str]:
    """Validate a GitHub PAT against the GitHub API and return (ok, login_or_error)."""
    cleaned = token.strip()
    if not cleaned:
        return False, "Token cannot be empty."

    req = urllib.request.Request(
        "https://api.github.com/user",
        headers={
            "Authorization": f"Bearer {cleaned}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "AutomatedGitHubPushSync/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            login = data.get("login")
            if not login:
                return False, "Could not read GitHub username from API response."
            return True, str(login)
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            return False, "Invalid or expired GitHub token (401 Unauthorized)."
        return False, f"GitHub API error: HTTP {exc.code}"
    except urllib.error.URLError as exc:
        return False, f"Network error while verifying token: {exc.reason}"
    except Exception as exc:  # pragma: no cover
        return False, f"Unexpected error: {exc}"


@contextmanager
def git_auth_env(
    username: str | None = None, token: str | None = None
) -> Iterator[dict[str, str]]:
    """Provide a subprocess env with a temporary GIT_ASKPASS helper.

    The PAT is never written into .git/config or passed as a CLI argument.
    """
    if username is None or token is None:
        stored_user, stored_token = get_credentials()
        username = username or stored_user
        token = token or stored_token

    if not username or not token:
        raise RuntimeError(
            "GitHub credentials not configured. Please save your GitHub PAT first."
        )

    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GCM_INTERACTIVE"] = "never"
    env["AGPS_GIT_USER"] = username
    env["AGPS_GIT_PASS"] = token

    is_windows = os.name == "nt"
    suffix = ".cmd" if is_windows else ".sh"
    fd, script_path = tempfile.mkstemp(prefix="agps_askpass_", suffix=suffix)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            if is_windows:
                f.write(
                    "@echo off\n"
                    "set prompt=%~1\n"
                    "echo %prompt% | findstr /I \"Username\" >nul\n"
                    "if %errorlevel%==0 (\n"
                    "  echo %AGPS_GIT_USER%\n"
                    ") else (\n"
                    "  echo %AGPS_GIT_PASS%\n"
                    ")\n"
                )
            else:
                f.write(
                    "#!/bin/sh\n"
                    "case \"$1\" in\n"
                    "  *Username*) echo \"$AGPS_GIT_USER\" ;;\n"
                    "  *) echo \"$AGPS_GIT_PASS\" ;;\n"
                    "esac\n"
                )
        if not is_windows:
            os.chmod(script_path, 0o700)

        env["GIT_ASKPASS"] = script_path
        yield env
    finally:
        try:
            os.remove(script_path)
        except OSError:
            pass
