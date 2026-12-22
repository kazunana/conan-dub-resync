"""
Custom widgets for the sushi-bee GUI.

Provides reusable components:
  - FilePicker: label + line edit + browse button
  - DirPicker: same for directories
  - LogPanel: read-only QTextEdit with monospace font for log output
"""

from __future__ import annotations

import os
from typing import Optional

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)


# ── FilePicker / DirPicker ─────────────────────────────────────────────────

class _PathPicker(QWidget):
    """Composite widget: label + path input + browse button(s)."""

    def __init__(
        self,
        label_text: str = "File:",
        is_dir: bool = False,
        file_filter: str = "",
        allow_dir: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self._is_dir = is_dir
        self._file_filter = file_filter

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self._label = QLabel(label_text)
        self._label.setMinimumWidth(80)
        layout.addWidget(self._label)

        self._line_edit = QLineEdit()
        self._line_edit.setPlaceholderText("点击右侧按钮选择..." if is_dir else "点击右侧按钮选择文件...")
        layout.addWidget(self._line_edit, stretch=1)

        if allow_dir:
            self._browse_btn = QPushButton("选文件")
            self._browse_btn.setFixedWidth(64)
            self._browse_btn.clicked.connect(self._on_browse_file)
            layout.addWidget(self._browse_btn)

            self._dir_btn = QPushButton("选文件夹")
            self._dir_btn.setFixedWidth(72)
            self._dir_btn.clicked.connect(self._on_browse_dir)
            layout.addWidget(self._dir_btn)
        else:
            self._browse_btn = QPushButton("浏览")
            self._browse_btn.setFixedWidth(60)
            self._browse_btn.clicked.connect(self._on_browse)
            layout.addWidget(self._browse_btn)

    def _on_browse(self) -> None:
        if self._is_dir:
            self._on_browse_dir()
        else:
            self._on_browse_file()

    def _on_browse_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择文件", os.path.expanduser("~"), self._file_filter
        )
        if path:
            self._line_edit.setText(path)

    def _on_browse_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self, "选择目录", os.path.expanduser("~")
        )
        if path:
            self._line_edit.setText(path)

    @property
    def path(self) -> str:
        return self._line_edit.text().strip()

    @path.setter
    def path(self, value: str) -> None:
        self._line_edit.setText(value)

    def set_label(self, text: str) -> None:
        self._label.setText(text)

    def set_enabled(self, enabled: bool) -> None:
        self._line_edit.setEnabled(enabled)
        self._browse_btn.setEnabled(enabled)


class FilePicker(_PathPicker):
    """File path picker widget."""

    def __init__(self, label_text: str = "文件:", file_filter: str = "", allow_dir: bool = False, parent=None):
        super().__init__(label_text, is_dir=False, file_filter=file_filter, allow_dir=allow_dir, parent=parent)


class DirPicker(_PathPicker):
    """Directory path picker widget."""

    def __init__(self, label_text: str = "目录:", parent=None):
        super().__init__(label_text, is_dir=True, parent=parent)


# ── LogPanel ───────────────────────────────────────────────────────────────

class LogPanel(QWidget):
    """Read-only log output panel with monospace font."""

    def __init__(self, title: str = "日志输出", parent=None):
        super().__init__(parent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self._title_label = QLabel(title)
        self._title_label.setObjectName("hintLabel")
        layout.addWidget(self._title_label)

        self._text_edit = QTextEdit()
        self._text_edit.setReadOnly(True)
        self._text_edit.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)
        layout.addWidget(self._text_edit)

    def append(self, text: str) -> None:
        """Append a line to the log."""
        self._text_edit.append(text)
        # Auto-scroll to bottom
        sb = self._text_edit.verticalScrollBar()
        sb.setValue(sb.maximum())

    def clear(self) -> None:
        """Clear the log."""
        self._text_edit.clear()

    def to_plain_text(self) -> str:
        """Return the current log content as plain text."""
        return self._text_edit.toPlainText()


# ── LabeledSpinBox ──────────────────────────────────────────────────────────

class LabeledSpinBox(QWidget):
    """Label + spin box in a horizontal layout."""

    def __init__(
        self,
        label_text: str = "",
        minimum: int = 1,
        maximum: int = 999,
        default: int = 1,
        suffix: str = "",
        parent=None,
    ):
        super().__init__(parent)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self._label = QLabel(label_text)
        layout.addWidget(self._label)

        from PyQt6.QtWidgets import QSpinBox

        self._spin = QSpinBox()
        self._spin.setMinimum(minimum)
        self._spin.setMaximum(maximum)
        self._spin.setValue(default)
        if suffix:
            self._spin.setSuffix(suffix)
        layout.addWidget(self._spin)
        layout.addStretch()

    @property
    def value(self) -> int:
        return self._spin.value()

    @value.setter
    def value(self, v: int) -> None:
        self._spin.setValue(v)

