# Automated GitHub Push & Commit System

A Python desktop & system-tray application that connects local project folders to GitHub repositories, performs the initial commit & push, and continuously auto-commits and pushes changes in the background.

## Features
- **One-Time Setup:** Select a local folder, paste a GitHub repository URL, and perform the initial Git setup & push automatically.
- **Zero-CPU Idle Monitoring:** Uses OS-level filesystem events (`watchdog`) with a 5-second debounce timer so background monitoring stays idle until files actually change.
- **Multi-Project Support:** Monitor multiple local folders linked to different GitHub repositories.
- **Secure Auth:** Stores your GitHub Personal Access Token (PAT) in Windows Credential Manager via `keyring` and injects it safely via a temporary `GIT_ASKPASS` helper.
- **Resilience:** Queues retries on network failures and pauses sync on merge conflicts without overwriting remote history.
- **System Tray Mode:** Closing the dashboard keeps syncing active in the background.

## Running the App
```powershell
.\venv\Scripts\python.exe app.py
```

## Running Tests
```powershell
.\venv\Scripts\pytest.exe -v
```
