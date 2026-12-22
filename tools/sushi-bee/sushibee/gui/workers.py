"""
QThread worker threads for the sushi-bee GUI.

Each worker wraps a core operation so it runs in the background without
blocking the Qt event loop.  Workers emit signals for progress, log messages,
completion, and errors.
"""

from __future__ import annotations

import os
import traceback
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from PyQt6.QtCore import QThread, pyqtSignal


# ── Worker result dataclass ────────────────────────────────────────────────

@dataclass
class WorkerResult:
    """Result returned by a worker thread."""
    success: bool
    message: str
    data: Any = None
    error: Optional[str] = None


# ── Calc Worker (single episode) ───────────────────────────────────────────

class CalcWorker(QThread):
    """Run a single-episode shift calculation in a background thread."""

    progress = pyqtSignal(str)
    finished_signal = pyqtSignal(WorkerResult)

    def __init__(
        self,
        src_path: str,
        dst_path: str,
        output_path: str,
        sample_rate: int = 12000,
        probe_interval: float = 0.5,
        timeout: int = 900,
        parent=None,
    ):
        super().__init__(parent)
        self.src_path = src_path
        self.dst_path = dst_path
        self.output_path = output_path
        self.sample_rate = sample_rate
        self.probe_interval = probe_interval
        self.timeout = timeout

    def run(self) -> None:
        try:
            from sushibee.core.transcoder import Transcoder
            from sushibee.core.shift_calculator import ShiftCalculator, SushiConfig
            from sushibee.utils.ffmpeg import probe_duration
            from sushibee.utils.file_naming import (
                format_shift_file,
                extract_episode_number,
            )
            import tempfile

            self.progress.emit(f"▶ Transcoding source: {os.path.basename(self.src_path)}")

            with tempfile.TemporaryDirectory(prefix="sushibee_") as tmpdir:
                transcoder = Transcoder(
                    cache_dir=tmpdir,
                    sample_rate=self.sample_rate,
                    channels=1,
                )

                src_result = transcoder.transcode(self.src_path)
                src_wav = src_result.wav_path
                if not src_wav or not os.path.exists(src_wav):
                    raise RuntimeError(f"Failed to transcode source: {self.src_path}")

                self.progress.emit(f"▶ Transcoding dest: {os.path.basename(self.dst_path)}")

                dst_result = transcoder.transcode(self.dst_path)
                dst_wav = dst_result.wav_path
                if not dst_wav or not os.path.exists(dst_wav):
                    raise RuntimeError(f"Failed to transcode dest: {self.dst_path}")

                src_dur = probe_duration(src_wav)
                dst_dur = probe_duration(dst_wav)

                self.progress.emit(f"▶ Source: {src_dur:.1f}s  Dest: {dst_dur:.1f}s")
                self.progress.emit("▶ Running sushi shift calculation...")

                sushi_config = SushiConfig(
                    probe_interval=self.probe_interval,
                    timeout=self.timeout,
                )
                calculator = ShiftCalculator(config=sushi_config)

                ep_num = (
                    extract_episode_number(self.src_path)
                    or extract_episode_number(self.dst_path)
                    or "unknown"
                )

                result = calculator.calculate(
                    src_wav=src_wav,
                    dst_wav=dst_wav,
                    work_dir=tmpdir,
                    src_duration=src_dur,
                    dst_duration=dst_dur,
                    episode=str(ep_num),
                )

                segments = result.segments
                seg_tuples = [
                    (s.start, s.end, s.shift)
                    if hasattr(s, "start")
                    else tuple(s)
                    for s in segments
                ]

                os.makedirs(
                    os.path.dirname(self.output_path) or ".", exist_ok=True
                )
                content = format_shift_file(
                    segments=seg_tuples,
                    episode=ep_num,
                    src_duration=src_dur,
                    dst_duration=dst_dur,
                )
                with open(self.output_path, "w", encoding="utf-8") as f:
                    f.write(content)

                valid = getattr(result, "valid_count", 0)
                total = getattr(result, "total_count", 0)
                self.progress.emit(
                    f"✓ Done: {len(segments)} segments, "
                    f"valid {valid}/{total}"
                )

                self.finished_signal.emit(WorkerResult(
                    success=True,
                    message=f"Shift file saved: {self.output_path}",
                    data=result,
                ))

        except Exception as exc:
            tb = traceback.format_exc()
            self.progress.emit(f"✗ Error: {exc}")
            self.finished_signal.emit(WorkerResult(
                success=False,
                message=str(exc),
                error=tb,
            ))


# ── Calc-Batch Worker ──────────────────────────────────────────────────────

class CalcBatchWorker(QThread):
    """Run batch shift calculation in a background thread."""

    progress = pyqtSignal(dict)
    log = pyqtSignal(str)
    finished_signal = pyqtSignal(WorkerResult)

    def __init__(
        self,
        src_dir: str,
        dst_dir: str,
        output_dir: str,
        mapping_path: Optional[str] = None,
        workers: int = 4,
        retries: int = 2,
        sample_rate: int = 12000,
        timeout: int = 900,
        parent=None,
    ):
        super().__init__(parent)
        self.src_dir = src_dir
        self.dst_dir = dst_dir
        self.output_dir = output_dir
        self.mapping_path = mapping_path
        self.workers = workers
        self.retries = retries
        self.sample_rate = sample_rate
        self.timeout = timeout

    def run(self) -> None:
        try:
            from sushibee.core.batch_processor import (
                BatchConfig,
                BatchProcessor,
                prepare_calc_batch,
            )

            self.log.emit(f"▶ Preparing file pairs: {self.src_dir} → {self.dst_dir}")

            file_pairs = prepare_calc_batch(
                src_dir=self.src_dir,
                dst_dir=self.dst_dir,
                output_dir=self.output_dir,
                mapping_path=self.mapping_path,
            )

            if not file_pairs:
                self.log.emit("⚠ No file pairs found. Check directories and mapping.")
                self.finished_signal.emit(WorkerResult(
                    success=True,
                    message="No file pairs found",
                    data=[],
                ))
                return

            split_count = sum(1 for p in file_pairs if p.is_split)
            self.log.emit(f"▶ Found {len(file_pairs)} pairs ({split_count} split)")

            config = BatchConfig(
                workers=self.workers,
                retries=self.retries,
                timeout=self.timeout,
                sample_rate=self.sample_rate,
            )

            def progress_cb(snapshot: Dict[str, Any]) -> None:
                self.progress.emit(snapshot)
                self.log.emit(
                    f"  {snapshot['completed']}/{snapshot['total']} "
                    f"({snapshot['progress_percent']:.0f}%) "
                    f"✓{snapshot['success']} ✗{snapshot['failed']}"
                )

            processor = BatchProcessor(
                config=config,
                progress_callback=progress_cb,
            )

            self.log.emit("▶ Starting batch calculation...")
            results = processor.calc_batch(file_pairs, self.output_dir)

            success = sum(1 for r in results if r.status.value == "success")
            failed = sum(1 for r in results if r.status.value == "failed")

            for r in results:
                if r.status.value == "failed":
                    self.log.emit(f"  ✗ EP{r.episode}: {r.message}")

            self.log.emit(
                f"✓ Batch complete: {success}/{len(results)} succeeded, {failed} failed"
            )

            self.finished_signal.emit(WorkerResult(
                success=failed == 0,
                message=f"{success}/{len(results)} succeeded, {failed} failed",
                data=results,
            ))

        except Exception as exc:
            tb = traceback.format_exc()
            self.log.emit(f"✗ Error: {exc}")
            self.finished_signal.emit(WorkerResult(
                success=False,
                message=str(exc),
                error=tb,
            ))


# ── Apply Worker (single file) ─────────────────────────────────────────────

class ApplyWorker(QThread):
    """Apply a shift file to a single input file in a background thread."""

    progress = pyqtSignal(str)
    finished_signal = pyqtSignal(WorkerResult)

    def __init__(
        self,
        input_path: str,
        shift_path: str,
        output_path: str,
        parent=None,
    ):
        super().__init__(parent)
        self.input_path = input_path
        self.shift_path = shift_path
        self.output_path = output_path

    def run(self) -> None:
        try:
            from sushibee.core.shift_applier import apply_shift
            from sushibee.utils.file_naming import parse_shift_file

            self.progress.emit(f"▶ Parsing shift file: {os.path.basename(self.shift_path)}")
            segments = parse_shift_file(self.shift_path)
            if not segments:
                raise ValueError(f"No segments in shift file: {self.shift_path}")

            self.progress.emit(f"▶ Applying {len(segments)} segments to {os.path.basename(self.input_path)}")

            result = apply_shift(
                input_path=self.input_path,
                shift_file=self.shift_path,
                output_path=self.output_path,
            )

            if not result.success:
                raise RuntimeError(result.error or "apply_shift failed")

            self.progress.emit(f"✓ Output: {self.output_path}")

            self.finished_signal.emit(WorkerResult(
                success=True,
                message=result.message or f"Applied {len(segments)} segments",
                data=result,
            ))

        except Exception as exc:
            tb = traceback.format_exc()
            self.progress.emit(f"✗ Error: {exc}")
            self.finished_signal.emit(WorkerResult(
                success=False,
                message=str(exc),
                error=tb,
            ))


# ── Apply-Batch Worker ─────────────────────────────────────────────────────

class ApplyBatchWorker(QThread):
    """Run batch shift application in a background thread."""

    progress = pyqtSignal(dict)
    log = pyqtSignal(str)
    finished_signal = pyqtSignal(WorkerResult)

    def __init__(
        self,
        input_dir: str,
        shift_dir: str,
        output_dir: str,
        file_type: str = "ass",
        workers: int = 4,
        retries: int = 2,
        mapping_path: Optional[str] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.input_dir = input_dir
        self.shift_dir = shift_dir
        self.output_dir = output_dir
        self.file_type = file_type
        self.workers = workers
        self.retries = retries
        self.mapping_path = mapping_path

    def run(self) -> None:
        try:
            from sushibee.core.batch_processor import (
                BatchConfig,
                BatchProcessor,
                prepare_apply_batch,
            )

            self.log.emit(f"▶ Preparing file pairs: {self.input_dir} + {self.shift_dir}")

            input_files = prepare_apply_batch(
                input_dir=self.input_dir,
                shift_dir=self.shift_dir,
                output_dir=self.output_dir,
                mapping_path=self.mapping_path,
                file_type=self.file_type,
            )

            if not input_files:
                self.log.emit("⚠ No matched file pairs found.")
                self.finished_signal.emit(WorkerResult(
                    success=True,
                    message="No matched file pairs found",
                    data=[],
                ))
                return

            self.log.emit(f"▶ Found {len(input_files)} file pairs")

            config = BatchConfig(
                workers=self.workers,
                retries=self.retries,
            )

            def progress_cb(snapshot: Dict[str, Any]) -> None:
                self.progress.emit(snapshot)
                self.log.emit(
                    f"  {snapshot['completed']}/{snapshot['total']} "
                    f"({snapshot['progress_percent']:.0f}%) "
                    f"✓{snapshot['success']} ✗{snapshot['failed']}"
                )

            processor = BatchProcessor(
                config=config,
                progress_callback=progress_cb,
            )

            self.log.emit("▶ Starting batch application...")
            results = processor.apply_batch(
                input_files, self.output_dir, self.file_type
            )

            success = sum(1 for r in results if r.status.value == "success")
            failed = sum(1 for r in results if r.status.value == "failed")

            for r in results:
                if r.status.value == "failed":
                    self.log.emit(f"  ✗ {r.episode}: {r.message}")

            self.log.emit(
                f"✓ Batch complete: {success}/{len(results)} succeeded, {failed} failed"
            )

            self.finished_signal.emit(WorkerResult(
                success=failed == 0,
                message=f"{success}/{len(results)} succeeded, {failed} failed",
                data=results,
            ))

        except Exception as exc:
            tb = traceback.format_exc()
            self.log.emit(f"✗ Error: {exc}")
            self.finished_signal.emit(WorkerResult(
                success=False,
                message=str(exc),
                error=tb,
            ))


# ── Transcode Worker (single file) ─────────────────────────────────────────

class TranscodeWorker(QThread):
    """Transcode a single file to WAV in a background thread."""

    progress = pyqtSignal(str)
    finished_signal = pyqtSignal(WorkerResult)

    def __init__(
        self,
        input_path: str,
        output_path: str,
        sample_rate: int = 12000,
        channels: str = "mono",
        parent=None,
    ):
        super().__init__(parent)
        self.input_path = input_path
        self.output_path = output_path
        self.sample_rate = sample_rate
        self.channels = channels

    def run(self) -> None:
        try:
            from sushibee.core.transcoder import Transcoder
            import tempfile

            self.progress.emit(f"▶ Transcoding: {os.path.basename(self.input_path)}")

            transcoder = Transcoder(
                cache_dir=tempfile.mkdtemp(prefix="sushibee_t_"),
                sample_rate=self.sample_rate,
                channels=1 if self.channels == "mono" else 2,
            )

            result = transcoder.transcode(self.input_path, output_path=self.output_path)

            self.progress.emit(
                f"✓ Done: {result.wav_path} ({result.duration:.1f}s)"
            )

            self.finished_signal.emit(WorkerResult(
                success=True,
                message=f"Transcoded to {result.wav_path} ({result.duration:.1f}s)",
                data=result,
            ))

        except Exception as exc:
            tb = traceback.format_exc()
            self.progress.emit(f"✗ Error: {exc}")
            self.finished_signal.emit(WorkerResult(
                success=False,
                message=str(exc),
                error=tb,
            ))
