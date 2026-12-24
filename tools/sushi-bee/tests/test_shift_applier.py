"""Unit tests for sushibee.core.shift_applier.

These tests focus on the subtitle-handling paths (which don't require ffmpeg)
and the file-type dispatching logic.  Audio/video tests that require ffmpeg
are marked with @pytest.mark.skipif.
"""

import os
import shutil
import subprocess
from unittest import mock
import pytest

from sushibee.models.config import ShiftData, ShiftSegment, parse_shift_file
from sushibee.core.shift_applier import (
    apply_shift,
    plan_audio_timeline,
    _probe_audio_stream_params,
    ApplyResult,
    TimelineAction,
    AUDIO_EXTENSIONS,
    VIDEO_EXTENSIONS,
    SUBTITLE_EXTENSIONS,
)

# Check if ffmpeg is available
FFMPEG_AVAILABLE = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


# ----------------------------------------------------------------------
# Fixtures
# ----------------------------------------------------------------------

@pytest.fixture
def shift_file(tmp_path):
    """Create a shift file with 3 segments (matching the design doc example)."""
    content = """# EP1 A日→B日 偏移值
# A日时长: 1493.077s, B日时长: 1496.571s
# 有效率: 2965/2986 (99.3%)
# 分段数: 3
# 格式: 起始秒 结束秒 偏移秒
0.000 104.500 -0.176
105.000 1445.500 -5.098
1446.000 1492.500 -4.889
"""
    path = tmp_path / "shift.txt"
    path.write_text(content, encoding="utf-8")
    return str(path)


@pytest.fixture
def single_shift_file(tmp_path):
    """Create a shift file with a single segment."""
    content = "0.0 9999.0 -0.5\n"
    path = tmp_path / "single_shift.txt"
    path.write_text(content, encoding="utf-8")
    return str(path)


@pytest.fixture
def sample_ass(tmp_path):
    """Create a sample ASS file."""
    content = """[Script Info]
Title: Test

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:50.00,0:00:55.00,Default,,0,0,0,,Early line
Dialogue: 0,0:02:00.00,0:02:05.00,Default,,0,0,0,,Late line
"""
    path = tmp_path / "input.ass"
    path.write_text(content, encoding="utf-8-sig")
    return str(path)


@pytest.fixture
def sample_srt(tmp_path):
    """Create a sample SRT file."""
    content = """1
00:00:50,000 --> 00:00:55,000
Early subtitle

2
00:02:00,000 --> 00:02:05,000
Late subtitle
"""
    path = tmp_path / "input.srt"
    path.write_text(content, encoding="utf-8-sig")
    return str(path)


# ----------------------------------------------------------------------
# File-type dispatch tests
# ----------------------------------------------------------------------

class TestApplyShiftDispatch:
    def test_apply_to_ass(self, sample_ass, shift_file, tmp_path):
        out_path = str(tmp_path / "output.ass")
        result = apply_shift(sample_ass, shift_file, out_path)
        assert result.success
        assert result.items_processed == 2
        assert os.path.exists(out_path)

    def test_apply_to_srt(self, sample_srt, shift_file, tmp_path):
        out_path = str(tmp_path / "output.srt")
        result = apply_shift(sample_srt, shift_file, out_path)
        assert result.success
        assert result.items_processed == 2
        assert os.path.exists(out_path)

    def test_apply_to_ssa(self, tmp_path, shift_file):
        # .ssa uses same parser as .ass
        content = """[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:10.00,0:00:15.00,Default,,0,0,0,,Text
"""
        in_path = tmp_path / "input.ssa"
        in_path.write_text(content, encoding="utf-8-sig")
        out_path = str(tmp_path / "output.ssa")
        result = apply_shift(str(in_path), shift_file, out_path)
        assert result.success

    def test_apply_unsupported_extension(self, tmp_path, shift_file):
        in_path = tmp_path / "input.xyz"
        in_path.write_text("data", encoding="utf-8")
        out_path = str(tmp_path / "output.xyz")
        result = apply_shift(str(in_path), shift_file, out_path)
        assert not result.success
        assert "Unsupported" in result.error

    def test_apply_nonexistent_shift_file(self, sample_ass, tmp_path):
        out_path = str(tmp_path / "output.ass")
        with pytest.raises(FileNotFoundError):
            apply_shift(sample_ass, "/nonexistent/shift.txt", out_path)

    def test_apply_explicit_file_type_override(self, sample_ass, shift_file, tmp_path):
        custom_ext = tmp_path / "sub_no_ass_ext.txt"
        shutil.copy2(sample_ass, custom_ext)
        out_path = str(tmp_path / "output.ass")
        res = apply_shift(str(custom_ext), shift_file, out_path, file_type="ass")
        assert res.success
        assert res.items_processed == 2

        bad_res = apply_shift(str(custom_ext), shift_file, out_path, file_type="bogus")
        assert not bad_res.success
        assert "Unsupported" in (bad_res.error or "")

    def test_apply_multi_file_rejects_mixed_non_audio(self, tmp_path, shift_file):
        p1 = tmp_path / "a.mp3"
        p2 = tmp_path / "b.txt"
        p1.write_bytes(b"")
        p2.write_text("hi", encoding="utf-8")
        res = apply_shift([str(p1), str(p2)], shift_file, str(tmp_path / "out.m4a"))
        assert not res.success
        assert "audio" in (res.error or "").lower()

    def test_probe_audio_stream_params_order_independent(self):
        # Channels emitted BEFORE sample_rate must still parse properly
        fake = subprocess.CompletedProcess(
            args=["ffprobe"], returncode=0,
            stdout="channels=1\nsample_rate=44100\n", stderr="",
        )
        with mock.patch("subprocess.run", return_value=fake):
            sr, ch = _probe_audio_stream_params("dummy.mp3")
        assert sr == 44100
        assert ch == 1


# ----------------------------------------------------------------------
# ASS shift result verification
# ----------------------------------------------------------------------

class TestAssShiftResult:
    def test_multi_segment_ass_shift(self, sample_ass, shift_file, tmp_path):
        out_path = str(tmp_path / "output.ass")
        result = apply_shift(sample_ass, shift_file, out_path)
        assert result.success
        assert result.num_segments == 3

        # Verify the output has correct shifts applied
        from sushibee.utils.ass_parser import AssScript
        script = AssScript.from_file(out_path)
        # 50s → segment 1 (0-104.5), shift = -0.176 (serialized at centisecond precision)
        assert script.events[0].start == pytest.approx(50.0 - 0.176, abs=0.01)
        # 120s → segment 2 (105-1445.5), shift = -5.098
        assert script.events[1].start == pytest.approx(120.0 - 5.098, abs=0.01)

    def test_single_segment_ass_shift(self, sample_ass, single_shift_file, tmp_path):
        out_path = str(tmp_path / "output.ass")
        result = apply_shift(sample_ass, single_shift_file, out_path)
        assert result.success

        from sushibee.utils.ass_parser import AssScript
        script = AssScript.from_file(out_path)
        # All events shifted by -0.5
        assert script.events[0].start == pytest.approx(49.5)
        assert script.events[1].start == pytest.approx(119.5)


# ----------------------------------------------------------------------
# SRT shift result verification
# ----------------------------------------------------------------------

class TestSrtShiftResult:
    def test_multi_segment_srt_shift(self, sample_srt, shift_file, tmp_path):
        out_path = str(tmp_path / "output.srt")
        result = apply_shift(sample_srt, shift_file, out_path)
        assert result.success
        assert result.num_segments == 3

        from sushibee.utils.srt_parser import SrtScript
        script = SrtScript.from_file(out_path)
        assert script.events[0].start == pytest.approx(50.0 - 0.176)
        assert script.events[1].start == pytest.approx(120.0 - 5.098)


# ----------------------------------------------------------------------
# Audio/Video tests (require ffmpeg)
# ----------------------------------------------------------------------

@pytest.mark.skipif(not FFMPEG_AVAILABLE, reason="ffmpeg/ffprobe not available")
class TestAudioShift:
    def _generate_test_audio(self, path, duration=5.0):
        """Generate a short test audio file using ffmpeg."""
        subprocess.run(
            ["ffmpeg", "-y",
             "-f", "lavfi",
             "-i", f"sine=frequency=440:duration={duration}",
             "-ac", "2",
             "-ar", "44100",
             path],
            capture_output=True, check=True,
        )

    def test_audio_single_segment_zero_shift(self, tmp_path, single_shift_file):
        # Modify shift file to have shift=0
        shift_path = tmp_path / "zero_shift.txt"
        shift_path.write_text("0.0 9999.0 0.0\n", encoding="utf-8")

        audio_in = str(tmp_path / "input.wav")
        self._generate_test_audio(audio_in, duration=5.0)

        audio_out = str(tmp_path / "output.wav")
        result = apply_shift(audio_in, str(shift_path), audio_out)
        assert result.success
        assert os.path.exists(audio_out)

    def test_audio_single_segment_positive_shift(self, tmp_path):
        shift_path = tmp_path / "pos_shift.txt"
        shift_path.write_text("0.0 9999.0 0.5\n", encoding="utf-8")

        audio_in = str(tmp_path / "input.wav")
        self._generate_test_audio(audio_in, duration=3.0)

        audio_out = str(tmp_path / "output.wav")
        result = apply_shift(audio_in, str(shift_path), audio_out)
        assert result.success
        assert os.path.exists(audio_out)

    def test_audio_single_segment_negative_shift(self, tmp_path):
        shift_path = tmp_path / "neg_shift.txt"
        shift_path.write_text("0.0 9999.0 -0.5\n", encoding="utf-8")

        audio_in = str(tmp_path / "input.wav")
        self._generate_test_audio(audio_in, duration=3.0)

        audio_out = str(tmp_path / "output.wav")
        result = apply_shift(audio_in, str(shift_path), audio_out)
        assert result.success
        assert os.path.exists(audio_out)

    def _probe_duration(self, path):
        r = subprocess.run(
            ["ffprobe", "-v", "quiet", "-show_entries", "format=duration", "-of", "csv=p=0", path],
            capture_output=True, text=True, check=True,
        )
        return float(r.stdout.strip())

    def _probe_codec(self, path):
        r = subprocess.run(
            ["ffprobe", "-v", "quiet", "-select_streams", "a:0",
             "-show_entries", "stream=codec_name", "-of", "csv=p=0", path],
            capture_output=True, text=True, check=True,
        )
        return r.stdout.strip()

    def _dominant_freq_and_rms(self, media_path, start_sec, dur_sec, tmp_path):
        import numpy as np
        import wave

        wav_out = str(tmp_path / f"probe_{start_sec:.2f}.wav")
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-ss", f"{start_sec:.3f}", "-t", f"{dur_sec:.3f}",
                "-i", media_path, "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
                wav_out,
            ],
            check=True, capture_output=True,
        )
        with wave.open(wav_out, "rb") as wf:
            raw = wf.readframes(wf.getnframes())
            sr = wf.getframerate()
        samples = np.frombuffer(raw, dtype=np.int16).astype(np.float64) / 32768.0
        rms = float(np.sqrt(np.mean(samples ** 2))) if samples.size else 0.0
        if rms < 0.01:
            return 0.0, rms
        spectrum = np.abs(np.fft.rfft(samples))
        freqs = np.fft.rfftfreq(len(samples), d=1.0 / sr)
        return float(freqs[int(np.argmax(spectrum))]), rms

    def test_audio_multi_segment_m4a_and_mp3_acoustic_accuracy(self, tmp_path):
        """Multi-segment mixed +/- shifts from MP3 → M4A & MP3 with FFT verification."""
        # Build 12s MP3 with 3 distinct frequency segments: 0-4s=440Hz, 4-8s=880Hz, 8-12s=1320Hz
        src_mp3 = str(tmp_path / "source_3tone.mp3")
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
                "-f", "lavfi", "-i", "sine=frequency=880:duration=4",
                "-f", "lavfi", "-i", "sine=frequency=1320:duration=4",
                "-filter_complex", "[0:a][1:a][2:a]concat=n=3:v=0:a=1[out]",
                "-map", "[out]", "-ac", "2", "-ar", "44100", "-c:a", "libmp3lame", "-b:a", "192k",
                src_mp3,
            ],
            check=True, capture_output=True,
        )

        # Seg 0 [0, 4]: +1.0s → B[1.0, 3.5] (trimmed by Seg 1 starting at B=3.5)
        # Seg 1 [4, 8]: -0.5s → B[3.5, 7.5]
        # Seg 2 [8, 12]: +0.5s → B[8.5, 12.5] (1.0s silence gap at B[7.5, 8.5])
        # Target B duration = 13.5s → 1.0s tail silence pad B[12.5, 13.5]
        shift_path = tmp_path / "multi_shift.txt"
        shift_path.write_text(
            "# EP999 A日→B日 偏移值\n"
            "# A日时长: 12.000s, B日时长: 13.500s\n"
            "0.000 3.500 1.000\n"
            "4.000 7.500 -0.500\n"
            "8.000 12.000 0.500\n",
            encoding="utf-8",
        )

        out_m4a = str(tmp_path / "aligned.m4a")
        res_m4a = apply_shift(src_mp3, str(shift_path), out_m4a)
        assert res_m4a.success, res_m4a.error
        assert self._probe_codec(out_m4a) == "aac"
        assert self._probe_duration(out_m4a) == pytest.approx(13.5, abs=0.12)

        # Verify acoustic positions via FFT:
        _, rms_head = self._dominant_freq_and_rms(out_m4a, 0.2, 0.6, tmp_path)
        freq_seg0, rms_seg0 = self._dominant_freq_and_rms(out_m4a, 1.5, 1.5, tmp_path)
        freq_seg1, rms_seg1 = self._dominant_freq_and_rms(out_m4a, 4.0, 2.5, tmp_path)
        _, rms_gap = self._dominant_freq_and_rms(out_m4a, 7.7, 0.6, tmp_path)
        freq_seg2, rms_seg2 = self._dominant_freq_and_rms(out_m4a, 9.0, 2.5, tmp_path)
        _, rms_tail = self._dominant_freq_and_rms(out_m4a, 12.7, 0.6, tmp_path)

        assert rms_head < 0.005
        assert rms_seg0 > 0.03 and freq_seg0 == pytest.approx(440.0, abs=15.0)
        assert rms_seg1 > 0.03 and freq_seg1 == pytest.approx(880.0, abs=15.0)
        assert rms_gap < 0.005
        assert rms_seg2 > 0.03 and freq_seg2 == pytest.approx(1320.0, abs=15.0)
        assert rms_tail < 0.005

        # Also verify MP3 output format
        out_mp3 = str(tmp_path / "aligned.mp3")
        res_mp3 = apply_shift(src_mp3, str(shift_path), out_mp3)
        assert res_mp3.success, res_mp3.error
        assert self._probe_codec(out_mp3) == "mp3"
        assert self._probe_duration(out_mp3) == pytest.approx(13.5, abs=0.12)

    def test_audio_split_episode_merge_and_tail_trim(self, tmp_path):
        """Split-episode [part1.mp3, part2.mp3] merge + shift + tail trim."""
        p1 = str(tmp_path / "part1.mp3")
        p2 = str(tmp_path / "part2.mp3")
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
             "-ac", "2", "-ar", "44100", p1],
            check=True, capture_output=True,
        )
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=880:duration=4",
             "-ac", "2", "-ar", "44100", p2],
            check=True, capture_output=True,
        )
        shift_path = tmp_path / "split_shift.txt"
        shift_path.write_text("0.000 2.500 0.000\n3.000 7.000 0.500\n", encoding="utf-8")

        out_m4a = str(tmp_path / "split_out.m4a")
        # Merged shifted end = 7.5s; explicit target_duration=6.0s tests tail trim
        res = apply_shift([p1, p2], str(shift_path), out_m4a, target_duration=6.0)
        assert res.success, res.error
        assert self._probe_duration(out_m4a) == pytest.approx(6.0, abs=0.12)

        freq1, _ = self._dominant_freq_and_rms(out_m4a, 0.5, 1.5, tmp_path)
        _, rms_gap = self._dominant_freq_and_rms(out_m4a, 3.1, 0.3, tmp_path)
        freq2, _ = self._dominant_freq_and_rms(out_m4a, 4.0, 1.5, tmp_path)
        assert freq1 == pytest.approx(440.0, abs=15.0)
        assert rms_gap < 0.01
        assert freq2 == pytest.approx(880.0, abs=15.0)

    def test_audio_cjk_path_spaces_quotes_and_invalid_params(self, tmp_path):
        cjk_dir = tmp_path / "柯南 '台配' 测试"
        cjk_dir.mkdir()
        src = str(cjk_dir / "01-云霄飞车 '测试'.wav")
        self._generate_test_audio(src, duration=2.0)
        shift_path = cjk_dir / "EP1 '偏移'.txt"
        shift_path.write_text("0.000 2.000 0.500\n", encoding="utf-8")
        out_m4a = str(cjk_dir / "输出 EP1.m4a")

        res = apply_shift(src, str(shift_path), out_m4a, target_duration=2.5)
        assert res.success, res.error
        assert self._probe_duration(out_m4a) == pytest.approx(2.5, abs=0.12)
        # No leftover temp files in output directory
        assert not any(f.startswith(".sushibee_tmp_") for f in os.listdir(cjk_dir))

        bad = apply_shift(src, str(shift_path), out_m4a, sample_rate=0)
        assert not bad.success
        assert "sample_rate" in (bad.error or "")


class TestPlanAudioTimeline:
    def test_ep1_realistic_multi_segment(self):
        """Verify EP1-style shift timeline math (no double-trimming!)."""
        segs = [
            ShiftSegment(0.0, 104.5, -0.176),
            ShiftSegment(105.0, 1445.5, -5.098),
            ShiftSegment(1446.0, 1492.5, -4.889),
        ]
        actions = plan_audio_timeline(segs, src_duration=1493.077, target_duration=1496.571)
        # Total destination span must equal 1496.571s
        assert actions[0].dst_start == pytest.approx(0.0)
        assert actions[-1].dst_end == pytest.approx(1496.571, abs=1e-3)
        # Verify continuity (no gaps/overlaps between actions)
        for a, b in zip(actions, actions[1:]):
            assert a.dst_end == pytest.approx(b.dst_start, abs=1e-6)
        # Verify Seg 1 starts at exact B = 105.0 - 5.098 = 99.902 from A = 105.0
        slices = [a for a in actions if a.kind == "slice"]
        assert len(slices) == 3
        assert slices[0].src_start == pytest.approx(0.176, abs=1e-3)
        assert slices[0].dst_end == pytest.approx(99.902, abs=1e-3)
        assert slices[1].src_start == pytest.approx(105.0, abs=1e-3)
        assert slices[1].dst_start == pytest.approx(99.902, abs=1e-3)
        assert slices[2].src_start == pytest.approx(1446.0, abs=1e-3)
        assert slices[2].dst_start == pytest.approx(1441.111, abs=1e-3)
        # Verify silence gap of 0.209s between slices[1] and slices[2]
        silences = [a for a in actions if a.kind == "silence"]
        assert any(pytest.approx(0.209, abs=1e-3) == s.duration for s in silences)
        # Verify tail padding to 1496.571s
        assert actions[-1].kind == "silence"
        assert actions[-1].dst_end == pytest.approx(1496.571, abs=1e-3)

    def test_unsorted_and_equal_shift_coalescing(self):
        segs = [
            ShiftSegment(50.0, 100.0, -1.0),
            ShiftSegment(0.0, 50.0, -1.0),
        ]
        actions = plan_audio_timeline(segs, src_duration=100.0)
        # Coalesced into a single continuous slice (no artificial cut seam)
        assert len(actions) == 1
        assert actions[0].kind == "slice"
        assert actions[0].src_start == pytest.approx(1.0)
        assert actions[0].src_end == pytest.approx(100.0)

    def test_negative_shift_exceeding_duration_emits_target_silence(self):
        segs = [ShiftSegment(0.0, 5.0, -10.0)]
        actions = plan_audio_timeline(segs, src_duration=5.0, target_duration=3.0)
        assert len(actions) == 1
        assert actions[0].kind == "silence"
        assert actions[0].duration == pytest.approx(3.0)

    def test_empty_segments_with_target_duration(self):
        actions = plan_audio_timeline([], src_duration=10.0, target_duration=4.0)
        assert len(actions) == 1
        assert actions[0].kind == "silence"
        assert actions[0].duration == pytest.approx(4.0)

    def test_fallback_ranges_carve_out_slice_and_silence(self):
        segs = [ShiftSegment(0.0, 10.0, 0.0)]
        actions = plan_audio_timeline(
            segs,
            src_duration=10.0,
            target_duration=15.0,
            fallback_ranges=[(8.0, 15.0)],
        )
        assert [a.kind for a in actions] == ["slice", "fallback"]
        assert actions[0].dst_start == pytest.approx(0.0)
        assert actions[0].dst_end == pytest.approx(8.0)
        assert actions[0].src_start == pytest.approx(0.0)
        assert actions[0].src_end == pytest.approx(8.0)
        assert actions[1].dst_start == pytest.approx(8.0)
        assert actions[1].dst_end == pytest.approx(15.0)


@pytest.mark.skipif(not FFMPEG_AVAILABLE, reason="ffmpeg/ffprobe not available")
class TestAudioFallbackFill:
    def _gen_tone_wav(self, path, freq: float, duration: float):
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-f", "lavfi",
                "-i", f"sine=frequency={freq}:sample_rate=48000:duration={duration}",
                "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le",
                path,
            ],
            check=True,
            capture_output=True,
        )

    def _window_rms(self, wav_path: str, start_sec: float, dur_sec: float) -> float:
        import struct
        import wave

        with wave.open(wav_path, "rb") as wf:
            sr = wf.getframerate()
            wf.setpos(int(start_sec * sr))
            raw = wf.readframes(int(dur_sec * sr))
            samples = struct.unpack(f"<{len(raw) // 2}h", raw)
            return (sum(s * s for s in samples) / max(1, len(samples))) ** 0.5 / 32768.0

    def test_tail_gap_auto_fills_from_b_jp_fallback(self, tmp_path):
        src_wav = str(tmp_path / "a_tw.wav")
        fb_wav = str(tmp_path / "b_jp.wav")
        out_wav = str(tmp_path / "out.wav")
        self._gen_tone_wav(src_wav, freq=440.0, duration=4.0)
        self._gen_tone_wav(fb_wav, freq=880.0, duration=8.0)

        shift_path = tmp_path / "ep_shift.txt"
        shift_path.write_text(
            "# A日时长: 4.000s, B日时长: 8.000s\n"
            "0.000 4.000 0.000\n",
            encoding="utf-8",
        )
        res = apply_shift(
            src_wav,
            str(shift_path),
            out_wav,
            target_duration=8.0,
            fallback_audio_path=fb_wav,
            fallback_min_gap_sec=1.5,
        )
        assert res.success, res.error
        assert len(res.fallback_ranges) == 1
        assert res.fallback_ranges[0] == pytest.approx((4.0, 8.0), abs=0.05)
        # Both body [1..3s] and fallback tail [5..7s] must have full signal energy (zero dead silence)
        assert self._window_rms(out_wav, 1.0, 2.0) > 0.04
        assert self._window_rms(out_wav, 5.0, 2.0) > 0.04

    def test_explicit_fallback_ranges_header_overrides_bad_tail(self, tmp_path):
        src_wav = str(tmp_path / "a_tw.wav")
        fb_wav = str(tmp_path / "b_jp.wav")
        out_wav = str(tmp_path / "out_override.wav")
        # Silent A_tw tail vs audible B_jp tail
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                "-t", "6.0", "-c:a", "pcm_s16le", src_wav,
            ],
            check=True,
            capture_output=True,
        )
        self._gen_tone_wav(fb_wav, freq=660.0, duration=6.0)
        shift_path = tmp_path / "ep_fb_header.txt"
        shift_path.write_text(
            "# fallback_ranges: 3.000-6.000\n"
            "# A日时长: 6.000s, B日时长: 6.000s\n"
            "0.000 6.000 0.000\n",
            encoding="utf-8",
        )
        res = apply_shift(
            src_wav,
            str(shift_path),
            out_wav,
            target_duration=6.0,
            fallback_audio_path=fb_wav,
        )
        assert res.success, res.error
        assert res.fallback_ranges == [(3.0, 6.0)]
        assert self._window_rms(out_wav, 0.5, 2.0) < 0.001
        assert self._window_rms(out_wav, 3.5, 2.0) > 0.04


@pytest.mark.skipif(not FFMPEG_AVAILABLE, reason="ffmpeg/ffprobe not available")
class TestVideoShift:
    def _generate_test_video(self, path, duration=5.0):
        """Generate a short test video file using ffmpeg."""
        subprocess.run(
            ["ffmpeg", "-y",
             "-f", "lavfi",
             "-i", f"testsrc=duration={duration}:size=320x240:rate=30",
             "-f", "lavfi",
             "-i", f"sine=frequency=440:duration={duration}",
             "-c:v", "libx264",
             "-c:a", "aac",
             "-shortest",
             path],
            capture_output=True, check=True,
        )

    def test_video_zero_shift(self, tmp_path):
        shift_path = tmp_path / "zero_shift.txt"
        shift_path.write_text("0.0 9999.0 0.0\n", encoding="utf-8")

        video_in = str(tmp_path / "input.mp4")
        self._generate_test_video(video_in, duration=3.0)

        video_out = str(tmp_path / "output.mp4")
        result = apply_shift(video_in, str(shift_path), video_out)
        assert result.success
        assert os.path.exists(video_out)

    def test_video_negative_shift(self, tmp_path):
        shift_path = tmp_path / "neg_shift.txt"
        shift_path.write_text("0.0 9999.0 -1.0\n", encoding="utf-8")

        video_in = str(tmp_path / "input.mp4")
        self._generate_test_video(video_in, duration=5.0)

        video_out = str(tmp_path / "output.mp4")
        result = apply_shift(video_in, str(shift_path), video_out)
        assert result.success
        assert os.path.exists(video_out)

    def test_video_positive_shift_and_in_place_safe(self, tmp_path):
        shift_path = tmp_path / "pos_shift.txt"
        shift_path.write_text("0.0 9999.0 0.5\n", encoding="utf-8")

        video_path = str(tmp_path / "inplace.mp4")
        self._generate_test_video(video_path, duration=3.0)
        orig_size = os.path.getsize(video_path)
        assert orig_size > 0

        # In-place shift (output == input) must succeed via atomic temp file
        result = apply_shift(video_path, str(shift_path), video_path)
        assert result.success, result.error
        assert os.path.getsize(video_path) > 0

    def test_video_missing_input_clean_error(self, tmp_path):
        shift_path = tmp_path / "s.txt"
        shift_path.write_text("0.0 10.0 -0.5\n", encoding="utf-8")
        result = apply_shift(
            str(tmp_path / "missing.mp4"),
            str(shift_path),
            str(tmp_path / "out.mp4"),
        )
        assert not result.success
        assert isinstance(result.error, str)
        assert "not found" in result.error.lower()


# ----------------------------------------------------------------------
# Extension set tests
# ----------------------------------------------------------------------

class TestExtensionSets:
    def test_audio_extensions(self):
        assert ".mp3" in AUDIO_EXTENSIONS
        assert ".m4a" in AUDIO_EXTENSIONS
        assert ".wav" in AUDIO_EXTENSIONS
        assert ".flac" in AUDIO_EXTENSIONS
        assert ".aac" in AUDIO_EXTENSIONS

    def test_video_extensions(self):
        assert ".mp4" in VIDEO_EXTENSIONS
        assert ".mkv" in VIDEO_EXTENSIONS
        assert ".avi" in VIDEO_EXTENSIONS

    def test_subtitle_extensions(self):
        assert ".ass" in SUBTITLE_EXTENSIONS
        assert ".srt" in SUBTITLE_EXTENSIONS
        assert ".ssa" in SUBTITLE_EXTENSIONS
        assert ".vtt" in SUBTITLE_EXTENSIONS

    def test_no_overlap(self):
        assert AUDIO_EXTENSIONS & VIDEO_EXTENSIONS == set()
        assert AUDIO_EXTENSIONS & SUBTITLE_EXTENSIONS == set()
        assert VIDEO_EXTENSIONS & SUBTITLE_EXTENSIONS == set()
