"""Thin wrapper around ffmpeg / ffprobe subprocess calls.

All functions go through :func:`run_ffmpeg` / :func:`probe_duration` which
raise :class:`FFmpegError` on failure so callers don't need to inspect
return codes.

Key design decisions (per design.md §2):
- ffmpeg is invoked via ``subprocess``, **not** the ``ffmpeg-python`` library.
- WAV output is always mono ``pcm_s16le``.
- Sample rate defaults to **12000** (8000 causes ``cv2.matchTemplate``
  ``pattern > search_source`` errors inside sushi).
"""
from __future__ import annotations

import hashlib
import logging
import os
import subprocess
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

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

# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class FFmpegError(RuntimeError):
    """Raised when an ffmpeg/ffprobe command fails."""


class FFprobeError(RuntimeError):
    """Raised when ffprobe fails to return a duration."""


# ---------------------------------------------------------------------------
# Low-level helpers
# ---------------------------------------------------------------------------


def _run(cmd: Sequence[str], *, timeout: int = 300) -> subprocess.CompletedProcess:
    """Run *cmd* capturing output, raising :class:`FFmpegError` on failure."""
    logger.debug("Running: %s", " ".join(cmd))
    try:
        result = subprocess.run(
            list(cmd),
            capture_output=True,
            text=True,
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
        stderr_tail = (result.stderr or "")[-500:]
        raise FFmpegError(
            f"Command failed (rc={result.returncode}): {' '.join(cmd)}\n"
            f"stderr: {stderr_tail}"
        )
    return result


# ---------------------------------------------------------------------------
# ffprobe
# ---------------------------------------------------------------------------


def probe_duration(path: str, *, timeout: int = 30) -> float:
    """Return media duration in seconds (0.0 if unavailable)."""
    if not os.path.exists(path):
        raise FFprobeError(f"File not found: {path}")
    cmd = [
        "ffprobe",
        "-v", "quiet",
        "-show_entries", "format=duration",
        "-of", "csv=p=0",
        path,
    ]
    result = _run(cmd, timeout=timeout)
    raw = result.stdout.strip()
    if not raw or raw == "N/A":
        return 0.0
    try:
        return float(raw)
    except ValueError:
        raise FFprobeError(f"Cannot parse duration '{raw}' for {path}")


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
    if not os.path.exists(input_path):
        raise FFmpegError(f"Input file not found: {input_path}")

    cmd: List[str] = ["ffmpeg"]
    if overwrite:
        cmd.append("-y")
    cmd += [
        "-v", "quiet",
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
        if not os.path.exists(p):
            raise FFmpegError(f"Concat input not found: {p}")

    # Write concat list file (next to output).
    list_path = output_path + ".concat_list.txt"
    with open(list_path, "w", encoding="utf-8") as fh:
        for p in input_paths:
            # Escape single quotes in paths per ffmpeg concat format.
            escaped = p.replace("'", r"'\''")
            fh.write(f"file '{escaped}'\n")

    cmd: List[str] = ["ffmpeg"]
    if overwrite:
        cmd.append("-y")
    cmd += ["-v", "quiet", "-f", "concat", "-safe", "0", "-i", list_path]
    if not reencode:
        cmd += ["-c", "copy"]
    cmd.append(output_path)

    try:
        _run(cmd, timeout=timeout)
    finally:
        # Clean up list file.
        if os.path.exists(list_path):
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

    Uses ``<basename>:<size>:<mtime>`` so identical files hit the cache
    without expensive hashing, while a re-export invalidates it.
    """
    st = os.stat(path)
    return f"{os.path.basename(path)}:{st.st_size}:{int(st.st_mtime)}"


def media_hash(path: str, *, chunk_size: int = 65536) -> str:
    """Return MD5 of *path* (first + last chunks for large files)."""
    h = hashlib.md5()
    size = os.path.getsize(path)
    with open(path, "rb") as fh:
        # Read first chunk
        h.update(fh.read(chunk_size))
        # For large files, read last chunk too
        if size > chunk_size * 3:
            fh.seek(-chunk_size, os.SEEK_END)
            h.update(fh.read(chunk_size))
        # Include file size in hash
    h.update(str(size).encode())
    return h.hexdigest()


# ---------------------------------------------------------------------------
# Utility: check if a path is a WAV file
# ---------------------------------------------------------------------------


def is_wav(path: str) -> bool:
    return os.path.splitext(path)[1].lower() == ".wav"
