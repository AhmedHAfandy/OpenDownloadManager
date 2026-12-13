"""Add-download dialog with live validation (reason shown for an invalid link)."""
from __future__ import annotations

from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton, QSpinBox, QVBoxLayout)

from odm.security.urlcheck import validate_url


class AddDownloadDialog(QDialog):
    def __init__(self, default_dir: str, parent=None, url: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Add download")
        self.setMinimumWidth(520)
        self.url = QLineEdit(url)
        self.url.setPlaceholderText("https://example.com/file.zip")
        self.reason = QLabel("")
        self.reason.setStyleSheet("color: #c0392b;")
        self.folder = QLineEdit(default_dir)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.folder)
        row.addWidget(browse)
        self.name = QLineEdit()
        self.name.setPlaceholderText("Automatic (from the server)")
        self.connections = QSpinBox()
        self.connections.setRange(1, 16)
        self.connections.setValue(8)
        self.limit = QSpinBox()
        self.limit.setRange(0, 1_000_000)
        self.limit.setSuffix(" KB/s")
        self.limit.setSpecialValueText("Unlimited")
        self.start_now = QCheckBox("Start immediately (otherwise add as paused)")
        self.start_now.setChecked(True)
        form = QFormLayout()
        form.addRow("Link:", self.url)
        form.addRow("", self.reason)
        form.addRow("Save to:", row)
        form.addRow("File name:", self.name)
        form.addRow("Connections:", self.connections)
        form.addRow("Speed limit:", self.limit)
        form.addRow("", self.start_now)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.buttons)
        self.url.textChanged.connect(self._validate)
        self._validate()

    def _validate(self) -> None:
        text = self.url.text().strip()
        check = validate_url(text) if text else None
        self.reason.setText("" if (check is None or check.ok) else check.message)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(bool(check and check.ok))

    def _browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose a folder", self.folder.text())
        if path:
            self.folder.setText(path)

    def values(self) -> dict:
        return {"url": self.url.text().strip(), "directory": self.folder.text().strip() or None,
                "filename": self.name.text().strip(), "connections": self.connections.value(),
                "speed_limit": self.limit.value() * 1024, "start_now": self.start_now.isChecked()}
