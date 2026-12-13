"""Main window: sidebar sections, toolbar, downloads table, status bar."""
from __future__ import annotations

import os

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QHeaderView, QLabel, QLineEdit, QListWidget, QMainWindow,
                               QMenu, QMessageBox, QSizePolicy, QSplitter, QTableView, QToolBar)

from odm.core.format import human_size, human_speed
from odm.core.models import Status, Task
from odm.downloads.manager import DownloadManager, DuplicateUrlError, InvalidUrlError
from odm.ui.add_dialog import AddDownloadDialog
from odm.ui.models import COLUMNS, SECTIONS, TASK_ROLE, DownloadsModel, DownloadsProxy, ProgressDelegate
from odm.ui.poller import Poller


class MainWindow(QMainWindow):
    def __init__(self, manager: DownloadManager, poll_interval_ms: int = 1000, start_poller: bool = True):
        super().__init__()
        self.manager = manager
        self.setWindowTitle("Open Download Manager")
        self.resize(1180, 640)

        self.model = DownloadsModel()
        self.proxy = DownloadsProxy()
        self.proxy.setSourceModel(self.model)

        self.sidebar = QListWidget()
        self.sidebar.addItems(list(SECTIONS))
        self.sidebar.setMaximumWidth(190)
        self.sidebar.setCurrentRow(0)
        self.sidebar.currentTextChanged.connect(self.proxy.set_section)

        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(COLUMNS.index("added"), Qt.SortOrder.DescendingOrder)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setItemDelegate(ProgressDelegate(self.table))
        self.table.verticalHeader().setVisible(False)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        header = self.table.horizontalHeader()
        header.setSectionsMovable(True)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        self.table.setColumnWidth(0, 300)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._update_actions())

        split = QSplitter()
        split.addWidget(self.sidebar)
        split.addWidget(self.table)
        split.setStretchFactor(1, 1)
        self.setCentralWidget(split)

        self._build_toolbar()
        self.stat_label = QLabel()
        self.engine_label = QLabel()
        self.statusBar().addWidget(self.stat_label, 1)
        self.statusBar().addPermanentWidget(self.engine_label)

        self.poller: Poller | None = None
        self.refresh()
        if start_poller:
            self.poller = Poller(manager, poll_interval_ms)
            self.poller.synced.connect(self.refresh)
            self.poller.failed.connect(lambda msg: self.statusBar().showMessage(f"Engine problem: {msg}", 8000))
            self.poller.start()

    # -- toolbar / actions -----------------------------------------------------
    def _build_toolbar(self) -> None:
        tb = QToolBar("Main")
        tb.setMovable(False)
        tb.setIconSize(QSize(18, 18))
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.addToolBar(tb)
        self.act_add = self._action(tb, "Add URL", self.show_add_dialog, "Ctrl+N")
        tb.addSeparator()
        self.act_pause = self._action(tb, "Pause", lambda: self._each(self.manager.pause))
        self.act_resume = self._action(tb, "Resume", lambda: self._each(self.manager.resume))
        self.act_cancel = self._action(tb, "Cancel", self._cancel_selected)
        self.act_retry = self._action(tb, "Retry", lambda: self._each(self.manager.retry))
        self.act_remove = self._action(tb, "Remove from list", self._remove_selected, "Del")
        tb.addSeparator()
        self._action(tb, "Pause all", lambda: self._guard(self.manager.pause_all))
        self._action(tb, "Resume all", lambda: self._guard(self.manager.resume_all))
        search = QLineEdit()
        search.setPlaceholderText("Search…")
        search.setClearButtonEnabled(True)
        search.setMaximumWidth(240)
        search.textChanged.connect(self.proxy.set_text)
        spacer = QLabel()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        tb.addWidget(spacer)
        tb.addWidget(search)

    def _action(self, tb, text, slot, shortcut=None) -> QAction:
        act = QAction(text, self)
        act.triggered.connect(lambda _=False: slot())
        if shortcut:
            act.setShortcut(shortcut)
        tb.addAction(act)
        return act

    def selected_tasks(self) -> list[Task]:
        rows = {self.proxy.mapToSource(i).row() for i in self.table.selectionModel().selectedRows()}
        return [self.model.task_at(r) for r in sorted(rows)]

    def _update_actions(self) -> None:
        sel = self.selected_tasks()
        has = lambda *s: any(t.status in s for t in sel)
        self.act_pause.setEnabled(has(Status.QUEUED, Status.DOWNLOADING))
        self.act_resume.setEnabled(has(Status.PAUSED))
        self.act_cancel.setEnabled(has(Status.QUEUED, Status.DOWNLOADING, Status.PAUSED))
        self.act_retry.setEnabled(has(Status.FAILED, Status.CANCELED))
        self.act_remove.setEnabled(has(Status.COMPLETED, Status.FAILED, Status.CANCELED))

    def _guard(self, fn, *args) -> None:
        try:
            fn(*args)
        except Exception as exc:
            QMessageBox.warning(self, "Open Download Manager", str(exc))
        self.refresh()

    def _each(self, fn) -> None:
        for t in self.selected_tasks():
            self._guard(fn, t.id)

    def _cancel_selected(self) -> None:
        tasks = [t for t in self.selected_tasks() if t.status in (Status.QUEUED, Status.DOWNLOADING, Status.PAUSED)]
        if not tasks:
            return
        if QMessageBox.question(self, "Cancel download",
                                f"Cancel {len(tasks)} download(s)? The partial files will be deleted.") \
                == QMessageBox.StandardButton.Yes:
            for t in tasks:
                self._guard(self.manager.cancel, t.id)

    def _remove_selected(self) -> None:
        for t in self.selected_tasks():
            if t.status in (Status.COMPLETED, Status.FAILED, Status.CANCELED):
                self._guard(self.manager.remove_record, t.id)  # list entry only; files stay on disk

    def _context_menu(self, pos) -> None:
        sel = self.selected_tasks()
        if not sel:
            return
        t = sel[0]
        menu = QMenu(self)
        for act in (self.act_pause, self.act_resume, self.act_cancel, self.act_retry):
            menu.addAction(act)
        menu.addSeparator()
        if t.status is Status.COMPLETED and t.file_path:
            menu.addAction("Open file", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(t.file_path)))
        if t.directory and os.path.isdir(t.directory):
            menu.addAction("Open folder", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(t.directory)))
        menu.addAction("Copy link", lambda: QGuiApplication.clipboard().setText(t.url))
        if t.file_path:
            menu.addAction("Copy file path", lambda: QGuiApplication.clipboard().setText(t.file_path))
        menu.addSeparator()
        menu.addAction(self.act_remove)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    # -- adding ------------------------------------------------------------------
    def show_add_dialog(self, url: str = "") -> None:
        dlg = AddDownloadDialog(self.manager.default_dir, self, url)
        if dlg.exec():
            self.add_download(**dlg.values())

    def add_download(self, **values) -> Task | None:
        """Add a download, asking the user what to do about duplicates / invalid links."""
        try:
            task = self.manager.add_url(**values)
        except InvalidUrlError as exc:
            QMessageBox.warning(self, "Invalid link", exc.message)
            return None
        except DuplicateUrlError as exc:
            box = QMessageBox(QMessageBox.Icon.Question, "Duplicate link",
                              f"This link is already in the list ({exc.existing.filename}).", parent=self)
            redo = box.addButton("Download again", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("Ignore", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is not redo:
                return None
            task = self.manager.add_url(**{**values, "duplicate": "redownload"})
        except Exception as exc:
            QMessageBox.critical(self, "Could not add the download", str(exc))
            return None
        self.refresh()
        return task

    # -- refresh -------------------------------------------------------------------
    def refresh(self) -> None:
        self.model.set_tasks(self.manager.list_tasks())
        s = self.manager.stats()
        self.stat_label.setText(
            f"Total {s['total']}  |  Downloading {s['downloading']}  |  Queued {s['queued']}  |  "
            f"Completed {s['completed']}  |  Paused {s['paused']}  |  Failed {s['failed']}  |  "
            f"Downloaded {human_size(s['downloaded_bytes'])}  |  Speed {human_speed(s['speed']) or '0 B/s'}")
        alive = self.manager.engine.is_alive()
        self.engine_label.setText(f"Engine: aria2 {self.manager.engine.version()}" if alive else "Engine: stopped")
        self._update_actions()

    def shutdown(self) -> None:
        if self.poller:
            self.poller.stop()
            self.poller = None

    def closeEvent(self, event) -> None:
        self.shutdown()
        self.manager.shutdown()
        super().closeEvent(event)
