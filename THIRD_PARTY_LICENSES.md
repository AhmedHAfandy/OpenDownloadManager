# Third-party components (preliminary — verified per release in Phase 8)
- aria2 — GPL-2.0-or-later (OpenSSL exception) — https://github.com/aria2/aria2
- PySide6 / Qt — LGPL-3.0 — https://doc.qt.io/qtforpython-6/
- yt-dlp — Unlicense — https://github.com/yt-dlp/yt-dlp
- FFmpeg — LGPL-2.1+/GPL depending on build — https://ffmpeg.org/legal.html
- PyInstaller — GPL-2.0 with bootloader exception

## Shipped in the Windows package (see the `licenses/` folder inside it)
- aria2 1.37.0 (unmodified official win-64bit build): licence texts + link to the exact source tarball in `licenses/aria2/`.
- Qt 6 / PySide6: LGPL-3.0, unmodified shared libraries, texts in `licenses/Qt-PySide6/`.
- Python 3.12 runtime: PSF licence note in `licenses/Python/`.
- Not shipped by default: yt-dlp, FFmpeg.
Status: preliminary, not legal advice. Re-verify per release in Phase 8.
