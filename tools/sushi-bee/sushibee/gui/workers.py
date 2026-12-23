"""
Pure-Python task orchestration, validation, and QThread worker wrappers for
the sushi-bee GUI.

The validation helpers, ``WorkerResult``, and ``run_*_task`` orchestration
functions have **zero PyQt6 dependency** so they can be imported and unit-tested
in headless environments (such as batch servers without Qt).

When PyQt6 is installed, the ``*Worker`` classes wrap each task function in a
``QThread`` with cooperative cancellation and thread-safe Qt signals.
"""

from __future__ import annotations

import dataclasses
import json
import math
import os
import tempfile
import threading
import traceback
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Union

from sushibee.gui import MISSING_PYQT6_MESSAGE

try:
    from PyQt6.QtCore import QThread, pyqtSignal

    HAS_PYQT6 = True
except ImportError:  # pragma: no cover - headless fallback
    HAS_PYQT6 = False
    QThread = None  # type: ignore[assignment,misc]
    pyqtSignal = None  # type: ignore[assignment]


# ── Constants ──────────────────────────────────────────────────────────────

MIN_SAMPLE_RATE = 12000  # AGENTS.md redline (<12000 triggers cv2.matchTemplate crash)
VALID_SAMPLE_RATES = (12000, 16000, 44100, 48000)
VALID_CHANNELS = ("mono", "stereo")
VALID_APPLY_FILE_TYPES = ("ass", "srt", "vtt", "audio", "video")
VALID_AUDIO_BITRATES = ("128k", "192k", "256k", "320k")


# ── Worker result dataclass ────────────────────────────────────────────────

@dataclass
class WorkerResult:
    """Result returned by a GUI task or worker thread."""

    success: bool
    message: str
    data: Any = None
    error: Optional[str] = None
    cancelled: bool = False


# ── Input path parsing & validation (pure Python, GUI + worker shared) ─────

def parse_input_paths(raw: Union[str, Sequence[str]]) -> List[str]:
    """Normalize a single path, semicolon-delimited paths, or sequence into a list.

    If *raw* is a string that directly exists on disk (e.g. a filename containing
    a literal ``;``), it is preserved intact as a single-item list.
    """
    if isinstance(raw, (list, tuple)):
        return [str(p).strip() for p in raw if str(p).strip()]
    text = str(raw or "").strip()
    if not text:
        return []
    if os.path.exists(text):
        return [text]
    if ";" in text:
        parts = [p.strip() for p in text.split(";") if p.strip()]
        if len(parts) > 1:
            return parts
    return [text]


def _is_real_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _is_real_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def normalize_channels(channels: Union[str, int]) -> int:
    """Convert ``'mono'``/``'stereo'`` or ``1``/``2`` to channel count int."""
    if isinstance(channels, bool):
        raise ValueError(f"无效声道参数: {channels!r}（仅支持 mono/1 或 stereo/2）")
    if channels in ("mono", 1):
        return 1
    if channels in ("stereo", 2):
        return 2
    raise ValueError(f"无效声道参数: {channels!r}（仅支持 mono/1 或 stereo/2）")


def validate_sample_rate(sample_rate: Any) -> int:
    """Validate sample rate against the >= 12000 Hz sushi redline."""
    if not _is_real_int(sample_rate):
        raise ValueError(f"采样率必须为整数，收到: {sample_rate!r}")
    if sample_rate < MIN_SAMPLE_RATE:
        raise ValueError(
            f"采样率 {sample_rate} Hz 低于安全下限 {MIN_SAMPLE_RATE} Hz "
            f"（低采样率会触发 sushi cv2.matchTemplate 崩溃）"
        )
    return sample_rate


def _is_dir_like_path(path: str) -> bool:
    """Return True if *path* is an existing directory or ends with a path separator."""
    if os.path.isdir(path):
        return True
    if path.endswith(os.sep):
        return True
    if os.altsep and path.endswith(os.altsep):
        return True
    return False


def _filter_dataclass_kwargs(cls: Any, kwargs: Dict[str, Any]) -> Dict[str, Any]:
    """Filter *kwargs* to fields defined on dataclass *cls* (safe for mocks & evolving APIs)."""
    if not dataclasses.is_dataclass(cls):
        return kwargs
    allowed = {f.name for f in dataclasses.fields(cls)}
    return {k: v for k, v in kwargs.items() if k in allowed}


def validate_calc_inputs(
    src_path: Union[str, Sequence[str]],
    dst_path: str,
    output_path: str,
    *,
    sample_rate: int = 12000,
    probe_interval: float = 0.5,
    timeout: int = 900,
    window: int = 30,
    max_window: int = 60,
    channels: Union[str, int] = "mono",
) -> List[str]:
    """Validate single-episode shift calculation inputs. Returns error list."""
    errors: List[str] = []

    src_paths = parse_input_paths(src_path)
    if not src_paths:
        errors.append("请选择有效的A文件 (源)")
    else:
        for p in src_paths:
            if not os.path.isfile(p):
                errors.append(f"A文件不存在或不是文件: {p}")

    dst_clean = (dst_path or "").strip()
    if not dst_clean or not os.path.isfile(dst_clean):
        errors.append("请选择有效的B文件 (目标)")

    out_clean = (output_path or "").strip()
    if not out_clean:
        errors.append("请选择输出偏移文件路径")
    elif _is_dir_like_path(out_clean):
        errors.append(f"输出偏移路径不能是目录: {out_clean}")
    else:
        out_abs = os.path.abspath(out_clean)
        input_abs = {os.path.abspath(p) for p in src_paths}
        if dst_clean:
            input_abs.add(os.path.abspath(dst_clean))
        if out_abs in input_abs:
            errors.append("输出偏移路径不能与输入媒体文件相同")

    try:
        validate_sample_rate(sample_rate)
    except ValueError as exc:
        errors.append(str(exc))

    if not _is_real_number(probe_interval) or probe_interval <= 0 or probe_interval > 60:
        errors.append(f"探测间隔必须在 (0, 60] 秒之间，收到: {probe_interval!r}")

    if not _is_real_number(timeout) or timeout <= 0:
        errors.append(f"超时必须大于 0 秒，收到: {timeout!r}")

    if not _is_real_int(window) or window <= 0:
        errors.append(f"搜索窗口必须为正整数，收到: {window!r}")
    if not _is_real_int(max_window) or max_window <= 0:
        errors.append(f"最大搜索窗口必须为正整数，收到: {max_window!r}")
    elif _is_real_int(window) and max_window < window:
        errors.append(f"最大搜索窗口 ({max_window}s) 不能小于搜索窗口 ({window}s)")

    try:
        normalize_channels(channels)
    except ValueError as exc:
        errors.append(str(exc))

    return errors


def validate_calc_batch_inputs(
    src_dir: str,
    dst_dir: str,
    output_dir: str,
    *,
    mapping_path: Optional[str] = None,
    workers: int = 4,
    retries: int = 2,
    sample_rate: int = 12000,
    probe_interval: float = 0.5,
    timeout: int = 900,
) -> List[str]:
    """Validate batch shift calculation inputs. Returns error list."""
    errors: List[str] = []

    if not (src_dir or "").strip() or not os.path.isdir(src_dir):
        errors.append("请选择有效的A目录 (源)")
    if not (dst_dir or "").strip() or not os.path.isdir(dst_dir):
        errors.append("请选择有效的B目录 (目标)")

    out_clean = (output_dir or "").strip()
    if not out_clean:
        errors.append("请选择输出目录")
    elif os.path.isfile(out_clean):
        errors.append(f"输出目录路径不能是已存在的文件: {out_clean}")

    if mapping_path:
        if not os.path.isfile(mapping_path):
            errors.append(f"映射表文件不存在或不是文件: {mapping_path}")

    if not _is_real_int(workers) or not (1 <= workers <= 8):
        errors.append(f"并发数必须在 1-8 之间，收到: {workers!r}")
    if not _is_real_int(retries) or not (0 <= retries <= 10):
        errors.append(f"重试次数必须在 0-10 之间，收到: {retries!r}")

    try:
        validate_sample_rate(sample_rate)
    except ValueError as exc:
        errors.append(str(exc))

    if not _is_real_number(probe_interval) or probe_interval <= 0 or probe_interval > 60:
        errors.append(f"探测间隔必须在 (0, 60] 秒之间，收到: {probe_interval!r}")
    if not _is_real_number(timeout) or timeout <= 0:
        errors.append(f"超时必须大于 0 秒，收到: {timeout!r}")

    return errors


def validate_apply_inputs(
    input_path: Union[str, Sequence[str]],
    shift_path: str,
    output_path: str,
    *,
    time_offset: float = 0.0,
    target_duration: Optional[float] = None,
    audio_bitrate: str = "192k",
) -> List[str]:
    """Validate single-file (or split-audio) shift application inputs."""
    from sushibee.core.shift_applier import (
        AUDIO_EXTENSIONS,
        SUBTITLE_EXTENSIONS,
        VIDEO_EXTENSIONS,
    )

    errors: List[str] = []
    supported_exts = AUDIO_EXTENSIONS | VIDEO_EXTENSIONS | SUBTITLE_EXTENSIONS

    input_paths = parse_input_paths(input_path)
    if not input_paths:
        errors.append("请选择有效的输入文件")
    else:
        for p in input_paths:
            if not os.path.isfile(p):
                errors.append(f"输入文件不存在或不是文件: {p}")
            else:
                ext = os.path.splitext(p)[1].lower()
                if ext not in supported_exts:
                    errors.append(f"不支持的输入文件格式 ({ext or '无扩展名'}): {os.path.basename(p)}")
        if len(input_paths) > 1:
            non_audio = [
                os.path.basename(p)
                for p in input_paths
                if os.path.splitext(p)[1].lower() not in AUDIO_EXTENSIONS
            ]
            if non_audio:
                errors.append(
                    f"多文件分集合并仅支持音频文件，发现非音频输入: {', '.join(non_audio)}"
                )

    shift_clean = (shift_path or "").strip()
    if not shift_clean or not os.path.isfile(shift_clean):
        errors.append("请选择有效的偏移文件")

    out_clean = (output_path or "").strip()
    if not out_clean:
        errors.append("请选择输出文件路径")
    elif _is_dir_like_path(out_clean):
        errors.append(f"输出路径不能是目录: {out_clean}")
    else:
        out_abs = os.path.abspath(out_clean)
        for p in input_paths:
            if os.path.abspath(p) == out_abs:
                errors.append("输出文件路径不能与输入文件相同（防止原地覆盖损坏源文件）")
                break
        if shift_clean and os.path.abspath(shift_clean) == out_abs:
            errors.append("输出文件路径不能与偏移文件相同")

    if not _is_real_number(time_offset):
        errors.append(f"时间偏移必须为有限数值，收到: {time_offset!r}")

    if target_duration is not None:
        if not _is_real_number(target_duration) or target_duration <= 0:
            errors.append(f"目标时长必须大于 0 秒（或留空自动读取），收到: {target_duration!r}")

    if not isinstance(audio_bitrate, str) or not audio_bitrate.strip():
        errors.append("输出音频码率不能为空")

    return errors


def validate_apply_batch_inputs(
    input_dir: str,
    shift_dir: str,
    output_dir: str,
    *,
    file_type: str = "ass",
    workers: int = 4,
    retries: int = 2,
    mapping_path: Optional[str] = None,
) -> List[str]:
    """Validate batch shift application inputs."""
    errors: List[str] = []

    if not (input_dir or "").strip() or not os.path.isdir(input_dir):
        errors.append("请选择有效的输入目录")
    if not (shift_dir or "").strip() or not os.path.isdir(shift_dir):
        errors.append("请选择有效的偏移文件目录")

    out_clean = (output_dir or "").strip()
    if not out_clean:
        errors.append("请选择输出目录")
    elif os.path.isfile(out_clean):
        errors.append(f"输出目录路径不能是已存在的文件: {out_clean}")
    elif (input_dir or "").strip() and os.path.abspath(input_dir) == os.path.abspath(out_clean):
        errors.append("输出目录不能与输入目录相同（防止批量原地覆盖损坏源文件）")

    if mapping_path and not os.path.isfile(mapping_path):
        errors.append(f"映射表文件不存在或不是文件: {mapping_path}")

    if file_type not in VALID_APPLY_FILE_TYPES:
        errors.append(
            f"不支持的文件类型: {file_type!r}（仅支持 {', '.join(VALID_APPLY_FILE_TYPES)}）"
        )
    if not _is_real_int(workers) or not (1 <= workers <= 8):
        errors.append(f"并发数必须在 1-8 之间，收到: {workers!r}")
    if not _is_real_int(retries) or not (0 <= retries <= 10):
        errors.append(f"重试次数必须在 0-10 之间，收到: {retries!r}")

    return errors


def validate_transcode_inputs(
    input_path: str,
    output_path: str,
    *,
    sample_rate: int = 12000,
    channels: Union[str, int] = "mono",
) -> List[str]:
    """Validate single-file WAV transcoding inputs."""
    errors: List[str] = []

    in_clean = (input_path or "").strip()
    if not in_clean or not os.path.isfile(in_clean):
        errors.append("请选择有效的输入文件")

    out_clean = (output_path or "").strip()
    if not out_clean:
        errors.append("请选择输出文件路径")
    elif _is_dir_like_path(out_clean):
        errors.append(f"输出路径不能是目录: {out_clean}")
    elif in_clean and os.path.abspath(in_clean) == os.path.abspath(out_clean):
        errors.append("输出文件路径不能与输入文件相同")

    try:
        validate_sample_rate(sample_rate)
    except ValueError as exc:
        errors.append(str(exc))

    try:
        normalize_channels(channels)
    except ValueError as exc:
        errors.append(str(exc))

    return errors


def validate_mapping_input(path: str) -> List[str]:
    """Validate mapping JSON input path."""
    clean = (path or "").strip()
    if not clean or not os.path.isfile(clean):
        return ["请选择有效的映射表 JSON 文件"]
    return []


# ── Pure-Python task orchestration (used by workers and headless tests) ────

def _emit(cb: Optional[Callable[[Any], None]], payload: Any) -> None:
    if cb is not None:
        cb(payload)


def _cancelled(is_cancelled: Optional[Callable[[], bool]]) -> bool:
    return bool(is_cancelled is not None and is_cancelled())


def _cancelled_result(progress_cb: Optional[Callable[[str], None]] = None) -> WorkerResult:
    _emit(progress_cb, "■ 任务已取消")
    return WorkerResult(success=False, message="任务已取消", cancelled=True)


def run_calc_task(
    src_path: Union[str, Sequence[str]],
    dst_path: str,
    output_path: str,
    *,
    sample_rate: int = 12000,
    probe_interval: float = 0.5,
    timeout: int = 900,
    window: int = 30,
    max_window: int = 60,
    channels: Union[str, int] = "mono",
    progress_cb: Optional[Callable[[str], None]] = None,
    is_cancelled: Optional[Callable[[], bool]] = None,
) -> WorkerResult:
    """Execute single-episode (or split-episode) shift calculation."""
    try:
        errors = validate_calc_inputs(
            src_path=src_path,
            dst_path=dst_path,
            output_path=output_path,
            sample_rate=sample_rate,
            probe_interval=probe_interval,
            timeout=timeout,
            window=window,
            max_window=max_window,
            channels=channels,
        )
        if errors:
            raise ValueError("; ".join(errors))

        if _cancelled(is_cancelled):
            return _cancelled_result(progress_cb)

        from sushibee.core.shift_calculator import ShiftCalculator, SushiConfig
        from sushibee.core.transcoder import Transcoder
        from sushibee.utils.ffmpeg import probe_duration
        from sushibee.utils.file_naming import (
            extract_episode_number,
            format_shift_file,
        )

        src_paths = parse_input_paths(src_path)
        ch_count = normalize_channels(channels)

        with tempfile.TemporaryDirectory(prefix="sushibee_") as tmpdir:
            transcoder = Transcoder(
                cache_dir=tmpdir,
                sample_rate=sample_rate,
                channels=ch_count,
            )

            if len(src_paths) > 1:
                names = " + ".join(os.path.basename(p) for p in src_paths)
                _emit(progress_cb, f"▶ Transcoding & merging {len(src_paths)} A parts: {names}")
                src_result, dst_result = transcoder.transcode_pair(
                    src_paths, dst_path, work_dir=tmpdir
                )
                src_wav = src_result.wav_path
                dst_wav = dst_result.wav_path
            else:
                _emit(progress_cb, f"▶ Transcoding source: {os.path.basename(src_paths[0])}")
                src_result = transcoder.transcode(src_paths[0])
                src_wav = src_result.wav_path
                if not src_wav or not os.path.exists(src_wav):
                    raise RuntimeError(f"Failed to transcode source: {src_paths[0]}")

                if _cancelled(is_cancelled):
                    return _cancelled_result(progress_cb)

                _emit(progress_cb, f"▶ Transcoding dest: {os.path.basename(dst_path)}")
                dst_result = transcoder.transcode(dst_path)
                dst_wav = dst_result.wav_path

            if not src_wav or not os.path.exists(src_wav):
                raise RuntimeError(f"Failed to transcode source: {src_paths}")
            if not dst_wav or not os.path.exists(dst_wav):
                raise RuntimeError(f"Failed to transcode dest: {dst_path}")

            if _cancelled(is_cancelled):
                return _cancelled_result(progress_cb)

            src_dur = probe_duration(src_wav)
            dst_dur = probe_duration(dst_wav)

            _emit(progress_cb, f"▶ Source: {src_dur:.1f}s  Dest: {dst_dur:.1f}s")
            _emit(progress_cb, "▶ Running sushi shift calculation...")

            sushi_kwargs = _filter_dataclass_kwargs(
                SushiConfig,
                {
                    "probe_interval": probe_interval,
                    "timeout": int(timeout),
                    "window": int(window),
                    "max_window": int(max_window),
                    "sample_rate": sample_rate,
                },
            )
            sushi_config = SushiConfig(**sushi_kwargs)
            calculator = ShiftCalculator(config=sushi_config)

            # AGENTS.md: output naming always prioritizes destination (B日) episode number
            ep_dst = extract_episode_number(dst_path)
            ep_src = extract_episode_number(src_paths[0])
            ep_num: Union[int, str] = (
                ep_dst if ep_dst is not None else (ep_src if ep_src is not None else "unknown")
            )

            result = calculator.calculate(
                src_wav=src_wav,
                dst_wav=dst_wav,
                work_dir=tmpdir,
                src_duration=src_dur,
                dst_duration=dst_dur,
                episode=str(ep_num),
            )

            if _cancelled(is_cancelled):
                return _cancelled_result(progress_cb)

            segments = result.segments
            seg_tuples = [
                (s.start, s.end, s.shift) if hasattr(s, "start") else tuple(s)
                for s in segments
            ]

            valid = int(getattr(result, "valid_count", 0) or 0)
            total = int(getattr(result, "total_count", 0) or 0)
            out_src_dur = getattr(result, "source_duration", None) or src_dur
            out_dst_dur = getattr(result, "dest_duration", None) or dst_dur

            os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
            content = format_shift_file(
                segments=seg_tuples,
                episode=ep_num,
                src_duration=out_src_dur,
                dst_duration=out_dst_dur,
                valid_count=valid,
                total_count=total,
            )
            with open(output_path, "w", encoding="utf-8") as fh:
                fh.write(content)

            _emit(
                progress_cb,
                f"✓ Done: {len(segments)} segments, valid {valid}/{total}",
            )

            return WorkerResult(
                success=True,
                message=f"Shift file saved: {output_path}",
                data=result,
            )

    except Exception as exc:
        tb = traceback.format_exc()
        _emit(progress_cb, f"✗ Error: {exc}")
        return WorkerResult(
            success=False,
            message=str(exc),
            error=tb,
        )


def run_calc_batch_task(
    src_dir: str,
    dst_dir: str,
    output_dir: str,
    *,
    mapping_path: Optional[str] = None,
    workers: int = 4,
    retries: int = 2,
    sample_rate: int = 12000,
    probe_interval: float = 0.5,
    timeout: int = 900,
    progress_cb: Optional[Callable[[Dict[str, Any]], None]] = None,
    log_cb: Optional[Callable[[str], None]] = None,
    is_cancelled: Optional[Callable[[], bool]] = None,
) -> WorkerResult:
    """Execute batch shift calculation."""
    try:
        errors = validate_calc_batch_inputs(
            src_dir=src_dir,
            dst_dir=dst_dir,
            output_dir=output_dir,
            mapping_path=mapping_path,
            workers=workers,
            retries=retries,
            sample_rate=sample_rate,
            probe_interval=probe_interval,
            timeout=timeout,
        )
        if errors:
            raise ValueError("; ".join(errors))

        if _cancelled(is_cancelled):
            return _cancelled_result(log_cb)

        from sushibee.core.batch_processor import (
            BatchConfig,
            BatchProcessor,
            prepare_calc_batch,
        )

        _emit(log_cb, f"▶ Preparing file pairs: {src_dir} → {dst_dir}")

        file_pairs = prepare_calc_batch(
            src_dir=src_dir,
            dst_dir=dst_dir,
            output_dir=output_dir,
            mapping_path=mapping_path,
        )

        if _cancelled(is_cancelled):
            return _cancelled_result(log_cb)

        if not file_pairs:
            _emit(log_cb, "⚠ No file pairs found. Check directories and mapping.")
            return WorkerResult(
                success=True,
                message="No file pairs found",
                data=[],
            )

        split_count = sum(1 for p in file_pairs if p.is_split)
        _emit(log_cb, f"▶ Found {len(file_pairs)} pairs ({split_count} split)")

        config_kwargs = _filter_dataclass_kwargs(
            BatchConfig,
            {
                "workers": workers,
                "retries": retries,
                "timeout": timeout,
                "sample_rate": sample_rate,
                "probe_interval": probe_interval,
            },
        )
        config = BatchConfig(**config_kwargs)

        def _on_progress(snapshot: Dict[str, Any]) -> None:
            snap_copy = dict(snapshot)
            _emit(progress_cb, snap_copy)
            _emit(
                log_cb,
                f"  {snap_copy['completed']}/{snap_copy['total']} "
                f"({snap_copy['progress_percent']:.0f}%) "
                f"✓{snap_copy['success']} ✗{snap_copy['failed']}",
            )

        processor = BatchProcessor(
            config=config,
            progress_callback=_on_progress,
        )

        _emit(log_cb, "▶ Starting batch calculation...")
        results = processor.calc_batch(file_pairs, output_dir)

        success = sum(1 for r in results if r.status.value == "success")
        failed = sum(1 for r in results if r.status.value == "failed")

        for r in results:
            if r.status.value == "failed":
                _emit(log_cb, f"  ✗ EP{r.episode}: {r.message}")

        _emit(
            log_cb,
            f"✓ Batch complete: {success}/{len(results)} succeeded, {failed} failed",
        )

        return WorkerResult(
            success=failed == 0,
            message=f"{success}/{len(results)} succeeded, {failed} failed",
            data=results,
        )

    except Exception as exc:
        tb = traceback.format_exc()
        _emit(log_cb, f"✗ Error: {exc}")
        return WorkerResult(
            success=False,
            message=str(exc),
            error=tb,
        )


def run_apply_task(
    input_path: Union[str, Sequence[str]],
    shift_path: str,
    output_path: str,
    *,
    time_offset: float = 0.0,
    target_duration: Optional[float] = None,
    audio_bitrate: str = "192k",
    progress_cb: Optional[Callable[[str], None]] = None,
    is_cancelled: Optional[Callable[[], bool]] = None,
) -> WorkerResult:
    """Apply a shift file to a single file (or multi-part split audio files)."""
    try:
        errors = validate_apply_inputs(
            input_path=input_path,
            shift_path=shift_path,
            output_path=output_path,
            time_offset=time_offset,
            target_duration=target_duration,
            audio_bitrate=audio_bitrate,
        )
        if errors:
            raise ValueError("; ".join(errors))

        if _cancelled(is_cancelled):
            return _cancelled_result(progress_cb)

        from sushibee.core.shift_applier import apply_shift
        from sushibee.models.config import parse_shift_file

        input_paths = parse_input_paths(input_path)
        effective_input: Union[str, List[str]] = (
            input_paths if len(input_paths) > 1 else input_paths[0]
        )

        _emit(progress_cb, f"▶ Parsing shift file: {os.path.basename(shift_path)}")
        shift_data = parse_shift_file(shift_path)
        if shift_data.is_empty:
            raise ValueError(f"No segments in shift file: {shift_path}")

        if _cancelled(is_cancelled):
            return _cancelled_result(progress_cb)

        input_desc = (
            " + ".join(os.path.basename(p) for p in input_paths)
            if len(input_paths) > 1
            else os.path.basename(input_paths[0])
        )
        extra_bits: List[str] = []
        if time_offset:
            extra_bits.append(f"time_offset={time_offset:+.3f}s")
        if target_duration is not None:
            extra_bits.append(f"target_duration={target_duration:.3f}s")
        extra_str = f" ({', '.join(extra_bits)})" if extra_bits else ""
        _emit(
            progress_cb,
            f"▶ Applying {len(shift_data)} segments to {input_desc}{extra_str}",
        )

        result = apply_shift(
            input_path=effective_input,
            shift_file=shift_path,
            output_path=output_path,
            time_offset=time_offset,
            target_duration=target_duration,
            audio_bitrate=audio_bitrate,
        )

        if not result.success:
            raise RuntimeError(result.error or "apply_shift failed")

        _emit(progress_cb, f"✓ Output: {output_path}")

        return WorkerResult(
            success=True,
            message=result.message or f"Applied {len(shift_data)} segments",
            data=result,
        )

    except Exception as exc:
        tb = traceback.format_exc()
        _emit(progress_cb, f"✗ Error: {exc}")
        return WorkerResult(
            success=False,
            message=str(exc),
            error=tb,
        )


def run_apply_batch_task(
    input_dir: str,
    shift_dir: str,
    output_dir: str,
    *,
    file_type: str = "ass",
    workers: int = 4,
    retries: int = 2,
    mapping_path: Optional[str] = None,
    progress_cb: Optional[Callable[[Dict[str, Any]], None]] = None,
    log_cb: Optional[Callable[[str], None]] = None,
    is_cancelled: Optional[Callable[[], bool]] = None,
) -> WorkerResult:
    """Execute batch shift application."""
    try:
        errors = validate_apply_batch_inputs(
            input_dir=input_dir,
            shift_dir=shift_dir,
            output_dir=output_dir,
            file_type=file_type,
            workers=workers,
            retries=retries,
            mapping_path=mapping_path,
        )
        if errors:
            raise ValueError("; ".join(errors))

        if _cancelled(is_cancelled):
            return _cancelled_result(log_cb)

        from sushibee.core.batch_processor import (
            BatchConfig,
            BatchProcessor,
            prepare_apply_batch,
        )

        _emit(log_cb, f"▶ Preparing file pairs: {input_dir} + {shift_dir}")

        input_files = prepare_apply_batch(
            input_dir=input_dir,
            shift_dir=shift_dir,
            output_dir=output_dir,
            mapping_path=mapping_path,
            file_type=file_type,
        )

        if _cancelled(is_cancelled):
            return _cancelled_result(log_cb)

        if not input_files:
            _emit(log_cb, "⚠ No matched file pairs found.")
            return WorkerResult(
                success=True,
                message="No matched file pairs found",
                data=[],
            )

        _emit(log_cb, f"▶ Found {len(input_files)} file pairs")

        config = BatchConfig(
            workers=workers,
            retries=retries,
        )

        def _on_progress(snapshot: Dict[str, Any]) -> None:
            snap_copy = dict(snapshot)
            _emit(progress_cb, snap_copy)
            _emit(
                log_cb,
                f"  {snap_copy['completed']}/{snap_copy['total']} "
                f"({snap_copy['progress_percent']:.0f}%) "
                f"✓{snap_copy['success']} ✗{snap_copy['failed']}",
            )

        processor = BatchProcessor(
            config=config,
            progress_callback=_on_progress,
        )

        _emit(log_cb, "▶ Starting batch application...")
        results = processor.apply_batch(input_files, output_dir, file_type)

        success = sum(1 for r in results if r.status.value == "success")
        failed = sum(1 for r in results if r.status.value == "failed")

        for r in results:
            if r.status.value == "failed":
                _emit(log_cb, f"  ✗ {r.episode}: {r.message}")

        _emit(
            log_cb,
            f"✓ Batch complete: {success}/{len(results)} succeeded, {failed} failed",
        )

        return WorkerResult(
            success=failed == 0,
            message=f"{success}/{len(results)} succeeded, {failed} failed",
            data=results,
        )

    except Exception as exc:
        tb = traceback.format_exc()
        _emit(log_cb, f"✗ Error: {exc}")
        return WorkerResult(
            success=False,
            message=str(exc),
            error=tb,
        )


def run_transcode_task(
    input_path: str,
    output_path: str,
    *,
    sample_rate: int = 12000,
    channels: Union[str, int] = "mono",
    progress_cb: Optional[Callable[[str], None]] = None,
    is_cancelled: Optional[Callable[[], bool]] = None,
) -> WorkerResult:
    """Transcode a single media file to WAV with guaranteed temp-dir cleanup."""
    try:
        errors = validate_transcode_inputs(
            input_path=input_path,
            output_path=output_path,
            sample_rate=sample_rate,
            channels=channels,
        )
        if errors:
            raise ValueError("; ".join(errors))

        if _cancelled(is_cancelled):
            return _cancelled_result(progress_cb)

        from sushibee.core.transcoder import Transcoder

        ch_count = normalize_channels(channels)
        _emit(progress_cb, f"▶ Transcoding: {os.path.basename(input_path)}")

        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

        with tempfile.TemporaryDirectory(prefix="sushibee_t_") as tmpdir:
            transcoder = Transcoder(
                cache_dir=tmpdir,
                sample_rate=sample_rate,
                channels=ch_count,
            )
            result = transcoder.transcode(input_path, output_path=output_path)

        _emit(progress_cb, f"✓ Done: {result.wav_path} ({result.duration:.1f}s)")

        return WorkerResult(
            success=True,
            message=f"Transcoded to {result.wav_path} ({result.duration:.1f}s)",
            data=result,
        )

    except Exception as exc:
        tb = traceback.format_exc()
        _emit(progress_cb, f"✗ Error: {exc}")
        return WorkerResult(
            success=False,
            message=str(exc),
            error=tb,
        )


def run_mapping_validate(path: str) -> WorkerResult:
    """Load and validate a mapping JSON file, returning formatted text in data."""
    try:
        errors = validate_mapping_input(path)
        if errors:
            raise ValueError("; ".join(errors))

        from sushibee.utils.file_naming import load_mapping, validate_mapping

        mapping = load_mapping(path)
        warnings = validate_mapping(mapping)
        entries = len(mapping)
        split = sum(1 for v in mapping.values() if isinstance(v, list) and len(v) > 1)

        lines: List[str] = []
        if not warnings:
            lines.append("✓ 映射表验证通过\n")
            lines.append(f"条目数: {entries}")
            lines.append(f"分集数: {split}")
            msg = "验证完成"
        else:
            lines.append(f"✗ 发现 {len(warnings)} 个警告:\n")
            lines.append(f"条目数: {entries}, 分集数: {split}\n")
            for w in warnings:
                lines.append(f"  ⚠ {w}")
            msg = f"验证完成: {len(warnings)} 个警告"

        return WorkerResult(
            success=not warnings,
            message=msg,
            data={"mapping": mapping, "warnings": warnings, "text": "\n".join(lines)},
        )
    except Exception as exc:
        return WorkerResult(
            success=False,
            message=str(exc),
            data={"text": f"✗ 错误: {exc}"},
            error=traceback.format_exc(),
        )


def run_mapping_reverse(
    path: str,
    output_path: Optional[str] = None,
) -> WorkerResult:
    """Reverse a mapping JSON file and optionally save it to *output_path*."""
    try:
        errors = validate_mapping_input(path)
        if errors:
            raise ValueError("; ".join(errors))

        if output_path and _is_dir_like_path(output_path):
            raise ValueError(f"输出路径不能是目录: {output_path}")

        from sushibee.utils.file_naming import load_mapping, reverse_mapping

        mapping = load_mapping(path)
        reversed_map = reverse_mapping(mapping)
        dumped = json.dumps(reversed_map, indent=2, ensure_ascii=False)

        if output_path:
            os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
            with open(output_path, "w", encoding="utf-8") as fh:
                fh.write(dumped + "\n")
            text = f"✓ 反转映射已保存: {output_path}\n\n{dumped}"
            msg = f"反转映射已保存: {output_path}"
        else:
            text = dumped
            msg = "反转映射(未保存)"

        return WorkerResult(
            success=True,
            message=msg,
            data={"reversed": reversed_map, "text": text},
        )
    except Exception as exc:
        return WorkerResult(
            success=False,
            message=str(exc),
            data={"text": f"✗ 错误: {exc}"},
            error=traceback.format_exc(),
        )


# ── QThread Worker wrappers ────────────────────────────────────────────────

if HAS_PYQT6:

    class _BaseWorker(QThread):
        """Base QThread worker with cooperative cancellation support."""

        def __init__(self, parent=None):
            super().__init__(parent)
            self._cancel_event = threading.Event()

        def cancel(self) -> None:
            """Request cooperative cancellation of this worker."""
            self._cancel_event.set()
            self.requestInterruption()

        def is_cancelled(self) -> bool:
            """Return True if cancellation was requested."""
            return self._cancel_event.is_set() or self.isInterruptionRequested()


    class CalcWorker(_BaseWorker):
        """Run a single-episode shift calculation in a background thread."""

        progress = pyqtSignal(str)
        finished_signal = pyqtSignal(WorkerResult)

        def __init__(
            self,
            src_path: Union[str, Sequence[str]],
            dst_path: str,
            output_path: str,
            sample_rate: int = 12000,
            probe_interval: float = 0.5,
            timeout: int = 900,
            window: int = 30,
            max_window: int = 60,
            channels: str = "mono",
            parent=None,
        ):
            super().__init__(parent)
            self.src_path = src_path
            self.dst_path = dst_path
            self.output_path = output_path
            self.sample_rate = sample_rate
            self.probe_interval = probe_interval
            self.timeout = timeout
            self.window = window
            self.max_window = max_window
            self.channels = channels

        def run(self) -> None:
            result = run_calc_task(
                src_path=self.src_path,
                dst_path=self.dst_path,
                output_path=self.output_path,
                sample_rate=self.sample_rate,
                probe_interval=self.probe_interval,
                timeout=self.timeout,
                window=self.window,
                max_window=self.max_window,
                channels=self.channels,
                progress_cb=self.progress.emit,
                is_cancelled=self.is_cancelled,
            )
            self.finished_signal.emit(result)


    class CalcBatchWorker(_BaseWorker):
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
            probe_interval: float = 0.5,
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
            self.probe_interval = probe_interval
            self.timeout = timeout

        def run(self) -> None:
            result = run_calc_batch_task(
                src_dir=self.src_dir,
                dst_dir=self.dst_dir,
                output_dir=self.output_dir,
                mapping_path=self.mapping_path,
                workers=self.workers,
                retries=self.retries,
                sample_rate=self.sample_rate,
                probe_interval=self.probe_interval,
                timeout=self.timeout,
                progress_cb=self.progress.emit,
                log_cb=self.log.emit,
                is_cancelled=self.is_cancelled,
            )
            self.finished_signal.emit(result)


    class ApplyWorker(_BaseWorker):
        """Apply a shift file to a single input file (or split audio parts)."""

        progress = pyqtSignal(str)
        finished_signal = pyqtSignal(WorkerResult)

        def __init__(
            self,
            input_path: Union[str, Sequence[str]],
            shift_path: str,
            output_path: str,
            time_offset: float = 0.0,
            target_duration: Optional[float] = None,
            audio_bitrate: str = "192k",
            parent=None,
        ):
            super().__init__(parent)
            self.input_path = input_path
            self.shift_path = shift_path
            self.output_path = output_path
            self.time_offset = time_offset
            self.target_duration = target_duration
            self.audio_bitrate = audio_bitrate

        def run(self) -> None:
            result = run_apply_task(
                input_path=self.input_path,
                shift_path=self.shift_path,
                output_path=self.output_path,
                time_offset=self.time_offset,
                target_duration=self.target_duration,
                audio_bitrate=self.audio_bitrate,
                progress_cb=self.progress.emit,
                is_cancelled=self.is_cancelled,
            )
            self.finished_signal.emit(result)


    class ApplyBatchWorker(_BaseWorker):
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
            result = run_apply_batch_task(
                input_dir=self.input_dir,
                shift_dir=self.shift_dir,
                output_dir=self.output_dir,
                file_type=self.file_type,
                workers=self.workers,
                retries=self.retries,
                mapping_path=self.mapping_path,
                progress_cb=self.progress.emit,
                log_cb=self.log.emit,
                is_cancelled=self.is_cancelled,
            )
            self.finished_signal.emit(result)


    class TranscodeWorker(_BaseWorker):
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
            result = run_transcode_task(
                input_path=self.input_path,
                output_path=self.output_path,
                sample_rate=self.sample_rate,
                channels=self.channels,
                progress_cb=self.progress.emit,
                is_cancelled=self.is_cancelled,
            )
            self.finished_signal.emit(result)

else:

    class _HeadlessWorkerStub:
        """Placeholder raising a clear ImportError when Qt threads are instantiated without PyQt6."""

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            raise ImportError(MISSING_PYQT6_MESSAGE)


    class CalcWorker(_HeadlessWorkerStub):
        pass


    class CalcBatchWorker(_HeadlessWorkerStub):
        pass


    class ApplyWorker(_HeadlessWorkerStub):
        pass


    class ApplyBatchWorker(_HeadlessWorkerStub):
        pass


    class TranscodeWorker(_HeadlessWorkerStub):
        pass
