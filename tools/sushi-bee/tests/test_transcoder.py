"""Tests for sushibee.core.transcoder (Transcoder)."""
from __future__ import annotations

import os
import shutil
import subprocess

import pytest

from sushibee.core.transcoder import Transcoder, TranscodeResult
from sushibee.utils import ffmpeg

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None,
    reason="ffmpeg not installed",
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def sample_wav(tmp_path):
    path = str(tmp_path / "input.wav")
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "quiet",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
            "-ac", "2", "-ar", "44100", "-acodec", "pcm_s16le",
            path,
        ],
        check=True,
    )
    return path


@pytest.fixture
def sample_mp3(tmp_path):
    path = str(tmp_path / "input.mp3")
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "quiet",
            "-f", "lavfi", "-i", "sine=frequency=300:duration=3",
            "-ac", "1", "-ar", "44100",
            path,
        ],
        check=True,
    )
    return path


@pytest.fixture
def sample_wav2(tmp_path):
    path = str(tmp_path / "input2.wav")
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "quiet",
            "-f", "lavfi", "-i", "sine=frequency=880:duration=2",
            "-ac", "2", "-ar", "44100", "-acodec", "pcm_s16le",
            path,
        ],
        check=True,
    )
    return path


# ---------------------------------------------------------------------------
# Transcoder.transcode (single file)
# ---------------------------------------------------------------------------


class TestTranscode:
    def test_transcode_to_cache(self, sample_wav, tmp_path):
        tc = Transcoder(cache_dir=str(tmp_path / "cache"))
        result = tc.transcode(sample_wav)

        assert isinstance(result, TranscodeResult)
        assert os.path.exists(result.wav_path)
        assert result.from_cache is False
        assert result.duration == pytest.approx(2.0, abs=0.1)

    def test_cache_hit(self, sample_wav, tmp_path):
        tc = Transcoder(cache_dir=str(tmp_path / "cache"))
        # First transcode
        result1 = tc.transcode(sample_wav)
        assert result1.from_cache is False

        # Second time should hit cache
        result2 = tc.transcode(sample_wav)
        assert result2.from_cache is True
        assert result2.wav_path == result1.wav_path

    def test_transcode_mp3(self, sample_mp3, tmp_path):
        tc = Transcoder(cache_dir=str(tmp_path / "cache"))
        result = tc.transcode(sample_mp3)
        assert os.path.exists(result.wav_path)
        assert result.duration == pytest.approx(3.0, abs=0.1)

    def test_explicit_output_path(self, sample_wav, tmp_path):
        """When output_path is given, bypass cache."""
        tc = Transcoder(cache_dir=str(tmp_path / "cache"))
        out = str(tmp_path / "explicit_out.wav")
        result = tc.transcode(sample_wav, output_path=out)
        assert result.wav_path == out
        assert result.from_cache is False
        assert os.path.exists(out)

    def test_overwrite_flag(self, sample_wav, tmp_path):
        tc = Transcoder(cache_dir=str(tmp_path / "cache"), overwrite=True)
        result1 = tc.transcode(sample_wav)
        # With overwrite=True, always re-transcode
        result2 = tc.transcode(sample_wav)
        assert result2.from_cache is False

    def test_nonexistent_input(self, tmp_path):
        tc = Transcoder(cache_dir=str(tmp_path / "cache"))
        with pytest.raises(FileNotFoundError):
            tc.transcode("/nonexistent/file.wav")

    def test_custom_sample_rate(self, sample_wav, tmp_path):
        tc = Transcoder(
            cache_dir=str(tmp_path / "cache"), sample_rate=8000
        )
        result = tc.transcode(sample_wav)
        assert os.path.exists(result.wav_path)
        # Duration should still be ~2 seconds
        dur = ffmpeg.probe_duration(result.wav_path)
        assert dur == pytest.approx(2.0, abs=0.1)


# ---------------------------------------------------------------------------
# Transcoder.transcode_pair (A + B, with split-episode support)
# ---------------------------------------------------------------------------


class TestTranscodePair:
    def test_simple_pair(self, sample_wav, sample_mp3, tmp_path):
        """1:1 pair — no concatenation."""
        tc = Transcoder(cache_dir=str(tmp_path / "cache"))
        a_result, b_result = tc.transcode_pair([sample_wav], sample_mp3)

        assert os.path.exists(a_result.wav_path)
        assert os.path.exists(b_result.wav_path)
        assert a_result.concatenated is False
        assert b_result.concatenated is False

    def test_split_pair(self, sample_wav, sample_wav2, sample_mp3, tmp_path):
        """Split-episode: 2 A files → concat → transcode."""
        tc = Transcoder(cache_dir=str(tmp_path / "cache"))
        a_result, b_result = tc.transcode_pair(
            [sample_wav, sample_wav2], sample_mp3
        )

        assert os.path.exists(a_result.wav_path)
        assert os.path.exists(b_result.wav_path)
        assert a_result.concatenated is True
        # Merged A duration should be ~4 seconds (2+2)
        assert a_result.duration == pytest.approx(4.0, abs=0.3)

    def test_empty_a_paths(self, sample_mp3, tmp_path):
        tc = Transcoder(cache_dir=str(tmp_path / "cache"))
        with pytest.raises(ValueError):
            tc.transcode_pair([], sample_mp3)

    def test_empty_b_path(self, sample_wav, tmp_path):
        tc = Transcoder(cache_dir=str(tmp_path / "cache"))
        with pytest.raises(ValueError):
            tc.transcode_pair([sample_wav], "")


# ---------------------------------------------------------------------------
# Cache management
# ---------------------------------------------------------------------------


class TestCacheManagement:
    def test_clear_cache(self, sample_wav, sample_mp3, tmp_path):
        tc = Transcoder(cache_dir=str(tmp_path / "cache"))
        tc.transcode(sample_wav)
        tc.transcode(sample_mp3)

        count = tc.clear_cache()
        assert count >= 2  # at least 2 wav files

    def test_cache_size(self, sample_wav, tmp_path):
        tc = Transcoder(cache_dir=str(tmp_path / "cache"))
        tc.transcode(sample_wav)
        size = tc.cache_size()
        assert size > 0

    def test_clear_empty_cache(self, tmp_path):
        tc = Transcoder(cache_dir=str(tmp_path / "cache"))
        assert tc.clear_cache() == 0
        assert tc.cache_size() == 0
