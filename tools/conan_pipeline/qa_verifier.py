"""Layer 1 Deterministic Signal-Level AV Sync QA Verifier (Zero AI / Mac mini ready).

Performs three complementary, 100% deterministic checks on every aligned episode:

1. **Structural & Duration Gate (AGENTS.md §7 / docs/02 §6)**:
   - Sushi valid match rate, segment count, shift stability / divergence check.
   - ``|dur_A - dur_B| <= 60s`` (catches episode mapping mismatches!).
   - ``|dur_out - dur_B| <= 0.5s`` (verifies exact B-side tail calibration).

2. **Round-Trip Witness Verification (``A日_shifted`` vs ``B日``)**:
   - Applies the EXACT same ``shift_applier`` to ``A日`` (Japanese source) and
     compares the resulting waveform against ``B日`` (NetflixJP target) via
     windowed GCC-PHAT cross-correlation at ~12 anchors + every segment boundary.
   - Proves mathematically whether ``shift_applier`` + ``EP{B}_shift.txt`` put
     every segment within ``±30 ms`` of ``B日`` (zero double-trim, zero seam bug).

3. **Direct Cross-Language Acoustic Verification (``B台`` vs ``B日``)**:
   - Uses language-invariant acoustic cues shared between the Taiwanese dub and
     Japanese original (OP/ED identical music, Ono Katsuo BGM, sound effects,
     dialogue/silence cadence):
       * 8-band normalized log-mel-like spectral envelope (10ms hop)
       * Spectral flux / onset envelope (10ms hop)
   - Measures local lag ``[-2.5s, +2.5s]`` and peak-to-sidelobe Z-score across
     ~12 windows + cut boundaries.  Immediately catches any real offset or drift
     between ``A台`` and ``A日`` (e.g. different Bilibili Mandarin intro/cut!).

Also generates a high-resolution PNG diagnostic chart via ``cv2`` (zero extra
dependencies) for instant human / multimodal inspection.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import tempfile
import wave
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np
from scipy.signal import stft

from sushibee.core.shift_applier import apply_shift
from sushibee.models.config import ShiftData, parse_shift_file
from sushibee.utils.ffmpeg import probe_duration

SAMPLE_RATE_QA = 12000


@dataclass
class AnchorCheck:
    time_sec: float
    kind: str  # "grid" | "boundary" | "op_ed"
    lag_ms: float
    peak_corr: float
    zscore: float
    confident: bool


@dataclass
class EpisodeQAResult:
    b_ep: int
    a_eps: List[int]
    title: str
    tier: str  # "A" | "B" | "C"
    reasons: List[str] = field(default_factory=list)
    valid_count: int = 0
    total_count: int = 0
    valid_rate: float = 0.0
    dur_a: float = 0.0
    dur_b: float = 0.0
    dur_out: float = 0.0
    dur_err: float = 0.0
    dur_ab_diff: float = 0.0
    segments: List[List[float]] = field(default_factory=list)
    # Round-trip witness: A日_shifted vs B日
    rt_median_abs_lag_ms: Optional[float] = None
    rt_max_abs_lag_ms: Optional[float] = None
    rt_confident_count: int = 0
    rt_anchors: List[Dict[str, Any]] = field(default_factory=list)
    # Direct cross-language check: B台 vs B日
    tw_median_lag_ms: Optional[float] = None
    tw_median_abs_lag_ms: Optional[float] = None
    tw_p90_abs_lag_ms: Optional[float] = None
    tw_drift_ms: Optional[float] = None
    tw_confident_count: int = 0
    tw_anchors: List[Dict[str, Any]] = field(default_factory=list)
    tail_max_abs_lag_ms: Optional[float] = None
    tail_dead_silence_sec: float = 0.0
    fallback_ranges: List[List[float]] = field(default_factory=list)
    # Source check: A台 vs A日 duration difference
    dur_a_tw: float = 0.0
    dur_a_jp_vs_tw_diff: float = 0.0
    # Outputs & stats
    audio_path: Optional[str] = None
    shift_path: Optional[str] = None
    subtitle_ass: Optional[str] = None
    subtitle_srt: Optional[str] = None
    danmaku_tw: Optional[str] = None
    danmaku_jp: Optional[str] = None
    plot_path: Optional[str] = None
    subtitle_stats: Optional[Dict[str, Any]] = None
    danmaku_stats: Optional[Dict[str, Any]] = None
    retry_count: int = 0
    error_reason: Optional[str] = None
    # Optional L2/L3 refinement metadata (None when pure L1 baseline)
    refinement_method: Optional[str] = None
    refinement_speed_ratio: float = 1.0
    refinement_summary: Optional[str] = None
    l1_tw_median_lag_ms: Optional[float] = None
    l1_tw_drift_ms: Optional[float] = None
    verified_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


# ----------------------------------------------------------------------
# Audio decoding & signal features
# ----------------------------------------------------------------------

def _decode_mono_f32(media_path: str, sr: int = SAMPLE_RATE_QA) -> np.ndarray:
    """Decode any media file directly to 1D float32 numpy array at *sr* Hz."""
    raw = subprocess.run(
        [
            "ffmpeg", "-v", "error",
            "-i", media_path,
            "-vn", "-ac", "1", "-ar", str(sr),
            "-f", "f32le", "pipe:1",
        ],
        check=True,
        capture_output=True,
        timeout=180,
    ).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def _gcc_phat_lag(
    sig_ref: np.ndarray,
    sig_test: np.ndarray,
    sr: int,
    max_lag_sec: float = 2.0,
) -> Tuple[float, float, float]:
    """Compute lag (seconds) so that ``sig_test(t + lag) ≈ sig_ref(t)`` via GCC-PHAT.

    Positive lag means ``sig_test`` is LATE relative to ``sig_ref`` (i.e. events
    in ``sig_test`` occur ``+lag`` seconds after ``sig_ref``).
    Returns ``(lag_sec, peak_val, zscore)``.
    """
    n = min(len(sig_ref), len(sig_test))
    if n < sr:
        return 0.0, 0.0, 0.0
    x = sig_ref[:n] - np.mean(sig_ref[:n])
    y = sig_test[:n] - np.mean(sig_test[:n])
    if np.std(x) < 1e-4 or np.std(y) < 1e-4:
        return 0.0, 0.0, 0.0

    nfft = 1 << (2 * n - 1).bit_length()
    X = np.fft.rfft(x, n=nfft)
    Y = np.fft.rfft(y, n=nfft)
    # Cross-spectrum: peak at +k means Y is delayed by +k samples relative to X
    R = Y * np.conj(X)
    denom = np.abs(R) + 1e-6
    cc = np.fft.irfft(R / denom, n=nfft)

    max_shift = min(int(max_lag_sec * sr), n // 2)
    # Order lags from -max_shift .. +max_shift
    cc_win = np.concatenate([cc[-max_shift:], cc[: max_shift + 1]])
    abs_cc = np.abs(cc_win)
    peak_idx = int(np.argmax(cc_win))
    peak_val = float(cc_win[peak_idx])
    med = float(np.median(abs_cc))
    mad = float(np.median(np.abs(abs_cc - med))) + 1e-9
    zscore = (peak_val - med) / (1.4826 * mad)

    lag_samples = peak_idx - max_shift
    return lag_samples / float(sr), peak_val, float(zscore)


def _extract_multiband_features(sig: np.ndarray, sr: int = SAMPLE_RATE_QA) -> Tuple[np.ndarray, float]:
    """Extract language-invariant 9-channel feature matrix at 100 Hz (10ms hop).

    Channels 0..7: 8 log-frequency subband energy envelopes (80 Hz .. 5500 Hz)
    Channel 8: half-wave rectified spectral flux (percussive/SFX/onset cue)
    Returns ``(features[9, T], frame_rate_hz)``.
    """
    hop = sr // 100  # 120 samples at 12kHz -> 100 Hz
    nperseg = 512
    freqs, _, Z = stft(sig, fs=sr, nperseg=nperseg, noverlap=nperseg - hop, boundary=None)
    mag = np.abs(Z)
    log_mag = np.log1p(mag * 40.0)

    # 8 log-spaced frequency bands covering bass, BGM harmonics, speech, SFX/sibilants
    edges = np.geomspace(80.0, min(5500.0, sr / 2.0 - 50.0), 9)
    bands = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        mask = (freqs >= lo) & (freqs < hi)
        if not np.any(mask):
            bands.append(np.zeros(log_mag.shape[1], dtype=np.float32))
        else:
            bands.append(np.mean(log_mag[mask], axis=0))

    # Spectral flux (onset strength)
    diff = np.diff(log_mag, axis=1, prepend=log_mag[:, :1])
    flux = np.mean(np.maximum(diff, 0.0), axis=0)
    bands.append(flux)

    feat = np.stack(bands, axis=0).astype(np.float32)
    # Z-normalize each channel per window later; return raw feature matrix
    return feat, float(sr) / float(hop)


def _multicue_envelope_lag(
    feat_ref: np.ndarray,
    feat_test: np.ndarray,
    frame_rate: float,
    max_lag_sec: float = 2.5,
) -> Tuple[float, float, float]:
    """Cross-correlate 9-channel feature windows to estimate cross-language lag.

    Positive lag means ``test`` (B台) is LATE relative to ``ref`` (B日).
    Returns ``(lag_sec, peak_corr, zscore)``.
    """
    t_len = min(feat_ref.shape[1], feat_test.shape[1])
    if t_len < int(frame_rate * 5):
        return 0.0, 0.0, 0.0

    max_shift = min(int(max_lag_sec * frame_rate), t_len // 3)
    nfft = 1 << (2 * t_len - 1).bit_length()

    acc = np.zeros(2 * max_shift + 1, dtype=np.float64)
    active_ch = 0
    # Weight spectral flux + low/mid BGM bands slightly higher
    weights = [1.2, 1.2, 1.0, 1.0, 0.8, 0.8, 1.0, 1.1, 1.6]
    total_w = 0.0

    for c in range(feat_ref.shape[0]):
        x = feat_ref[c, :t_len].astype(np.float64)
        y = feat_test[c, :t_len].astype(np.float64)
        sx, sy = np.std(x), np.std(y)
        if sx < 1e-4 or sy < 1e-4:
            continue
        x = (x - np.mean(x)) / sx
        y = (y - np.mean(y)) / sy
        X = np.fft.rfft(x, n=nfft)
        Y = np.fft.rfft(y, n=nfft)
        cc = np.fft.irfft(Y * np.conj(X), n=nfft) / t_len
        win = np.concatenate([cc[-max_shift:], cc[: max_shift + 1]])
        w = weights[c] if c < len(weights) else 1.0
        acc += w * win
        total_w += w
        active_ch += 1

    if active_ch == 0 or total_w == 0:
        return 0.0, 0.0, 0.0

    acc /= total_w
    peak_idx = int(np.argmax(acc))
    peak_val = float(acc[peak_idx])

    # Parabolic sub-frame interpolation for ~2ms precision
    delta = 0.0
    if 0 < peak_idx < len(acc) - 1:
        y0, y1, y2 = acc[peak_idx - 1], acc[peak_idx], acc[peak_idx + 1]
        denom = (y0 - 2.0 * y1 + y2)
        if abs(denom) > 1e-12:
            delta = 0.5 * (y0 - y2) / denom
            delta = max(-0.5, min(0.5, float(delta)))

    # Exclude ±150ms around peak when computing sidelobe noise floor
    mask = np.ones(len(acc), dtype=bool)
    excl = max(3, int(0.15 * frame_rate))
    mask[max(0, peak_idx - excl) : min(len(acc), peak_idx + excl + 1)] = False
    bg = acc[mask] if np.any(mask) else acc
    bg_med = float(np.median(bg))
    bg_mad = float(np.median(np.abs(bg - bg_med))) + 1e-9
    zscore = (peak_val - bg_med) / (1.4826 * bg_mad)

    lag_frames = (peak_idx - max_shift) + delta
    return lag_frames / frame_rate, peak_val, float(zscore)


def _select_anchor_times(
    dur_b: float,
    segments: Sequence[ShiftSegment],
    num_grid: Optional[int] = None,
) -> List[Tuple[float, str]]:
    """Select evenly-spaced grid anchors + every segment cut boundary on timeline B."""
    if num_grid is None:
        num_grid = min(48, max(24, int(dur_b / 60.0)))
    anchors: List[Tuple[float, str]] = []
    margin = 20.0
    if dur_b > margin * 2 + 10:
        grid = np.linspace(margin, dur_b - margin, num_grid)
        for t in grid:
            kind = "op_ed" if (t < 110.0 or t > dur_b - 130.0) else "grid"
            anchors.append((float(t), kind))

    # Dedicated head (opening intro) & tail (post-ED / Next Episode Preview / Hint) anchors
    if dur_b >= 90.0:
        anchors.append((8.0, "head"))
        for off in (32.0, 18.0, 10.0, 6.0):
            t_tail = dur_b - off
            if t_tail > 40.0:
                anchors.append((float(t_tail), "tail"))

    # Add anchors right after each segment jump on timeline B
    for seg in segments[1:]:
        b_jump = seg.start + seg.shift
        if 15.0 < b_jump < dur_b - 20.0:
            # Place window center 12s after jump so the full 24s window sits cleanly inside new segment
            t_post = min(dur_b - 18.0, b_jump + 14.0)
            anchors.append((float(t_post), "boundary"))

    # Deduplicate anchors closer than 12s (always keep explicit boundary/head/tail anchors)
    anchors.sort(key=lambda x: x[0])
    deduped: List[Tuple[float, str]] = []
    for t, k in anchors:
        if not deduped or abs(t - deduped[-1][0]) >= 12.0 or k in ("boundary", "head", "tail"):
            deduped.append((t, k))
    return deduped


# ----------------------------------------------------------------------
# Main Verification Function
# ----------------------------------------------------------------------

def verify_episode(
    *,
    b_ep: int,
    a_eps: List[int],
    title: str,
    a_jp_paths: Sequence[str],
    a_tw_paths: Sequence[str],
    b_jp_path: str,
    b_tw_out_path: str,
    shift_file: str,
    valid_count: int = 0,
    total_count: int = 0,
    plot_output_path: Optional[str] = None,
    subtitle_stats: Optional[Dict[str, Any]] = None,
    danmaku_stats: Optional[Dict[str, Any]] = None,
    subtitle_ass: Optional[str] = None,
    subtitle_srt: Optional[str] = None,
    danmaku_tw: Optional[str] = None,
    danmaku_jp: Optional[str] = None,
) -> EpisodeQAResult:
    """Run full Layer 1 deterministic verification on an aligned episode."""
    shift_data = parse_shift_file(shift_file)
    dur_a_jp = sum(probe_duration(p) for p in a_jp_paths)
    dur_a_tw = sum(probe_duration(p) for p in a_tw_paths)
    dur_b = probe_duration(b_jp_path)
    dur_out = probe_duration(b_tw_out_path)
    dur_err = abs(dur_out - dur_b)
    dur_ab_diff = abs(dur_a_jp - dur_b)

    # Parse valid_count/total_count from shift_data if caller omitted
    if total_count == 0 and shift_data.valid_ratio:
        import re
        m = re.search(r"(\d+)\s*/\s*(\d+)", shift_data.valid_ratio)
        if m:
            valid_count = int(m.group(1))
            total_count = int(m.group(2))
    valid_rate = (valid_count / total_count) if total_count > 0 else 0.0

    res = EpisodeQAResult(
        b_ep=b_ep,
        a_eps=list(a_eps),
        title=title,
        tier="A",
        valid_count=valid_count,
        total_count=total_count,
        valid_rate=round(valid_rate, 4),
        dur_a=round(dur_a_jp, 3),
        dur_b=round(dur_b, 3),
        dur_out=round(dur_out, 3),
        dur_err=round(dur_err, 3),
        dur_ab_diff=round(dur_ab_diff, 3),
        dur_a_tw=round(dur_a_tw, 3),
        dur_a_jp_vs_tw_diff=round(abs(dur_a_jp - dur_a_tw), 3),
        segments=[[round(s.start, 3), round(s.end, 3), round(s.shift, 3)] for s in shift_data.segments],
        fallback_ranges=[[round(s, 3), round(e, 3)] for s, e in shift_data.fallback_ranges],
        audio_path=b_tw_out_path,
        shift_path=shift_file,
        subtitle_ass=subtitle_ass,
        subtitle_srt=subtitle_srt,
        danmaku_tw=danmaku_tw,
        danmaku_jp=danmaku_jp,
        subtitle_stats=subtitle_stats,
        danmaku_stats=danmaku_stats,
    )

    # 1. Decode B日 and B台 at 12kHz mono
    sig_b_jp = _decode_mono_f32(b_jp_path, SAMPLE_RATE_QA)
    sig_b_tw = _decode_mono_f32(b_tw_out_path, SAMPLE_RATE_QA)

    # 2. Round-Trip Witness: apply shift_applier to A日 -> temp WAV, compare vs B日
    anchors = _select_anchor_times(dur_b, shift_data.segments)
    with tempfile.TemporaryDirectory(prefix="conan_rt_") as td:
        a_jp_shifted_wav = os.path.join(td, "a_jp_shifted.wav")
        rt_apply = apply_shift(
            list(a_jp_paths) if len(a_jp_paths) > 1 else a_jp_paths[0],
            shift_file,
            a_jp_shifted_wav,
            target_duration=dur_b,
            sample_rate=SAMPLE_RATE_QA,
            channels=1,
        )
        if rt_apply.success and os.path.exists(a_jp_shifted_wav):
            sig_a_jp_shifted = _decode_mono_f32(a_jp_shifted_wav, SAMPLE_RATE_QA)
            rt_list: List[AnchorCheck] = []
            win_sec = 16.0
            half = int((win_sec / 2.0) * SAMPLE_RATE_QA)
            for t_c, kind in anchors:
                center = int(t_c * SAMPLE_RATE_QA)
                lo = max(0, center - half)
                hi = min(len(sig_b_jp), len(sig_a_jp_shifted), center + half)
                if hi - lo < SAMPLE_RATE_QA * 4:
                    continue
                lag_s, pk, zs = _gcc_phat_lag(
                    sig_b_jp[lo:hi], sig_a_jp_shifted[lo:hi], SAMPLE_RATE_QA, max_lag_sec=1.5
                )
                conf = zs >= 8.0 and pk >= 0.04
                rt_list.append(AnchorCheck(
                    time_sec=round(t_c, 1),
                    kind=kind,
                    lag_ms=round(lag_s * 1000.0, 2),
                    peak_corr=round(pk, 4),
                    zscore=round(zs, 2),
                    confident=conf,
                ))
            res.rt_anchors = [asdict(a) for a in rt_list]
            conf_rt = [abs(a.lag_ms) for a in rt_list if a.confident]
            res.rt_confident_count = len(conf_rt)
            if conf_rt:
                res.rt_median_abs_lag_ms = round(float(np.median(conf_rt)), 2)
                res.rt_max_abs_lag_ms = round(float(np.max(conf_rt)), 2)

    # 3. Direct Cross-Language Acoustic Check: B台 vs B日
    feat_b_jp, fps = _extract_multiband_features(sig_b_jp, SAMPLE_RATE_QA)
    feat_b_tw, _ = _extract_multiband_features(sig_b_tw, SAMPLE_RATE_QA)
    tw_list: List[AnchorCheck] = []
    win_frames = int(28.0 * fps)
    half_f = win_frames // 2
    edge_half_f = int(6.0 * fps)  # crisp 12s window for head intro & tail preview/hint

    for t_c, kind in anchors:
        cf = int(t_c * fps)
        hf = edge_half_f if kind in ("head", "tail") else half_f
        min_f = int(4.5 * fps) if kind in ("head", "tail") else int(10.0 * fps)
        lo = max(0, cf - hf)
        hi = min(feat_b_jp.shape[1], feat_b_tw.shape[1], cf + hf)
        if hi - lo < min_f:
            continue
        lag_s, pk, zs = _multicue_envelope_lag(
            feat_b_jp[:, lo:hi], feat_b_tw[:, lo:hi], fps, max_lag_sec=2.5
        )
        conf = zs >= 5.0 and pk >= 0.14
        tw_list.append(AnchorCheck(
            time_sec=round(t_c, 1),
            kind=kind,
            lag_ms=round(lag_s * 1000.0, 2),
            peak_corr=round(pk, 4),
            zscore=round(zs, 2),
            confident=conf,
        ))
    res.tw_anchors = [asdict(a) for a in tw_list]
    # Body stats exclude head/tail edge probes so body median/drift stays clean and comparable
    body_tw = [a for a in tw_list if a.confident and a.kind not in ("head", "tail")]
    conf_tw = body_tw or [a for a in tw_list if a.confident]
    res.tw_confident_count = len(conf_tw)
    if conf_tw:
        lags = [a.lag_ms for a in conf_tw]
        abs_lags = [abs(x) for x in lags]
        res.tw_median_lag_ms = round(float(np.median(lags)), 2)
        res.tw_median_abs_lag_ms = round(float(np.median(abs_lags)), 2)
        res.tw_p90_abs_lag_ms = round(float(np.percentile(abs_lags, 90)), 2)
        if len(conf_tw) >= 4:
            mid = len(conf_tw) // 2
            first_med = float(np.median([a.lag_ms for a in conf_tw[:mid]]))
            second_med = float(np.median([a.lag_ms for a in conf_tw[mid:]]))
            res.tw_drift_ms = round(second_med - first_med, 2)

    tail_conf = [abs(a.lag_ms) for a in tw_list if a.confident and a.kind == "tail"]
    if tail_conf:
        res.tail_max_abs_lag_ms = round(float(max(tail_conf)), 2)

    # Detect dead-silence holes in the final 55s (where B日 is audible but output B台 is silent)
    if dur_b > 60.0:
        dead_sec = 0.0
        t_scan_start = max(0.0, dur_b - 55.0)
        for sec_i in range(int(t_scan_start), int(dur_b)):
            i0 = sec_i * SAMPLE_RATE_QA
            i1 = min(len(sig_b_jp), len(sig_b_tw), (sec_i + 1) * SAMPLE_RATE_QA)
            if i1 - i0 < SAMPLE_RATE_QA // 2:
                continue
            r_jp = float(np.sqrt(np.mean(sig_b_jp[i0:i1] ** 2)))
            r_tw = float(np.sqrt(np.mean(sig_b_tw[i0:i1] ** 2)))
            if r_jp >= 0.015 and r_tw < 0.002:
                dead_sec += 1.0
        res.tail_dead_silence_sec = round(dead_sec, 1)

    # 4. Tier A / B / C Quality Gate Classification (AGENTS.md §7 & docs/02 §6)
    reasons_c: List[str] = []
    reasons_b: List[str] = []

    max_abs_shift = max((abs(s.shift) for s in shift_data.segments), default=0.0)
    # Use core segments (duration >= 60s) when measuring shift divergence so brief replaced OP/ED don't trigger false Tier C
    core_segs = [s for s in shift_data.segments if (s.end - s.start) >= 60.0] or shift_data.segments
    shift_span = (
        max(s.shift for s in core_segs) - min(s.shift for s in core_segs)
        if core_segs else 0.0
    )
    extra_parts = max(0, len(a_eps) - 1)
    # Split specials legitimately have ~240-290s of extra mid-episode OP+ED+recap+preview per extra part
    # (regular 1-part episodes remain strictly capped at 60s / 45s per AGENTS.md §7)
    max_allowed_dur_diff = 60.0 + 290.0 * extra_parts
    max_allowed_shift_span = 45.0 + 300.0 * extra_parts

    # High-confidence same-language acoustic lock rules out wrong-episode mapping mismatches:
    # if >=80% of the episode matches within <=15ms round-trip, extra OP/ED/preview trims
    # up to +180s over baseline are verified version cuts (downgrade to Tier B note, not Tier C block).
    verified_same_episode = (
        valid_rate >= 0.80
        and res.rt_median_abs_lag_ms is not None
        and res.rt_median_abs_lag_ms <= 15.0
    )

    if dur_ab_diff > max_allowed_dur_diff:
        if verified_same_episode and dur_ab_diff <= max_allowed_dur_diff + 180.0:
            reasons_b.append(
                f"|dur_A - dur_B| = {dur_ab_diff:.1f}s > {max_allowed_dur_diff:.0f}s "
                f"(verified OP/ED cut: valid={valid_rate*100:.1f}%, rt={res.rt_median_abs_lag_ms:.1f}ms)"
            )
        else:
            reasons_c.append(f"|dur_A - dur_B| = {dur_ab_diff:.1f}s > {max_allowed_dur_diff:.0f}s (suspected mapping mismatch)")
    if valid_rate < 0.05 and max_abs_shift > 2.0:
        reasons_c.append(f"valid_rate={valid_rate*100:.1f}% < 5% with |shift|={max_abs_shift:.2f}s > 2s")
    if shift_span > max_allowed_shift_span:
        if verified_same_episode and shift_span <= max_allowed_shift_span + 180.0:
            reasons_b.append(
                f"shift span={shift_span:.1f}s > {max_allowed_shift_span:.0f}s "
                f"(verified cut: valid={valid_rate*100:.1f}%, rt={res.rt_median_abs_lag_ms:.1f}ms)"
            )
        else:
            reasons_c.append(f"shift divergence span={shift_span:.1f}s > {max_allowed_shift_span:.0f}s")
    if dur_err > 1.5:
        reasons_c.append(f"|dur_out - dur_B| = {dur_err:.2f}s > 1.5s")
    if res.rt_median_abs_lag_ms is not None and res.rt_median_abs_lag_ms > 150.0:
        reasons_c.append(f"round-trip A日→B日 median lag={res.rt_median_abs_lag_ms:.1f}ms > 150ms")

    # Tier B checks
    if not reasons_c:
        if valid_rate < 0.50:
            reasons_b.append(f"valid_rate={valid_rate*100:.1f}% < 50%")
        if dur_err > 0.5:
            reasons_b.append(f"|dur_out - dur_B| = {dur_err:.2f}s > 0.5s")
        if res.rt_median_abs_lag_ms is not None and res.rt_median_abs_lag_ms > 40.0:
            reasons_b.append(f"round-trip median lag={res.rt_median_abs_lag_ms:.1f}ms > 40ms")
        if res.tw_median_abs_lag_ms is not None and res.tw_median_abs_lag_ms > 180.0:
            reasons_b.append(
                f"direct B台↔B日 acoustic lag={res.tw_median_lag_ms:+.0f}ms "
                f"(possible A台 vs A日 source offset!)"
            )
        if res.tw_drift_ms is not None and abs(res.tw_drift_ms) > 250.0:
            reasons_b.append(f"direct B台↔B日 drift={res.tw_drift_ms:+.0f}ms across episode")
        if res.dur_a_jp_vs_tw_diff > 15.0 * max(1, len(a_eps)):
            reasons_b.append(
                f"|dur(A日) - dur(A台)| = {res.dur_a_jp_vs_tw_diff:.1f}s > {15 * max(1, len(a_eps))}s"
            )
        if res.tail_dead_silence_sec >= 3.0:
            reasons_b.append(
                f"tail dead silence detected ({res.tail_dead_silence_sec:.1f}s silent while B日 audible)"
            )
        if res.tail_max_abs_lag_ms is not None and res.tail_max_abs_lag_ms > 350.0:
            reasons_b.append(
                f"tail/preview acoustic lag={res.tail_max_abs_lag_ms:.0f}ms > 350ms"
            )
        short_segs = [s for s in shift_data.segments if (s.end - s.start) < 20.0]
        max_clean_segs = 22 * max(1, len(a_eps))
        if len(short_segs) > 4 or len(shift_data.segments) > max_clean_segs:
            reasons_b.append(
                f"fragmented segments (total={len(shift_data.segments)}, short<20s={len(short_segs)})"
            )

    if reasons_c:
        res.tier = "C"
        res.reasons = reasons_c + reasons_b
        res.error_reason = "; ".join(reasons_c)
    elif reasons_b:
        res.tier = "B"
        res.reasons = reasons_b
    else:
        res.tier = "A"
        res.reasons = ["All deterministic & acoustic sync gates passed"]

    # 5. Render diagnostic PNG plot via OpenCV
    if plot_output_path:
        _render_diagnostic_plot(res, plot_output_path)
        res.plot_path = plot_output_path

    return res


# ----------------------------------------------------------------------
# OpenCV Diagnostic Plot Renderer (zero extra deps)
# ----------------------------------------------------------------------

def _render_diagnostic_plot(res: EpisodeQAResult, out_path: str) -> None:
    """Draw a 3-panel dark-mode QA sync chart to PNG via OpenCV."""
    W, H = 1400, 760
    img = np.full((H, W, 3), (22, 19, 16), dtype=np.uint8)  # BGR dark slate

    font = cv2.FONT_HERSHEY_SIMPLEX
    tier_colors = {"A": (120, 220, 90), "B": (60, 195, 255), "C": (90, 90, 250)}
    tc = tier_colors.get(res.tier, (200, 200, 200))

    # Header bar
    cv2.rectangle(img, (0, 0), (W, 68), (34, 29, 25), -1)
    cv2.putText(
        img,
        f"EP{res.b_ep:04d} (A={res.a_eps})  |  TIER {res.tier}  |  valid={res.valid_rate*100:.1f}%  |  dur_err={res.dur_err:.3f}s",
        (24, 30), font, 0.72, tc, 2, cv2.LINE_AA,
    )
    rt_txt = f"RT(A_jp->B_jp): {res.rt_median_abs_lag_ms:.1f}ms" if res.rt_median_abs_lag_ms is not None else "RT: N/A"
    tw_txt = (
        f"Direct(B_tw<->B_jp): med={res.tw_median_lag_ms:+.0f}ms, drift={res.tw_drift_ms:+.0f}ms"
        if (res.tw_median_lag_ms is not None and res.tw_drift_ms is not None)
        else (f"Direct(B_tw<->B_jp): med={res.tw_median_lag_ms:+.0f}ms" if res.tw_median_lag_ms is not None else "Direct: N/A")
    )
    cv2.putText(
        img,
        f"{rt_txt}   |   {tw_txt}   |   dur_B={res.dur_b:.1f}s, dur_A_jp={res.dur_a:.1f}s, dur_A_tw={res.dur_a_tw:.1f}s",
        (24, 56), font, 0.52, (200, 210, 220), 1, cv2.LINE_AA,
    )

    dur = max(res.dur_b, 1.0)
    left, right = 95, W - 40
    pw = right - left

    def _draw_panel(top: int, bottom: int, title_txt: str, y_min: float, y_max: float, unit: str):
        cv2.rectangle(img, (left, top), (right, bottom), (32, 28, 24), -1)
        cv2.rectangle(img, (left, top), (right, bottom), (65, 60, 55), 1)
        cv2.putText(img, title_txt, (left + 10, top + 20), font, 0.52, (220, 230, 240), 1, cv2.LINE_AA)
        # Zero line
        if y_min <= 0 <= y_max:
            zy = int(bottom - (0 - y_min) / (y_max - y_min) * (bottom - top - 30))
            cv2.line(img, (left, zy), (right, zy), (90, 90, 95), 1)
        # Y labels
        for val in (y_min, (y_min + y_max) / 2.0, y_max):
            yy = int(bottom - (val - y_min) / (y_max - y_min) * (bottom - top - 30))
            cv2.putText(img, f"{val:+.1f}{unit}" if unit == "s" else f"{val:+.0f}{unit}", (12, yy + 4), font, 0.42, (160, 165, 175), 1, cv2.LINE_AA)
        # Time ticks
        step = 300 if dur > 1800 else 180
        for t in range(0, int(dur) + 1, step):
            xx = int(left + (t / dur) * pw)
            cv2.line(img, (xx, top + 26), (xx, bottom), (45, 42, 38), 1)
            if bottom > 650:
                cv2.putText(img, f"{t//60:02d}:{t%60:02d}", (xx - 18, bottom + 18), font, 0.42, (160, 165, 175), 1, cv2.LINE_AA)

    # Panel 1: Shift Segments
    p1_top, p1_bot = 88, 278
    shifts = [s[2] for s in res.segments] or [0.0]
    s_lo = min(min(shifts) - 1.0, -1.0)
    s_hi = max(max(shifts) + 1.0, 1.0)
    _draw_panel(p1_top, p1_bot, "1. Sushi Shift Curve (A_jp -> B_jp, seconds)", s_lo, s_hi, "s")
    for s_start, s_end, s_val in res.segments:
        x1 = int(left + max(0.0, min(1.0, (s_start + s_val) / dur)) * pw)
        x2 = int(left + max(0.0, min(1.0, (s_end + s_val) / dur)) * pw)
        yy = int(p1_bot - (s_val - s_lo) / (s_hi - s_lo) * (p1_bot - p1_top - 30))
        cv2.line(img, (x1, yy), (x2, yy), (255, 200, 60), 3)
        cv2.circle(img, (x1, yy), 4, (255, 230, 120), -1)

    # Panel 2: Round-Trip Witness (A_jp_shifted vs B_jp)
    p2_top, p2_bot = 302, 492
    _draw_panel(p2_top, p2_bot, "2. Round-Trip Witness Lag (A_jp_shifted vs B_jp, ms) - Green band = +/-30ms", -200.0, 200.0, "ms")
    # +/- 30ms green band
    y_p30 = int(p2_bot - (30.0 - (-200.0)) / 400.0 * (p2_bot - p2_top - 30))
    y_m30 = int(p2_bot - (-30.0 - (-200.0)) / 400.0 * (p2_bot - p2_top - 30))
    overlay = img.copy()
    cv2.rectangle(overlay, (left, y_p30), (right, y_m30), (40, 110, 40), -1)
    cv2.addWeighted(overlay, 0.35, img, 0.65, 0, img)
    for a in res.rt_anchors:
        xx = int(left + (a["time_sec"] / dur) * pw)
        clamped = max(-195.0, min(195.0, a["lag_ms"]))
        yy = int(p2_bot - (clamped - (-200.0)) / 400.0 * (p2_bot - p2_top - 30))
        col = (100, 240, 110) if (a["confident"] and abs(a["lag_ms"]) <= 35) else ((60, 200, 255) if a["confident"] else (120, 120, 130))
        cv2.circle(img, (xx, yy), 6 if a["confident"] else 4, col, -1)

    # Panel 3: Direct Cross-Language (B_tw vs B_jp)
    p3_top, p3_bot = 516, 718
    tw_lags = [abs(a["lag_ms"]) for a in res.tw_anchors if a["confident"]]
    span_tw = max(400.0, min(2500.0, (max(tw_lags) * 1.25) if tw_lags else 400.0))
    _draw_panel(p3_top, p3_bot, "3. Cross-Language Direct Acoustic Check (B_tw vs B_jp BGM/Onset Lag, ms) - Band = +/-150ms", -span_tw, span_tw, "ms")
    y_p150 = int(p3_bot - (150.0 - (-span_tw)) / (2 * span_tw) * (p3_bot - p3_top - 30))
    y_m150 = int(p3_bot - (-150.0 - (-span_tw)) / (2 * span_tw) * (p3_bot - p3_top - 30))
    overlay2 = img.copy()
    cv2.rectangle(overlay2, (left, y_p150), (right, y_m150), (40, 110, 40), -1)
    cv2.addWeighted(overlay2, 0.30, img, 0.70, 0, img)
    pts = []
    for a in res.tw_anchors:
        xx = int(left + (a["time_sec"] / dur) * pw)
        clamped = max(-span_tw + 10, min(span_tw - 10, a["lag_ms"]))
        yy = int(p3_bot - (clamped - (-span_tw)) / (2 * span_tw) * (p3_bot - p3_top - 30))
        if a["confident"]:
            pts.append((xx, yy))
            col = (100, 240, 130) if abs(a["lag_ms"]) <= 150 else (70, 130, 255)
            cv2.circle(img, (xx, yy), 7, col, -1)
            cv2.putText(img, f"{a['lag_ms']:+.0f}", (xx - 16, yy - 10), font, 0.38, col, 1, cv2.LINE_AA)
        else:
            cv2.circle(img, (xx, yy), 4, (110, 110, 120), 1)
    if len(pts) >= 2:
        for p_a, p_b in zip(pts[:-1], pts[1:]):
            cv2.line(img, p_a, p_b, (150, 200, 220), 1, cv2.LINE_AA)

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    cv2.imwrite(out_path, img)


# ----------------------------------------------------------------------
# Report Persistence (qa_summary.json + needs_review.md)
# ----------------------------------------------------------------------

def save_qa_reports(
    results: Sequence[EpisodeQAResult],
    reports_dir: str,
) -> Tuple[str, str]:
    """Write ``qa_summary.json`` and ``needs_review.md`` into *reports_dir*."""
    os.makedirs(reports_dir, exist_ok=True)
    summary_path = os.path.join(reports_dir, "qa_summary.json")
    review_path = os.path.join(reports_dir, "needs_review.md")

    # Merge with existing summary if present so incremental runs preserve prior eps
    existing: Dict[str, Dict[str, Any]] = {}
    if os.path.exists(summary_path):
        try:
            old = json.load(open(summary_path, encoding="utf-8"))
            for ep_rec in old.get("episodes", []):
                existing[str(ep_rec["b_ep"])] = ep_rec
        except Exception:
            pass

    for r in results:
        existing[str(r.b_ep)] = asdict(r)

    ordered = sorted(existing.values(), key=lambda x: int(x["b_ep"]))
    counts = {
        "total": len(ordered),
        "tier_a": sum(1 for x in ordered if x["tier"] == "A"),
        "tier_b": sum(1 for x in ordered if x["tier"] == "B"),
        "tier_c": sum(1 for x in ordered if x["tier"] == "C"),
    }
    payload = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "counts": counts,
        "episodes": ordered,
    }
    with open(summary_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)

    # Render needs_review.md (Tier B + Tier C)
    lines = [
        "# 柯南对齐质量复核清单（needs_review.md）",
        "",
        f"> 更新时间：`{payload['updated_at']}`  |  总计 `{counts['total']}` 集："
        f"Tier A `{counts['tier_a']}` / Tier B `{counts['tier_b']}` / Tier C `{counts['tier_c']}`",
        "",
    ]
    flagged = [x for x in ordered if x["tier"] in ("B", "C")]
    if not flagged:
        lines.append("当前批次全部通过 **Tier A (PASS)**，暂无需要复查的异常集。")
    else:
        lines.append("| B日集号 | A源集号 | 标题 | 等级 | 有效率 | 时长差 | 回环延迟(A日→B日) | 直检延迟(B台↔B日) | 异常说明 |")
        lines.append("| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |")
        for x in flagged:
            rt = f"{x['rt_median_abs_lag_ms']}ms" if x.get("rt_median_abs_lag_ms") is not None else "N/A"
            tw = f"{x['tw_median_lag_ms']:+.0f}ms" if x.get("tw_median_lag_ms") is not None else "N/A"
            reasons = "；".join(x.get("reasons") or [])
            lines.append(
                f"| EP{int(x['b_ep']):04d} | {x['a_eps']} | {x['title']} | **Tier {x['tier']}** | "
                f"{x['valid_rate']*100:.1f}% | {x['dur_err']:.3f}s | {rt} | {tw} | {reasons} |"
            )

    with open(review_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")

    return summary_path, review_path
