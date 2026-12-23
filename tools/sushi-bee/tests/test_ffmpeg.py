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

    def test_directory_raises_ffprobe_error(self, tmp_path):
        with pytest.raises(ffmpeg.FFprobeError):
            ffmpeg.probe_duration(str(tmp_path))

    def test_corrupt_file_raises_ffprobe_error_with_stderr(self, tmp_path):
        bad = tmp_path / "corrupt.mp3"
        bad.write_bytes(b"definitely not a valid audio stream")
        with pytest.raises(ffmpeg.FFprobeError) as exc_info:
            ffmpeg.probe_duration(str(bad))
        # FFprobeError is also an FFmpegError and preserves real ffprobe stderr
        assert isinstance(exc_info.value, ffmpeg.FFmpegError)
        assert "stderr:" in str(exc_info.value)
        assert len(str(exc_info.value).split("stderr:", 1)[1].strip()) > 0

    def test_fallback_to_stream_duration_when_format_na(self, sample_wav, monkeypatch):
        calls = []

        def fake_run(cmd, *, timeout=300):
            calls.append(cmd)
            if "format=duration" in cmd:
                return subprocess.CompletedProcess(cmd, 0, stdout="N/A\n", stderr="")
            return subprocess.CompletedProcess(cmd, 0, stdout="N/A\n4.250000\n", stderr="")

        monkeypatch.setattr(ffmpeg, "_run", fake_run)
        assert ffmpeg.probe_duration(sample_wav) == pytest.approx(4.25)
        assert len(calls) == 2

    def test_all_na_returns_zero(self, sample_wav, monkeypatch):
        def fake_run(cmd, *, timeout=300):
            return subprocess.CompletedProcess(cmd, 0, stdout="N/A\n", stderr="")

        monkeypatch.setattr(ffmpeg, "_run", fake_run)
        assert ffmpeg.probe_duration(sample_wav) == 0.0

    def test_unparseable_or_nan_duration_raises(self, sample_wav, monkeypatch):
        for bad_out in ("not_a_float\n", "nan\n", "-1.5\n"):
            monkeypatch.setattr(
                ffmpeg,
                "_run",
                lambda cmd, *, timeout=300, out=bad_out: subprocess.CompletedProcess(
                    cmd, 0, stdout=out, stderr=""
                ),
            )
            with pytest.raises(ffmpeg.FFprobeError):
                ffmpeg.probe_duration(sample_wav)

    def test_timeout_raises_ffprobe_error(self, sample_wav, monkeypatch):
        def fake_subproc(*args, **kwargs):
            raise subprocess.TimeoutExpired(cmd=args[0], timeout=kwargs.get("timeout", 1))

        monkeypatch.setattr(subprocess, "run", fake_subproc)
        with pytest.raises(ffmpeg.FFprobeError, match="timed out"):
            ffmpeg.probe_duration(sample_wav, timeout=1)

    def test_cjk_and_single_quote_filename(self, sample_wav, tmp_path):
        cjk_path = tmp_path / "名侦探柯南 [1080p] conan's 音轨.wav"
        shutil.copy2(sample_wav, cjk_path)
        assert ffmpeg.probe_duration(str(cjk_path)) == pytest.approx(2.0, abs=0.1)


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

    def test_transcode_creates_nested_dir_and_no_overwrite_fails_fast(self, sample_wav, tmp_path):
        out = str(tmp_path / "中文目录" / "conan's_out.wav")
        ffmpeg.transcode_to_wav(sample_wav, out)
        assert os.path.exists(out)

        # overwrite=False must fail cleanly with -n instead of hanging on stdin
        with pytest.raises(ffmpeg.FFmpegError):
            ffmpeg.transcode_to_wav(sample_wav, out, overwrite=False, timeout=10)

    def test_transcode_invalid_params(self, sample_wav, tmp_path):
        out = str(tmp_path / "bad.wav")
        with pytest.raises(ValueError):
            ffmpeg.transcode_to_wav(sample_wav, out, sample_rate=0)
        with pytest.raises(ValueError):
            ffmpeg.transcode_to_wav(sample_wav, out, channels=0)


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

    def test_concat_cjk_quotes_and_relative_paths(self, sample_wav, sample_wav2, tmp_path, monkeypatch):
        in_dir = tmp_path / "输入 目录"
        in_dir.mkdir()
        p1 = in_dir / "名侦探柯南 conan's part1 [1080p].wav"
        p2 = in_dir / "名侦探柯南 conan's part2 [1080p].wav"
        shutil.copy2(sample_wav, p1)
        shutil.copy2(sample_wav2, p2)

        # Pass RELATIVE input paths while output lives in a different nested directory!
        monkeypatch.chdir(in_dir)
        out_dir = tmp_path / "输出's 目录" / "nested"
        out = str(out_dir / "合并's 成品.wav")
        ffmpeg.concat_media([p1.name, p2.name], out)

        assert os.path.exists(out)
        assert ffmpeg.probe_duration(out) == pytest.approx(4.0, abs=0.2)
        # Temp concat list must be cleaned up
        leftover = [f for f in os.listdir(out_dir) if f.endswith(".concat_list.txt")]
        assert leftover == []

    def test_concat_rejects_newline_in_path(self):
        with pytest.raises(ffmpeg.FFmpegError):
            ffmpeg._escape_concat_path("/tmp/bad\nname.wav")

    def test_concat_no_overwrite_fails_fast(self, sample_wav, tmp_path):
        out = str(tmp_path / "existing.wav")
        ffmpeg.concat_media([sample_wav], out)
        with pytest.raises(ffmpeg.FFmpegError, match="already exists"):
            ffmpeg.concat_media([sample_wav], out, overwrite=False)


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

    def test_media_cache_key_distinguishes_directories(self, sample_wav, tmp_path):
        d1 = tmp_path / "dir1"
        d2 = tmp_path / "dir2"
        d1.mkdir()
        d2.mkdir()
        f1 = d1 / "same.wav"
        f2 = d2 / "same.wav"
        shutil.copy2(sample_wav, f1)
        shutil.copy2(sample_wav, f2)
        assert ffmpeg.media_cache_key(str(f1)) != ffmpeg.media_cache_key(str(f2))

    def test_media_hash_covers_medium_file_tail(self, tmp_path):
        # Between chunk_size and 3 * chunk_size: tail differences must change hash!
        chunk = 1024
        p1 = tmp_path / "f1.bin"
        p2 = tmp_path / "f2.bin"
        prefix = b"A" * (chunk + 200)
        p1.write_bytes(prefix + b"1111")
        p2.write_bytes(prefix + b"2222")
        assert ffmpeg.media_hash(str(p1), chunk_size=chunk) != ffmpeg.media_hash(
            str(p2), chunk_size=chunk
        )
        with pytest.raises(ValueError):
            ffmpeg.media_hash(str(p1), chunk_size=0)


class TestBinaryAndRunHelpers:
    def test_resolve_binary_finds_ffmpeg(self):
        resolved = ffmpeg.resolve_binary("ffmpeg")
        assert os.path.isabs(resolved)
        assert os.path.isfile(resolved)

    def test_run_missing_binary_raises_ffmpeg_error(self):
        with pytest.raises(ffmpeg.FFmpegError, match="not found"):
            ffmpeg._run(["definitely_nonexistent_ffmpeg_binary_xyz"])

    def test_run_timeout_raises_ffmpeg_error(self, monkeypatch):
        def fake_subproc(*args, **kwargs):
            raise subprocess.TimeoutExpired(cmd=args[0], timeout=2)

        monkeypatch.setattr(subprocess, "run", fake_subproc)
        with pytest.raises(ffmpeg.FFmpegError, match="timed out"):
            ffmpeg._run(["ffmpeg", "-version"], timeout=2)
