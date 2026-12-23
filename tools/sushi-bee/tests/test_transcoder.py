"""Tests for sushibee.core.transcoder (Transcoder)."""
from __future__ import annotations

import os
import shutil
import subprocess
import wave
from unittest import mock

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
            cache_dir=str(tmp_path / "cache"), sample_rate=16000
        )
        result = tc.transcode(sample_wav)
        assert os.path.exists(result.wav_path)
        with wave.open(result.wav_path, "rb") as wf:
            assert wf.getframerate() == 16000
            assert wf.getnchannels() == 1
        # Duration should still be ~2 seconds
        dur = ffmpeg.probe_duration(result.wav_path)
        assert dur == pytest.approx(2.0, abs=0.1)

    def test_rejects_sample_rate_below_12000(self, tmp_path):
        with pytest.raises(ValueError, match="12000"):
            Transcoder(cache_dir=str(tmp_path / "cache"), sample_rate=8000)

    def test_rejects_invalid_channels(self, tmp_path):
        with pytest.raises(ValueError, match="channels"):
            Transcoder(cache_dir=str(tmp_path / "cache"), channels=0)

    def test_cache_key_separates_sample_rate_and_channels(self, sample_wav, tmp_path):
        cache_dir = str(tmp_path / "cache")
        tc_12k_mono = Transcoder(cache_dir=cache_dir, sample_rate=12000, channels=1)
        tc_16k_mono = Transcoder(cache_dir=cache_dir, sample_rate=16000, channels=1)
        tc_12k_stereo = Transcoder(cache_dir=cache_dir, sample_rate=12000, channels=2)

        r1 = tc_12k_mono.transcode(sample_wav)
        r2 = tc_16k_mono.transcode(sample_wav)
        r3 = tc_12k_stereo.transcode(sample_wav)

        assert len({r1.wav_path, r2.wav_path, r3.wav_path}) == 3
        assert not r2.from_cache
        assert not r3.from_cache
        with wave.open(r2.wav_path, "rb") as wf:
            assert wf.getframerate() == 16000
            assert wf.getnchannels() == 1
        with wave.open(r3.wav_path, "rb") as wf:
            assert wf.getframerate() == 12000
            assert wf.getnchannels() == 2

    def test_cache_key_separates_same_basename_different_dirs(self, sample_wav, tmp_path):
        dir_a = tmp_path / "dir_a"
        dir_b = tmp_path / "dir_b"
        dir_a.mkdir()
        dir_b.mkdir()
        file_a = str(dir_a / "EP1.wav")
        file_b = str(dir_b / "EP1.wav")
        shutil.copy2(sample_wav, file_a)
        shutil.copy2(sample_wav, file_b)

        tc = Transcoder(cache_dir=str(tmp_path / "cache"))
        r_a = tc.transcode(file_a)
        r_b = tc.transcode(file_b)
        assert r_a.wav_path != r_b.wav_path
        assert not r_b.from_cache

    def test_cjk_path_with_spaces_and_quotes(self, sample_wav, sample_wav2, tmp_path):
        cjk_dir = tmp_path / "名侦探柯南 '特辑' 目录"
        cjk_dir.mkdir()
        p1 = str(cjk_dir / "11-钢琴奏鸣曲'月光' (上).wav")
        p2 = str(cjk_dir / "12-钢琴奏鸣曲'月光' (下).wav")
        pb = str(cjk_dir / "11.月光 B日.wav")
        shutil.copy2(sample_wav, p1)
        shutil.copy2(sample_wav2, p2)
        shutil.copy2(sample_wav, pb)

        cache_dir = str(cjk_dir / "缓存 空间")
        tc = Transcoder(cache_dir=cache_dir)
        a_res, b_res = tc.transcode_pair([p1, p2], pb)
        assert os.path.exists(a_res.wav_path)
        assert os.path.exists(b_res.wav_path)
        assert a_res.duration == pytest.approx(4.0, abs=0.3)
        # Ensure no leftover temp files in cache
        assert not any(f.startswith(".tmp_") for f in os.listdir(cache_dir))

    def test_failed_transcode_leaves_no_partial_cache_or_tmp_file(self, sample_wav, tmp_path):
        cache_dir = str(tmp_path / "cache")
        tc = Transcoder(cache_dir=cache_dir)

        def fail_halfway(src, dst, **kwargs):
            with open(dst, "wb") as fh:
                fh.write(b"partial corrupt bytes")
            raise ffmpeg.FFmpegError("simulated crash")

        with mock.patch.object(ffmpeg, "transcode_to_wav", side_effect=fail_halfway):
            with pytest.raises(ffmpeg.FFmpegError):
                tc.transcode(sample_wav)

        assert os.listdir(cache_dir) == []

    def test_explicit_output_creates_parent_dir(self, sample_wav, tmp_path):
        tc = Transcoder(cache_dir=str(tmp_path / "cache"))
        out = str(tmp_path / "nested" / "sub" / "out.wav")
        res = tc.transcode(sample_wav, output_path=out)
        assert os.path.exists(res.wav_path)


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

    def test_merged_cache_key_separates_channels(self, sample_wav, sample_wav2, sample_mp3, tmp_path):
        cache_dir = str(tmp_path / "cache")
        tc1 = Transcoder(cache_dir=cache_dir, sample_rate=12000, channels=1)
        tc2 = Transcoder(cache_dir=cache_dir, sample_rate=12000, channels=2)
        a1, _ = tc1.transcode_pair([sample_wav, sample_wav2], sample_mp3)
        a2, _ = tc2.transcode_pair([sample_wav, sample_wav2], sample_mp3)
        assert a1.wav_path != a2.wav_path
        assert not a2.from_cache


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
