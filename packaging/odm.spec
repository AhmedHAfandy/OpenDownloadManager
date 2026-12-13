# PyInstaller spec - one-folder build (faster start than one-file; installer/portable both zip this folder).
# Run from the repository root:  pyinstaller packaging/odm.spec
import os
from PyInstaller.utils.hooks import collect_data_files

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
binaries, datas = [], []

aria2 = os.environ.get("ODM_BUNDLE_ARIA2") or os.path.join(ROOT, "packaging", "bin", "aria2c.exe")
if os.path.isfile(aria2):
    # As DATA, not a PyInstaller "binary": it is a standalone program, so no dependency analysis or
    # rewriting is wanted; copied byte-for-byte. Found by odm.app.config.find_aria2().
    datas.append((aria2, "bin"))
elif os.environ.get("ODM_REQUIRE_ARIA2") == "1":
    raise SystemExit("aria2c not found to bundle (packaging/bin/aria2c.exe) - refusing to build a broken package")
else:
    print("WARNING: aria2c not bundled (set ODM_BUNDLE_ARIA2 or put packaging/bin/aria2c.exe)")

for extra in ("LICENSE", "NOTICE", "THIRD_PARTY_LICENSES.md", "CHANGELOG.md"):
    datas.append((os.path.join(ROOT, extra), "."))
lic = os.path.join(ROOT, "packaging", "licenses")
if os.path.isdir(lic):
    datas.append((lic, "licenses"))

EXCLUDES = ["tkinter", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtWebEngineCore", "PySide6.Qt3DCore",
            "PySide6.QtMultimedia", "PySide6.QtPdf", "PySide6.QtCharts", "PySide6.QtDataVisualization"]

a = Analysis([os.path.join(ROOT, "packaging", "launcher.py")], pathex=[os.path.join(ROOT, "src")],
             binaries=binaries, datas=datas, hiddenimports=[], excludes=EXCLUDES, noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="OpenDownloadManager",
          console=False, upx=False, icon=None)
coll = COLLECT(exe, a.binaries, a.datas, name="OpenDownloadManager", upx=False)
