"""Tests for sushibee.utils.ffmpeg.

These tests use real ffmpeg/ffprobe (available on the CI machine) to
generate and transcode small audio files.  They are integration tests
in that sense, but they don't require sushi or any external resources.
"""
from __future__ import annotations

import os
import shutil
import subprocess

import pytest

from sushibee.utils import ffmpeg

# Skip entire module if ffmpeg not installed
pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not installed",
)


# ---------------------------------------------------------------------------
# Fixtures: generate small test WAV / audio files
# ---------------------------------------------------------------------------


@pytest.fixture
def sample_wav(tmp_path):
    """Generate a 2-second 44100Hz stereo WAV using ffmpeg."""
    path = str(tmp_path / "input.wav")
    # lavfi sine wave, 2 seconds, 44100 Hz, stereo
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
    """Generate a short MP3."""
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
    """Generate another short WAV for concat tests."""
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
# probe_duration
# ---------------------------------------------------------------------------


class TestProbeDuration:
    def test_wav_duration(self, sample_wav):
        dur = ffmpeg.probe_duration(sample_wav)
        assert dur == pytest.approx(2.0, abs=0.1)

    def test_mp3_duration(self, sample_mp3):
        dur = ffmpeg.probe_duration(sample_mp3)
        assert dur == pytest.approx(3.0, abs=0.1)

    def test_nonexistent_file(self):
        with pytest.raises(ffmpeg.FFprobeError):
            ffmpeg.probe_duration("/nonexistent/file.wav")


# ---------------------------------------------------------------------------
# transcode_to_wav
# ---------------------------------------------------------------------------


class TestTranscodeToWav:
    def test_transcode_wav(self, sample_wav, tmp_path):
        out = str(tmp_path / "out.wav")
        result = ffmpeg.transcode_to_wav(
            sample_wav, out, sample_rate=12000, channels=1
        )
        assert result == out
        assert os.path.exists(out)
        assert os.path.getsize(out) > 0

        # Check duration preserved
        dur = ffmpeg.probe_duration(out)
        assert dur == pytest.approx(2.0, abs=0.1)

    def test_transcode_mp3(self, sample_mp3, tmp_path):
        out = str(tmp_path / "out_mp3.wav")
        ffmpeg.transcode_to_wav(
            sample_mp3, out, sample_rate=12000, channels=1
        )
        assert os.path.exists(out)
        dur = ffmpeg.probe_duration(out)
        assert dur == pytest.approx(3.0, abs=0.1)

    def test_transcode_default_sample_rate(self, sample_wav, tmp_path):
        out = str(tmp_path / "default_sr.wav")
        ffmpeg.transcode_to_wav(sample_wav, out)
        # Default should be 12000
        assert ffmpeg.DEFAULT_SAMPLE_RATE == 12000

    def test_transcode_nonexistent_input(self, tmp_path):
        out = str(tmp_path / "out.wav")
        with pytest.raises(ffmpeg.FFmpegError):
            ffmpeg.transcode_to_wav("/nonexistent.mp3", out)

    def test_transcode_overwrite(self, sample_wav, tmp_path):
        out = str(tmp_path / "overwrite.wav")
        # First transcode
        ffmpeg.transcode_to_wav(sample_wav, out)
        # Second transcode (overwrite=True by default)
        ffmpeg.transcode_to_wav(sample_wav, out)
        assert os.path.exists(out)


# ---------------------------------------------------------------------------
# concat_media
# ---------------------------------------------------------------------------


class TestConcatMedia:
    def test_concat_two_wavs(self, sample_wav, sample_wav2, tmp_path):
        out = str(tmp_path / "concat.wav")
        result = ffmpeg.concat_media([sample_wav, sample_wav2], out)
        assert result == out
        assert os.path.exists(out)

        # Duration should be ~4 seconds (2+2)
        dur = ffmpeg.probe_duration(out)
        assert dur == pytest.approx(4.0, abs=0.2)

    def test_concat_single_file(self, sample_wav, tmp_path):
        out = str(tmp_path / "concat_single.wav")
        ffmpeg.concat_media([sample_wav], out)
        assert os.path.exists(out)
        dur = ffmpeg.probe_duration(out)
        assert dur == pytest.approx(2.0, abs=0.1)

    def test_concat_empty_list(self, tmp_path):
        out = str(tmp_path / "empty.wav")
        with pytest.raises(ffmpeg.FFmpegError):
            ffmpeg.concat_media([], out)

    def test_concat_nonexistent_input(self, tmp_path):
        out = str(tmp_path / "concat_bad.wav")
        with pytest.raises(ffmpeg.FFmpegError):
            ffmpeg.concat_media(["/nonexistent.wav"], out)


# ---------------------------------------------------------------------------
# Cache helpers
# ---------------------------------------------------------------------------


class TestCacheHelpers:
    def test_media_cache_key(self, sample_wav):
        key = ffmpeg.media_cache_key(sample_wav)
        assert "input.wav" in key
        # Should be deterministic
        assert ffmpeg.media_cache_key(sample_wav) == key

    def test_media_hash(self, sample_wav):
        h = ffmpeg.media_hash(sample_wav)
        assert len(h) == 32  # MD5 hex length
        # Same content → same hash
        assert ffmpeg.media_hash(sample_wav) == h

    def test_is_wav(self, sample_wav):
        assert ffmpeg.is_wav(sample_wav) is True

    def test_is_wav_false(self, sample_mp3):
        assert ffmpeg.is_wav(sample_mp3) is False
