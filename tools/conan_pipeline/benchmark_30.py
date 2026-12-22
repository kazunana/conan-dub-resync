"""30-Episode Multi-Algorithm Benchmark & L1->L2->L3 Cascade Runner.

Compares all 4 alignment methods side-by-side on up to 30 stratified episodes:
  - L1 Baseline: Sushi A日 -> B日 indirect alignment (zero-ML)
  - Alg 2 (L2-fast): Zero-ML Multi-Band DSP + Exact Physical NTSC/Piecewise DP (~3s/ep)
  - Alg 1 (L2-pro):  Batched Demucs htdemucs Vocal-Separation M&E GCC-PHAT + DP (~35s/ep on MPS)
  - Alg 3 (L3-vis):  16x9 Cropped Luma Fingerprint + Shot-Boundary Visual Alignment (ground truth)

Every stage is 100% resumable (persists incrementally to
``output/reports/benchmark_30_comparison.json``) and enforces a strict
zero-regression safety gate before promoting any refinement to ``output/``.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

sys.path.insert(0, "/Users/dingyi/柯南/tools")

from sushibee.models.config import parse_shift_file
from sushibee.utils.ffmpeg import probe_duration

from conan_pipeline.phase1_batch import PCS_BIN, pcs_download
from conan_pipeline.qa_verifier import (
    EpisodeQAResult,
    save_qa_reports,
    verify_episode,
)
from conan_pipeline.refiners import (
    RefinedPlan,
    apply_refined_audio,
    refine_alg1_demucs_me,
    refine_alg2_dsp_dp,
    refine_alg3_visual_shot,
    write_refined_shift_file,
)
from conan_pipeline.run_episode import EpisodeInputs, run_episode_pipeline
from conan_pipeline.subtitle_danmaku import (
    diff_against_reference_ass,
    sync_ass_parts,
    sync_srt_parts,
)

REPO_ROOT = "/Users/dingyi/柯南"
OUTPUT_ROOT = os.path.join(REPO_ROOT, "output")
REPORTS_DIR = os.path.join(OUTPUT_ROOT, "reports")
WORK_ROOT = os.path.join(REPO_ROOT, "work", "phase1_sample")
L1_BACKUP_DIR = os.path.join(WORK_ROOT, "l1_audio")
VIS_CACHE_DIR = os.path.join(WORK_ROOT, "vis_cache")
BENCH_JSON = os.path.join(REPORTS_DIR, "benchmark_30_comparison.json")
BENCH_MD = os.path.join(REPORTS_DIR, "benchmark_30_report.md")

BENCHMARK_30_EPS = [
    1, 2, 7, 11, 34, 48, 52, 76, 100,
    124, 128, 174, 175, 188, 200, 218,
    286, 304, 356, 400, 460, 500,
    521, 560, 616, 651, 704, 783, 850, 927,
]

DEFAULT_ALG3_EPS = [1, 2, 34, 124, 500]

logger = logging.getLogger("benchmark_30")


def _load_json(path: str, default: Any) -> Any:
    if not os.path.exists(path):
        return default
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return default


def _save_json(path: str, obj: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def _sync_score(qa_dict: Dict[str, Any]) -> float:
    """Lower is better (ms): combines median |lag|, p90 |lag|, and drift."""
    med = qa_dict.get("tw_median_abs_lag_ms")
    p90 = qa_dict.get("tw_p90_abs_lag_ms")
    drift = qa_dict.get("tw_drift_ms")
    if med is None:
        return 9999.0
    s = float(med)
    if p90 is not None:
        s += 0.30 * float(p90)
    if drift is not None:
        s += 0.25 * abs(float(drift))
    return round(s, 2)


def _qa_compact(qa: EpisodeQAResult) -> Dict[str, Any]:
    return {
        "tier": qa.tier,
        "valid_rate": qa.valid_rate,
        "segments": len(qa.segments),
        "dur_err": qa.dur_err,
        "rt_median_abs_lag_ms": qa.rt_median_abs_lag_ms,
        "tw_median_lag_ms": qa.tw_median_lag_ms,
        "tw_median_abs_lag_ms": qa.tw_median_abs_lag_ms,
        "tw_p90_abs_lag_ms": qa.tw_p90_abs_lag_ms,
        "tw_drift_ms": qa.tw_drift_ms,
        "tw_confident_count": qa.tw_confident_count,
        "reasons": qa.reasons,
        "error_reason": qa.error_reason,
    }


def _run_l1_worker(b_ep: int, rec: Dict[str, Any], reuse_shift: bool = True) -> Tuple[int, Dict[str, Any], Dict[str, Any]]:
    """Worker function for parallel L1 baseline execution."""
    t0 = time.time()
    ep_inputs = EpisodeInputs(
        b_ep=b_ep,
        a_eps=rec["a_eps"],
        title=rec["title"],
        a_jp_audio=rec["a_jp_audio"],
        a_tw_audio=rec["a_tw_audio"],
        b_jp_audio=rec["b_jp_audio"],
        a_tw_ocr_ass=rec.get("a_tw_ocr_ass", []),
        a_tw_srt=rec.get("a_tw_srt", []),
        a_jp_danmaku=rec.get("a_jp_danmaku", []),
        a_tw_danmaku=rec.get("a_tw_danmaku", []),
        b_ref_ass=rec.get("b_ref_ass"),
    )
    qa = run_episode_pipeline(
        ep_inputs,
        output_root=OUTPUT_ROOT,
        work_dir=os.path.join(WORK_ROOT, "tmp", f"EP{b_ep:04d}"),
        reuse_existing_shift=reuse_shift,
    )
    elapsed = round(time.time() - t0, 1)

    # Back up L1 baseline audio so L2/L3 tests always start from pristine L1
    os.makedirs(L1_BACKUP_DIR, exist_ok=True)
    l1_audio_dst = os.path.join(L1_BACKUP_DIR, f"EP{b_ep:04d}_tw_l1.m4a")
    if qa.audio_path and os.path.exists(qa.audio_path):
        shutil.copy2(qa.audio_path, l1_audio_dst)

    l1_info = _qa_compact(qa)
    l1_info["elapsed_sec"] = elapsed
    l1_info["score_ms"] = _sync_score(l1_info)
    return b_ep, l1_info, asdict(qa)


def _evaluate_plan(
    b_ep: int,
    rec: Dict[str, Any],
    plan: RefinedPlan,
    base_shift: str,
    save_shift_dir: str,
) -> Dict[str, Any]:
    """Apply *plan* to a temp M4A, verify against B日, and return compact metrics."""
    info = plan.to_dict()
    info["segments_data"] = [list(s) for s in plan.segments]

    if not plan.applied or not plan.segments:
        info["eval"] = None
        return info

    dur_b = probe_duration(rec["b_jp_audio"])
    dur_a_tw = sum(probe_duration(p) for p in rec["a_tw_audio"])

    os.makedirs(save_shift_dir, exist_ok=True)
    sh_path = os.path.join(save_shift_dir, f"EP{b_ep:04d}_{plan.method}_shift.txt")
    write_refined_shift_file(
        sh_path,
        plan.segments,
        episode=f"{b_ep:04d}",
        src_duration=dur_a_tw,
        dst_duration=dur_b,
        speed_ratio=plan.speed_ratio,
        method=plan.method,
        valid_count=plan.confident_count,
        total_count=len(plan.samples),
    )
    info["shift_file"] = sh_path

    with tempfile.TemporaryDirectory(prefix=f"eval_{plan.method}_") as td:
        aud_p = os.path.join(td, f"EP{b_ep:04d}_{plan.method}.m4a")
        apply_refined_audio(
            rec["a_tw_audio"],
            sh_path,
            aud_p,
            target_duration=dur_b,
            speed_ratio=plan.speed_ratio,
        )
        qa = verify_episode(
            b_ep=b_ep,
            a_eps=rec["a_eps"],
            title=rec["title"],
            a_jp_paths=rec["a_jp_audio"],
            a_tw_paths=rec["a_tw_audio"],
            b_jp_path=rec["b_jp_audio"],
            b_tw_out_path=aud_p,
            shift_file=base_shift,
        )
        ev = _qa_compact(qa)
        ev["score_ms"] = _sync_score(ev)
        info["eval"] = ev
    return info


def _eval_plan_vs_visual_oracle(
    plan_segments: Sequence[Tuple[float, float, float]],
    plan_speed_ratio: float,
    base_shift_file: str,
    vis_samples: Sequence[Any],
) -> Optional[Dict[str, float]]:
    """Compute exact visual ground-truth error (ms) of an audio plan against
    Alg 3 visual frame-match samples!

    Each confident visual sample ``s`` tells us: at B time ``t_B_vis = s.time_sec``,
    L1's predicted B time was ``t_B_l1 = t_B_vis + s.lag_ms/1000``, so the true
    raw A timestamp matching ``t_B_vis`` is ``t_A = t_B_l1 - S_base(t_A)``.
    Then the audio plan places ``t_A`` at ``t_B_plan = (t_A / sr) + S_plan(t_A / sr)``,
    giving exact visual ground-truth error ``(t_B_plan - t_B_vis) * 1000 ms``!
    """
    base_sd = parse_shift_file(base_shift_file)
    from sushibee.models.config import ShiftData, ShiftSegment

    plan_sd = ShiftData(segments=[ShiftSegment(float(a), float(b), float(s)) for a, b, s in plan_segments])
    errs_ms: List[float] = []
    for s in vis_samples:
        if not s.confident:
            continue
        t_b_vis = float(s.time_sec)
        t_b_l1 = t_b_vis + float(s.lag_ms) / 1000.0
        # Invert t_b_l1 = t_a + base_sd.get_shift(t_a) with 2 fixed-point steps
        t_a = t_b_l1
        for _ in range(3):
            t_a = t_b_l1 - base_sd.get_shift(t_a)
        u = t_a / plan_speed_ratio
        t_b_plan = u + plan_sd.get_shift(u)
        errs_ms.append((t_b_plan - t_b_vis) * 1000.0)

    if not errs_ms:
        return None
    arr = np.asarray(errs_ms, dtype=np.float64)
    return {
        "n_vis_points": int(len(arr)),
        "vis_median_err_ms": round(float(np.median(arr)), 1),
        "vis_median_abs_err_ms": round(float(np.median(np.abs(arr))), 1),
        "vis_p90_abs_err_ms": round(float(np.percentile(np.abs(arr), 90)), 1),
    }


def stage_l1(eps: Sequence[int], workers: int, force: bool = False) -> None:
    local_assets = _load_json(os.path.join(REPORTS_DIR, "local_assets_index.json"), {})
    bench = _load_json(BENCH_JSON, {"updated_at": "", "episodes": {}})
    episodes_map = bench.setdefault("episodes", {})

    todo: List[int] = []
    for ep in eps:
        k = str(ep)
        if k not in local_assets:
            logger.warning("EP%04d missing in local_assets_index.json — skipping", ep)
            continue
        l1_bk = os.path.join(L1_BACKUP_DIR, f"EP{ep:04d}_tw_l1.m4a")
        existing = episodes_map.get(k, {}).get("l1")
        if existing and not force and (existing.get("tier") == "C" or os.path.exists(l1_bk)):
            continue
        todo.append(ep)

    print(f"\n=== [STAGE L1] Running parallel L1 baseline on {len(todo)}/{len(eps)} episodes (workers={workers}) ===", flush=True)
    if not todo:
        return

    with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(_run_l1_worker, ep, local_assets[str(ep)], True): ep for ep in todo}
        done_n = 0
        for fut in concurrent.futures.as_completed(futs):
            ep = futs[fut]
            done_n += 1
            try:
                b_ep, l1_info, qa_dict = fut.result()
                rec = local_assets[str(b_ep)]
                entry = episodes_map.setdefault(str(b_ep), {
                    "b_ep": b_ep,
                    "a_eps": rec["a_eps"],
                    "title": rec["title"],
                })
                entry["l1"] = l1_info
                bench["updated_at"] = datetime.now(timezone.utc).isoformat()
                _save_json(BENCH_JSON, bench)

                # Update live qa_summary.json cleanly
                qa_obj = EpisodeQAResult(**{f: qa_dict[f] for f in EpisodeQAResult.__dataclass_fields__ if f in qa_dict})
                save_qa_reports([qa_obj], REPORTS_DIR)

                print(
                    f"  [{done_n:2d}/{len(todo)}] EP{b_ep:04d} (A={rec['a_eps']}) -> TIER {l1_info['tier']} | "
                    f"valid={l1_info['valid_rate']*100:5.1f}% | RT={l1_info['rt_median_abs_lag_ms']}ms | "
                    f"Direct={l1_info['tw_median_lag_ms']}ms (drift={l1_info['tw_drift_ms']}) | "
                    f"{l1_info['elapsed_sec']}s",
                    flush=True,
                )
            except Exception as exc:
                logger.exception("L1 failed for EP%04d: %s", ep, exc)


def stage_alg2(eps: Sequence[int], force: bool = False) -> None:
    local_assets = _load_json(os.path.join(REPORTS_DIR, "local_assets_index.json"), {})
    bench = _load_json(BENCH_JSON, {"updated_at": "", "episodes": {}})
    episodes_map = bench.setdefault("episodes", {})
    shift_cache = os.path.join(WORK_ROOT, "refined_shifts")

    print(f"\n=== [STAGE ALG 2] Running Pure-DSP Physical DP across {len(eps)} episodes ===", flush=True)
    for idx, ep in enumerate(eps, start=1):
        k = str(ep)
        entry = episodes_map.get(k)
        if not entry or not entry.get("l1") or entry["l1"].get("tier") == "C":
            continue
        if entry.get("alg2") and not force:
            continue
        rec = local_assets[k]
        l1_aud = os.path.join(L1_BACKUP_DIR, f"EP{ep:04d}_tw_l1.m4a")
        if not os.path.exists(l1_aud):
            l1_aud = os.path.join(OUTPUT_ROOT, "audio", f"EP{ep:04d}_tw.m4a")
        base_shift = os.path.join(OUTPUT_ROOT, "shifts", f"EP{ep:04d}_shift.txt")
        if not os.path.exists(l1_aud) or not os.path.exists(base_shift):
            continue

        plan = refine_alg2_dsp_dp(rec["b_jp_audio"], l1_aud, base_shift, num_parts=len(rec["a_tw_audio"]))
        info = _evaluate_plan(ep, rec, plan, base_shift, shift_cache)
        entry["alg2"] = info
        bench["updated_at"] = datetime.now(timezone.utc).isoformat()
        _save_json(BENCH_JSON, bench)

        ev = info.get("eval")
        after_s = f"AFTER med={ev['tw_median_lag_ms']:+.0f}ms |med|={ev['tw_median_abs_lag_ms']:.0f}ms p90={ev['tw_p90_abs_lag_ms']:.0f}ms" if ev else "no-op"
        print(
            f"  [{idx:2d}/{len(eps)}] EP{ep:04d} ({plan.elapsed_sec:4.1f}s) | L1={entry['l1']['tw_median_lag_ms']}ms -> {after_s} | {plan.summary}",
            flush=True,
        )


def stage_alg1(eps: Sequence[int], force: bool = False) -> None:
    local_assets = _load_json(os.path.join(REPORTS_DIR, "local_assets_index.json"), {})
    bench = _load_json(BENCH_JSON, {"updated_at": "", "episodes": {}})
    episodes_map = bench.setdefault("episodes", {})
    shift_cache = os.path.join(WORK_ROOT, "refined_shifts")

    print(f"\n=== [STAGE ALG 1] Running Demucs M&E GCC-PHAT on MPS across {len(eps)} episodes ===", flush=True)
    for idx, ep in enumerate(eps, start=1):
        k = str(ep)
        entry = episodes_map.get(k)
        if not entry or not entry.get("l1") or entry["l1"].get("tier") == "C":
            continue
        if entry.get("alg1") and not force:
            continue
        rec = local_assets[k]
        l1_aud = os.path.join(L1_BACKUP_DIR, f"EP{ep:04d}_tw_l1.m4a")
        if not os.path.exists(l1_aud):
            l1_aud = os.path.join(OUTPUT_ROOT, "audio", f"EP{ep:04d}_tw.m4a")
        base_shift = os.path.join(OUTPUT_ROOT, "shifts", f"EP{ep:04d}_shift.txt")
        if not os.path.exists(l1_aud) or not os.path.exists(base_shift):
            continue

        plan = refine_alg1_demucs_me(rec["b_jp_audio"], l1_aud, base_shift, num_parts=len(rec["a_tw_audio"]))
        info = _evaluate_plan(ep, rec, plan, base_shift, shift_cache)
        entry["alg1"] = info
        bench["updated_at"] = datetime.now(timezone.utc).isoformat()
        _save_json(BENCH_JSON, bench)

        ev = info.get("eval")
        after_s = f"AFTER med={ev['tw_median_lag_ms']:+.0f}ms |med|={ev['tw_median_abs_lag_ms']:.0f}ms p90={ev['tw_p90_abs_lag_ms']:.0f}ms" if ev else "no-op"
        print(
            f"  [{idx:2d}/{len(eps)}] EP{ep:04d} ({plan.elapsed_sec:4.1f}s) | L1={entry['l1']['tw_median_lag_ms']}ms -> {after_s} | {plan.summary}",
            flush=True,
        )


def stage_alg3(alg3_eps: Sequence[int], force: bool = False) -> None:
    """Download 1 A台.mp4 + 1 B日.mkv at a time, cache tiny 1.5MB visual .npz,
    run Alg 3 Visual Shot-Boundary alignment + Visual Oracle scoring for L1/Alg2/Alg1,
    then IMMEDIATELY delete the large temporary video files!"""
    local_assets = _load_json(os.path.join(REPORTS_DIR, "local_assets_index.json"), {})
    vid_index = _load_json(os.path.join(REPORTS_DIR, "cloud_video_index.json"), {})
    bench = _load_json(BENCH_JSON, {"updated_at": "", "episodes": {}})
    episodes_map = bench.setdefault("episodes", {})
    shift_cache = os.path.join(WORK_ROOT, "refined_shifts")

    print(f"\n=== [STAGE ALG 3] Visual 16x9 Shot-Boundary Alignment + Oracle on {list(alg3_eps)} ===", flush=True)
    os.makedirs(VIS_CACHE_DIR, exist_ok=True)

    for idx, ep in enumerate(alg3_eps, start=1):
        k = str(ep)
        entry = episodes_map.get(k)
        v_rec = vid_index.get(k)
        rec = local_assets.get(k)
        if not entry or not v_rec or not rec or not v_rec.get("mkv") or not v_rec.get("a_tw_mp4"):
            print(f"  [{idx}/{len(alg3_eps)}] EP{ep:04d} skipped (missing MKV or A台 MP4)", flush=True)
            continue
        if entry.get("alg3") and not force:
            continue

        base_shift = os.path.join(OUTPUT_ROOT, "shifts", f"EP{ep:04d}_shift.txt")
        if not os.path.exists(base_shift):
            continue

        b_mkv_remote = v_rec["mkv"]
        a_mp4_remotes = v_rec["a_tw_mp4"]
        b_npz = os.path.join(VIS_CACHE_DIR, f"B_{os.path.basename(b_mkv_remote)}.npz")
        a_npzs = [os.path.join(VIS_CACHE_DIR, f"A_{os.path.basename(p)}.npz") for p in a_mp4_remotes]

        with tempfile.TemporaryDirectory(prefix=f"conan_vis_ep{ep:04d}_") as td:
            # Only download videos whose .npz cache doesn't already exist!
            if os.path.exists(b_npz):
                b_local = os.path.join(td, os.path.basename(b_mkv_remote))
            else:
                print(f"  [{idx}/{len(alg3_eps)}] EP{ep:04d} downloading B日 MKV for visual fingerprint (will delete immediately)...", flush=True)
                b_local = pcs_download(b_mkv_remote, os.path.join(td, "b_vid"))

            a_locals: List[str] = []
            for p_rem, npz_p in zip(a_mp4_remotes, a_npzs):
                if os.path.exists(npz_p):
                    a_locals.append(os.path.join(td, os.path.basename(p_rem)))
                else:
                    print(f"  [{idx}/{len(alg3_eps)}] EP{ep:04d} downloading A台 MP4 ({os.path.basename(p_rem)})...", flush=True)
                    a_locals.append(pcs_download(p_rem, os.path.join(td, "a_vid")))

            plan = refine_alg3_visual_shot(
                a_locals,
                b_local,
                base_shift_file=base_shift,
                vis_cache_dir=VIS_CACHE_DIR,
            )
            info = _evaluate_plan(ep, rec, plan, base_shift, shift_cache)

            # Visual Oracle Ground-Truth Comparison for L1, Alg2, Alg1, Alg3!
            oracle: Dict[str, Any] = {}
            base_sd = parse_shift_file(base_shift)
            base_segs_tuples = [(s.start, s.end, s.shift) for s in base_sd.segments]
            oracle["l1"] = _eval_plan_vs_visual_oracle(base_segs_tuples, 1.0, base_shift, plan.samples)
            for m_key in ("alg2", "alg1"):
                m_info = entry.get(m_key)
                if m_info and m_info.get("applied") and m_info.get("segments_data"):
                    oracle[m_key] = _eval_plan_vs_visual_oracle(
                        m_info["segments_data"],
                        float(m_info.get("speed_ratio", 1.0)),
                        base_shift,
                        plan.samples,
                    )
                else:
                    oracle[m_key] = oracle["l1"]
            if plan.segments:
                oracle["alg3"] = _eval_plan_vs_visual_oracle(
                    plan.segments, plan.speed_ratio, base_shift, plan.samples
                )
            info["visual_oracle_errors"] = oracle

            entry["alg3"] = info
            bench["updated_at"] = datetime.now(timezone.utc).isoformat()
            _save_json(BENCH_JSON, bench)

            ev = info.get("eval")
            after_s = f"AFTER med={ev['tw_median_lag_ms']:+.0f}ms |med|={ev['tw_median_abs_lag_ms']:.0f}ms" if ev else "no-op"
            print(f"  [{idx}/{len(alg3_eps)}] EP{ep:04d} ({plan.elapsed_sec:.1f}s) | {plan.summary} | {after_s}", flush=True)
            print(f"      Visual Oracle |err| (ms): L1={oracle.get('l1')} | Alg2={oracle.get('alg2')} | Alg1={oracle.get('alg1')} | Alg3={oracle.get('alg3')}", flush=True)
        # TemporaryDirectory automatically deletes the 1.5-3GB MKV + MP4 here!


def stage_apply_best(eps: Sequence[int]) -> None:
    """Apply zero-regression cascade across all episodes, export final winning
    audio + subtitles + danmaku, update qa_summary.json & needs_review.md, and
    render benchmark_30_report.md!"""
    local_assets = _load_json(os.path.join(REPORTS_DIR, "local_assets_index.json"), {})
    bench = _load_json(BENCH_JSON, {"updated_at": "", "episodes": {}})
    episodes_map = bench.get("episodes", {})

    print(f"\n=== [STAGE APPLY-BEST] Promoting winning refinements with zero-regression gate ===", flush=True)
    updated_qa_results: List[EpisodeQAResult] = []

    for ep in eps:
        k = str(ep)
        entry = episodes_map.get(k)
        rec = local_assets.get(k)
        if not entry or not rec or not entry.get("l1"):
            continue
        l1 = entry["l1"]
        if l1.get("tier") == "C":
            entry["winner"] = {"method": "l1_blocked_tier_c", "score_ms": 9999.0}
            continue

        l1_score = float(l1.get("score_ms", _sync_score(l1)))
        l1_med_abs = float(l1.get("tw_median_abs_lag_ms") or 0.0)
        l1_drift = abs(float(l1.get("tw_drift_ms") or 0.0))

        # Gather valid refinement candidates (prefer Alg1 Demucs M&E when tied with Alg2!)
        cands: List[Tuple[str, float, Dict[str, Any]]] = []
        for m_key in ("alg1", "alg2", "alg3"):
            m_info = entry.get(m_key)
            if not m_info or not m_info.get("applied") or not m_info.get("eval"):
                continue
            ev = m_info["eval"]
            if ev.get("dur_err", 9.0) > 0.5:
                continue
            sc = float(ev.get("score_ms", _sync_score(ev)))
            # Small tie-breaker preference for Alg1 (Demucs M&E) over Alg2 (multiband DSP)
            tie_adj = -5.0 if m_key == "alg1" else (0.0 if m_key == "alg2" else +5.0)
            cands.append((m_key, sc + tie_adj, m_info))

        winner_key = "l1_baseline"
        winner_info: Optional[Dict[str, Any]] = None
        winner_score = l1_score

        # Trigger refinement only if L1 isn't already super tight (|med|>55ms or |drift|>120ms or Tier B)
        # AND candidate beats L1 by at least 25ms (zero-regression guarantee!)
        needs_refine = (l1.get("tier") != "A") or (l1_med_abs > 55.0) or (l1_drift > 120.0)
        if needs_refine and cands:
            cands.sort(key=lambda x: x[1])
            best_key, _, best_info = cands[0]
            best_raw_score = float(best_info["eval"]["score_ms"])
            if best_raw_score < l1_score - 25.0:
                winner_key = best_key
                winner_info = best_info
                winner_score = best_raw_score

        entry["winner"] = {
            "method": winner_key,
            "l1_score_ms": l1_score,
            "final_score_ms": winner_score,
            "improvement_ms": round(l1_score - winner_score, 1),
        }

        if winner_info is not None:
            ep_tag = f"EP{ep:04d}"
            dur_b = probe_duration(rec["b_jp_audio"])
            dur_a_tw = sum(probe_duration(p) for p in rec["a_tw_audio"])
            a_tw_part_durs = [probe_duration(p) for p in rec["a_tw_audio"]]
            speed_ratio = float(winner_info.get("speed_ratio", 1.0))

            # 1. Save winning A台 shift table to output/shifts/EP{B}_shift_tw.txt
            tw_shift_path = os.path.join(OUTPUT_ROOT, "shifts", f"{ep_tag}_shift_tw.txt")
            write_refined_shift_file(
                tw_shift_path,
                winner_info["segments_data"],
                episode=f"{ep:04d}",
                src_duration=dur_a_tw,
                dst_duration=dur_b,
                speed_ratio=speed_ratio,
                method=winner_info["method"],
                valid_count=int(winner_info.get("confident_count", 0)),
                total_count=int(winner_info.get("confident_count", 0)),
            )

            # 2. Keep L1 backup in output/audio/EP{B}_tw_l1.m4a (for Studio A/B!) & export winning EP{B}_tw.m4a
            final_audio = os.path.join(OUTPUT_ROOT, "audio", f"{ep_tag}_tw.m4a")
            l1_bk_src = os.path.join(L1_BACKUP_DIR, f"{ep_tag}_tw_l1.m4a")
            l1_bk_pub = os.path.join(OUTPUT_ROOT, "audio", f"{ep_tag}_tw_l1.m4a")
            if os.path.exists(l1_bk_src):
                shutil.copy2(l1_bk_src, l1_bk_pub)
            apply_refined_audio(
                rec["a_tw_audio"],
                tw_shift_path,
                final_audio,
                target_duration=dur_b,
                speed_ratio=speed_ratio,
            )

            # 3. Re-sync Taiwanese subtitles & Taiwanese danmaku with exact same tw_shift_path + speed_ratio!
            sub_dir = os.path.join(OUTPUT_ROOT, "subtitles")
            dm_dir = os.path.join(OUTPUT_ROOT, "danmaku")
            out_sub_ass = os.path.join(sub_dir, f"{ep_tag}_tw.ass")
            out_sub_srt = os.path.join(sub_dir, f"{ep_tag}_tw.srt")
            sub_stats_dict = None
            if rec.get("a_tw_ocr_ass"):
                st = sync_ass_parts(
                    rec["a_tw_ocr_ass"],
                    tw_shift_path,
                    out_sub_ass,
                    part_durations=a_tw_part_durs,
                    src_duration=dur_a_tw,
                    target_duration=dur_b,
                    output_srt_path=out_sub_srt,
                    scale_to_1080p=True,
                    dedupe_ocr=True,
                    speed_ratio=speed_ratio,
                )
                sub_stats_dict = {
                    "source": "ocr_ass",
                    "total_in": st.total_input_events,
                    "kept": st.kept_events,
                    "dropped_negative": st.dropped_negative,
                    "dropped_cut_zone": st.dropped_cut_zone,
                    "dropped_over_tail": st.dropped_over_tail,
                }
            elif rec.get("a_tw_srt"):
                st = sync_srt_parts(
                    rec["a_tw_srt"],
                    tw_shift_path,
                    out_sub_srt,
                    part_durations=a_tw_part_durs,
                    src_duration=dur_a_tw,
                    target_duration=dur_b,
                    output_ass_path=out_sub_ass,
                    speed_ratio=speed_ratio,
                )
                sub_stats_dict = {
                    "source": "srt",
                    "total_in": st.total_input_events,
                    "kept": st.kept_events,
                    "dropped_negative": st.dropped_negative,
                    "dropped_cut_zone": st.dropped_cut_zone,
                    "dropped_over_tail": st.dropped_over_tail,
                }
            if sub_stats_dict and rec.get("b_ref_ass") and os.path.exists(rec["b_ref_ass"]):
                sub_stats_dict["ref_diff"] = diff_against_reference_ass(out_sub_ass, rec["b_ref_ass"])

            dm_stats_dict = {}
            out_dm_tw = os.path.join(dm_dir, f"{ep_tag}_danmaku_tw.ass")
            out_dm_jp = os.path.join(dm_dir, f"{ep_tag}_danmaku_jp.ass")
            if rec.get("a_tw_danmaku"):
                st_tw = sync_ass_parts(
                    rec["a_tw_danmaku"],
                    tw_shift_path,
                    out_dm_tw,
                    part_durations=a_tw_part_durs,
                    src_duration=dur_a_tw,
                    target_duration=dur_b,
                    scale_to_1080p=True,
                    is_danmaku=True,
                    speed_ratio=speed_ratio,
                )
                dm_stats_dict["tw"] = {
                    "total_in": st_tw.total_input_events,
                    "kept": st_tw.kept_events,
                    "dropped_cut_zone": st_tw.dropped_cut_zone,
                    "dropped_negative": st_tw.dropped_negative,
                    "zero_sec_cluster": st_tw.zero_sec_cluster_count,
                }

            # 4. Re-run Layer 1 QA verifier on final promoted output + re-render plot!
            base_shift = os.path.join(OUTPUT_ROOT, "shifts", f"{ep_tag}_shift.txt")
            plot_path = os.path.join(REPORTS_DIR, "plots", f"{ep_tag}_sync_qa.png")
            qa = verify_episode(
                b_ep=ep,
                a_eps=rec["a_eps"],
                title=rec["title"],
                a_jp_paths=rec["a_jp_audio"],
                a_tw_paths=rec["a_tw_audio"],
                b_jp_path=rec["b_jp_audio"],
                b_tw_out_path=final_audio,
                shift_file=base_shift,
                plot_output_path=plot_path,
                subtitle_stats=sub_stats_dict,
                danmaku_stats=dm_stats_dict or None,
                subtitle_ass=out_sub_ass if os.path.exists(out_sub_ass) else None,
                subtitle_srt=out_sub_srt if os.path.exists(out_sub_srt) else None,
                danmaku_tw=out_dm_tw if os.path.exists(out_dm_tw) else None,
                danmaku_jp=out_dm_jp if os.path.exists(out_dm_jp) else None,
            )
            qa.refinement_method = winner_info["method"]
            qa.refinement_speed_ratio = speed_ratio
            qa.refinement_summary = winner_info["summary"]
            qa.l1_tw_median_lag_ms = l1.get("tw_median_lag_ms")
            qa.l1_tw_drift_ms = l1.get("tw_drift_ms")
            updated_qa_results.append(qa)
            entry["final_tier"] = qa.tier
            print(
                f"  PROMOTED EP{ep:04d}: {winner_key} ({winner_info['method']}, atempo={speed_ratio:.6f}) | "
                f"L1={l1.get('tw_median_lag_ms')}ms (Tier {l1.get('tier')}) -> FINAL={qa.tw_median_lag_ms}ms (Tier {qa.tier})",
                flush=True,
            )
        else:
            entry["final_tier"] = l1.get("tier")

    if updated_qa_results:
        save_qa_reports(updated_qa_results, REPORTS_DIR)

    bench["updated_at"] = datetime.now(timezone.utc).isoformat()
    _save_json(BENCH_JSON, bench)
    _write_markdown_report(bench, eps)
    print(f"Saved 30-episode comparison report -> {BENCH_MD}", flush=True)


def _write_markdown_report(bench: Dict[str, Any], eps: Sequence[int]) -> None:
    episodes_map = bench.get("episodes", {})
    lines = [
        "# 柯南 30 集全时代多算法对轴综合评测报告（L1 vs 算法1 Demucs M&E vs 算法2 纯DSP-DP vs 算法3 画面指纹）",
        "",
        f"> 生成时间：`{bench.get('updated_at', '')}` | 评测样本：`{len(eps)}` 集（覆盖 `EP1–EP927`，含 7 部 1h 特辑 + 2 部 2h 四分集特辑）",
        "",
        "| B日集号 | A源集号 | 标题 | L1原版(等级 / 中位 / 漂移) | 算法2 DSP-DP (耗时 / 精修后) | 算法1 Demucs M&E (耗时 / 精修后) | 算法3 画面指纹 (视觉真值误差) | 最终胜出方案 & 等级 |",
        "| :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: |",
    ]

    l1_tiers = {"A": 0, "B": 0, "C": 0}
    final_tiers = {"A": 0, "B": 0, "C": 0}
    l1_abs_list: List[float] = []
    final_abs_list: List[float] = []

    for ep in eps:
        e = episodes_map.get(str(ep))
        if not e or not e.get("l1"):
            continue
        l1 = e["l1"]
        t_l1 = l1.get("tier", "?")
        if t_l1 in l1_tiers:
            l1_tiers[t_l1] += 1
        t_fin = e.get("final_tier", t_l1)
        if t_fin in final_tiers:
            final_tiers[t_fin] += 1

        if l1.get("tw_median_abs_lag_ms") is not None:
            l1_abs_list.append(float(l1["tw_median_abs_lag_ms"]))

        l1_str = (
            f"Tier {t_l1} / {l1['tw_median_lag_ms']:+.0f}ms / {l1['tw_drift_ms']:+.0f}ms"
            if l1.get("tw_median_lag_ms") is not None and l1.get("tw_drift_ms") is not None
            else f"Tier {t_l1} ({l1.get('error_reason') or 'N/A'})"
        )

        def _fmt_alg(key: str) -> str:
            a = e.get(key)
            if not a:
                return "—"
            dt = a.get("elapsed_sec", 0)
            ev = a.get("eval")
            if not ev:
                mad = a.get("fitted_mad_ms")
                return f"{dt:.1f}s / 无需改 (MAD {mad:.1f}ms)" if mad is not None else f"{dt:.1f}s / 跳过"
            sp = "24→23.976 " if abs(a.get("speed_ratio", 1.0) - 1.0) > 1e-5 else ""
            return f"{dt:.1f}s / {sp}`{ev['tw_median_lag_ms']:+.0f}ms` (`|m|={ev['tw_median_abs_lag_ms']:.0f}ms`)"

        a2_str = _fmt_alg("alg2")
        a1_str = _fmt_alg("alg1")

        a3 = e.get("alg3")
        if a3 and a3.get("visual_oracle_errors"):
            vo = a3["visual_oracle_errors"]
            v_l1 = (vo.get("l1") or {}).get("vis_median_abs_err_ms")
            v_a1 = (vo.get("alg1") or {}).get("vis_median_abs_err_ms")
            v_a3 = (vo.get("alg3") or {}).get("vis_median_abs_err_ms")
            a3_str = f"L1 `{v_l1}ms` → A1 `{v_a1}ms` / A3 `{v_a3}ms`"
        else:
            a3_str = "—"

        w = e.get("winner") or {}
        w_m = w.get("method", "l1_baseline")
        if w_m in ("alg1", "alg2", "alg3") and e.get(w_m, {}).get("eval"):
            fin_abs = float(e[w_m]["eval"]["tw_median_abs_lag_ms"])
            final_abs_list.append(fin_abs)
            win_str = f"**{w_m.upper()}** → **Tier {t_fin}** (`{e[w_m]['eval']['tw_median_lag_ms']:+.0f}ms`)"
        else:
            if l1.get("tw_median_abs_lag_ms") is not None:
                final_abs_list.append(float(l1["tw_median_abs_lag_ms"]))
            win_str = f"{w_m} → **Tier {t_fin}**"

        lines.append(
            f"| EP{ep:04d} | `{e['a_eps']}` | {e['title']} | {l1_str} | {a2_str} | {a1_str} | {a3_str} | {win_str} |"
        )

    lines.extend([
        "",
        "## 汇总统计",
        "",
        f"- **L1 原版分层**：Tier A `{l1_tiers['A']}` / Tier B `{l1_tiers['B']}` / Tier C `{l1_tiers['C']}`",
        f"- **L1+L2+L3 级联精修后**：Tier A **`{final_tiers['A']}`** / Tier B `{final_tiers['B']}` / Tier C `{final_tiers['C']}`",
    ])
    if l1_abs_list and final_abs_list:
        lines.append(
            f"- **全样本中位绝对误差 `|B台↔B日|`**：L1 原版 `{np.median(l1_abs_list):.1f} ms`（均值 `{np.mean(l1_abs_list):.1f} ms`）"
            f" → 精修后 **`{np.median(final_abs_list):.1f} ms`**（均值 **`{np.mean(final_abs_list):.1f} ms`**）"
        )

    with open(BENCH_MD, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    parser = argparse.ArgumentParser(description="30-episode multi-algorithm Conan alignment benchmark")
    parser.add_argument(
        "--stage",
        choices=["all", "l1", "alg2", "alg1", "alg3", "apply-best"],
        default="all",
    )
    parser.add_argument("--eps", nargs="+", type=int, default=BENCHMARK_30_EPS)
    parser.add_argument("--alg3-eps", nargs="+", type=int, default=DEFAULT_ALG3_EPS)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    if args.stage in ("all", "l1"):
        stage_l1(args.eps, workers=args.workers, force=args.force)
    if args.stage in ("all", "alg2"):
        stage_alg2(args.eps, force=args.force)
    if args.stage in ("all", "alg1"):
        stage_alg1(args.eps, force=args.force)
    if args.stage in ("all", "alg3"):
        stage_alg3(args.alg3_eps, force=args.force)
    if args.stage in ("all", "apply-best"):
        stage_apply_best(args.eps)


if __name__ == "__main__":
    main()
