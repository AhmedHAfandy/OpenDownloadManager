from odm.core.categories import categorize
from odm.core.errors import friendly_error
from odm.core.format import human_eta, human_size, human_speed
from odm.core.models import Status, Task


def test_format():
    assert human_size(0) == "0 B" and human_size(1536) == "1.5 KB" and human_size(5 * 1024 ** 3) == "5.0 GB"
    assert human_size(-1) == "—"
    assert human_speed(0) == "" and human_speed(2048) == "2.0 KB/s"
    assert human_eta(None) == "" and human_eta(59) == "59s" and human_eta(125) == "2m 05s" and human_eta(3700) == "1h 01m"


def test_categories():
    assert categorize("a.MP4") == "video" and categorize("b.zip") == "archives" and categorize("c") == "other"
    assert categorize("ملف.pdf") == "documents"


def test_friendly_errors_do_not_leak_raw_text():
    assert "404" in friendly_error(3, "http://x/?token=SECRET")
    assert "SECRET" not in friendly_error(3, "http://x/?token=SECRET")
    assert "999" in friendly_error(999)


def test_task_progress_eta():
    t = Task(id=1, url="u", total_bytes=1000, completed_bytes=250, speed=50, status=Status.DOWNLOADING)
    assert t.progress == 25.0 and t.eta_seconds == 15
    assert Task(id=2, url="u", status=Status.PAUSED, speed=5, total_bytes=10).eta_seconds is None


def test_friendly_error_reads_engine_text_for_code_1():
    assert "could not connect" in friendly_error(1, "Failed to establish connection, cause: Connection refused").lower()
    assert "dns" in friendly_error(1, "Name or service not known").lower()
    assert "certificate" in friendly_error(1, "SSL/TLS handshake failure").lower()
    assert friendly_error(4).startswith("The file was not found")


def test_windows_style_engine_messages_are_mapped():
    assert "dns" in friendly_error(1, "No such host is known.").lower()
    assert "could not connect" in friendly_error(1, "No connection could be made because the target machine actively refused it").lower()
