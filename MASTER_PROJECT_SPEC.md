# Open Download Manager (ODM) — Master Project Spec
Version of this document: 0.1 (Phase 0). Status: decisions below are binding until changed here with a documented reason.

## 1. Verified environment (measured, not assumed)
- Cloud sandbox: Ubuntu 24.04 x86_64, 1 vCPU, ~3.9 GB RAM, Python 3.12, Node 22, git, gcc, ffmpeg 6.1.
- No Windows, no Wine, no NSIS/Inno Setup installed. Network allowed: PyPI, GitHub, npm, Ubuntu apt.
- Verified working here: aria2 1.37.0 (apt), PySide6 6.12.1 (Qt offscreen OK), yt-dlp 2026.12.06, PyInstaller 6.22.3, pytest.
- Consequence: all logic, UI (headless), engine and tests can be run and verified here on Linux. A real Windows .exe/Setup/Portable can NOT be produced in this sandbox; PyInstaller does not cross-compile. It will be built by GitHub Actions on a `windows-latest` runner (free for public repos). Until that build runs and its artifacts are tested, no Windows deliverable is claimed.

## 2. Final technology decisions
| Area | Decision | Reason |
|---|---|---|
| Language | Python 3.12 | fast to build/test, rich ecosystem, PyInstaller packaging |
| UI | PySide6 (Qt Widgets, not QML) | native RTL support, lower RAM than QML/Chromium, stable on Windows |
| Engine | aria2 1.37.0 as separate process, JSON-RPC over WebSocket/HTTP on 127.0.0.1 only, random `rpc-secret` per session | mature multi-connection/resume engine; process isolation keeps UI responsive |
| Engine abstraction | `DownloadEngine` interface + `Aria2Adapter` | UI never talks to aria2 directly |
| Storage | SQLite (WAL, per-row JSON errors, schema versioning) | no server, corruption of one row must not lose others |
| Video | yt-dlp as optional separate component, FFmpeg optional | licenses and size; user can omit both |
| Browser link | WebExtension (Chrome MV3, Firefox) + Native Messaging host (same exe, `--native-host`) | no open network port exposed to websites |
| Not Electron | Electron rejected: ~150-300 MB idle RAM vs. 6 GB / Pentium 2020M target |
| Installer | Inno Setup (open source) built in CI; Portable = zip of PyInstaller one-folder build | one-folder starts faster than one-file |

## 3. Performance budget (to be measured, Phase 7)
- Idle RAM (UI + aria2): target < 150 MB; CPU idle < 1%.
- Cold start: target < 3 s on the reference device class.
- UI refresh from aria2: batched, ≤ 2 updates/s when window visible, 0 when minimised to tray.
- Default: 3 concurrent downloads, 8 connections per file (Balanced preset).
- Reference device: Pentium 2020M 2.4 GHz x2, 6 GB RAM, SSD, Windows 10 x64. The sandbox is only a proxy; real device numbers will be reported as "not measured" unless obtained.

## 4. Licensing review (preliminary, to be re-verified per exact release)
- Project: GPL-3.0-or-later (proposed).
- aria2: GPL-2.0-or-later (with OpenSSL exception). Run as separate process; source offer required when redistributing the binary. Compatible with GPLv3 distribution.
- PySide6/Qt: LGPL-3.0 (Essentials modules used). Dynamic linking via the PySide6 wheels; LGPL notices and re-link ability must be documented.
- yt-dlp: Unlicense (public domain). FFmpeg: LGPL-2.1+ or GPL depending on build; ship only an LGPL build or leave it as user-supplied optional download.
- PyInstaller: GPL-2.0 with bootloader exception, allows any license for the output.
- Windows aria2 binary: taken from the official aria2 GitHub release (win-64bit), checksum-verified in CI.
- Not a legal opinion; recorded in THIRD_PARTY_LICENSES.md as work progresses.

## 5. Architecture
```
UI (PySide6)  ->  Services (TaskManager, Scheduler, Settings, Notifier, Clipboard)
                      |                      |
              DownloadEngine (interface)   Database (SQLite)
                      |
               Aria2Adapter -> aria2c process (127.0.0.1 JSON-RPC)
Browser extension -> Native Messaging host (--native-host) -> local IPC (named pipe / loopback + token) -> app
VideoEngine (yt-dlp) is a second adapter behind the same task model.
```
Rules: UI depends only on services; services depend on `DownloadEngine`; no module logs cookies, tokens or passwords.

## 6. Security baseline
Loopback-only RPC with random secret; Native Messaging allow-listed extension IDs; path-traversal checks on all filenames; never auto-run downloads; no overwrite without confirmation; SSL verification on by default; no telemetry; update check optional and off-by-default-capable.

## 7. Test plan (maps to the 20 required areas)
Local test HTTP server (Range / no-Range / flaky / slow / large sparse files) + SHA-256 comparison. Layers: unit (filenames, URL validation, DB, settings), integration (aria2 adapter vs local server, resume after process kill), UI smoke (offscreen Qt), performance (RAM/CPU samples). Each report separates "executed and passed", "executed and failed" and "not executed".

## 8. Open decisions requiring the owner (see ROADMAP)
1. GitHub repository/account for CI Windows build and Releases.
2. Confirm GPL-3.0-or-later as project license.
