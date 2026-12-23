# Automated GitHub Push & Commit System

A Python desktop and system-tray application that connects local project folders to GitHub repositories, performs the initial Git setup and push, and continuously monitors folders in the background to automatically stage, commit, and push changes without manual Git commands.

---

## Table of Contents

- [Problem Statement & Objective](#problem-statement--objective)
- [Key Features](#key-features)
- [Architecture & Tech Stack](#architecture--tech-stack)
- [Project Structure](#project-structure)
- [Prerequisites](#prerequisites)
- [Installation](#installation)
- [Usage Guide](#usage-guide)
- [Security & Error Handling](#security--error-handling)
- [Running Tests](#running-tests)

---

## Problem Statement & Objective

Manually running `git init`, `git add`, `git commit`, and `git push` after every edit across multiple projects is repetitive and error-prone. This system lets you **connect a local folder to a GitHub repository URL once**, automatically handles the initial upload, and keeps the remote repository synchronized in the background as you create, modify, or delete files.

---

## Key Features

- **One-Time Folder Setup:** Select any local folder, paste a GitHub repository URL, and click **Connect & Initial Push** to initialize Git, create a default `.gitignore`, commit existing files, and push to GitHub.
- **Real-Time Event Monitoring (Zero-CPU Idle):** Uses OS-level filesystem events via `watchdog` (no polling loop) with a **5-second debounce timer** so rapid consecutive saves batch into a single clean commit.
- **Multi-Project Support:** Monitor multiple local folders mapped to different GitHub repositories simultaneously.
- **Background System Tray Execution:** Closing the dashboard window minimizes the app to the Windows System Tray (`QSystemTrayIcon`) so auto-syncing continues uninterrupted.
- **Per-Project Controls:** Sync immediately (`Sync`), `Pause` / `Resume` monitoring, or `Disconnect` a folder without deleting local or remote files.
- **Commit & Sync History:** Logs every initial push, auto-sync, manual sync, pause/resume, and error with timestamps, commit hashes, and changed file counts in SQLite.
- **Secure Authentication:** Verifies your GitHub Personal Access Token (PAT) via the GitHub API and stores it in **Windows Credential Manager** using `keyring`.

---

## Architecture & Tech Stack

```mermaid
flowchart LR
    UI["PySide6 Dashboard & System Tray"] --> DB[("SQLite (autosync.db)")]
    UI --> SM["SyncManager (watchdog + 5s Debounce)"]
    SM --> Q["Serialized Worker Queue"]
    Q --> GE["Git Engine (subprocess + Git CLI)"]
    AUTH["keyring + GIT_ASKPASS"] --> GE
    GE --> GH["GitHub Repository"]
```

| Layer | Technology | Responsibility |
| :--- | :--- | :--- |
| **Desktop UI & Tray** | `PySide6` (Qt for Python) | Dashboard window, folder picker, token settings dialog, live tables, and system tray menu |
| **File Monitoring** | `watchdog` | OS-native filesystem event listener (`Observer`) with 5-second per-project debouncing |
| **Git Automation** | `subprocess` + Git CLI | `git init`, `add`, `commit`, `pull --rebase`, `push`, and error classification |
| **Credential Storage** | `keyring` | Encrypted PAT storage in Windows Credential Manager + ephemeral `GIT_ASKPASS` helper |
| **Persistence** | `sqlite3` | Thread-safe storage for connected projects, sync states, and commit history |
| **Testing** | `pytest` | Unit and integration tests for DB, URL validation, ignore rules, and local bare-remote sync |

---

## Project Structure

```text
Automated GitHub Push and Commit System/
├── app.py                  # Application entry point (QApplication, tray, SyncManager startup)
├── requirements.txt        # Python dependencies (PySide6, watchdog, keyring, pytest)
├── pytest.ini              # Pytest configuration
├── README.md               # Project documentation
├── core/
│   ├── __init__.py
│   ├── auth.py             # Keyring PAT storage, GitHub API verification, GIT_ASKPASS helper
│   ├── db.py               # Thread-safe SQLite manager (projects, sync_history, settings)
│   ├── git_engine.py       # Git CLI wrapper, default .gitignore, conflict & network handling
│   └── watcher.py          # Watchdog Observer, 5s debounce timers, serialized sync queue & retries
├── ui/
│   ├── __init__.py
│   ├── main_window.py      # Main dashboard UI, TokenDialog, and background sync signal bridge
│   └── tray.py             # System tray icon, context menu, and desktop toast notifications
└── tests/
    └── test_core.py        # Core unit and integration tests
```

---

## Prerequisites

- **OS:** Windows (10/11)
- **Python:** 3.12+
- **Git:** Git for Windows (`git` available on `PATH`)
- **GitHub Account:** A GitHub Personal Access Token (PAT) — either Classic (`repo` scope) or Fine-grained (`Contents: Read and write`)

---

## Installation

1. Open PowerShell in the project root directory.
2. Create and activate a virtual environment (if not already created):
   ```powershell
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   ```
3. Install the required dependencies:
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
3. **Connect a Local Project:**
   - Create an empty repository on GitHub and copy its HTTPS URL (e.g., `https://github.com/username/repo.git`).
   - Click **Browse...** to select your local project folder, paste the repository URL, confirm the branch (default: `main`), and click **Connect & Initial Push**.
4. **Work Normally in the Background:**
   - Closing the window (`X`) hides it to the **System Tray** while background monitoring continues.
   - Right-click the tray icon to **Open Dashboard**, **Pause All Syncs**, **Resume All Syncs**, or **Quit Completely**.

---

## Security & Error Handling

- **Credential Isolation:** Tokens are never written to `.env`, `.git/config`, or command-line arguments. During `git push` / `git pull`, `core/auth.py` creates a temporary `GIT_ASKPASS` script and `core/git_engine.py` passes `-c credential.helper=` so stale cached Windows Git Credential Manager accounts cannot override your configured PAT.
- **Default Exclusions:** If a connected folder has no `.gitignore`, the app generates one excluding `.env`, `.env.*`, `__pycache__/`, `*.py[cod]`, `venv/`, `.venv/`, `node_modules/`, `.DS_Store`, `Thumbs.db`, and `*.log`. Watchdog also ignores `.git/`, temporary swap files (`*.tmp`, `*.swp`, `~$*`), and virtual environments.
- **Network Failures:** Failed pushes due to timeouts or offline state are logged and automatically retried with exponential backoff (`30s`, `60s`, `120s`, capped at `300s`).
- **Merge Conflicts:** If `git pull --rebase` encounters a conflict, the rebase is aborted safely (`git rebase --abort`), sync for that project is marked `CONFLICT` and paused, and a tray notification alerts you so remote/local history is never force-overwritten.

---

## Running Tests

Run the test suite with:

```powershell
.\venv\Scripts\pytest.exe -v
```
