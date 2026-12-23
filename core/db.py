
"""SQLite database manager for projects, sync history, and app settings."""

from __future__ import annotations

import os
import sys
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def get_app_data_dir() -> Path:
    """Return persistent data directory next to the EXE or project root."""

    if getattr(sys, "frozen", False):
        # Running as a packaged PyInstaller executable
        base_dir = Path(sys.executable).resolve().parent
    else:
        # Running from Python source
        base_dir = Path(__file__).resolve().parent.parent

    data_dir = base_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    return data_dir


class Database:
    """Thread-safe SQLite wrapper for Auto GitHub Sync."""

    def __init__(self, db_path: str | Path | None = None) -> None:

        if db_path is None:
            db_path = get_app_data_dir() / "autosync.db"
        else:
            db_path = Path(db_path)
            db_path.parent.mkdir(parents=True, exist_ok=True)

        self.db_path = str(db_path)
        self._lock = threading.Lock()

        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            self.db_path,
            check_same_thread=False
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")

        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    folder_path TEXT NOT NULL UNIQUE,
                    repo_url TEXT NOT NULL,
                    branch TEXT NOT NULL DEFAULT 'main',
                    status TEXT NOT NULL DEFAULT 'active',
                    last_sync_at TEXT,
                    last_commit_hash TEXT,
                    last_error TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sync_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id INTEGER NOT NULL,
                    timestamp TEXT NOT NULL,
                    action TEXT NOT NULL,
                    commit_hash TEXT,
                    files_changed INTEGER DEFAULT 0,
                    status TEXT NOT NULL,
                    message TEXT,
                    FOREIGN KEY (project_id)
                        REFERENCES projects(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )

    def add_project(
        self, folder_path: str, repo_url: str, branch: str = "main"
    ) -> int:

        norm_path = os.path.normpath(os.path.abspath(folder_path))
        name = Path(norm_path).name or norm_path
        now = _utc_now_iso()

        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO projects
                    (name, folder_path, repo_url, branch, status, created_at)
                VALUES (?, ?, ?, ?, 'active', ?)
                """,
                (name, norm_path, repo_url.strip(), branch.strip() or "main", now),
            )

            return int(cur.lastrowid)

    def get_projects(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM projects ORDER BY id DESC"
            ).fetchall()

            return [dict(r) for r in rows]

    def get_project(self, project_id: int) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM projects WHERE id = ?", (project_id,)
            ).fetchone()

            return dict(row) if row else None

    def update_project_status(
        self, project_id: int, status: str, last_error: str | None = None
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE projects
                SET status = ?, last_error = ?
                WHERE id = ?
                """,
                (status, last_error, project_id),
            )

    def update_project_sync(
        self, project_id: int, commit_hash: str | None, sync_time: str | None = None
    ) -> None:

        ts = sync_time or _utc_now_iso()

        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE projects
                SET last_sync_at = ?, last_commit_hash = ?, last_error = NULL
                WHERE id = ?
                """,
                (ts, commit_hash, project_id),
            )

    def remove_project(self, project_id: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "DELETE FROM projects WHERE id = ?", (project_id,)
            )

    def add_history(
        self,
        project_id: int,
        action: str,
        status: str,
        message: str,
        commit_hash: str | None = None,
        files_changed: int = 0,
    ) -> int:

        now = _utc_now_iso()

        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO sync_history
                    (project_id, timestamp, action, commit_hash,
                     files_changed, status, message)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (project_id, now, action, commit_hash, files_changed, status, message),
            )

            return int(cur.lastrowid)

    def get_history(
        self, project_id: int | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:

        with self._lock, self._connect() as conn:

            if project_id is not None:
                rows = conn.execute(
                    """
                    SELECT h.*, p.name AS project_name
                    FROM sync_history h
                    JOIN projects p ON p.id = h.project_id
                    WHERE h.project_id = ?
                    ORDER BY h.id DESC
                    LIMIT ?
                    """,
                    (project_id, limit),
                ).fetchall()

            else:
                rows = conn.execute(
                    """
                    SELECT h.*, p.name AS project_name
                    FROM sync_history h
                    JOIN projects p ON p.id = h.project_id
                    ORDER BY h.id DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()

            return [dict(r) for r in rows]

    def get_setting(
        self, key: str, default: str | None = None
    ) -> str | None:

        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM settings WHERE key = ?", (key,)
            ).fetchone()

            return str(row["value"]) if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO settings (key, value)
                VALUES (?, ?)
                ON CONFLICT(key)
                DO UPDATE SET value = excluded.value
                """,
                (key, value),
            )
