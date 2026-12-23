"""Post-batch stratified random 720p QA inspection video builder (Mac mini ready).

Waits cleanly until the EP1..800 Phase 2 ledger finishes, then selects:
  - ``n_tier_a`` (default 10) cleaned Tier A episodes stratified evenly across
    ``[start_ep, end_ep]`` (one random episode per equal-width episode bucket).
  - ``n_tier_b`` (default 5) cleaned Tier B episodes stratified evenly across
    quantile buckets of all cleaned Tier B episodes in ``[start_ep, end_ep]``.

For each selected episode (1-by-1 so SSD peak stays <= 3.5 GB):
  1. Downloads NetflixJP 1080p MKV into a temporary directory (deleted in ``finally:``).
  2. Downloads the aligned Taiwanese dub ``.m4a``, aligned subtitles (``.srt``/``.ass``),
     and optional aligned danmaku (``.ass``) from Baidu Netdisk output directories.
  3. Encodes a compact, faststart 720p MP4 (``libx264 -tune animation -crf 26``) with:
       - Audio 0 (default): aligned Taiwanese dub (128k AAC, ``chi``)
       - Audio 1 (reference): original NetflixJP Japanese audio (96k AAC, ``jpn``)
       - Subtitle 0 (optional soft ``mov_text``): aligned Taiwanese ``.srt`` (``chi``)
     Plus sidecar ``.ass`` subtitle & ``.danmaku_tw.ass`` for IINA/VLC/PotPlayer.
  4. Keeps all 15 videos locally under ``<repo>/output/qa_samples_720p/`` AND uploads
     them with ``--norapid --policy overwrite`` + ``ls -l`` verification to
     ``/大工程 柯南/质量抽检720p/``.
  5. Writes ``MANIFEST.md`` + ``manifest.json`` locally, to Baidu Netdisk, and commits
     the lightweight ``output/reports/qa_samples_manifest.md`` to Git (+ push).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

_TOOLS_DIR = str(Path(__file__).resolve().parents[2])
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

from sushibee.utils.ffmpeg import probe_duration

from conan_pipeline.phase2.cloud_pcs import (
    OUT_DIR_AUDIO,
    OUT_DIR_DANMAKU,
    OUT_DIR_SUBTITLES,
    BaiduPCSClient,
    DiskSpaceGuardError,
    free_disk_gb,
)
from conan_pipeline.phase2.engine import (
    _git_commit_metadata,
    _git_push_metadata,
    default_repo_root,
    is_turbo_window,
)
from conan_pipeline.phase2.ledger import AlreadyRunningError, single_instance_lock

logger = logging.getLogger("phase2.qa_samples")

OUT_DIR_QA_SAMPLES = "/大工程 柯南/质量抽检720p"


def sanitize_filename_component(text: str, max_len: int = 36) -> str:
    """Keep CJK/alphanumeric title readable while stripping unsafe path chars."""
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", (text or "").strip())
    cleaned = re.sub(r"\s+", "_", cleaned).strip("._")
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip("._")
    return cleaned or "episode"


def count_unfinished_episodes(db_path: str, start_ep: int = 1, end_ep: int = 800) -> int:
    """Return number of episodes in ``[start_ep, end_ep]`` not yet in a terminal state."""
    if not os.path.exists(db_path):
        return -1
    conn = sqlite3.connect(db_path, timeout=30.0)
    try:
        row = conn.execute(
            "SELECT COUNT(*) FROM episodes WHERE b_ep BETWEEN ? AND ? "
            "AND state NOT IN ('cleaned', 'needs_mbp', 'skipped_no_source')",
            (start_ep, end_ep),
        ).fetchone()
        return int(row[0]) if row else 0
    finally:
        conn.close()


def _stratified_pick_by_range(
    records: Sequence[Dict[str, Any]],
    count: int,
    *,
    start_ep: int,
    end_ep: int,
    rng: random.Random,
) -> List[Dict[str, Any]]:
    """Pick *count* episodes evenly across equal-width episode-number strata."""
    pool = sorted(records, key=lambda r: int(r["b_ep"]))
    if len(pool) <= count:
        return list(pool)

    span = max(1, end_ep - start_ep + 1)
    chosen: List[Dict[str, Any]] = []
    chosen_ids: set[int] = set()

    for i in range(count):
        lo = start_ep + (i * span) // count
        hi = start_ep + ((i + 1) * span) // count - 1
        if i == count - 1:
            hi = end_ep
        bucket = [r for r in pool if lo <= int(r["b_ep"]) <= hi and int(r["b_ep"]) not in chosen_ids]
        if bucket:
            pick = rng.choice(bucket)
            chosen.append(pick)
            chosen_ids.add(int(pick["b_ep"]))

    # Backfill from remaining pool if any bucket happened to be empty
    remaining = [r for r in pool if int(r["b_ep"]) not in chosen_ids]
    while len(chosen) < count and remaining:
        pick = rng.choice(remaining)
        chosen.append(pick)
        chosen_ids.add(int(pick["b_ep"]))
        remaining = [r for r in remaining if int(r["b_ep"]) != int(pick["b_ep"])]

    chosen.sort(key=lambda r: int(r["b_ep"]))
    return chosen


def _stratified_pick_by_quantile(
    records: Sequence[Dict[str, Any]],
    count: int,
    *,
    rng: random.Random,
) -> List[Dict[str, Any]]:
    """Pick *count* episodes evenly across quantile slices of *records* (sorted by b_ep)."""
    pool = sorted(records, key=lambda r: int(r["b_ep"]))
    if len(pool) <= count:
        return list(pool)

    n = len(pool)
    chosen: List[Dict[str, Any]] = []
    for i in range(count):
        lo_idx = (i * n) // count
        hi_idx = ((i + 1) * n) // count
        bucket = pool[lo_idx:max(lo_idx + 1, hi_idx)]
        chosen.append(rng.choice(bucket))
    chosen.sort(key=lambda r: int(r["b_ep"]))
    return chosen


def select_stratified_samples(
    db_path: str,
    *,
    start_ep: int = 1,
    end_ep: int = 800,
    n_tier_a: int = 10,
    n_tier_b: int = 5,
    seed: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Select evenly-distributed random Tier A + Tier B cleaned episodes from *db_path*."""
    conn = sqlite3.connect(db_path, timeout=30.0)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT b_ep, a_eps_json, title_cn, tier, valid_rate,
                   rt_median_abs_lag_ms, tw_median_lag_ms, tw_drift_ms,
                   refinement_method, refinement_speed_ratio, dur_b, notes
            FROM episodes
            WHERE b_ep BETWEEN ? AND ? AND state = 'cleaned' AND tier IN ('A', 'B')
            ORDER BY b_ep ASC
            """,
            (start_ep, end_ep),
        ).fetchall()
    finally:
        conn.close()

    tier_a = [dict(r) for r in rows if r["tier"] == "A"]
    tier_b = [dict(r) for r in rows if r["tier"] == "B"]
    rng = random.Random(seed)

    picked_a = _stratified_pick_by_range(tier_a, n_tier_a, start_ep=start_ep, end_ep=end_ep, rng=rng)
    if tier_b:
        tb_lo = min(int(r["b_ep"]) for r in tier_b)
        tb_hi = max(int(r["b_ep"]) for r in tier_b)
        picked_b = _stratified_pick_by_range(tier_b, n_tier_b, start_ep=tb_lo, end_ep=tb_hi, rng=rng)
    else:
        picked_b = []

    # Order Tier A first (ascending b_ep), then Tier B (ascending b_ep) for tidy review
    selected = picked_a + picked_b
    for item in selected:
        item["a_eps"] = json.loads(item.pop("a_eps_json"))
    return selected


def _select_japanese_audio_index(video_path: str) -> int:
    """Return relative audio stream index (0..N-1) preferring Japanese in *video_path*."""
    pr = subprocess.run(
        [
            "ffprobe", "-v", "error", "-select_streams", "a",
            "-show_entries", "stream=index:stream_tags=language",
            "-of", "json",
            video_path,
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    streams = json.loads(pr.stdout or "{}").get("streams", [])
    for idx, st in enumerate(streams):
        lang = str((st.get("tags") or {}).get("language", "")).lower()
        if lang in ("jpn", "ja", "jap", "japanese"):
            return idx
    return 0


def encode_720p_qa_mp4(
    *,
    video_mkv: str,
    tw_audio_path: str,
    output_mp4: str,
    tw_srt_path: Optional[str] = None,
    crf: int = 26,
    preset: str = "fast",
    maxrate: str = "1200k",
    tw_audio_bitrate: str = "128k",
    jp_audio_bitrate: str = "96k",
    timeout: int = 1800,
) -> Dict[str, Any]:
    """Transcode Netflix 1080p MKV to compact 720p dual-audio (+ soft SRT) inspection MP4."""
    os.makedirs(os.path.dirname(os.path.abspath(output_mp4)), exist_ok=True)
    jp_a_idx = _select_japanese_audio_index(video_mkv)

    cmd: List[str] = [
        "ffmpeg", "-y", "-nostdin", "-v", "error",
        "-i", video_mkv,
        "-i", tw_audio_path,
    ]
    has_srt = bool(tw_srt_path and os.path.exists(tw_srt_path) and os.path.getsize(tw_srt_path) > 0)
    if has_srt:
        assert tw_srt_path is not None
        cmd.extend(["-sub_charenc", "UTF-8", "-i", tw_srt_path])

    cmd.extend([
        "-map", "0:v:0",
        "-map", "1:a:0",
        "-map", f"0:a:{jp_a_idx}",
    ])
    if has_srt:
        cmd.extend(["-map", "2:s:0"])

    # Compact anime-tuned 720p H.264 + dual AAC (default TW dub, secondary JP ref)
    cmd.extend([
        "-vf", "scale=-2:720:flags=lanczos",
        "-c:v", "libx264",
        "-preset", preset,
        "-tune", "animation",
        "-crf", str(crf),
        "-maxrate", maxrate,
        "-bufsize", "2400k",
        "-pix_fmt", "yuv420p",
        "-c:a:0", "aac", "-b:a:0", tw_audio_bitrate, "-ac:a:0", "2",
        "-metadata:s:a:0", "language=chi",
        "-metadata:s:a:0", "title=台配国语(对齐)",
        "-disposition:a:0", "default",
        "-c:a:1", "aac", "-b:a:1", jp_audio_bitrate, "-ac:a:1", "2",
        "-metadata:s:a:1", "language=jpn",
        "-metadata:s:a:1", "title=网飞原版日语(基准)",
        "-disposition:a:1", "0",
    ])
    if has_srt:
        cmd.extend([
            "-c:s", "mov_text",
            "-metadata:s:s:0", "language=chi",
            "-metadata:s:s:0", "title=台版字幕(对齐)",
            "-disposition:s:0", "default",
        ])

    tmp_mp4 = output_mp4 + ".tmp.mp4"
    dur_in = probe_duration(video_mkv)
    if dur_in > 0:
        cmd.extend(["-t", f"{dur_in:.3f}"])
    cmd.extend(["-movflags", "+faststart", tmp_mp4])

    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=timeout)
        dur_out = probe_duration(tmp_mp4)
        if dur_in > 30.0 and dur_out < dur_in * 0.90:
            raise RuntimeError(f"Encoded 720p duration {dur_out:.1f}s < source MKV {dur_in:.1f}s")
        os.replace(tmp_mp4, output_mp4)
        sz = os.path.getsize(output_mp4)
        return {
            "output_mp4": output_mp4,
            "size_bytes": sz,
            "size_mb": round(sz / (1024 * 1024), 2),
            "duration_sec": round(dur_out, 2),
            "has_soft_srt": has_srt,
        }
    finally:
        if os.path.exists(tmp_mp4):
            try:
                os.remove(tmp_mp4)
            except OSError:
                pass


def write_manifest_files(
    results: Sequence[Dict[str, Any]],
    *,
    local_dir: str,
    repo_report_md: Optional[str] = None,
    remote_dir: str = OUT_DIR_QA_SAMPLES,
) -> Tuple[str, str]:
    """Write human-readable MANIFEST.md + machine-readable manifest.json."""
    os.makedirs(local_dir, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat()
    total_mb = sum(float(r.get("size_mb", 0.0)) for r in results)
    n_a = sum(1 for r in results if r.get("tier") == "A")
    n_b = sum(1 for r in results if r.get("tier") == "B")

    payload = {
        "generated_at": now,
        "remote_dir": remote_dir,
        "local_dir": local_dir,
        "counts": {"total": len(results), "tier_a": n_a, "tier_b": n_b},
        "total_video_mb": round(total_mb, 2),
        "samples": list(results),
    }
    json_path = os.path.join(local_dir, "manifest.json")
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)

    lines = [
        "# 720p 全集抽检视频清单（10 集 Tier A + 5 集 Tier B）",
        "",
        f"> 生成时间：`{now}` | 共 **{len(results)}** 集（Tier A **`{n_a}`** + Tier B **`{n_b}`**）| 视频总体积：**`{total_mb:.1f} MB`**（`{total_mb/1024:.2f} GB`）",
        f"> Mac mini 本地目录：`{local_dir}`",
        f"> 百度网盘目录：`{remote_dir}`",
        "",
        "## 封装说明",
        "- **画面**：网飞 1080p 重制版 MKV 缩放至 `720p H.264`（`libx264 -tune animation -crf 26 -movflags +faststart`）",
        "- **音轨 1（默认）**：对齐后的台配国语（`128k AAC`）",
        "- **音轨 2（对照基准）**：网飞原版日语（`96k AAC`，IINA / VLC / PotPlayer 可一键切换听口型与音效同步度）",
        "- **字幕与弹幕**：内封软字幕（对齐台版 SRT，`mov_text`），同目录附带同名 `.ass` 字幕与 `.danmaku_tw.ass` 弹幕",
        "",
        "## 抽检明细",
        "| 分档 | B日集号 | A源 | 标题 | 对齐方案 | 有效率 | `B台↔B日`(ms) | 视频体积(MB) | 时长(s) | 文件名 | 状态 |",
        "| :---: | :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :--- | :---: |",
    ]
    for r in results:
        vr = f"{float(r['valid_rate'])*100:.1f}%" if r.get("valid_rate") is not None else "-"
        tw = f"{float(r['tw_median_lag_ms']):+.1f}" if r.get("tw_median_lag_ms") is not None else "-"
        meth = str(r.get("refinement_method") or "-")
        if abs(float(r.get("refinement_speed_ratio") or 1.0) - 1.0) > 1e-5:
            meth += " (24→23.976)"
        lines.append(
            f"| **Tier {r['tier']}** | EP{int(r['b_ep']):04d} | `{r['a_eps']}` | {r['title_cn']} | `{meth}` | "
            f"{vr} | {tw} | {r.get('size_mb', 0):.1f} | {r.get('duration_sec', 0):.0f} | "
            f"`{r.get('mp4_name', '')}` | `{r.get('status', 'ok')}` |"
        )
    lines.append("")
    md_text = "\n".join(lines)

    md_path = os.path.join(local_dir, "MANIFEST.md")
    with open(md_path, "w", encoding="utf-8") as fh:
        fh.write(md_text)
    if repo_report_md:
        os.makedirs(os.path.dirname(os.path.abspath(repo_report_md)), exist_ok=True)
        with open(repo_report_md, "w", encoding="utf-8") as fh:
            fh.write(md_text)
    return md_path, json_path


def run_qa_sample_job(
    *,
    repo_root: str,
    start_ep: int = 1,
    end_ep: int = 800,
    n_tier_a: int = 10,
    n_tier_b: int = 5,
    seed: Optional[int] = None,
    min_free_gb: float = 10.0,
    turbo_start: int = 4,
    turbo_end: int = 18,
    crf: int = 26,
    preset: str = "fast",
    skip_wait_check: bool = False,
    dry_run_select: bool = False,
    git_push: bool = True,
) -> Dict[str, Any]:
    """Execute the full post-800 15-ep 720p QA sample build, upload, and manifest sync."""
    work_root = os.path.join(repo_root, "work", "phase2")
    db_path = os.path.join(work_root, "ledger.db")
    out_dir = os.path.join(repo_root, "output", "qa_samples_720p")
    done_marker = os.path.join(out_dir, ".completed.json")
    selection_path = os.path.join(out_dir, "selection.json")
    repo_manifest_md = os.path.join(repo_root, "output", "reports", "qa_samples_manifest.md")

    if os.path.exists(done_marker) and not dry_run_select:
        logger.info("QA 720p sample job already completed (%s) — exiting cleanly.", done_marker)
        return {"status": "already_completed", "marker": done_marker}

    if not skip_wait_check:
        rem = count_unfinished_episodes(db_path, start_ep=start_ep, end_ep=end_ep)
        if rem != 0:
            logger.info("Phase 2 EP%d..%d still has %d unfinished episode(s) — waiting.", start_ep, end_ep, rem)
            return {"status": "waiting_for_phase2", "remaining": rem}

    lock_path = os.path.join(work_root, "qa_samples.lock")
    with single_instance_lock(lock_path):
        os.makedirs(out_dir, exist_ok=True)

        # Load persisted selection on resume, or draw fresh stratified random selection
        if os.path.exists(selection_path) and not dry_run_select:
            selected = json.load(open(selection_path, encoding="utf-8"))
            logger.info("Resuming persisted selection of %d episodes from %s", len(selected), selection_path)
        else:
            selected = select_stratified_samples(
                db_path,
                start_ep=start_ep,
                end_ep=end_ep,
                n_tier_a=n_tier_a,
                n_tier_b=n_tier_b,
                seed=seed,
            )
            if not dry_run_select:
                with open(selection_path, "w", encoding="utf-8") as fh:
                    json.dump(selected, fh, indent=2, ensure_ascii=False)

        if dry_run_select:
            return {
                "status": "dry_run_select",
                "count": len(selected),
                "tier_a": [r["b_ep"] for r in selected if r["tier"] == "A"],
                "tier_b": [r["b_ep"] for r in selected if r["tier"] == "B"],
                "selected": selected,
            }

        cloud = BaiduPCSClient(
            catalog_cache_path=os.path.join(work_root, "remote_catalog_cache.json"),
        )
        # Ensure catalog has MKV ranges loaded
        cloud.load_or_refresh_catalog()
        cloud.mkdir(OUT_DIR_QA_SAMPLES)

        # Check already-uploaded files on cloud for clean idempotent resume
        existing_remote = {e.name for e in cloud.ls_detailed(OUT_DIR_QA_SAMPLES) if not e.is_dir}
        tmp_root = os.path.join(work_root, "qa_720p_tmp")
        os.makedirs(tmp_root, exist_ok=True)

        results: List[Dict[str, Any]] = []
        all_ok = True

        for idx, item in enumerate(selected, 1):
            b_ep = int(item["b_ep"])
            tier = str(item["tier"])
            ep_tag = f"EP{b_ep:04d}"
            title_slug = sanitize_filename_component(item.get("title_cn", ""))
            base_name = f"Tier{tier}_{ep_tag}_{title_slug}_720p"
            mp4_name = f"{base_name}.mp4"
            mp4_local = os.path.join(out_dir, mp4_name)
            ass_sidecar = os.path.join(out_dir, f"{base_name}.ass")
            dm_sidecar = os.path.join(out_dir, f"{base_name}.danmaku_tw.ass")

            # Respect the same 04:00-18:00 Turbo vs 18:00-04:00 Gentle download threading!
            turbo = is_turbo_window(datetime.now().hour, turbo_start, turbo_end)
            pcs_p = 8 if turbo else 2

            entry = dict(item)
            entry["mp4_name"] = mp4_name

            if os.path.exists(mp4_local) and os.path.getsize(mp4_local) > 1024 * 1024 and mp4_name in existing_remote:
                entry["size_mb"] = round(os.path.getsize(mp4_local) / (1024 * 1024), 2)
                entry["duration_sec"] = round(probe_duration(mp4_local), 2)
                entry["status"] = "uploaded"
                results.append(entry)
                logger.info("[%d/%d] Skipping already completed %s", idx, len(selected), mp4_name)
                continue

            avail = free_disk_gb(out_dir)
            if avail < min_free_gb:
                raise DiskSpaceGuardError(
                    f"Free disk {avail:.2f} GiB < floor {min_free_gb:.1f} GiB before {ep_tag} 720p build!"
                )

            ep_tmp = tempfile.mkdtemp(prefix=f"qa720_{ep_tag}_", dir=tmp_root)
            try:
                logger.info(
                    "[%d/%d] Building %s (Tier %s, mode=%s, -p=%d, free=%.2f GiB)...",
                    idx, len(selected), mp4_name, tier, "turbo" if turbo else "gentle", pcs_p, avail,
                )
                remote_mkv, _ = cloud._resolve_mkv_and_ref_ass(b_ep)
                if not remote_mkv:
                    raise FileNotFoundError(f"No Netflix MKV found on cloud for {ep_tag}")

                local_mkv = cloud.download(remote_mkv, os.path.join(ep_tmp, "mkv"), parallel=pcs_p, timeout=3600)
                local_tw_m4a = cloud.download(
                    f"{OUT_DIR_AUDIO}/{ep_tag}_tw.m4a",
                    os.path.join(ep_tmp, "tw_audio"),
                    parallel=pcs_p,
                    timeout=600,
                )

                # Best-effort fetch aligned subtitles & danmaku
                local_srt: Optional[str] = None
                try:
                    local_srt = cloud.download(
                        f"{OUT_DIR_SUBTITLES}/{ep_tag}_tw.srt",
                        os.path.join(ep_tmp, "sub"),
                        parallel=1,
                        timeout=180,
                    )
                except Exception as exc:
                    logger.warning("[%s] Optional aligned SRT unavailable: %s", ep_tag, exc)

                try:
                    dl_ass = cloud.download(
                        f"{OUT_DIR_SUBTITLES}/{ep_tag}_tw.ass",
                        os.path.join(ep_tmp, "sub"),
                        parallel=1,
                        timeout=180,
                    )
                    shutil.copy2(dl_ass, ass_sidecar)
                except Exception:
                    pass

                try:
                    dl_dm = cloud.download(
                        f"{OUT_DIR_DANMAKU}/{ep_tag}_danmaku_tw.ass",
                        os.path.join(ep_tmp, "dm"),
                        parallel=1,
                        timeout=180,
                    )
                    shutil.copy2(dl_dm, dm_sidecar)
                except Exception:
                    pass

                enc = encode_720p_qa_mp4(
                    video_mkv=local_mkv,
                    tw_audio_path=local_tw_m4a,
                    output_mp4=mp4_local,
                    tw_srt_path=local_srt,
                    crf=crf,
                    preset=preset,
                )
                entry.update({
                    "size_mb": enc["size_mb"],
                    "duration_sec": enc["duration_sec"],
                    "has_soft_srt": enc["has_soft_srt"],
                })

                # Upload MP4 + sidecars with --norapid --policy overwrite + ls -l verify
                up_items: List[Tuple[str, str]] = [(mp4_local, OUT_DIR_QA_SAMPLES)]
                if os.path.exists(ass_sidecar):
                    up_items.append((ass_sidecar, OUT_DIR_QA_SAMPLES))
                if os.path.exists(dm_sidecar):
                    up_items.append((dm_sidecar, OUT_DIR_QA_SAMPLES))
                cloud.upload_batch_and_verify(up_items, upload_workers=1, pcs_parallel=pcs_p)

                existing_remote.add(mp4_name)
                entry["status"] = "uploaded"
                logger.info(
                    "[%d/%d] DONE %s (%.1f MB, %.0fs) -> local + Baidu Netdisk verified!",
                    idx, len(selected), mp4_name, enc["size_mb"], enc["duration_sec"],
                )
            except DiskSpaceGuardError:
                raise
            except Exception as exc:
                logger.exception("[%s] Failed to build/upload 720p sample: %s", ep_tag, exc)
                entry["status"] = f"error: {str(exc)[:180]}"
                all_ok = False
            finally:
                # ALWAYS delete 1.4-3.5 GB source MKV immediately after transcoding!
                shutil.rmtree(ep_tmp, ignore_errors=True)

            results.append(entry)
            # Refresh manifest incrementally after every single episode
            write_manifest_files(results, local_dir=out_dir, repo_report_md=repo_manifest_md)

        # Clean empty temp root
        shutil.rmtree(tmp_root, ignore_errors=True)

        # Final manifest upload + Git commit/push of lightweight manifest report
        md_path, json_path = write_manifest_files(results, local_dir=out_dir, repo_report_md=repo_manifest_md)
        cloud.upload_batch_and_verify(
            [(md_path, OUT_DIR_QA_SAMPLES), (json_path, OUT_DIR_QA_SAMPLES)],
            upload_workers=1,
            pcs_parallel=2,
        )

        git_ok, git_msg = _git_commit_metadata(
            repo_root,
            [repo_manifest_md],
            f"qa: generated {sum(1 for r in results if r.get('status') == 'uploaded')}/{len(results)} 720p QA inspection videos",
        )
        if git_push and git_ok:
            _git_push_metadata(repo_root)

        if all_ok:
            with open(done_marker, "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "completed_at": datetime.now(timezone.utc).isoformat(),
                        "count": len(results),
                        "remote_dir": OUT_DIR_QA_SAMPLES,
                        "local_dir": out_dir,
                    },
                    fh,
                    indent=2,
                    ensure_ascii=False,
                )

        return {
            "status": "completed" if all_ok else "completed_with_errors",
            "succeeded": sum(1 for r in results if r.get("status") == "uploaded"),
            "total": len(results),
            "local_dir": out_dir,
            "remote_dir": OUT_DIR_QA_SAMPLES,
            "git_commit": git_msg,
        }


def main(argv: Optional[List[str]] = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    parser = argparse.ArgumentParser(
        prog="conan-qa-samples",
        description="Build 15 stratified-random 720p QA videos (10 Tier A + 5 Tier B) after EP1..800 finishes.",
    )
    parser.add_argument("--repo-root", default=default_repo_root())
    parser.add_argument("--start", type=int, default=1)
    parser.add_argument("--end", type=int, default=800)
    parser.add_argument("--tier-a", type=int, default=10)
    parser.add_argument("--tier-b", type=int, default=5)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--min-free-gb", type=float, default=10.0)
    parser.add_argument("--turbo-start", type=int, default=4)
    parser.add_argument("--turbo-end", type=int, default=18)
    parser.add_argument("--crf", type=int, default=26)
    parser.add_argument("--preset", default="fast")
    parser.add_argument("--skip-wait-check", action="store_true")
    parser.add_argument("--dry-run-select", action="store_true")
    parser.add_argument("--no-git-push", action="store_true")
    args = parser.parse_args(argv)

    try:
        res = run_qa_sample_job(
            repo_root=args.repo_root,
            start_ep=args.start,
            end_ep=args.end,
            n_tier_a=args.tier_a,
            n_tier_b=args.tier_b,
            seed=args.seed,
            min_free_gb=args.min_free_gb,
            turbo_start=args.turbo_start,
            turbo_end=args.turbo_end,
            crf=args.crf,
            preset=args.preset,
            skip_wait_check=args.skip_wait_check,
            dry_run_select=args.dry_run_select,
            git_push=not args.no_git_push,
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0
    except AlreadyRunningError as exc:
        logger.info("Another QA sample worker is already running (%s) — exiting cleanly.", exc)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
