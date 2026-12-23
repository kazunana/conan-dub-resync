"""
Batch processing with thread-pool concurrency, progress monitoring, and retry.

This module orchestrates the batch calculation and application of shift values
across many file pairs. It uses ThreadPoolExecutor for concurrent processing
and provides real-time progress tracking.

Dependencies on other core modules (which may still be under development):
  - ``sushibee.core.transcoder.Transcoder`` – ffmpeg transcoding
  - ``sushibee.core.shift_calculator.ShiftCalculator`` – sushi offset calculation
  - ``sushibee.core.shift_applier.apply_shift`` – applying shifts to subtitles/audio

All imports are wrapped in try/except so this module can be imported even
before the dependencies exist. A lightweight fallback is used for testing.
"""

from __future__ import annotations

import math
import os
import time
import uuid
import logging
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed, Future
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

from sushibee.utils.file_naming import (
    AUDIO_EXTENSIONS,
    VIDEO_EXTENSIONS,
    FilePair,
    build_episode_index,
    load_mapping,
    pair_files,
    pair_shift_files,
    parse_shift_file,
)

logger = logging.getLogger(__name__)

MIN_SAMPLE_RATE = 12000  # AGENTS.md §7: <12000 Hz triggers cv2.matchTemplate crash
_ALL_AUDIO_EXTENSIONS = AUDIO_EXTENSIONS | {".ogg", ".wma"}
_ALL_VIDEO_EXTENSIONS = VIDEO_EXTENSIONS | {".mov", ".flv", ".webm", ".ts"}

# ---------------------------------------------------------------------------
# Optional core module imports (with fallback)
# ---------------------------------------------------------------------------

try:
    from sushibee.core.transcoder import Transcoder
except ImportError:
    Transcoder = None  # type: ignore[assignment]

try:
    from sushibee.core.shift_calculator import ShiftCalculator, SushiConfig
except ImportError:
    ShiftCalculator = None  # type: ignore[assignment]
    SushiConfig = None  # type: ignore[assignment]

try:
    from sushibee.core.shift_applier import apply_shift as _apply_shift_func
except ImportError:
    _apply_shift_func = None  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Enums and data models
# ---------------------------------------------------------------------------

class TaskStatus(str, Enum):
    """Status of a single batch task."""
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    RETRYING = "retrying"


@dataclass
class TaskResult:
    """Result of processing a single file pair."""
    episode: Union[int, str]
    status: TaskStatus = TaskStatus.PENDING
    message: str = ""
    output_path: Optional[str] = None
    segments: Optional[List[Tuple[float, float, float]]] = None
    elapsed: float = 0.0
    attempts: int = 0
    error: Optional[str] = None


@dataclass
class BatchProgress:
    """Real-time progress of a batch run."""
    total: int = 0
    completed: int = 0
    success: int = 0
    failed: int = 0
    running: int = 0
    start_time: float = 0.0
    elapsed: float = 0.0
    eta: float = 0.0

    @property
    def progress_percent(self) -> float:
        if self.total == 0:
            return 0.0
        return self.completed / self.total * 100

    @property
    def success_rate(self) -> float:
        if self.completed == 0:
            return 0.0
        return self.success / self.completed * 100

    def update_eta(self) -> None:
        """Update estimated time remaining based on current rate."""
        if self.completed == 0 or self.elapsed <= 0:
            self.eta = 0.0
            return
        avg_per_task = self.elapsed / self.completed
        remaining = self.total - self.completed
        self.eta = avg_per_task * remaining

    def snapshot(self) -> Dict[str, Any]:
        """Return a dict snapshot for progress callbacks."""
        self.update_eta()
        return {
            "total": self.total,
            "completed": self.completed,
            "success": self.success,
            "failed": self.failed,
            "running": self.running,
            "progress_percent": round(self.progress_percent, 1),
            "success_rate": round(self.success_rate, 1),
            "elapsed": round(self.elapsed, 1),
            "eta": round(self.eta, 1),
        }


@dataclass
class BatchConfig:
    """Configuration for batch processing."""
    workers: int = 4
    retries: int = 2
    timeout: float = 900.0  # seconds per task
    sample_rate: int = 12000
    channels: str = "mono"
    output_dir: str = ""
    shift_dir: str = ""
    input_dir: str = ""
    src_dir: str = ""
    dst_dir: str = ""
    mapping_path: Optional[str] = None
    file_type: str = "ass"  # for apply-batch
    probe_interval: float = 0.5
    verbose: bool = False
    window: int = 30
    max_window: int = 60
    audio_bitrate: str = "192k"
    target_duration: Optional[float] = None
    time_offset: float = 0.0

    def __post_init__(self) -> None:
        if self.sample_rate < MIN_SAMPLE_RATE:
            raise ValueError(
                f"sample_rate must be >= {MIN_SAMPLE_RATE} Hz (got {self.sample_rate})"
            )
        if self.retries < 0:
            raise ValueError(f"retries must be >= 0 (got {self.retries})")
        if self.timeout <= 0:
            raise ValueError(f"timeout must be > 0 (got {self.timeout})")
        if self.probe_interval <= 0:
            raise ValueError(
                f"probe_interval must be > 0 (got {self.probe_interval})"
            )
        if self.window <= 0:
            raise ValueError(f"window must be > 0 (got {self.window})")
        if self.max_window < self.window:
            raise ValueError(
                f"max_window ({self.max_window}) must be >= window ({self.window})"
            )
        if self.channels not in ("mono", "stereo", 1, 2):
            raise ValueError(
                f"channels must be 'mono', 'stereo', 1, or 2 (got {self.channels!r})"
            )

    @property
    def channels_int(self) -> int:
        if isinstance(self.channels, int):
            return self.channels
        return 1 if self.channels == "mono" else 2


# ---------------------------------------------------------------------------
# Batch processor
# ---------------------------------------------------------------------------

class BatchProcessor:
    """Orchestrates batch processing with thread-pool concurrency.

    Can be used for:
      - **calc-batch**: Batch calculate shift values for paired files
      - **apply-batch**: Batch apply shift values to subtitle/audio files

    Args:
        config: Batch configuration.
        progress_callback: Optional callback called with BatchProgress
                           snapshot after each task completes.
    """

    def __init__(
        self,
        config: Optional[BatchConfig] = None,
        progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
    ):
        self.config = config or BatchConfig()
        self.progress_callback = progress_callback
        self._lock = threading.Lock()
        self._progress = BatchProgress()

    # ------------------------------------------------------------------
    # Batch shift calculation
    # ------------------------------------------------------------------

    def calc_batch(
        self,
        file_pairs: List[FilePair],
        output_dir: str,
    ) -> List[TaskResult]:
        """Batch calculate shift values for a list of file pairs.

        Each pair is processed in a thread pool. For split episodes
        (multiple src_files), the source files are concatenated first.

        Args:
            file_pairs: List of :class:`FilePair` to process.
            output_dir: Directory to write shift files.

        Returns:
            List of :class:`TaskResult` for each pair.
        """
        os.makedirs(output_dir, exist_ok=True)
        workers = self._clamp_workers(self.config.workers)

        self._init_progress(len(file_pairs))

        results: List[TaskResult] = []

        with ThreadPoolExecutor(max_workers=workers) as executor:
            future_to_pair: Dict[Future, FilePair] = {}
            for pair in file_pairs:
                future = executor.submit(
                    self._calc_single_with_retry, pair, output_dir
                )
                future_to_pair[future] = pair

            for future in as_completed(future_to_pair):
                pair = future_to_pair[future]
                result = self._collect_result(future, pair)
                results.append(result)
                self._update_progress(result)

        # Sort results by episode (numeric order when possible)
        results.sort(key=self._episode_sort_key)
        return results

    def _calc_single_with_retry(
        self,
        pair: FilePair,
        output_dir: str,
    ) -> TaskResult:
        """Calculate shift for a single pair with retry logic."""
        result = TaskResult(episode=pair.episode)

        with self._lock:
            self._progress.running += 1
        try:
            ep_str = str(pair.episode)
            ep_prefix = ep_str if ep_str.upper().startswith("EP") else f"EP{ep_str}"
            output_path = os.path.join(output_dir, f"{ep_prefix}_shift.txt")

            for attempt in range(1, self.config.retries + 2):
                result.attempts = attempt
                t0 = time.time()
                try:
                    # If a fallback calc hook is set (e.g. in tests), use it.
                    # Otherwise, use the real Transcoder + ShiftCalculator.
                    src_dur = 0.0
                    dst_dur = 0.0
                    valid_cnt = 0
                    total_cnt = 0
                    if self._fallback_calc is not None:
                        segments = self._fallback_calc(pair)
                    elif Transcoder is not None and ShiftCalculator is not None and SushiConfig is not None:
                        import tempfile

                        sushi_config = SushiConfig(
                            probe_interval=self.config.probe_interval,
                            timeout=max(1, int(math.ceil(self.config.timeout))),
                            window=self.config.window,
                            max_window=self.config.max_window,
                            sample_rate=self.config.sample_rate,
                        )
                        calculator = ShiftCalculator(config=sushi_config)
                        transcoder = Transcoder(
                            cache_dir=os.path.join(output_dir, ".cache"),
                            sample_rate=self.config.sample_rate,
                            channels=self.config.channels_int,
                        )

                        with tempfile.TemporaryDirectory() as tmpdir:
                            a_result, b_result = transcoder.transcode_pair(
                                pair.src_files, pair.dst_file, work_dir=tmpdir,
                            )
                            result_obj = calculator.calculate(
                                src_wav=a_result.wav_path,
                                dst_wav=b_result.wav_path,
                                work_dir=tmpdir,
                                src_duration=a_result.duration,
                                dst_duration=b_result.duration,
                                episode=str(pair.episode),
                            )
                            segments = result_obj.segments
                            src_dur = result_obj.source_duration
                            dst_dur = result_obj.dest_duration
                            valid_cnt = result_obj.valid_count
                            total_cnt = result_obj.total_count
                    else:
                        raise RuntimeError(
                            "No Transcoder/ShiftCalculator available and no fallback hook set"
                        )

                    # Write output atomically
                    from sushibee.utils.file_naming import format_shift_file

                    # Convert ShiftSegment objects to tuples if needed
                    seg_tuples = [
                        (s.start, s.end, s.shift) if hasattr(s, "start") else tuple(s)
                        for s in segments
                    ]
                    content = format_shift_file(
                        segments=seg_tuples,
                        episode=pair.episode,
                        src_duration=src_dur,
                        dst_duration=dst_dur,
                        valid_count=valid_cnt,
                        total_count=total_cnt,
                    )
                    tmp_out = os.path.join(
                        output_dir,
                        f".tmp_{os.getpid()}_{threading.get_ident()}_{uuid.uuid4().hex[:8]}.txt",
                    )
                    try:
                        with open(tmp_out, "w", encoding="utf-8") as f:
                            f.write(content)
                        os.replace(tmp_out, output_path)
                    except Exception:
                        if os.path.exists(tmp_out):
                            try:
                                os.remove(tmp_out)
                            except OSError:
                                pass
                        raise

                    result.status = TaskStatus.SUCCESS
                    result.message = (
                        f"OK: {len(segments)} segments"
                        + (f" (attempt {attempt})" if attempt > 1 else "")
                    )
                    result.output_path = output_path
                    result.segments = segments
                    result.elapsed = time.time() - t0
                    return result

                except Exception as exc:
                    result.elapsed = time.time() - t0
                    result.error = str(exc)
                    result.message = f"Attempt {attempt} failed: {exc}"
                    if attempt <= self.config.retries:
                        result.status = TaskStatus.RETRYING
                        logger.warning(
                            "EP%s attempt %d failed: %s, retrying...",
                            pair.episode, attempt, exc,
                        )
                        time.sleep(min(2 ** attempt, 10))
                    else:
                        result.status = TaskStatus.FAILED
                        result.message = f"Failed after {attempt} attempts: {exc}"

            return result
        finally:
            with self._lock:
                self._progress.running = max(0, self._progress.running - 1)

    # ------------------------------------------------------------------
    # Batch shift application
    # ------------------------------------------------------------------

    def apply_batch(
        self,
        input_files: List[Tuple[str, str]],
        output_dir: str,
        file_type: str = "ass",
    ) -> List[TaskResult]:
        """Batch apply shift values to files.

        Args:
            input_files: List of (input_file, shift_file) tuples.
            output_dir: Directory to write output files.
            file_type: File type ("ass", "srt", "audio").

        Returns:
            List of :class:`TaskResult` for each input.
        """
        os.makedirs(output_dir, exist_ok=True)
        workers = self._clamp_workers(self.config.workers)

        self._init_progress(len(input_files))

        results: List[TaskResult] = []

        with ThreadPoolExecutor(max_workers=workers) as executor:
            future_to_input: Dict[Future, Tuple[str, str]] = {}
            for input_file, shift_file in input_files:
                future = executor.submit(
                    self._apply_single_with_retry,
                    input_file,
                    shift_file,
                    output_dir,
                    file_type,
                )
                future_to_input[future] = (input_file, shift_file)

            for future in as_completed(future_to_input):
                input_file, shift_file = future_to_input[future]
                result = self._collect_result(future, (input_file, shift_file))
                results.append(result)
                self._update_progress(result)

        results.sort(key=self._episode_sort_key)
        return results

    def _apply_single_with_retry(
        self,
        input_file: str,
        shift_file: str,
        output_dir: str,
        file_type: str,
    ) -> TaskResult:
        """Apply shift to a single file with retry logic."""
        episode = os.path.splitext(os.path.basename(input_file))[0]
        result = TaskResult(episode=episode)

        with self._lock:
            self._progress.running += 1
        try:
            for attempt in range(1, self.config.retries + 2):
                result.attempts = attempt
                t0 = time.time()
                try:
                    segments = parse_shift_file(shift_file)
                    if not segments:
                        raise ValueError("Empty shift file")

                    output_path = os.path.join(
                        output_dir, os.path.basename(input_file)
                    )

                    if self._fallback_apply is not None:
                        self._fallback_apply(input_file, segments, output_path, file_type)
                    elif _apply_shift_func is not None:
                        apply_kwargs: Dict[str, Any] = {
                            "input_path": input_file,
                            "shift_file": shift_file,
                            "output_path": output_path,
                            "time_offset": self.config.time_offset,
                            "file_type": file_type or None,
                        }
                        if file_type == "audio":
                            apply_kwargs["audio_bitrate"] = self.config.audio_bitrate
                            apply_kwargs["target_duration"] = self.config.target_duration
                        result_obj = _apply_shift_func(**apply_kwargs)
                        if not result_obj.success:
                            raise RuntimeError(result_obj.error or "apply_shift failed")
                    else:
                        raise RuntimeError(
                            "No apply_shift function available and no fallback hook set"
                        )

                    result.status = TaskStatus.SUCCESS
                    result.message = (
                        f"OK: applied {len(segments)} segments"
                        + (f" (attempt {attempt})" if attempt > 1 else "")
                    )
                    result.output_path = output_path
                    result.elapsed = time.time() - t0
                    return result

                except Exception as exc:
                    result.elapsed = time.time() - t0
                    result.error = str(exc)
                    result.message = f"Attempt {attempt} failed: {exc}"
                    if attempt <= self.config.retries:
                        result.status = TaskStatus.RETRYING
                        logger.warning(
                            "%s attempt %d failed: %s, retrying...",
                            episode, attempt, exc,
                        )
                        time.sleep(min(2 ** attempt, 10))
                    else:
                        result.status = TaskStatus.FAILED
                        result.message = f"Failed after {attempt} attempts: {exc}"

            return result
        finally:
            with self._lock:
                self._progress.running = max(0, self._progress.running - 1)

    # ------------------------------------------------------------------
    # Fallback hooks (for testing without core modules)
    # ------------------------------------------------------------------

    # These can be monkeypatched in tests to simulate calc/apply behavior.
    _fallback_calc: Callable = None  # type: ignore[assignment]
    _fallback_apply: Callable = None  # type: ignore[assignment]

    # ------------------------------------------------------------------
    # Progress tracking
    # ------------------------------------------------------------------

    def _init_progress(self, total: int) -> None:
        """Initialize progress tracking for a new batch."""
        with self._lock:
            self._progress = BatchProgress(
                total=total,
                start_time=time.time(),
            )

    def _collect_result(self, future: Future, pair: Any) -> TaskResult:
        """Collect a result from a completed future."""
        try:
            result = future.result()
        except Exception as exc:
            if isinstance(pair, FilePair):
                result = TaskResult(
                    episode=pair.episode,
                    status=TaskStatus.FAILED,
                    message=str(exc),
                    error=str(exc),
                )
            else:
                input_file = pair[0] if isinstance(pair, tuple) else str(pair)
                result = TaskResult(
                    episode=os.path.splitext(os.path.basename(input_file))[0],
                    status=TaskStatus.FAILED,
                    message=str(exc),
                    error=str(exc),
                )
        return result

    def _update_progress(self, result: TaskResult) -> None:
        """Update progress after a task completes (thread-safe snapshot)."""
        with self._lock:
            p = self._progress
            p.completed += 1
            p.elapsed = time.time() - p.start_time

            if result.status == TaskStatus.SUCCESS:
                p.success += 1
            else:
                p.failed += 1

            snap = p.snapshot()

        if self.progress_callback:
            self.progress_callback(snap)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _episode_sort_key(result: TaskResult) -> Tuple[int, Union[int, str]]:
        ep = result.episode
        if isinstance(ep, int):
            return (0, ep)
        try:
            return (0, int(str(ep)))
        except (ValueError, TypeError):
            return (1, str(ep))

    @staticmethod
    def _clamp_workers(workers: int) -> int:
        """Clamp workers to a sane range (1-8)."""
        workers = max(1, min(workers, 8))
        return workers

    def get_progress(self) -> BatchProgress:
        """Get a thread-safe copy of the current progress state."""
        with self._lock:
            self._progress.elapsed = (
                time.time() - self._progress.start_time
                if self._progress.start_time
                else 0.0
            )
            self._progress.update_eta()
            return replace(self._progress)


# ---------------------------------------------------------------------------
# Convenience functions
# ---------------------------------------------------------------------------

def prepare_calc_batch(
    src_dir: str,
    dst_dir: str,
    output_dir: str,
    mapping_path: Optional[str] = None,
    extensions: Optional[Union[Tuple[str, ...], set]] = None,
) -> List[FilePair]:
    """Prepare file pairs for batch calculation.

    Args:
        src_dir: Source (A) directory.
        dst_dir: Destination (B) directory.
        output_dir: Output directory (created if needed).
        mapping_path: Optional path to mapping JSON file.
        extensions: Allowed file extensions.

    Returns:
        List of :class:`FilePair` objects.
    """
    os.makedirs(output_dir, exist_ok=True)

    mapping = None
    if mapping_path:
        mapping = load_mapping(mapping_path)

    return pair_files(
        src_dir=src_dir,
        dst_dir=dst_dir,
        mapping=mapping,
        extensions=extensions,
    )


def prepare_apply_batch(
    input_dir: str,
    shift_dir: str,
    output_dir: str,
    mapping_path: Optional[str] = None,
    file_type: str = "ass",
    extensions: Optional[Union[Tuple[str, ...], set]] = None,
) -> List[Tuple[str, str]]:
    """Prepare (input_file, shift_file) pairs for batch application.

    Args:
        input_dir: Directory containing input files.
        shift_dir: Directory containing shift files.
        output_dir: Output directory (created if needed).
        mapping_path: Optional mapping JSON (for split-episode support).
        file_type: File type for extension filtering.
        extensions: Allowed input file extensions.

    Returns:
        List of (input_file, shift_file) tuples.
    """
    os.makedirs(output_dir, exist_ok=True)

    if extensions is None:
        ft = (file_type or "").lower().strip()
        if ft in ("ass", "ssa"):
            extensions = {".ass", ".ssa"}
        elif ft == "srt":
            extensions = {".srt"}
        elif ft == "vtt":
            extensions = {".vtt"}
        elif ft == "video":
            extensions = _ALL_VIDEO_EXTENSIONS
        else:
            extensions = _ALL_AUDIO_EXTENSIONS

    mapping = None
    if mapping_path:
        mapping = load_mapping(mapping_path)

    return pair_shift_files(
        input_dir=input_dir,
        shift_dir=shift_dir,
        mapping=mapping,
        input_extensions=extensions,
    )


def print_progress(snapshot: Dict[str, Any]) -> None:
    """Default progress callback that prints to stdout."""
    total = snapshot["total"]
    done = snapshot["completed"]
    pct = snapshot["progress_percent"]
    ok = snapshot["success"]
    fail = snapshot["failed"]
    elapsed = snapshot["elapsed"]
    eta = snapshot["eta"]
    running = snapshot["running"]

    print(
        f"\r  Progress: {done}/{total} ({pct:.0f}%) "
        f"| ✓{ok} ✗{fail} ⏳{running} "
        f"| {elapsed:.0f}s elapsed, ETA {eta:.0f}s",
        end="",
        flush=True,
    )
    if done == total:
        print()  # newline after final progress
