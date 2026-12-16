# Changelog
## 0.0.1 - Phase 0
- Environment analysis, technology and licence decisions, project skeleton.

## 0.1.0 - Phase 1
- Core, SQLite, aria2 adapter (JSON-RPC), manager, basic PySide6 UI, 77 automated tests, CI/build workflows (not yet run on GitHub).

## 0.1.1 - Windows verification pass (still Phase 1)
- Fix: cancelling on Windows could leave the partial file (file locked a moment after the engine releases it) -> delete with retry.
- Fix: names are limited by UTF-8 BYTES as well as characters; over-long names and over-long paths are shortened instead of failing.
- Security: bidirectional override characters (U+202A-202E, U+2066-2069) are stripped from file names (RLO spoofing).
- Fix: path containment check is case-insensitive / drive-safe (Windows).
- New: single-instance lock; unhandled-error log + dialog for the windowed exe; native Downloads folder; data in %LOCALAPPDATA%.
- New: `--gui-smoke` (opens and renders the real window, saves a screenshot).
- Build: aria2 bundled as plain data (not analysed/rewritten), build refuses to continue without it; installer keyword compatibility with all Inno Setup 6.x.
- CI: workflows pinned to commit SHAs; bundle-content check; smoke tests run with Python stripped from PATH; portable zip and installer are really unpacked/installed and run; test logs and screenshot uploaded as artifacts.
- Test server throttling no longer depends on OS timer granularity (Windows ~15 ms).

## 0.1.2 - CI failure fixes
- Name limits are now ONE central, platform-aware function (`security.paths.name_limits`): UTF-8 bytes (file system NAME_MAX via pathconf), UTF-16 units (Windows 255 / 260), room for `.aria2` and aria2's `.1` rename, compound extensions (`.tar.gz`) kept, never cuts a character, idempotent. Reason: a 400-character Arabic name is ~800 bytes and made aria2 fail with error 16 on ext4 and Windows.
- `DownloadManager.add_url` applies it before the name is stored and before it is sent as `out`; both are the same string (tested with a recording engine).
- Engine paths are stored with `os.path.normpath` (aria2 on Windows reports `C:\\dl/file`), so the UI shows consistent separators. Reason: mixed separators are a real inconsistency, not only a test problem.
- Error log of name/path failures (aria2 codes 15-18) now records name length in chars/bytes and folder length (never the name itself).
- Tests: path assertions use `os.path.samefile` (correct on every OS); 19 new tests (limits, name pipeline, 4 real long-name downloads with SHA-256).
- UI: `invalidateFilter()` (deprecated in Qt 6.10) replaced by `beginFilterChange()/endFilterChange()` with fallback for older Qt.
- CI: `scripts/manifest.py verify` runs first and fails with a list of missing/different files when the uploaded tree is not the release (partial or mixed upload). Reason: the reported Linux error text matches the 1.0 code exactly.
- Test hygiene: unclosed `/proc` files in two tests.

## 0.1.3 - Windows test fix
- Test bug (not a program bug): `monkeypatch.setattr(os, "pathconf", ...)` fails on Windows because `os.pathconf` does not exist there. The production call was already guarded.
- Code hardening: the file-system probe is now an isolated function `_fs_name_max()` that uses `getattr(os, "pathconf", None)`, falls back to 255 on any error or nonsensical value (0, negative, non-int) and never lets a name shrink below 32 bytes.
- Tests: the small-limit simulation patches OUR probe (identical on both OSes); new tests for missing `os.pathconf`, probe errors/odd values, Unix rules forced on any OS, and a no-simulation test that creates the real files (name, `.aria2`, `.1`) on the host file system.

## 0.1.3 (workflow maintenance, program code unchanged)
- CI: `actions/checkout` v4 -> v7 and `actions/setup-python` v5 -> v7 (both run on Node 24; Node 20 is being retired by GitHub). Still pinned by commit SHA. No change to Python 3.12, dependencies or tests.

## 0.1.3 (workflow maintenance #2, program code unchanged)
- CI: `actions/upload-artifact` v4 -> v7 and `softprops/action-gh-release` v2 -> v3 (both Node 24), still pinned by commit SHA. All four actions used by the workflows now run on Node 24 (verified from `action.yml` at each pinned SHA). No input we use was removed or renamed; no action outputs are consumed.

## 0.1.3 (delivery fix 1.3.3, nothing in the program or workflows changed)
- Investigation: the 1.3.2 archive does contain the four SHA-pinned Node 24 actions; the old tag-form versions the owner saw match the 1.0 workflows exactly (only `v0.1.0-phase1` uses `@v4/@v5/@v2`), so the repository most likely kept the 1.0 `.github/workflows` (hidden folder not overwritten). Not provable without access to the repository.
- New `scripts/check_workflows.py [--rev REV]`: lists every `uses:` of the workflow files on disk or in a git revision and exits 1 unless each one is the expected pinned version. Tooling only; the program and tests are untouched.
- Guide: warning about the hidden `.github` folder + a verification step; report `docs/PHASE1.3.3_REPORT.md` with the literal final workflow files.

## 0.1.4 - Portable isolation fix
- Root cause: the program had no notion of Portable mode. `config.data_dir()` always returned `%LOCALAPPDATA%\OpenDownloadManager`, and the Portable ZIP and the Setup were built from the same folder, so a Portable copy opened (and could resume downloads of) the installed copy's database; both also shared one instance lock.
- New `odm.app.layout`: exactly one marker file next to a packaged exe decides the mode - `odm-portable.json` (Portable: `Data\` and `Downloads\` beside the exe) or `odm-installed.json` (Installed: `%LOCALAPPDATA%\OpenDownloadManager`, unchanged). No marker, both markers or a damaged marker => the program refuses to start with a clear message (exit code 5). The exe name plays no role; there is no silent fallback; a packaged exe refuses `--data-dir` and ignores `ODM_DATA_DIR`; Portable never uses another folder when its own is not writable.
- New `odm.app.portable`: when a Portable folder is moved, a verified backup of its database is made, then every path inside the old root is rewritten in one transaction (`Database.rewrite_paths`); paths outside the old root are never changed; no file is moved or deleted. In Portable mode a restored download whose saved folder is missing now fails with a clear message instead of the engine re-creating the folder (Installed behaviour is unchanged).
- New `odm.app.session.open_session`: the single start-up path (folders -> per-folder instance lock -> database -> engine) used by `main()` and by the tests. Installed and Portable can run at the same time: each has its own data folder, lock, log, engine configuration, RPC port and secret.
- `--selftest` output gains `mode`, `data_dir`, `download_dir` and (extension, see report) `db_created`, `task_count`, `rebased`, `moved`, `backup`: it now also prepares the real data layout exactly like a normal start, without engine, lock or window, so the real exe can be tested.
- Build: `build-windows.yml` stages two payloads from the neutral build (one marker each); the Portable ZIP is built from the clean staged folder; Setup is built from the Installed payload (`installer/odm.iss`); real-exe isolation checks (`scripts/exe_isolation_check.py`) run against the extracted Portable ZIP and the silently installed Setup.
- Tests: `tests/unit/test_layout.py`, `tests/unit/test_portable_paths.py`, `tests/integration/test_portable_isolation.py`.
