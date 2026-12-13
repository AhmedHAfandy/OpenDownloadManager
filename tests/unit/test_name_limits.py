"""The one place that decides how long a file name may be (UTF-8 bytes, UTF-16 units, path length)."""
import ntpath
import os

import pytest
from odm.security import paths
from odm.security.paths import (MAX_NAME_BYTES, PATH_LIMIT, fit_name, name_limits, normalize_engine_path,
                                sanitize_filename, utf16_len)

CASES = {
    "arabic_400": "ن" * 400 + ".bin",
    "english_400_pdf": "a" * 400 + ".pdf",
    "spaces": "my very long report name " * 30 + ".zip",
    "arabic_spaces_multi_ext": "ملف اختبار طويل جدا " * 25 + ".tar.gz",
    "emoji_surrogates": "😀" * 300 + ".bin",
    "mixed_rtl_ltr": "تقرير report 2026 " * 40 + ".docx",
}
EXPECTED_EXT = {"arabic_400": ".bin", "english_400_pdf": ".pdf", "spaces": ".zip",
                "arabic_spaces_multi_ext": ".tar.gz", "emoji_surrogates": ".bin", "mixed_rtl_ltr": ".docx"}


@pytest.mark.parametrize("label", CASES)
def test_every_limit_is_respected_and_extension_survives(label, tmp_path):
    out = fit_name(str(tmp_path), sanitize_filename(CASES[label], directory=str(tmp_path)))
    units, nbytes = name_limits(str(tmp_path))
    assert out.endswith(EXPECTED_EXT[label]), out[-12:]
    assert len(out.encode("utf-8")) <= nbytes <= MAX_NAME_BYTES
    assert utf16_len(out) <= units
    # whole path incl. aria2's control file and its ".1" rename stays within the Windows-style limit
    assert utf16_len(os.path.join(os.path.abspath(tmp_path), out)) + len(".aria2") + 2 <= PATH_LIMIT
    assert out.encode("utf-8").decode("utf-8") == out            # no half characters
    assert out == out.strip(" .") and out != EXPECTED_EXT[label]  # no dangling space/dot, not only an extension
    assert fit_name(str(tmp_path), out) == out                    # idempotent


def test_short_names_are_left_alone(tmp_path):
    for n in ("a.zip", "تقرير.pdf", "my file (1).tar.gz"):
        assert fit_name(str(tmp_path), sanitize_filename(n, directory=str(tmp_path))) == n


def test_windows_limits_depend_on_the_folder_length():
    short = name_limits("D:\\dl", windows=True)[0]
    deep = name_limits("D:\\a\\_temp\\pytest-of-runneradmin\\pytest-0\\test_overlong_requested_name_i0\\dl", windows=True)[0]
    assert deep < short <= 255 - len(".aria2") - 2
    # a long ASCII name (1 byte per char, so only the PATH limit binds) is shortened MORE inside the deep folder
    from odm.security.paths import _cap
    assert len(_cap("a" * 400 + ".bin", deep, 200)) < len(_cap("a" * 400 + ".bin", short, 200))
    assert len(_cap("a" * 400 + ".bin", deep, 200)) == deep


def test_folder_that_leaves_no_room_is_refused_with_a_clear_message(tmp_path):
    with pytest.raises(ValueError, match="too long"):
        fit_name(str(tmp_path / ("d" * 120) / ("e" * 120)), "a.zip")


def test_filesystem_with_a_small_name_limit_is_honoured(tmp_path, monkeypatch):
    # Simulates what the file-system probe reports (e.g. eCryptfs: 143 bytes). Patches OUR probe function,
    # not os.pathconf, so the test is identical on Linux and Windows (os.pathconf does not exist on Windows).
    monkeypatch.setattr(paths, "_fs_name_max", lambda _directory: 143)
    units, nbytes = name_limits(str(tmp_path), windows=False)
    # fit_name uses the host platform's rules, so exercise the Unix rules through _cap with the same limits
    out = paths._cap("ن" * 400 + ".bin", units, nbytes)
    assert nbytes <= 143 - len(".aria2") - 2
    assert len(out.encode()) <= nbytes and out.endswith(".bin")


def test_probe_result_is_used_by_fit_name_on_unix_rules(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "_fs_name_max", lambda _directory: 143)
    monkeypatch.setattr(paths.sys, "platform", "linux")        # force the Unix branch on any OS
    out = fit_name(str(tmp_path), "ن" * 400 + ".bin")
    assert len(out.encode()) <= 143 - len(".aria2") - 2 and out.endswith(".bin")


@pytest.mark.parametrize("reported", [0, -1, 7, None, "x"])
def test_nonsensical_probe_values_fall_back_to_the_default(tmp_path, monkeypatch, reported):
    # os.pathconf is added with raising=False so this works where it does not exist (Windows)
    monkeypatch.setattr(os, "pathconf", lambda *_a: reported, raising=False)
    assert paths._fs_name_max(str(tmp_path)) == paths.DEFAULT_FS_NAME_MAX
    assert name_limits(str(tmp_path), windows=False)[1] == paths.MAX_NAME_BYTES


def test_probe_errors_fall_back_to_the_default(tmp_path, monkeypatch):
    def boom(*_a):
        raise OSError("probe failed")
    monkeypatch.setattr(os, "pathconf", boom, raising=False)
    assert paths._fs_name_max(str(tmp_path)) == paths.DEFAULT_FS_NAME_MAX


def test_program_works_when_os_pathconf_does_not_exist(tmp_path, monkeypatch):
    """Windows has no os.pathconf: nothing may crash and the long Arabic name must still be shortened."""
    monkeypatch.delattr(os, "pathconf", raising=False)            # absent on Windows already; removed elsewhere
    assert not hasattr(os, "pathconf")
    assert paths._fs_name_max(str(tmp_path)) == paths.DEFAULT_FS_NAME_MAX
    for windows in (False, True):
        units, nbytes = name_limits(str(tmp_path), windows=windows)
        assert nbytes == paths.MAX_NAME_BYTES and units > 0
    out = fit_name(str(tmp_path), sanitize_filename("ن" * 400 + ".bin", directory=str(tmp_path)))
    assert out.endswith(".bin") and len(out.encode()) <= paths.MAX_NAME_BYTES


@pytest.mark.parametrize("label", ["arabic_400", "english_400_pdf", "arabic_spaces_multi_ext"])
def test_the_real_file_system_accepts_the_shortened_names(label, tmp_path):
    """No simulation: create the real files (name, aria2 control file, '.1' rename) on THIS machine's
    file system. Works on Linux and Windows, so it checks the actual limits of whichever system runs it."""
    name = fit_name(str(tmp_path), sanitize_filename(CASES[label], directory=str(tmp_path)))
    for variant in (name, name + ".aria2", name[: -len(EXPECTED_EXT[label])] + ".1" + EXPECTED_EXT[label]):
        path = tmp_path / variant
        path.write_bytes(b"x")
        assert path.exists() and os.path.getsize(path) == 1


def test_engine_paths_with_mixed_separators_are_normalised_for_windows():
    # what aria2.exe reports vs what the user/UI should see
    assert normalize_engine_path("C:\\Users\\x\\dl/file name.zip", ntpath) == "C:\\Users\\x\\dl\\file name.zip"
    assert ntpath.dirname(normalize_engine_path("D:/a/dl/ملف.bin", ntpath)) == "D:\\a\\dl"
    assert normalize_engine_path("", ntpath) == ""
