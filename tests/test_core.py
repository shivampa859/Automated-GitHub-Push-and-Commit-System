"""Unit and integration tests for core DB, Git engine, and watcher logic."""

from __future__ import annotations

from contextlib import nullcontext
import os
import subprocess
from pathlib import Path
from unittest.mock import patch

from core.db import Database
from core.git_engine import (
    _summarize_status,
    ensure_gitignore,
    sync_changes,
    validate_repo_url,
)
from core.watcher import _should_ignore


def test_database_crud_and_history(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    pid = db.add_project(str(tmp_path / "proj1"), "https://github.com/user/proj1.git")
    projects = db.get_projects()
    assert len(projects) == 1
    assert projects[0]["status"] == "active"

    db.update_project_status(pid, "paused")
    assert db.get_project(pid)["status"] == "paused"

    db.update_project_sync(pid, "abc1234")
    assert db.get_project(pid)["last_commit_hash"] == "abc1234"

    db.add_history(pid, "auto_sync", "success", "Auto-sync: 1 added", "abc1234", 1)
    hist = db.get_history(pid)
    assert len(hist) == 1
    assert hist[0]["commit_hash"] == "abc1234"

    db.remove_project(pid)
    assert db.get_projects() == []
    assert db.get_history(pid) == []


def test_validate_repo_url() -> None:
    assert validate_repo_url("https://github.com/octocat/Hello-World.git")
    assert validate_repo_url("https://github.com/octocat/Hello-World")
    assert validate_repo_url("git@github.com:octocat/Hello-World.git")
    assert not validate_repo_url("https://gitlab.com/user/repo.git")
    assert not validate_repo_url("not-a-url")


def test_summarize_status_and_ignore() -> None:
    porcelain = "?? new.py\n M app.py\n D old.py\n"
    count, msg = _summarize_status(porcelain)
    assert count == 3
    assert "1 added" in msg
    assert "1 modified" in msg
    assert "1 deleted" in msg

    assert _should_ignore("C:/proj/.git/index")
    assert _should_ignore("C:/proj/__pycache__/a.pyc")
    assert _should_ignore("C:/proj/file.tmp")
    assert not _should_ignore("C:/proj/src/main.py")


def test_sync_changes_with_local_bare_remote(tmp_path: Path) -> None:
    bare_remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", str(bare_remote)], check=True)

    local_repo = tmp_path / "local_proj"
    local_repo.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=local_repo, check=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=local_repo, check=True)
    subprocess.run(
        ["git", "config", "user.email", "tester@example.com"], cwd=local_repo, check=True
    )
    subprocess.run(
        ["git", "remote", "add", "origin", str(bare_remote)], cwd=local_repo, check=True
    )

    ensure_gitignore(local_repo)
    (local_repo / "hello.py").write_text("print('v1')\n", encoding="utf-8")

    with patch("core.git_engine.get_credentials", return_value=("Tester", "fake_pat")), patch(
        "core.git_engine.git_auth_env",
        side_effect=lambda *a, **kw: nullcontext(os.environ.copy()),
    ):
        res1 = sync_changes(local_repo, branch="main")
        assert res1.ok, res1.message
        assert res1.files_changed == 2
        assert res1.commit_hash is not None

        # Modify a file and sync again
        (local_repo / "hello.py").write_text("print('v2')\n", encoding="utf-8")
        res2 = sync_changes(local_repo, branch="main")
        assert res2.ok, res2.message
        assert res2.files_changed == 1
        assert "1 modified" in res2.message
