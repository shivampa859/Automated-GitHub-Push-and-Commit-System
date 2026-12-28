"""Git CLI automation engine with initial setup, auto-sync, conflict & network handling."""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from core.auth import get_credentials, git_auth_env
from core.llm_commit import generate_commit_message

DEFAULT_GITIGNORE = """# Automated GitHub Sync default exclusions
.env
.env.*
__pycache__/
*.py[cod]
venv/
.venv/
node_modules/
.DS_Store
Thumbs.db
*.log
"""

_NETWORK_PATTERNS = (
    "could not resolve host",
    "failed to connect",
    "connection timed out",
    "unable to access",
    "network is unreachable",
    "ssl",
    "recv failure",
)

_AUTH_PATTERNS = (
    "authentication failed",
    "invalid username or password",
    "403",
    "permission to",
    "could not read username",
)


@dataclass
class SyncResult:
    ok: bool
    message: str
    commit_hash: str | None = None
    files_changed: int = 0
    error_type: str | None = None  # "network" | "auth" | "conflict" | "git" | None


def validate_repo_url(url: str) -> bool:
    """Validate GitHub repository URL (HTTPS or SSH)."""
    cleaned = url.strip()
    return bool(
        re.match(r"^https://github\.com/[\w.-]+/[\w.-]+(?:\.git)?/?$", cleaned)
        or re.match(r"^git@github\.com:[\w.-]+/[\w.-]+(?:\.git)?$", cleaned)
    )


def _run_git(
    folder_path: str | Path,
    args: list[str],
    env: dict[str, str] | None = None,
    timeout: int = 90,
) -> subprocess.CompletedProcess[str]:
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    cmd = ["git"]
    if env is not None:
        # Bypass global Windows Git Credential Manager so GIT_ASKPASS PAT is always used.
        cmd.extend(["-c", "credential.helper="])
    cmd.extend(args)
    return subprocess.run(
        cmd,
        cwd=str(folder_path),
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
        creationflags=creationflags,
    )


def _classify_git_error(stderr: str) -> str:
    lower = stderr.lower()
    if any(p in lower for p in _AUTH_PATTERNS):
        return "auth"
    if any(p in lower for p in _NETWORK_PATTERNS):
        return "network"
    if "conflict" in lower or "could not apply" in lower:
        return "conflict"
    return "git"


def ensure_gitignore(folder_path: str | Path) -> None:
    gitignore = Path(folder_path) / ".gitignore"
    if not gitignore.exists():
        gitignore.write_text(DEFAULT_GITIGNORE, encoding="utf-8")


def ensure_git_identity(folder_path: str | Path, username: str) -> None:
    name_res = _run_git(folder_path, ["config", "user.name"])
    if name_res.returncode != 0 or not name_res.stdout.strip():
        _run_git(folder_path, ["config", "user.name", username])

    email_res = _run_git(folder_path, ["config", "user.email"])
    if email_res.returncode != 0 or not email_res.stdout.strip():
        _run_git(
            folder_path,
            ["config", "user.email", f"{username}@users.noreply.github.com"],
        )


def get_head_hash(folder_path: str | Path) -> str | None:
    res = _run_git(folder_path, ["rev-parse", "--short", "HEAD"])
    if res.returncode == 0:
        return res.stdout.strip()
    return None


def _summarize_status(porcelain_output: str) -> tuple[int, str]:
    lines = [ln for ln in porcelain_output.splitlines() if ln.strip()]
    if not lines:
        return 0, ""

    added = modified = deleted = 0
    for ln in lines:
        code = ln[:2]
        if "?" in code or "A" in code:
            added += 1
        elif "D" in code:
            deleted += 1
        else:
            modified += 1

    parts = []
    if added:
        parts.append(f"{added} added")
    if modified:
        parts.append(f"{modified} modified")
    if deleted:
        parts.append(f"{deleted} deleted")
    summary = ", ".join(parts) if parts else f"{len(lines)} updated"
    return len(lines), f"Auto-sync: {summary}"


def initial_setup_and_push(
    folder_path: str | Path, repo_url: str, branch: str = "main"
) -> SyncResult:
    """Initialize git in folder, connect remote, and perform initial commit & push."""
    folder = Path(folder_path)
    if not folder.is_dir():
        return SyncResult(ok=False, message=f"Folder does not exist: {folder}", error_type="git")

    if not validate_repo_url(repo_url):
        return SyncResult(
            ok=False,
            message="Invalid GitHub repository URL. Use https://github.com/user/repo.git",
            error_type="git",
        )

    username, _ = get_credentials()
    if not username:
        return SyncResult(
            ok=False,
            message="GitHub token is not configured. Please save your PAT first.",
            error_type="auth",
        )

    if not (folder / ".git").exists():
        init_res = _run_git(folder, ["init", "-b", branch])
        if init_res.returncode != 0:
            init_res = _run_git(folder, ["init"])
            if init_res.returncode != 0:
                return SyncResult(ok=False, message=init_res.stderr.strip(), error_type="git")
            _run_git(folder, ["checkout", "-B", branch])
    else:
        _run_git(folder, ["checkout", "-B", branch])

    ensure_gitignore(folder)
    ensure_git_identity(folder, username)

    remote_check = _run_git(folder, ["remote", "get-url", "origin"])
    if remote_check.returncode == 0:
        _run_git(folder, ["remote", "set-url", "origin", repo_url.strip()])
    else:
        _run_git(folder, ["remote", "add", "origin", repo_url.strip()])

    status_res = _run_git(folder, ["status", "--porcelain"])
    files_changed, _ = _summarize_status(status_res.stdout)

    if files_changed > 0:
        add_res = _run_git(folder, ["add", "-A"])
        if add_res.returncode != 0:
            return SyncResult(ok=False, message=add_res.stderr.strip(), error_type="git")
        commit_res = _run_git(
            folder, ["commit", "-m", "Initial commit via Automated GitHub Sync"]
        )
        if commit_res.returncode != 0 and "nothing to commit" not in commit_res.stdout.lower():
            return SyncResult(ok=False, message=commit_res.stderr.strip(), error_type="git")

    head_hash = get_head_hash(folder)
    try:
        with git_auth_env() as env:
            if not head_hash:
                ls_res = _run_git(
                    folder, ["ls-remote", "--heads", "origin", branch], env=env
                )
                if ls_res.returncode == 0 and ls_res.stdout.strip():
                    fetch_res = _run_git(folder, ["fetch", "origin", branch], env=env)
                    if fetch_res.returncode == 0:
                        _run_git(
                            folder, ["checkout", "-B", branch, f"origin/{branch}"]
                        )
                        return SyncResult(
                            ok=True,
                            message="Connected repository and pulled initial remote files.",
                            commit_hash=get_head_hash(folder),
                            files_changed=0,
                        )
                return SyncResult(
                    ok=True,
                    message="Connected repository (folder is empty; waiting for first file).",
                    commit_hash=None,
                    files_changed=0,
                )

            push_res = _run_git(folder, ["push", "-u", "origin", branch], env=env)
            if push_res.returncode != 0:
                err = (push_res.stderr or push_res.stdout).strip()
                err_type = _classify_git_error(err)
                if (
                    "rejected" in err.lower()
                    or "fetch first" in err.lower()
                    or "non-fast-forward" in err.lower()
                ):
                    pull_res = _run_git(
                        folder, ["pull", "--rebase", "origin", branch], env=env
                    )
                    if pull_res.returncode != 0:
                        _run_git(folder, ["rebase", "--abort"])
                        fetch_res = _run_git(folder, ["fetch", "origin", branch], env=env)
                        if fetch_res.returncode != 0:
                            return SyncResult(
                                ok=False,
                                message=(fetch_res.stderr or fetch_res.stdout).strip(),
                                error_type=_classify_git_error(fetch_res.stderr),
                            )
                        merge_res = _run_git(
                            folder,
                            [
                                "merge",
                                f"origin/{branch}",
                                "--allow-unrelated-histories",
                                "--no-edit",
                            ],
                        )
                        if merge_res.returncode != 0:
                            _run_git(folder, ["merge", "--abort"])
                            return SyncResult(
                                ok=False,
                                message=(
                                    "Remote and local both modified the same files "
                                    "(e.g. README.md or .gitignore). Please resolve manually."
                                ),
                                error_type="conflict",
                            )
                    push_retry = _run_git(
                        folder, ["push", "-u", "origin", branch], env=env
                    )
                    if push_retry.returncode == 0:
                        return SyncResult(
                            ok=True,
                            message=f"Initial push succeeded ({files_changed} files).",
                            commit_hash=get_head_hash(folder),
                            files_changed=files_changed,
                        )
                    err = (push_retry.stderr or push_retry.stdout).strip()
                    err_type = _classify_git_error(err)
                return SyncResult(ok=False, message=err, error_type=err_type)
    except subprocess.TimeoutExpired:
        return SyncResult(
            ok=False, message="Git push timed out (network issue).", error_type="network"
        )
    except RuntimeError as exc:
        return SyncResult(ok=False, message=str(exc), error_type="auth")

    return SyncResult(
        ok=True,
        message=f"Initial push succeeded ({files_changed} files).",
        commit_hash=head_hash,
        files_changed=files_changed,
    )


def sync_changes(folder_path: str | Path, branch: str = "main") -> SyncResult:
    """Stage, commit, rebase if needed, and push local changes to GitHub."""
    folder = Path(folder_path)
    if not (folder / ".git").exists():
        return SyncResult(
            ok=False,
            message="Git repository not initialized in folder.",
            error_type="git",
        )

    status_res = _run_git(folder, ["status", "--porcelain"])
    if status_res.returncode != 0:
        return SyncResult(ok=False, message=status_res.stderr.strip(), error_type="git")

    files_changed, commit_msg = _summarize_status(status_res.stdout)
    if files_changed == 0:
        return SyncResult(ok=True, message="No changes to sync.", files_changed=0)

    username, _ = get_credentials()
    if username:
        ensure_git_identity(folder, username)

    add_res = _run_git(folder, ["add", "-A"])
    if add_res.returncode != 0:
        return SyncResult(ok=False, message=add_res.stderr.strip(), error_type="git")

    diff_res = _run_git(folder, ["diff", "--cached", "--unified=2"])
    diff_text = diff_res.stdout if diff_res.returncode == 0 else status_res.stdout
    commit_msg = generate_commit_message(diff_text, fallback_msg=commit_msg)

    commit_res = _run_git(folder, ["commit", "-m", commit_msg])
    if commit_res.returncode != 0:
        err = (commit_res.stderr or commit_res.stdout).strip()
        if "nothing to commit" in err.lower():
            return SyncResult(ok=True, message="No changes to commit.", files_changed=0)
        return SyncResult(ok=False, message=err, error_type="git")

    commit_hash = get_head_hash(folder)

    try:
        with git_auth_env() as env:
            push_res = _run_git(folder, ["push", "origin", branch], env=env)
            if push_res.returncode != 0:
                err = (push_res.stderr or push_res.stdout).strip()
                if "rejected" in err.lower() or "fetch first" in err.lower() or "non-fast-forward" in err.lower():
                    pull_res = _run_git(
                        folder, ["pull", "--rebase", "origin", branch], env=env
                    )
                    if pull_res.returncode != 0:
                        _run_git(folder, ["rebase", "--abort"])
                        return SyncResult(
                            ok=False,
                            message="Merge conflict detected during pull --rebase. Sync paused.",
                            commit_hash=commit_hash,
                            files_changed=files_changed,
                            error_type="conflict",
                        )
                    push_retry = _run_git(folder, ["push", "origin", branch], env=env)
                    if push_retry.returncode != 0:
                        retry_err = (push_retry.stderr or push_retry.stdout).strip()
                        return SyncResult(
                            ok=False,
                            message=retry_err,
                            commit_hash=commit_hash,
                            files_changed=files_changed,
                            error_type=_classify_git_error(retry_err),
                        )
                    commit_hash = get_head_hash(folder)
                else:
                    return SyncResult(
                        ok=False,
                        message=err,
                        commit_hash=commit_hash,
                        files_changed=files_changed,
                        error_type=_classify_git_error(err),
                    )
    except subprocess.TimeoutExpired:
        return SyncResult(
            ok=False,
            message="Network timeout while pushing. Will retry automatically.",
            commit_hash=commit_hash,
            files_changed=files_changed,
            error_type="network",
        )
    except RuntimeError as exc:
        return SyncResult(
            ok=False,
            message=str(exc),
            commit_hash=commit_hash,
            files_changed=files_changed,
            error_type="auth",
        )

    return SyncResult(
        ok=True,
        message=commit_msg,
        commit_hash=commit_hash,
        files_changed=files_changed,
    )
