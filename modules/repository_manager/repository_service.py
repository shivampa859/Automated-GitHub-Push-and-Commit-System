"""Service layer for creating, connecting, and managing GitHub repositories."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from core.auth import get_credentials
from core.db import Database
from core.git_engine import SyncResult, initial_setup_and_push
from core.github_api import (
    GitHubAPIError,
    create_repository,
    list_gitignore_templates,
    list_licenses,
    list_user_repositories,
    update_repository,
)
from core.watcher import SyncManager
from modules.repository_manager.repository_validator import validate_repo_name


@dataclass
class RepoCreationRequest:
    name: str
    description: str = ""
    private: bool = False
    auto_init: bool = False
    gitignore_template: str | None = None
    license_template: str | None = None
    default_branch: str = "main"


def get_template_options() -> tuple[list[str], list[dict[str, str]]]:
    """Return available .gitignore templates and license options."""
    return list_gitignore_templates(), list_licenses()


def create_github_repository(req: RepoCreationRequest) -> dict[str, Any]:
    """Validate and create a GitHub repository via REST API."""
    valid, msg = validate_repo_name(req.name)
    if not valid:
        raise GitHubAPIError(msg, status_code=422)

    repo = create_repository(
        name=req.name,
        description=req.description,
        private=req.private,
        auto_init=req.auto_init,
        gitignore_template=req.gitignore_template,
        license_template=req.license_template,
    )
    return repo


def connect_repository_to_local_folder(
    db: Database,
    sync_manager: SyncManager,
    folder_path: str,
    repo_url: str,
    branch: str = "main",
) -> tuple[SyncResult, int | None]:
    """Connect a local folder to a GitHub repo, push safely, and start watching."""
    res = initial_setup_and_push(folder_path, repo_url, branch=branch)
    if not res.ok:
        return res, None

    pid = db.add_project(folder_path, repo_url, branch)
    if res.commit_hash:
        db.update_project_sync(pid, res.commit_hash)
    db.add_history(
        pid,
        "initial_push",
        "success",
        res.message,
        commit_hash=res.commit_hash,
        files_changed=res.files_changed,
    )
    proj = db.get_project(pid)
    if proj:
        sync_manager.watch_project(proj)
    return res, pid


def fetch_user_repositories() -> list[dict[str, Any]]:
    """Return repositories owned by the authenticated user."""
    return list_user_repositories()


def update_existing_repository(
    repo_name: str,
    owner: str | None = None,
    description: str | None = None,
    private: bool | None = None,
) -> dict[str, Any]:
    """Update description and/or visibility of an existing repository."""
    if not owner:
        username, _ = get_credentials()
        if not username:
            raise GitHubAPIError(
                "GitHub PAT is not configured.", status_code=401, is_auth_error=True
            )
        owner = username
    return update_repository(
        owner=owner,
        repo_name=repo_name,
        description=description,
        private=private,
    )
