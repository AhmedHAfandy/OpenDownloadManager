import os
import pytest
from odm.security.paths import ensure_within, guess_filename, sanitize_filename


@pytest.mark.parametrize("raw,expected", [
    ("report.pdf", "report.pdf"),
    ("../../etc/passwd", "passwd"),
    ("..\\..\\windows\\system32\\evil.dll", "evil.dll"),
    ("a/b/c.txt", "c.txt"),
    ("..", "download"),
    ("", "download"),
    ("   ...  ", "download"),
    ("na<me>:x|y?.zip", "na_me__x_y_.zip"),
    ("CON", "_CON"),
    ("nul.txt", "_nul.txt"),
    ("ملف اختبار.bin", "ملف اختبار.bin"),
    ("file with spaces.zip", "file with spaces.zip"),
    ("trailing.dot.", "trailing.dot"),
])
def test_sanitize(raw, expected):
    assert sanitize_filename(raw) == expected


def test_sanitize_never_contains_separator_or_dotdot():
    for raw in ["..//..//x", "a\\..\\b", "....//x", "x/../../y"]:
        out = sanitize_filename(raw)
        assert "/" not in out and "\\" not in out and out != ".."


def test_sanitize_length_limit_keeps_extension():
    out = sanitize_filename("a" * 500 + ".zip")
    assert len(out) <= 180 and out.endswith(".zip")


def test_guess_filename():
    assert guess_filename("https://x.org/dir/a%20b.zip?token=1") == "a b.zip"
    assert guess_filename("https://x.org/%D9%85%D9%84%D9%81.bin") == "ملف.bin"
    assert guess_filename("https://x.org/") == "download"


def test_ensure_within(tmp_path):
    inside = tmp_path / "a" / "b.txt"
    assert ensure_within(str(tmp_path), str(inside)).startswith(os.path.realpath(tmp_path))
    with pytest.raises(ValueError):
        ensure_within(str(tmp_path), str(tmp_path / ".." / "outside.txt"))
