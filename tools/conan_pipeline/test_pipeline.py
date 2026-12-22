"""Unit tests for tools/conan_pipeline (subtitle_danmaku & qa_verifier)."""

from __future__ import annotations

import os
import sys
import wave

import numpy as np
import pytest

sys.path.insert(0, "/Users/dingyi/柯南/tools")

from conan_pipeline.qa_verifier import (
    _extract_multiband_features,
    _gcc_phat_lag,
    _multicue_envelope_lag,
)
from conan_pipeline.run_episode import _coarse_envelope, _locate_part_in_b
from conan_pipeline.subtitle_danmaku import (
    diff_against_reference_ass,
    sync_ass_parts,
    sync_srt_parts,
)
from sushibee.utils.ass_parser import AssScript
from sushibee.utils.srt_parser import SrtScript


def test_sync_ass_parts_scales_1080p_and_drops_cut_zone(tmp_path):
    """Verify 1920x1080 scaling, split time_offset, cut-zone drop, and SRT export."""
    p1 = tmp_path / "p1.ass"
    p2 = tmp_path / "p2.ass"
    header = (
        "[Script Info]\nPlayResX: 640\nPlayResY: 360\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: Default,Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,1,0,2,10,10,15,1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    # Part 1 (duration 120s):
    #   - 0.2..0.5s: cut by leading -1.0s shift -> dropped_negative
    #   - 50..52s: kept in Seg 0 (-1.0s) -> 49..51s, pos(320,180) -> pos(960.0,540.0)
    #   - 102..103s: inside excised cut zone (Seg 0 ends on B at 105-5=100 -> A[101..105] excised!) -> dropped_cut_zone
    p1.write_text(
        header
        + "Dialogue: 0,0:00:00.20,0:00:00.50,Default,,0,0,0,,HeadCut\n"
        + "Dialogue: 0,0:00:50.00,0:00:52.00,Default,,0,0,0,,{\\pos(320,180)}KeptPart1\n"
        + "Dialogue: 0,0:01:42.00,0:01:43.00,Default,,0,0,0,,InsideCutZone\n",
        encoding="utf-8-sig",
    )
    # Part 2 (starts at time_offset=120s):
    #   - 10..12s -> src 130..132s -> Seg 1 (-5.0s) -> B 125..127s
    p2.write_text(
        header
        + "Dialogue: 0,0:00:10.00,0:00:12.00,Default,,0,0,0,,{\\move(640,100,0,100)}KeptPart2\n",
        encoding="utf-8-sig",
    )

    shift_file = tmp_path / "shift.txt"
    shift_file.write_text(
        "# A日时长: 240.000s, B日时长: 235.000s\n"
        "0.000 104.500 -1.000\n"
        "105.000 240.000 -5.000\n",
        encoding="utf-8",
    )

    out_ass = str(tmp_path / "out.ass")
    out_srt = str(tmp_path / "out.srt")
    st = sync_ass_parts(
        [str(p1), str(p2)],
        str(shift_file),
        out_ass,
        part_durations=[120.0, 120.0],
        target_duration=235.0,
        output_srt_path=out_srt,
        scale_to_1080p=True,
    )

    assert st.kept_events == 2
    assert st.dropped_negative == 1
    assert st.dropped_cut_zone == 1
    assert st.play_res_src == (640, 360)
    assert st.play_res_dst == (1920, 1080)

    script = AssScript.from_file(out_ass)
    header_txt = "\n".join(script.header)
    assert "PlayResX: 1920" in header_txt
    assert "PlayResY: 1080" in header_txt
    assert ",60," in header_txt  # Fontsize 20 * 3 = 60

    assert script.events[0].start == pytest.approx(49.0, abs=0.02)
    assert "\\pos(960.0,540.0)" in script.events[0].rest
    assert script.events[1].start == pytest.approx(125.0, abs=0.02)
    assert "\\move(1920.0,300.0,0.0,300.0)" in script.events[1].rest

    srt = SrtScript.from_file(out_srt)
    assert len(srt.events) == 2
    assert srt.events[0].text == "KeptPart1"
    assert srt.events[1].text == "KeptPart2"


def test_gcc_phat_and_multicue_lag_recovery():
    """Verify both same-language GCC-PHAT and cross-language multi-cue lag estimators."""
    sr = 12000
    dur = 25.0
    rng = np.random.default_rng(7)
    t = np.arange(int(sr * dur)) / sr

    # Shared BGM/SFX pulse train + modulated harmonics
    shared_bgm = np.zeros_like(t)
    for beat_t in np.arange(1.0, 23.0, 1.3):
        idx = int(beat_t * sr)
        n_b = int(0.35 * sr)
        tt = np.arange(n_b) / sr
        burst = np.exp(-6 * tt) * (
            0.5 * np.sin(2 * np.pi * (180 + 40 * beat_t) * tt)
            + 0.3 * np.sin(2 * np.pi * 1200 * tt)
            + 0.2 * rng.standard_normal(n_b)
        )
        shared_bgm[idx : idx + n_b] += burst

    # Known lag: test track is LATE by +0.320s (+320ms) relative to ref
    true_lag = 0.320
    shift_samp = int(true_lag * sr)
    sig_ref = shared_bgm.copy()
    sig_same_delayed = np.concatenate([np.zeros(shift_samp), shared_bgm[:-shift_samp]])

    # 1. Same-language GCC-PHAT (within 5ms)
    lag_rt, pk_rt, z_rt = _gcc_phat_lag(sig_ref, sig_same_delayed, sr, max_lag_sec=1.5)
    assert lag_rt == pytest.approx(true_lag, abs=0.005)
    assert z_rt > 20.0

    # 2. Cross-language multi-cue (add DIFFERENT uncorrelated voice-band noise to ref & test!)
    voice_jp = 0.25 * rng.standard_normal(len(t))
    voice_tw = 0.25 * rng.standard_normal(len(t))
    f_ref, fps = _extract_multiband_features((sig_ref + voice_jp).astype(np.float32), sr)
    f_tw, _ = _extract_multiband_features((sig_same_delayed + voice_tw).astype(np.float32), sr)
    lag_tw, pk_tw, z_tw = _multicue_envelope_lag(f_ref, f_tw, fps, max_lag_sec=2.0)
    assert lag_tw == pytest.approx(true_lag, abs=0.025)
    assert z_tw > 6.0


def test_locate_part_in_b_recovers_split_special_offset(tmp_path):
    """Verify coarse FFT anchor recovers Part 2 start offset inside a long B special."""
    sr = 12000
    rng = np.random.default_rng(123)
    # Build 200s B special with non-periodic random speech/BGM bursts
    dur_b = 200.0
    t_b = np.arange(int(sr * dur_b)) / sr
    sig_b = np.zeros_like(t_b, dtype=np.float32)
    cur = 0.5
    while cur < dur_b - 2.0:
        i = int(cur * sr)
        dur_burst = float(rng.uniform(0.15, 1.2))
        n = int(dur_burst * sr)
        tt = np.arange(n) / sr
        freq = float(rng.uniform(220.0, 1400.0))
        amp = float(rng.uniform(0.2, 0.8))
        sig_b[i : i + n] += (amp * np.sin(2 * np.pi * freq * tt) + 0.2 * amp * rng.standard_normal(n)).astype(np.float32)
        cur += dur_burst + float(rng.uniform(0.2, 2.5))

    # Part 2: 15s fake OP + B[110s .. 190s] (total 95s -> true coarse_b_start = 110 - 15 = 95s)
    fake_op = (0.15 * rng.standard_normal(int(15.0 * sr))).astype(np.float32)
    part2 = np.concatenate([fake_op, sig_b[int(110.0 * sr) : int(190.0 * sr)]])

    part2_wav = str(tmp_path / "part2.wav")
    with wave.open(part2_wav, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes((np.clip(part2, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes())

    b_env, fps = _coarse_envelope(sig_b, sr)
    est = _locate_part_in_b(part2_wav, b_env, fps, dur_part=len(part2) / sr, dur_b=dur_b)
    assert est == pytest.approx(95.0, abs=1.0)


def test_fit_piecewise_physical_model_recovers_ntsc_slope_and_eyecatch_jump():
    """Verify exact DP recovers 24->23.976fps slope + mid-episode cut + rejects outliers."""
    from conan_pipeline.refiners import NTSC_SLOPE, compose_refined_segments, fit_piecewise_physical_model
    from sushibee.models.config import ShiftSegment

    rng = np.random.default_rng(42)
    times = np.arange(30.0, 1450.0, 25.0)
    lags = []
    for t in times:
        base_off = -0.050 if t < 950.0 else +1.420
        lag = base_off - NTSC_SLOPE * t + float(rng.normal(0.0, 0.012))
        lags.append(lag)
    # Inject 2 huge outliers
    lags[5] += 1.8
    lags[30] -= 1.5

    slope, pieces, mad_ms = fit_piecewise_physical_model(times, lags, dur_b=1496.0, max_cuts=2)
    assert slope == pytest.approx(-NTSC_SLOPE, abs=1e-6)
    assert len(pieces) == 2
    assert 920.0 <= pieces[0].b_end <= 980.0
    assert pieces[0].offset_sec == pytest.approx(-0.050, abs=0.025)
    assert pieces[1].offset_sec == pytest.approx(1.420, abs=0.025)
    assert mad_ms < 25.0

    # Verify compose_refined_segments yields exact stretched-A shifts
    base_segs = [ShiftSegment(0.0, 1490.0, -5.0)]
    sr_fac, new_segs = compose_refined_segments(base_segs, slope, pieces)
    assert sr_fac == pytest.approx(1000.0 / 1001.0, abs=1e-6)
    assert len(new_segs) == 2
    # Jump between Piece 1 and Piece 2 should be ≈ -1.470s
    assert (new_segs[1][2] - new_segs[0][2]) == pytest.approx(-1.470, abs=0.04)


def test_fit_piecewise_physical_model_constant_offset_no_spurious_slope():
    """Verify pure constant offset (+340ms) selects slope=0 and 1 piece."""
    from conan_pipeline.refiners import fit_piecewise_physical_model

    rng = np.random.default_rng(99)
    times = np.arange(30.0, 1450.0, 30.0)
    lags = [0.340 + float(rng.normal(0.0, 0.015)) for _ in times]
    slope, pieces, mad_ms = fit_piecewise_physical_model(times, lags, dur_b=1496.0)
    assert slope == 0.0
    assert len(pieces) == 1
    assert pieces[0].offset_sec == pytest.approx(0.340, abs=0.02)
    assert mad_ms < 25.0


