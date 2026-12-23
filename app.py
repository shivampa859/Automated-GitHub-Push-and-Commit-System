"""Entry point for the Automated GitHub Push and Commit System desktop app."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from core.db import Database
from core.watcher import SyncManager
from ui.main_window import MainWindow
from ui.tray import SystemTray


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Automated GitHub Push & Commit System")
    app.setQuitOnLastWindowClosed(False)

    db = Database()
    sync_manager = SyncManager(db, debounce_seconds=5.0)
    tray = SystemTray()
    window = MainWindow(db, sync_manager, tray)

    def show_window() -> None:
        window.show()
        window.raise_()
        window.activateWindow()

    def quit_app() -> None:
        sync_manager.stop()
        tray.hide()
        window.force_quit()
        app.quit()

    tray.open_requested.connect(show_window)
    tray.pause_all_requested.connect(window.pause_all)
    tray.resume_all_requested.connect(window.resume_all)
    tray.quit_requested.connect(quit_app)

    sync_manager.start()
    tray.show()
    window.show()

    exit_code = app.exec()
    sync_manager.stop()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
