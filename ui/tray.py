"""System tray icon and menu for background execution."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon


def create_app_icon() -> QIcon:
    """Create a crisp programmatic tray/window icon."""
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    painter.setBrush(QColor("#2563EB"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(4, 4, 56, 56)

    pen = QPen(QColor("#FFFFFF"))
    pen.setWidth(5)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    painter.drawArc(16, 16, 32, 32, 30 * 16, 140 * 16)
    painter.drawArc(16, 16, 32, 32, 210 * 16, 140 * 16)

    painter.end()
    return QIcon(pixmap)


class SystemTray(QSystemTrayIcon):
    """System tray controller that keeps the app running when the dashboard closes."""

    open_requested = Signal()
    pause_all_requested = Signal()
    resume_all_requested = Signal()
    quit_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(create_app_icon(), parent)
        self.setToolTip("Automated GitHub Push & Commit System")

        menu = QMenu()
        open_action = QAction("Open Dashboard", menu)
        open_action.triggered.connect(self.open_requested.emit)
        menu.addAction(open_action)

        menu.addSeparator()

        pause_action = QAction("Pause All Syncs", menu)
        pause_action.triggered.connect(self.pause_all_requested.emit)
        menu.addAction(pause_action)

        resume_action = QAction("Resume All Syncs", menu)
        resume_action.triggered.connect(self.resume_all_requested.emit)
        menu.addAction(resume_action)

        menu.addSeparator()

        quit_action = QAction("Quit Completely", menu)
        quit_action.triggered.connect(self.quit_requested.emit)
        menu.addAction(quit_action)

        self.setContextMenu(menu)
        self.activated.connect(self._on_activated)

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.DoubleClick,
            QSystemTrayIcon.ActivationReason.Trigger,
        ):
            self.open_requested.emit()

    def notify(self, title: str, message: str, is_error: bool = False) -> None:
        icon = (
            QSystemTrayIcon.MessageIcon.Warning
            if is_error
            else QSystemTrayIcon.MessageIcon.Information
        )
        self.showMessage(title, message, icon, 4000)
