"""
Main window for the sushi-bee GUI.

A tabbed PyQt6 interface with six tabs:
  1. 单集计算 (Single Calc)
  2. 批量计算 (Batch Calc)
  3. 应用偏移 (Apply Shift)
  4. 批量应用 (Batch Apply)
  5. 转码 (Transcode)
  6. 映射表 (Mapping)

All long-running operations run in QThread background workers.
"""

from __future__ import annotations

import json
import os
from typing import Optional

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from sushibee.gui.widgets import (
    DirPicker,
    FilePicker,
    LogPanel,
    LabeledSpinBox,
)
from sushibee.gui.workers import (
    ApplyBatchWorker,
    ApplyWorker,
    CalcBatchWorker,
    CalcWorker,
    TranscodeWorker,
    WorkerResult,
)


# ── Helper ──────────────────────────────────────────────────────────────────

MEDIA_FILTER = (
    "媒体文件 (*.mp3 *.m4a *.wav *.flac *.aac *.mp4 *.mkv *.avi *.mov);;"
    "音频 (*.mp3 *.m4a *.wav *.flac *.aac);;"
    "视频 (*.mp4 *.mkv *.avi *.mov);;"
    "所有文件 (*.*)"
)

SUBTITLE_FILTER = (
    "字幕文件 (*.ass *.srt *.vtt);;"
    "ASS (*.ass);;"
    "SRT (*.srt);;"
    "所有文件 (*.*)"
)

SHIFT_FILTER = "偏移文件 (*.txt);;所有文件 (*.*)"


class MainWindow(QMainWindow):
    """Main application window with tabbed interface."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("sushi-bee :: 音频同步偏移工具")
        self.setMinimumSize(900, 650)
        self.resize(1000, 720)

        self._worker = None  # track active background worker

        self._build_ui()

    # ── UI construction ─────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        from PyQt6.QtWidgets import QTabWidget

        central = QWidget()
        self.setCentralWidget(central)

        layout = QVBoxLayout(central)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_calc_tab(), "单集计算")
        self._tabs.addTab(self._build_calc_batch_tab(), "批量计算")
        self._tabs.addTab(self._build_apply_tab(), "应用偏移")
        self._tabs.addTab(self._build_apply_batch_tab(), "批量应用")
        self._tabs.addTab(self._build_transcode_tab(), "转码")
        self._tabs.addTab(self._build_mapping_tab(), "映射表")

        layout.addWidget(self._tabs)

        # Status bar
        self.statusBar().showMessage("就绪 — 选择一个标签页开始操作")

    # ── Tab 1: 单集计算 ─────────────────────────────────────────────────────

    def _build_calc_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        title = QLabel("⚡ 单集偏移计算")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)

        # File inputs
        input_group = QGroupBox("输入文件")
        ig_layout = QVBoxLayout(input_group)
        ig_layout.setSpacing(6)

        self._calc_src = FilePicker("A文件 (源):", file_filter=MEDIA_FILTER, allow_dir=True)
        self._calc_dst = FilePicker("B文件 (目标):", file_filter=MEDIA_FILTER, allow_dir=True)
        self._calc_output = FilePicker("输出偏移文件:", allow_dir=True)
        ig_layout.addWidget(self._calc_src)
        ig_layout.addWidget(self._calc_dst)
        ig_layout.addWidget(self._calc_output)

        # Browse button for output
        self._calc_output_browse = QPushButton("选择输出位置")
        self._calc_output_browse.clicked.connect(self._on_calc_output_browse)
        ig_layout.addWidget(self._calc_output_browse)

        layout.addWidget(input_group)

        # Parameters
        param_group = QGroupBox("参数设置")
        pg_layout = QHBoxLayout(param_group)
        pg_layout.setSpacing(12)

        pg_layout.addWidget(QLabel("采样率:"))
        self._calc_sr = QComboBox()
        self._calc_sr.addItems(["8000", "12000", "16000", "44100"])
        self._calc_sr.setCurrentText("12000")
        self._calc_sr.setFixedWidth(80)
        pg_layout.addWidget(self._calc_sr)

        self._calc_pi = LabeledSpinBox("探测间隔(s):", 1, 10, 1)
        pg_layout.addWidget(self._calc_pi)

        self._calc_timeout = LabeledSpinBox("超时(s):", 60, 3600, 900, "s")
        pg_layout.addWidget(self._calc_timeout)

        pg_layout.addStretch()
        layout.addWidget(param_group)

        # Run button
        btn_layout = QHBoxLayout()
        self._calc_run_btn = QPushButton("▶ 运行计算")
        self._calc_run_btn.setObjectName("primaryButton")
        self._calc_run_btn.clicked.connect(self._on_calc_run)
        btn_layout.addStretch()
        btn_layout.addWidget(self._calc_run_btn)
        layout.addLayout(btn_layout)

        # Log
        self._calc_log = LogPanel("计算日志")
        layout.addWidget(self._calc_log, stretch=1)

        return tab

    def _on_calc_output_browse(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "选择输出偏移文件", os.path.expanduser("~"),
            "偏移文件 (*.txt);;所有文件 (*.*)"
        )
        if path:
            self._calc_output.path = path

    def _on_calc_run(self) -> None:
        src = self._calc_src.path
        dst = self._calc_dst.path
        output = self._calc_output.path

        if not src or not os.path.exists(src):
            QMessageBox.warning(self, "警告", "请选择有效的A文件")
            return
        if not dst or not os.path.exists(dst):
            QMessageBox.warning(self, "警告", "请选择有效的B文件")
            return
        if not output:
            QMessageBox.warning(self, "警告", "请选择输出文件路径")
            return

        sample_rate = int(self._calc_sr.currentText())
        probe_interval = float(self._calc_pi.value)  # simplified
        timeout = self._calc_timeout.value

        self._calc_log.clear()
        self._calc_run_btn.setEnabled(False)
        self.statusBar().showMessage("计算中...")

        self._worker = CalcWorker(
            src_path=src,
            dst_path=dst,
            output_path=output,
            sample_rate=sample_rate,
            probe_interval=probe_interval,
            timeout=timeout,
        )
        self._worker.progress.connect(self._calc_log.append)
        self._worker.finished_signal.connect(self._on_calc_finished)
        self._worker.start()

    def _on_calc_finished(self, result: WorkerResult) -> None:
        self._calc_run_btn.setEnabled(True)
        if result.success:
            self._calc_log.append(f"\n✓ {result.message}")
            self.statusBar().showMessage("计算完成")
        else:
            self._calc_log.append(f"\n✗ 失败: {result.message}")
            self.statusBar().showMessage("计算失败")
            QMessageBox.critical(self, "错误", f"计算失败:\n{result.message}")
        self._worker = None


    # ── Tab 2: 批量计算 ─────────────────────────────────────────────────────

    def _build_calc_batch_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        title = QLabel("⚡⚡ 批量偏移计算")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)

        # Directories
        dir_group = QGroupBox("目录设置")
        dg_layout = QVBoxLayout(dir_group)
        dg_layout.setSpacing(6)

        self._batch_calc_src = DirPicker("A目录 (源):")
        self._batch_calc_dst = DirPicker("B目录 (目标):")
        self._batch_calc_out = DirPicker("输出目录:")
        self._batch_calc_map = FilePicker("映射表 (可选):", file_filter="JSON (*.json)", allow_dir=True)
        dg_layout.addWidget(self._batch_calc_src)
        dg_layout.addWidget(self._batch_calc_dst)
        dg_layout.addWidget(self._batch_calc_out)
        dg_layout.addWidget(self._batch_calc_map)

        layout.addWidget(dir_group)

        # Parameters
        param_group = QGroupBox("参数设置")
        pg_layout = QHBoxLayout(param_group)
        pg_layout.setSpacing(12)

        self._batch_calc_workers = LabeledSpinBox("并发数:", 1, 8, 4)
        pg_layout.addWidget(self._batch_calc_workers)

        self._batch_calc_retries = LabeledSpinBox("重试:", 0, 10, 2)
        pg_layout.addWidget(self._batch_calc_retries)

        self._batch_calc_sr = QComboBox()
        self._batch_calc_sr.addItems(["8000", "12000", "16000", "44100"])
        self._batch_calc_sr.setCurrentText("12000")
        pg_layout.addWidget(QLabel("采样率:"))
        pg_layout.addWidget(self._batch_calc_sr)

        self._batch_calc_timeout = LabeledSpinBox("超时(s):", 60, 3600, 900, "s")
        pg_layout.addWidget(self._batch_calc_timeout)

        pg_layout.addStretch()
        layout.addWidget(param_group)

        # Progress + run
        ctrl_layout = QHBoxLayout()
        self._batch_calc_progress = QProgressBar()
        self._batch_calc_progress.setFormat("%v / %m  (%p%)")
        ctrl_layout.addWidget(self._batch_calc_progress, stretch=1)

        self._batch_calc_run_btn = QPushButton("▶ 运行批量计算")
        self._batch_calc_run_btn.setObjectName("primaryButton")
        self._batch_calc_run_btn.clicked.connect(self._on_batch_calc_run)
        ctrl_layout.addWidget(self._batch_calc_run_btn)
        layout.addLayout(ctrl_layout)

        # Log
        self._batch_calc_log = LogPanel("批量计算日志")
        layout.addWidget(self._batch_calc_log, stretch=1)

        return tab

    def _on_batch_calc_run(self) -> None:
        src_dir = self._batch_calc_src.path
        dst_dir = self._batch_calc_dst.path
        output_dir = self._batch_calc_out.path
        mapping = self._batch_calc_map.path or None

        if not src_dir or not os.path.isdir(src_dir):
            QMessageBox.warning(self, "警告", "请选择有效的A目录")
            return
        if not dst_dir or not os.path.isdir(dst_dir):
            QMessageBox.warning(self, "警告", "请选择有效的B目录")
            return
        if not output_dir:
            QMessageBox.warning(self, "警告", "请选择输出目录")
            return

        self._batch_calc_log.clear()
        self._batch_calc_progress.setValue(0)
        self._batch_calc_run_btn.setEnabled(False)
        self.statusBar().showMessage("批量计算中...")

        self._worker = CalcBatchWorker(
            src_dir=src_dir,
            dst_dir=dst_dir,
            output_dir=output_dir,
            mapping_path=mapping,
            workers=self._batch_calc_workers.value,
            retries=self._batch_calc_retries.value,
            sample_rate=int(self._batch_calc_sr.currentText()),
            timeout=self._batch_calc_timeout.value,
        )
        self._worker.progress.connect(self._on_batch_calc_progress)
        self._worker.log.connect(self._batch_calc_log.append)
        self._worker.finished_signal.connect(self._on_batch_calc_finished)
        self._worker.start()

    def _on_batch_calc_progress(self, snapshot: dict) -> None:
        total = snapshot.get("total", 0)
        done = snapshot.get("completed", 0)
        self._batch_calc_progress.setMaximum(total if total > 0 else 1)
        self._batch_calc_progress.setValue(done)
        pct = snapshot.get("progress_percent", 0)
        self.statusBar().showMessage(
            f"批量计算: {done}/{total} ({pct:.0f}%) "
            f"✓{snapshot.get('success', 0)} ✗{snapshot.get('failed', 0)}"
        )

    def _on_batch_calc_finished(self, result: WorkerResult) -> None:
        self._batch_calc_run_btn.setEnabled(True)
        self._batch_calc_log.append(f"\n{'✓' if result.success else '✗'} {result.message}")
        self.statusBar().showMessage("批量计算完成" if result.success else "批量计算完成(有失败)")
        self._worker = None


    # ── Tab 3: 应用偏移 ─────────────────────────────────────────────────────

    def _build_apply_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        title = QLabel("▶ 应用偏移")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)

        input_group = QGroupBox("输入文件")
        ig_layout = QVBoxLayout(input_group)
        ig_layout.setSpacing(6)

        self._apply_input = FilePicker("输入文件:", file_filter=SUBTITLE_FILTER + ";;" + MEDIA_FILTER, allow_dir=True)
        self._apply_shift = FilePicker("偏移文件:", file_filter=SHIFT_FILTER, allow_dir=True)
        self._apply_output = FilePicker("输出文件:", allow_dir=True)
        ig_layout.addWidget(self._apply_input)
        ig_layout.addWidget(self._apply_shift)
        ig_layout.addWidget(self._apply_output)

        self._apply_output_browse = QPushButton("选择输出位置")
        self._apply_output_browse.clicked.connect(self._on_apply_output_browse)
        ig_layout.addWidget(self._apply_output_browse)

        layout.addWidget(input_group)

        # Run
        btn_layout = QHBoxLayout()
        self._apply_run_btn = QPushButton("▶ 应用偏移")
        self._apply_run_btn.setObjectName("primaryButton")
        self._apply_run_btn.clicked.connect(self._on_apply_run)
        btn_layout.addStretch()
        btn_layout.addWidget(self._apply_run_btn)
        layout.addLayout(btn_layout)

        self._apply_log = LogPanel("应用日志")
        layout.addWidget(self._apply_log, stretch=1)

        return tab

    def _on_apply_output_browse(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "选择输出文件", os.path.expanduser("~"),
            "所有文件 (*.*)"
        )
        if path:
            self._apply_output.path = path

    def _on_apply_run(self) -> None:
        input_path = self._apply_input.path
        shift_path = self._apply_shift.path
        output_path = self._apply_output.path

        if not input_path or not os.path.exists(input_path):
            QMessageBox.warning(self, "警告", "请选择有效的输入文件")
            return
        if not shift_path or not os.path.exists(shift_path):
            QMessageBox.warning(self, "警告", "请选择有效的偏移文件")
            return
        if not output_path:
            QMessageBox.warning(self, "警告", "请选择输出文件路径")
            return

        self._apply_log.clear()
        self._apply_run_btn.setEnabled(False)
        self.statusBar().showMessage("应用偏移中...")

        self._worker = ApplyWorker(
            input_path=input_path,
            shift_path=shift_path,
            output_path=output_path,
        )
        self._worker.progress.connect(self._apply_log.append)
        self._worker.finished_signal.connect(self._on_apply_finished)
        self._worker.start()

    def _on_apply_finished(self, result: WorkerResult) -> None:
        self._apply_run_btn.setEnabled(True)
        if result.success:
            self._apply_log.append(f"\n✓ {result.message}")
            self.statusBar().showMessage("应用完成")
        else:
            self._apply_log.append(f"\n✗ 失败: {result.message}")
            self.statusBar().showMessage("应用失败")
            QMessageBox.critical(self, "错误", f"应用失败:\n{result.message}")
        self._worker = None


    # ── Tab 4: 批量应用 ────────────────────────────────────────────────────

    def _build_apply_batch_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        title = QLabel("▶▶ 批量应用偏移")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)

        dir_group = QGroupBox("目录设置")
        dg_layout = QVBoxLayout(dir_group)
        dg_layout.setSpacing(6)

        self._batch_apply_input = DirPicker("输入目录:")
        self._batch_apply_shift = DirPicker("偏移文件目录:")
        self._batch_apply_output = DirPicker("输出目录:")
        self._batch_apply_map = FilePicker("映射表 (可选):", file_filter="JSON (*.json)", allow_dir=True)
        dg_layout.addWidget(self._batch_apply_input)
        dg_layout.addWidget(self._batch_apply_shift)
        dg_layout.addWidget(self._batch_apply_output)
        dg_layout.addWidget(self._batch_apply_map)

        layout.addWidget(dir_group)

        # Parameters
        param_group = QGroupBox("参数设置")
        pg_layout = QHBoxLayout(param_group)
        pg_layout.setSpacing(12)

        self._batch_apply_workers = LabeledSpinBox("并发数:", 1, 8, 4)
        pg_layout.addWidget(self._batch_apply_workers)

        self._batch_apply_retries = LabeledSpinBox("重试:", 0, 10, 2)
        pg_layout.addWidget(self._batch_apply_retries)

        pg_layout.addWidget(QLabel("文件类型:"))
        self._batch_apply_type = QComboBox()
        self._batch_apply_type.addItems(["ass", "srt", "vtt", "audio", "video"])
        self._batch_apply_type.setCurrentText("ass")
        pg_layout.addWidget(self._batch_apply_type)

        pg_layout.addStretch()
        layout.addWidget(param_group)

        # Progress + run
        ctrl_layout = QHBoxLayout()
        self._batch_apply_progress = QProgressBar()
        self._batch_apply_progress.setFormat("%v / %m  (%p%)")
        ctrl_layout.addWidget(self._batch_apply_progress, stretch=1)

        self._batch_apply_run_btn = QPushButton("▶ 运行批量应用")
        self._batch_apply_run_btn.setObjectName("primaryButton")
        self._batch_apply_run_btn.clicked.connect(self._on_batch_apply_run)
        ctrl_layout.addWidget(self._batch_apply_run_btn)
        layout.addLayout(ctrl_layout)

        self._batch_apply_log = LogPanel("批量应用日志")
        layout.addWidget(self._batch_apply_log, stretch=1)

        return tab

    def _on_batch_apply_run(self) -> None:
        input_dir = self._batch_apply_input.path
        shift_dir = self._batch_apply_shift.path
        output_dir = self._batch_apply_output.path
        mapping = self._batch_apply_map.path or None

        if not input_dir or not os.path.isdir(input_dir):
            QMessageBox.warning(self, "警告", "请选择有效的输入目录")
            return
        if not shift_dir or not os.path.isdir(shift_dir):
            QMessageBox.warning(self, "警告", "请选择有效的偏移文件目录")
            return
        if not output_dir:
            QMessageBox.warning(self, "警告", "请选择输出目录")
            return

        self._batch_apply_log.clear()
        self._batch_apply_progress.setValue(0)
        self._batch_apply_run_btn.setEnabled(False)
        self.statusBar().showMessage("批量应用中...")

        self._worker = ApplyBatchWorker(
            input_dir=input_dir,
            shift_dir=shift_dir,
            output_dir=output_dir,
            file_type=self._batch_apply_type.currentText(),
            workers=self._batch_apply_workers.value,
            retries=self._batch_apply_retries.value,
            mapping_path=mapping,
        )
        self._worker.progress.connect(self._on_batch_apply_progress)
        self._worker.log.connect(self._batch_apply_log.append)
        self._worker.finished_signal.connect(self._on_batch_apply_finished)
        self._worker.start()

    def _on_batch_apply_progress(self, snapshot: dict) -> None:
        total = snapshot.get("total", 0)
        done = snapshot.get("completed", 0)
        self._batch_apply_progress.setMaximum(total if total > 0 else 1)
        self._batch_apply_progress.setValue(done)
        pct = snapshot.get("progress_percent", 0)
        self.statusBar().showMessage(
            f"批量应用: {done}/{total} ({pct:.0f}%) "
            f"✓{snapshot.get('success', 0)} ✗{snapshot.get('failed', 0)}"
        )

    def _on_batch_apply_finished(self, result: WorkerResult) -> None:
        self._batch_apply_run_btn.setEnabled(True)
        self._batch_apply_log.append(f"\n{'✓' if result.success else '✗'} {result.message}")
        self.statusBar().showMessage("批量应用完成" if result.success else "批量应用完成(有失败)")
        self._worker = None


    # ── Tab 5: 转码 ─────────────────────────────────────────────────────────

    def _build_transcode_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        title = QLabel("🎵 音频转码")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)

        input_group = QGroupBox("输入/输出")
        ig_layout = QVBoxLayout(input_group)
        ig_layout.setSpacing(6)

        self._transcode_input = FilePicker("输入文件:", file_filter=MEDIA_FILTER, allow_dir=True)
        self._transcode_output = FilePicker("输出WAV文件:", allow_dir=True)
        ig_layout.addWidget(self._transcode_input)
        ig_layout.addWidget(self._transcode_output)

        self._transcode_output_browse = QPushButton("选择输出位置")
        self._transcode_output_browse.clicked.connect(self._on_transcode_output_browse)
        ig_layout.addWidget(self._transcode_output_browse)

        layout.addWidget(input_group)

        # Parameters
        param_group = QGroupBox("参数设置")
        pg_layout = QHBoxLayout(param_group)
        pg_layout.setSpacing(12)

        pg_layout.addWidget(QLabel("采样率:"))
        self._transcode_sr = QComboBox()
        self._transcode_sr.addItems(["8000", "12000", "16000", "44100"])
        self._transcode_sr.setCurrentText("12000")
        pg_layout.addWidget(self._transcode_sr)

        pg_layout.addWidget(QLabel("声道:"))
        self._transcode_ch = QComboBox()
        self._transcode_ch.addItems(["mono", "stereo"])
        self._transcode_ch.setCurrentText("mono")
        pg_layout.addWidget(self._transcode_ch)

        pg_layout.addStretch()
        layout.addWidget(param_group)

        # Run
        btn_layout = QHBoxLayout()
        self._transcode_run_btn = QPushButton("▶ 开始转码")
        self._transcode_run_btn.setObjectName("primaryButton")
        self._transcode_run_btn.clicked.connect(self._on_transcode_run)
        btn_layout.addStretch()
        btn_layout.addWidget(self._transcode_run_btn)
        layout.addLayout(btn_layout)

        self._transcode_log = LogPanel("转码日志")
        layout.addWidget(self._transcode_log, stretch=1)

        return tab

    def _on_transcode_output_browse(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "选择输出WAV文件", os.path.expanduser("~"),
            "WAV音频 (*.wav);;所有文件 (*.*)"
        )
        if path:
            self._transcode_output.path = path

    def _on_transcode_run(self) -> None:
        input_path = self._transcode_input.path
        output_path = self._transcode_output.path

        if not input_path or not os.path.exists(input_path):
            QMessageBox.warning(self, "警告", "请选择有效的输入文件")
            return
        if not output_path:
            QMessageBox.warning(self, "警告", "请选择输出文件路径")
            return

        self._transcode_log.clear()
        self._transcode_run_btn.setEnabled(False)
        self.statusBar().showMessage("转码中...")

        self._worker = TranscodeWorker(
            input_path=input_path,
            output_path=output_path,
            sample_rate=int(self._transcode_sr.currentText()),
            channels=self._transcode_ch.currentText(),
        )
        self._worker.progress.connect(self._transcode_log.append)
        self._worker.finished_signal.connect(self._on_transcode_finished)
        self._worker.start()

    def _on_transcode_finished(self, result: WorkerResult) -> None:
        self._transcode_run_btn.setEnabled(True)
        if result.success:
            self._transcode_log.append(f"\n✓ {result.message}")
            self.statusBar().showMessage("转码完成")
        else:
            self._transcode_log.append(f"\n✗ 失败: {result.message}")
            self.statusBar().showMessage("转码失败")
            QMessageBox.critical(self, "错误", f"转码失败:\n{result.message}")
        self._worker = None


    # ── Tab 6: 映射表 ──────────────────────────────────────────────────────

    def _build_mapping_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        title = QLabel("📋 映射表工具")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)

        # File picker
        input_group = QGroupBox("映射文件")
        ig_layout = QVBoxLayout(input_group)
        self._mapping_file = FilePicker("JSON文件:", file_filter="JSON (*.json)", allow_dir=True)
        ig_layout.addWidget(self._mapping_file)

        btn_layout = QHBoxLayout()
        self._mapping_validate_btn = QPushButton("✓ 验证映射")
        self._mapping_validate_btn.setObjectName("primaryButton")
        self._mapping_validate_btn.clicked.connect(self._on_mapping_validate)
        btn_layout.addWidget(self._mapping_validate_btn)

        self._mapping_reverse_btn = QPushButton("⇄ 反转映射")
        self._mapping_reverse_btn.clicked.connect(self._on_mapping_reverse)
        btn_layout.addWidget(self._mapping_reverse_btn)

        ig_layout.addLayout(btn_layout)
        layout.addWidget(input_group)

        # Result display
        result_group = QGroupBox("结果")
        rg_layout = QVBoxLayout(result_group)
        self._mapping_result = QTextEdit()
        self._mapping_result.setReadOnly(True)
        self._mapping_result.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)
        rg_layout.addWidget(self._mapping_result)
        layout.addWidget(result_group, stretch=1)

        return tab

    def _on_mapping_validate(self) -> None:
        path = self._mapping_file.path
        if not path or not os.path.exists(path):
            QMessageBox.warning(self, "警告", "请选择有效的映射文件")
            return

        try:
            from sushibee.utils.file_naming import load_mapping, validate_mapping

            mapping = load_mapping(path)
            warnings = validate_mapping(mapping)

            lines = []
            if not warnings:
                entries = len(mapping)
                split = sum(1 for v in mapping.values() if isinstance(v, list) and len(v) > 1)
                lines.append("✓ 映射表验证通过\n")
                lines.append(f"条目数: {entries}")
                lines.append(f"分集数: {split}")
            else:
                lines.append(f"✗ 发现 {len(warnings)} 个警告:\n")
                for w in warnings:
                    lines.append(f"  ⚠ {w}")

            self._mapping_result.setPlainText("\n".join(lines))
            self.statusBar().showMessage("验证完成" if not warnings else f"验证完成: {len(warnings)} 个警告")

        except Exception as exc:
            self._mapping_result.setPlainText(f"✗ 错误: {exc}")
            self.statusBar().showMessage("验证失败")

    def _on_mapping_reverse(self) -> None:
        path = self._mapping_file.path
        if not path or not os.path.exists(path):
            QMessageBox.warning(self, "警告", "请选择有效的映射文件")
            return

        try:
            from sushibee.utils.file_naming import load_mapping, reverse_mapping

            mapping = load_mapping(path)
            reversed_map = reverse_mapping(mapping)

            # Ask for output path
            out_path, _ = QFileDialog.getSaveFileName(
                self, "保存反转映射", os.path.expanduser("~"),
                "JSON (*.json)"
            )

            if out_path:
                with open(out_path, "w", encoding="utf-8") as f:
                    json.dump(reversed_map, f, indent=2, ensure_ascii=False)
                self._mapping_result.setPlainText(
                    f"✓ 反转映射已保存: {out_path}\n\n"
                    + json.dumps(reversed_map, indent=2, ensure_ascii=False)
                )
                self.statusBar().showMessage(f"反转映射已保存: {out_path}")
            else:
                self._mapping_result.setPlainText(
                    json.dumps(reversed_map, indent=2, ensure_ascii=False)
                )
                self.statusBar().showMessage("反转映射(未保存)")

        except Exception as exc:
            self._mapping_result.setPlainText(f"✗ 错误: {exc}")
            self.statusBar().showMessage("反转失败")
