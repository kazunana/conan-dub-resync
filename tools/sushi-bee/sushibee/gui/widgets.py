"""
Custom widgets for the sushi-bee GUI.

Provides reusable components:
  - FilePicker: label + line edit + browse button (open / save / multi-file)
  - DirPicker: same for directories
  - LogPanel: read-only QTextEdit with monospace font for plain-text log output
  - LabeledSpinBox / LabeledDoubleSpinBox: labeled numeric inputs
"""

from __future__ import annotations

import os
from typing import Optional

from PyQt6.QtGui import QTextCursor
from PyQt6.QtWidgets import (
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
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
        save_mode: bool = False,
        multi_file: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self._is_dir = is_dir
        self._file_filter = file_filter
        self._save_mode = save_mode
        self._multi_file = multi_file
        self._dir_btn: Optional[QPushButton] = None
        self._multi_btn: Optional[QPushButton] = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self._label = QLabel(label_text)
        self._label.setMinimumWidth(96)
        layout.addWidget(self._label)

        self._line_edit = QLineEdit()
        if is_dir:
            placeholder = "点击右侧按钮选择目录..."
        elif save_mode:
            placeholder = "点击右侧按钮选择输出保存路径..."
        elif multi_file:
            placeholder = "选择单个文件，或点“多选”合并分集音频..."
        else:
            placeholder = "点击右侧按钮选择文件..."
        self._line_edit.setPlaceholderText(placeholder)
        # Keep tooltip synced with full CJK/long path for easy inspection
        self._line_edit.textChanged.connect(self._line_edit.setToolTip)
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
            btn_text = "保存位置" if save_mode else "浏览"
            self._browse_btn = QPushButton(btn_text)
            self._browse_btn.setFixedWidth(72 if save_mode else 60)
            self._browse_btn.clicked.connect(self._on_browse)
            layout.addWidget(self._browse_btn)

        if multi_file and not is_dir and not save_mode:
            self._multi_btn = QPushButton("多选分集")
            self._multi_btn.setFixedWidth(76)
            self._multi_btn.setToolTip("选择多个分集文件（按顺序以 ; 分隔）")
            self._multi_btn.clicked.connect(self._on_browse_multi_files)
            layout.addWidget(self._multi_btn)

    def _initial_dir(self) -> str:
        """Start dialogs in the current path's directory when available."""
        raw = self.path
        if raw:
            first = raw.split(";")[0].strip() if (not os.path.exists(raw) and ";" in raw) else raw
            if os.path.isdir(first):
                return first
            parent = os.path.dirname(first)
            if parent and os.path.isdir(parent):
                return parent
        return os.path.expanduser("~")

    def _on_browse(self) -> None:
        if self._is_dir:
            self._on_browse_dir()
        elif self._save_mode:
            self._on_browse_save_file()
        else:
            self._on_browse_file()

    def _on_browse_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择文件", self._initial_dir(), self._file_filter
        )
        if path:
            self._line_edit.setText(path)

    def _on_browse_save_file(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "选择输出路径", self._initial_dir(), self._file_filter
        )
        if path:
            self._line_edit.setText(path)

    def _on_browse_multi_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "选择多个分集文件", self._initial_dir(), self._file_filter
        )
        if paths:
            self._line_edit.setText("; ".join(paths))

    def _on_browse_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self, "选择目录", self._initial_dir()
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
        if self._dir_btn is not None:
            self._dir_btn.setEnabled(enabled)
        if self._multi_btn is not None:
            self._multi_btn.setEnabled(enabled)


class FilePicker(_PathPicker):
    """File path picker widget (open, save, or multi-file mode)."""

    def __init__(
        self,
        label_text: str = "文件:",
        file_filter: str = "",
        allow_dir: bool = False,
        save_mode: bool = False,
        multi_file: bool = False,
        parent=None,
    ):
        super().__init__(
            label_text,
            is_dir=False,
            file_filter=file_filter,
            allow_dir=allow_dir,
            save_mode=save_mode,
            multi_file=multi_file,
            parent=parent,
        )


class DirPicker(_PathPicker):
    """Directory path picker widget."""

    def __init__(self, label_text: str = "目录:", parent=None):
        super().__init__(label_text, is_dir=True, parent=parent)


# ── LogPanel ───────────────────────────────────────────────────────────────

class LogPanel(QWidget):
    """Read-only plain-text log output panel with monospace font."""

    def __init__(self, title: str = "日志输出", parent=None):
        super().__init__(parent)
        self._has_lines = False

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
        """Append a line of plain text to the log (safe against '<...>' HTML)."""
        cursor = self._text_edit.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        if self._has_lines:
            cursor.insertText("\n" + str(text))
        else:
            cursor.insertText(str(text))
            self._has_lines = True
        self._text_edit.setTextCursor(cursor)
        sb = self._text_edit.verticalScrollBar()
        sb.setValue(sb.maximum())

    def clear(self) -> None:
        """Clear the log."""
        self._text_edit.clear()
        self._has_lines = False

    def to_plain_text(self) -> str:
        """Return the current log content as plain text."""
        return self._text_edit.toPlainText()


# ── LabeledSpinBox / LabeledDoubleSpinBox ───────────────────────────────────

class LabeledSpinBox(QWidget):
    """Label + integer spin box in a horizontal layout."""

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
        layout.setSpacing(6)

        self._label = QLabel(label_text)
        layout.addWidget(self._label)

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

    def set_enabled(self, enabled: bool) -> None:
        self._spin.setEnabled(enabled)


class LabeledDoubleSpinBox(QWidget):
    """Label + floating-point spin box in a horizontal layout."""

    def __init__(
        self,
        label_text: str = "",
        minimum: float = 0.0,
        maximum: float = 999.0,
        default: float = 0.0,
        step: float = 0.1,
        decimals: int = 2,
        suffix: str = "",
        special_value_text: str = "",
        parent=None,
    ):
        super().__init__(parent)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self._label = QLabel(label_text)
        layout.addWidget(self._label)

        self._spin = QDoubleSpinBox()
        self._spin.setDecimals(decimals)
        self._spin.setSingleStep(step)
        self._spin.setRange(minimum, maximum)
        self._spin.setValue(default)
        if suffix:
            self._spin.setSuffix(suffix)
        if special_value_text:
            self._spin.setSpecialValueText(special_value_text)
        layout.addWidget(self._spin)
        layout.addStretch()

    @property
    def value(self) -> float:
        return self._spin.value()

    @value.setter
    def value(self, v: float) -> None:
        self._spin.setValue(v)

    def set_enabled(self, enabled: bool) -> None:
        self._spin.setEnabled(enabled)
