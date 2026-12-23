"""Background file-system watcher with debouncing, worker queue, and retry handling."""

from __future__ import annotations

import os
import queue
import threading
from pathlib import Path
from typing import Callable

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from core.db import Database
from core.git_engine import SyncResult, sync_changes

_IGNORED_PARTS = {".git", "__pycache__", "node_modules", ".venv", "venv"}
_IGNORED_SUFFIXES = (".tmp", ".swp", ".swx", "~")


def _should_ignore(path_str: str) -> bool:
    p = Path(path_str)
    if any(part in _IGNORED_PARTS for part in p.parts):
        return True
    name = p.name
    if name.startswith("~$") or name.endswith(_IGNORED_SUFFIXES):
        return True
    return False


class _ProjectEventHandler(FileSystemEventHandler):
    """Forwards non-ignored FS events to the SyncManager debouncer."""

    def __init__(self, project_id: int, on_change: Callable[[int], None]) -> None:
        super().__init__()
        self.project_id = project_id
        self.on_change = on_change

    def on_any_event(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            return
        src = getattr(event, "src_path", "") or ""
        dest = getattr(event, "dest_path", "") or ""
        if _should_ignore(src) and (not dest or _should_ignore(dest)):
            return
        self.on_change(self.project_id)


class SyncManager:
    """Manages watchdog observers, 5s debouncing, and serialized background Git syncs."""

    def __init__(
        self,
        db: Database,
        debounce_seconds: float = 5.0,
        on_sync_callback: Callable[[int, SyncResult], None] | None = None,
    ) -> None:
        self.db = db
        self.debounce_seconds = debounce_seconds
        self.on_sync_callback = on_sync_callback

        self._observer = Observer()
        self._watches: dict[int, object] = {}
        self._timers: dict[int, threading.Timer] = {}
        self._retry_counts: dict[int, int] = {}
        self._lock = threading.Lock()
        self._queue: queue.Queue[tuple[int, str]] = queue.Queue()
        self._stop_event = threading.Event()
        self._worker = threading.Thread(target=self._worker_loop, daemon=True)

    def start(self) -> None:
        """Start the OS observer and background sync worker thread."""
        self._stop_event.clear()
        if not self._observer.is_alive():
            self._observer.start()
        if not self._worker.is_alive():
            self._worker = threading.Thread(target=self._worker_loop, daemon=True)
            self._worker.start()

        for proj in self.db.get_projects():
            if proj["status"] == "active" and os.path.isdir(proj["folder_path"]):
                self.watch_project(proj)

    def stop(self) -> None:
        """Stop all timers, observers, and the worker thread cleanly."""
        self._stop_event.set()
        with self._lock:
            for timer in self._timers.values():
                timer.cancel()
            self._timers.clear()
            self._watches.clear()

        self._queue.put((-1, "stop"))
        if self._observer.is_alive():
            self._observer.stop()
            self._observer.join(timeout=3)
        if self._worker.is_alive():
            self._worker.join(timeout=3)

    def watch_project(self, project: dict) -> None:
        """Start watching a project's folder if not already watched."""
        pid = int(project["id"])
        folder = project["folder_path"]
        if not os.path.isdir(folder):
            return

        with self._lock:
            if pid in self._watches:
                return
            handler = _ProjectEventHandler(pid, self._schedule_debounced_sync)
            watch = self._observer.schedule(handler, folder, recursive=True)
            self._watches[pid] = watch

    def unwatch_project(self, project_id: int) -> None:
        """Stop watching a project's folder and cancel pending timers."""
        with self._lock:
            timer = self._timers.pop(project_id, None)
            if timer:
                timer.cancel()
            watch = self._watches.pop(project_id, None)
            if watch is not None:
                try:
                    self._observer.unschedule(watch)
                except Exception:
                    pass

    def trigger_manual_sync(self, project_id: int) -> None:
        """Queue an immediate sync for a project."""
        with self._lock:
            timer = self._timers.pop(project_id, None)
            if timer:
                timer.cancel()
        self._queue.put((project_id, "manual_sync"))

    def _schedule_debounced_sync(self, project_id: int) -> None:
        if self._stop_event.is_set():
            return
        with self._lock:
            existing = self._timers.pop(project_id, None)
            if existing:
                existing.cancel()
            timer = threading.Timer(
                self.debounce_seconds, self._enqueue_auto_sync, args=(project_id,)
            )
            timer.daemon = True
            self._timers[project_id] = timer
            timer.start()

    def _enqueue_auto_sync(self, project_id: int) -> None:
        with self._lock:
            self._timers.pop(project_id, None)
        if not self._stop_event.is_set():
            self._queue.put((project_id, "auto_sync"))

    def _schedule_retry(self, project_id: int) -> None:
        if self._stop_event.is_set():
            return
        with self._lock:
            count = self._retry_counts.get(project_id, 0) + 1
            self._retry_counts[project_id] = count
            delay = min(30 * (2 ** (count - 1)), 300)
            existing = self._timers.pop(project_id, None)
            if existing:
                existing.cancel()
            timer = threading.Timer(
                delay, self._enqueue_auto_sync, args=(project_id,)
            )
            timer.daemon = True
            self._timers[project_id] = timer
            timer.start()

    def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                project_id, action = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue

            if project_id == -1 or self._stop_event.is_set():
                break

            project = self.db.get_project(project_id)
            if not project:
                continue
            if action == "auto_sync" and project["status"] != "active":
                continue

            result = sync_changes(project["folder_path"], project["branch"])
            if result.ok:
                self._retry_counts.pop(project_id, None)
                if result.files_changed > 0:
                    self.db.update_project_sync(project_id, result.commit_hash)
                    self.db.add_history(
                        project_id,
                        action,
                        "success",
                        result.message,
                        commit_hash=result.commit_hash,
                        files_changed=result.files_changed,
                    )
            else:
                if result.error_type == "network":
                    self.db.update_project_status(project_id, "active", result.message)
                    self.db.add_history(
                        project_id, action, "failed", result.message, commit_hash=result.commit_hash
                    )
                    self._schedule_retry(project_id)
                elif result.error_type in ("conflict", "auth"):
                    new_status = "conflict" if result.error_type == "conflict" else "error"
                    self.db.update_project_status(project_id, new_status, result.message)
                    self.unwatch_project(project_id)
                    self.db.add_history(
                        project_id,
                        result.error_type,
                        "failed",
                        result.message,
                        commit_hash=result.commit_hash,
                    )
                else:
                    self.db.update_project_status(project_id, "error", result.message)
                    self.db.add_history(
                        project_id, action, "failed", result.message, commit_hash=result.commit_hash
                    )

            if self.on_sync_callback and (result.files_changed > 0 or not result.ok):
                self.on_sync_callback(project_id, result)
