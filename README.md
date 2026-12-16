# Open Download Manager (ODM)
Free, open-source (GPL-3.0-or-later) download manager for Windows 10/11 x64, powered by aria2. Status: **Phase 1.1** (core + basic UI + Windows verification pass). No Windows build has been produced or run yet.

Run from source (Python 3.12, aria2 on PATH or `ODM_ARIA2=/path/to/aria2c`):

    pip install -e ".[dev]"
    python -m odm            # GUI
    python -m odm --selftest # headless check
    QT_QPA_PLATFORM=offscreen python -m pytest -q

See `docs/WINDOWS_REVIEW_REPORT.md`, `docs/GITHUB_GUIDE_AR.md`, `docs/PHASE1_REPORT.md`, `MASTER_PROJECT_SPEC.md`, `ROADMAP.md`.

## Installed vs Portable
- **Setup** (`OpenDownloadManager-Setup.exe`): data in `%LOCALAPPDATA%\OpenDownloadManager`, downloads in your Downloads folder.
- **Portable** (`OpenDownloadManager-Portable.zip`): extract anywhere; everything lives next to the program (`Data\`, `Downloads\`). It never reads or writes the installed copy's data, and the two can run at the same time. Moving the folder keeps your data (a backup is made automatically).
- The mode is decided by the marker file next to the exe (`odm-portable.json` / `odm-installed.json`); do not delete or copy these files.
