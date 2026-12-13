"""UI smoke tests on Qt's offscreen platform (no display needed)."""
import time

import pytest
from conftest import MB
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from odm.core.models import Status
from odm.ui.add_dialog import AddDownloadDialog
from odm.ui.models import COLUMNS, DownloadsModel, TASK_ROLE
from odm.ui.main_window import MainWindow

pytestmark = pytest.mark.needs_aria2


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def pump(qapp, cond, timeout=40):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        qapp.processEvents()
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_add_dialog_validation_shows_reason(qapp, tmp_path):
    dlg = AddDownloadDialog(str(tmp_path))
    ok_btn = dlg.buttons.button(dlg.buttons.StandardButton.Ok)
    assert not ok_btn.isEnabled()
    dlg.url.setText("ftp//broken")
    assert not ok_btn.isEnabled() and dlg.reason.text()
    dlg.url.setText("https://example.com/a.zip")
    assert ok_btn.isEnabled() and dlg.reason.text() == ""
    dlg.limit.setValue(100)
    v = dlg.values()
    assert v["url"] == "https://example.com/a.zip" and v["speed_limit"] == 100 * 1024 and v["start_now"]


def test_window_shows_download_progress_and_completion(qapp, manager, server):
    win = MainWindow(manager, poll_interval_ms=200)
    try:
        task = win.add_download(url=f"{server.base}/slow/{6 * MB}/ui.bin?bps=1500000", connections=4)
        assert task is not None
        status_col = COLUMNS.index("status")
        assert pump(qapp, lambda: win.model.rowCount() == 1 and win.model.task_at(0).status is Status.DOWNLOADING)
        assert win.model.index(0, status_col).data() == "Downloading"
        assert pump(qapp, lambda: win.model.task_at(0).status is Status.COMPLETED, 60)
        row = win.model.task_at(0)
        assert row.filename == "ui.bin" and row.progress == 100.0
        assert win.model.index(0, COLUMNS.index("progress")).data() == "100%"
        assert "Completed 1" in win.stat_label.text() and "aria2" in win.engine_label.text()
        # sidebar filtering
        win.sidebar.setCurrentRow(2)  # Completed
        assert win.proxy.rowCount() == 1
        win.sidebar.setCurrentRow(1)  # Downloading
        assert win.proxy.rowCount() == 0
        win.sidebar.setCurrentRow(0)
        win.table.selectRow(0)
        assert win.act_remove.isEnabled() and not win.act_pause.isEnabled()
    finally:
        win.shutdown()


def test_window_shows_failure_reason(qapp, manager, server):
    win = MainWindow(manager, poll_interval_ms=200)
    try:
        win.add_download(url=f"{server.base}/status/404")
        assert pump(qapp, lambda: win.model.rowCount() == 1 and win.model.task_at(0).status is Status.FAILED, 40)
        text = win.model.index(0, COLUMNS.index("status")).data()
        assert text.startswith("Failed:") and "not found" in text.lower()
        assert win.model.index(0, 0).data(Qt.ItemDataRole.ToolTipRole)
    finally:
        win.shutdown()
