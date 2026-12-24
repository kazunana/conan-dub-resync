"""Deterministic Head & Tail Edge Aligner + Backwards-Jump Sanitizer (Zero AI/LLM).

Solves three systemic failure modes of Sushi's chained body alignment on
Detective Conan (Bilibili overseas ``A`` vs NetflixJP remastered ``B``):

1. **Tail / Next-Episode-Preview Failures**:
   - Missed large tail jumps (`+30s` / `-45s`) when Bilibili and NetflixJP
     arrange ED / Post-ED / Next Episode Preview / Next Conan's Hint differently
     (e.g., ``EP0032`` missing ``+31.49s`` preview, ``EP0143`` missing ``-31.39s`` hint).
   - Spurious backwards-jumping short segments (e.g., ``EP0619`` ``-53.48s``,
     ``EP0724`` ``-161.99s``) that cause ``plan_audio_timeline``'s backward pass
     to truncate the preceding body and blow a 12–20s dead-silence hole.
   - Premature cut-point smearing (e.g., ``EP0262`` cutting 30s early at ``1395s``
     instead of ``1425s``, throwing off both audio and subtitles by 6.6s).
   - Genuinely Netflix-only tail segments absent in ``A`` (e.g., ``EP0032``
     ``1450–1462s`` & ``1471–1484s``, ``EP0262`` final 12s) — explicitly flagged
     as ``fallback_ranges`` so ``apply_shift`` seamlessly fills them with ``B日``
     Japanese original audio instead of dead silence.

2. **Head / Opening Intro Failures**:
   - 15-second Conan opening monologue merged into a shifted OP/body segment
     (e.g., ``EP0143`` true intro shift ``+0.98s`` dragged to ``-2.43s``).

3. **Tail ``A台 ↔ B日`` Cross-Language Residual Correction**:
   - Fine-tunes short tail segments (``>= 5s``) where ``A台`` has a distinct
     local offset relative to ``A日`` (e.g., ``EP0149``, ``EP0437``, ``EP0489``).

All signal processing uses 12kHz mono FFT GCC-PHAT (``A日 → B日``) and
9-channel multiband envelope correlation (``A台 ↔ B日``), running in ~1–2s per
episode on Apple Silicon with zero ML/LLM dependencies.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from scipy import fft as sp_fft

from sushibee.models.config import ShiftData, ShiftSegment, parse_shift_file
from sushibee.utils.file_naming import format_shift_file

from conan_pipeline.qa_verifier import (
    SAMPLE_RATE_QA,
    _decode_mono_f32,
    _extract_multiband_features,
    _multicue_envelope_lag,
)

logger = logging.getLogger(__name__)


@dataclass
class EdgeWindowMatch:
    t_b: float
    t_a: float
    shift: float
    peak: float
    zscore: float
    rms_b: float
    locked: bool
    used_prior: bool = False


@dataclass
class EdgeRefineResult:
    segments: List[Tuple[float, float, float]]
    fallback_ranges: List[Tuple[float, float]] = field(default_factory=list)
    head_modified: bool = False
    tail_modified: bool = False
    sanitized_dropped: int = 0
    tail_tw_adjusted: int = 0
    summary: str = ""


# ----------------------------------------------------------------------
# Signal helpers
# ----------------------------------------------------------------------

def decode_concat_mono_f32(paths: Sequence[str], sr: int = SAMPLE_RATE_QA) -> np.ndarray:
    """Decode and concatenate one or more audio parts at exact *sr* mono float32."""
    parts = [_decode_mono_f32(p, sr) for p in paths]
    if len(parts) == 1:
        return parts[0]
    return np.concatenate(parts, axis=0)


class _PrecomputedSearchTarget:
    """Caches the forward FFT of *sig_a_slice* so scanning 80+ windows takes <0.3s."""

    def __init__(self, sig_a_slice: np.ndarray, a_offset_sec: float, win_n: int, sr: int) -> None:
        self.sig_a = sig_a_slice
        self.a_offset_sec = float(a_offset_sec)
        self.win_n = int(win_n)
        self.sr = int(sr)
        self.n_a = len(sig_a_slice)
        self.valid_len = max(0, self.n_a - self.win_n + 1)
        if self.valid_len > 0:
            self.nfft = int(sp_fft.next_fast_len(self.n_a + self.win_n, real=True))
            self.X = sp_fft.rfft(sig_a_slice.astype(np.float32), n=self.nfft)
        else:
            self.nfft = 0
            self.X = None


def _gcc_phat_search_segment(
    sig_a_slice: np.ndarray,
    a_offset_sec: float,
    win_b: np.ndarray,
    sr: int,
    *,
    prior_shift: Optional[float] = None,
    t_b: float = 0.0,
    prior_radius_sec: float = 1.5,
    prior_z_min: float = 10.0,
    prior_pk_min: float = 0.0085,
    precomputed: Optional[_PrecomputedSearchTarget] = None,
) -> Tuple[float, float, float, bool]:
    """FFT GCC-PHAT search of *win_b* across *sig_a_slice* with continuity prior.

    If *prior_shift* is given, first checks the local neighborhood
    ``t_A_expected = t_b - prior_shift ± prior_radius_sec``.  Keeping the prior
    when its local peak is confident prevents repeating OP/ED musical choruses
    (e.g. ``EP0262`` repeating 18.78s ED loop) from hijacking a locked segment.

    Returns ``(t_a_sec, peak_val, zscore, used_prior)``.
    """
    n_w = len(win_b)
    if precomputed is not None and precomputed.X is not None and precomputed.valid_len > 0 and n_w == precomputed.win_n:
        nfft = precomputed.nfft
        X = precomputed.X
        valid_len = precomputed.valid_len
        a_offset_sec = precomputed.a_offset_sec
    else:
        n_a = len(sig_a_slice)
        if n_a <= n_w or n_w < sr:
            return a_offset_sec, 0.0, 0.0, False
        nfft = int(sp_fft.next_fast_len(n_a + n_w, real=True))
        X = sp_fft.rfft(sig_a_slice.astype(np.float32), n=nfft)
        valid_len = n_a - n_w + 1

    Y = sp_fft.rfft(win_b.astype(np.float32), n=nfft)
    R = X * np.conj(Y)
    R /= (np.abs(R) + 1e-9)
    cc = sp_fft.irfft(R, n=nfft)[:valid_len]

    med = float(np.median(cc))
    mad = float(np.median(np.abs(cc - med))) + 1e-12
    scale = 1.4826 * mad

    # 1. Check continuity prior window first
    if prior_shift is not None:
        exp_a = t_b - prior_shift - a_offset_sec
        lo_i = max(0, int((exp_a - prior_radius_sec) * sr))
        hi_i = min(len(cc), int((exp_a + prior_radius_sec) * sr) + 1)
        if hi_i > lo_i + 10:
            loc = cc[lo_i:hi_i]
            loc_rel = int(np.argmax(loc))
            loc_idx = lo_i + loc_rel
            loc_pk = float(cc[loc_idx])
            loc_z = (loc_pk - med) / scale
            if loc_z >= prior_z_min and loc_pk >= prior_pk_min:
                frac = _parabolic_peak(cc, loc_idx)
                return a_offset_sec + (loc_idx + frac) / sr, loc_pk, float(loc_z), True

    # 2. Full unconstrained search
    best_idx = int(np.argmax(cc))
    best_pk = float(cc[best_idx])
    best_z = (best_pk - med) / scale
    frac = _parabolic_peak(cc, best_idx)
    return a_offset_sec + (best_idx + frac) / sr, best_pk, float(best_z), False


def _parabolic_peak(arr: np.ndarray, idx: int) -> float:
    if 0 < idx < len(arr) - 1:
        y0, y1, y2 = float(arr[idx - 1]), float(arr[idx]), float(arr[idx + 1])
        denom = y0 - 2.0 * y1 + y2
        if abs(denom) > 1e-12:
            return float(np.clip(0.5 * (y0 - y2) / denom, -0.5, 0.5))
    return 0.0


# ----------------------------------------------------------------------
# Bogus backwards-jump sanitizer (kills EP0619 / EP0724 silence holes)
# ----------------------------------------------------------------------

def sanitize_backwards_jumps(
    segments: Sequence[ShiftSegment],
    *,
    max_short_dur: float = 35.0,
    min_overlap_sec: float = 2.0,
) -> Tuple[List[ShiftSegment], int]:
    """Drop isolated short segments whose destination range jumps sharply backwards
    across an established preceding segment.

    In ``EP0619`` and ``EP0724``, Sushi produced a ~12.5s bogus segment near the
    tail with a ``-55s`` backwards jump (``dst_end < prev_dst_end``), causing
    ``plan_audio_timeline``'s backward pass to chop 25s off the body and insert
    a 12–20s dead-silence hole.
    """
    if len(segments) <= 1:
        return list(segments), 0

    ordered = sorted(segments, key=lambda s: (s.start, s.end))
    kept: List[ShiftSegment] = []
    dropped = 0

    for idx, seg in enumerate(ordered):
        seg_dur = seg.end - seg.start
        seg_dst_s = seg.start + seg.shift
        seg_dst_e = seg.end + seg.shift

        if kept and seg_dur <= max_short_dur:
            prev = kept[-1]
            prev_dur = prev.end - prev.start
            prev_dst_e = prev.end + prev.shift
            # Short segment lands completely before the end of a much longer locked segment
            if prev_dur >= 60.0 and seg_dst_e <= prev_dst_e - min_overlap_sec:
                # Extra check: if there is a following segment that resumes near prev_dst_e,
                # this short backwards segment is 100% spurious!
                has_resuming_next = (
                    idx + 1 < len(ordered)
                    and (ordered[idx + 1].start + ordered[idx + 1].shift) >= prev_dst_e - 3.0
                )
                if has_resuming_next or (seg_dst_s < prev_dst_e - 8.0):
                    dropped += 1
                    continue
        kept.append(seg)

    return kept, dropped


# ----------------------------------------------------------------------
# Plateau segmentation of unconstrained edge windows
# ----------------------------------------------------------------------

@dataclass
class _Plateau:
    b_start: float
    b_end: float
    shift: float
    n_locked: int
    mean_z: float
    t_a_start: float
    t_a_end: float


def _extract_edge_plateaus(
    windows: Sequence[EdgeWindowMatch],
    *,
    win_sec: float,
    step_sec: float,
    region_start_b: float,
    region_end_b: float,
    min_run_locked: int = 2,
    shift_tol_sec: float = 0.25,
    min_a_time: Optional[float] = None,
    max_a_time: Optional[float] = None,
    max_same_shift_bridge_sec: float = 35.0,
    allow_single_window: bool = False,
    require_shift_jump_for_fallback: bool = False,
) -> Tuple[List[_Plateau], List[Tuple[float, float]]]:
    """Group locked GCC-PHAT windows into clean constant-shift plateaus + unmatched fallback gaps.

    Rules:
      - Consecutive locked windows with ``|shift_i - shift_med| <= shift_tol_sec``
        form a candidate plateau.
      - Silent B windows (``rms_b < 0.004``) between two identical-shift plateaus
        bridge seamlessly instead of creating false fallback gaps.
      - Monotonicity: a plateau whose ``t_a`` jumps backwards past ``min_a_time``
        (minus 3.0s tolerance) is rejected as a false echo/chorus match.
      - Any remaining audible region on ``[region_start_b, region_end_b]`` of
        length ``>= 2.0s`` uncovered by a valid plateau becomes a ``fallback_range``.
    """
    n = len(windows)
    if n == 0:
        return [], []

    # 1. Group locked windows into contiguous runs of consistent shift
    runs: List[List[EdgeWindowMatch]] = []
    cur_run: List[EdgeWindowMatch] = []
    for w in windows:
        if not w.locked:
            if cur_run:
                runs.append(cur_run)
                cur_run = []
            continue
        if not cur_run:
            cur_run = [w]
            continue
        ref_sh = float(np.median([x.shift for x in cur_run]))
        if abs(w.shift - ref_sh) <= shift_tol_sec and (w.t_b - cur_run[-1].t_b) <= step_sec * 2.5:
            cur_run.append(w)
        else:
            runs.append(cur_run)
            cur_run = [w]
    if cur_run:
        runs.append(cur_run)

    # 2. Bridge runs separated only by brief silence or noisy song frames if they share the SAME shift
    bridged: List[List[EdgeWindowMatch]] = []
    for run in runs:
        sh = float(np.median([x.shift for x in run]))
        if bridged:
            prev_sh = float(np.median([x.shift for x in bridged[-1]]))
            gap_b = run[0].t_b - bridged[-1][-1].t_b
            if abs(sh - prev_sh) <= shift_tol_sec and gap_b <= max_same_shift_bridge_sec:
                bridged[-1].extend(run)
                continue
        bridged.append(list(run))

    # 3. Filter plateaus by minimum support & monotonicity
    plateaus: List[_Plateau] = []
    cur_min_a = min_a_time if min_a_time is not None else -1e9
    for run in bridged:
        med_z = float(np.median([x.zscore for x in run]))
        # Require >= min_run_locked windows, or (for tail tip only) 1 ultra-strong window
        if len(run) < min_run_locked and not (
            allow_single_window and len(run) == 1 and run[0].zscore >= 22.0 and run[0].peak >= 0.025
        ):
            continue
        # Reject weak 2-window coincidences unless zscore is clearly above noise floor
        if len(run) == 2 and med_z < 13.0:
            continue
        med_shift = float(np.median([x.shift for x in run]))
        # Window [t_b, t_b + win_sec] matched -> effective span covers [first.t_b, last.t_b + win_sec]
        b_s = max(region_start_b, run[0].t_b)
        b_e = min(region_end_b, run[-1].t_b + win_sec)
        ta_s = b_s - med_shift
        ta_e = b_e - med_shift
        if ta_s < cur_min_a - 3.0:
            continue
        if max_a_time is not None and ta_e > max_a_time + 3.0:
            continue
        # Clamp b_s so consecutive plateaus don't overlap on B
        if plateaus and b_s < plateaus[-1].b_end:
            mid = 0.5 * (plateaus[-1].b_end + b_s)
            plateaus[-1].b_end = mid
            plateaus[-1].t_a_end = mid - plateaus[-1].shift
            b_s = mid
            ta_s = b_s - med_shift
        if b_e - b_s < 1.5:
            continue
        plateaus.append(
            _Plateau(
                b_start=round(b_s, 3),
                b_end=round(b_e, 3),
                shift=round(med_shift, 3),
                n_locked=len(run),
                mean_z=round(med_z, 2),
                t_a_start=round(ta_s, 3),
                t_a_end=round(ta_e, 3),
            )
        )
        cur_min_a = max(cur_min_a, ta_e - 2.0)

    # Extend boundary plateaus slightly to region edges if close (<= 2.5s) and no audible gap
    if plateaus:
        if plateaus[0].b_start - region_start_b <= 2.5:
            plateaus[0].b_start = round(region_start_b, 3)
            plateaus[0].t_a_start = round(plateaus[0].b_start - plateaus[0].shift, 3)
        if region_end_b - plateaus[-1].b_end <= 2.5:
            plateaus[-1].b_end = round(region_end_b, 3)
            plateaus[-1].t_a_end = round(plateaus[-1].b_end - plateaus[-1].shift, 3)

    # 4. Compute uncovered audible gaps >= 2.0s as B日 fallback ranges
    fallback_gaps: List[Tuple[float, float]] = []

    def _gap_is_audible(g_s: float, g_e: float) -> bool:
        if g_e - g_s < 2.0:
            return False
        mid_wins = [w for w in windows if (w.t_b + win_sec * 0.5) >= g_s and (w.t_b + win_sec * 0.5) <= g_e]
        if not mid_wins:
            return (g_e - g_s) >= 3.0
        audible_cnt = sum(1 for w in mid_wins if w.rms_b >= 0.0045)
        return audible_cnt >= max(1, int(0.4 * len(mid_wins)))

    cursor = region_start_b
    prev_p: Optional[_Plateau] = None
    for p in plateaus:
        has_shift_jump = prev_p is None or abs(p.shift - prev_p.shift) >= 1.5
        if p.b_start - cursor >= 2.0 and _gap_is_audible(cursor, p.b_start) and (
            not require_shift_jump_for_fallback or has_shift_jump
        ):
            fallback_gaps.append((round(cursor, 3), round(p.b_start, 3)))
        elif p.b_start > cursor:
            # Close silent/same-shift seam cleanly without triggering false fallback
            p.b_start = round(cursor, 3)
            p.t_a_start = round(p.b_start - p.shift, 3)
        cursor = p.b_end
        prev_p = p

    if region_end_b - cursor >= 2.0 and _gap_is_audible(cursor, region_end_b) and (
        not require_shift_jump_for_fallback or not plateaus
    ):
        fallback_gaps.append((round(cursor, 3), round(region_end_b, 3)))

    return plateaus, fallback_gaps


# ----------------------------------------------------------------------
# Main Head & Tail Edge Aligner (A日 -> B日)
# ----------------------------------------------------------------------

def refine_edges_a_jp_to_b_jp(
    a_jp_paths: Sequence[str],
    b_jp_path: str,
    base_shift_file: str,
    *,
    head_scan_sec: float = 125.0,
    tail_scan_sec: float = 72.0,
    win_sec: float = 4.0,
    step_sec: float = 1.5,
    z_lock_min: float = 11.0,
    pk_lock_min: float = 0.0085,
) -> EdgeRefineResult:
    """Refine head (intro/OP) and tail (post-ED/preview/hint) segments via unconstrained GCC-PHAT.

    Preserves Sushi's verified middle body completely untouched, while:
      1) Removing bogus backwards-jumping short segments;
      2) Detecting & fixing head intro shift discrepancies (e.g. ``EP0143``);
      3) Detecting & fixing tail preview/hint jumps and premature cuts
         (e.g. ``EP0032``, ``EP0143``, ``EP0262``, ``EP0619``, ``EP0724``);
      4) Emitting exact ``fallback_ranges`` for audible ``B日`` regions truly
         absent from ``A日`` (to be filled with ``B日`` Japanese audio).
    """
    shift_data = parse_shift_file(base_shift_file)
    sanitized_segs, n_dropped = sanitize_backwards_jumps(shift_data.segments)

    sig_a = decode_concat_mono_f32(a_jp_paths, SAMPLE_RATE_QA)
    sig_b = _decode_mono_f32(b_jp_path, SAMPLE_RATE_QA)
    dur_a = len(sig_a) / float(SAMPLE_RATE_QA)
    dur_b = len(sig_b) / float(SAMPLE_RATE_QA)

    if dur_b < 180.0 or not sanitized_segs:
        return EdgeRefineResult(
            segments=[(s.start, s.end, s.shift) for s in sanitized_segs],
            fallback_ranges=list(shift_data.fallback_ranges),
            sanitized_dropped=n_dropped,
            summary="Episode too short for edge refinement",
        )

    # Helper to look up base body shift at a destination B time
    def _base_shift_at_b(t_b: float) -> float:
        best_s = sanitized_segs[0].shift
        best_d = float("inf")
        for seg in sanitized_segs:
            bs = seg.start + seg.shift
            be = seg.end + seg.shift
            if bs <= t_b <= be:
                return seg.shift
            d = min(abs(t_b - bs), abs(t_b - be))
            if d < best_d:
                best_d = d
                best_s = seg.shift
        return best_s

    # Anchor body shifts safely inside the body
    head_limit_b = min(head_scan_sec, dur_b * 0.25)
    tail_start_b = max(head_limit_b + 30.0, dur_b - tail_scan_sec)

    body_head_anchor_shift = _base_shift_at_b(head_limit_b + 15.0)
    body_tail_anchor_shift = _base_shift_at_b(tail_start_b - 15.0)

    win_n = int(round(win_sec * SAMPLE_RATE_QA))

    # --- 1. TAIL SCAN (last tail_scan_sec of B vs last ~145s of A) ---
    # Anchor A tail start safely before expected A position at tail_start_b
    exp_a_tail_start = max(0.0, tail_start_b - body_tail_anchor_shift - 25.0)
    a_tail_off = max(0.0, min(exp_a_tail_start, dur_a - 145.0))
    sig_a_tail = sig_a[int(a_tail_off * SAMPLE_RATE_QA):]
    tail_target = _PrecomputedSearchTarget(sig_a_tail, a_tail_off, win_n, SAMPLE_RATE_QA)

    tail_wins: List[EdgeWindowMatch] = []
    cur_prior: Optional[float] = body_tail_anchor_shift
    t_b = tail_start_b
    while t_b <= dur_b - win_sec + 0.05:
        i0 = int(t_b * SAMPLE_RATE_QA)
        i1 = min(len(sig_b), i0 + win_n)
        if i1 - i0 < win_n * 0.8:
            break
        wb = sig_b[i0:i1]
        rms_b = float(np.sqrt(np.mean(wb ** 2)))
        if rms_b < 0.003:
            tail_wins.append(EdgeWindowMatch(t_b, max(0.0, t_b - (cur_prior or 0.0)), cur_prior or 0.0, 0.0, 0.0, rms_b, False))
            t_b += step_sec
            continue
        ta, pk, zs, used_prior = _gcc_phat_search_segment(
            sig_a_tail,
            a_tail_off,
            wb,
            SAMPLE_RATE_QA,
            prior_shift=cur_prior,
            t_b=t_b,
            prior_radius_sec=1.5,
            prior_z_min=10.0,
            prior_pk_min=pk_lock_min,
            precomputed=tail_target,
        )
        sh = t_b - ta
        locked = (zs >= z_lock_min and pk >= pk_lock_min) or used_prior
        if locked:
            cur_prior = sh
        tail_wins.append(EdgeWindowMatch(t_b, ta, sh, pk, zs, rms_b, locked, used_prior))
        t_b += step_sec

    # Expected minimum t_A at tail_start_b (cannot jump way backwards into middle of episode)
    min_a_tail = max(0.0, (tail_start_b - body_tail_anchor_shift) - 5.0)
    tail_plateaus, tail_fallbacks = _extract_edge_plateaus(
        tail_wins,
        win_sec=win_sec,
        step_sec=step_sec,
        region_start_b=tail_start_b,
        region_end_b=dur_b,
        min_run_locked=2,
        shift_tol_sec=0.30,
        min_a_time=min_a_tail,
        max_a_time=dur_a + 1.0,
        max_same_shift_bridge_sec=22.0,
        allow_single_window=True,
        require_shift_jump_for_fallback=False,
    )

    # Decide if tail changed meaningfully vs existing sanitized segments
    tail_modified = bool(tail_fallbacks) or (n_dropped > 0)
    if not tail_modified and tail_plateaus:
        for p in tail_plateaus:
            mid_b = 0.5 * (p.b_start + p.b_end)
            old_sh = _base_shift_at_b(mid_b)
            if abs(p.shift - old_sh) >= 0.35:
                tail_modified = True
                break

    # --- 2. HEAD SCAN (first head_limit_b of B vs first ~165s of A) ---
    a_head_end = min(dur_a, head_limit_b + abs(body_head_anchor_shift) + 55.0)
    sig_a_head = sig_a[: int(a_head_end * SAMPLE_RATE_QA)]
    head_target = _PrecomputedSearchTarget(sig_a_head, 0.0, win_n, SAMPLE_RATE_QA)

    head_wins: List[EdgeWindowMatch] = []
    # Initialize head prior from Sushi's opening shift so already-locked intros/OPs
    # stay anchored instead of jumping to a repeating OP chorus 90s later (e.g. EP0453).
    old_head_shift = _base_shift_at_b(8.0)
    head_prior: Optional[float] = old_head_shift
    t_b = 0.0
    while t_b <= head_limit_b - win_sec + 0.05:
        i0 = int(t_b * SAMPLE_RATE_QA)
        i1 = min(len(sig_b), i0 + win_n)
        if i1 - i0 < win_n * 0.8:
            break
        wb = sig_b[i0:i1]
        rms_b = float(np.sqrt(np.mean(wb ** 2)))
        if rms_b < 0.003:
            head_wins.append(EdgeWindowMatch(t_b, max(0.0, t_b - (head_prior or 0.0)), head_prior or 0.0, 0.0, 0.0, rms_b, False))
            t_b += step_sec
            continue
        ta, pk, zs, used_prior = _gcc_phat_search_segment(
            sig_a_head,
            0.0,
            wb,
            SAMPLE_RATE_QA,
            prior_shift=head_prior,
            t_b=t_b,
            prior_radius_sec=1.5,
            prior_z_min=10.5,
            prior_pk_min=pk_lock_min,
            precomputed=head_target,
        )
        sh = t_b - ta
        locked = (zs >= z_lock_min and pk >= pk_lock_min) or used_prior
        if locked:
            head_prior = sh
        head_wins.append(EdgeWindowMatch(t_b, ta, sh, pk, zs, rms_b, locked, used_prior))
        t_b += step_sec

    head_plateaus, head_fallbacks = _extract_edge_plateaus(
        head_wins,
        win_sec=win_sec,
        step_sec=step_sec,
        region_start_b=0.0,
        region_end_b=head_limit_b,
        min_run_locked=3,
        shift_tol_sec=0.30,
        min_a_time=-2.0,
        max_a_time=a_head_end + 1.0,
        max_same_shift_bridge_sec=50.0,
        allow_single_window=False,
        require_shift_jump_for_fallback=True,
    )
    # Reject implausible opening-echo plateaus (e.g. t_B=0 jumping 90s forward into OP outro)
    head_plateaus = [
        p for p in head_plateaus
        if not (p.b_start < 20.0 and p.t_a_start > 45.0 and abs(p.shift - body_head_anchor_shift) > 35.0)
    ]
    # Only replace head if the opening 0..35s actually disagrees with Sushi by >= 0.40s
    # and the refined head doesn't create an implausibly large (>60s) fallback hole!
    head_modified = False
    for p in head_plateaus:
        if p.b_start <= 35.0:
            mid_b = 0.5 * (p.b_start + min(p.b_end, 35.0))
            old_sh = _base_shift_at_b(mid_b)
            if abs(p.shift - old_sh) >= 0.40:
                head_modified = True
                break
    if head_modified and sum(e - s for s, e in head_fallbacks) > 60.0:
        head_modified = False
    if not head_modified:
        head_fallbacks = []

    # --- 3. Splice refined head + preserved body + refined tail on B timeline -> A segments ---
    # Convert existing sanitized_segs into B-timeline intervals clipped to [body_lo_b, body_hi_b]
    body_lo_b = head_limit_b if (head_modified and head_plateaus) else 0.0
    body_hi_b = tail_start_b if (tail_modified and (tail_plateaus or tail_fallbacks)) else dur_b

    combined_b_pieces: List[Tuple[float, float, float]] = []  # (b_start, b_end, shift)

    if head_modified and head_plateaus:
        for p in head_plateaus:
            combined_b_pieces.append((p.b_start, p.b_end, p.shift))

    # Extract body pieces from sanitized_segs clipped to [body_lo_b, body_hi_b]
    for i, seg in enumerate(sanitized_segs):
        s_a0 = 0.0 if i == 0 else seg.start
        s_a1 = sanitized_segs[i + 1].start if i + 1 < len(sanitized_segs) else dur_a
        b0 = max(0.0, s_a0 + seg.shift)
        b1 = min(dur_b, s_a1 + seg.shift)
        cb0 = max(b0, body_lo_b)
        cb1 = min(b1, body_hi_b)
        if cb1 - cb0 >= 0.25:
            combined_b_pieces.append((round(cb0, 3), round(cb1, 3), round(seg.shift, 3)))

    if tail_modified and tail_plateaus:
        for p in tail_plateaus:
            combined_b_pieces.append((p.b_start, p.b_end, p.shift))

    # Sort by B timeline, merge consecutive pieces with nearly identical shift, convert back to A segments
    combined_b_pieces.sort(key=lambda x: (x[0], x[1]))
    merged_b: List[Tuple[float, float, float]] = []
    for b0, b1, sh in combined_b_pieces:
        if merged_b and abs(merged_b[-1][2] - sh) <= 0.12 and abs(b0 - merged_b[-1][1]) <= 1.5:
            pb0, pb1, psh = merged_b[-1]
            d1, d2 = pb1 - pb0, b1 - b0
            avg_sh = (psh * d1 + sh * d2) / max(d1 + d2, 1e-6)
            merged_b[-1] = (pb0, max(pb1, b1), round(avg_sh, 3))
        else:
            # Avoid tiny overlap on B timeline
            if merged_b and b0 < merged_b[-1][1]:
                b0 = merged_b[-1][1]
            if b1 - b0 >= 0.25:
                merged_b.append((round(b0, 3), round(b1, 3), round(sh, 3)))

    # Convert B-pieces to sorted, non-overlapping A-timeline ShiftSegments
    out_segs: List[Tuple[float, float, float]] = []
    for b0, b1, sh in merged_b:
        a0 = max(0.0, b0 - sh)
        a1 = min(dur_a, b1 - sh)
        if a1 - a0 < 0.20:
            continue
        # Ensure strict A-start monotonicity for parse_shift_file / plan_audio_timeline
        if out_segs and a0 < out_segs[-1][1]:
            if abs(sh - out_segs[-1][2]) <= 0.15:
                out_segs[-1] = (out_segs[-1][0], max(out_segs[-1][1], round(a1, 3)), out_segs[-1][2])
                continue
            # Trim previous segment's end slightly if it only overhung by probe padding,
            # or advance a0 if a positive shift jump starts cleanly inside A
            if a0 > out_segs[-1][0] + 0.5:
                out_segs[-1] = (out_segs[-1][0], round(a0 - 0.01, 3), out_segs[-1][2])
            else:
                a0 = out_segs[-1][1] + 0.01
                if a1 - a0 < 0.20:
                    continue
        out_segs.append((round(a0, 3), round(a1, 3), round(sh, 3)))

    all_fallbacks = sorted(set(head_fallbacks + tail_fallbacks))
    if not out_segs:
        out_segs = [(s.start, s.end, s.shift) for s in sanitized_segs]

    notes = []
    if n_dropped:
        notes.append(f"dropped {n_dropped} backwards jump(s)")
    if head_modified:
        notes.append(f"head refined ({len(head_plateaus)} plateau(s))")
    if tail_modified:
        notes.append(f"tail refined ({len(tail_plateaus)} plateau(s))")
    if all_fallbacks:
        fb_sec = sum(e - s for s, e in all_fallbacks)
        notes.append(f"B-jp fallback {len(all_fallbacks)} gap(s) ({fb_sec:.1f}s)")
    summary = "; ".join(notes) if notes else "Edges already consistent with body"

    return EdgeRefineResult(
        segments=out_segs,
        fallback_ranges=all_fallbacks,
        head_modified=head_modified,
        tail_modified=tail_modified,
        sanitized_dropped=n_dropped,
        summary=summary,
    )


# ----------------------------------------------------------------------
# Tail A台 <-> B日 Cross-Language Micro-Alignment (fixes EP0149/0437/0489)
# ----------------------------------------------------------------------

def refine_tail_tw_segments(
    a_tw_paths: Sequence[str],
    b_jp_path: str,
    segments: Sequence[Tuple[float, float, float]],
    *,
    speed_ratio: float = 1.0,
    fallback_ranges: Sequence[Tuple[float, float]] = (),
    tail_window_sec: float = 55.0,
    min_lag_adjust_sec: float = 0.14,
    max_lag_sec: float = 2.5,
) -> Tuple[List[Tuple[float, float, float]], List[Tuple[float, float]], int]:
    """Check each non-fallback tail segment (``t_B >= dur_B - tail_window_sec``) directly
    against ``B日`` via 9-channel multiband envelope correlation.

    Fixes cases where ``A台`` has a distinct local offset from ``A日`` specifically in
    the Next Episode Preview / Next Conan's Hint (e.g. ``EP0149`` ``-1.13s``,
    ``EP0437`` ``-483ms``, ``EP0489`` ``+438ms``), and upgrades dead-silent ``A台``
    tail spans (while ``B日`` is audible) to ``B日`` fallback ranges.
    """
    sig_b = _decode_mono_f32(b_jp_path, SAMPLE_RATE_QA)
    sig_atw = decode_concat_mono_f32(a_tw_paths, SAMPLE_RATE_QA)
    dur_b = len(sig_b) / float(SAMPLE_RATE_QA)
    dur_atw = len(sig_atw) / float(SAMPLE_RATE_QA)

    if dur_b < 120.0 or not segments:
        return list(segments), list(fallback_ranges), 0

    feat_b, fps = _extract_multiband_features(sig_b, SAMPLE_RATE_QA)
    feat_a, _ = _extract_multiband_features(sig_atw, SAMPLE_RATE_QA)

    new_segs: List[Tuple[float, float, float]] = []
    new_fb = list(fallback_ranges)
    adjusted = 0

    tail_cut_b = dur_b - tail_window_sec

    for a0, a1, sh in segments:
        b0 = a0 + sh
        b1 = a1 + sh
        seg_dur = b1 - b0

        # Only inspect distinct tail segments (<= 65s long, landing inside last tail_window_sec)
        if b1 <= tail_cut_b + 5.0 or seg_dur < 5.0 or seg_dur > 70.0:
            new_segs.append((a0, a1, sh))
            continue

        # Skip if already mostly inside fallback_ranges
        mid_b = 0.5 * (max(b0, tail_cut_b) + min(b1, dur_b))
        if any(fs <= mid_b <= fe for fs, fe in new_fb):
            new_segs.append((a0, a1, sh))
            continue

        chk_b0 = max(0.0, b0)
        chk_b1 = min(dur_b, b1)
        chk_dur = chk_b1 - chk_b0
        if chk_dur < 5.0:
            new_segs.append((a0, a1, sh))
            continue

        # Map back to unstretched A_tw time
        chk_a0 = max(0.0, (chk_b0 - sh) * speed_ratio)
        chk_a1 = min(dur_atw, chk_a0 + chk_dur * speed_ratio)
        if chk_a1 - chk_a0 < 4.5:
            new_segs.append((a0, a1, sh))
            continue

        # Check RMS: if A_tw is dead silent while B_jp is clearly audible -> fallback to B日!
        rms_b = float(np.sqrt(np.mean(sig_b[int(chk_b0 * SAMPLE_RATE_QA): int(chk_b1 * SAMPLE_RATE_QA)] ** 2)))
        rms_a = float(np.sqrt(np.mean(sig_atw[int(chk_a0 * SAMPLE_RATE_QA): int(chk_a1 * SAMPLE_RATE_QA)] ** 2)))
        if rms_b >= 0.012 and rms_a < 0.002:
            new_fb.append((round(chk_b0, 3), round(chk_b1, 3)))
            adjusted += 1
            continue

        # Multiband cross-language lag check on this tail segment
        fb_lo = int(chk_b0 * fps)
        fb_hi = min(feat_b.shape[1], int(chk_b1 * fps))
        fa_lo = int(chk_a0 * fps)
        fa_hi = min(feat_a.shape[1], fa_lo + (fb_hi - fb_lo))
        n_f = min(fb_hi - fb_lo, fa_hi - fa_lo)
        if n_f < int(4.5 * fps):
            new_segs.append((a0, a1, sh))
            continue

        lag_s, pk, zs = _multicue_envelope_lag(
            feat_b[:, fb_lo: fb_lo + n_f],
            feat_a[:, fa_lo: fa_lo + n_f],
            fps,
            max_lag_sec=min(max_lag_sec, chk_dur * 0.35),
        )
        # Positive lag_s means A_tw sounds LATE relative to B_jp -> decrease shift by lag_s
        if zs >= 5.5 and pk >= 0.16 and abs(lag_s) >= min_lag_adjust_sec:
            sh_adj = round(sh - lag_s, 3)
            new_segs.append((a0, a1, sh_adj))
            adjusted += 1
            logger.info(
                "Tail A台↔B日 micro-adjust [B %.1f..%.1fs]: lag=%+.0fms (z=%.1f, pk=%.3f) -> shift %.3f -> %.3f",
                chk_b0, chk_b1, lag_s * 1000.0, zs, pk, sh, sh_adj,
            )
        else:
            new_segs.append((a0, a1, sh))

    return new_segs, new_fb, adjusted
