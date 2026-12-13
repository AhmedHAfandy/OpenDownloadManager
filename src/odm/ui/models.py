"""Qt table model + filter proxy + progress-bar delegate."""
from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtWidgets import QApplication, QStyle, QStyledItemDelegate, QStyleOptionProgressBar

from odm.core.format import human_eta, human_size, human_speed
from odm.core.models import Status, Task

COLUMNS = ["name", "type", "size", "done", "progress", "speed", "eta", "conn", "status", "added", "folder"]
HEADERS = {"name": "File name", "type": "Type", "size": "Size", "done": "Downloaded", "progress": "Progress",
           "speed": "Speed", "eta": "Time left", "conn": "Conn.", "status": "Status", "added": "Added",
           "folder": "Save to"}
STATUS_TEXT = {Status.QUEUED: "Queued", Status.DOWNLOADING: "Downloading", Status.PAUSED: "Paused",
               Status.COMPLETED: "Completed", Status.FAILED: "Failed", Status.CANCELED: "Canceled"}
SORT_ROLE = Qt.ItemDataRole.UserRole
TASK_ROLE = Qt.ItemDataRole.UserRole + 1


class DownloadsModel(QAbstractTableModel):
    def __init__(self):
        super().__init__()
        self._tasks: list[Task] = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._tasks)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return HEADERS[COLUMNS[section]]
        return None

    def task_at(self, row: int) -> Task:
        return self._tasks[row]

    def set_tasks(self, tasks: list[Task]) -> None:
        tasks = sorted(tasks, key=lambda t: t.id, reverse=True)
        if [t.id for t in tasks] == [t.id for t in self._tasks]:
            self._tasks = tasks
            if tasks:
                self.dataChanged.emit(self.index(0, 0), self.index(len(tasks) - 1, len(COLUMNS) - 1))
        else:
            self.beginResetModel()
            self._tasks = tasks
            self.endResetModel()

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        t = self._tasks[index.row()]
        col = COLUMNS[index.column()]
        if role == TASK_ROLE:
            return t
        if role == Qt.ItemDataRole.ToolTipRole and t.status is Status.FAILED:
            return t.error_message
        if role == SORT_ROLE:
            return {"name": t.filename.lower(), "type": t.category, "size": t.total_bytes,
                    "done": t.completed_bytes, "progress": t.progress, "speed": t.speed,
                    "eta": t.eta_seconds if t.eta_seconds is not None else -1, "conn": t.connections,
                    "status": t.status.value, "added": t.added_at, "folder": t.directory}[col]
        if role == Qt.ItemDataRole.DisplayRole:
            if col == "name":
                return t.filename
            if col == "type":
                return t.category
            if col == "size":
                return human_size(t.total_bytes) if t.total_bytes else "—"
            if col == "done":
                return human_size(t.completed_bytes)
            if col == "progress":
                return f"{t.progress:.0f}%"
            if col == "speed":
                return human_speed(t.speed)
            if col == "eta":
                return human_eta(t.eta_seconds)
            if col == "conn":
                return str(t.connections) if t.connections else ""
            if col == "status":
                return STATUS_TEXT[t.status] if t.status is not Status.FAILED else f"Failed: {t.error_message}"
            if col == "added":
                return t.added_at.replace("T", " ")[:16]
            if col == "folder":
                return t.directory
        return None


SECTIONS = {
    "All Downloads": None,
    "Downloading": {Status.DOWNLOADING},
    "Completed": {Status.COMPLETED},
    "Paused": {Status.PAUSED},
    "Failed": {Status.FAILED},
    "Queued": {Status.QUEUED},
    "Trash": {Status.CANCELED},
}


class DownloadsProxy(QSortFilterProxyModel):
    def __init__(self):
        super().__init__()
        self.setSortRole(SORT_ROLE)
        self.section = "All Downloads"
        self.text = ""

    def _refilter(self) -> None:
        # Qt >= 6.9 replaced invalidateFilter() (deprecated in 6.10) by beginFilterChange()/endFilterChange().
        if hasattr(self, "beginFilterChange"):
            self.beginFilterChange()
            self.endFilterChange()
        else:  # older Qt/PySide builds
            self.invalidateFilter()

    def set_section(self, name: str) -> None:
        self.section = name
        self._refilter()

    def set_text(self, text: str) -> None:
        self.text = text.strip().lower()
        self._refilter()

    def filterAcceptsRow(self, row, parent):
        t: Task = self.sourceModel().task_at(row)
        wanted = SECTIONS.get(self.section)
        if wanted is None:
            if t.status is Status.CANCELED:  # canceled items live only in Trash
                return False
        elif t.status not in wanted:
            return False
        return not self.text or self.text in t.filename.lower() or self.text in t.url.lower()


class ProgressDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        if COLUMNS[index.column()] != "progress":
            return super().paint(painter, option, index)
        opt = QStyleOptionProgressBar()
        opt.rect = option.rect.adjusted(3, 3, -3, -3)
        opt.minimum, opt.maximum = 0, 100
        opt.progress = int(index.data(SORT_ROLE) or 0)
        opt.text = f"{opt.progress}%"
        opt.textVisible = True
        QApplication.style().drawControl(QStyle.ControlElement.CE_ProgressBar, opt, painter)
