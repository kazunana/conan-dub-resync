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
