"""PySide6 dialogs for creating and managing GitHub repositories."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
)

from core.db import Database
from core.github_api import GitHubAPIError
from core.watcher import SyncManager
from modules.repository_manager.repository_service import (
    RepoCreationRequest,
    connect_repository_to_local_folder,
    create_github_repository,
    fetch_user_repositories,
    get_template_options,
    update_existing_repository,
)
from modules.repository_manager.repository_validator import check_repo_availability


class _AvailabilityWorker(QThread):
    result_ready = Signal(bool, str)

    def __init__(self, name: str) -> None:
        super().__init__()
        self.name = name

    def run(self) -> None:
        ok, msg = check_repo_availability(self.name)
        self.result_ready.emit(ok, msg)


class _TemplateLoadWorker(QThread):
    loaded = Signal(list, list)

    def run(self) -> None:
        templates, licenses = get_template_options()
        self.loaded.emit(templates, licenses)


class _CreateRepoWorker(QThread):
    succeeded = Signal(dict)
    failed = Signal(str)

    def __init__(self, req: RepoCreationRequest) -> None:
        super().__init__()
        self.req = req

    def run(self) -> None:
        try:
            repo = create_github_repository(self.req)
            self.succeeded.emit(repo)
        except GitHubAPIError as exc:
            self.failed.emit(exc.message)
        except Exception as exc:  # pragma: no cover
            self.failed.emit(str(exc))


class _ConnectLocalWorker(QThread):
    completed = Signal(object, object)

    def __init__(
        self,
        db: Database,
        sync_manager: SyncManager,
        folder_path: str,
        repo_url: str,
        branch: str,
    ) -> None:
        super().__init__()
        self.db = db
        self.sync_manager = sync_manager
        self.folder_path = folder_path
        self.repo_url = repo_url
        self.branch = branch

    def run(self) -> None:
        res, pid = connect_repository_to_local_folder(
            self.db, self.sync_manager, self.folder_path, self.repo_url, self.branch
        )
        self.completed.emit(res, pid)


class _ListReposWorker(QThread):
    loaded = Signal(list)
    failed = Signal(str)

    def run(self) -> None:
        try:
            repos = fetch_user_repositories()
            self.loaded.emit(repos)
        except GitHubAPIError as exc:
            self.failed.emit(exc.message)


class _UpdateRepoWorker(QThread):
    succeeded = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        owner: str,
        repo_name: str,
        description: str,
        private: bool,
    ) -> None:
        super().__init__()
        self.owner = owner
        self.repo_name = repo_name
        self.description = description
        self.private = private

    def run(self) -> None:
        try:
            updated = update_existing_repository(
                repo_name=self.repo_name,
                owner=self.owner,
                description=self.description,
                private=self.private,
            )
            self.succeeded.emit(updated)
        except GitHubAPIError as exc:
            self.failed.emit(exc.message)


class CreateRepositoryDialog(QDialog):
    """Dialog to create a new GitHub repository and optionally connect a local folder."""

    project_connected = Signal()

    def __init__(self, db: Database, sync_manager: SyncManager, parent=None) -> None:
        super().__init__(parent)
        self.db = db
        self.sync_manager = sync_manager
        self._created_repo: dict[str, Any] | None = None
        self._workers: list[QThread] = []

        self.setWindowTitle("Create New GitHub Repository")
        self.setMinimumWidth(540)
        self._build_ui()
        self._load_templates()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        # Basic info
        basic_box = QGroupBox("Basic Repository Information")
        basic_form = QFormLayout(basic_box)

        name_row = QHBoxLayout()
        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("my-awesome-project")
        self.check_btn = QPushButton("Check Availability")
        self.check_btn.clicked.connect(self._on_check_availability)
        name_row.addWidget(self.name_input, 1)
        name_row.addWidget(self.check_btn)
        basic_form.addRow("Repository Name:", name_row)

        self.avail_label = QLabel("Enter a name and check availability.")
        self.avail_label.setStyleSheet("color: #94A3B8;")
        basic_form.addRow("", self.avail_label)

        self.desc_input = QLineEdit()
        self.desc_input.setPlaceholderText("Optional short description...")
        basic_form.addRow("Description:", self.desc_input)

        vis_row = QHBoxLayout()
        self.public_radio = QRadioButton("Public")
        self.private_radio = QRadioButton("Private")
        self.public_radio.setChecked(True)
        vis_group = QButtonGroup(self)
        vis_group.addButton(self.public_radio)
        vis_group.addButton(self.private_radio)
        vis_row.addWidget(self.public_radio)
        vis_row.addWidget(self.private_radio)
        vis_row.addStretch()
        basic_form.addRow("Visibility:", vis_row)
        layout.addWidget(basic_box)

        # Initialization settings
        init_box = QGroupBox("Repository Initialization Settings")
        init_form = QFormLayout(init_box)

        self.readme_check = QCheckBox("Initialize this repository with a README.md")
        init_form.addRow("README:", self.readme_check)

        gi_row = QHBoxLayout()
        self.gitignore_check = QCheckBox("Add .gitignore")
        self.gitignore_combo = QComboBox()
        self.gitignore_combo.setEnabled(False)
        self.gitignore_check.toggled.connect(self.gitignore_combo.setEnabled)
        gi_row.addWidget(self.gitignore_check)
        gi_row.addWidget(self.gitignore_combo, 1)
        init_form.addRow(".gitignore:", gi_row)

        lic_row = QHBoxLayout()
        self.license_check = QCheckBox("Add License")
        self.license_combo = QComboBox()
        self.license_combo.setEnabled(False)
        self.license_check.toggled.connect(self.license_combo.setEnabled)
        lic_row.addWidget(self.license_check)
        lic_row.addWidget(self.license_combo, 1)
        init_form.addRow("License:", lic_row)

        self.branch_input = QLineEdit("main")
        self.branch_input.setFixedWidth(140)
        init_form.addRow("Default Branch:", self.branch_input)
        layout.addWidget(init_box)

        # Result & Connect section
        self.result_box = QGroupBox("Created Repository")
        self.result_box.setVisible(False)
        res_form = QFormLayout(self.result_box)
        self.html_url_output = QLineEdit()
        self.html_url_output.setReadOnly(True)
        self.clone_url_output = QLineEdit()
        self.clone_url_output.setReadOnly(True)
        res_form.addRow("GitHub URL:", self.html_url_output)
        res_form.addRow("Clone URL:", self.clone_url_output)

        self.connect_local_btn = QPushButton("Connect to Local Project Folder...")
        self.connect_local_btn.setStyleSheet(
            "background-color: #16A34A; color: white; font-weight: bold; padding: 6px 12px;"
        )
        self.connect_local_btn.clicked.connect(self._on_connect_local)
        res_form.addRow("", self.connect_local_btn)
        layout.addWidget(self.result_box)

        # Bottom buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.create_btn = QPushButton("Create Repository")
        self.create_btn.setStyleSheet(
            "background-color: #2563EB; color: white; font-weight: bold; padding: 6px 14px;"
        )
        self.create_btn.clicked.connect(self._on_create)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.create_btn)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

    def _load_templates(self) -> None:
        worker = _TemplateLoadWorker()
        worker.loaded.connect(self._on_templates_loaded)
        self._workers.append(worker)
        worker.start()

    def _on_templates_loaded(self, templates: list[str], licenses: list[dict]) -> None:
        self.gitignore_combo.clear()
        self.gitignore_combo.addItems(templates)
        if "Python" in templates:
            self.gitignore_combo.setCurrentText("Python")

        self.license_combo.clear()
        for lic in licenses:
            self.license_combo.addItem(lic["name"], lic["key"])

    def _on_check_availability(self) -> None:
        name = self.name_input.text().strip()
        self.check_btn.setEnabled(False)
        self.avail_label.setText("Checking GitHub...")
        self.avail_label.setStyleSheet("color: #94A3B8;")

        worker = _AvailabilityWorker(name)
        worker.result_ready.connect(self._on_availability_result)
        self._workers.append(worker)
        worker.start()

    def _on_availability_result(self, available: bool, msg: str) -> None:
        self.check_btn.setEnabled(True)
        self.avail_label.setText(msg)
        self.avail_label.setStyleSheet(
            "color: #16A34A; font-weight: bold;"
            if available
            else "color: #DC2626; font-weight: bold;"
        )

    def _on_create(self) -> None:
        name = self.name_input.text().strip()
        if not name:
            QMessageBox.warning(self, "Missing Name", "Please enter a repository name.")
            return

        req = RepoCreationRequest(
            name=name,
            description=self.desc_input.text().strip(),
            private=self.private_radio.isChecked(),
            auto_init=self.readme_check.isChecked(),
            gitignore_template=(
                self.gitignore_combo.currentText()
                if self.gitignore_check.isChecked()
                else None
            ),
            license_template=(
                self.license_combo.currentData()
                if self.license_check.isChecked()
                else None
            ),
            default_branch=self.branch_input.text().strip() or "main",
        )

        self.create_btn.setEnabled(False)
        self.create_btn.setText("Creating...")
        worker = _CreateRepoWorker(req)
        worker.succeeded.connect(self._on_create_success)
        worker.failed.connect(self._on_create_failed)
        self._workers.append(worker)
        worker.start()

    def _on_create_success(self, repo: dict[str, Any]) -> None:
        self.create_btn.setEnabled(True)
        self.create_btn.setText("Create Repository")
        self._created_repo = repo

        self.html_url_output.setText(repo.get("html_url", ""))
        self.clone_url_output.setText(repo.get("clone_url", ""))
        self.result_box.setVisible(True)
        QMessageBox.information(
            self,
            "Repository Created",
            f"Repository '{repo.get('full_name')}' created successfully!",
        )

    def _on_create_failed(self, error_msg: str) -> None:
        self.create_btn.setEnabled(True)
        self.create_btn.setText("Create Repository")
        QMessageBox.critical(self, "Creation Failed", error_msg)

    def _on_connect_local(self) -> None:
        if not self._created_repo:
            return
        folder = QFileDialog.getExistingDirectory(self, "Select Local Project Folder")
        if not folder:
            return

        clone_url = self._created_repo.get("clone_url", "")
        branch = (
            self.branch_input.text().strip()
            or self._created_repo.get("default_branch")
            or "main"
        )
        self.connect_local_btn.setEnabled(False)
        self.connect_local_btn.setText("Connecting & Pushing...")

        worker = _ConnectLocalWorker(
            self.db, self.sync_manager, folder, clone_url, branch
        )
        worker.completed.connect(self._on_connect_completed)
        self._workers.append(worker)
        worker.start()

    def _on_connect_completed(self, res, pid) -> None:
        self.connect_local_btn.setEnabled(True)
        self.connect_local_btn.setText("Connect to Local Project Folder...")
        if not res.ok:
            QMessageBox.critical(self, "Connection Failed", res.message)
            return
        self.project_connected.emit()
        QMessageBox.information(self, "Connected & Syncing", res.message)
        self.accept()


class ManageRepositoriesDialog(QDialog):
    """Dialog to view and edit existing GitHub repository settings."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Manage Existing GitHub Repositories")
        self.setMinimumWidth(520)
        self._repos: list[dict[str, Any]] = []
        self._workers: list[QThread] = []
        self._build_ui()
        self._load_repos()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        top_row = QHBoxLayout()
        self.repo_combo = QComboBox()
        self.repo_combo.currentIndexChanged.connect(self._on_repo_selected)
        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self._load_repos)
        top_row.addWidget(QLabel("Repository:"))
        top_row.addWidget(self.repo_combo, 1)
        top_row.addWidget(refresh_btn)
        layout.addLayout(top_row)

        form_box = QGroupBox("Repository Details & Settings")
        form = QFormLayout(form_box)

        self.url_output = QLineEdit()
        self.url_output.setReadOnly(True)
        open_btn = QPushButton("Open on GitHub")
        open_btn.clicked.connect(self._open_on_github)
        url_row = QHBoxLayout()
        url_row.addWidget(self.url_output, 1)
        url_row.addWidget(open_btn)
        form.addRow("URL:", url_row)

        self.branch_label = QLabel("—")
        form.addRow("Default Branch:", self.branch_label)

        self.desc_input = QLineEdit()
        form.addRow("Description:", self.desc_input)

        vis_row = QHBoxLayout()
        self.public_radio = QRadioButton("Public")
        self.private_radio = QRadioButton("Private")
        vis_group = QButtonGroup(self)
        vis_group.addButton(self.public_radio)
        vis_group.addButton(self.private_radio)
        vis_row.addWidget(self.public_radio)
        vis_row.addWidget(self.private_radio)
        vis_row.addStretch()
        form.addRow("Visibility:", vis_row)

        layout.addWidget(form_box)

        self.status_label = QLabel("Loading repositories...")
        layout.addWidget(self.status_label)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.save_btn = QPushButton("Save Changes")
        self.save_btn.setEnabled(False)
        self.save_btn.setStyleSheet(
            "background-color: #2563EB; color: white; font-weight: bold; padding: 6px 14px;"
        )
        self.save_btn.clicked.connect(self._on_save)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.save_btn)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

    def _load_repos(self) -> None:
        self.status_label.setText("Fetching repositories from GitHub...")
        self.save_btn.setEnabled(False)
        worker = _ListReposWorker()
        worker.loaded.connect(self._on_repos_loaded)
        worker.failed.connect(self._on_load_failed)
        self._workers.append(worker)
        worker.start()

    def _on_repos_loaded(self, repos: list[dict[str, Any]]) -> None:
        self._repos = repos
        self.repo_combo.clear()
        for r in repos:
            vis = "Private" if r.get("private") else "Public"
            self.repo_combo.addItem(f"{r.get('full_name')} ({vis})")
        self.status_label.setText(f"Loaded {len(repos)} repositories.")
        self.save_btn.setEnabled(bool(repos))

    def _on_load_failed(self, msg: str) -> None:
        self.status_label.setText(f"Error: {msg}")
        QMessageBox.critical(self, "GitHub API Error", msg)

    def _on_repo_selected(self, idx: int) -> None:
        if idx < 0 or idx >= len(self._repos):
            return
        repo = self._repos[idx]
        self.url_output.setText(repo.get("html_url", ""))
        self.branch_label.setText(repo.get("default_branch", "main"))
        self.desc_input.setText(repo.get("description") or "")
        if repo.get("private"):
            self.private_radio.setChecked(True)
        else:
            self.public_radio.setChecked(True)

    def _open_on_github(self) -> None:
        url = self.url_output.text().strip()
        if url:
            QDesktopServices.openUrl(QUrl(url))

    def _on_save(self) -> None:
        idx = self.repo_combo.currentIndex()
        if idx < 0 or idx >= len(self._repos):
            return
        repo = self._repos[idx]
        new_private = self.private_radio.isChecked()
        old_private = bool(repo.get("private"))

        if new_private != old_private:
            target_vis = "Private" if new_private else "Public"
            ans = QMessageBox.warning(
                self,
                "Confirm Visibility Change",
                f"Are you sure you want to change '{repo.get('full_name')}' to {target_vis}?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return

        owner = repo["owner"]["login"]
        name = repo["name"]
        self.save_btn.setEnabled(False)
        self.save_btn.setText("Saving...")

        worker = _UpdateRepoWorker(
            owner=owner,
            repo_name=name,
            description=self.desc_input.text().strip(),
            private=new_private,
        )
        worker.succeeded.connect(self._on_update_success)
        worker.failed.connect(self._on_update_failed)
        self._workers.append(worker)
        worker.start()

    def _on_update_success(self, updated: dict[str, Any]) -> None:
        self.save_btn.setEnabled(True)
        self.save_btn.setText("Save Changes")
        idx = self.repo_combo.currentIndex()
        if 0 <= idx < len(self._repos):
            self._repos[idx] = updated
            vis = "Private" if updated.get("private") else "Public"
            self.repo_combo.setItemText(idx, f"{updated.get('full_name')} ({vis})")
        QMessageBox.information(
            self,
            "Repository Updated",
            f"Updated settings for '{updated.get('full_name')}'.",
        )

    def _on_update_failed(self, msg: str) -> None:
        self.save_btn.setEnabled(True)
        self.save_btn.setText("Save Changes")
        QMessageBox.critical(self, "Update Failed", msg)
