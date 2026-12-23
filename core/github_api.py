"""GitHub REST API client reusing the existing Keyring PAT authentication."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from core.auth import get_credentials

GITHUB_API_BASE = "https://api.github.com"

FALLBACK_GITIGNORE_TEMPLATES = [
    "Python",
    "Java",
    "Node",
    "C++",
    "Django",
    "Go",
    "Rust",
    "VisualStudio",
]

FALLBACK_LICENSES = [
    {"key": "mit", "name": "MIT License"},
    {"key": "apache-2.0", "name": "Apache License 2.0"},
    {"key": "gpl-3.0", "name": "GNU General Public License v3.0"},
    {"key": "bsd-3-clause", "name": "BSD 3-Clause \"New\" or \"Revised\" License"},
]


class GitHubAPIError(Exception):
    """Structured error raised by GitHub REST API calls."""

    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        is_auth_error: bool = False,
        is_rate_limit: bool = False,
        is_conflict: bool = False,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.is_auth_error = is_auth_error
        self.is_rate_limit = is_rate_limit
        self.is_conflict = is_conflict


def _require_credentials() -> tuple[str, str]:
    username, token = get_credentials()
    if not username or not token:
        raise GitHubAPIError(
            "GitHub Personal Access Token is not configured. Please save your PAT first.",
            status_code=401,
            is_auth_error=True,
        )
    return username, token


def _api_request(
    method: str,
    path: str,
    payload: dict[str, Any] | None = None,
    timeout: int = 15,
) -> tuple[int, Any]:
    _, token = _require_credentials()
    url = path if path.startswith("https://") else f"{GITHUB_API_BASE}{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "AutoGitHubSync/1.0",
    }
    if data is not None:
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            parsed = json.loads(raw) if raw else {}
            return resp.status, parsed
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", errors="replace")
            err_json = json.loads(body) if body else {}
        except Exception:
            err_json = {}

        gh_msg = err_json.get("message") or f"GitHub API HTTP {exc.code}"
        errors = err_json.get("errors") or []
        if isinstance(errors, list) and errors:
            details = "; ".join(
                e.get("message", str(e)) if isinstance(e, dict) else str(e)
                for e in errors
            )
            gh_msg = f"{gh_msg}: {details}"

        remaining = exc.headers.get("X-RateLimit-Remaining") if exc.headers else None
        is_rate_limit = exc.code == 429 or (exc.code == 403 and remaining == "0")
        is_auth = exc.code == 401 or (exc.code == 403 and not is_rate_limit)
        is_conflict = exc.code == 422 and "already exists" in gh_msg.lower()

        if exc.code == 403 and not is_rate_limit:
            gh_msg = (
                f"{gh_msg}. Ensure your PAT has 'repo' scope (Classic) or "
                "'Administration: Read and write' permission (Fine-grained)."
            )
        elif is_rate_limit:
            gh_msg = "GitHub API rate limit exceeded. Please wait and try again."

        raise GitHubAPIError(
            gh_msg,
            status_code=exc.code,
            is_auth_error=is_auth,
            is_rate_limit=is_rate_limit,
            is_conflict=is_conflict,
        ) from exc
    except urllib.error.URLError as exc:
        raise GitHubAPIError(f"Network error contacting GitHub: {exc.reason}") from exc


def check_repo_exists(owner: str, repo_name: str) -> bool:
    """Return True if owner/repo_name exists on GitHub, False if 404."""
    safe_owner = urllib.parse.quote(owner, safe="")
    safe_repo = urllib.parse.quote(repo_name, safe="")
    try:
        _api_request("GET", f"/repos/{safe_owner}/{safe_repo}")
        return True
    except GitHubAPIError as exc:
        if exc.status_code == 404:
            return False
        raise


def list_gitignore_templates() -> list[str]:
    """Fetch available .gitignore templates from GitHub, with safe fallback."""
    try:
        _, data = _api_request("GET", "/gitignore/templates")
        if isinstance(data, list) and data:
            return [str(item) for item in data]
    except GitHubAPIError:
        pass
    return list(FALLBACK_GITIGNORE_TEMPLATES)


def list_licenses() -> list[dict[str, str]]:
    """Fetch common open-source licenses from GitHub, with safe fallback."""
    try:
        _, data = _api_request("GET", "/licenses")
        if isinstance(data, list) and data:
            return [
                {"key": str(item["key"]), "name": str(item["name"])}
                for item in data
                if "key" in item and "name" in item
            ]
    except GitHubAPIError:
        pass
    return list(FALLBACK_LICENSES)


def create_repository(
    name: str,
    description: str = "",
    private: bool = False,
    auto_init: bool = False,
    gitignore_template: str | None = None,
    license_template: str | None = None,
) -> dict[str, Any]:
    """Create a new GitHub repository under the authenticated user."""
    payload: dict[str, Any] = {
        "name": name.strip(),
        "description": description.strip(),
        "private": bool(private),
        "auto_init": bool(auto_init or gitignore_template or license_template),
    }
    if gitignore_template:
        payload["gitignore_template"] = gitignore_template
    if license_template:
        payload["license_template"] = license_template

    _, data = _api_request("POST", "/user/repos", payload=payload)
    return data


def list_user_repositories(per_page: int = 100) -> list[dict[str, Any]]:
    """List repositories owned by the authenticated user."""
    _, data = _api_request(
        "GET", f"/user/repos?affiliation=owner&sort=updated&per_page={per_page}"
    )
    return data if isinstance(data, list) else []


def get_repository(owner: str, repo_name: str) -> dict[str, Any]:
    """Fetch metadata for a specific repository."""
    safe_owner = urllib.parse.quote(owner, safe="")
    safe_repo = urllib.parse.quote(repo_name, safe="")
    _, data = _api_request("GET", f"/repos/{safe_owner}/{safe_repo}")
    return data


def update_repository(
    owner: str,
    repo_name: str,
    description: str | None = None,
    private: bool | None = None,
) -> dict[str, Any]:
    """Update description and/or visibility for an existing repository."""
    payload: dict[str, Any] = {}
    if description is not None:
        payload["description"] = description.strip()
    if private is not None:
        payload["private"] = bool(private)

    safe_owner = urllib.parse.quote(owner, safe="")
    safe_repo = urllib.parse.quote(repo_name, safe="")
    _, data = _api_request("PATCH", f"/repos/{safe_owner}/{safe_repo}", payload=payload)
    return data
