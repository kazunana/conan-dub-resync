"""Integration test verifying bundled sushi.py works natively on Python 3.12 + NumPy 2.x."""

from __future__ import annotations

import shutil
import wave

import numpy as np
import pytest

from sushibee.core.shift_calculator import ShiftCalculator, SushiConfig

FFMPEG_AVAILABLE = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


def _write_pcm_wav(path: str, samples: np.ndarray, sample_rate: int = 12000) -> None:
    clipped = np.clip(samples, -1.0, 1.0)
    pcm = (clipped * 32767.0).astype(np.int16)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())


@pytest.mark.skipif(not FFMPEG_AVAILABLE, reason="ffmpeg/ffprobe not available")
def test_real_sushi_py312_recovers_known_shift(tmp_path):
    """Run real sushi.py on synthetic 12kHz broadband WAVs with a known +1.50s shift."""
    sr = 12000
    dur = 20.0
    rng = np.random.default_rng(42)
    t = np.arange(int(sr * dur)) / sr

    # Non-repeating broadband modulated signal (so template matching is uniquely peaked)
    signal_a = (
        0.35 * np.sin(2 * np.pi * (220 + 60 * t) * t)
        + 0.25 * np.sin(2 * np.pi * (500 + 35 * np.sin(0.7 * t)) * t)
        + 0.20 * rng.standard_normal(len(t))
    )

    # B is A delayed by +1.50 seconds (1.5s silence prepended)
    shift_true = 1.50
    pad_samples = int(sr * shift_true)
    signal_b = np.concatenate([np.zeros(pad_samples), signal_a])

    src_wav = str(tmp_path / "src_12k.wav")
    dst_wav = str(tmp_path / "dst_12k.wav")
    _write_pcm_wav(src_wav, signal_a, sr)
    _write_pcm_wav(dst_wav, signal_b, sr)

    calc = ShiftCalculator(
        config=SushiConfig(probe_interval=0.5, window=10, max_window=20, timeout=120)
    )
    res = calc.calculate(
        src_wav=src_wav,
        dst_wav=dst_wav,
        work_dir=str(tmp_path / "work"),
        episode="EP_TEST",
    )

    assert res.valid_count > 0
    assert res.valid_ratio >= 0.85
    assert len(res.segments) >= 1
    # Median shift across main segment should recover +1.50s within 50ms
    assert res.segments[-1][2] == pytest.approx(shift_true, abs=0.05)


@pytest.mark.skipif(not FFMPEG_AVAILABLE, reason="ffmpeg/ffprobe not available")
def test_real_sushi_py312_negative_shift_clamps_ass_timestamps(tmp_path):
    """Real sushi.py with negative shift must recover -1.25s and never write -1:59:... times."""
    sr = 12000
    dur = 20.0
    rng = np.random.default_rng(123)
    t = np.arange(int(sr * dur)) / sr
    signal_b = (
        0.35 * np.sin(2 * np.pi * (260 + 55 * t) * t)
        + 0.25 * np.sin(2 * np.pi * (620 + 40 * np.sin(0.9 * t)) * t)
        + 0.20 * rng.standard_normal(len(t))
    )
    # A has 1.25s extra head compared to B -> shift A->B is -1.25s
    shift_true = -1.25
    pad_samples = int(sr * abs(shift_true))
    signal_a = np.concatenate([np.zeros(pad_samples), signal_b])

    src_wav = str(tmp_path / "src_neg.wav")
    dst_wav = str(tmp_path / "dst_neg.wav")
    _write_pcm_wav(src_wav, signal_a, sr)
    _write_pcm_wav(dst_wav, signal_b, sr)

    work_dir = tmp_path / "work_neg"
    calc = ShiftCalculator(
        config=SushiConfig(probe_interval=0.5, window=10, max_window=20, timeout=120)
    )
    res = calc.calculate(
        src_wav=src_wav,
        dst_wav=dst_wav,
        work_dir=str(work_dir),
        episode="EP_NEG",
    )

    assert res.valid_count > 0
    assert res.segments[-1][2] == pytest.approx(shift_true, abs=0.05)
    shifted_ass = (work_dir / "probe_shifted.ass").read_text(encoding="utf-8-sig")
    assert "-1:59:" not in shifted_ass


def test_top_level_sushi_py3_hardening(tmp_path):
    """Verify Python 3.12 / NumPy 2.x fixes across sushi, wav, common, chapters, demux."""
    import logging
    import sys
    import warnings
    import sushibee.core.shift_calculator as sc_mod

    sushi_dir = sc_mod.os.path.dirname(sc_mod.os.path.dirname(sc_mod.os.path.dirname(sc_mod.__file__)))
    if sushi_dir not in sys.path:
        sys.path.insert(0, sushi_dir)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", DeprecationWarning)
        import chapters
        import common
        import demux
        import keyframes
        import subs
        import sushi
        import wav

    # No deprecated 'chunk' module warning
    assert not any("chunk" in str(w.message) for w in caught)

    # 1. Negative time formatting clamped to 0 (no -1:59:59)
    assert common.format_time(-1.5) == "0:00:00.00"
    assert common.format_srt_time(-1.5) == "00:00:00,000"

    # 2. Empty chapter XML/OGM returns [] instead of IndexError
    assert chapters.parse_xml_start_times("<Chapters></Chapters>") == []
    assert chapters.parse_ogm_start_times("") == []

    # 3. Keyframes ignores header lines before index 3
    assert keyframes.parse_scxvid_keyframes("i_header\n\n# comment\ni\np\ni\n") == [0, 2]

    # 4. ColoredLogFormatter updates _style._fmt on Python 3
    fmt = sushi.ColoredLogFormatter()
    rec = logging.LogRecord("test", logging.WARNING, "", 0, "hello", (), None)
    assert "WARNING: hello" in fmt.format(rec)

    # 5. Empty event helpers and sample rate <12000 guard
    assert sushi.detect_groups([]) == []
    sushi.fix_near_borders([])
    comment_only = [subs.AssEvent("Comment: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,note", 1)]
    assert sushi.prepare_search_groups(comment_only, 10.0, [], 0.4, 0.4) == []
    args = sushi.create_arg_parser().parse_args(
        ["--src", "a.wav", "--dst", "b.wav", "--sample-rate", "8000"]
    )
    with pytest.raises(common.SushiError, match="12000"):
        sushi.run(args)

    # 6. WavStream loads cleanly, clamps substreams, and rejects empty WAV
    sr = 12000
    wav_path = str(tmp_path / "tone.wav")
    _write_pcm_wav(wav_path, np.sin(np.linspace(0, 20, sr)), sr)
    ws = wav.WavStream(wav_path, sample_rate=sr)
    assert ws.duration_seconds == pytest.approx(1.0, abs=0.01)
    assert ws.get_substream(-999.0, 0.1).shape[1] > 0
    assert np.all(np.isfinite(ws.data))

    empty_wav = str(tmp_path / "empty.wav")
    _write_pcm_wav(empty_wav, np.zeros(0, dtype=np.float32), sr)
    with pytest.raises(common.SushiError):
        wav.WavStream(empty_wav, sample_rate=sr)

    # 7. Demuxer.cleanup ignores missing partial files; Timecodes handles blanks & v1 tail
    d = demux.Demuxer(wav_path)
    d._demux_audio = True
    d._audio_output_path = str(tmp_path / "does_not_exist.wav")
    d.cleanup()  # must not raise FileNotFoundError

    tc_v2 = demux.Timecodes.parse("# timecode format v2\n# comment\n0\n41.708\n\n83.417\n")
    assert len(tc_v2.times) == 3
    tc_v1 = demux.Timecodes.parse("# timecode format v1\nAssume 25.0\n0,9,25.0\n")
    # Frame 10 is at 0.4s, so timestamp 1.0s should be frame 25
    assert tc_v1.get_frame_number(1.0) == 25
