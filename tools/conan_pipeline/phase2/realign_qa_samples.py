"""Fast re-alignment + zero-reencode 720p QA remux for the 15 sampled episodes.

Upgrades the 15 episodes in ``output/qa_samples_720p/`` with:
  1. Head/tail unconstrained GCC-PHAT edge alignment + backwards-jump sanitization
  2. Automatic ``B日`` Japanese original audio fallback fill for genuinely missing gaps
  3. L2 DSP-DP + tail ``A台 ↔ B日`` micro-alignment (zero-regression gated)
  4. Plan 1 deterministic subtitle calibration (utterance-burst lag removal,
     ASR dropout rescue, and ``REF .ass`` preview splicing inside ``B日`` fallback spans)
  5. Lossless ``-c:v copy`` remux into the existing 720p QA MP4s (~1s/ep!) +
     verified upload to Baidu Netdisk.
"""

from __future__ import annotations

import glob
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from sushibee.models.config import parse_shift_file
from sushibee.utils.ffmpeg import probe_duration
from sushibee.utils.file_naming import format_shift_file

from conan_pipeline.edge_aligner import refine_edges_a_jp_to_b_jp, refine_tail_tw_segments
from conan_pipeline.phase2.cloud_pcs import (
    OUT_DIR_AUDIO,
    OUT_DIR_DANMAKU,
    OUT_DIR_SHIFTS,
    OUT_DIR_SUBTITLES,
    BaiduPCSClient,
)
from conan_pipeline.phase2.engine import _find_local_ocr_ass, _is_audio_truncated, _sync_score_ms
from conan_pipeline.phase2.qa_sample_videos import OUT_DIR_QA_SAMPLES
from conan_pipeline.qa_verifier import (
    SAMPLE_RATE_QA,
    _decode_mono_f32,
    _extract_multiband_features,
    _multicue_envelope_lag,
    verify_episode,
)
from conan_pipeline.refiners import (
    apply_refined_audio,
    refine_alg2_dsp_dp,
    write_refined_shift_file,
)
from conan_pipeline.subtitle_danmaku import (
    calibrate_subtitles_deterministic,
    diff_against_reference_ass,
    sync_ass_parts,
    sync_srt_parts,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("realign_qa_samples")


def _remux_720p_mp4_inplace(
    existing_mp4: str,
    new_tw_audio: str,
    new_tw_srt: Optional[str],
) -> Dict[str, Any]:
    """Replace audio track 0 (TW dub) + soft SRT inside existing 720p MP4 with ``-c:v copy``."""
    dur_in = probe_duration(existing_mp4)
    tmp_mp4 = existing_mp4 + ".remux_tmp.mp4"
    has_srt = bool(new_tw_srt and os.path.exists(new_tw_srt) and os.path.getsize(new_tw_srt) > 0)

    cmd = [
        "ffmpeg", "-y", "-nostdin", "-v", "error",
        "-i", existing_mp4,
        "-i", new_tw_audio,
    ]
    if has_srt:
        assert new_tw_srt is not None
        cmd.extend(["-sub_charenc", "UTF-8", "-i", new_tw_srt])

    cmd.extend([
        "-map", "0:v:0",
        "-map", "1:a:0",
        "-map", "0:a:1",
    ])
    if has_srt:
        cmd.extend(["-map", "2:s:0"])

    cmd.extend([
        "-c:v", "copy",
        "-c:a:0", "aac", "-b:a:0", "128k", "-ac:a:0", "2",
        "-metadata:s:a:0", "language=chi",
        "-metadata:s:a:0", "title=台配国语(对齐+B日缺段补齐)",
        "-disposition:a:0", "default",
        "-c:a:1", "copy",
        "-metadata:s:a:1", "language=jpn",
        "-metadata:s:a:1", "title=网飞原版日语(基准)",
        "-disposition:a:1", "0",
    ])
    if has_srt:
        cmd.extend([
            "-c:s", "mov_text",
            "-metadata:s:s:0", "language=chi",
            "-metadata:s:s:0", "title=台版字幕(对齐校准)",
            "-disposition:s:0", "default",
        ])
    if dur_in > 0:
        cmd.extend(["-t", f"{dur_in:.3f}"])
    cmd.extend(["-movflags", "+faststart", tmp_mp4])

    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=300)
        dur_out = probe_duration(tmp_mp4)
        if dur_in > 30.0 and dur_out < dur_in * 0.95:
            raise RuntimeError(f"Remuxed duration {dur_out:.1f}s < source {dur_in:.1f}s")
        os.replace(tmp_mp4, existing_mp4)
        sz = os.path.getsize(existing_mp4)
        return {"size_mb": round(sz / (1024 * 1024), 2), "duration_sec": round(dur_out, 2)}
    finally:
        if os.path.exists(tmp_mp4):
            try:
                os.remove(tmp_mp4)
            except OSError:
                pass


def _measure_edge_audio(b_jp_path: str, out_audio_path: str, dur_b: float) -> Dict[str, Any]:
    sig_b = _decode_mono_f32(b_jp_path, SAMPLE_RATE_QA)
    sig_o = _decode_mono_f32(out_audio_path, SAMPLE_RATE_QA)
    fb, fps = _extract_multiband_features(sig_b, SAMPLE_RATE_QA)
    fo, _ = _extract_multiband_features(sig_o, SAMPLE_RATE_QA)

    probes = {}
    for label, tc in [("head8", 8.0), ("t_m30", dur_b - 30.0), ("t_m18", dur_b - 18.0), ("t_m10", dur_b - 10.0)]:
        lo_s = max(0, int((tc - 4.0) * SAMPLE_RATE_QA))
        hi_s = min(len(sig_b), len(sig_o), int((tc + 4.0) * SAMPLE_RATE_QA))
        rb = float(np.sqrt(np.mean(sig_b[lo_s:hi_s] ** 2))) if hi_s > lo_s else 0.0
        ro = float(np.sqrt(np.mean(sig_o[lo_s:hi_s] ** 2))) if hi_s > lo_s else 0.0
        cf = int(tc * fps)
        lo_f = max(0, cf - int(6.0 * fps))
        hi_f = min(fb.shape[1], fo.shape[1], cf + int(6.0 * fps))
        lag, pk, z = _multicue_envelope_lag(fb[:, lo_f:hi_f], fo[:, lo_f:hi_f], fps, max_lag_sec=4.0)
        probes[label] = {
            "lag_ms": round(lag * 1000.0, 1),
            "pk": round(pk, 3),
            "z": round(z, 1),
            "rms_b": round(rb, 3),
            "rms_out": round(ro, 3),
        }
    return probes


def main(repo_root: str, upload: bool = True, only_eps: Optional[List[int]] = None) -> None:
    qa_dir = os.path.join(repo_root, "output", "qa_samples_720p")
    sel_path = os.path.join(qa_dir, "selection.json")
    selected = json.load(open(sel_path, encoding="utf-8"))
    if only_eps:
        only_set = set(only_eps)
        selected = [it for it in selected if int(it["b_ep"]) in only_set]

    cloud = BaiduPCSClient(
        catalog_cache_path=os.path.join(repo_root, "work", "phase2", "remote_catalog_cache.json"),
    )
    cloud.load_or_refresh_catalog(force=False)

    work_root = os.path.join(repo_root, "work", "qa_realign_tmp")
    os.makedirs(work_root, exist_ok=True)
    shifts_dir = os.path.join(repo_root, "output", "shifts")
    out_audio_dir = os.path.join(repo_root, "output", "audio")
    out_sub_dir = os.path.join(repo_root, "output", "subtitles")
    out_dm_dir = os.path.join(repo_root, "output", "danmaku")
    for d in (shifts_dir, out_audio_dir, out_sub_dir, out_dm_dir):
        os.makedirs(d, exist_ok=True)

    summary_rows: List[Dict[str, Any]] = []
    upload_qa_files: List[str] = []
    upload_prod_plan: List[Tuple[str, str]] = []

    for item in selected:
        b_ep = int(item["b_ep"])
        a_eps = [int(x) for x in item["a_eps"]]
        title_cn = str(item.get("title_cn") or "")
        ep_tag = f"EP{b_ep:04d}"

        mp4_matches = sorted(glob.glob(os.path.join(qa_dir, f"*_{ep_tag}_*_720p.mp4")))
        if not mp4_matches:
            logger.error("[%s] Existing 720p MP4 not found in %s", ep_tag, qa_dir)
            continue
        mp4_path = mp4_matches[0]
        stem = mp4_path[:-4]
        sidecar_ass = stem + ".ass"
        sidecar_dm = stem + ".danmaku_tw.ass"

        ep_tmp = os.path.join(work_root, ep_tag)
        os.makedirs(ep_tmp, exist_ok=True)
        logger.info("=== [%s] A=%s (%s) ===", ep_tag, a_eps, title_cn)

        try:
            remote = cloud.resolve_episode_remote_assets(b_ep, a_eps)
            a_jp_local = [cloud.download(p, os.path.join(ep_tmp, "a_jp"), parallel=4) for p in remote.a_jp_mp3]
            a_tw_local = [cloud.download(p, os.path.join(ep_tmp, "a_tw"), parallel=4) for p in remote.a_tw_mp3]
            a_tw_srt_local = [cloud.download(p, os.path.join(ep_tmp, "a_tw"), parallel=4) for p in remote.a_tw_srt]
            a_tw_dm_local = [cloud.download(p, os.path.join(ep_tmp, "a_tw_dm"), parallel=4) for p in remote.a_tw_danmaku]
            b_ref_local = (
                cloud.download(remote.b_ref_ass, os.path.join(ep_tmp, "b_ref"), parallel=2)
                if remote.b_ref_ass else None
            )
            ocr_local = [
                p for a_ep in a_eps
                if (p := _find_local_ocr_ass(repo_root, a_ep)) is not None
            ]

            # Prefer pre-extracted B_jp m4a when clean & non-truncated; else extract track 1 from existing 720p MP4!
            b_jp_local: Optional[str] = None
            if remote.b_jp_m4a and not remote.b_jp_m4a_suspect_truncated:
                cand = cloud.download(remote.b_jp_m4a, os.path.join(ep_tmp, "b_jp"), parallel=4)
                trunc, dec_d, _ = _is_audio_truncated(cand, ep_tmp)
                if not trunc and dec_d > probe_duration(mp4_path) * 0.90:
                    b_jp_local = cand
            if not b_jp_local:
                b_jp_local = os.path.join(ep_tmp, f"{ep_tag}_b_jp.m4a")
                subprocess.run(
                    ["ffmpeg", "-y", "-v", "error", "-i", mp4_path, "-map", "0:a:1", "-c:a", "copy", b_jp_local],
                    check=True,
                )

            dur_b = probe_duration(b_jp_local)
            a_jp_durs = [probe_duration(p) for p in a_jp_local]
            a_tw_durs = [probe_duration(p) for p in a_tw_local]
            dur_a_jp = sum(a_jp_durs)
            dur_a_tw = sum(a_tw_durs)

            # 1. Start from existing Sushi base shift, run Stage 1.5 Edge Refine (A日 -> B日)
            base_shift_path = os.path.join(shifts_dir, f"{ep_tag}_shift.txt")
            orig_sd = parse_shift_file(base_shift_path)
            edge_res = refine_edges_a_jp_to_b_jp(a_jp_local, b_jp_local, base_shift_path)
            if (
                edge_res.head_modified
                or edge_res.tail_modified
                or edge_res.sanitized_dropped > 0
                or edge_res.fallback_ranges
            ):
                # Preserve valid_count/total_count metadata
                vc, tc = 0, 0
                if orig_sd.valid_ratio:
                    import re
                    m = re.search(r"(\d+)\s*/\s*(\d+)", orig_sd.valid_ratio)
                    if m:
                        vc, tc = int(m.group(1)), int(m.group(2))
                body_txt = format_shift_file(
                    segments=edge_res.segments,
                    episode=f"{b_ep:04d}",
                    src_duration=dur_a_jp,
                    dst_duration=dur_b,
                    valid_count=vc,
                    total_count=tc,
                )
                extra = f"# edge_refine: {edge_res.summary}\n"
                if edge_res.fallback_ranges:
                    fb_s = ", ".join(f"{s:.3f}-{e:.3f}" for s, e in edge_res.fallback_ranges if e > s)
                    if fb_s:
                        extra += f"# fallback_ranges: {fb_s}\n"
                with open(base_shift_path, "w", encoding="utf-8") as fh:
                    fh.write(extra + body_txt)
            logger.info("[%s] Edge refine: %s", ep_tag, edge_res.summary)

            # 2. Apply L1 + B日 fallback audio
            audio_out = os.path.join(out_audio_dir, f"{ep_tag}_tw.m4a")
            sub_ass_out = os.path.join(out_sub_dir, f"{ep_tag}_tw.ass")
            sub_srt_out = os.path.join(out_sub_dir, f"{ep_tag}_tw.srt")
            dm_tw_out = os.path.join(out_dm_dir, f"{ep_tag}_danmaku_tw.ass")

            apply_res = apply_refined_audio(
                a_tw_local,
                base_shift_path,
                audio_out,
                target_duration=dur_b,
                speed_ratio=1.0,
                bitrate="192k",
                fallback_audio_path=b_jp_local,
                fallback_min_gap_sec=1.5,
            )
            active_shift = base_shift_path
            active_speed = 1.0
            active_method = "l1_edge"

            qa = verify_episode(
                b_ep=b_ep,
                a_eps=a_eps,
                title=title_cn,
                a_jp_paths=a_jp_local,
                a_tw_paths=a_tw_local,
                b_jp_path=b_jp_local,
                b_tw_out_path=audio_out,
                shift_file=base_shift_path,
            )

            # 3. L2 Alg2 DSP-DP zero-regression check (preserving fallback_ranges!)
            med_abs = float(qa.tw_median_abs_lag_ms or 0.0)
            drift_abs = abs(float(qa.tw_drift_ms or 0.0))
            if qa.tier != "C" and (qa.tier != "A" or med_abs > 55.0 or drift_abs > 120.0):
                plan2 = refine_alg2_dsp_dp(b_jp_local, audio_out, base_shift_path, num_parts=len(a_tw_local))
                if plan2.applied and plan2.segments and plan2.confident_count >= 4:
                    base_fb = list(parse_shift_file(base_shift_path).fallback_ranges)
                    eff_segs, eff_fb, _ = refine_tail_tw_segments(
                        a_tw_local, b_jp_local, plan2.segments,
                        speed_ratio=plan2.speed_ratio, fallback_ranges=base_fb,
                    )
                    cand_sf = os.path.join(ep_tmp, f"{ep_tag}_cand_tw.txt")
                    cand_m4a = os.path.join(ep_tmp, f"{ep_tag}_cand_tw.m4a")
                    write_refined_shift_file(
                        cand_sf, eff_segs, episode=f"{b_ep:04d}",
                        src_duration=dur_a_tw, dst_duration=dur_b,
                        speed_ratio=plan2.speed_ratio, method=plan2.method,
                        valid_count=plan2.confident_count, total_count=len(plan2.samples),
                        fallback_ranges=eff_fb,
                    )
                    apply_refined_audio(
                        a_tw_local, cand_sf, cand_m4a,
                        target_duration=dur_b, speed_ratio=plan2.speed_ratio,
                        bitrate="192k", fallback_audio_path=b_jp_local,
                    )
                    cand_qa = verify_episode(
                        b_ep=b_ep, a_eps=a_eps, title=title_cn,
                        a_jp_paths=a_jp_local, a_tw_paths=a_tw_local,
                        b_jp_path=b_jp_local, b_tw_out_path=cand_m4a,
                        shift_file=base_shift_path,
                    )
                    if cand_qa.dur_err <= 0.5 and _sync_score_ms(cand_qa) < _sync_score_ms(qa) - 25.0:
                        tw_sf = os.path.join(shifts_dir, f"{ep_tag}_shift_tw.txt")
                        shutil.copy2(cand_sf, tw_sf)
                        apply_res = apply_refined_audio(
                            a_tw_local, tw_sf, audio_out,
                            target_duration=dur_b, speed_ratio=plan2.speed_ratio,
                            bitrate="192k", fallback_audio_path=b_jp_local,
                        )
                        active_shift = tw_sf
                        active_speed = plan2.speed_ratio
                        active_method = plan2.method
                        qa = cand_qa

            # 4. Tail A台↔B日 micro-alignment if tail still drifts > 180ms or has dead silence
            if (qa.tail_max_abs_lag_ms is not None and qa.tail_max_abs_lag_ms > 180.0) or qa.tail_dead_silence_sec >= 2.0:
                sd_cur = parse_shift_file(active_shift)
                t_segs, t_fb, n_adj = refine_tail_tw_segments(
                    a_tw_local, b_jp_local,
                    [(s.start, s.end, s.shift) for s in sd_cur.segments],
                    speed_ratio=active_speed, fallback_ranges=sd_cur.fallback_ranges,
                )
                if n_adj > 0:
                    tw_sf = os.path.join(shifts_dir, f"{ep_tag}_shift_tw.txt")
                    write_refined_shift_file(
                        tw_sf, t_segs, episode=f"{b_ep:04d}",
                        src_duration=dur_a_tw, dst_duration=dur_b,
                        speed_ratio=active_speed, method=active_method + "+tail_tw",
                        fallback_ranges=t_fb,
                    )
                    apply_res = apply_refined_audio(
                        a_tw_local, tw_sf, audio_out,
                        target_duration=dur_b, speed_ratio=active_speed,
                        bitrate="192k", fallback_audio_path=b_jp_local,
                    )
                    active_shift = tw_sf
                    active_method += "+tail_tw"
                    qa = verify_episode(
                        b_ep=b_ep, a_eps=a_eps, title=title_cn,
                        a_jp_paths=a_jp_local, a_tw_paths=a_tw_local,
                        b_jp_path=b_jp_local, b_tw_out_path=audio_out,
                        shift_file=base_shift_path,
                    )

            fb_ranges = list(getattr(apply_res, "fallback_ranges", []) or [])
            # Remove any stale old _shift_tw.txt if active shift is now clean base_shift_path
            stale_tw_sf = os.path.join(shifts_dir, f"{ep_tag}_shift_tw.txt")
            if active_shift == base_shift_path and os.path.exists(stale_tw_sf):
                try:
                    os.remove(stale_tw_sf)
                except OSError:
                    pass

            # 5. Subtitles (Plan 1: OCR preferred + deterministic lag calibration + ASR dropout rescue + REF fallback splice)
            cal_stats: Dict[str, Any] = {}
            sub_source = "none"
            if ocr_local and len(ocr_local) == len(a_eps):
                sub_source = "ocr_ass"
                sync_ass_parts(
                    ocr_local, active_shift, sub_ass_out,
                    part_durations=a_tw_durs, src_duration=dur_a_tw,
                    target_duration=dur_b, output_srt_path=sub_srt_out,
                    scale_to_1080p=True, dedupe_ocr=True, speed_ratio=active_speed,
                )
                aligned_asr = None
                if a_tw_srt_local and len(a_tw_srt_local) == len(a_eps):
                    aligned_asr = os.path.join(ep_tmp, f"{ep_tag}_asr_aligned.srt")
                    sync_srt_parts(
                        a_tw_srt_local, active_shift, aligned_asr,
                        part_durations=a_tw_durs, src_duration=dur_a_tw,
                        target_duration=dur_b, speed_ratio=active_speed,
                    )
                cal_stats = calibrate_subtitles_deterministic(
                    sub_ass_out, sub_ass_out,
                    output_srt_path=sub_srt_out,
                    asr_aligned_srt_path=aligned_asr,
                    ref_ass_path=b_ref_local,
                    b_tw_audio_path=audio_out,
                    fallback_ranges=fb_ranges,
                    is_ocr_source=True,
                    target_duration=dur_b,
                )
            elif a_tw_srt_local and len(a_tw_srt_local) == len(a_eps):
                sub_source = "srt"
                sync_srt_parts(
                    a_tw_srt_local, active_shift, sub_srt_out,
                    part_durations=a_tw_durs, src_duration=dur_a_tw,
                    target_duration=dur_b, output_ass_path=sub_ass_out,
                    speed_ratio=active_speed,
                )
                cal_stats = calibrate_subtitles_deterministic(
                    sub_ass_out, sub_ass_out,
                    output_srt_path=sub_srt_out,
                    ref_ass_path=b_ref_local,
                    fallback_ranges=fb_ranges,
                    is_ocr_source=False,
                    target_duration=dur_b,
                )

            # 6. Danmaku
            if a_tw_dm_local and len(a_tw_dm_local) == len(a_eps):
                sync_ass_parts(
                    a_tw_dm_local, active_shift, dm_tw_out,
                    part_durations=a_tw_durs, src_duration=dur_a_tw,
                    target_duration=dur_b, scale_to_1080p=True,
                    is_danmaku=True, speed_ratio=active_speed,
                )

            # 7. Fast lossless remux into existing 720p QA MP4 + update sidecars!
            remux_info = _remux_720p_mp4_inplace(
                mp4_path, audio_out, sub_srt_out if os.path.exists(sub_srt_out) else None
            )
            if os.path.exists(sub_ass_out):
                shutil.copy2(sub_ass_out, sidecar_ass)
            if os.path.exists(dm_tw_out):
                shutil.copy2(dm_tw_out, sidecar_dm)

            probes = _measure_edge_audio(b_jp_local, audio_out, dur_b)
            row = {
                "b_ep": b_ep,
                "tier_orig": item["tier"],
                "tier_new": qa.tier,
                "method": active_method,
                "speed": round(active_speed, 6),
                "tw_med_ms": qa.tw_median_lag_ms,
                "tail_max_ms": qa.tail_max_abs_lag_ms,
                "tail_dead_s": qa.tail_dead_silence_sec,
                "fb_spans": fb_ranges,
                "probes": probes,
                "sub_source": sub_source,
                "sub_cal": cal_stats,
                "mp4_mb": remux_info["size_mb"],
            }
            summary_rows.append(row)
            logger.info(
                "[%s] DONE: Tier=%s body=%sms tail_max=%sms dead=%.1fs fb=%d | "
                "head8=%+.0fms -30=%+.0fms -18=%+.0fms -10=%+.0fms | "
                "sub(%s): lag_rm=%+.0fms post=%sms cues=%s rescued=%s ref_fb=%s",
                ep_tag, qa.tier, qa.tw_median_lag_ms, qa.tail_max_abs_lag_ms, qa.tail_dead_silence_sec, len(fb_ranges),
                probes["head8"]["lag_ms"], probes["t_m30"]["lag_ms"], probes["t_m18"]["lag_ms"], probes["t_m10"]["lag_ms"],
                sub_source, cal_stats.get("global_lag_removed_ms", 0),
                cal_stats.get("post_calibration_median_offset_ms"),
                cal_stats.get("final_events"), cal_stats.get("dropout_rescued"),
                cal_stats.get("ref_fallback_spliced"),
            )

            upload_qa_files.append(mp4_path)
            if os.path.exists(sidecar_ass):
                upload_qa_files.append(sidecar_ass)
            if os.path.exists(sidecar_dm):
                upload_qa_files.append(sidecar_dm)

            upload_prod_plan.append((base_shift_path, OUT_DIR_SHIFTS))
            if active_shift != base_shift_path and os.path.exists(active_shift):
                upload_prod_plan.append((active_shift, OUT_DIR_SHIFTS))
            upload_prod_plan.append((audio_out, OUT_DIR_AUDIO))
            if os.path.exists(sub_ass_out):
                upload_prod_plan.append((sub_ass_out, OUT_DIR_SUBTITLES))
            if os.path.exists(sub_srt_out):
                upload_prod_plan.append((sub_srt_out, OUT_DIR_SUBTITLES))
            if os.path.exists(dm_tw_out):
                upload_prod_plan.append((dm_tw_out, OUT_DIR_DANMAKU))

        finally:
            shutil.rmtree(ep_tmp, ignore_errors=True)

    # Merge or save JSON report
    rep_path = os.path.join(qa_dir, "realign_v2_report.json")
    if only_eps and os.path.exists(rep_path):
        existing_rows = json.load(open(rep_path, encoding="utf-8"))
        by_ep = {int(r["b_ep"]): r for r in existing_rows}
        for r in summary_rows:
            by_ep[int(r["b_ep"])] = r
        merged_rows = [by_ep[ep] for ep in sorted(by_ep)]
        with open(rep_path, "w", encoding="utf-8") as fh:
            json.dump(merged_rows, fh, indent=2, ensure_ascii=False)
        logger.info("Updated realignment report at %s (%d/%d eps updated)", rep_path, len(summary_rows), len(merged_rows))
    else:
        with open(rep_path, "w", encoding="utf-8") as fh:
            json.dump(summary_rows, fh, indent=2, ensure_ascii=False)
        logger.info("Saved realignment report to %s (%d/%d episodes)", rep_path, len(summary_rows), len(selected))

    if upload and upload_qa_files:
        logger.info("Uploading %d updated QA 720p files to %s ...", len(upload_qa_files), OUT_DIR_QA_SAMPLES)
        qa_plan = [(p, OUT_DIR_QA_SAMPLES) for p in upload_qa_files] + [(rep_path, OUT_DIR_QA_SAMPLES)]
        cloud.upload_batch_and_verify(qa_plan, upload_workers=2)
        logger.info("Uploading %d updated production outputs (shifts/audio/subs/danmaku) ...", len(upload_prod_plan))
        cloud.upload_batch_and_verify(upload_prod_plan, upload_workers=2)
        # Clean local heavy media copies in output/audio, output/subtitles, output/danmaku after verified upload
        for p, rdir in upload_prod_plan:
            if rdir != OUT_DIR_SHIFTS and os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass
        logger.info("All uploads verified and local temp production media cleaned!")

    shutil.rmtree(work_root, ignore_errors=True)


def upload_existing_outputs(repo_root: str) -> None:
    """Upload all 15 already-remuxed QA 720p files + updated shifts/audio/subs/danmaku and verify via ls -l."""
    qa_dir = os.path.join(repo_root, "output", "qa_samples_720p")
    sel_path = os.path.join(qa_dir, "selection.json")
    rep_path = os.path.join(qa_dir, "realign_v2_report.json")
    selected = json.load(open(sel_path, encoding="utf-8"))

    cloud = BaiduPCSClient(
        catalog_cache_path=os.path.join(repo_root, "work", "phase2", "remote_catalog_cache.json"),
    )

    qa_plan: List[Tuple[str, str]] = []
    prod_plan: List[Tuple[str, str]] = []
    shifts_dir = os.path.join(repo_root, "output", "shifts")
    out_audio_dir = os.path.join(repo_root, "output", "audio")
    out_sub_dir = os.path.join(repo_root, "output", "subtitles")
    out_dm_dir = os.path.join(repo_root, "output", "danmaku")

    for item in selected:
        b_ep = int(item["b_ep"])
        ep_tag = f"EP{b_ep:04d}"
        for mp4 in sorted(glob.glob(os.path.join(qa_dir, f"*_{ep_tag}_*_720p.mp4"))):
            stem = mp4[:-4]
            qa_plan.append((mp4, OUT_DIR_QA_SAMPLES))
            for sc in (stem + ".ass", stem + ".danmaku_tw.ass"):
                if os.path.exists(sc) and os.path.getsize(sc) > 0:
                    qa_plan.append((sc, OUT_DIR_QA_SAMPLES))
        for sf in (f"{ep_tag}_shift.txt", f"{ep_tag}_shift_tw.txt"):
            p = os.path.join(shifts_dir, sf)
            if os.path.exists(p) and os.path.getsize(p) > 0:
                prod_plan.append((p, OUT_DIR_SHIFTS))
        aud = os.path.join(out_audio_dir, f"{ep_tag}_tw.m4a")
        if os.path.exists(aud) and os.path.getsize(aud) > 0:
            prod_plan.append((aud, OUT_DIR_AUDIO))
        for fn in (f"{ep_tag}_tw.ass", f"{ep_tag}_tw.srt"):
            p = os.path.join(out_sub_dir, fn)
            if os.path.exists(p) and os.path.getsize(p) > 0:
                prod_plan.append((p, OUT_DIR_SUBTITLES))
        dm = os.path.join(out_dm_dir, f"{ep_tag}_danmaku_tw.ass")
        if os.path.exists(dm) and os.path.getsize(dm) > 0:
            prod_plan.append((dm, OUT_DIR_DANMAKU))

    if os.path.exists(rep_path):
        qa_plan.append((rep_path, OUT_DIR_QA_SAMPLES))

    logger.info("Uploading %d QA 720p files to %s ...", len(qa_plan), OUT_DIR_QA_SAMPLES)
    cloud.upload_batch_and_verify(qa_plan, upload_workers=2, pcs_parallel=4)
    logger.info("Uploading %d production files (shifts/audio/subs/danmaku) ...", len(prod_plan))
    cloud.upload_batch_and_verify(prod_plan, upload_workers=2, pcs_parallel=4)
    for p, rdir in prod_plan:
        if rdir != OUT_DIR_SHIFTS and os.path.exists(p):
            try:
                os.remove(p)
            except OSError:
                pass
    logger.info("Upload & ls -l verification complete; cleaned local production media copies.")


if __name__ == "__main__":
    root = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else "/Users/dingyi/Projects/conan-align"
    if "--upload-only" in sys.argv:
        upload_existing_outputs(root)
    else:
        do_upload = "--no-upload" not in sys.argv
        only_eps = None
        for arg in sys.argv[1:]:
            if arg.startswith("--only="):
                only_eps = [int(x) for x in arg.split("=", 1)[1].split(",") if x.strip()]
        main(root, upload=do_upload, only_eps=only_eps)
