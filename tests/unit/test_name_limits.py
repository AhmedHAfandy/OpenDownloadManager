"""The one place that decides how long a file name may be (UTF-8 bytes, UTF-16 units, path length)."""
import ntpath
import os

import pytest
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
    monkeypatch.setattr(os, "pathconf", lambda *_: 143)       # e.g. eCryptfs
    units, nbytes = name_limits(str(tmp_path), windows=False)
    out = fit_name(str(tmp_path), "ن" * 400 + ".bin")
    assert nbytes <= 143 - len(".aria2") - 2 and len(out.encode()) <= nbytes and out.endswith(".bin")


def test_engine_paths_with_mixed_separators_are_normalised_for_windows():
    # what aria2.exe reports vs what the user/UI should see
    assert normalize_engine_path("C:\\Users\\x\\dl/file name.zip", ntpath) == "C:\\Users\\x\\dl\\file name.zip"
    assert ntpath.dirname(normalize_engine_path("D:/a/dl/ملف.bin", ntpath)) == "D:\\a\\dl"
    assert normalize_engine_path("", ntpath) == ""
