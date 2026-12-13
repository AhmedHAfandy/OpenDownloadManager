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
    assert len(out.encode()) <= 200 and out.endswith(".zip")


def test_guess_filename():
    assert guess_filename("https://x.org/dir/a%20b.zip?token=1") == "a b.zip"
    assert guess_filename("https://x.org/%D9%85%D9%84%D9%81.bin") == "ملف.bin"
    assert guess_filename("https://x.org/") == "download"


def test_ensure_within(tmp_path):
    inside = tmp_path / "a" / "b.txt"
    assert ensure_within(str(tmp_path), str(inside)).startswith(os.path.realpath(tmp_path))
    with pytest.raises(ValueError):
        ensure_within(str(tmp_path), str(tmp_path / ".." / "outside.txt"))


def test_bidi_override_characters_are_removed():
    # "photo<RLO>gnp.exe" would be DISPLAYED as "photoexe.png" - a classic spoofing trick
    assert sanitize_filename("photo\u202egnp.exe") == "photognp.exe"
    assert sanitize_filename("a\u2066b\u2069c.txt") == "abc.txt"
    assert sanitize_filename("ملف\u200f.pdf") == "ملف\u200f.pdf"  # legitimate RLM in Arabic names is kept


def test_fit_name_respects_path_limit_and_keeps_extension(tmp_path):
    from odm.security.paths import PATH_LIMIT, fit_name, utf16_len
    long = "x" * 400 + ".tar.gz"
    out = fit_name(str(tmp_path), long)
    assert out.endswith(".tar.gz") and utf16_len(os.path.join(str(tmp_path), out)) + len(".aria2") <= PATH_LIMIT
    assert fit_name(str(tmp_path), "short.zip") == "short.zip"
    with pytest.raises(ValueError):
        fit_name("d" * 300, "a.zip")


def test_remove_with_retry(tmp_path):
    from odm.security.paths import remove_with_retry
    f = tmp_path / "x"
    f.write_text("1")
    assert remove_with_retry(str(f)) and not f.exists()
    assert remove_with_retry(str(f))  # already gone counts as success


def test_names_are_capped_in_utf8_bytes_too():
    out = sanitize_filename("ن" * 400 + ".bin")
    assert out.endswith(".bin") and len(out.encode("utf-8")) <= 200
    assert out.encode("utf-8").decode("utf-8") == out  # no half characters
