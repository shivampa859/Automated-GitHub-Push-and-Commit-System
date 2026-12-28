# AutoGitHubSync — Automated GitHub Push & Commit System

A Windows desktop and system-tray application built with Python 3.12 and PySide6 that connects local project folders to GitHub repositories, creates and manages GitHub repositories directly from the app, performs the initial Git setup and push, and continuously monitors folders in the background to automatically stage, commit, and push changes without manual Git commands.

---

## Table of Contents

- [Problem Statement & Objective](#problem-statement--objective)
- [Key Features](#key-features)
- [Architecture & Tech Stack](#architecture--tech-stack)
- [Project Structure](#project-structure)
- [Prerequisites](#prerequisites)
- [Installation](#installation)
- [Usage Guide](#usage-guide)
- [Packaging as a Standalone Windows App (`.exe`)](#packaging-as-a-standalone-windows-app-exe)
- [Security & Error Handling](#security--error-handling)

---

## Problem Statement & Objective

Manually running `git init`, `git add`, `git commit`, and `git push` after every edit — or manually switching to GitHub in the browser to create and configure repositories — is repetitive and error-prone. **AutoGitHubSync** lets you create or connect a GitHub repository directly from the desktop app once, handles the initial upload safely, and keeps the remote repository synchronized automatically in the background.

---

## Key Features

- **GitHub Repository Manager:**
  - **Create New Repository:** Validate repository name availability on GitHub, set description and Public/Private visibility, optionally initialize with `README.md`, a `.gitignore` template (Python, Java, Node, C++, Django, etc.), and a license (MIT, Apache-2.0, GPL-3.0, etc.), and connect it directly to a local project folder.
  - **Manage Existing Repositories:** View repository details, update descriptions, change Public/Private visibility (with confirmation), and open repositories on GitHub.
- **Connect Existing Repository:** Select any local folder, paste an existing GitHub repository URL, and click **Connect & Initial Push** to initialize Git, generate a default `.gitignore` if missing, commit existing files, and push to GitHub.
- **Real-Time Event Monitoring (Zero-CPU Idle):** Uses OS-level filesystem events via `watchdog` (no polling loop) with a **5-second debounce timer** so rapid consecutive saves batch into a single clean commit.
- **Multi-Project Support:** Monitor multiple local folders mapped to different GitHub repositories simultaneously.
- **Background System Tray Execution:** Closing the dashboard window minimizes the app to the Windows System Tray (`QSystemTrayIcon`) so auto-syncing continues uninterrupted.
- **Per-Project Controls:** Trigger manual `Sync`, `Pause` / `Resume` monitoring, or `Disconnect` a folder without deleting local or remote files.
- **Commit & Sync History:** Logs every initial push, auto-sync, manual sync, pause/resume, and error with timestamps, commit hashes, and changed file counts in SQLite.
- **Secure Authentication:** Verifies your GitHub Personal Access Token (PAT) via the GitHub API and stores it in **Windows Credential Manager** using `keyring`.

---

## Architecture & Tech Stack

```mermaid
flowchart LR
    UI["PySide6 Dashboard & System Tray"] --> DB[("SQLite (autosync.db)")]
    UI --> RM["Repository Manager (Validator & Service)"]
    RM --> GHAPI["GitHub REST API (core/github_api.py)"]
    UI --> SM["SyncManager (watchdog + 5s Debounce)"]
    SM --> Q["Serialized Worker Queue"]
    Q --> GE["Git Engine (subprocess + Git CLI)"]
    AUTH["keyring + GIT_ASKPASS"] --> GE
    AUTH --> GHAPI
    GE --> GH["GitHub Repository"]
    GHAPI --> GH
```

| Layer | Technology | Responsibility |
| :--- | :--- | :--- |
| **Desktop UI & Tray** | `PySide6` (Qt for Python) | Dashboard window, repository dialogs, token settings, live tables, and system tray menu |
| **Repository Manager** | `urllib.request` + GitHub REST API | Name availability check, repo creation, listing, and description/visibility updates |
| **File Monitoring** | `watchdog` | OS-native filesystem event listener (`Observer`) with 5-second per-project debouncing |
| **Git Automation** | `subprocess` + Git CLI | `git init`, `add`, `commit`, `pull --rebase`, `merge`, `push`, and error classification |
| **Credential Storage** | `keyring` | Encrypted PAT storage in Windows Credential Manager + ephemeral `GIT_ASKPASS` helper |
| **Persistence** | `sqlite3` | Thread-safe storage for connected projects, sync states, and commit history |
| **Packaging & Icon** | `PyInstaller` + `Pillow` | Standalone Windows `.exe` (`AutoGitHubSync.exe`) and `.ico` icon generation |

---

## Project Structure

```text
Automated GitHub Push and Commit System/
├── app.py                  # Application entry point (QApplication, tray, SyncManager startup)
├── AutoGitHubSync.spec     # PyInstaller build configuration (--windowed, --onefile)
├── create_icon.py          # Pillow script to generate assets/autogithubsync.ico
├── requirements.txt        # Python dependencies (PySide6, watchdog, keyring, pyinstaller, pillow)
├── README.md               # Project documentation
├── .gitignore              # Exclusions for tokens/secrets, venv, build, dist, and local DBs
├── assets/
│   └── autogithubsync.ico  # Application icon for Windows executable and shortcut
├── core/
│   ├── __init__.py
│   ├── auth.py             # Keyring PAT storage, GitHub API verification, GIT_ASKPASS helper
│   ├── db.py               # Thread-safe SQLite manager with frozen .exe data path support
│   ├── git_engine.py       # Git CLI wrapper, safe non-empty connect, conflict & network handling
│   ├── github_api.py       # GitHub REST API client reusing Keyring PAT
│   └── watcher.py          # Watchdog Observer, 5s debounce timers, serialized sync queue & retries
├── modules/
│   ├── __init__.py
│   └── repository_manager/
│       ├── __init__.py
│       ├── repository_service.py    # Repository creation, connection, and update workflows
│       └── repository_validator.py  # Repository name validation and availability checks
└── ui/
    ├── __init__.py
    ├── main_window.py      # Main dashboard UI, TokenDialog, and background sync signal bridge
    ├── repository_dialog.py# CreateRepositoryDialog and ManageRepositoriesDialog
    └── tray.py             # System tray icon, context menu, and desktop toast notifications
```

---

## Prerequisites

- **OS:** Windows (10/11)
- **Python:** 3.12+
- **Git:** Git for Windows (`git` available on `PATH`)
- **GitHub Account:** A GitHub Personal Access Token (PAT):
  - **Classic PAT:** `repo` scope
  - **Fine-grained PAT:** `Contents: Read and write` and `Administration: Read and write` (required for creating/editing repositories)

---

## Installation

1. Open PowerShell in the project root directory.
2. Create and activate a virtual environment (if not already created):
   ```powershell
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   ```
3. Install all required dependencies:
   ```powershell
   .\venv\Scripts\pip.exe install -r requirements.txt
   ```

---

## Usage Guide

1. **Launch the Application:**
   ```powershell
   .\venv\Scripts\python.exe app.py
   ```
2. **Configure GitHub Authentication:**
   - Click **GitHub Token Settings** in the top-right corner.
   - Paste your GitHub Personal Access Token and click **Save**.
   - The app verifies the token with `https://api.github.com/user`, stores it securely in Windows Credential Manager, and updates the header badge (`GitHub: @username`).
3. **Create a New Repository (or Manage Existing):**
   - Click **Create New Repository**, enter a name, check availability, choose Public/Private and initialization options (`README.md`, `.gitignore`, License), and click **Create Repository**.
   - After creation, click **Connect to Local Project Folder...** to link a local folder and push safely.
   - Click **Manage Existing Repositories** to edit descriptions, toggle visibility, or open a repository on GitHub.
4. **Connect an Existing Repository URL:**
   - In **Connect Existing Repository to Local Folder**, browse for your local folder, paste the GitHub URL, confirm the branch (default: `main`), and click **Connect & Initial Push**.
5. **Work Normally in the Background:**
   - Closing the window (`X`) hides it to the **System Tray** while background monitoring continues.
   - Right-click the tray icon to **Open Dashboard**, **Pause All Syncs**, **Resume All Syncs**, or **Quit Completely**.

---

## Packaging as a Standalone Windows App (`.exe`)

1. Make sure no older instance of `AutoGitHubSync.exe` is running in the System Tray.
2. Build the executable using the included PyInstaller spec:
   ```powershell
   .\venv\Scripts\pyinstaller.exe --noconfirm AutoGitHubSync.spec
   ```
3. The standalone executable is generated at `dist\AutoGitHubSync.exe`. When running as a packaged `.exe`, `core/db.py` automatically stores `autosync.db` in a `data\` folder next to `AutoGitHubSync.exe`.

---

## Security & Error Handling

- **Credential Isolation:** Tokens are never written to `.env`, `.git/config`, logs, or command-line arguments. During `git push` / `git pull`, `core/auth.py` creates a temporary `GIT_ASKPASS` script and `core/git_engine.py` passes `-c credential.helper=` so stale cached Windows Git Credential Manager accounts cannot override your configured PAT.
- **Default Exclusions:** If a connected folder has no `.gitignore`, the app generates one excluding `.env`, `.env.*`, `__pycache__/`, `*.py[cod]`, `venv/`, `.venv/`, `node_modules/`, `.DS_Store`, `Thumbs.db`, and `*.log`. Watchdog also ignores `.git/`, temporary swap files (`*.tmp`, `*.swp`, `~$*`), and virtual environments.
- **Network Failures:** Failed pushes due to timeouts or offline state are logged and automatically retried with exponential backoff (`30s`, `60s`, `120s`, capped at `300s`).
- **Merge Conflicts & Safe Initial Connect:** When connecting a local folder to a newly created repo with an initial commit, `core/git_engine.py` safely fetches and merges/rebases without overwriting local or remote files. If a conflict occurs, sync is paused and a tray notification alerts you.

---

## Message by Me

Message by me.
