"""Validation and availability checks for GitHub repository names."""

from __future__ import annotations

import re

from core.auth import get_credentials
from core.github_api import GitHubAPIError, check_repo_exists

_VALID_REPO_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def validate_repo_name(name: str) -> tuple[bool, str]:
    """Validate GitHub repository naming rules locally before API calls."""
    cleaned = name.strip()
    if not cleaned:
        return False, "Repository name cannot be empty."
    if len(cleaned) > 100:
        return False, "Repository name must be 100 characters or fewer."
    if cleaned in (".", ".."):
        return False, "Repository name cannot be '.' or '..'."
    if cleaned.endswith(".git"):
        return False, "Repository name should not end with '.git'."
    if not _VALID_REPO_RE.match(cleaned):
        return (
            False,
            "Use only letters, numbers, hyphens (-), underscores (_), or periods (.).",
        )
    return True, "Valid repository name."


def check_repo_availability(name: str) -> tuple[bool, str]:
    """Check local name validity and whether the repo already exists on GitHub."""
    valid, msg = validate_repo_name(name)
    if not valid:
        return False, msg

    username, token = get_credentials()
    if not username or not token:
        return False, "GitHub PAT is not configured. Save your token first."

    cleaned = name.strip()
    try:
        exists = check_repo_exists(username, cleaned)
    except GitHubAPIError as exc:
        return False, exc.message

    if exists:
        return False, f"Repository '{username}/{cleaned}' already exists on GitHub."
    return True, f"'{username}/{cleaned}' is available!"
