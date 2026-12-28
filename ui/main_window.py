"""Main PySide6 dashboard window for managing connected repositories and sync logs."""

from __future__ import annotations

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.auth import clear_credentials, get_credentials, save_credentials, verify_github_token
from core.db import Database
from core.git_engine import SyncResult, initial_setup_and_push
from core.llm_commit import (
    DEFAULT_MODELS,
    clear_ai_api_key,
    get_ai_api_key,
    get_ai_settings,
    save_ai_api_key,
    save_ai_settings,
)
from core.watcher import SyncManager
from ui.repository_dialog import CreateRepositoryDialog, ManageRepositoriesDialog
from ui.tray import create_app_icon


class _InitialPushWorker(QThread):
    finished_with_result = Signal(str, str, str, object)

    def __init__(self, folder_path: str, repo_url: str, branch: str) -> None:
        super().__init__()
        self.folder_path = folder_path
        self.repo_url = repo_url
        self.branch = branch

    def run(self) -> None:
        res = initial_setup_and_push(self.folder_path, self.repo_url, self.branch)
        self.finished_with_result.emit(self.folder_path, self.repo_url, self.branch, res)


class _SyncBridge(QObject):
    """Thread-safe signal bridge from SyncManager worker thread to Qt UI thread."""

    sync_completed = Signal(int, object)


class TokenDialog(QDialog):
    """Dialog for configuring and verifying the GitHub Personal Access Token."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("GitHub Token Settings")
        self.setMinimumWidth(440)

        layout = QVBoxLayout(self)
        info = QLabel(
            "Enter your GitHub Personal Access Token (Classic with 'repo' scope, or "
            "Fine-grained with Contents Read/Write). It will be stored securely in "
            "Windows Credential Manager."
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        form = QFormLayout()
        self.token_input = QLineEdit()
        self.token_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_input.setPlaceholderText("ghp_... or github_pat_...")
        form.addRow("GitHub PAT:", self.token_input)
        layout.addLayout(form)

        username, existing_token = get_credentials()
        if existing_token:
            self.token_input.setText(existing_token)
        self.status_label = QLabel(
            f"Currently signed in as: @{username}" if username else "No token saved yet."
        )
        layout.addWidget(self.status_label)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        clear_btn = buttons.addButton("Clear Token", QDialogButtonBox.ButtonRole.ResetRole)
        clear_btn.clicked.connect(self._on_clear)
        buttons.accepted.connect(self._on_save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _on_clear(self) -> None:
        clear_credentials()
        self.token_input.clear()
        self.status_label.setText("Saved token cleared.")

    def _on_save(self) -> None:
        token = self.token_input.text().strip()
        if not token:
            QMessageBox.warning(self, "Missing Token", "Please enter a GitHub token.")
            return

        self.status_label.setText("Verifying token with GitHub...")
        ok, info = verify_github_token(token)
        if not ok:
            self.status_label.setText("Verification failed.")
            QMessageBox.critical(self, "Token Verification Failed", info)
            return

        save_credentials(info, token)
        QMessageBox.information(
            self, "Token Saved", f"Verified and saved securely for @{info}."
        )
        self.accept()


class AICommitDialog(QDialog):
    """Compact dialog for configuring LLM API key and model for auto commit titles."""

    def __init__(self, db: Database, parent=None) -> None:
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("AI Commit Title Settings")
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        info = QLabel(
            "Optionally use an LLM (Gemini or OpenAI) to generate short descriptive "
            "commit titles from your code diff. Falls back to file counts if disabled or offline."
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        settings = get_ai_settings(self.db)
        self.enable_check = QCheckBox("Enable AI-generated commit titles")
        self.enable_check.setChecked(settings["enabled"])
        layout.addWidget(self.enable_check)

        form = QFormLayout()
        self.provider_combo = QComboBox()
        self.provider_combo.addItems(["Gemini", "OpenAI"])
        self.provider_combo.setCurrentText(settings["provider"])
        self.provider_combo.currentTextChanged.connect(self._on_provider_changed)
        form.addRow("Provider:", self.provider_combo)

        self.model_input = QLineEdit(settings["model"])
        form.addRow("Model:", self.model_input)

        key_row = QHBoxLayout()
        self.key_input = QLineEdit()
        self.key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_input.setPlaceholderText("Paste your LLM API key...")
        existing_key = get_ai_api_key()
        if existing_key:
            self.key_input.setText(existing_key)

        self.eye_btn = QPushButton("👁")
        self.eye_btn.setCheckable(True)
        self.eye_btn.setFixedWidth(36)
        self.eye_btn.setToolTip("Show / Hide API Key")
        self.eye_btn.toggled.connect(self._toggle_key_visibility)

        key_row.addWidget(self.key_input, 1)
        key_row.addWidget(self.eye_btn)
        form.addRow("API Key:", key_row)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        clear_btn = buttons.addButton("Clear Key", QDialogButtonBox.ButtonRole.ResetRole)
        clear_btn.clicked.connect(self._on_clear)
        buttons.accepted.connect(self._on_save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _on_provider_changed(self, provider: str) -> None:
        self.model_input.setText(DEFAULT_MODELS.get(provider, ""))

    def _toggle_key_visibility(self, visible: bool) -> None:
        self.key_input.setEchoMode(
            QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password
        )

    def _on_clear(self) -> None:
        clear_ai_api_key()
        self.key_input.clear()
        self.enable_check.setChecked(False)
        save_ai_settings(
            False,
            self.provider_combo.currentText(),
            self.model_input.text().strip(),
            self.db,
        )
        QMessageBox.information(self, "Key Cleared", "AI API key removed.")

    def _on_save(self) -> None:
        enabled = self.enable_check.isChecked()
        key = self.key_input.text().strip()
        if enabled and not key:
            QMessageBox.warning(
                self,
                "Missing API Key",
                "Please enter an API key or uncheck 'Enable AI-generated commit titles'.",
            )
            return
        if key:
            save_ai_api_key(key)
        save_ai_settings(
            enabled,
            self.provider_combo.currentText(),
            self.model_input.text().strip(),
            self.db,
        )
        QMessageBox.information(self, "Saved", "AI commit settings saved securely.")
        self.accept()


class MainWindow(QMainWindow):
    """Primary dashboard for connecting folders, controlling sync, and viewing history."""

    def __init__(self, db: Database, sync_manager: SyncManager, tray) -> None:
        super().__init__()
        self.db = db
        self.sync_manager = sync_manager
        self.tray = tray
        self._force_quit = False
        self._push_worker: _InitialPushWorker | None = None

        self._bridge = _SyncBridge()
        self._bridge.sync_completed.connect(self._on_background_sync)
        self.sync_manager.on_sync_callback = self._bridge.sync_completed.emit

        self.setWindowTitle("Automated GitHub Push & Commit System")
        self.setWindowIcon(create_app_icon())
        self.resize(980, 680)
        self._build_ui()
        self._refresh_auth_badge()
        self._refresh_projects()
        self._refresh_history()

    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        main_layout = QVBoxLayout(root)
        main_layout.setSpacing(12)

        # Header
        header = QHBoxLayout()
        title = QLabel("Automated GitHub Push & Commit System")
        title.setStyleSheet("font-size: 18px; font-weight: bold;")
        header.addWidget(title)
        header.addStretch()

        self.auth_badge = QLabel()
        self.auth_badge.setStyleSheet("padding: 4px 10px; border-radius: 4px;")
        header.addWidget(self.auth_badge)

        token_btn = QPushButton("GitHub Token Settings")
        token_btn.clicked.connect(self._open_token_dialog)
        header.addWidget(token_btn)

        ai_btn = QPushButton("AI Commit Key")
        ai_btn.clicked.connect(self._open_ai_dialog)
        header.addWidget(ai_btn)
        main_layout.addLayout(header)

        # GitHub Repository Manager Bar
        repo_mgr_row = QHBoxLayout()
        create_repo_btn = QPushButton("Create New Repository")
        create_repo_btn.setStyleSheet(
            "background-color: #16A34A; color: white; font-weight: bold; padding: 6px 14px;"
        )
        create_repo_btn.clicked.connect(self._open_create_repo_dialog)

        manage_repo_btn = QPushButton("Manage Existing Repositories")
        manage_repo_btn.clicked.connect(self._open_manage_repos_dialog)

        repo_mgr_row.addWidget(QLabel("GitHub Repository Manager:"))
        repo_mgr_row.addWidget(create_repo_btn)
        repo_mgr_row.addWidget(manage_repo_btn)
        repo_mgr_row.addStretch()
        main_layout.addLayout(repo_mgr_row)

        # Connect Existing Repository Group
        connect_box = QGroupBox("Connect Existing Repository to Local Folder")
        connect_layout = QVBoxLayout(connect_box)

        row1 = QHBoxLayout()
        self.folder_input = QLineEdit()
        self.folder_input.setPlaceholderText("Select local project folder...")
        browse_btn = QPushButton("Browse...")
        browse_btn.clicked.connect(self._browse_folder)
        row1.addWidget(QLabel("Local Folder:"))
        row1.addWidget(self.folder_input, 1)
        row1.addWidget(browse_btn)
        connect_layout.addLayout(row1)

        row2 = QHBoxLayout()
        self.repo_input = QLineEdit()
        self.repo_input.setPlaceholderText("https://github.com/username/repository.git")
        self.branch_input = QLineEdit("main")
        self.branch_input.setFixedWidth(90)
        self.connect_btn = QPushButton("Connect & Initial Push")
        self.connect_btn.setStyleSheet(
            "background-color: #2563EB; color: white; font-weight: bold; padding: 6px 14px;"
        )
        self.connect_btn.clicked.connect(self._on_connect_clicked)

        row2.addWidget(QLabel("GitHub URL:"))
        row2.addWidget(self.repo_input, 1)
        row2.addWidget(QLabel("Branch:"))
        row2.addWidget(self.branch_input)
        row2.addWidget(self.connect_btn)
        connect_layout.addLayout(row2)
        main_layout.addWidget(connect_box)

        # Connected Projects Table
        proj_box = QGroupBox("Connected Projects (Auto-Monitored)")
        proj_layout = QVBoxLayout(proj_box)
        self.projects_table = QTableWidget(0, 6)
        self.projects_table.setHorizontalHeaderLabels(
            ["Project", "Local Folder", "GitHub Repo", "Status", "Last Sync", "Actions"]
        )
        self.projects_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        self.projects_table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.Stretch
        )
        self.projects_table.setColumnWidth(5, 240)
        self.projects_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        proj_layout.addWidget(self.projects_table)
        main_layout.addWidget(proj_box, 1)

        # Sync History Table
        hist_box = QGroupBox("Commit & Synchronization History")
        hist_layout = QVBoxLayout(hist_box)
        self.history_table = QTableWidget(0, 7)
        self.history_table.setHorizontalHeaderLabels(
            ["Timestamp", "Project", "Action", "Commit", "Files", "Status", "Details"]
        )
        self.history_table.horizontalHeader().setSectionResizeMode(
            6, QHeaderView.ResizeMode.Stretch
        )
        self.history_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        hist_layout.addWidget(self.history_table)
        main_layout.addWidget(hist_box, 1)

    def _refresh_auth_badge(self) -> None:
        username, token = get_credentials()
        if username and token:
            self.auth_badge.setText(f"GitHub: @{username}")
            self.auth_badge.setStyleSheet(
                "background-color: #166534; color: white; padding: 4px 10px; border-radius: 4px;"
            )
        else:
            self.auth_badge.setText("GitHub: Not Connected")
            self.auth_badge.setStyleSheet(
                "background-color: #991B1B; color: white; padding: 4px 10px; border-radius: 4px;"
            )

    def _open_token_dialog(self) -> None:
        dlg = TokenDialog(self)
        if dlg.exec():
            self._refresh_auth_badge()

    def _open_ai_dialog(self) -> None:
        dlg = AICommitDialog(self.db, self)
        dlg.exec()

    def _ensure_token_configured(self) -> bool:
        username, token = get_credentials()
        if username and token:
            return True
        QMessageBox.information(
            self,
            "GitHub Token Required",
            "Please configure your GitHub Personal Access Token first.",
        )
        self._open_token_dialog()
        username, token = get_credentials()
        return bool(username and token)

    def _open_create_repo_dialog(self) -> None:
        if not self._ensure_token_configured():
            return
        dlg = CreateRepositoryDialog(self.db, self.sync_manager, self)
        dlg.project_connected.connect(self._on_repo_dialog_connected)
        dlg.exec()

    def _open_manage_repos_dialog(self) -> None:
        if not self._ensure_token_configured():
            return
        dlg = ManageRepositoriesDialog(self)
        dlg.exec()

    def _on_repo_dialog_connected(self) -> None:
        self._refresh_projects()
        self._refresh_history()
        self.tray.notify("Repository Connected", "New repository connected and auto-syncing.")

    def _browse_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Project Folder")
        if folder:
            self.folder_input.setText(folder)

    def _on_connect_clicked(self) -> None:
        folder = self.folder_input.text().strip()
        repo_url = self.repo_input.text().strip()
        branch = self.branch_input.text().strip() or "main"

        if not folder or not repo_url:
            QMessageBox.warning(
                self, "Missing Fields", "Please select a folder and enter a GitHub URL."
            )
            return

        username, token = get_credentials()
        if not username or not token:
            QMessageBox.information(
                self,
                "GitHub Token Required",
                "Please configure your GitHub Personal Access Token first.",
            )
            self._open_token_dialog()
            return

        self.connect_btn.setEnabled(False)
        self.connect_btn.setText("Connecting...")
        self._push_worker = _InitialPushWorker(folder, repo_url, branch)
        self._push_worker.finished_with_result.connect(self._on_initial_push_done)
        self._push_worker.start()

    def _on_initial_push_done(
        self, folder: str, repo_url: str, branch: str, res: SyncResult
    ) -> None:
        self.connect_btn.setEnabled(True)
        self.connect_btn.setText("Connect & Initial Push")

        if not res.ok:
            QMessageBox.critical(self, "Initial Setup Failed", res.message)
            return

        try:
            pid = self.db.add_project(folder, repo_url, branch)
        except Exception as exc:
            QMessageBox.warning(
                self, "Already Connected", f"Could not add project: {exc}"
            )
            return

        if res.commit_hash:
            self.db.update_project_sync(pid, res.commit_hash)
        self.db.add_history(
            pid,
            "initial_push",
            "success",
            res.message,
            commit_hash=res.commit_hash,
            files_changed=res.files_changed,
        )
        proj = self.db.get_project(pid)
        if proj:
            self.sync_manager.watch_project(proj)

        self.folder_input.clear()
        self.repo_input.clear()
        self._refresh_projects()
        self._refresh_history()
        self.tray.notify("Project Connected", res.message)

    def _refresh_projects(self) -> None:
        projects = self.db.get_projects()
        self.projects_table.setRowCount(len(projects))

        for row, p in enumerate(projects):
            pid = int(p["id"])
            status = p["status"]
            self.projects_table.setItem(row, 0, QTableWidgetItem(p["name"]))
            self.projects_table.setItem(row, 1, QTableWidgetItem(p["folder_path"]))
            self.projects_table.setItem(row, 2, QTableWidgetItem(p["repo_url"]))

            status_item = QTableWidgetItem(status.upper())
            if status == "active":
                status_item.setForeground(QColor("#16A34A"))
            elif status == "paused":
                status_item.setForeground(QColor("#D97706"))
            else:
                status_item.setForeground(QColor("#DC2626"))
            self.projects_table.setItem(row, 3, status_item)

            last_sync = p["last_sync_at"] or "—"
            self.projects_table.setItem(row, 4, QTableWidgetItem(last_sync))

            actions_widget = QWidget()
            actions_layout = QHBoxLayout(actions_widget)
            actions_layout.setContentsMargins(4, 2, 4, 2)

            sync_btn = QPushButton("Sync")
            sync_btn.clicked.connect(lambda _=False, proj_id=pid: self._sync_now(proj_id))
            actions_layout.addWidget(sync_btn)

            toggle_label = "Resume" if status != "active" else "Pause"
            toggle_btn = QPushButton(toggle_label)
            toggle_btn.clicked.connect(
                lambda _=False, proj_id=pid, cur=status: self._toggle_pause(proj_id, cur)
            )
            actions_layout.addWidget(toggle_btn)

            disc_btn = QPushButton("Disconnect")
            disc_btn.clicked.connect(
                lambda _=False, proj_id=pid: self._disconnect_project(proj_id)
            )
            actions_layout.addWidget(disc_btn)

            self.projects_table.setCellWidget(row, 5, actions_widget)

    def _refresh_history(self) -> None:
        rows = self.db.get_history(limit=100)
        self.history_table.setRowCount(len(rows))
        for i, h in enumerate(rows):
            self.history_table.setItem(i, 0, QTableWidgetItem(h["timestamp"]))
            self.history_table.setItem(i, 1, QTableWidgetItem(h["project_name"]))
            self.history_table.setItem(i, 2, QTableWidgetItem(h["action"]))
            self.history_table.setItem(i, 3, QTableWidgetItem(h["commit_hash"] or "—"))
            self.history_table.setItem(i, 4, QTableWidgetItem(str(h["files_changed"])))
            status_item = QTableWidgetItem(h["status"].upper())
            status_item.setForeground(
                QColor("#16A34A") if h["status"] == "success" else QColor("#DC2626")
            )
            self.history_table.setItem(i, 5, status_item)
            self.history_table.setItem(i, 6, QTableWidgetItem(h["message"] or ""))

    def _sync_now(self, project_id: int) -> None:
        self.sync_manager.trigger_manual_sync(project_id)

    def _toggle_pause(self, project_id: int, current_status: str) -> None:
        if current_status == "active":
            self.db.update_project_status(project_id, "paused")
            self.sync_manager.unwatch_project(project_id)
            self.db.add_history(project_id, "paused", "success", "Sync paused by user.")
        else:
            self.db.update_project_status(project_id, "active")
            proj = self.db.get_project(project_id)
            if proj:
                self.sync_manager.watch_project(proj)
            self.db.add_history(project_id, "resumed", "success", "Sync resumed by user.")
        self._refresh_projects()
        self._refresh_history()

    def _disconnect_project(self, project_id: int) -> None:
        ans = QMessageBox.question(
            self,
            "Disconnect Project",
            "Stop syncing this folder? (Local files and GitHub repo will NOT be deleted.)",
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.sync_manager.unwatch_project(project_id)
            self.db.remove_project(project_id)
            self._refresh_projects()
            self._refresh_history()

    def pause_all(self) -> None:
        for p in self.db.get_projects():
            if p["status"] == "active":
                self.db.update_project_status(p["id"], "paused")
                self.sync_manager.unwatch_project(p["id"])
        self._refresh_projects()
        self.tray.notify("Sync Paused", "All project syncs paused.")

    def resume_all(self) -> None:
        for p in self.db.get_projects():
            if p["status"] == "paused":
                self.db.update_project_status(p["id"], "active")
                self.sync_manager.watch_project(p)
        self._refresh_projects()
        self.tray.notify("Sync Resumed", "All paused project syncs resumed.")

    def _on_background_sync(self, project_id: int, result: SyncResult) -> None:
        self._refresh_projects()
        self._refresh_history()
        proj = self.db.get_project(project_id)
        name = proj["name"] if proj else f"Project #{project_id}"
        if result.ok and result.files_changed > 0:
            self.tray.notify(f"Synced: {name}", result.message)
        elif not result.ok:
            self.tray.notify(f"Sync Issue: {name}", result.message, is_error=True)

    def force_quit(self) -> None:
        self._force_quit = True
        self.close()

    def closeEvent(self, event) -> None:  # noqa: N802
        if not self._force_quit:
            event.ignore()
            self.hide()
            self.tray.notify(
                "Running in Background",
                "Dashboard closed. Auto-sync continues in the System Tray.",
            )
            return
        event.accept()
