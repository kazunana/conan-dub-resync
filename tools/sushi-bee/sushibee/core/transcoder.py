"""Transcoder: convert input media to sushi-compatible WAV.

Responsibilities (design.md §2):
- Convert audio/video inputs to WAV (mono, pcm_s16le, configurable sample rate).
- Cache transcoded WAVs to avoid re-processing (cache key = name+size+mtime).
- Handle split-episode concatenation: when multiple A files map to one B,
  concat them first, then transcode the merged file.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import threading
import uuid
from dataclasses import dataclass, field
from typing import List, Optional, Sequence

from sushibee.utils import ffmpeg

logger = logging.getLogger(__name__)

# Re-export constants for convenience.
DEFAULT_SAMPLE_RATE = ffmpeg.DEFAULT_SAMPLE_RATE  # 12000
MIN_SAMPLE_RATE = 12000  # AGENTS.md §7: <12000 Hz triggers cv2.matchTemplate crash


@dataclass
class TranscodeResult:
    """Result of a transcode operation.

    Attributes:
        wav_path: Path to the produced WAV file.
        source_path: Path to the original media file.
        duration: Duration in seconds (probed from source).
        from_cache: True if the WAV was served from cache.
        concatenated: True if multiple inputs were merged.
    """

    wav_path: str = ""
    source_path: str = ""
    duration: float = 0.0
    from_cache: bool = False
    concatenated: bool = False


class Transcoder:
    """Manage WAV transcoding with a file-based cache.

    Cache layout::

        <cache_dir>/
            <cache_key>.wav      # transcoded WAV
            <cache_key>.meta     # metadata (duration, source)

    Parameters:
        cache_dir: Directory for cached WAV files.  Created if needed.
        sample_rate: WAV sample rate (default 12000).
        channels: Audio channels (default 1 = mono).
        overwrite: If True, re-transcode even if cache exists.
    """

    def __init__(
        self,
        cache_dir: str,
        *,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
        channels: int = 1,
        overwrite: bool = False,
    ):
        if sample_rate < MIN_SAMPLE_RATE:
            raise ValueError(
                f"sample_rate must be >= {MIN_SAMPLE_RATE} Hz (got {sample_rate})"
            )
        if channels < 1:
            raise ValueError(f"channels must be >= 1 (got {channels})")
        self.cache_dir = os.path.abspath(cache_dir)
        self.sample_rate = sample_rate
        self.channels = channels
        self.overwrite = overwrite
        os.makedirs(self.cache_dir, exist_ok=True)

    # -- Cache helpers ------------------------------------------------------

    @staticmethod
    def _file_identity(source_path: str) -> str:
        abs_path = os.path.abspath(source_path)
        st = os.stat(abs_path)
        return f"{abs_path}|{st.st_size}|{st.st_mtime_ns}"

    @staticmethod
    def _atomic_tmp_wav(target_path: str) -> str:
        parent = os.path.dirname(os.path.abspath(target_path))
        os.makedirs(parent, exist_ok=True)
        return os.path.join(
            parent,
            f".tmp_{os.getpid()}_{threading.get_ident()}_{uuid.uuid4().hex[:8]}.wav",
        )

    @staticmethod
    def _cleanup_quietly(path: str) -> None:
        if path and os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass

    def _cache_path(self, source_path: str) -> str:
        """Compute a collision-free, ASCII-safe cached WAV path for *source_path*."""
        raw_key = (
            f"{self._file_identity(source_path)}|"
            f"{self.sample_rate}|{self.channels}"
        )
        digest = hashlib.sha256(
            raw_key.encode("utf-8", errors="surrogateescape")
        ).hexdigest()[:16]
        stem = os.path.splitext(os.path.basename(os.path.abspath(source_path)))[0]
        safe_stem = re.sub(r"[^A-Za-z0-9._-]", "_", stem)[:40].strip("._-") or "media"
        return os.path.join(
            self.cache_dir,
            f"{safe_stem}_{self.sample_rate}hz_{self.channels}ch_{digest}.wav",
        )

    def _merged_cache_path(self, a_paths: Sequence[str]) -> str:
        """Compute a collision-free cached WAV path for concatenated split inputs."""
        combined_key = (
            "|".join(self._file_identity(p) for p in a_paths)
            + f"|{self.sample_rate}|{self.channels}"
        )
        key_hash = hashlib.sha256(
            combined_key.encode("utf-8", errors="surrogateescape")
        ).hexdigest()[:16]
        return os.path.join(
            self.cache_dir,
            f"merged_{len(a_paths)}p_{self.sample_rate}hz_{self.channels}ch_{key_hash}.wav",
        )

    def _is_cache_valid(self, cache_path: str, source_path: str) -> bool:
        """Check if cached WAV exists and is non-empty."""
        return (
            os.path.exists(cache_path)
            and os.path.getsize(cache_path) > 0
            and not self.overwrite
        )

    # -- Public API ---------------------------------------------------------

    def transcode(
        self,
        source_path: str,
        *,
        output_path: Optional[str] = None,
    ) -> TranscodeResult:
        """Transcode a single file to WAV.

        If *output_path* is given, the WAV is written there directly
        (bypassing cache).  Otherwise the cache is used.
        All writes go through a unique temporary WAV followed by atomic
        ``os.replace()`` so partial/interrupted transcodes never poison
        the cache or target path.
        """
        if not os.path.exists(source_path):
            raise FileNotFoundError(f"Source not found: {source_path}")

        duration = ffmpeg.probe_duration(source_path)

        if output_path:
            # Direct output, no cache — write atomically.
            tmp_path = self._atomic_tmp_wav(output_path)
            try:
                ffmpeg.transcode_to_wav(
                    source_path,
                    tmp_path,
                    sample_rate=self.sample_rate,
                    channels=self.channels,
                )
                os.replace(tmp_path, output_path)
            except Exception:
                self._cleanup_quietly(tmp_path)
                raise
            return TranscodeResult(
                wav_path=output_path,
                source_path=source_path,
                duration=duration,
                from_cache=False,
            )

        # Cache mode
        cache_path = self._cache_path(source_path)
        if self._is_cache_valid(cache_path, source_path):
            logger.debug("Cache hit: %s → %s", source_path, cache_path)
            return TranscodeResult(
                wav_path=cache_path,
                source_path=source_path,
                duration=duration,
                from_cache=True,
            )

        logger.info("Transcoding %s → %s", source_path, cache_path)
        tmp_path = self._atomic_tmp_wav(cache_path)
        try:
            ffmpeg.transcode_to_wav(
                source_path,
                tmp_path,
                sample_rate=self.sample_rate,
                channels=self.channels,
            )
            os.replace(tmp_path, cache_path)
        except Exception:
            self._cleanup_quietly(tmp_path)
            raise
        return TranscodeResult(
            wav_path=cache_path,
            source_path=source_path,
            duration=duration,
            from_cache=False,
        )

    def transcode_pair(
        self,
        a_paths: Sequence[str],
        b_path: str,
        *,
        work_dir: Optional[str] = None,
    ) -> tuple:
        """Transcode both A and B for a shift calculation pair.

        For split-episodes (len(a_paths) > 1), each A file is decoded to a
        uniform PCM WAV first, then concatenated atomically into a merged WAV.

        Returns ``(a_result, b_result)``.
        """
        if not a_paths:
            raise ValueError("a_paths is empty")
        if not b_path:
            raise ValueError("b_path is empty")
        for p in a_paths:
            if not os.path.exists(p):
                raise FileNotFoundError(f"Source not found: {p}")
        if not os.path.exists(b_path):
            raise FileNotFoundError(f"Destination not found: {b_path}")

        work_dir = work_dir or self.cache_dir
        os.makedirs(work_dir, exist_ok=True)

        # Handle A: concat if split
        if len(a_paths) == 1:
            a_result = self.transcode(a_paths[0])
        else:
            # Split-episode: decode each part to uniform WAV first, then concat WAVs atomically
            merged_path = self._merged_cache_path(a_paths)

            if self._is_cache_valid(merged_path, a_paths[0]):
                logger.info("Cache hit for merged A: %s", merged_path)
                a_duration = ffmpeg.probe_duration(merged_path)
                a_result = TranscodeResult(
                    wav_path=merged_path,
                    source_path=a_paths[0],
                    duration=a_duration,
                    from_cache=True,
                    concatenated=True,
                )
            else:
                logger.info(
                    "Transcoding and concatenating %d A files for split-episode",
                    len(a_paths),
                )
                part_wavs = [self.transcode(p).wav_path for p in a_paths]
                tmp_merged = self._atomic_tmp_wav(merged_path)
                try:
                    ffmpeg.concat_media(part_wavs, tmp_merged, reencode=False)
                    os.replace(tmp_merged, merged_path)
                except Exception:
                    self._cleanup_quietly(tmp_merged)
                    raise

                a_result = TranscodeResult(
                    wav_path=merged_path,
                    source_path=a_paths[0],
                    duration=ffmpeg.probe_duration(merged_path),
                    from_cache=False,
                    concatenated=True,
                )

        # Transcode B
        b_result = self.transcode(b_path)

        return a_result, b_result

    # -- Cleanup -----------------------------------------------------------

    def clear_cache(self) -> int:
        """Delete all cached WAV files.  Returns count removed."""
        count = 0
        if not os.path.isdir(self.cache_dir):
            return 0
        for name in os.listdir(self.cache_dir):
            if name.endswith(".wav"):
                try:
                    os.remove(os.path.join(self.cache_dir, name))
                    count += 1
                except OSError:
                    pass
        return count

    def cache_size(self) -> int:
        """Return total cache size in bytes."""
        total = 0
        if not os.path.isdir(self.cache_dir):
            return 0
        for name in os.listdir(self.cache_dir):
            p = os.path.join(self.cache_dir, name)
            if os.path.isfile(p):
                total += os.path.getsize(p)
        return total
