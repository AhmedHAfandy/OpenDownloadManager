import pytest
from odm.security.urlcheck import redact_url, validate_url


@pytest.mark.parametrize("url", ["http://a.com/f.zip", "https://a.com:8443/x?y=1", "ftp://h/f", "sftp://h/f",
                                 "http://127.0.0.1:8080/data/10"])
def test_valid(url):
    assert validate_url(url).ok


@pytest.mark.parametrize("url,code", [
    ("", "empty"), ("   ", "empty"), ("example.com/file", "no_scheme"), ("file:///etc/passwd", "scheme"),
    ("javascript:alert(1)", "scheme"), ("http://", "no_host"), ("http://a.com:99999/x", "malformed"),
    ("http://a.com/a b", "whitespace"), ("http://a.com/\x00x", "whitespace"), ("http://" + "a" * 9000, "too_long"),
])
def test_invalid_has_reason(url, code):
    r = validate_url(url)
    assert not r.ok and r.code == code and r.message


def test_redact_removes_secrets():
    out = redact_url("https://user:pw@host.com:8443/path/f.zip?token=SECRET#frag")
    assert "SECRET" not in out and "pw" not in out and "user" not in out
    assert out == "https://host.com:8443/path/f.zip"
