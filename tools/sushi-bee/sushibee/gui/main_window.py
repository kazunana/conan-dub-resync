"""
Main window for the sushi-bee GUI.

A tabbed PyQt6 interface with six tabs:
  1. 单集计算 (Single Calc)
  2. 批量计算 (Batch Calc)
  3. 应用偏移 (Apply Shift)
  4. 批量应用 (Batch Apply)
  5. 转码 (Transcode)
  6. 映射表 (Mapping)

All long-running operations run in QThread background workers with strict
lifecycle management (mutual exclusion across tabs, cooperative cancellation,
clean QThread teardown via ``QThread.finished``, and safe ``closeEvent`` wait).
"""

from __future__ import annotations

import os
from typing import Callable, List, Optional

from PyQt6.QtCore import QThread
from PyQt6.QtGui import QCloseEvent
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
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from sushibee.gui.widgets import (
    DirPicker,
    FilePicker,
    LabeledDoubleSpinBox,
    LabeledSpinBox,
    LogPanel,
)
from sushibee.gui.workers import (
    VALID_APPLY_FILE_TYPES,
    VALID_AUDIO_BITRATES,
    VALID_CHANNELS,
    VALID_SAMPLE_RATES,
    ApplyBatchWorker,
    ApplyWorker,
    CalcBatchWorker,
    CalcWorker,
    TranscodeWorker,
    WorkerResult,
    run_mapping_reverse,
    run_mapping_validate,
    validate_apply_batch_inputs,
    validate_apply_inputs,
    validate_calc_batch_inputs,
    validate_calc_inputs,
    validate_mapping_input,
    validate_transcode_inputs,
)


# ── Constants / File Dialog Filters ────────────────────────────────────────

SAMPLE_RATE_ITEMS = [str(sr) for sr in VALID_SAMPLE_RATES]

MEDIA_FILTER = (
    "媒体文件 (*.mp3 *.m4a *.wav *.flac *.aac *.ogg *.wma *.mp4 *.mkv *.avi *.mov *.flv *.webm *.ts);;"
    "音频 (*.mp3 *.m4a *.wav *.flac *.aac *.ogg *.wma);;"
    "视频 (*.mp4 *.mkv *.avi *.mov *.flv *.webm *.ts);;"
    "所有文件 (*.*)"
)

SUBTITLE_FILTER = (
    "字幕文件 (*.ass *.ssa *.srt *.vtt);;"
    "ASS/SSA (*.ass *.ssa);;"
    "SRT/VTT (*.srt *.vtt);;"
    "所有文件 (*.*)"
)

APPLY_INPUT_FILTER = (
    "字幕与媒体 (*.ass *.ssa *.srt *.vtt *.mp3 *.m4a *.wav *.flac *.aac *.ogg *.wma *.mp4 *.mkv *.avi *.mov);;"
    "字幕 (*.ass *.ssa *.srt *.vtt);;"
    "音频 (*.mp3 *.m4a *.wav *.flac *.aac *.ogg *.wma);;"
    "视频 (*.mp4 *.mkv *.avi *.mov *.flv *.webm *.ts);;"
    "所有文件 (*.*)"
)

SHIFT_FILTER = "偏移文件 (*.txt);;所有文件 (*.*)"
JSON_FILTER = "JSON (*.json);;所有文件 (*.*)"
WAV_FILTER = "WAV音频 (*.wav);;所有文件 (*.*)"


class MainWindow(QMainWindow):
    """Main application window with tabbed interface."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("sushi-bee :: 音频同步偏移工具")
        self.setMinimumSize(940, 680)
        self.resize(1040, 740)

        self._worker: Optional[QThread] = None
        self._active_cancel_btn: Optional[QPushButton] = None
        self._run_buttons: List[QPushButton] = []
        self._cancel_buttons: List[QPushButton] = []
        self._closing: bool = False

        self._build_ui()

    # ── Worker lifecycle helpers ────────────────────────────────────────────

    def _is_worker_running(self) -> bool:
        return self._worker is not None and self._worker.isRunning()

    def _ensure_idle(self) -> bool:
        """Return True if no worker is running; otherwise warn the user."""
        if self._is_worker_running():
            QMessageBox.warning(
                self, "提示", "当前已有后台任务正在运行，请等待完成或先点击取消。"
            )
            return False
        return True

    def _set_run_buttons_enabled(self, enabled: bool) -> None:
        for btn in self._run_buttons:
            btn.setEnabled(enabled)

    def _start_worker(
        self,
        worker: QThread,
        cancel_btn: QPushButton,
        finished_handler: Callable[[WorkerResult], None],
        before_start: Optional[Callable[[], None]] = None,
    ) -> bool:
        """Start *worker* with mutual exclusion and safe QThread teardown."""
        if not self._ensure_idle():
            worker.deleteLater()
            return False

        if before_start is not None:
            before_start()

        self._worker = worker
        self._active_cancel_btn = cancel_btn
        self._set_run_buttons_enabled(False)
        for btn in self._cancel_buttons:
            btn.setEnabled(btn is cancel_btn)

        worker.finished_signal.connect(finished_handler)  # type: ignore[attr-defined]
        # Clean up thread object ONLY after Qt confirms OS thread has exited
        worker.finished.connect(lambda w=worker: self._on_thread_exited(w))
        worker.start()
        return True

    def _on_cancel_worker(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            if hasattr(self._worker, "cancel"):
                self._worker.cancel()  # type: ignore[attr-defined]
            else:
                self._worker.requestInterruption()
            if self._active_cancel_btn is not None:
                self._active_cancel_btn.setEnabled(False)
            self.statusBar().showMessage("正在取消后台任务...")

    def _on_thread_exited(self, worker: QThread) -> None:
        """Release worker reference safely once QThread has completely stopped."""
        if self._worker is worker:
            self._worker = None
            self._active_cancel_btn = None
            self._set_run_buttons_enabled(True)
            for btn in self._cancel_buttons:
                btn.setEnabled(False)
        worker.deleteLater()

    def closeEvent(self, event: QCloseEvent) -> None:
        """Cancel and wait for any running worker before destroying QThread."""
        self._closing = True
        if self._worker is not None and self._worker.isRunning():
            if hasattr(self._worker, "cancel"):
                self._worker.cancel()  # type: ignore[attr-defined]
            else:
                self._worker.requestInterruption()
            self.statusBar().showMessage("正在等待后台任务退出...")
            stopped = self._worker.wait(5000)
            if not stopped:
                self._closing = False
                QMessageBox.warning(
                    self,
                    "后台任务仍在运行",
                    "后台外部进程尚未退出，请等待当前任务结束后再关闭窗口。",
                )
                event.ignore()
                return
            self._worker = None
            self._active_cancel_btn = None
        super().closeEvent(event)

    def _make_cancel_button(self) -> QPushButton:
        btn = QPushButton("■ 取消")
        btn.setObjectName("cancelButton")
        btn.setEnabled(False)
        btn.clicked.connect(self._on_cancel_worker)
        self._cancel_buttons.append(btn)
        return btn

    # ── UI construction ─────────────────────────────────────────────────────

    def _build_ui(self) -> None:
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

        self.statusBar().showMessage("就绪 — 选择一个标签页开始操作")

    # ── Tab 1: 单集计算 ─────────────────────────────────────────────────────

    def _build_calc_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        title = QLabel("⚡ 单集偏移计算")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)

        input_group = QGroupBox("输入与输出")
        ig_layout = QVBoxLayout(input_group)
        ig_layout.setSpacing(6)

        self._calc_src = FilePicker("A文件 (源):", file_filter=MEDIA_FILTER, multi_file=True)
        self._calc_dst = FilePicker("B文件 (目标):", file_filter=MEDIA_FILTER)
        self._calc_output = FilePicker("输出偏移文件:", file_filter=SHIFT_FILTER, save_mode=True)
        ig_layout.addWidget(self._calc_src)
        ig_layout.addWidget(self._calc_dst)
        ig_layout.addWidget(self._calc_output)
        layout.addWidget(input_group)

        param_group = QGroupBox("参数设置")
        pg_layout = QHBoxLayout(param_group)
        pg_layout.setSpacing(10)

        pg_layout.addWidget(QLabel("采样率:"))
        self._calc_sr = QComboBox()
        self._calc_sr.addItems(SAMPLE_RATE_ITEMS)
        self._calc_sr.setCurrentText("12000")
        self._calc_sr.setFixedWidth(86)
        pg_layout.addWidget(self._calc_sr)

        self._calc_pi = LabeledDoubleSpinBox(
            "探测间隔(s):", 0.1, 10.0, 0.5, step=0.1, decimals=2, suffix="s"
        )
        pg_layout.addWidget(self._calc_pi)

        self._calc_window = LabeledSpinBox("窗口(s):", 5, 120, 30, "s")
        pg_layout.addWidget(self._calc_window)

        self._calc_max_window = LabeledSpinBox("最大窗口(s):", 10, 300, 60, "s")
        pg_layout.addWidget(self._calc_max_window)

        self._calc_timeout = LabeledSpinBox("超时(s):", 60, 3600, 900, "s")
        pg_layout.addWidget(self._calc_timeout)

        pg_layout.addStretch()
        layout.addWidget(param_group)

        btn_layout = QHBoxLayout()
        self._calc_cancel_btn = self._make_cancel_button()
        self._calc_run_btn = QPushButton("▶ 运行计算")
        self._calc_run_btn.setObjectName("primaryButton")
        self._calc_run_btn.clicked.connect(self._on_calc_run)
        self._run_buttons.append(self._calc_run_btn)
        btn_layout.addStretch()
        btn_layout.addWidget(self._calc_cancel_btn)
        btn_layout.addWidget(self._calc_run_btn)
        layout.addLayout(btn_layout)

        self._calc_log = LogPanel("计算日志")
        layout.addWidget(self._calc_log, stretch=1)

        return tab

    def _on_calc_run(self) -> None:
        src = self._calc_src.path
        dst = self._calc_dst.path
        output = self._calc_output.path
        sample_rate = int(self._calc_sr.currentText())
        probe_interval = float(self._calc_pi.value)
        window = self._calc_window.value
        max_window = self._calc_max_window.value
        timeout = self._calc_timeout.value

        errors = validate_calc_inputs(
            src_path=src,
            dst_path=dst,
            output_path=output,
            sample_rate=sample_rate,
            probe_interval=probe_interval,
            timeout=timeout,
            window=window,
            max_window=max_window,
        )
        if errors:
            QMessageBox.warning(self, "参数校验失败", "\n".join(errors))
            return

        if not self._ensure_idle():
            return

        worker = CalcWorker(
            src_path=src,
            dst_path=dst,
            output_path=output,
            sample_rate=sample_rate,
            probe_interval=probe_interval,
            timeout=timeout,
            window=window,
            max_window=max_window,
            parent=self,
        )
        worker.progress.connect(self._calc_log.append)

        def _prepare() -> None:
            self._calc_log.clear()
            self.statusBar().showMessage("计算中...")

        self._start_worker(
            worker, self._calc_cancel_btn, self._on_calc_finished, before_start=_prepare
        )

    def _on_calc_finished(self, result: WorkerResult) -> None:
        if self._closing:
            return
        if result.cancelled:
            self._calc_log.append(f"\n■ {result.message}")
            self.statusBar().showMessage("计算已取消")
        elif result.success:
            self._calc_log.append(f"\n✓ {result.message}")
            self.statusBar().showMessage("计算完成")
        else:
            self._calc_log.append(f"\n✗ 失败: {result.message}")
            self.statusBar().showMessage("计算失败")
            QMessageBox.critical(self, "错误", f"计算失败:\n{result.message}")

    # ── Tab 2: 批量计算 ─────────────────────────────────────────────────────

    def _build_calc_batch_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        title = QLabel("⚡⚡ 批量偏移计算")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)

        dir_group = QGroupBox("目录设置")
        dg_layout = QVBoxLayout(dir_group)
        dg_layout.setSpacing(6)

        self._batch_calc_src = DirPicker("A目录 (源):")
        self._batch_calc_dst = DirPicker("B目录 (目标):")
        self._batch_calc_out = DirPicker("输出目录:")
        self._batch_calc_map = FilePicker("映射表 (可选):", file_filter=JSON_FILTER)
        dg_layout.addWidget(self._batch_calc_src)
        dg_layout.addWidget(self._batch_calc_dst)
        dg_layout.addWidget(self._batch_calc_out)
        dg_layout.addWidget(self._batch_calc_map)
        layout.addWidget(dir_group)

        param_group = QGroupBox("参数设置")
        pg_layout = QHBoxLayout(param_group)
        pg_layout.setSpacing(10)

        self._batch_calc_workers = LabeledSpinBox("并发数:", 1, 8, 4)
        pg_layout.addWidget(self._batch_calc_workers)

        self._batch_calc_retries = LabeledSpinBox("重试:", 0, 10, 2)
        pg_layout.addWidget(self._batch_calc_retries)

        pg_layout.addWidget(QLabel("采样率:"))
        self._batch_calc_sr = QComboBox()
        self._batch_calc_sr.addItems(SAMPLE_RATE_ITEMS)
        self._batch_calc_sr.setCurrentText("12000")
        pg_layout.addWidget(self._batch_calc_sr)

        self._batch_calc_pi = LabeledDoubleSpinBox(
            "探测间隔(s):", 0.1, 10.0, 0.5, step=0.1, decimals=2, suffix="s"
        )
        pg_layout.addWidget(self._batch_calc_pi)

        self._batch_calc_timeout = LabeledSpinBox("超时(s):", 60, 3600, 900, "s")
        pg_layout.addWidget(self._batch_calc_timeout)

        pg_layout.addStretch()
        layout.addWidget(param_group)

        ctrl_layout = QHBoxLayout()
        self._batch_calc_progress = QProgressBar()
        self._batch_calc_progress.setFormat("%v / %m  (%p%)")
        ctrl_layout.addWidget(self._batch_calc_progress, stretch=1)

        self._batch_calc_cancel_btn = self._make_cancel_button()
        ctrl_layout.addWidget(self._batch_calc_cancel_btn)

        self._batch_calc_run_btn = QPushButton("▶ 运行批量计算")
        self._batch_calc_run_btn.setObjectName("primaryButton")
        self._batch_calc_run_btn.clicked.connect(self._on_batch_calc_run)
        self._run_buttons.append(self._batch_calc_run_btn)
        ctrl_layout.addWidget(self._batch_calc_run_btn)
        layout.addLayout(ctrl_layout)

        self._batch_calc_log = LogPanel("批量计算日志")
        layout.addWidget(self._batch_calc_log, stretch=1)

        return tab

    def _on_batch_calc_run(self) -> None:
        src_dir = self._batch_calc_src.path
        dst_dir = self._batch_calc_dst.path
        output_dir = self._batch_calc_out.path
        mapping = self._batch_calc_map.path or None
        workers = self._batch_calc_workers.value
        retries = self._batch_calc_retries.value
        sample_rate = int(self._batch_calc_sr.currentText())
        probe_interval = float(self._batch_calc_pi.value)
        timeout = self._batch_calc_timeout.value

        errors = validate_calc_batch_inputs(
            src_dir=src_dir,
            dst_dir=dst_dir,
            output_dir=output_dir,
            mapping_path=mapping,
            workers=workers,
            retries=retries,
            sample_rate=sample_rate,
            probe_interval=probe_interval,
            timeout=timeout,
        )
        if errors:
            QMessageBox.warning(self, "参数校验失败", "\n".join(errors))
            return

        if not self._ensure_idle():
            return

        worker = CalcBatchWorker(
            src_dir=src_dir,
            dst_dir=dst_dir,
            output_dir=output_dir,
            mapping_path=mapping,
            workers=workers,
            retries=retries,
            sample_rate=sample_rate,
            probe_interval=probe_interval,
            timeout=timeout,
            parent=self,
        )
        worker.progress.connect(self._on_batch_calc_progress)
        worker.log.connect(self._batch_calc_log.append)

        def _prepare() -> None:
            self._batch_calc_log.clear()
            self._batch_calc_progress.setRange(0, 1)
            self._batch_calc_progress.setValue(0)
            self.statusBar().showMessage("批量计算中...")

        self._start_worker(
            worker,
            self._batch_calc_cancel_btn,
            self._on_batch_calc_finished,
            before_start=_prepare,
        )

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
        if self._closing:
            return
        if result.cancelled:
            self._batch_calc_log.append(f"\n■ {result.message}")
            self.statusBar().showMessage("批量计算已取消")
        elif result.success:
            self._batch_calc_log.append(f"\n✓ {result.message}")
            self.statusBar().showMessage("批量计算完成")
        else:
            self._batch_calc_log.append(f"\n✗ {result.message}")
            self.statusBar().showMessage("批量计算完成(有失败)")
            if result.error:
                QMessageBox.critical(self, "错误", f"批量计算失败:\n{result.message}")

    # ── Tab 3: 应用偏移 ─────────────────────────────────────────────────────

    def _build_apply_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        title = QLabel("▶ 应用偏移")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)

        input_group = QGroupBox("输入与输出")
        ig_layout = QVBoxLayout(input_group)
        ig_layout.setSpacing(6)

        self._apply_input = FilePicker("输入文件:", file_filter=APPLY_INPUT_FILTER, multi_file=True)
        self._apply_shift = FilePicker("偏移文件:", file_filter=SHIFT_FILTER)
        self._apply_output = FilePicker("输出文件:", file_filter="所有文件 (*.*)", save_mode=True)
        ig_layout.addWidget(self._apply_input)
        ig_layout.addWidget(self._apply_shift)
        ig_layout.addWidget(self._apply_output)
        layout.addWidget(input_group)

        param_group = QGroupBox("可选参数（分集 / 音频输出）")
        pg_layout = QHBoxLayout(param_group)
        pg_layout.setSpacing(10)

        self._apply_time_offset = LabeledDoubleSpinBox(
            "时间偏移(s):", -86400.0, 86400.0, 0.0, step=0.5, decimals=3, suffix="s"
        )
        pg_layout.addWidget(self._apply_time_offset)

        self._apply_target_duration = LabeledDoubleSpinBox(
            "目标时长(s):",
            0.0,
            86400.0,
            0.0,
            step=1.0,
            decimals=3,
            suffix="s",
            special_value_text="自动",
        )
        pg_layout.addWidget(self._apply_target_duration)

        pg_layout.addWidget(QLabel("音频码率:"))
        self._apply_bitrate = QComboBox()
        self._apply_bitrate.addItems(list(VALID_AUDIO_BITRATES))
        self._apply_bitrate.setCurrentText("192k")
        pg_layout.addWidget(self._apply_bitrate)

        pg_layout.addStretch()
        layout.addWidget(param_group)

        btn_layout = QHBoxLayout()
        self._apply_cancel_btn = self._make_cancel_button()
        self._apply_run_btn = QPushButton("▶ 应用偏移")
        self._apply_run_btn.setObjectName("primaryButton")
        self._apply_run_btn.clicked.connect(self._on_apply_run)
        self._run_buttons.append(self._apply_run_btn)
        btn_layout.addStretch()
        btn_layout.addWidget(self._apply_cancel_btn)
        btn_layout.addWidget(self._apply_run_btn)
        layout.addLayout(btn_layout)

        self._apply_log = LogPanel("应用日志")
        layout.addWidget(self._apply_log, stretch=1)

        return tab

    def _on_apply_run(self) -> None:
        input_path = self._apply_input.path
        shift_path = self._apply_shift.path
        output_path = self._apply_output.path
        time_offset = float(self._apply_time_offset.value)
        raw_target_dur = float(self._apply_target_duration.value)
        target_duration: Optional[float] = raw_target_dur if raw_target_dur > 0.0 else None
        audio_bitrate = self._apply_bitrate.currentText()

        errors = validate_apply_inputs(
            input_path=input_path,
            shift_path=shift_path,
            output_path=output_path,
            time_offset=time_offset,
            target_duration=target_duration,
            audio_bitrate=audio_bitrate,
        )
        if errors:
            QMessageBox.warning(self, "参数校验失败", "\n".join(errors))
            return

        if not self._ensure_idle():
            return

        worker = ApplyWorker(
            input_path=input_path,
            shift_path=shift_path,
            output_path=output_path,
            time_offset=time_offset,
            target_duration=target_duration,
            audio_bitrate=audio_bitrate,
            parent=self,
        )
        worker.progress.connect(self._apply_log.append)

        def _prepare() -> None:
            self._apply_log.clear()
            self.statusBar().showMessage("应用偏移中...")

        self._start_worker(
            worker, self._apply_cancel_btn, self._on_apply_finished, before_start=_prepare
        )

    def _on_apply_finished(self, result: WorkerResult) -> None:
        if self._closing:
            return
        if result.cancelled:
            self._apply_log.append(f"\n■ {result.message}")
            self.statusBar().showMessage("应用已取消")
        elif result.success:
            self._apply_log.append(f"\n✓ {result.message}")
            self.statusBar().showMessage("应用完成")
        else:
            self._apply_log.append(f"\n✗ 失败: {result.message}")
            self.statusBar().showMessage("应用失败")
            QMessageBox.critical(self, "错误", f"应用失败:\n{result.message}")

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
        self._batch_apply_map = FilePicker("映射表 (可选):", file_filter=JSON_FILTER)
        dg_layout.addWidget(self._batch_apply_input)
        dg_layout.addWidget(self._batch_apply_shift)
        dg_layout.addWidget(self._batch_apply_output)
        dg_layout.addWidget(self._batch_apply_map)
        layout.addWidget(dir_group)

        param_group = QGroupBox("参数设置")
        pg_layout = QHBoxLayout(param_group)
        pg_layout.setSpacing(12)

        self._batch_apply_workers = LabeledSpinBox("并发数:", 1, 8, 4)
        pg_layout.addWidget(self._batch_apply_workers)

        self._batch_apply_retries = LabeledSpinBox("重试:", 0, 10, 2)
        pg_layout.addWidget(self._batch_apply_retries)

        pg_layout.addWidget(QLabel("文件类型:"))
        self._batch_apply_type = QComboBox()
        self._batch_apply_type.addItems(list(VALID_APPLY_FILE_TYPES))
        self._batch_apply_type.setCurrentText("ass")
        pg_layout.addWidget(self._batch_apply_type)

        pg_layout.addStretch()
        layout.addWidget(param_group)

        ctrl_layout = QHBoxLayout()
        self._batch_apply_progress = QProgressBar()
        self._batch_apply_progress.setFormat("%v / %m  (%p%)")
        ctrl_layout.addWidget(self._batch_apply_progress, stretch=1)

        self._batch_apply_cancel_btn = self._make_cancel_button()
        ctrl_layout.addWidget(self._batch_apply_cancel_btn)

        self._batch_apply_run_btn = QPushButton("▶ 运行批量应用")
        self._batch_apply_run_btn.setObjectName("primaryButton")
        self._batch_apply_run_btn.clicked.connect(self._on_batch_apply_run)
        self._run_buttons.append(self._batch_apply_run_btn)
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
        file_type = self._batch_apply_type.currentText()
        workers = self._batch_apply_workers.value
        retries = self._batch_apply_retries.value

        errors = validate_apply_batch_inputs(
            input_dir=input_dir,
            shift_dir=shift_dir,
            output_dir=output_dir,
            file_type=file_type,
            workers=workers,
            retries=retries,
            mapping_path=mapping,
        )
        if errors:
            QMessageBox.warning(self, "参数校验失败", "\n".join(errors))
            return

        if not self._ensure_idle():
            return

        worker = ApplyBatchWorker(
            input_dir=input_dir,
            shift_dir=shift_dir,
            output_dir=output_dir,
            file_type=file_type,
            workers=workers,
            retries=retries,
            mapping_path=mapping,
            parent=self,
        )
        worker.progress.connect(self._on_batch_apply_progress)
        worker.log.connect(self._batch_apply_log.append)

        def _prepare() -> None:
            self._batch_apply_log.clear()
            self._batch_apply_progress.setRange(0, 1)
            self._batch_apply_progress.setValue(0)
            self.statusBar().showMessage("批量应用中...")

        self._start_worker(
            worker,
            self._batch_apply_cancel_btn,
            self._on_batch_apply_finished,
            before_start=_prepare,
        )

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
        if self._closing:
            return
        if result.cancelled:
            self._batch_apply_log.append(f"\n■ {result.message}")
            self.statusBar().showMessage("批量应用已取消")
        elif result.success:
            self._batch_apply_log.append(f"\n✓ {result.message}")
            self.statusBar().showMessage("批量应用完成")
        else:
            self._batch_apply_log.append(f"\n✗ {result.message}")
            self.statusBar().showMessage("批量应用完成(有失败)")
            if result.error:
                QMessageBox.critical(self, "错误", f"批量应用失败:\n{result.message}")

    # ── Tab 5: 转码 ─────────────────────────────────────────────────────────

    def _build_transcode_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        title = QLabel("🎵 音频转码")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)

        input_group = QGroupBox("输入与输出")
        ig_layout = QVBoxLayout(input_group)
        ig_layout.setSpacing(6)

        self._transcode_input = FilePicker("输入文件:", file_filter=MEDIA_FILTER)
        self._transcode_output = FilePicker("输出WAV文件:", file_filter=WAV_FILTER, save_mode=True)
        ig_layout.addWidget(self._transcode_input)
        ig_layout.addWidget(self._transcode_output)
        layout.addWidget(input_group)

        param_group = QGroupBox("参数设置")
        pg_layout = QHBoxLayout(param_group)
        pg_layout.setSpacing(12)

        pg_layout.addWidget(QLabel("采样率:"))
        self._transcode_sr = QComboBox()
        self._transcode_sr.addItems(SAMPLE_RATE_ITEMS)
        self._transcode_sr.setCurrentText("12000")
        pg_layout.addWidget(self._transcode_sr)

        pg_layout.addWidget(QLabel("声道:"))
        self._transcode_ch = QComboBox()
        self._transcode_ch.addItems(list(VALID_CHANNELS))
        self._transcode_ch.setCurrentText("mono")
        pg_layout.addWidget(self._transcode_ch)

        pg_layout.addStretch()
        layout.addWidget(param_group)

        btn_layout = QHBoxLayout()
        self._transcode_cancel_btn = self._make_cancel_button()
        self._transcode_run_btn = QPushButton("▶ 开始转码")
        self._transcode_run_btn.setObjectName("primaryButton")
        self._transcode_run_btn.clicked.connect(self._on_transcode_run)
        self._run_buttons.append(self._transcode_run_btn)
        btn_layout.addStretch()
        btn_layout.addWidget(self._transcode_cancel_btn)
        btn_layout.addWidget(self._transcode_run_btn)
        layout.addLayout(btn_layout)

        self._transcode_log = LogPanel("转码日志")
        layout.addWidget(self._transcode_log, stretch=1)

        return tab

    def _on_transcode_run(self) -> None:
        input_path = self._transcode_input.path
        output_path = self._transcode_output.path
        sample_rate = int(self._transcode_sr.currentText())
        channels = self._transcode_ch.currentText()

        errors = validate_transcode_inputs(
            input_path=input_path,
            output_path=output_path,
            sample_rate=sample_rate,
            channels=channels,
        )
        if errors:
            QMessageBox.warning(self, "参数校验失败", "\n".join(errors))
            return

        if not self._ensure_idle():
            return

        worker = TranscodeWorker(
            input_path=input_path,
            output_path=output_path,
            sample_rate=sample_rate,
            channels=channels,
            parent=self,
        )
        worker.progress.connect(self._transcode_log.append)

        def _prepare() -> None:
            self._transcode_log.clear()
            self.statusBar().showMessage("转码中...")

        self._start_worker(
            worker,
            self._transcode_cancel_btn,
            self._on_transcode_finished,
            before_start=_prepare,
        )

    def _on_transcode_finished(self, result: WorkerResult) -> None:
        if self._closing:
            return
        if result.cancelled:
            self._transcode_log.append(f"\n■ {result.message}")
            self.statusBar().showMessage("转码已取消")
        elif result.success:
            self._transcode_log.append(f"\n✓ {result.message}")
            self.statusBar().showMessage("转码完成")
        else:
            self._transcode_log.append(f"\n✗ 失败: {result.message}")
            self.statusBar().showMessage("转码失败")
            QMessageBox.critical(self, "错误", f"转码失败:\n{result.message}")

    # ── Tab 6: 映射表 ──────────────────────────────────────────────────────

    def _build_mapping_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        title = QLabel("📋 映射表工具")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)

        input_group = QGroupBox("映射文件")
        ig_layout = QVBoxLayout(input_group)
        self._mapping_file = FilePicker("JSON文件:", file_filter=JSON_FILTER)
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
        errors = validate_mapping_input(path)
        if errors:
            QMessageBox.warning(self, "警告", "\n".join(errors))
            return

        result = run_mapping_validate(path)
        text = result.data.get("text", "") if isinstance(result.data, dict) else result.message
        self._mapping_result.setPlainText(text)
        self.statusBar().showMessage(result.message if not result.error else "验证失败")

    def _on_mapping_reverse(self) -> None:
        path = self._mapping_file.path
        errors = validate_mapping_input(path)
        if errors:
            QMessageBox.warning(self, "警告", "\n".join(errors))
            return

        # Pre-validate & compute reversal before asking for a save location
        preview = run_mapping_reverse(path, output_path=None)
        if not preview.success:
            text = (
                preview.data.get("text", "")
                if isinstance(preview.data, dict)
                else preview.message
            )
            self._mapping_result.setPlainText(text)
            self.statusBar().showMessage("反转失败")
            return

        start_dir = os.path.dirname(os.path.abspath(path)) or os.path.expanduser("~")
        out_path, _ = QFileDialog.getSaveFileName(
            self, "保存反转映射", start_dir, JSON_FILTER
        )

        result = run_mapping_reverse(path, output_path=out_path) if out_path else preview
        text = result.data.get("text", "") if isinstance(result.data, dict) else result.message
        self._mapping_result.setPlainText(text)
        self.statusBar().showMessage(result.message if result.success else "反转失败")
