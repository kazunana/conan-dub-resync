"""Deterministic single-episode alignment orchestrator (Phase 1 & Phase 2 ready).

Zero AI/LLM dependencies.  Given resolved local input paths for one ``B日``
episode, executes the complete 4-artifact + QA pipeline:
  1. Sushi ``A日 → B日`` (12000 Hz mono PCM WAV, probe_interval=0.5s, timeout=900s)
     - For 1:1 episodes: runs Sushi directly with ``window=30, max_window=60``
       (and ``max_valid_shift=65s`` to handle 15-35s recap/OP cuts).
     - For multi-part split specials (e.g. ``EP11 -> [11, 12]``, ``EP52 -> [53, 54]``,
       ``EP174 -> [185..188]``): locates each part's coarse position inside ``B日``
       via fast whole-episode spectral-envelope FFT correlation (~0.2s), slices the
       matched ``B日`` window, runs fast Sushi per part (~15s/part), and maps all
       segments back into the global concatenated ``A → B`` coordinate frame.
       This cleanly excises redundant mid-episode ED/OP segments without window
       overflow or 900s timeouts!
     -> ``output/shifts/EP{B:04d}_shift.txt``
  2. Shift apply to ``A台`` audio (uniform PCM WAV -> single high-quality AAC encode)
     -> ``output/audio/EP{B:04d}_tw.m4a``
  3. Shift apply & 1920x1080 normalization to Taiwanese OCR ASS / SRT (+ ref diff)
     -> ``output/subtitles/EP{B:04d}_tw.ass`` & ``.srt``
  4. Shift apply & seam cleanup to Bilibili ``.ass`` danmaku (TW & JP explicit)
     -> ``output/danmaku/EP{B:04d}_danmaku_tw.ass`` & ``_jp.ass``
  5. Layer 1 Deterministic Signal-Level QA verification + diagnostic PNG plot.
"""

from __future__ import annotations

import logging
import os
import subprocess
import tempfile
import wave
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

import numpy as np
from scipy.signal import stft

from sushibee.core.shift_applier import apply_shift
from sushibee.core.shift_calculator import ShiftCalculator, SushiConfig
from sushibee.core.transcoder import Transcoder
from sushibee.utils.ffmpeg import probe_duration
from sushibee.utils.file_naming import format_shift_file

from conan_pipeline.qa_verifier import (
    EpisodeQAResult,
    _extract_multiband_features,
    _gcc_phat_lag,
    _multicue_envelope_lag,
    verify_episode,
)
from conan_pipeline.subtitle_danmaku import (
    diff_against_reference_ass,
    sync_ass_parts,
    sync_srt_parts,
)

logger = logging.getLogger(__name__)


@dataclass
class EpisodeInputs:
    b_ep: int
    a_eps: List[int]
    title: str
    a_jp_audio: List[str]
    a_tw_audio: List[str]
    b_jp_audio: str
    a_tw_ocr_ass: List[str] = field(default_factory=list)
    a_tw_srt: List[str] = field(default_factory=list)
    a_jp_danmaku: List[str] = field(default_factory=list)
    a_tw_danmaku: List[str] = field(default_factory=list)
    b_ref_ass: Optional[str] = None


def _load_wav_mono_f32(wav_path: str) -> Tuple[np.ndarray, int]:
    with wave.open(wav_path, "rb") as wf:
        sr = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0, sr


def _coarse_envelope(sig: np.ndarray, sr: int) -> Tuple[np.ndarray, float]:
    """25 Hz log-spectral flux + energy envelope for ultra-fast whole-episode matching."""
    hop = sr // 25  # 40ms hop -> 25 Hz
    nperseg = 512
    _, _, Z = stft(sig, fs=sr, nperseg=nperseg, noverlap=nperseg - hop, boundary=None)
    log_mag = np.log1p(np.abs(Z) * 30.0)
    # Combine broad energy + spectral flux into 2 compact channels
    energy = np.mean(log_mag, axis=0)
    flux = np.mean(np.maximum(np.diff(log_mag, axis=1, prepend=log_mag[:, :1]), 0.0), axis=0)
    return np.stack([energy, flux], axis=0).astype(np.float32), float(sr) / float(hop)


def _locate_part_in_b(
    part_wav: str,
    b_env: np.ndarray,
    fps: float,
    dur_part: float,
    dur_b: float,
) -> float:
    """Find coarse B-side start time ``coarse_b_start`` where *part_wav* aligns in ``B日``.

    Uses 4 interior 35s probes (at 20%, 40%, 60%, 80% of the part — skipping
    redundant Bilibili OP/ED) correlated against the entire ``B日`` via FFT.
    """
    sig_p, sr_p = _load_wav_mono_f32(part_wav)
    p_env, _ = _coarse_envelope(sig_p, sr_p)

    n_b = b_env.shape[1]
    win_f = int(35.0 * fps)
    estimates: List[float] = []

    for frac in (0.22, 0.40, 0.58, 0.76):
        t_p = frac * dur_part
        s_f = int(t_p * fps)
        e_f = s_f + win_f
        if e_f >= p_env.shape[1]:
            continue
        acc = np.zeros(n_b, dtype=np.float64)
        for ch in range(p_env.shape[0]):
            pat = p_env[ch, s_f:e_f].astype(np.float64)
            ref = b_env[ch].astype(np.float64)
            sp, sr_ = np.std(pat), np.std(ref)
            if sp < 1e-4 or sr_ < 1e-4:
                continue
            pat = (pat - np.mean(pat)) / sp
            ref = (ref - np.mean(ref)) / sr_
            nfft = 1 << (len(ref) + len(pat) - 1).bit_length()
            cc = np.fft.irfft(np.fft.rfft(ref, n=nfft) * np.conj(np.fft.rfft(pat, n=nfft)), n=nfft)
            acc += cc[:n_b] / len(pat)
        best_f = int(np.argmax(acc))
        t_b_match = best_f / fps
        implied_start = t_b_match - t_p
        estimates.append(implied_start)

    if not estimates:
        return 0.0
    coarse = float(np.median(estimates))
    return max(-60.0, min(dur_b - 60.0, coarse))


def _independent_window_jp_align(
    src_wav: str,
    dst_wav: str,
    *,
    step_sec: float = 10.0,
    win_sec: float = 20.0,
    max_lag_sec: float = 65.0,
) -> Tuple[List[Tuple[float, float, float]], int, int]:
    """Non-sequential A日 -> B日 alignment fallback (rescues Sushi chaining divergence).

    Evaluates every ``step_sec`` window independently via coarse multiband FFT
    (±65s) + sample-exact 12kHz GCC-PHAT (±1s), eliminating Sushi's sequential
    window-chaining failure mode (e.g. EP0200).
    """
    sig_a, sr = _load_wav_mono_f32(src_wav)
    sig_b, _ = _load_wav_mono_f32(dst_wav)
    dur_a = len(sig_a) / float(sr)
    dur_b = len(sig_b) / float(sr)

    fa, fps = _extract_multiband_features(sig_a, sr)
    fb, _ = _extract_multiband_features(sig_b, sr)

    half_f = int((win_sec * 0.5) * fps)
    half_s = int((win_sec * 0.5) * sr)

    probes: List[Tuple[float, float]] = []  # (t_a, shift = t_b - t_a)
    total = 0
    t_cur = max(12.0, win_sec * 0.5)
    while t_cur <= dur_a - max(10.0, win_sec * 0.5):
        total += 1
        cf = int(t_cur * fps)
        lo_a = max(0, cf - half_f)
        hi_a = min(fa.shape[1], cf + half_f)
        pat_len = hi_a - lo_a
        # Search wide B slice [lo_a - max_lag, hi_a + max_lag] via FFT!
        lo_b_env = max(0, lo_a - int(max_lag_sec * fps))
        hi_b_env = min(fb.shape[1], hi_a + int(max_lag_sec * fps))
        ref_len = hi_b_env - lo_b_env
        if pat_len >= int(8.0 * fps) and ref_len > pat_len:
            n_valid = ref_len - pat_len + 1
            nfft = 1 << (ref_len + pat_len - 1).bit_length()
            acc = np.zeros(n_valid, dtype=np.float64)
            active = 0
            for ch in range(fa.shape[0]):
                pat = fa[ch, lo_a:hi_a].astype(np.float64)
                ref = fb[ch, lo_b_env:hi_b_env].astype(np.float64)
                sp, sr_ = float(np.std(pat)), float(np.std(ref))
                if sp < 1e-4 or sr_ < 1e-4:
                    continue
                pat = (pat - np.mean(pat)) / sp
                ref = (ref - np.mean(ref)) / sr_
                cc = np.fft.irfft(np.fft.rfft(ref, n=nfft) * np.conj(np.fft.rfft(pat, n=nfft)), n=nfft)
                acc += cc[:n_valid] / pat_len
                active += 1
            if active > 0:
                best_k = int(np.argmax(acc))
                matched_b_lo = lo_b_env + best_k
                coarse_shift = (matched_b_lo - lo_a) / fps

                # Fine GCC-PHAT refinement around coarse_shift (±1.2s)
                sa0 = max(0, int((t_cur - win_sec * 0.5) * sr))
                sa1 = min(len(sig_a), sa0 + 2 * half_s)
                sb0 = int(round((t_cur + coarse_shift - win_sec * 0.5) * sr))
                sb1 = sb0 + (sa1 - sa0)
                if 0 <= sb0 and sb1 <= len(sig_b) and (sa1 - sa0) >= sr * 4:
                    fine_lag, pk_g, z_g = _gcc_phat_lag(
                        sig_a[sa0:sa1], sig_b[sb0:sb1], sr, max_lag_sec=1.2
                    )
                    if z_g >= 10.0 and pk_g >= 0.015:
                        probes.append((t_cur, coarse_shift + fine_lag))
        t_cur += step_sec

    if not probes:
        return [], 0, total

    # Cluster consecutive probes within 0.08s into clean Sushi-format segments
    clusters: List[List[Tuple[float, float]]] = [[probes[0]]]
    for pt in probes[1:]:
        cur_med = float(np.median([x[1] for x in clusters[-1]]))
        if abs(pt[1] - cur_med) <= 0.08:
            clusters[-1].append(pt)
        else:
            clusters.append([pt])

    # Drop isolated 1-point noise clusters unless it's the only cluster
    if len(clusters) > 1:
        clusters = [c for c in clusters if len(c) >= 2] or clusters

    segs: List[Tuple[float, float, float]] = []
    for idx, cl in enumerate(clusters):
        s_start = 0.0 if idx == 0 else cl[0][0]
        s_end = dur_a if idx == len(clusters) - 1 else clusters[idx + 1][0][0] - 0.5
        s_shift = round(float(np.median([x[1] for x in cl])), 3)
        segs.append((round(s_start, 3), round(max(s_start + 0.5, s_end), 3), s_shift))

    return segs, len(probes), total


def _calculate_split_shifts(
    a_jp_audio: Sequence[str],
    b_jp_audio: str,
    ep_work: str,
    ep_tag: str,
    *,
    probe_interval: float,
    window: int,
    max_window: int,
    timeout: int,
) -> Tuple[List[Tuple[float, float, float]], float, float, int, int]:
    """Per-part coarse-to-fine Sushi alignment for split-episode specials.

    Returns ``(global_segments, src_total_dur, dst_dur, valid_count, total_count)``.
    """
    transcoder = Transcoder(
        cache_dir=os.path.join(ep_work, "wav_cache"),
        sample_rate=12000,
        channels=1,
    )
    b_res = transcoder.transcode(b_jp_audio)
    dur_b = b_res.duration
    sig_b, sr_b = _load_wav_mono_f32(b_res.wav_path)
    b_env, fps = _coarse_envelope(sig_b, sr_b)

    global_segments: List[Tuple[float, float, float]] = []
    part_offset = 0.0
    total_valid = 0
    total_probes = 0

    for k, a_path in enumerate(a_jp_audio):
        a_res = transcoder.transcode(a_path)
        dur_a_k = a_res.duration

        coarse_b_start = _locate_part_in_b(a_res.wav_path, b_env, fps, dur_a_k, dur_b)
        # Slice B日 so part k aligns near local_shift ≈ +10s (comfortably inside window=30!)
        b_slice_start = max(0.0, coarse_b_start - 10.0) if k > 0 else 0.0
        b_slice_end = min(dur_b, max(coarse_b_start, 0.0) + dur_a_k + 90.0)

        logger.info(
            "[%s] Split part %d/%d: dur=%.1fs, coarse_b_start=%.1fs -> B_slice=[%.1f, %.1f]",
            ep_tag, k + 1, len(a_jp_audio), dur_a_k, coarse_b_start, b_slice_start, b_slice_end,
        )

        b_slice_wav = os.path.join(ep_work, f"b_slice_part{k}.wav")
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-ss", f"{b_slice_start:.6f}",
                "-i", b_res.wav_path,
                "-af", f"atrim=duration={max(10.0, b_slice_end - b_slice_start):.6f},asetpts=PTS-STARTPTS",
                "-ac", "1", "-ar", "12000", "-c:a", "pcm_s16le",
                b_slice_wav,
            ],
            check=True,
            capture_output=True,
        )

        calc = ShiftCalculator(
            config=SushiConfig(
                probe_interval=probe_interval,
                window=window,
                max_window=max_window,
                max_valid_shift=max(75.0, float(max_window) + 15.0),
                cover_from_zero=(k == 0),  # Do NOT cover redundant Part 2+ OP from 0.0!
                timeout=timeout,
            )
        )
        part_res = calc.calculate(
            src_wav=a_res.wav_path,
            dst_wav=b_slice_wav,
            work_dir=os.path.join(ep_work, f"sushi_part{k}"),
            src_duration=dur_a_k,
            dst_duration=probe_duration(b_slice_wav),
            episode=f"{ep_tag}_p{k+1}",
        )
        total_valid += part_res.valid_count
        total_probes += part_res.total_count

        # Convert local (a_k -> b_slice) segments into global (A_concat -> B_full) frame
        for ls, le, lsh in part_res.segments:
            g_start = part_offset + ls
            g_end = part_offset + le
            g_shift = (b_slice_start + lsh) - part_offset
            global_segments.append((g_start, g_end, g_shift))

        part_offset += dur_a_k

    # Ensure segments are sorted by global source start
    global_segments.sort(key=lambda s: s[0])
    return global_segments, part_offset, dur_b, total_valid, total_probes


def run_episode_pipeline(
    inputs: EpisodeInputs,
    output_root: str,
    *,
    work_dir: Optional[str] = None,
    probe_interval: float = 0.5,
    window: int = 30,
    max_window: int = 60,
    timeout: int = 900,
    audio_bitrate: str = "192k",
    reuse_existing_shift: bool = False,
) -> EpisodeQAResult:
    """Execute full deterministic alignment + QA for a single B-side episode."""
    ep_tag = f"EP{inputs.b_ep:04d}"
    shifts_dir = os.path.join(output_root, "shifts")
    audio_dir = os.path.join(output_root, "audio")
    subs_dir = os.path.join(output_root, "subtitles")
    dm_dir = os.path.join(output_root, "danmaku")
    plots_dir = os.path.join(output_root, "reports", "plots")
    for d in (shifts_dir, audio_dir, subs_dir, dm_dir, plots_dir):
        os.makedirs(d, exist_ok=True)

    shift_path = os.path.join(shifts_dir, f"{ep_tag}_shift.txt")
    audio_out = os.path.join(audio_dir, f"{ep_tag}_tw.m4a")
    sub_ass_out = os.path.join(subs_dir, f"{ep_tag}_tw.ass")
    sub_srt_out = os.path.join(subs_dir, f"{ep_tag}_tw.srt")
    dm_jp_out = os.path.join(dm_dir, f"{ep_tag}_danmaku_jp.ass")
    dm_tw_out = os.path.join(dm_dir, f"{ep_tag}_danmaku_tw.ass")
    plot_out = os.path.join(plots_dir, f"{ep_tag}_sync_qa.png")

    dur_b = probe_duration(inputs.b_jp_audio)
    a_jp_part_durs = [probe_duration(p) for p in inputs.a_jp_audio]
    a_tw_part_durs = [probe_duration(p) for p in inputs.a_tw_audio]

    # Guard: detect truncated/corrupted source audio (header duration vs decoded WAV duration)
    header_dur_b = dur_b
    ep_work_pre = work_dir or tempfile.mkdtemp(prefix=f"conan_{ep_tag}_")
    os.makedirs(ep_work_pre, exist_ok=True)
    tc_check = Transcoder(
        cache_dir=os.path.join(ep_work_pre, "wav_cache"),
        sample_rate=12000,
        channels=1,
    )
    b_wav_check = tc_check.transcode(inputs.b_jp_audio)
    decoded_dur_b = probe_duration(b_wav_check.wav_path)
    if header_dur_b > 60.0 and decoded_dur_b < header_dur_b * 0.85:
        err_msg = (
            f"Corrupted/truncated B日 audio: decoded {decoded_dur_b:.1f}s vs header {header_dur_b:.1f}s "
            f"({os.path.basename(inputs.b_jp_audio)}) — needs re-extraction from Netflix MKV"
        )
        logger.error("[%s] %s", ep_tag, err_msg)
        return EpisodeQAResult(
            b_ep=inputs.b_ep,
            a_eps=list(inputs.a_eps),
            title=inputs.title,
            tier="C",
            reasons=[err_msg],
            dur_a=round(sum(a_jp_part_durs), 3),
            dur_b=round(header_dur_b, 3),
            dur_out=0.0,
            dur_err=round(header_dur_b, 3),
            dur_ab_diff=round(abs(sum(a_jp_part_durs) - header_dur_b), 3),
            dur_a_tw=round(sum(a_tw_part_durs), 3),
            error_reason=err_msg,
        )

    # 1. Sushi A日 -> B日 (12000 Hz mono PCM WAV)
    valid_count = 0
    total_count = 0
    if reuse_existing_shift and os.path.exists(shift_path):
        logger.info("[%s] Reusing existing shift file: %s", ep_tag, shift_path)
    else:
        tmp_ctx = tempfile.TemporaryDirectory(prefix=f"conan_{ep_tag}_") if work_dir is None else None
        ep_work = work_dir or tmp_ctx.name
        os.makedirs(ep_work, exist_ok=True)
        try:
            if len(inputs.a_jp_audio) > 1:
                seg_tuples, src_dur, dst_dur, valid_count, total_count = _calculate_split_shifts(
                    inputs.a_jp_audio,
                    inputs.b_jp_audio,
                    ep_work,
                    ep_tag,
                    probe_interval=probe_interval,
                    window=window,
                    max_window=max_window,
                    timeout=timeout,
                )
            else:
                transcoder = Transcoder(
                    cache_dir=os.path.join(ep_work, "wav_cache"),
                    sample_rate=12000,
                    channels=1,
                )
                a_res, b_res = transcoder.transcode_pair(
                    inputs.a_jp_audio, inputs.b_jp_audio, work_dir=ep_work
                )
                calc = ShiftCalculator(
                    config=SushiConfig(
                        probe_interval=probe_interval,
                        window=window,
                        max_window=max_window,
                        max_valid_shift=max(65.0, float(max_window) + 5.0),
                        timeout=timeout,
                    )
                )
                s_res = calc.calculate(
                    src_wav=a_res.wav_path,
                    dst_wav=b_res.wav_path,
                    work_dir=os.path.join(ep_work, "sushi_work"),
                    src_duration=a_res.duration,
                    dst_duration=b_res.duration,
                    episode=ep_tag,
                )
                valid_count = s_res.valid_count
                total_count = s_res.total_count
                src_dur = s_res.source_duration
                dst_dur = s_res.dest_duration
                seg_tuples = [(s[0], s[1], s[2]) for s in s_res.segments]

                # Rescue fallback: if Sushi sequential chaining diverged (<20% valid),
                # run independent-window coarse-to-fine GCC-PHAT alignment (~3s).
                v_rate = (valid_count / total_count) if total_count > 0 else 0.0
                if v_rate < 0.20 or not seg_tuples:
                    logger.warning(
                        "[%s] Sushi valid_rate=%.1f%% too low (chaining divergence?) — running independent-window GCC-PHAT rescue!",
                        ep_tag, v_rate * 100.0,
                    )
                    r_segs, r_valid, r_total = _independent_window_jp_align(
                        a_res.wav_path, b_res.wav_path
                    )
                    if r_segs and r_total > 0 and (r_valid / r_total) > v_rate:
                        logger.info(
                            "[%s] Rescue succeeded: %d/%d (%.1f%%), %d segments!",
                            ep_tag, r_valid, r_total, 100.0 * r_valid / r_total, len(r_segs),
                        )
                        seg_tuples = r_segs
                        valid_count = r_valid
                        total_count = r_total

            content = format_shift_file(
                segments=seg_tuples,
                episode=f"{inputs.b_ep:04d}",
                src_duration=src_dur,
                dst_duration=dst_dur,
                valid_count=valid_count,
                total_count=total_count,
            )
            with open(shift_path, "w", encoding="utf-8") as fh:
                fh.write(content)
        finally:
            if tmp_ctx is not None:
                tmp_ctx.cleanup()

    # 2. Apply shift to A台 audio -> B台 .m4a (exact B日 duration calibration)
    audio_input = inputs.a_tw_audio if len(inputs.a_tw_audio) > 1 else inputs.a_tw_audio[0]
    audio_res = apply_shift(
        input_path=audio_input,
        shift_file=shift_path,
        output_path=audio_out,
        target_duration=dur_b,
        audio_bitrate=audio_bitrate,
    )
    if not audio_res.success:
        raise RuntimeError(f"[{ep_tag}] Audio shift failed: {audio_res.error}")

    # 3. Sync Taiwanese subtitles (prefer local OCR ASS, fall back to cloud SRT)
    sub_stats_dict = None
    actual_sub_ass = None
    actual_sub_srt = None
    if inputs.a_tw_ocr_ass and len(inputs.a_tw_ocr_ass) == len(inputs.a_eps):
        st = sync_ass_parts(
            inputs.a_tw_ocr_ass,
            shift_path,
            sub_ass_out,
            part_durations=a_tw_part_durs,
            src_duration=sum(a_tw_part_durs),
            target_duration=dur_b,
            output_srt_path=sub_srt_out,
            scale_to_1080p=True,
            dedupe_ocr=True,
            is_danmaku=False,
        )
        actual_sub_ass = sub_ass_out
        actual_sub_srt = sub_srt_out
        if inputs.b_ref_ass and os.path.exists(inputs.b_ref_ass):
            st.ref_diff = diff_against_reference_ass(sub_ass_out, inputs.b_ref_ass)
        sub_stats_dict = {
            "source": "ocr_ass",
            "total_in": st.total_input_events,
            "kept": st.kept_events,
            "dropped_negative": st.dropped_negative,
            "dropped_cut_zone": st.dropped_cut_zone,
            "dropped_over_tail": st.dropped_over_tail,
            "ref_diff": st.ref_diff,
        }
    elif inputs.a_tw_srt and len(inputs.a_tw_srt) == len(inputs.a_eps):
        st = sync_srt_parts(
            inputs.a_tw_srt,
            shift_path,
            sub_srt_out,
            part_durations=a_tw_part_durs,
            src_duration=sum(a_tw_part_durs),
            target_duration=dur_b,
            output_ass_path=sub_ass_out,
        )
        actual_sub_ass = sub_ass_out
        actual_sub_srt = sub_srt_out
        if inputs.b_ref_ass and os.path.exists(inputs.b_ref_ass):
            st.ref_diff = diff_against_reference_ass(sub_ass_out, inputs.b_ref_ass)
        sub_stats_dict = {
            "source": "cloud_srt",
            "total_in": st.total_input_events,
            "kept": st.kept_events,
            "dropped_negative": st.dropped_negative,
            "dropped_cut_zone": st.dropped_cut_zone,
            "dropped_over_tail": st.dropped_over_tail,
            "ref_diff": st.ref_diff,
        }

    # 4. Sync Bilibili danmaku (explicitly separated TW vs JP filenames)
    dm_stats_dict = {}
    actual_dm_jp = None
    actual_dm_tw = None
    if inputs.a_jp_danmaku and len(inputs.a_jp_danmaku) == len(inputs.a_eps):
        st_jp = sync_ass_parts(
            inputs.a_jp_danmaku,
            shift_path,
            dm_jp_out,
            part_durations=a_jp_part_durs,
            src_duration=sum(a_jp_part_durs),
            target_duration=dur_b,
            scale_to_1080p=True,
            is_danmaku=True,
        )
        actual_dm_jp = dm_jp_out
        dm_stats_dict["jp"] = {
            "total_in": st_jp.total_input_events,
            "kept": st_jp.kept_events,
            "dropped_cut_zone": st_jp.dropped_cut_zone,
            "dropped_negative": st_jp.dropped_negative,
            "zero_sec_cluster": st_jp.zero_sec_cluster_count,
        }
    if inputs.a_tw_danmaku and len(inputs.a_tw_danmaku) == len(inputs.a_eps):
        st_tw = sync_ass_parts(
            inputs.a_tw_danmaku,
            shift_path,
            dm_tw_out,
            part_durations=a_tw_part_durs,
            src_duration=sum(a_tw_part_durs),
            target_duration=dur_b,
            scale_to_1080p=True,
            is_danmaku=True,
        )
        actual_dm_tw = dm_tw_out
        dm_stats_dict["tw"] = {
            "total_in": st_tw.total_input_events,
            "kept": st_tw.kept_events,
            "dropped_cut_zone": st_tw.dropped_cut_zone,
            "dropped_negative": st_tw.dropped_negative,
            "zero_sec_cluster": st_tw.zero_sec_cluster_count,
        }

    # 5. Layer 1 Signal-Level QA Verification + Diagnostic PNG
    qa_res = verify_episode(
        b_ep=inputs.b_ep,
        a_eps=inputs.a_eps,
        title=inputs.title,
        a_jp_paths=inputs.a_jp_audio,
        a_tw_paths=inputs.a_tw_audio,
        b_jp_path=inputs.b_jp_audio,
        b_tw_out_path=audio_out,
        shift_file=shift_path,
        valid_count=valid_count,
        total_count=total_count,
        plot_output_path=plot_out,
        subtitle_stats=sub_stats_dict,
        danmaku_stats=dm_stats_dict or None,
        subtitle_ass=actual_sub_ass,
        subtitle_srt=actual_sub_srt,
        danmaku_tw=actual_dm_tw,
        danmaku_jp=actual_dm_jp,
    )
    return qa_res
