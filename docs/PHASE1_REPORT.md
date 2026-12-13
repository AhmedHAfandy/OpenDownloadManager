# Phase 1 Report — Core, engine adapter, basic UI

Version 0.1.0. All numbers below come from real runs in the Linux cloud sandbox (see PHASE1_TEST_RESULTS.txt).

## Completed
- Project skeleton, `pyproject.toml`, GPL-3.0 `LICENSE` (full text).
- `core`: Task/Status model, file categories, friendly error messages, size/speed/ETA formatting.
- `security`: filename sanitising (traversal, Windows reserved names, length), URL validation with reasons, URL redaction for logs.
- `database`: SQLite (WAL), versioned migrations, per-row fault isolation, settings table, bounded error log.
- `engines`: `DownloadEngine` interface, `Aria2Rpc` (JSON-RPC, loopback-only, no proxy), `Aria2Adapter` (spawns aria2, random secret via private 0600 config file, deleted on stop, `stop-with-process`).
- `downloads.DownloadManager`: add (validation, duplicates, safe names), pause/resume/pause-all/resume-all, cancel (deletes only our own partial files), retry, remove record (never deletes files), restore after restart, automatic engine-crash recovery, stats.
- UI (PySide6 Widgets): main window, sidebar sections, sortable/filterable table with progress bars, search, toolbar, context menu, add-download dialog with live validation, status bar, background poller thread.
- `--selftest` headless check; PyInstaller spec; Inno Setup script; two GitHub Actions workflows.

## Real test results: 77 executed, 77 passed, 0 failed, 0 skipped (156 s)
| Area | Tests | Result |
|---|---|---|
| Unit: paths, URLs, DB, formatting, errors | 46 | all passed |
| Engine: connect, wrong secret rejected, loopback-only socket, secret not on command line, secret file removed, multi-connection + SHA-256, no-Range server, pause/resume, 404, connection refused, dropped connection retried | 13 | all passed |
| Manager end-to-end: add, invalid URL, duplicates, no overwrite, Arabic/space names, traversal, pause/resume, failure + retry, DNS failure, cancel, restart-resume, engine crash (hard kill), pause-all | 15 | all passed |
| UI (Qt offscreen): dialog validation, live progress to completion, failure text, sidebar filter, action states | 3 | all passed |

## Bugs found by the tests and fixed
1. aria2 `--continue=true` treats any same-named file as a partial download (would append to / skip a user's existing file). Disabled; resume now relies on aria2's `.aria2` control file.
2. aria2 reports a stale speed for paused items; the manager now zeroes speed/connections for non-active states.
3. Connection-refused arrives as aria2 code 1; messages now use the engine text (not echoed) to say "could not connect".
4. HTTP 404 can arrive as code 4 (max-file-not-found); mapped to the same message.
5. Wrong assumption in my own test about no-Range servers: aria2 still probes with Range, the server answers 200, aria2 discards the extra streams. Measured waste: 1.28x the file size; file intact. The test now checks integrity and waste < 2x.
6. Crash test used `SIGKILL` (not on Windows) — made cross-platform.

## Measured facts / observations
- PyInstaller one-folder bundle built and its `--selftest` passed **on Linux** (198 MB with Linux Qt libs; Windows size unknown, optimising is Phase 7). This validates the spec only.
- Windows aria2 1.37.0 zip SHA-256 `67d01530…b288` was computed by me from the official release download (trust-on-first-use); it is pinned in the workflows.

## NOT executed / NOT verified (do not treat as done)
- **Any Windows run**: no Windows build, no installer, no portable zip, no Windows test run. Workflows pass YAML parsing and `actionlint`, but have never run.
- Speed-limit option (passed to aria2, untested), >4 GB files, disk-full, FTP/SFTP, SSL certificate errors, proxy, cookies/headers.
- Memory/CPU/startup measurements (planned Phase 7). UI was not inspected visually, only through offscreen automated tests.

## Files / features not complete
- UI: Arabic/RTL, translations, dark/light themes, settings page, home dashboard, column hide/save, tray, notifications, "open file" after completion not tested, delete-file-from-disk, Scheduled section.
- Dialog: batch links, filename/size detection before download, queue (currently "add paused" instead).
- `CONTRIBUTING.md`, `SECURITY.md` are still short; `NOTICE`/`THIRD_PARTY_LICENSES.md` preliminary.
- Backup/restore/export/import, Diagnostics page, update checker, browser extension, Native Messaging, yt-dlp/FFmpeg, scheduler, clipboard monitor.
- Icons/branding (the spec has `icon=None`).

## Next phase (Phase 2) instructions
1. Queue management: max concurrent, ordering, start/stop queue, replace "add paused".
2. Pre-flight probe (HEAD/Range) for filename (Content-Disposition), size, Range support, shown in the dialog; batch links.
3. Large-file test (>4 GB sparse file via test server), disk-full test, per-file and global speed-limit tests.
4. FTP test (local pyftpdlib-style server) and SSL error handling.
5. Run GitHub Actions on the public repo; send the build log/artifacts back so Windows can be verified. Create the repo, push this source, run **CI** first, then **Build Windows**.
