"""Thin wrapper around ffmpeg / ffprobe subprocess calls.

All functions go through :func:`_run` / :func:`probe_duration` which
raise :class:`FFmpegError` (or its subclass :class:`FFprobeError`) on
failure so callers don't need to inspect return codes.

Key design decisions (per design.md §2):
- ffmpeg is invoked via ``subprocess``, **not** the ``ffmpeg-python`` library.
- WAV output is always mono ``pcm_s16le``.
- Sample rate defaults to **12000** (8000 causes ``cv2.matchTemplate``
  ``pattern > search_source`` errors inside sushi).
"""
from __future__ import annotations

import hashlib
import logging
import math
import os
import shutil
import subprocess
import tempfile
from typing import List, Optional, Sequence

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

DEFAULT_SAMPLE_RATE = 12000  # 8000 → cv2.matchTemplate pattern>source error
DEFAULT_CHANNELS = 1  # mono
DEFAULT_CODEC = "pcm_s16le"

# Audio / video extensions we accept as input.
AUDIO_EXTENSIONS = {".mp3", ".m4a", ".wav", ".flac", ".aac", ".ogg", ".wma"}
VIDEO_EXTENSIONS = {".mp4", ".mkv", ".avi", ".mov", ".flv", ".webm", ".ts", ".m2ts"}

# Common install directories checked when PATH is restricted (e.g. GUI/launchd).
_FALLBACK_BIN_DIRS = ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin")

# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class FFmpegError(RuntimeError):
    """Raised when an ffmpeg/ffprobe command fails."""


class FFprobeError(FFmpegError):
    """Raised when ffprobe fails to return a duration."""


# ---------------------------------------------------------------------------
# Binary resolution & low-level helpers
# ---------------------------------------------------------------------------


def resolve_binary(name: str) -> str:
    """Resolve *name* (e.g. ``'ffmpeg'`` or ``'ffprobe'``) on PATH or common dirs."""
    if os.path.isabs(name) and os.path.isfile(name) and os.access(name, os.X_OK):
        return name
    found = shutil.which(name)
    if found:
        return found
    for directory in _FALLBACK_BIN_DIRS:
        candidate = os.path.join(directory, name)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return name


def _run(cmd: Sequence[str], *, timeout: int = 300) -> subprocess.CompletedProcess:
    """Run *cmd* capturing output, raising :class:`FFmpegError` on failure."""
    logger.debug("Running: %s", " ".join(cmd))
    try:
        result = subprocess.run(
            list(cmd),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise FFmpegError(
            f"ffmpeg/ffprobe not found on PATH: {exc}"
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise FFmpegError(
            f"Command timed out after {timeout}s: {' '.join(cmd)}"
        ) from exc

    if result.returncode != 0:
        stderr_tail = (result.stderr or "").strip()[-1000:]
        raise FFmpegError(
            f"Command failed (rc={result.returncode}): {' '.join(cmd)}\n"
            f"stderr: {stderr_tail}"
        )
    return result


def _parse_positive_duration_lines(stdout: str, path: str) -> Optional[float]:
    """Parse one or more ffprobe duration lines, returning max valid duration.

    Returns ``None`` when all lines are empty or ``N/A``.
    Raises :class:`FFprobeError` on unparseable, non-finite, or negative values.
    """
    durations: List[float] = []
    for raw_line in stdout.splitlines():
        token = raw_line.strip().rstrip(",")
        if not token or token.upper() == "N/A":
            continue
        try:
            val = float(token)
        except ValueError as exc:
            raise FFprobeError(
                f"Cannot parse duration '{token}' for {path}"
            ) from exc
        if not math.isfinite(val) or val < 0.0:
            raise FFprobeError(
                f"Invalid duration '{token}' for {path}"
            )
        durations.append(val)

    return max(durations) if durations else None


# ---------------------------------------------------------------------------
# ffprobe
# ---------------------------------------------------------------------------


def probe_duration(path: str, *, timeout: int = 30) -> float:
    """Return media duration in seconds (``0.0`` if unavailable).

    Checks container ``format=duration`` first and falls back to stream
    durations when format duration is ``N/A``.
    """
    if not os.path.exists(path) or os.path.isdir(path):
        raise FFprobeError(f"File not found: {path}")

    ffprobe_bin = resolve_binary("ffprobe")
    cmd = [
        ffprobe_bin,
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        path,
    ]
    try:
        result = _run(cmd, timeout=timeout)
    except FFmpegError as exc:
        raise FFprobeError(str(exc)) from exc

    dur = _parse_positive_duration_lines(result.stdout, path)
    if dur is not None and dur > 0.0:
        return dur

    # Fallback: some containers (e.g. raw streams / WebM / TS) omit format
    # duration while individual streams still report valid durations.
    stream_cmd = [
        ffprobe_bin,
        "-v", "error",
        "-show_entries", "stream=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        path,
    ]
    try:
        stream_result = _run(stream_cmd, timeout=timeout)
    except FFmpegError as exc:
        raise FFprobeError(str(exc)) from exc

    stream_dur = _parse_positive_duration_lines(stream_result.stdout, path)
    if stream_dur is not None:
        return stream_dur
    return dur if dur is not None else 0.0


# ---------------------------------------------------------------------------
# ffmpeg - transcode to WAV
# ---------------------------------------------------------------------------


def transcode_to_wav(
    input_path: str,
    output_path: str,
    *,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    channels: int = DEFAULT_CHANNELS,
    codec: str = DEFAULT_CODEC,
    timeout: int = 300,
    overwrite: bool = True,
) -> str:
    """Transcode *input_path* to a sushi-compatible WAV.

    Returns *output_path* for convenience.
    """
    if not os.path.exists(input_path) or os.path.isdir(input_path):
        raise FFmpegError(f"Input file not found: {input_path}")
    if not overwrite and os.path.exists(output_path):
        raise FFmpegError(f"Output file already exists (overwrite=False): {output_path}")
    if sample_rate <= 0:
        raise ValueError(f"sample_rate must be positive, got {sample_rate}")
    if channels <= 0:
        raise ValueError(f"channels must be positive, got {channels}")

    out_dir = os.path.dirname(os.path.abspath(output_path))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    cmd: List[str] = [resolve_binary("ffmpeg"), "-nostdin"]
    cmd.append("-y" if overwrite else "-n")
    cmd += [
        "-v", "error",
        "-i", input_path,
        "-ac", str(channels),
        "-ar", str(sample_rate),
        "-acodec", codec,
        output_path,
    ]
    _run(cmd, timeout=timeout)
    if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
        raise FFmpegError(
            f"ffmpeg produced no output: {output_path}"
        )
    return output_path


# ---------------------------------------------------------------------------
# ffmpeg - concat (for split-episode merging)
# ---------------------------------------------------------------------------


def _escape_concat_path(path: str) -> str:
    """Return an absolute, ffmpeg-concat-safe path string.

    FFmpeg's concat demuxer resolves relative paths relative to the list file's
    directory rather than CWD, so paths are always converted with
    :func:`os.path.abspath`.  Single quotes are escaped using ``'\\''``.
    """
    abs_path = os.path.abspath(path)
    if "\n" in abs_path or "\r" in abs_path:
        raise FFmpegError(
            f"Concat input path cannot contain newline characters: {path!r}"
        )
    return abs_path.replace("'", r"'\''")


def concat_media(
    input_paths: Sequence[str],
    output_path: str,
    *,
    timeout: int = 300,
    overwrite: bool = True,
    reencode: bool = False,
) -> str:
    """Concatenate *input_paths* into a single *output_path*.

    Uses ``-f concat -safe 0`` (stream copy) by default.  Set
    *reencode* ``=True`` if inputs have incompatible codecs.
    """
    if not input_paths:
        raise FFmpegError("concat_media requires at least one input")
    for p in input_paths:
        if not os.path.exists(p) or os.path.isdir(p):
            raise FFmpegError(f"Concat input not found: {p}")
    if not overwrite and os.path.exists(output_path):
        raise FFmpegError(f"Output file already exists (overwrite=False): {output_path}")

    out_dir = os.path.dirname(os.path.abspath(output_path))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    # Write a collision-free temporary concat list in the output directory.
    list_path: Optional[str] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            suffix=".concat_list.txt",
            dir=out_dir,
            delete=False,
        ) as fh:
            list_path = fh.name
            for p in input_paths:
                fh.write(f"file '{_escape_concat_path(p)}'\n")

        cmd: List[str] = [resolve_binary("ffmpeg"), "-nostdin"]
        cmd.append("-y" if overwrite else "-n")
        cmd += ["-v", "error", "-f", "concat", "-safe", "0", "-i", list_path]
        if not reencode:
            cmd += ["-c", "copy"]
        cmd.append(output_path)

        _run(cmd, timeout=timeout)
    finally:
        if list_path and os.path.exists(list_path):
            try:
                os.remove(list_path)
            except OSError:
                pass

    if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
        raise FFmpegError(f"concat produced no output: {output_path}")
    return output_path


# ---------------------------------------------------------------------------
# Cache key helper
# ---------------------------------------------------------------------------


def media_cache_key(path: str) -> str:
    """Return a short deterministic cache key for *path*.

    Includes basename, a short hash of the absolute path, file size, and
    nanosecond mtime so files in different directories or rewritten within
    the same second never collide.
    """
    abs_path = os.path.abspath(path)
    st = os.stat(abs_path)
    path_digest = hashlib.md5(abs_path.encode("utf-8", errors="surrogateescape")).hexdigest()[:8]
    return f"{os.path.basename(abs_path)}:{path_digest}:{st.st_size}:{st.st_mtime_ns}"


def media_hash(path: str, *, chunk_size: int = 65536) -> str:
    """Return MD5 of *path* (full file for small files, head + tail + size for large)."""
    if chunk_size <= 0:
        raise ValueError(f"chunk_size must be positive, got {chunk_size}")
    h = hashlib.md5()
    size = os.path.getsize(path)
    with open(path, "rb") as fh:
        if size <= chunk_size * 2:
            h.update(fh.read())
        else:
            h.update(fh.read(chunk_size))
            fh.seek(-chunk_size, os.SEEK_END)
            h.update(fh.read(chunk_size))
    h.update(str(size).encode())
    return h.hexdigest()


# ---------------------------------------------------------------------------
# Utility: check if a path is a WAV file
# ---------------------------------------------------------------------------


def is_wav(path: str) -> bool:
    return os.path.splitext(path)[1].lower() == ".wav"
