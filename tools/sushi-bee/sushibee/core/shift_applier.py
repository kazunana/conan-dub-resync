"""
Shift applier: apply offset values to subtitles, audio, and video.

This module is the high-level orchestrator that:

  - For **subtitles** (.ass / .srt): delegates to ``ass_parser`` or ``srt_parser``
    for multi-segment non-linear shift application.
  - For **audio**      (.mp3, .m4a, .wav, .flac, .aac, .ogg, .wma):
      * Builds an exact target-timeline (B-side) plan from all shift segments.
      * Decodes input audio (including split-episode multi-part inputs) into a
        uniform PCM WAV (identical sample rate, channels, ``pcm_s16le``).
      * Extracts every kept audio slice via ``atrim`` + ``asetpts=PTS-STARTPTS``
        and generates silence gaps/padding via ``anullsrc``.
      * Concatenates all uniform PCM WAV chunks into one complete WAV, calibrates
        the tail length against ``target_duration`` (B-side exact duration) if
        provided, and runs a **single** final high-quality encode to the desired
        output format (``.m4a`` AAC, ``.mp3``, ``.wav``, ``.flac``, ``.ogg``).
  - For **video**      (.mp4, .mkv, .avi, ...):
      * Uses ``-itsoffset`` / ``-ss`` to shift the timeline.  Video shift
        is a uniform offset (uses the first segment's shift value).

The shift applier reads a sushi-bee shift file (via ``parse_shift_file``)
and applies it to the given input file(s).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import threading
import uuid
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple, Union

from sushibee.models.config import ShiftData, ShiftSegment, parse_shift_file
from sushibee.utils.ass_parser import apply_shift_to_ass
from sushibee.utils.srt_parser import apply_shift_to_srt

# ----------------------------------------------------------------------
# Constants
# ----------------------------------------------------------------------

AUDIO_EXTENSIONS = {".mp3", ".m4a", ".wav", ".flac", ".aac", ".ogg", ".wma"}
VIDEO_EXTENSIONS = {".mp4", ".mkv", ".avi", ".mov", ".flv", ".webm", ".ts"}
SUBTITLE_ASS_EXTENSIONS = {".ass", ".ssa"}
SUBTITLE_SRT_EXTENSIONS = {".srt", ".vtt"}
SUBTITLE_EXTENSIONS = SUBTITLE_ASS_EXTENSIONS | SUBTITLE_SRT_EXTENSIONS

MIN_CHUNK_DURATION = 1e-3  # 1 ms floor to avoid zero-length ffmpeg segments
DEFAULT_DECLICK_SEC = 0.004  # 4 ms micro-fade at spliced cut seams
DEFAULT_FALLBACK_MIN_GAP_SEC = 1.5  # minimum silence gap auto-upgraded to B-side fallback audio
DEFAULT_FALLBACK_FADE_SEC = 0.030  # 30 ms smooth cross-edge fade on fallback audio splices
DEFAULT_FFMPEG_TIMEOUT = 600  # 10 minutes per ffmpeg invocation
DEFAULT_FFPROBE_TIMEOUT = 30  # 30 seconds per ffprobe invocation


@dataclass
class ApplyResult:
    """Result of a shift application operation."""

    success: bool
    input_path: str
    output_path: str
    shift_file: str
    num_segments: int
    items_processed: int = 0    # subtitle lines / audio segments / etc.
    message: str = ""
    error: Optional[str] = None
    fallback_ranges: List[Tuple[float, float]] = field(default_factory=list)


@dataclass(frozen=True)
class TimelineAction:
    """A single ordered chunk on the destination (B-side) audio timeline.

    - ``kind == "silence"``: synthesize ``duration`` seconds of silence.
    - ``kind == "fallback"``: extract ``[dst_start, dst_end]`` from B-side fallback audio.
    - ``kind == "slice"``: extract ``[src_start, src_end]`` from the source WAV.
    """

    kind: str  # "silence" | "fallback" | "slice"
    dst_start: float
    dst_end: float
    src_start: float = 0.0
    src_end: float = 0.0
    shift: float = 0.0

    @property
    def duration(self) -> float:
        return max(0.0, self.dst_end - self.dst_start)


# ----------------------------------------------------------------------
# Pure timeline planning (deterministic, unit-testable)
# ----------------------------------------------------------------------

def _normalize_ranges(
    ranges: Optional[Sequence[Tuple[float, float]]],
    max_b: Optional[float] = None,
) -> List[Tuple[float, float]]:
    if not ranges:
        return []
    cleaned: List[Tuple[float, float]] = []
    for s, e in ranges:
        lo = max(0.0, float(s))
        hi = float(e) if max_b is None else min(float(e), max_b)
        if hi - lo > MIN_CHUNK_DURATION:
            cleaned.append((lo, hi))
    if not cleaned:
        return []
    cleaned.sort()
    merged: List[Tuple[float, float]] = [cleaned[0]]
    for lo, hi in cleaned[1:]:
        if lo <= merged[-1][1] + MIN_CHUNK_DURATION:
            merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
        else:
            merged.append((lo, hi))
    return merged


def _overlay_fallback_ranges(
    actions: Sequence[TimelineAction],
    fallback_ranges: Sequence[Tuple[float, float]],
) -> List[TimelineAction]:
    """Carve *fallback_ranges* out of *actions* and insert ``kind="fallback"`` chunks."""
    if not fallback_ranges:
        return list(actions)

    carved: List[TimelineAction] = []
    for act in actions:
        sub_lo = act.dst_start
        for fb_s, fb_e in fallback_ranges:
            if fb_e <= sub_lo + MIN_CHUNK_DURATION:
                continue
            if fb_s >= act.dst_end - MIN_CHUNK_DURATION:
                break
            # Left uncovered part before fb_s
            if fb_s > sub_lo + MIN_CHUNK_DURATION:
                left_end = min(fb_s, act.dst_end)
                if act.kind == "slice":
                    carved.append(
                        TimelineAction(
                            kind="slice",
                            dst_start=sub_lo,
                            dst_end=left_end,
                            src_start=sub_lo - act.shift,
                            src_end=left_end - act.shift,
                            shift=act.shift,
                        )
                    )
                else:
                    carved.append(TimelineAction(kind=act.kind, dst_start=sub_lo, dst_end=left_end))
            # Covered overlap becomes fallback
            ov_s = max(sub_lo, fb_s)
            ov_e = min(act.dst_end, fb_e)
            if ov_e - ov_s > MIN_CHUNK_DURATION:
                carved.append(TimelineAction(kind="fallback", dst_start=ov_s, dst_end=ov_e))
            sub_lo = max(sub_lo, ov_e)
            if sub_lo >= act.dst_end - MIN_CHUNK_DURATION:
                break
        # Remaining tail of act after last overlapping fallback range
        if act.dst_end - sub_lo > MIN_CHUNK_DURATION:
            if act.kind == "slice":
                carved.append(
                    TimelineAction(
                        kind="slice",
                        dst_start=sub_lo,
                        dst_end=act.dst_end,
                        src_start=sub_lo - act.shift,
                        src_end=act.dst_end - act.shift,
                        shift=act.shift,
                    )
                )
            else:
                carved.append(TimelineAction(kind=act.kind, dst_start=sub_lo, dst_end=act.dst_end))

    # Merge adjacent identical non-slice chunks
    merged: List[TimelineAction] = []
    for act in carved:
        if (
            merged
            and act.kind in ("silence", "fallback")
            and merged[-1].kind == act.kind
            and abs(merged[-1].dst_end - act.dst_start) <= MIN_CHUNK_DURATION * 2
        ):
            merged[-1] = TimelineAction(kind=act.kind, dst_start=merged[-1].dst_start, dst_end=act.dst_end)
        else:
            merged.append(act)
    return merged


def plan_audio_timeline(
    segments: Sequence[ShiftSegment],
    src_duration: float,
    target_duration: Optional[float] = None,
    fallback_ranges: Optional[Sequence[Tuple[float, float]]] = None,
) -> List[TimelineAction]:
    """Convert multi-segment shift definitions into a contiguous B-side timeline.

    Each segment ``(start, end, shift)`` specifies that source time ``t_A`` maps
    to destination time ``t_B = t_A + shift``.  This planner resolves:
      - Leading negative shifts (clamped at ``t_B = 0``, trimming source head)
      - Leading positive shifts (synthesizing ``anullsrc`` silence at head)
      - Segment cut overlaps when ``shift_{i+1} < shift_i`` (trimming the end of
        segment ``i`` so segment ``i+1`` lands at its exact ``s_{i+1} + d_{i+1}``)
      - Segment expansion gaps when ``shift_{i+1} > shift_i`` (inserting
        ``anullsrc`` silence so segment ``i+1`` lands at ``s_{i+1} + d_{i+1}``)
      - Source tail after the final segment (continuing with the final shift)
      - Exact calibration to ``target_duration`` (tail pad or trim) when given.
    """
    if src_duration <= 0 or not segments:
        if target_duration is not None and target_duration > MIN_CHUNK_DURATION:
            return [TimelineAction(kind="silence", dst_start=0.0, dst_end=target_duration)]
        return []

    ordered = sorted(segments, key=lambda s: (s.start, s.end))
    n = len(ordered)

    # 1. Build raw source/destination spans covering [0, src_duration],
    #    coalescing adjacent spans with identical shift to avoid artificial seams.
    raw_spans: List[Tuple[float, float, float]] = []  # (raw_dst_s, raw_dst_e, shift)
    for i, seg in enumerate(ordered):
        src_s = 0.0 if i == 0 else seg.start
        src_e = ordered[i + 1].start if i < n - 1 else src_duration
        src_e = min(src_e, src_duration)
        if src_e <= src_s:
            continue
        raw_dst_s = src_s + seg.shift
        raw_dst_e = src_e + seg.shift
        if (
            raw_spans
            and abs(raw_spans[-1][2] - seg.shift) <= 1e-6
            and abs(raw_spans[-1][1] - raw_dst_s) <= 1e-6
        ):
            prev_s, _, prev_shift = raw_spans[-1]
            raw_spans[-1] = (prev_s, raw_dst_e, prev_shift)
        else:
            raw_spans.append((raw_dst_s, raw_dst_e, seg.shift))

    # 2. Backward pass: clamp each segment's dst_end so later segments are never
    #    pushed off their target timestamp when shift jumps negatively.
    resolved_rev: List[Tuple[float, float, float]] = []
    future_min_start = float("inf")
    for raw_dst_s, raw_dst_e, shift in reversed(raw_spans):
        eff_dst_e = min(raw_dst_e, future_min_start)
        eff_dst_s = max(0.0, raw_dst_s)
        if eff_dst_e > eff_dst_s + MIN_CHUNK_DURATION:
            resolved_rev.append((eff_dst_s, eff_dst_e, shift))
            future_min_start = min(future_min_start, eff_dst_s)

    resolved = list(reversed(resolved_rev))

    # 3. Forward pass: emit contiguous silence + source-slice actions on timeline B.
    actions: List[TimelineAction] = []
    cursor_b = 0.0
    max_b = target_duration if (target_duration is not None and target_duration > 0) else None

    for eff_dst_s, eff_dst_e, shift in resolved:
        if max_b is not None:
            if eff_dst_s >= max_b - MIN_CHUNK_DURATION:
                break
            eff_dst_e = min(eff_dst_e, max_b)

        if eff_dst_s > cursor_b + MIN_CHUNK_DURATION:
            actions.append(
                TimelineAction(kind="silence", dst_start=cursor_b, dst_end=eff_dst_s)
            )
            cursor_b = eff_dst_s

        seg_dst_s = max(eff_dst_s, cursor_b)
        if eff_dst_e <= seg_dst_s + MIN_CHUNK_DURATION:
            continue

        src_s = seg_dst_s - shift
        src_e = eff_dst_e - shift

        if src_s < 0.0:
            pad = -src_s
            if max_b is not None:
                pad = min(pad, max(0.0, max_b - cursor_b))
            if pad > MIN_CHUNK_DURATION:
                actions.append(
                    TimelineAction(kind="silence", dst_start=cursor_b, dst_end=cursor_b + pad)
                )
                cursor_b += pad
            src_s = 0.0

        src_e = min(src_e, src_duration)
        if max_b is not None:
            allowed_dur = max(0.0, max_b - cursor_b)
            src_e = min(src_e, src_s + allowed_dur)

        dur = src_e - src_s
        if dur > MIN_CHUNK_DURATION:
            actions.append(
                TimelineAction(
                    kind="slice",
                    dst_start=cursor_b,
                    dst_end=cursor_b + dur,
                    src_start=src_s,
                    src_end=src_e,
                    shift=shift,
                )
            )
            cursor_b += dur

    # 4. Calibrate tail to exact target_duration if requested.
    if max_b is not None and cursor_b < max_b - MIN_CHUNK_DURATION:
        actions.append(
            TimelineAction(kind="silence", dst_start=cursor_b, dst_end=max_b)
        )

    # 5. Merge consecutive silence chunks (if any) for cleaner ffmpeg concat.
    merged_actions: List[TimelineAction] = []
    for act in actions:
        if (
            merged_actions
            and act.kind == "silence"
            and merged_actions[-1].kind == "silence"
            and abs(merged_actions[-1].dst_end - act.dst_start) <= MIN_CHUNK_DURATION
        ):
            merged_actions[-1] = TimelineAction(
                kind="silence",
                dst_start=merged_actions[-1].dst_start,
                dst_end=act.dst_end,
            )
        else:
            merged_actions.append(act)

    norm_fb = _normalize_ranges(fallback_ranges, max_b=max_b)
    if norm_fb:
        merged_actions = _overlay_fallback_ranges(merged_actions, norm_fb)

    return merged_actions


# ----------------------------------------------------------------------
# Public API
# ----------------------------------------------------------------------

def apply_shift(
    input_path: Union[str, os.PathLike, Sequence[Union[str, os.PathLike]]],
    shift_file: str,
    output_path: str,
    time_offset: float = 0.0,
    ffmpeg_path: str = "ffmpeg",
    ffprobe_path: str = "ffprobe",
    target_duration: Optional[float] = None,
    sample_rate: Optional[int] = None,
    channels: Optional[int] = None,
    audio_bitrate: str = "192k",
    declick_sec: float = DEFAULT_DECLICK_SEC,
    file_type: Optional[str] = None,
    fallback_audio_path: Optional[Union[str, os.PathLike]] = None,
    fallback_min_gap_sec: float = DEFAULT_FALLBACK_MIN_GAP_SEC,
    fallback_fade_sec: float = DEFAULT_FALLBACK_FADE_SEC,
    fallback_ranges: Optional[Sequence[Tuple[float, float]]] = None,
) -> ApplyResult:
    """Apply a shift file to an input file (subtitle, audio, or video).

    The file type is determined by *file_type* when provided, otherwise by
    the extension of *input_path*.
    For split-episode audio merging, *input_path* may also be a sequence of
    audio paths (e.g. ``[A11_tw.mp3, A12_tw.mp3]``) which are concatenated in
    uniform PCM WAV before applying the multi-segment shift.

    Parameters:
        input_path: path (or sequence of audio paths) to the input file(s).
        shift_file: path to the sushi-bee shift file.
        output_path: path for the output file.
        time_offset: additional time offset (for split-episode subtitle merging).
        ffmpeg_path: path to the ffmpeg binary (for audio/video).
        ffprobe_path: path to the ffprobe binary (for audio/video duration).
        target_duration: optional exact B-side target duration (seconds) for
            audio tail pad/trim calibration.  Falls back to ``shift_data.dst_duration``
            when present in the shift file metadata.
        sample_rate: optional output PCM/audio sample rate (defaults to source rate).
        channels: optional output channel count (defaults to source channels).
        audio_bitrate: target bitrate for lossy audio encoding (default ``"192k"``).
        declick_sec: micro-fade duration in seconds at internal cut seams.
        file_type: optional explicit file type override
            (``"ass"``, ``"ssa"``, ``"srt"``, ``"vtt"``, ``"audio"``, ``"video"``).

    Returns:
        ApplyResult with details of the operation.
    """
    shift_file_str = os.fspath(shift_file)
    output_path_str = os.fspath(output_path)
    shift_data = parse_shift_file(shift_file_str)
    norm_type = file_type.lower().strip() if file_type is not None else None

    if isinstance(input_path, (list, tuple)):
        if not input_path:
            return ApplyResult(
                success=False,
                input_path="",
                output_path=output_path_str,
                shift_file=shift_file_str,
                num_segments=len(shift_data),
                error="Empty input_path list",
            )
        paths = [os.fspath(p) for p in input_path]
        if any(not p for p in paths):
            return ApplyResult(
                success=False,
                input_path=str(paths[0]),
                output_path=output_path_str,
                shift_file=shift_file_str,
                num_segments=len(shift_data),
                error="Empty path element in input_path list",
            )
        if norm_type is not None:
            is_audio = norm_type == "audio"
        else:
            bad_ext = next(
                (
                    os.path.splitext(p)[1].lower()
                    for p in paths
                    if os.path.splitext(p)[1].lower() not in AUDIO_EXTENSIONS
                ),
                None,
            )
            is_audio = bad_ext is None
        if is_audio:
            return _apply_to_audio(
                paths,
                shift_data,
                output_path_str,
                ffmpeg_path,
                ffprobe_path,
                shift_file_str,
                target_duration=target_duration,
                sample_rate=sample_rate,
                channels=channels,
                audio_bitrate=audio_bitrate,
                declick_sec=declick_sec,
                fallback_audio_path=os.fspath(fallback_audio_path) if fallback_audio_path else None,
                fallback_min_gap_sec=fallback_min_gap_sec,
                fallback_fade_sec=fallback_fade_sec,
                fallback_ranges=fallback_ranges,
            )
        first_ext = norm_type or os.path.splitext(paths[0])[1].lower()
        return ApplyResult(
            success=False,
            input_path=paths[0],
            output_path=output_path_str,
            shift_file=shift_file_str,
            num_segments=len(shift_data),
            error=f"Multi-file input is only supported for audio, got: {first_ext}",
        )

    input_path_str = os.fspath(input_path)
    ext = os.path.splitext(input_path_str)[1].lower()

    if norm_type is not None:
        if norm_type in ("ass", "ssa"):
            dispatch = "ass"
        elif norm_type in ("srt", "vtt"):
            dispatch = "srt"
        elif norm_type == "audio":
            dispatch = "audio"
        elif norm_type == "video":
            dispatch = "video"
        else:
            return ApplyResult(
                success=False,
                input_path=input_path_str,
                output_path=output_path_str,
                shift_file=shift_file_str,
                num_segments=len(shift_data),
                error=f"Unsupported file_type: {file_type}",
            )
    else:
        if ext in SUBTITLE_ASS_EXTENSIONS:
            dispatch = "ass"
        elif ext in SUBTITLE_SRT_EXTENSIONS:
            dispatch = "srt"
        elif ext in AUDIO_EXTENSIONS:
            dispatch = "audio"
        elif ext in VIDEO_EXTENSIONS:
            dispatch = "video"
        else:
            return ApplyResult(
                success=False,
                input_path=input_path_str,
                output_path=output_path_str,
                shift_file=shift_file_str,
                num_segments=len(shift_data),
                error=f"Unsupported file extension: {ext}",
            )

    if dispatch == "ass":
        return _apply_to_ass(input_path_str, shift_data, output_path_str, time_offset, shift_file_str)
    elif dispatch == "srt":
        return _apply_to_srt(input_path_str, shift_data, output_path_str, time_offset, shift_file_str)
    elif dispatch == "audio":
        return _apply_to_audio(
            [input_path_str],
            shift_data,
            output_path_str,
            ffmpeg_path,
            ffprobe_path,
            shift_file_str,
            target_duration=target_duration,
            sample_rate=sample_rate,
            channels=channels,
            audio_bitrate=audio_bitrate,
            declick_sec=declick_sec,
            fallback_audio_path=os.fspath(fallback_audio_path) if fallback_audio_path else None,
            fallback_min_gap_sec=fallback_min_gap_sec,
            fallback_fade_sec=fallback_fade_sec,
            fallback_ranges=fallback_ranges,
        )
    else:
        return _apply_to_video(input_path_str, shift_data, output_path_str, ffmpeg_path, shift_file_str)


# ----------------------------------------------------------------------
# Subtitle handlers
# ----------------------------------------------------------------------

def _apply_to_ass(
    input_path: str,
    shift_data: ShiftData,
    output_path: str,
    time_offset: float,
    shift_file: str,
) -> ApplyResult:
    """Apply shift to an ASS subtitle file."""
    try:
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        count = apply_shift_to_ass(input_path, shift_data, output_path, time_offset)
        return ApplyResult(
            success=True,
            input_path=input_path,
            output_path=output_path,
            shift_file=shift_file,
            num_segments=len(shift_data),
            items_processed=count,
            message=f"Shifted {count} ASS events",
        )
    except Exception as exc:
        return ApplyResult(
            success=False,
            input_path=input_path,
            output_path=output_path,
            shift_file=shift_file,
            num_segments=len(shift_data),
            error=str(exc),
        )


def _apply_to_srt(
    input_path: str,
    shift_data: ShiftData,
    output_path: str,
    time_offset: float,
    shift_file: str,
) -> ApplyResult:
    """Apply shift to an SRT subtitle file."""
    try:
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        count = apply_shift_to_srt(input_path, shift_data, output_path, time_offset)
        return ApplyResult(
            success=True,
            input_path=input_path,
            output_path=output_path,
            shift_file=shift_file,
            num_segments=len(shift_data),
            items_processed=count,
            message=f"Shifted {count} SRT entries",
        )
    except Exception as exc:
        return ApplyResult(
            success=False,
            input_path=input_path,
            output_path=output_path,
            shift_file=shift_file,
            num_segments=len(shift_data),
            error=str(exc),
        )


# ----------------------------------------------------------------------
# Audio handler (unified PCM WAV pipeline)
# ----------------------------------------------------------------------

def _run_ffmpeg_cmd(
    cmd: List[str],
    *,
    timeout: int = DEFAULT_FFMPEG_TIMEOUT,
) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=True,
        timeout=timeout,
    )


def _atomic_tmp_output(output_path: str) -> str:
    out_abs = os.path.abspath(output_path)
    out_dir = os.path.dirname(out_abs)
    os.makedirs(out_dir, exist_ok=True)
    ext = os.path.splitext(out_abs)[1] or ".out"
    return os.path.join(
        out_dir,
        f".sushibee_tmp_{os.getpid()}_{threading.get_ident()}_{uuid.uuid4().hex[:8]}{ext}",
    )


def _unlink_quietly(path: str) -> None:
    if path and os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass


def _channel_layout_arg(channels: int) -> str:
    if channels == 1:
        return "mono"
    if channels == 2:
        return "stereo"
    return f"{channels}c"


def _encode_args_for_output(output_path: str, audio_bitrate: str) -> List[str]:
    ext = os.path.splitext(output_path)[1].lower()
    if ext in (".m4a", ".mp4"):
        return ["-c:a", "aac", "-b:a", audio_bitrate, "-movflags", "+faststart"]
    if ext == ".aac":
        return ["-c:a", "aac", "-b:a", audio_bitrate]
    if ext == ".mp3":
        return ["-c:a", "libmp3lame", "-b:a", audio_bitrate]
    if ext == ".wav":
        return ["-c:a", "pcm_s16le"]
    if ext == ".flac":
        return ["-c:a", "flac"]
    if ext == ".ogg":
        return ["-c:a", "libvorbis", "-b:a", audio_bitrate]
    return ["-b:a", audio_bitrate]


def _write_concat_list(list_path: str, wav_paths: Sequence[str]) -> None:
    with open(list_path, "w", encoding="utf-8") as fh:
        for wp in wav_paths:
            escaped = os.path.abspath(wp).replace("'", r"'\''")
            fh.write(f"file '{escaped}'\n")


def _synthesize_silence_wav(
    output_wav: str,
    duration: float,
    sample_rate: int,
    channels: int,
    ffmpeg_path: str,
) -> None:
    cl = _channel_layout_arg(channels)
    cmd = [
        ffmpeg_path, "-y", "-v", "error",
        "-f", "lavfi",
        "-i", f"anullsrc=r={sample_rate}:cl={cl}",
        "-t", f"{duration:.6f}",
        "-ac", str(channels),
        "-ar", str(sample_rate),
        "-c:a", "pcm_s16le",
        output_wav,
    ]
    _run_ffmpeg_cmd(cmd)


def _estimate_active_rms_wav(wav_path: str) -> float:
    """Estimate active RMS amplitude of a 16-bit PCM WAV (fast decimated read)."""
    import struct
    import wave

    try:
        with wave.open(wav_path, "rb") as wf:
            n_frames = wf.getnframes()
            n_ch = wf.getnchannels()
            sw = wf.getsampwidth()
            if sw != 2 or n_frames <= 0:
                return 0.0
            # Sample up to 20 windows of 0.5s evenly across the file for speed
            sr = wf.getframerate() or 48000
            win_frames = min(n_frames, max(1, int(0.5 * sr)))
            n_probes = min(20, max(1, n_frames // max(win_frames, 1)))
            step = max(1, (n_frames - win_frames) // max(1, n_probes - 1)) if n_probes > 1 else 0
            rms_vals: List[float] = []
            for k in range(n_probes):
                pos = min(n_frames - win_frames, k * step)
                wf.setpos(pos)
                raw = wf.readframes(win_frames)
                if not raw:
                    continue
                samples = struct.unpack(f"<{len(raw) // 2}h", raw)
                if not samples:
                    continue
                mean_sq = sum(s * s for s in samples[:: max(1, n_ch * 4)]) / max(1, len(samples[:: max(1, n_ch * 4)]))
                rms = (mean_sq ** 0.5) / 32768.0
                if rms > 0.005:
                    rms_vals.append(rms)
            if not rms_vals:
                return 0.0
            rms_vals.sort()
            return rms_vals[len(rms_vals) // 2]
    except Exception:
        return 0.0


def _apply_to_audio(
    input_paths: Sequence[str],
    shift_data: ShiftData,
    output_path: str,
    ffmpeg_path: str,
    ffprobe_path: str,
    shift_file: str,
    *,
    target_duration: Optional[float] = None,
    sample_rate: Optional[int] = None,
    channels: Optional[int] = None,
    audio_bitrate: str = "192k",
    declick_sec: float = DEFAULT_DECLICK_SEC,
    fallback_audio_path: Optional[str] = None,
    fallback_min_gap_sec: float = DEFAULT_FALLBACK_MIN_GAP_SEC,
    fallback_fade_sec: float = DEFAULT_FALLBACK_FADE_SEC,
    fallback_ranges: Optional[Sequence[Tuple[float, float]]] = None,
) -> ApplyResult:
    """Apply single- or multi-segment shift via a uniform PCM WAV pipeline.

    All source slices and silence gaps are decoded/synthesized to identical
    ``(sample_rate, channels, pcm_s16le)`` WAV files, concatenated cleanly,
    calibrated to ``target_duration`` (B-side duration) when specified, and
    encoded once into *output_path*.
    """
    primary_input = input_paths[0]
    temp_dir = tempfile.mkdtemp(prefix="sushibee_audio_")

    try:
        for p in input_paths:
            if not os.path.exists(p):
                raise FileNotFoundError(f"Audio input not found: {p}")

        if sample_rate is not None and sample_rate <= 0:
            raise ValueError(f"sample_rate must be > 0 (got {sample_rate})")
        if channels is not None and channels <= 0:
            raise ValueError(f"channels must be > 0 (got {channels})")

        # 1. Determine uniform PCM parameters (default to source properties).
        probed_sr, probed_ch = _probe_audio_stream_params(primary_input, ffprobe_path)
        out_sr = sample_rate or probed_sr or 48000
        out_ch = channels or probed_ch or 2

        # 2. Decode input(s) to a single uniform PCM WAV for sample-accurate atrim.
        if len(input_paths) == 1:
            source_wav = os.path.join(temp_dir, "source.wav")
            _run_ffmpeg_cmd([
                ffmpeg_path, "-y", "-v", "error",
                "-i", primary_input,
                "-vn",
                "-ac", str(out_ch),
                "-ar", str(out_sr),
                "-c:a", "pcm_s16le",
                source_wav,
            ])
        else:
            part_wavs: List[str] = []
            for idx, p in enumerate(input_paths):
                part_wav = os.path.join(temp_dir, f"part_{idx:03d}.wav")
                _run_ffmpeg_cmd([
                    ffmpeg_path, "-y", "-v", "error",
                    "-i", p,
                    "-vn",
                    "-ac", str(out_ch),
                    "-ar", str(out_sr),
                    "-c:a", "pcm_s16le",
                    part_wav,
                ])
                part_wavs.append(part_wav)

            parts_list = os.path.join(temp_dir, "parts_concat.txt")
            _write_concat_list(parts_list, part_wavs)
            source_wav = os.path.join(temp_dir, "source_merged.wav")
            _run_ffmpeg_cmd([
                ffmpeg_path, "-y", "-v", "error",
                "-f", "concat", "-safe", "0",
                "-i", parts_list,
                "-c", "copy",
                source_wav,
            ])

        src_duration = _get_duration(source_wav, ffprobe_path)
        if not src_duration or src_duration <= 0:
            raise RuntimeError(f"Could not determine duration of decoded audio: {primary_input}")

        # 3. Plan destination timeline actions.
        effective_target: Optional[float] = (
            target_duration if target_duration is not None else shift_data.dst_duration
        )
        if effective_target is not None and effective_target <= 0:
            effective_target = None

        eff_fb_ranges = (
            list(fallback_ranges) if fallback_ranges is not None else list(shift_data.fallback_ranges)
        )
        actions = plan_audio_timeline(
            shift_data.segments,
            src_duration=src_duration,
            target_duration=effective_target,
            fallback_ranges=eff_fb_ranges,
        )
        if not actions:
            fallback_dur = effective_target if effective_target else 0.05
            actions = [TimelineAction(kind="silence", dst_start=0.0, dst_end=fallback_dur)]

        # Auto-upgrade silence gaps >= fallback_min_gap_sec to B-side fallback audio when available.
        has_fallback_source = bool(fallback_audio_path and os.path.exists(fallback_audio_path))
        if has_fallback_source and fallback_min_gap_sec > 0:
            upgraded: List[TimelineAction] = []
            for act in actions:
                if act.kind == "silence" and act.duration >= fallback_min_gap_sec:
                    upgraded.append(
                        TimelineAction(kind="fallback", dst_start=act.dst_start, dst_end=act.dst_end)
                    )
                else:
                    upgraded.append(act)
            actions = upgraded

        # Decode B-side fallback WAV once if needed, plus gentle loudness matching.
        fallback_wav: Optional[str] = None
        fallback_wav_dur: float = 0.0
        fallback_gain: float = 1.0
        if has_fallback_source and any(a.kind == "fallback" for a in actions):
            assert fallback_audio_path is not None
            fallback_wav = os.path.join(temp_dir, "fallback_b.wav")
            _run_ffmpeg_cmd([
                ffmpeg_path, "-y", "-v", "error",
                "-i", fallback_audio_path,
                "-vn",
                "-ac", str(out_ch),
                "-ar", str(out_sr),
                "-c:a", "pcm_s16le",
                fallback_wav,
            ])
            fallback_wav_dur = _get_duration(fallback_wav, ffprobe_path) or 0.0
            src_rms = _estimate_active_rms_wav(source_wav)
            fb_rms = _estimate_active_rms_wav(fallback_wav)
            if src_rms > 0.005 and fb_rms > 0.005:
                fallback_gain = max(0.55, min(1.80, src_rms / fb_rms))

        # 4. Render every action to a uniform PCM WAV chunk.
        chunk_wavs: List[str] = []
        slices_rendered = 0
        rendered_fallback_ranges: List[Tuple[float, float]] = []
        multi_action = len(actions) > 1

        for idx, act in enumerate(actions):
            chunk_wav = os.path.join(temp_dir, f"chunk_{idx:04d}.wav")
            if act.kind == "silence" or (act.kind == "fallback" and (fallback_wav is None or fallback_wav_dur <= 0)):
                _synthesize_silence_wav(chunk_wav, act.duration, out_sr, out_ch, ffmpeg_path)
            elif act.kind == "fallback":
                assert fallback_wav is not None
                fb_s = max(0.0, min(act.dst_start, fallback_wav_dur))
                fb_e = max(fb_s, min(act.dst_end, fallback_wav_dur))
                fb_avail = fb_e - fb_s
                if fb_avail <= MIN_CHUNK_DURATION:
                    _synthesize_silence_wav(chunk_wav, act.duration, out_sr, out_ch, ffmpeg_path)
                else:
                    pre_seek = max(0.0, fb_s - 0.1)
                    rel_start = fb_s - pre_seek
                    rel_end = fb_e - pre_seek
                    fade = max(0.0, min(fallback_fade_sec, fb_avail / 4.0))
                    filters = [
                        f"atrim=start={rel_start:.6f}:end={rel_end:.6f}",
                        "asetpts=PTS-STARTPTS",
                    ]
                    if abs(fallback_gain - 1.0) > 0.05:
                        filters.append(f"volume={fallback_gain:.4f}")
                    if multi_action and fade > 0.001:
                        if idx > 0:
                            filters.append(f"afade=t=in:st=0:d={fade:.6f}")
                        if idx < len(actions) - 1:
                            filters.append(f"afade=t=out:st={max(0.0, fb_avail - fade):.6f}:d={fade:.6f}")
                    # Pad any missing tail milliseconds if B-side WAV was slightly shorter than target_duration
                    missing_tail = act.duration - fb_avail
                    if missing_tail > MIN_CHUNK_DURATION:
                        filters.append(f"apad=pad_dur={missing_tail:.6f}")
                        filters.append(f"atrim=start=0:end={act.duration:.6f}")
                    _run_ffmpeg_cmd([
                        ffmpeg_path, "-y", "-v", "error",
                        "-ss", f"{pre_seek:.6f}",
                        "-i", fallback_wav,
                        "-af", ",".join(filters),
                        "-ac", str(out_ch),
                        "-ar", str(out_sr),
                        "-c:a", "pcm_s16le",
                        chunk_wav,
                    ])
                    rendered_fallback_ranges.append((round(act.dst_start, 3), round(act.dst_end, 3)))
            else:
                # Fast pre-seek on PCM WAV + sample-accurate atrim + asetpts.
                pre_seek = max(0.0, act.src_start - 0.1)
                rel_start = act.src_start - pre_seek
                rel_end = act.src_end - pre_seek
                dur = act.src_end - act.src_start

                filters = [
                    f"atrim=start={rel_start:.6f}:end={rel_end:.6f}",
                    "asetpts=PTS-STARTPTS",
                ]
                # Micro-fade only at internal spliced cut boundaries to prevent clicks.
                if multi_action and declick_sec > 0 and dur > declick_sec * 4:
                    fade_in = idx > 0
                    fade_out = idx < len(actions) - 1
                    if fade_in:
                        filters.append(f"afade=t=in:st=0:d={declick_sec:.6f}")
                    if fade_out:
                        fade_st = max(0.0, dur - declick_sec)
                        filters.append(f"afade=t=out:st={fade_st:.6f}:d={declick_sec:.6f}")

                cmd = [
                    ffmpeg_path, "-y", "-v", "error",
                    "-ss", f"{pre_seek:.6f}",
                    "-i", source_wav,
                    "-af", ",".join(filters),
                    "-ac", str(out_ch),
                    "-ar", str(out_sr),
                    "-c:a", "pcm_s16le",
                    chunk_wav,
                ]
                _run_ffmpeg_cmd(cmd)
                slices_rendered += 1

            chunk_wavs.append(chunk_wav)

        # 5. Concat all uniform PCM WAV chunks into one merged WAV.
        if len(chunk_wavs) == 1:
            merged_wav = chunk_wavs[0]
        else:
            concat_list_path = os.path.join(temp_dir, "concat_list.txt")
            _write_concat_list(concat_list_path, chunk_wavs)
            merged_wav = os.path.join(temp_dir, "merged.wav")
            _run_ffmpeg_cmd([
                ffmpeg_path, "-y", "-v", "error",
                "-f", "concat", "-safe", "0",
                "-i", concat_list_path,
                "-c", "copy",
                merged_wav,
            ])

        # 6. Final tail calibration against exact B-side target_duration (if provided).
        final_wav = merged_wav
        if effective_target is not None:
            merged_dur = _get_duration(merged_wav, ffprobe_path) or 0.0
            diff = effective_target - merged_dur
            if diff > 0.002:
                pad_wav = os.path.join(temp_dir, "tail_pad.wav")
                _synthesize_silence_wav(pad_wav, diff, out_sr, out_ch, ffmpeg_path)
                cal_list = os.path.join(temp_dir, "cal_concat.txt")
                _write_concat_list(cal_list, [merged_wav, pad_wav])
                final_wav = os.path.join(temp_dir, "calibrated.wav")
                _run_ffmpeg_cmd([
                    ffmpeg_path, "-y", "-v", "error",
                    "-f", "concat", "-safe", "0",
                    "-i", cal_list,
                    "-c", "copy",
                    final_wav,
                ])
            elif diff < -0.002:
                final_wav = os.path.join(temp_dir, "calibrated.wav")
                _run_ffmpeg_cmd([
                    ffmpeg_path, "-y", "-v", "error",
                    "-i", merged_wav,
                    "-af", f"atrim=start=0:end={effective_target:.6f},asetpts=PTS-STARTPTS",
                    "-ac", str(out_ch),
                    "-ar", str(out_sr),
                    "-c:a", "pcm_s16le",
                    final_wav,
                ])

        # 7. Single final high-quality encode to output_path (atomic via temp file).
        out_ext = os.path.splitext(output_path)[1].lower()
        tmp_out = _atomic_tmp_output(output_path)
        try:
            if out_ext == ".wav":
                shutil.copy2(final_wav, tmp_out)
            else:
                encode_args = _encode_args_for_output(output_path, audio_bitrate)
                _run_ffmpeg_cmd([
                    ffmpeg_path, "-y", "-v", "error",
                    "-i", final_wav,
                    "-ac", str(out_ch),
                    "-ar", str(out_sr),
                    *encode_args,
                    tmp_out,
                ])
            os.replace(tmp_out, output_path)
        except Exception:
            _unlink_quietly(tmp_out)
            raise

        fb_note = (
            f", fallback B-jp={len(rendered_fallback_ranges)} span(s) "
            f"({sum(e - s for s, e in rendered_fallback_ranges):.1f}s)"
            if rendered_fallback_ranges
            else ""
        )
        return ApplyResult(
            success=True,
            input_path=primary_input,
            output_path=output_path,
            shift_file=shift_file,
            num_segments=len(shift_data),
            items_processed=max(1, slices_rendered),
            message=(
                f"Applied {len(shift_data)} shift segment(s) via uniform PCM WAV "
                f"({len(actions)} timeline chunk(s), {out_sr}Hz/{out_ch}ch{fb_note})"
            ),
            fallback_ranges=rendered_fallback_ranges,
        )

    except subprocess.TimeoutExpired as exc:
        return ApplyResult(
            success=False,
            input_path=primary_input,
            output_path=output_path,
            shift_file=shift_file,
            num_segments=len(shift_data),
            error=f"ffmpeg timed out after {exc.timeout}s",
        )
    except subprocess.CalledProcessError as exc:
        err_msg = exc.stderr[:500] if exc.stderr else str(exc)
        return ApplyResult(
            success=False,
            input_path=primary_input,
            output_path=output_path,
            shift_file=shift_file,
            num_segments=len(shift_data),
            error=f"ffmpeg failed: {err_msg}",
        )
    except Exception as exc:
        return ApplyResult(
            success=False,
            input_path=primary_input,
            output_path=output_path,
            shift_file=shift_file,
            num_segments=len(shift_data),
            error=str(exc),
        )
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


# ----------------------------------------------------------------------
# Video handler
# ----------------------------------------------------------------------

def _apply_to_video(
    input_path: str,
    shift_data: ShiftData,
    output_path: str,
    ffmpeg_path: str,
    shift_file: str,
) -> ApplyResult:
    """Apply shift to a video file.

    Video shift uses the first segment's shift value as a uniform offset
    (non-linear video shifting is not practical without re-encoding every frame).

    Positive shift → add black/silence at the beginning (``-itsoffset``).
    Negative shift → trim from the start (``-ss``).
    """
    tmp_out = ""
    try:
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"Video input not found: {input_path}")

        tmp_out = _atomic_tmp_output(output_path)
        shift_val = shift_data.segments[0].shift if shift_data.segments else 0.0

        if shift_val == 0:
            cmd = [ffmpeg_path, "-y", "-v", "error", "-i", input_path, "-c", "copy", tmp_out]
            _run_ffmpeg_cmd(cmd)
            os.replace(tmp_out, output_path)
            return ApplyResult(
                success=True, input_path=input_path, output_path=output_path,
                shift_file=shift_file, num_segments=len(shift_data),
                message="No shift needed (shift=0), copied",
            )

        if shift_val > 0:
            cmd = [
                ffmpeg_path, "-y", "-v", "error",
                "-itsoffset", f"{shift_val:.3f}",
                "-i", input_path,
                "-c", "copy",
                tmp_out,
            ]
        else:
            trim_sec = abs(shift_val)
            cmd = [
                ffmpeg_path, "-y", "-v", "error",
                "-ss", f"{trim_sec:.3f}",
                "-i", input_path,
                "-c", "copy",
                tmp_out,
            ]

        _run_ffmpeg_cmd(cmd)
        os.replace(tmp_out, output_path)
        return ApplyResult(
            success=True, input_path=input_path, output_path=output_path,
            shift_file=shift_file, num_segments=len(shift_data),
            items_processed=1,
            message=f"Applied shift {shift_val:.3f}s to video",
        )

    except subprocess.TimeoutExpired as exc:
        _unlink_quietly(tmp_out)
        return ApplyResult(
            success=False,
            input_path=input_path,
            output_path=output_path,
            shift_file=shift_file,
            num_segments=len(shift_data),
            error=f"ffmpeg timed out after {exc.timeout}s",
        )
    except subprocess.CalledProcessError as exc:
        _unlink_quietly(tmp_out)
        err_text = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return ApplyResult(
            success=False,
            input_path=input_path,
            output_path=output_path,
            shift_file=shift_file,
            num_segments=len(shift_data),
            error=f"ffmpeg failed: {err_text[:500] if err_text else str(exc)}",
        )
    except Exception as exc:
        _unlink_quietly(tmp_out)
        return ApplyResult(
            success=False,
            input_path=input_path,
            output_path=output_path,
            shift_file=shift_file,
            num_segments=len(shift_data),
            error=str(exc),
        )


# ----------------------------------------------------------------------
# Helper functions
# ----------------------------------------------------------------------

def _get_duration(path: str, ffprobe_path: str) -> Optional[float]:
    """Get media duration in seconds via ffprobe."""
    try:
        result = subprocess.run(
            [ffprobe_path, "-v", "quiet",
             "-show_entries", "format=duration",
             "-of", "csv=p=0", path],
            capture_output=True, text=True, check=True,
            timeout=DEFAULT_FFPROBE_TIMEOUT,
        )
        raw = result.stdout.strip()
        if not raw or raw == "N/A":
            return None
        return float(raw)
    except Exception:
        return None


def _probe_audio_stream_params(
    path: str,
    ffprobe_path: str = "ffprobe",
) -> Tuple[int, int]:
    """Detect ``(sample_rate, channels)`` of the first audio stream via ffprobe."""
    sr = 48000
    ch = 2
    try:
        result = subprocess.run(
            [
                ffprobe_path, "-v", "quiet",
                "-select_streams", "a:0",
                "-show_entries", "stream=sample_rate,channels",
                "-of", "default=noprint_wrappers=1",
                path,
            ],
            capture_output=True, text=True, check=True,
            timeout=DEFAULT_FFPROBE_TIMEOUT,
        )
        for line in result.stdout.splitlines():
            line = line.strip()
            if "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip()
            if key == "sample_rate" and val.isdigit() and int(val) > 0:
                sr = int(val)
            elif key == "channels" and val.isdigit() and int(val) > 0:
                ch = int(val)
    except Exception:
        pass
    return sr, ch


def _get_audio_channels(path: str, ffmpeg_path: str) -> int:
    """Detect the number of audio channels in a file."""
    ffprobe = ffmpeg_path.replace("ffmpeg", "ffprobe")
    _, ch = _probe_audio_stream_params(path, ffprobe)
    return ch
