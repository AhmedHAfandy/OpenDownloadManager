# Open Download Manager (ODM)
Free, open-source (GPL-3.0-or-later) download manager for Windows 10/11 x64, powered by aria2. Status: **Phase 1.1** (core + basic UI + Windows verification pass). No Windows build has been produced or run yet.

Run from source (Python 3.12, aria2 on PATH or `ODM_ARIA2=/path/to/aria2c`):

    pip install -e ".[dev]"
    python -m odm            # GUI
    python -m odm --selftest # headless check
    QT_QPA_PLATFORM=offscreen python -m pytest -q

See `docs/WINDOWS_REVIEW_REPORT.md`, `docs/GITHUB_GUIDE_AR.md`, `docs/PHASE1_REPORT.md`, `MASTER_PROJECT_SPEC.md`, `ROADMAP.md`.
