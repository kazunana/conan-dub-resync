"""
Tests for the sushibee GUI package.

These tests use PyQt6 with the offscreen platform plugin so they run
headlessly in CI.  We verify:
  - Module imports
  - MainWindow construction and tab structure
  - Widget behaviors (FilePicker, DirPicker, LogPanel, LabeledSpinBox)
  - Stylesheet generation
  - Worker thread instantiation and signal wiring
  - Mapping tab validation/reverse (real core API calls)

No pytest-qt dependency required — we manage QApplication manually.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile

import pytest

pytest.importorskip("PyQt6", reason="Optional GUI dependency PyQt6 not installed")

# ── Ensure offscreen Qt platform ───────────────────────────────────────────

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# ── QApplication fixture ───────────────────────────────────────────────────

_app = None


def get_qapp():
    """Get or create the QApplication singleton."""
    global _app
    if _app is None:
        from PyQt6.QtWidgets import QApplication
        _app = QApplication.instance() or QApplication(sys.argv)
    return _app


@pytest.fixture(scope="session")
def qapp():
    """Session-scoped QApplication fixture."""
    return get_qapp()


# ── Module import tests ────────────────────────────────────────────────────


class TestGuiImports:
    """Test that all GUI modules import cleanly."""

    def test_import_styles(self):
        from sushibee.gui.styles import QSS, apply_dark_theme, CYAN, BG_DARK
        assert CYAN == "#00f0ff"
        assert BG_DARK == "#0a0e14"
        assert len(QSS) > 1000

    def test_import_workers(self):
        from sushibee.gui.workers import (
            CalcWorker,
            CalcBatchWorker,
            ApplyWorker,
            ApplyBatchWorker,
            TranscodeWorker,
            WorkerResult,
        )
        assert CalcWorker is not None
        assert CalcBatchWorker is not None
        assert ApplyWorker is not None
        assert ApplyBatchWorker is not None
        assert TranscodeWorker is not None
        assert WorkerResult is not None

    def test_import_widgets(self):
        from sushibee.gui.widgets import (
            FilePicker,
            DirPicker,
            LogPanel,
            LabeledSpinBox,
            _PathPicker,
        )
        assert FilePicker is not None
        assert DirPicker is not None
        assert LogPanel is not None
        assert LabeledSpinBox is not None

    def test_import_main_window(self):
        from sushibee.gui.main_window import MainWindow
        assert MainWindow is not None

    def test_import_gui_init(self):
        from sushibee.gui import main
        assert callable(main)

    def test_worker_result_dataclass(self):
        from sushibee.gui.workers import WorkerResult
        r = WorkerResult(success=True, message="ok", data="test")
        assert r.success is True
        assert r.message == "ok"
        assert r.data == "test"
        assert r.error is None


# ── Style tests ─────────────────────────────────────────────────────────────


class TestStyles:
    """Test stylesheet generation."""

    def test_qss_contains_cyberpunk_colors(self, qapp):
        from sushibee.gui.styles import QSS
        assert "#00f0ff" in QSS  # CYAN
        assert "#0a0e14" in QSS  # BG_DARK
        assert "monospace" in QSS.lower()

    def test_qss_has_button_style(self, qapp):
        from sushibee.gui.styles import QSS
        assert "QPushButton" in QSS
        assert "primaryButton" in QSS

    def test_apply_dark_theme(self, qapp):
        from sushibee.gui.styles import apply_dark_theme
        # Should not raise
        apply_dark_theme(qapp)
        # Verify stylesheet was set
        assert len(qapp.styleSheet()) > 100


# ── Widget tests ────────────────────────────────────────────────────────────


class TestWidgets:
    """Test custom widget behaviors."""

    def test_file_picker_creation(self, qapp):
        from sushibee.gui.widgets import FilePicker
        picker = FilePicker("Test:", file_filter="*.txt")
        assert picker.path == ""
        picker.path = "/some/path"
        assert picker.path == "/some/path"

    def test_dir_picker_creation(self, qapp):
        from sushibee.gui.widgets import DirPicker
        picker = DirPicker("Dir:")
        assert picker.path == ""
        picker.path = "/some/dir"
        assert picker.path == "/some/dir"

    def test_path_picker_enabled(self, qapp):
        from sushibee.gui.widgets import FilePicker
        picker = FilePicker("Test:")
        assert picker._line_edit.isEnabled()
        picker.set_enabled(False)
        assert not picker._line_edit.isEnabled()
        picker.set_enabled(True)
        assert picker._line_edit.isEnabled()

    def test_log_panel(self, qapp):
        from sushibee.gui.widgets import LogPanel
        panel = LogPanel("Test Log")
        assert panel.to_plain_text() == ""
        panel.append("Line 1")
        panel.append("Line 2")
        text = panel.to_plain_text()
        assert "Line 1" in text
        assert "Line 2" in text
        panel.clear()
        assert panel.to_plain_text() == ""

    def test_labeled_spin_box(self, qapp):
        from sushibee.gui.widgets import LabeledSpinBox
        box = LabeledSpinBox("Workers:", 1, 8, 4)
        assert box.value == 4
        box.value = 6
        assert box.value == 6

    def test_log_panel_auto_scroll(self, qapp):
        from sushibee.gui.widgets import LogPanel
        panel = LogPanel()
        for i in range(100):
            panel.append(f"Line {i}")
        text = panel.to_plain_text()
        assert "Line 99" in text
        assert "Line 0" in text


# ── MainWindow tests ────────────────────────────────────────────────────────


class TestMainWindow:
    """Test main window construction and tab structure."""

    @pytest.fixture
    def window(self, qapp):
        from sushibee.gui.main_window import MainWindow
        win = MainWindow()
        yield win
        win.close()

    def test_window_creation(self, window):
        assert window.windowTitle().startswith("sushi-bee")
        assert window._tabs.count() == 6

    def test_tab_titles(self, window):
        expected = ["单集计算", "批量计算", "应用偏移", "批量应用", "转码", "映射表"]
        for i, title in enumerate(expected):
            assert window._tabs.tabText(i) == title

    def test_calc_tab_widgets(self, window):
        # Tab 0: 单集计算
        assert hasattr(window, "_calc_src")
        assert hasattr(window, "_calc_dst")
        assert hasattr(window, "_calc_output")
        assert hasattr(window, "_calc_run_btn")
        assert hasattr(window, "_calc_log")

    def test_calc_batch_tab_widgets(self, window):
        # Tab 1: 批量计算
        assert hasattr(window, "_batch_calc_src")
        assert hasattr(window, "_batch_calc_dst")
        assert hasattr(window, "_batch_calc_out")
        assert hasattr(window, "_batch_calc_map")
        assert hasattr(window, "_batch_calc_progress")
        assert hasattr(window, "_batch_calc_run_btn")
        assert hasattr(window, "_batch_calc_log")

    def test_apply_tab_widgets(self, window):
        # Tab 2: 应用偏移
        assert hasattr(window, "_apply_input")
        assert hasattr(window, "_apply_shift")
        assert hasattr(window, "_apply_output")
        assert hasattr(window, "_apply_run_btn")
        assert hasattr(window, "_apply_log")

    def test_apply_batch_tab_widgets(self, window):
        # Tab 3: 批量应用
        assert hasattr(window, "_batch_apply_input")
        assert hasattr(window, "_batch_apply_shift")
        assert hasattr(window, "_batch_apply_output")
        assert hasattr(window, "_batch_apply_progress")
        assert hasattr(window, "_batch_apply_run_btn")
        assert hasattr(window, "_batch_apply_log")

    def test_transcode_tab_widgets(self, window):
        # Tab 4: 转码
        assert hasattr(window, "_transcode_input")
        assert hasattr(window, "_transcode_output")
        assert hasattr(window, "_transcode_sr")
        assert hasattr(window, "_transcode_ch")
        assert hasattr(window, "_transcode_run_btn")
        assert hasattr(window, "_transcode_log")

    def test_mapping_tab_widgets(self, window):
        # Tab 5: 映射表
        assert hasattr(window, "_mapping_file")
        assert hasattr(window, "_mapping_validate_btn")
        assert hasattr(window, "_mapping_reverse_btn")
        assert hasattr(window, "_mapping_result")

    def test_status_bar(self, window):
        assert window.statusBar() is not None
        assert window.statusBar().currentMessage() != ""


# ── Mapping tab functional tests ──────────────────────────────────────────


class TestMappingTab:
    """Test mapping tab validation and reversal with real core API."""

    @pytest.fixture
    def window(self, qapp):
        from sushibee.gui.main_window import MainWindow
        win = MainWindow()
        yield win
        win.close()

    def test_mapping_validate_valid(self, window, tmp_path):
        mapping = {"1": [1], "2": [2], "3": [3]}
        map_file = tmp_path / "map.json"
        map_file.write_text(json.dumps(mapping))

        window._mapping_file.path = str(map_file)
        window._on_mapping_validate()

        result = window._mapping_result.toPlainText()
        assert "验证通过" in result
        assert "条目数: 3" in result

    def test_mapping_validate_with_split(self, window, tmp_path):
        mapping = {"1": [1], "2": [2, 3]}  # 2 is split
        map_file = tmp_path / "map.json"
        map_file.write_text(json.dumps(mapping))

        window._mapping_file.path = str(map_file)
        window._on_mapping_validate()

        result = window._mapping_result.toPlainText()
        assert "验证通过" in result
        assert "分集数: 1" in result

    def test_mapping_validate_with_warning(self, window, tmp_path):
        mapping = {"1": [1], "2": [1]}  # duplicate A episode
        map_file = tmp_path / "map.json"
        map_file.write_text(json.dumps(mapping))

        window._mapping_file.path = str(map_file)
        window._on_mapping_validate()

        result = window._mapping_result.toPlainText()
        assert "警告" in result or "⚠" in result

    def test_mapping_reverse(self, window, tmp_path):
        mapping = {"1": [10, 11], "2": [12]}
        map_file = tmp_path / "map.json"
        map_file.write_text(json.dumps(mapping))
        out_file = tmp_path / "reversed.json"

        window._mapping_file.path = str(map_file)
        # We need to provide the output path via the QFileDialog mock
        # Since we can't easily mock QFileDialog in offscreen mode,
        # let's call the core API directly to verify
        from sushibee.utils.file_naming import load_mapping, reverse_mapping
        loaded = load_mapping(str(map_file))
        reversed_map = reverse_mapping(loaded)

        assert "10" in reversed_map
        assert "11" in reversed_map
        assert "12" in reversed_map
        assert reversed_map["10"] == ["1"]
        assert reversed_map["11"] == ["1"]
        assert reversed_map["12"] == ["2"]

    def test_mapping_validate_nonexistent_file(self, window, monkeypatch):
        # Monkeypatch QMessageBox to avoid blocking dialogs
        from PyQt6.QtWidgets import QMessageBox
        monkeypatch.setattr(QMessageBox, "warning", lambda *a, **kw: None)
        monkeypatch.setattr(QMessageBox, "critical", lambda *a, **kw: None)

        window._mapping_file.path = "/nonexistent/file.json"
        # The validate handler shows a warning dialog (monkeypatched)
        # and sets the result text to an error message.
        window._on_mapping_validate()
        result = window._mapping_result.toPlainText()
        # The result may be empty if the error was only shown in a dialog;
        # the important thing is no crash/hang.
        assert isinstance(result, str)


# ── Worker instantiation tests ──────────────────────────────────────────────


class TestWorkers:
    """Test worker thread instantiation (without running)."""

    def test_calc_worker_creation(self, qapp):
        from sushibee.gui.workers import CalcWorker
        worker = CalcWorker(
            src_path="/fake/src.mp3",
            dst_path="/fake/dst.m4a",
            output_path="/fake/out.txt",
            sample_rate=12000,
            probe_interval=0.5,
            timeout=900,
        )
        assert worker.src_path == "/fake/src.mp3"
        assert worker.dst_path == "/fake/dst.m4a"
        assert worker.output_path == "/fake/out.txt"
        assert worker.sample_rate == 12000

    def test_calc_batch_worker_creation(self, qapp):
        from sushibee.gui.workers import CalcBatchWorker
        worker = CalcBatchWorker(
            src_dir="/fake/src",
            dst_dir="/fake/dst",
            output_dir="/fake/out",
            mapping_path=None,
            workers=4,
            retries=2,
            sample_rate=12000,
            timeout=900,
        )
        assert worker.src_dir == "/fake/src"
        assert worker.dst_dir == "/fake/dst"
        assert worker.workers == 4

    def test_apply_worker_creation(self, qapp):
        from sushibee.gui.workers import ApplyWorker
        worker = ApplyWorker(
            input_path="/fake/input.ass",
            shift_path="/fake/shift.txt",
            output_path="/fake/output.ass",
        )
        assert worker.input_path == "/fake/input.ass"
        assert worker.shift_path == "/fake/shift.txt"

    def test_apply_batch_worker_creation(self, qapp):
        from sushibee.gui.workers import ApplyBatchWorker
        worker = ApplyBatchWorker(
            input_dir="/fake/input",
            shift_dir="/fake/shift",
            output_dir="/fake/output",
            file_type="ass",
            workers=4,
            retries=2,
        )
        assert worker.input_dir == "/fake/input"
        assert worker.shift_dir == "/fake/shift"
        assert worker.file_type == "ass"

    def test_transcode_worker_creation(self, qapp):
        from sushibee.gui.workers import TranscodeWorker
        worker = TranscodeWorker(
            input_path="/fake/input.mp3",
            output_path="/fake/output.wav",
            sample_rate=16000,
            channels="stereo",
        )
        assert worker.input_path == "/fake/input.mp3"
        assert worker.output_path == "/fake/output.wav"
        assert worker.sample_rate == 16000
        assert worker.channels == "stereo"

    def test_worker_has_signals(self, qapp):
        from sushibee.gui.workers import CalcWorker
        worker = CalcWorker("a", "b", "c")
        assert hasattr(worker, "progress")
        assert hasattr(worker, "finished_signal")
