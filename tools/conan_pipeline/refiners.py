"""Multi-algorithm A台 → B日 refinement engines (Alg 1: Demucs M&E, Alg 2: Pure-DSP DP, Alg 3: Visual Shot-Boundary).

All three algorithms are 100% deterministic (zero LLM/AI agent API calls) and
produce a unified :class:`RefinedPlan` (optional NTSC ``speed_ratio`` + clean
piecewise-constant shift segments on the speed-normalized ``A台`` timeline),
which can be applied in a **single encode pass** from the pristine ``A台`` audio
and identically to ``A台`` subtitles and danmaku.

Sign convention (matches ``qa_verifier.py`` and ``AGENTS.md §3``):
  - Residual ``lag > 0`` means ``B台_L1`` sounds **LATE** relative to ``B日``
    (needs to be pulled earlier: ``t_B_true = t_B_L1 - lag``).
  - Residual ``lag < 0`` means ``B台_L1`` sounds **EARLY** relative to ``B日``
    (needs to be pushed later: ``t_B_true = t_B_L1 - lag``).
  - If ``d(lag)/dt ≈ -1/1001`` (``A台`` runs at 24.000fps while ``B日`` is
    23.976fps), setting ``speed_ratio = 1 + slope = 1000/1001`` (``atempo``)
    cancels the linear drift identically across the entire episode.
"""

from __future__ import annotations

import logging
import os
import subprocess
import tempfile
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from scipy.signal import resample_poly

from sushibee.core.shift_applier import apply_shift
from sushibee.models.config import ShiftSegment, parse_shift_file
from sushibee.utils.ffmpeg import probe_duration
from sushibee.utils.file_naming import format_shift_file

from conan_pipeline.qa_verifier import (
    SAMPLE_RATE_QA,
    _decode_mono_f32,
    _extract_multiband_features,
    _gcc_phat_lag,
    _multicue_envelope_lag,
)

logger = logging.getLogger(__name__)

NTSC_SLOPE = 1.0 / 1001.0  # 0.000999000999... (24.000fps vs 23.976fps)

# Lazy singleton for Demucs model so batch runs load weights once
_DEMUCS_CACHE: Dict[str, Any] = {}


@dataclass
class AnchorSample:
    time_sec: float  # B-side timestamp (or A-side for Alg 3, clearly noted)
    lag_ms: float    # residual lag in ms (Alg 1/2) or shift in ms (Alg 3)
    peak: float
    zscore: float
    confident: bool
    rms_ref: float = 0.0
    rms_test: float = 0.0


@dataclass
class FittedPiece:
    b_start: float
    b_end: float
    offset_sec: float  # detrended constant residual at t=0: r(t) = offset_sec + slope * t
    slope: float       # 0.0, -1/1001, or +1/1001
    n_points: int
    mad_ms: float


@dataclass
class RefinedPlan:
    method: str                          # "alg1_demucs_me" | "alg2_dsp_ransac" | "alg3_visual_shot"
    speed_ratio: float = 1.0             # ffmpeg atempo factor applied to raw A台
    segments: List[Tuple[float, float, float]] = field(default_factory=list)
    pieces: List[FittedPiece] = field(default_factory=list)
    samples: List[AnchorSample] = field(default_factory=list)
    confident_count: int = 0
    raw_median_abs_lag_ms: Optional[float] = None
    fitted_mad_ms: Optional[float] = None
    applied: bool = False
    elapsed_sec: float = 0.0
    summary: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "method": self.method,
            "speed_ratio": round(self.speed_ratio, 8),
            "segment_count": len(self.segments),
            "pieces": [asdict(p) for p in self.pieces],
            "confident_count": self.confident_count,
            "raw_median_abs_lag_ms": self.raw_median_abs_lag_ms,
            "fitted_mad_ms": self.fitted_mad_ms,
            "applied": self.applied,
            "elapsed_sec": round(self.elapsed_sec, 2),
            "summary": self.summary,
        }


# ----------------------------------------------------------------------
# Shared Exact Physical Model Fitter (Global NTSC Slope + Huber-L1 DP)
# ----------------------------------------------------------------------

def _find_silence_snap(
    sig_mono: Optional[np.ndarray],
    sr: int,
    t_lo: float,
    t_hi: float,
    existing_cuts: Sequence[float],
) -> float:
    """Snap a detected change-point inside ``[t_lo, t_hi]`` to an existing Sushi
    cut boundary if nearby, otherwise to the deepest 400ms silence dip."""
    mid = 0.5 * (t_lo + t_hi)
    # 1. Prefer existing Sushi cut boundary inside [t_lo - 10s, t_hi + 10s]
    near = [c for c in existing_cuts if (t_lo - 10.0) <= c <= (t_hi + 10.0)]
    if near:
        near.sort(key=lambda c: abs(c - mid))
        return float(near[0])

    # 2. Otherwise pick the deepest RMS silence dip inside [t_lo, t_hi]
    if sig_mono is not None and len(sig_mono) > sr * 2:
        i0 = max(0, int(t_lo * sr))
        i1 = min(len(sig_mono), int(t_hi * sr))
        win = int(0.4 * sr)
        hop = int(0.1 * sr)
        if i1 - i0 > win + hop:
            best_t = mid
            best_e = float("inf")
            for idx in range(i0, i1 - win, hop):
                e = float(np.mean(sig_mono[idx : idx + win] ** 2))
                if e < best_e:
                    best_e = e
                    best_t = (idx + win * 0.5) / sr
            return float(best_t)
    return float(mid)


def _huber_l1_segment_cost(vals: np.ndarray, delta: float = 0.25) -> Tuple[float, float, float]:
    """Return ``(robust_cost, median, mad_sec)`` for a 1-D array of residuals."""
    med = float(np.median(vals))
    err = np.abs(vals - med)
    # Clipped L1 ignores isolated outlier spikes (> delta)
    cost = float(np.sum(np.minimum(err, delta)))
    mad = float(np.median(err))
    return cost, med, mad


def fit_piecewise_physical_model(
    times: Sequence[float],
    lags_sec: Sequence[float],
    dur_b: float,
    *,
    existing_b_cuts: Sequence[float] = (),
    sig_for_snap: Optional[np.ndarray] = None,
    sr: int = SAMPLE_RATE_QA,
    max_cuts: int = 2,
    min_piece_points: int = 3,
    min_piece_span: float = 100.0,
    cut_penalty_sec: float = 0.45,
    slope_penalty_sec: float = 0.45,
    allow_ntsc_slope: bool = True,
) -> Tuple[float, List[FittedPiece], float]:
    """Globally optimal deterministic fit over NTSC slopes + piecewise constants.

    Evaluates ``slope in {0.0, -1/1001, +1/1001}``.  For each candidate slope,
    detrends ``y_i = lag_i - slope * t_i`` and solves exact 1-D Dynamic
    Programming for the optimal ``K``-segment constant partition
    (``1 <= K <= max_cuts + 1``) minimizing Huber-clipped L1 loss + complexity
    penalties.

    Returns ``(best_slope, pieces, overall_mad_ms)``.
    """
    n = len(times)
    if n == 0:
        return 0.0, [FittedPiece(0.0, dur_b, 0.0, 0.0, 0, 0.0)], 0.0

    order = np.argsort(times)
    t_arr = np.asarray([times[i] for i in order], dtype=np.float64)
    l_arr = np.asarray([lags_sec[i] for i in order], dtype=np.float64)

    if n < min_piece_points:
        med = float(np.median(l_arr))
        mad_ms = float(np.median(np.abs(l_arr - med)) * 1000.0)
        return 0.0, [FittedPiece(0.0, dur_b, med, 0.0, n, round(mad_ms, 2))], round(mad_ms, 2)

    slope_candidates = [0.0, -NTSC_SLOPE, +NTSC_SLOPE] if allow_ntsc_slope else [0.0]
    best_total = float("inf")
    best_result: Optional[Tuple[float, List[Tuple[int, int, float, float]]]] = None

    max_k = min(max_cuts + 1, max(1, n // min_piece_points))

    for slope in slope_candidates:
        y = l_arr - slope * t_arr

        # Precompute segment costs [i, j) (0 <= i < j <= n)
        seg_cost = np.full((n, n + 1), float("inf"), dtype=np.float64)
        seg_med = np.zeros((n, n + 1), dtype=np.float64)
        seg_mad = np.zeros((n, n + 1), dtype=np.float64)

        for i in range(n):
            for j in range(i + min_piece_points, n + 1):
                # Enforce min_piece_span unless it's the whole episode
                if not (i == 0 and j == n) and (t_arr[j - 1] - t_arr[i]) < min_piece_span:
                    continue
                c, m, mad = _huber_l1_segment_cost(y[i:j])
                seg_cost[i, j] = c
                seg_med[i, j] = m
                seg_mad[i, j] = mad

        # DP: dp[k][j] = min cost to partition y[0:j] into k pieces
        dp = np.full((max_k + 1, n + 1), float("inf"), dtype=np.float64)
        prev = np.full((max_k + 1, n + 1), -1, dtype=np.int32)
        dp[0, 0] = 0.0

        for k in range(1, max_k + 1):
            for j in range(k * min_piece_points, n + 1):
                best_c = float("inf")
                best_i = -1
                i_lo = (k - 1) * min_piece_points
                i_hi = j - min_piece_points
                for i in range(i_lo, i_hi + 1):
                    if dp[k - 1, i] == float("inf") or seg_cost[i, j] == float("inf"):
                        continue
                    cand = dp[k - 1, i] + seg_cost[i, j]
                    if cand < best_c:
                        best_c = cand
                        best_i = i
                dp[k, j] = best_c
                prev[k, j] = best_i

            if dp[k, n] == float("inf"):
                continue

            # Backtrack and verify consecutive pieces differ by >= 100ms
            bounds: List[Tuple[int, int, float, float]] = []
            cur_j = n
            cur_k = k
            while cur_k > 0:
                cur_i = int(prev[cur_k, cur_j])
                bounds.append((cur_i, cur_j, float(seg_med[cur_i, cur_j]), float(seg_mad[cur_i, cur_j])))
                cur_j = cur_i
                cur_k -= 1
            bounds.reverse()

            # Reject spurious tiny splits (< 90ms jump between adjacent pieces)
            if any(abs(bounds[idx + 1][2] - bounds[idx][2]) < 0.090 for idx in range(len(bounds) - 1)):
                continue

            # Score = data Huber cost + complexity penalties
            # Also require non-zero slope to span at least 400s to avoid overfitting short spans
            if slope != 0.0 and (t_arr[-1] - t_arr[0]) < 400.0:
                continue
            total_obj = dp[k, n] + cut_penalty_sec * (k - 1) + (slope_penalty_sec if slope != 0.0 else 0.0)
            if total_obj < best_total:
                best_total = total_obj
                best_result = (slope, bounds)

    if best_result is None:
        med = float(np.median(l_arr))
        mad_ms = float(np.median(np.abs(l_arr - med)) * 1000.0)
        return 0.0, [FittedPiece(0.0, dur_b, med, 0.0, n, round(mad_ms, 2))], round(mad_ms, 2)

    best_slope, bounds = best_result
    # Convert index intervals into B-timeline intervals snapped to Sushi cuts / silence dips
    cut_times: List[float] = [0.0]
    for idx in range(len(bounds) - 1):
        i_left_end = bounds[idx][1] - 1
        i_right_start = bounds[idx + 1][0]
        t_lo = float(t_arr[i_left_end])
        t_hi = float(t_arr[i_right_start])
        cut_t = _find_silence_snap(sig_for_snap, sr, t_lo, t_hi, existing_b_cuts)
        cut_times.append(cut_t)
    cut_times.append(float(dur_b))

    pieces: List[FittedPiece] = []
    all_abs_errs: List[float] = []
    for idx, (i0, i1, med, mad) in enumerate(bounds):
        y_seg = l_arr[i0:i1] - best_slope * t_arr[i0:i1]
        all_abs_errs.extend(np.abs(y_seg - med).tolist())
        pieces.append(
            FittedPiece(
                b_start=round(cut_times[idx], 3),
                b_end=round(cut_times[idx + 1], 3),
                offset_sec=round(med, 5),
                slope=best_slope,
                n_points=i1 - i0,
                mad_ms=round(mad * 1000.0, 2),
            )
        )

    overall_mad_ms = round(float(np.median(all_abs_errs) * 1000.0), 2) if all_abs_errs else 0.0
    return best_slope, pieces, overall_mad_ms


# ----------------------------------------------------------------------
# Shift Composition & Single-Pass Audio Application
# ----------------------------------------------------------------------

def compose_refined_segments(
    base_segments: Sequence[ShiftSegment],
    slope: float,
    pieces: Sequence[FittedPiece],
) -> Tuple[float, List[Tuple[float, float, float]]]:
    """Compose ``S_base`` + residual pieces ``r(t_B) = offset + slope * t_B``
    into ``(speed_ratio, new_segments_on_stretched_A)``.

    Exact identity:
      ``speed_ratio = 1.0 + slope`` (``1000/1001`` when ``slope = -1/1001``).
      Stretched source time ``u = t_A / speed_ratio``.
      Target B time ``t_B_true(t_A) = (t_A + s0) - (offset_p + slope * (t_A + s0))``.
      New shift ``s_new = t_B_true(t_A_mid) - (t_A_mid / speed_ratio)``.
    """
    speed_ratio = 1.0 + slope
    out_segs: List[Tuple[float, float, float]] = []

    for seg in base_segments:
        a0, a1, s0 = float(seg.start), float(seg.end), float(seg.shift)
        if a1 <= a0:
            continue
        b0 = a0 + s0
        b1 = a1 + s0

        # Intersect this base segment's B interval [b0, b1] with each fitted piece
        sub_added = False
        for p_idx, p in enumerate(pieces):
            # First piece covers (-inf, p.b_end], last piece covers [p.b_start, +inf)
            p_lo = -1e9 if p_idx == 0 else p.b_start
            p_hi = 1e9 if p_idx == len(pieces) - 1 else p.b_end
            ib0 = max(b0, p_lo)
            ib1 = min(b1, p_hi)
            if ib1 - ib0 < 0.05:
                continue
            sa0 = ib0 - s0
            sa1 = ib1 - s0
            a_mid = 0.5 * (sa0 + sa1)
            b_mid = a_mid + s0
            u_mid = a_mid / speed_ratio
            res_mid = p.offset_sec + p.slope * b_mid
            t_b_true = b_mid - res_mid
            s_new = t_b_true - u_mid
            u0 = sa0 / speed_ratio
            u1 = sa1 / speed_ratio
            out_segs.append((round(u0, 3), round(u1, 3), round(s_new, 3)))
            sub_added = True

        if not sub_added:
            # Fallback to nearest piece
            p = pieces[0]
            a_mid = 0.5 * (a0 + a1)
            b_mid = a_mid + s0
            u_mid = a_mid / speed_ratio
            t_b_true = b_mid - (p.offset_sec + p.slope * b_mid)
            out_segs.append((round(a0 / speed_ratio, 3), round(a1 / speed_ratio, 3), round(t_b_true - u_mid, 3)))

    # Merge adjacent segments whose shifts are within 15ms and contiguous
    merged: List[Tuple[float, float, float]] = []
    for u0, u1, sh in out_segs:
        if merged and abs(merged[-1][2] - sh) <= 0.015 and abs(u0 - merged[-1][1]) <= 1.0:
            prev_u0, _, prev_sh = merged[-1]
            # Weighted average by duration
            d1 = merged[-1][1] - prev_u0
            d2 = u1 - u0
            avg_sh = (prev_sh * d1 + sh * d2) / max(d1 + d2, 1e-6)
            merged[-1] = (prev_u0, u1, round(avg_sh, 3))
        else:
            merged.append((u0, u1, sh))
    return speed_ratio, merged


def write_refined_shift_file(
    shift_path: str,
    segments: Sequence[Tuple[float, float, float]],
    *,
    episode: Any = "0000",
    src_duration: float,
    dst_duration: float,
    speed_ratio: float,
    method: str,
    valid_count: int = 0,
    total_count: int = 0,
    fallback_ranges: Optional[Sequence[Tuple[float, float]]] = None,
) -> str:
    """Write a standard Sushi-compatible shift file with speed_ratio & fallback metadata."""
    os.makedirs(os.path.dirname(os.path.abspath(shift_path)), exist_ok=True)
    base_txt = format_shift_file(
        list(segments),
        episode=episode,
        src_duration=src_duration / speed_ratio if speed_ratio > 0 else src_duration,
        dst_duration=dst_duration,
        valid_count=valid_count,
        total_count=total_count,
    )
    header_extra = f"# refined_method: {method}\n# speed_ratio: {speed_ratio:.9f}\n"
    if fallback_ranges:
        fb_str = ", ".join(f"{float(s):.3f}-{float(e):.3f}" for s, e in fallback_ranges if e > s)
        if fb_str:
            header_extra += f"# fallback_ranges: {fb_str}\n"
    with open(shift_path, "w", encoding="utf-8") as fh:
        fh.write(header_extra + base_txt)
    return shift_path


def apply_refined_audio(
    a_tw_paths: Sequence[str],
    shift_file: str,
    output_audio_path: str,
    *,
    target_duration: float,
    speed_ratio: float = 1.0,
    bitrate: str = "192k",
    fallback_audio_path: Optional[str] = None,
    fallback_min_gap_sec: float = 1.5,
    fallback_ranges: Optional[Sequence[Tuple[float, float]]] = None,
) -> Any:
    """Apply ``speed_ratio`` (via lossless PCM ``atempo``) + ``shift_file`` in one final encode.

    When *fallback_audio_path* (``B日`` Japanese audio) is given, any missing
    ``A台`` gap >= *fallback_min_gap_sec* or explicit *fallback_ranges* is
    seamlessly filled with crossfaded ``B日`` audio instead of dead silence.
    """
    os.makedirs(os.path.dirname(os.path.abspath(output_audio_path)), exist_ok=True)
    if abs(speed_ratio - 1.0) <= 1e-6:
        src_arg: Any = list(a_tw_paths) if len(a_tw_paths) > 1 else a_tw_paths[0]
        res = apply_shift(
            src_arg,
            shift_file,
            output_audio_path,
            target_duration=target_duration,
            audio_bitrate=bitrate,
            fallback_audio_path=fallback_audio_path,
            fallback_min_gap_sec=fallback_min_gap_sec,
            fallback_ranges=fallback_ranges,
        )
        if not res.success:
            raise RuntimeError(f"apply_shift failed: {res.error}")
        return res

    with tempfile.TemporaryDirectory(prefix="conan_atempo_") as td:
        stretched_wavs: List[str] = []
        for idx, p in enumerate(a_tw_paths):
            out_w = os.path.join(td, f"part_{idx}.wav")
            cmd = [
                "ffmpeg", "-y", "-v", "error",
                "-i", p,
                "-af", f"atempo={speed_ratio:.9f}",
                "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le",
                out_w,
            ]
            subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=300)
            stretched_wavs.append(out_w)

        src_arg = stretched_wavs if len(stretched_wavs) > 1 else stretched_wavs[0]
        res = apply_shift(
            src_arg,
            shift_file,
            output_audio_path,
            target_duration=target_duration,
            audio_bitrate=bitrate,
            fallback_audio_path=fallback_audio_path,
            fallback_min_gap_sec=fallback_min_gap_sec,
            fallback_ranges=fallback_ranges,
        )
        if not res.success:
            raise RuntimeError(f"apply_shift (atempo={speed_ratio}) failed: {res.error}")
        return res


# ----------------------------------------------------------------------
# Algorithm 2: Pure-DSP Multi-Band Dense Anchor + Optimal Physical DP
# ----------------------------------------------------------------------

def refine_alg2_dsp_dp(
    b_jp_path: str,
    b_tw_l1_path: str,
    base_shift_file: str,
    *,
    num_parts: int = 1,
    step_sec: float = 20.0,
    win_sec: float = 24.0,
    max_lag_sec: float = 2.5,
) -> RefinedPlan:
    """Algorithm 2 (Zero-ML, ~2s): dense 9-channel multiband BGM/onset lag +
    globally optimal NTSC-slope & piecewise-constant DP model."""
    t0 = time.time()
    shift_data = parse_shift_file(base_shift_file)
    sig_jp = _decode_mono_f32(b_jp_path, SAMPLE_RATE_QA)
    sig_tw = _decode_mono_f32(b_tw_l1_path, SAMPLE_RATE_QA)
    dur_b = len(sig_jp) / float(SAMPLE_RATE_QA)

    feat_jp, fps = _extract_multiband_features(sig_jp, SAMPLE_RATE_QA)
    feat_tw, _ = _extract_multiband_features(sig_tw, SAMPLE_RATE_QA)
    n_f = min(feat_jp.shape[1], feat_tw.shape[1])
    half_f = int((win_sec * 0.5) * fps)

    samples: List[AnchorSample] = []
    t_cur = max(20.0, win_sec * 0.5)
    while t_cur <= dur_b - max(20.0, win_sec * 0.5):
        cf = int(t_cur * fps)
        lo = max(0, cf - half_f)
        hi = min(n_f, cf + half_f)
        if hi - lo >= int(10.0 * fps):
            lag_s, pk, zs = _multicue_envelope_lag(
                feat_jp[:, lo:hi], feat_tw[:, lo:hi], fps, max_lag_sec=max_lag_sec
            )
            conf = zs >= 5.0 and pk >= 0.14
            samples.append(
                AnchorSample(
                    time_sec=round(t_cur, 1),
                    lag_ms=round(lag_s * 1000.0, 2),
                    peak=round(pk, 4),
                    zscore=round(zs, 2),
                    confident=conf,
                )
            )
        t_cur += step_sec

    conf_samples = [s for s in samples if s.confident]
    existing_cuts = [s.end + s.shift for s in shift_data.segments[:-1]]
    max_cuts = 2 + max(0, num_parts - 1)

    if len(conf_samples) < 4:
        return RefinedPlan(
            method="alg2_dsp_dp",
            speed_ratio=1.0,
            segments=[(s.start, s.end, s.shift) for s in shift_data.segments],
            samples=samples,
            confident_count=len(conf_samples),
            applied=False,
            elapsed_sec=time.time() - t0,
            summary=f"Insufficient confident DSP anchors ({len(conf_samples)})",
        )

    times = [s.time_sec for s in conf_samples]
    lags = [s.lag_ms / 1000.0 for s in conf_samples]
    raw_med_abs = round(float(np.median([abs(s.lag_ms) for s in conf_samples])), 2)

    slope, pieces, mad_ms = fit_piecewise_physical_model(
        times,
        lags,
        dur_b,
        existing_b_cuts=existing_cuts,
        sig_for_snap=sig_tw,
        sr=SAMPLE_RATE_QA,
        max_cuts=max_cuts,
        cut_penalty_sec=0.55,
        slope_penalty_sec=0.55,
    )
    speed_ratio, new_segs = compose_refined_segments(shift_data.segments, slope, pieces)

    # Only flag as applied improvement if residual is meaningful (> 60ms or non-zero slope)
    max_piece_abs = max(abs(p.offset_sec * 1000.0) for p in pieces)
    applied = (abs(slope) > 1e-6) or (raw_med_abs >= 60.0) or (len(pieces) > 1 and max_piece_abs >= 80.0)
    slope_tag = f"atempo={speed_ratio:.6f}" if abs(slope) > 1e-6 else "speed=1.0"
    summary = (
        f"Alg2(DSP-DP): {len(conf_samples)}/{len(samples)} conf | {slope_tag} | "
        f"{len(pieces)} piece(s) | raw_med={raw_med_abs:.0f}ms -> fit_MAD={mad_ms:.1f}ms"
    )
    return RefinedPlan(
        method="alg2_dsp_dp",
        speed_ratio=speed_ratio,
        segments=new_segs,
        pieces=pieces,
        samples=samples,
        confident_count=len(conf_samples),
        raw_median_abs_lag_ms=raw_med_abs,
        fitted_mad_ms=mad_ms,
        applied=applied,
        elapsed_sec=time.time() - t0,
        summary=summary,
    )


# ----------------------------------------------------------------------
# Algorithm 1: Batched-Window Demucs Vocal-Separation M&E Alignment
# ----------------------------------------------------------------------

def _get_demucs_model() -> Tuple[Any, Any]:
    """Load and cache ``htdemucs`` on Apple Silicon MPS (or CPU fallback)."""
    if "model" not in _DEMUCS_CACHE:
        import torch
        from demucs.pretrained import get_model

        device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
        model = get_model("htdemucs").to(device).eval()
        _DEMUCS_CACHE["model"] = model
        _DEMUCS_CACHE["device"] = device
        logger.info("Loaded Demucs htdemucs on %s", device)
    return _DEMUCS_CACHE["model"], _DEMUCS_CACHE["device"]


def _decode_stereo_44k(path: str) -> np.ndarray:
    cmd = ["ffmpeg", "-v", "error", "-i", path, "-ac", "2", "-ar", "44100", "-f", "f32le", "pipe:1"]
    raw = subprocess.run(cmd, capture_output=True, check=True, timeout=180).stdout
    arr = np.frombuffer(raw, dtype=np.float32)
    n = (len(arr) // 2) * 2
    return arr[:n].reshape(-1, 2).T.copy()  # (2, samples)


def _separate_windows_me_12k(
    wav_stereo: np.ndarray,
    centers_sec: Sequence[float],
    win_sec: float = 7.8,
    batch_size: int = 4,
) -> List[np.ndarray]:
    """Run Demucs ``htdemucs`` ONLY on selected windows in small GPU mini-batches!

    At ``win_sec <= 7.8s`` (native htdemucs segment length), ``split=False``
    executes a single forward pass per batch with zero overlap overhead.
    ``batch_size=4`` + ``torch.mps.empty_cache()`` prevents Apple Silicon
    unified-memory swap thrashing across long multi-episode batches.
    """
    import gc
    import torch
    from demucs.apply import apply_model

    model, device = _get_demucs_model()
    sr = 44100
    # htdemucs exact native training length is 343980 samples (7.800s);
    # with shifts=0 and split=False it runs 100% deterministically in a single GPU pass!
    max_native = 343980
    use_split = win_sec > 7.80
    win_len = int(round(win_sec * sr)) if use_split else min(max_native, int(round(win_sec * sr)))
    half = win_len // 2
    total = wav_stereo.shape[1]

    chunks: List[np.ndarray] = []
    for c in centers_sec:
        ci = int(c * sr)
        lo = ci - half
        hi = lo + win_len
        buf = np.zeros((2, win_len), dtype=np.float32)
        src_lo = max(0, lo)
        src_hi = min(total, hi)
        if src_hi > src_lo:
            dst_lo = src_lo - lo
            buf[:, dst_lo : dst_lo + (src_hi - src_lo)] = wav_stereo[:, src_lo:src_hi]
        chunks.append(buf)

    out_12k: List[np.ndarray] = []
    for i in range(0, len(chunks), batch_size):
        batch = np.stack(chunks[i : i + batch_size], axis=0)  # (B, 2, L)
        x = torch.from_numpy(batch).to(device)
        with torch.no_grad():
            # sources shape: (B, 4, 2, L) -> [drums, bass, other, vocals]
            sources = apply_model(
                model, x, shifts=0, split=use_split, overlap=0.1, progress=False, device=device
            )
            me_mono = sources[:, :3].sum(dim=1).mean(dim=1).cpu().numpy()  # (B, L)
        del x, sources
        if device.type == "mps":
            torch.mps.synchronize()
            torch.mps.empty_cache()
        for row in me_mono:
            out_12k.append(resample_poly(row, 120, 441).astype(np.float32))
    gc.collect()
    return out_12k


def refine_alg1_demucs_me(
    b_jp_path: str,
    b_tw_l1_path: str,
    base_shift_file: str,
    *,
    num_parts: int = 1,
    n_windows: int = 24,
    win_sec: float = 7.8,
    max_lag_sec: float = 2.4,
) -> RefinedPlan:
    """Algorithm 1 (Demucs Vocal-Separation M&E GCC-PHAT + Exact Physical DP).

    Separates ``vocals`` out of batched 7.8s windows across ``B日`` and
    ``B台_L1`` so both reduce to the identical underlying M&E (BGM+SFX) track,
    runs sample-exact 12kHz GCC-PHAT, and fits the globally optimal physical
    NTSC-slope + piecewise-constant model.
    """
    t0 = time.time()
    shift_data = parse_shift_file(base_shift_file)
    wav_jp = _decode_stereo_44k(b_jp_path)
    wav_tw = _decode_stereo_44k(b_tw_l1_path)
    dur_b = min(wav_jp.shape[1], wav_tw.shape[1]) / 44100.0

    # Scale window count cleanly for 1h/2h specials (~1 window every 60s, cap 44)
    eff_windows = max(n_windows, min(44, int(dur_b / 60.0)))
    centers = np.linspace(24.0, max(30.0, dur_b - 24.0), eff_windows).tolist()

    # Also add probe points near major Sushi cut boundaries (±18s) to pinpoint step edges
    existing_cuts = [s.end + s.shift for s in shift_data.segments[:-1]]
    major_cuts = [
        shift_data.segments[i].end + shift_data.segments[i].shift
        for i in range(len(shift_data.segments) - 1)
        if abs(shift_data.segments[i + 1].shift - shift_data.segments[i].shift) >= 0.4
    ]
    for c in major_cuts[:6]:
        for delta in (-22.0, +22.0):
            tc = c + delta
            if 20.0 <= tc <= dur_b - 20.0 and all(abs(tc - x) > 12.0 for x in centers):
                centers.append(tc)
    centers.sort()

    me_jp_list = _separate_windows_me_12k(wav_jp, centers, win_sec=win_sec)
    me_tw_list = _separate_windows_me_12k(wav_tw, centers, win_sec=win_sec)

    # Keep mono 12kHz envelope of B_tw for silence snapping
    sig_tw_12k = _decode_mono_f32(b_tw_l1_path, SAMPLE_RATE_QA)

    samples: List[AnchorSample] = []
    for tc, m_jp, m_tw in zip(centers, me_jp_list, me_tw_list):
        rms_jp = float(np.sqrt(np.mean(m_jp ** 2)))
        rms_tw = float(np.sqrt(np.mean(m_tw ** 2)))
        if min(rms_jp, rms_tw) < 0.004:
            samples.append(AnchorSample(round(tc, 1), 0.0, 0.0, 0.0, False, round(rms_jp, 4), round(rms_tw, 4)))
            continue
        lag_s, pk, zs = _gcc_phat_lag(m_jp, m_tw, SAMPLE_RATE_QA, max_lag_sec=max_lag_sec)
        conf = zs >= 10.0 and pk >= 0.012
        samples.append(
            AnchorSample(
                time_sec=round(tc, 1),
                lag_ms=round(lag_s * 1000.0, 2),
                peak=round(pk, 4),
                zscore=round(zs, 2),
                confident=conf,
                rms_ref=round(rms_jp, 4),
                rms_test=round(rms_tw, 4),
            )
        )

    conf_samples = [s for s in samples if s.confident]
    # Wide fallback (±6s with 16s windows) if < 5 confident matches (e.g., huge A台 vs A日 jump)
    if len(conf_samples) < 5 and max_lag_sec < 6.0:
        wide_centers = centers[::2] if len(centers) > 24 else centers
        me_jp_w = _separate_windows_me_12k(wav_jp, wide_centers, win_sec=16.0, batch_size=6)
        me_tw_w = _separate_windows_me_12k(wav_tw, wide_centers, win_sec=16.0, batch_size=6)
        samples = []
        for tc, m_jp, m_tw in zip(wide_centers, me_jp_w, me_tw_w):
            rms_jp = float(np.sqrt(np.mean(m_jp ** 2)))
            rms_tw = float(np.sqrt(np.mean(m_tw ** 2)))
            if min(rms_jp, rms_tw) < 0.004:
                continue
            lag_s, pk, zs = _gcc_phat_lag(m_jp, m_tw, SAMPLE_RATE_QA, max_lag_sec=6.0)
            conf = zs >= 10.0 and pk >= 0.012
            samples.append(
                AnchorSample(round(tc, 1), round(lag_s * 1000.0, 2), round(pk, 4), round(zs, 2), conf, round(rms_jp, 4), round(rms_tw, 4))
            )
        conf_samples = [s for s in samples if s.confident]

    if len(conf_samples) < 4:
        return RefinedPlan(
            method="alg1_demucs_me",
            speed_ratio=1.0,
            segments=[(s.start, s.end, s.shift) for s in shift_data.segments],
            samples=samples,
            confident_count=len(conf_samples),
            applied=False,
            elapsed_sec=time.time() - t0,
            summary=f"Insufficient confident Demucs M&E anchors ({len(conf_samples)})",
        )

    times = [s.time_sec for s in conf_samples]
    lags = [s.lag_ms / 1000.0 for s in conf_samples]
    raw_med_abs = round(float(np.median([abs(s.lag_ms) for s in conf_samples])), 2)

    max_cuts = 2 + max(0, num_parts - 1)
    slope, pieces, mad_ms = fit_piecewise_physical_model(
        times,
        lags,
        dur_b,
        existing_b_cuts=existing_cuts,
        sig_for_snap=sig_tw_12k,
        sr=SAMPLE_RATE_QA,
        max_cuts=max_cuts,
        cut_penalty_sec=0.35,
        slope_penalty_sec=0.35,
    )
    speed_ratio, new_segs = compose_refined_segments(shift_data.segments, slope, pieces)

    max_piece_abs = max(abs(p.offset_sec * 1000.0) for p in pieces)
    applied = (abs(slope) > 1e-6) or (raw_med_abs >= 45.0) or (len(pieces) > 1 and max_piece_abs >= 60.0)
    slope_tag = f"atempo={speed_ratio:.6f}" if abs(slope) > 1e-6 else "speed=1.0"
    summary = (
        f"Alg1(Demucs-M&E): {len(conf_samples)}/{len(samples)} conf | {slope_tag} | "
        f"{len(pieces)} piece(s) | raw_med={raw_med_abs:.0f}ms -> fit_MAD={mad_ms:.1f}ms"
    )
    return RefinedPlan(
        method="alg1_demucs_me",
        speed_ratio=speed_ratio,
        segments=new_segs,
        pieces=pieces,
        samples=samples,
        confident_count=len(conf_samples),
        raw_median_abs_lag_ms=raw_med_abs,
        fitted_mad_ms=mad_ms,
        applied=applied,
        elapsed_sec=time.time() - t0,
        summary=summary,
    )


# ----------------------------------------------------------------------
# Algorithm 3: Visual Shot-Boundary + 16x9 Cropped Luma Fingerprint
# ----------------------------------------------------------------------

def extract_visual_fingerprint(
    video_path: str,
    cache_npz_path: Optional[str] = None,
    *,
    fps: float = 12.0,
    width: int = 16,
    height: int = 9,
) -> Tuple[np.ndarray, np.ndarray, float]:
    """Extract normalized ``(N, 144)`` cropped luma fingerprints + shot-cut
    impulse curve at ``fps`` via ffmpeg pipe (~2 MB RAM per 24-min episode).

    Crops out the bottom 16% subtitle band and 8-10% edge/watermark margins so
    480P Bilibili hard-subbed video matches 1080P Netflix HDR cleanly.
    """
    if cache_npz_path and os.path.exists(cache_npz_path):
        data = np.load(cache_npz_path)
        return data["frames"], data["shots"], float(data["fps"])

    vf = f"crop=iw*0.84:ih*0.74:iw*0.08:ih*0.10,scale={width}:{height}:flags=area,format=gray"
    cmd = [
        "ffmpeg", "-v", "error",
        "-i", video_path,
        "-an", "-sn",
        "-vf", vf,
        "-r", f"{fps}",
        "-f", "rawvideo",
        "pipe:1",
    ]
    raw = subprocess.run(cmd, capture_output=True, check=True, timeout=600).stdout
    dim = width * height
    n_frames = len(raw) // dim
    arr = np.frombuffer(raw[: n_frames * dim], dtype=np.uint8).reshape(n_frames, dim).astype(np.float32)

    # Zero-mean, unit-L2-norm per frame (invariant to brightness/contrast/HDR grading!)
    mean = arr.mean(axis=1, keepdims=True)
    centered = arr - mean
    norm = np.linalg.norm(centered, axis=1, keepdims=True)
    # Mark flat/black frames with 0 vector so they don't contribute false correlation
    valid_mask = (norm[:, 0] > 20.0)
    frames = np.zeros_like(centered)
    frames[valid_mask] = centered[valid_mask] / norm[valid_mask]

    # Shot-boundary impulse curve: L2 distance between consecutive normalized frames
    shots = np.zeros(n_frames, dtype=np.float32)
    if n_frames > 1:
        shots[1:] = np.linalg.norm(frames[1:] - frames[:-1], axis=1)

    if cache_npz_path:
        os.makedirs(os.path.dirname(os.path.abspath(cache_npz_path)), exist_ok=True)
        np.savez_compressed(cache_npz_path, frames=frames.astype(np.float16), shots=shots, fps=np.float32(fps))

    return frames, shots, fps


def refine_alg3_visual_shot(
    a_tw_video_paths: Sequence[str],
    b_jp_video_path: str,
    base_shift_file: Optional[str] = None,
    *,
    vis_cache_dir: Optional[str] = None,
    fps: float = 12.0,
    win_sec: float = 20.0,
    step_sec: float = 15.0,
    search_margin_sec: float = 20.0,
) -> RefinedPlan:
    """Algorithm 3 (Visual Ground-Truth Oracle): align ``A台`` video directly
    to ``B日`` Netflix video using 1D Shot-Boundary Impulse Correlation
    (100% invariant to aspect-ratio cropping, pillarboxing, HDR remastering,
    and voice/BGM changes!).
    """
    t0 = time.time()
    base_shift = parse_shift_file(base_shift_file) if (base_shift_file and os.path.exists(base_shift_file)) else None

    b_cache = (
        os.path.join(vis_cache_dir, f"B_{os.path.basename(b_jp_video_path)}.npz")
        if vis_cache_dir else None
    )
    fb, sb, fps = extract_visual_fingerprint(b_jp_video_path, b_cache, fps=fps)
    sb = sb.astype(np.float32)
    n_b = len(sb)
    dur_b = n_b / fps

    # Extract and concatenate A台 video parts (preserving exact frame offsets!)
    sa_parts: List[np.ndarray] = []
    for p in a_tw_video_paths:
        a_cache = (
            os.path.join(vis_cache_dir, f"A_{os.path.basename(p)}.npz")
            if vis_cache_dir else None
        )
        _, sa_k, _ = extract_visual_fingerprint(p, a_cache, fps=fps)
        sa_parts.append(sa_k.astype(np.float32))

    sa = np.concatenate(sa_parts, axis=0)
    n_a = len(sa)

    win_f = int(win_sec * fps)
    step_f = int(step_sec * fps)
    margin_f = int(search_margin_sec * fps)

    samples: List[AnchorSample] = []

    for i_a in range(int(10.0 * fps), n_a - win_f - int(5.0 * fps), step_f):
        t_a = (i_a + win_f * 0.5) / fps
        psa = sa[i_a : i_a + win_f]
        # Skip static windows with no camera cuts
        if float(np.max(psa)) < 0.25 or float(np.std(psa)) < 0.03:
            continue
        psa_z = psa - float(np.mean(psa))
        n_psa = float(np.linalg.norm(psa_z)) + 1e-8

        # Search window in B around base_shift prediction
        if base_shift is not None:
            est_b = t_a + base_shift.get_shift(t_a)
            center_b = int(est_b * fps) - win_f // 2
            lo_b = max(0, center_b - margin_f)
            hi_b = min(n_b - win_f, center_b + margin_f)
        else:
            lo_b = 0
            hi_b = n_b - win_f

        if hi_b <= lo_b:
            continue

        # Fast 1D Shot-Boundary Pearson correlation across candidate lags
        n_lags = hi_b - lo_b + 1
        sc = np.empty(n_lags, dtype=np.float32)
        for idx_l in range(n_lags):
            jb = lo_b + idx_l
            psb = sb[jb : jb + win_f]
            psb_z = psb - float(np.mean(psb))
            sc[idx_l] = float(np.dot(psa_z, psb_z) / (n_psa * (float(np.linalg.norm(psb_z)) + 1e-8)))

        best_idx = int(np.argmax(sc))
        best_corr = float(sc[best_idx])

        # Robust Z-score against sidelobes > 1.5s away
        far_mask = np.abs(np.arange(n_lags) - best_idx) > int(1.5 * fps)
        bg = sc[far_mask] if np.any(far_mask) else sc
        bg_med = float(np.median(bg))
        bg_mad = float(np.median(np.abs(bg - bg_med))) + 1e-6
        zscore = (best_corr - bg_med) / (1.4826 * bg_mad)

        # Sub-frame parabolic interpolation (±15ms precision!)
        frac = 0.0
        if 0 < best_idx < n_lags - 1:
            y0, y1, y2 = float(sc[best_idx - 1]), float(sc[best_idx]), float(sc[best_idx + 1])
            denom = y0 - 2.0 * y1 + y2
            if abs(denom) > 1e-8:
                frac = float(np.clip(0.5 * (y0 - y2) / denom, -0.5, 0.5))

        matched_b_start = (lo_b + best_idx + frac) / fps
        matched_b_mid = matched_b_start + win_sec * 0.5
        shift_vis = matched_b_mid - t_a

        if base_shift is not None:
            t_b_l1 = t_a + base_shift.get_shift(t_a)
            lag_vs_l1_ms = (t_b_l1 - matched_b_mid) * 1000.0
        else:
            lag_vs_l1_ms = -shift_vis * 1000.0

        conf = best_corr >= 0.45 and zscore >= 5.5
        samples.append(
            AnchorSample(
                time_sec=round(matched_b_mid if base_shift is not None else t_a, 1),
                lag_ms=round(lag_vs_l1_ms, 2),
                peak=round(best_corr, 4),
                zscore=round(zscore, 2),
                confident=conf,
            )
        )

    conf_samples = [s for s in samples if s.confident]
    if len(conf_samples) < 4 or base_shift is None:
        return RefinedPlan(
            method="alg3_visual_shot",
            speed_ratio=1.0,
            segments=[(s.start, s.end, s.shift) for s in base_shift.segments] if base_shift else [],
            samples=samples,
            confident_count=len(conf_samples),
            applied=False,
            elapsed_sec=time.time() - t0,
            summary=f"Visual alignment found {len(conf_samples)}/{len(samples)} confident windows",
        )

    times = [s.time_sec for s in conf_samples]
    lags = [s.lag_ms / 1000.0 for s in conf_samples]
    raw_med_abs = round(float(np.median([abs(s.lag_ms) for s in conf_samples])), 2)
    existing_cuts = [s.end + s.shift for s in base_shift.segments[:-1]]
    max_cuts = 2 + max(0, len(a_tw_video_paths) - 1)

    slope, pieces, mad_ms = fit_piecewise_physical_model(
        times,
        lags,
        dur_b,
        existing_b_cuts=existing_cuts,
        max_cuts=max_cuts,
        cut_penalty_sec=0.25,
        slope_penalty_sec=0.25,
    )
    speed_ratio, new_segs = compose_refined_segments(base_shift.segments, slope, pieces)
    slope_tag = f"atempo={speed_ratio:.6f}" if abs(slope) > 1e-6 else "speed=1.0"
    summary = (
        f"Alg3(Visual-16x9): {len(conf_samples)}/{len(samples)} conf | {slope_tag} | "
        f"{len(pieces)} piece(s) | raw_med={raw_med_abs:.0f}ms -> fit_MAD={mad_ms:.1f}ms"
    )
    return RefinedPlan(
        method="alg3_visual_shot",
        speed_ratio=speed_ratio,
        segments=new_segs,
        pieces=pieces,
        samples=samples,
        confident_count=len(conf_samples),
        raw_median_abs_lag_ms=raw_med_abs,
        fitted_mad_ms=mad_ms,
        applied=True,
        elapsed_sec=time.time() - t0,
        summary=summary,
    )
