"""Transcoder: convert input media to sushi-compatible WAV.

Responsibilities (design.md §2):
- Convert audio/video inputs to WAV (mono, pcm_s16le, configurable sample rate).
- Cache transcoded WAVs to avoid re-processing (cache key = name+size+mtime).
- Handle split-episode concatenation: when multiple A files map to one B,
  concat them first, then transcode the merged file.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from typing import List, Optional, Sequence

from sushibee.utils import ffmpeg

logger = logging.getLogger(__name__)

# Re-export constants for convenience.
DEFAULT_SAMPLE_RATE = ffmpeg.DEFAULT_SAMPLE_RATE  # 12000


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
        self.cache_dir = os.path.abspath(cache_dir)
        self.sample_rate = sample_rate
        self.channels = channels
        self.overwrite = overwrite
        os.makedirs(self.cache_dir, exist_ok=True)

    # -- Cache helpers ------------------------------------------------------

    def _cache_path(self, source_path: str) -> str:
        """Compute the cached WAV path for *source_path*."""
        key = ffmpeg.media_cache_key(source_path)
        # Sanitize: replace problematic characters
        safe_key = (
            key.replace("/", "_")
            .replace(" ", "_")
            .replace(":", "_")
            .replace("'", "")
        )
        return os.path.join(self.cache_dir, f"{safe_key}.wav")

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
        """
        if not os.path.exists(source_path):
            raise FileNotFoundError(f"Source not found: {source_path}")

        duration = ffmpeg.probe_duration(source_path)

        # If already a WAV with matching params, may skip transcode.
        if ffmpeg.is_wav(source_path) and output_path is None:
            # Could check sample rate, but simpler to just transcode
            # for consistency.
            pass

        if output_path:
            # Direct output, no cache.
            ffmpeg.transcode_to_wav(
                source_path,
                output_path,
                sample_rate=self.sample_rate,
                channels=self.channels,
            )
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
        ffmpeg.transcode_to_wav(
            source_path,
            cache_path,
            sample_rate=self.sample_rate,
            channels=self.channels,
        )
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

        For split-episodes (len(a_paths) > 1), the A files are first
        concatenated (stream copy) into a single merged file, then that
        merged file is transcoded to WAV.

        Returns ``(a_result, b_result)``.
        """
        if not a_paths:
            raise ValueError("a_paths is empty")
        if not b_path:
            raise ValueError("b_path is empty")

        work_dir = work_dir or self.cache_dir
        os.makedirs(work_dir, exist_ok=True)

        # Handle A: concat if split
        if len(a_paths) == 1:
            a_result = self.transcode(a_paths[0])
        else:
            # Split-episode: decode each part to uniform WAV first, then concat WAVs
            import hashlib

            combined_key = "|".join(ffmpeg.media_cache_key(p) for p in a_paths)
            key_hash = hashlib.md5(combined_key.encode("utf-8")).hexdigest()[:16]
            merged_path = os.path.join(
                self.cache_dir,
                f"merged_{len(a_paths)}p_{self.sample_rate}hz_{key_hash}.wav",
            )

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
                ffmpeg.concat_media(part_wavs, merged_path, reencode=False)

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
