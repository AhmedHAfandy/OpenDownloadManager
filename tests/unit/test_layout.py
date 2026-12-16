"""Mode detection (Installed / Portable), markers and every conflict case. Pure logic: no Qt, no aria2."""
import json
import os

import pytest
from odm.app import layout as L

WIN = "win32"


def markers(folder, portable=False, installed=False, p_text=None, i_text=None):
    folder.mkdir(parents=True, exist_ok=True)
    if portable:
        (folder / L.PORTABLE_MARKER).write_text(json.dumps({"mode": "portable", "format": 1}) if p_text is None else p_text, encoding="utf-8")
    if installed:
        (folder / L.INSTALLED_MARKER).write_text(json.dumps({"mode": "installed", "format": 1}) if i_text is None else i_text, encoding="utf-8")
    return str(folder)


def detect(exe_dir, env=None, cli=None, frozen=True, platform=WIN):
    return L.detect(frozen=frozen, exe_dir=exe_dir, env=env or {}, platform=platform, cli_data_dir=cli, home="/home/u")


def test_portable_marker_gives_portable_layout_next_to_the_exe(tmp_path):
    exe = markers(tmp_path / "ODM", portable=True)
    lay = detect(exe, {"LOCALAPPDATA": str(tmp_path / "Local")})
    assert lay.mode == "portable" and lay.root == os.path.abspath(exe)
    assert lay.data_dir == os.path.join(lay.root, "Data") and lay.download_dir == os.path.join(lay.root, "Downloads")


def test_installed_marker_keeps_the_existing_localappdata_folder(tmp_path):
    exe = markers(tmp_path / "ODM", installed=True)
    env = {"LOCALAPPDATA": str(tmp_path / "Local"), "APPDATA": str(tmp_path / "Roaming")}
    lay = detect(exe, env)
    assert lay.mode == "installed" and lay.download_dir is None
    assert lay.data_dir == os.path.join(env["LOCALAPPDATA"], "OpenDownloadManager")   # identical to every previous release
    assert lay.data_dir == L.installed_data_dir(env, WIN)


def test_installed_falls_back_to_appdata_only_like_before(tmp_path):
    exe = markers(tmp_path / "ODM", installed=True)
    assert detect(exe, {"APPDATA": str(tmp_path / "R")}).data_dir == os.path.join(str(tmp_path / "R"), "OpenDownloadManager")


def test_both_markers_refuse_to_start(tmp_path):
    exe = markers(tmp_path / "ODM", portable=True, installed=True)
    with pytest.raises(L.LayoutError, match="Both"):
        detect(exe)


def test_no_marker_refuses_to_start_and_does_not_guess(tmp_path):
    exe = markers(tmp_path / "ODM")
    with pytest.raises(L.LayoutError, match="Neither"):
        detect(exe, {"LOCALAPPDATA": str(tmp_path / "Local")})   # an installed data folder existing must not matter
    (tmp_path / "Local" / "OpenDownloadManager").mkdir(parents=True)
    with pytest.raises(L.LayoutError, match="Neither"):
        detect(exe, {"LOCALAPPDATA": str(tmp_path / "Local")})


@pytest.mark.parametrize("which,text", [("p", "{not json"), ("p", ""), ("p", "[]"), ("p", json.dumps({"mode": "installed"})),
                                        ("i", "{"), ("i", json.dumps({"mode": "portable"}))])
def test_damaged_or_mismatched_marker_refuses(tmp_path, which, text):
    exe = markers(tmp_path / "ODM", portable=which == "p", installed=which == "i",
                  p_text=text if which == "p" else None, i_text=text if which == "i" else None)
    with pytest.raises(L.LayoutError, match="damaged|does not describe"):
        detect(exe)


def test_the_mode_never_depends_on_file_or_folder_names(tmp_path):
    a = detect(markers(tmp_path / "OpenDownloadManager-Portable", installed=True), {"LOCALAPPDATA": "x"})
    b = detect(markers(tmp_path / "Setup-Installed", portable=True), {"LOCALAPPDATA": "x"})
    assert a.mode == "installed" and b.mode == "portable"


def test_packaged_program_refuses_data_dir_and_ignores_the_env_override(tmp_path):
    exe = markers(tmp_path / "ODM", portable=True)
    with pytest.raises(L.LayoutError, match="--data-dir"):
        detect(exe, cli=str(tmp_path / "other"))
    lay = detect(exe, {"ODM_DATA_DIR": str(tmp_path / "installed-data")})
    assert lay.data_dir == os.path.join(os.path.abspath(exe), "Data")       # cannot be pointed at the other mode


def test_development_runs_keep_the_overrides(tmp_path):
    assert detect("", cli=str(tmp_path / "c"), frozen=False).mode == "custom"
    assert detect("", {"ODM_DATA_DIR": str(tmp_path / "e")}, frozen=False).data_dir == os.path.abspath(str(tmp_path / "e"))
    dev = detect("", {"LOCALAPPDATA": str(tmp_path / "L")}, frozen=False)
    assert dev.mode == "dev" and dev.data_dir == os.path.join(str(tmp_path / "L"), "OpenDownloadManager")


def test_prepare_creates_portable_folders(tmp_path):
    lay = detect(markers(tmp_path / "ODM", portable=True))
    L.prepare(lay)
    assert os.path.isdir(lay.data_dir) and os.path.isdir(lay.download_dir)
    assert not [f for f in os.listdir(lay.data_dir) if f.startswith(".odm-write-test")]


def test_unwritable_portable_folder_stops_and_never_uses_another_folder(tmp_path):
    local = tmp_path / "Local"
    exe = markers(tmp_path / "ODM", portable=True)
    (tmp_path / "ODM" / "Data").write_text("a FILE where the Data folder should be")   # cannot be a folder -> not usable
    lay = detect(exe, {"LOCALAPPDATA": str(local)})
    with pytest.raises(L.LayoutError, match="never use another data folder"):
        L.prepare(lay)
    assert not local.exists(), "nothing may be created in the installed location"
