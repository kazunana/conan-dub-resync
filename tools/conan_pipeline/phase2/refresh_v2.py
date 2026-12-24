"""Unattended EP1–800 v2.1 Rolling-Batch Refresh Engine (Mac mini Zero-AI / ANE).

Upgrades all 800 episodes with:
  1. Head/Tail unconstrained GCC-PHAT edge alignment + backwards-jump sanitizer
  2. Automatic ``B日`` Japanese original audio fallback fill for missing gaps (>= 1.5s)
  3. L2 DSP-DP + tail ``A台 ↔ B日`` micro-alignment (zero-regression gated)
  4. Native macOS Apple Vision (ANE) 8fps hardsub OCR for all 480P / low-cue /
     missing-OCR episodes (``A >= 424`` or existing OCR ``< 150`` cues), cached
     permanently in ``data/vision-ocr-subtitles/A{ep:04d}_vision.srt``
  5. Plan 1 v2.1 deterministic subtitle calibration:
       - Asymmetric start-lag removal (preserves natural fade-out end!)
       - ASR/REF burst-tail snapping + 0.22s natural readability linger
       - ASR dropout rescue & ``REF .ass`` splicing inside ``B日`` fallback spans
  6. 4-step anti-data-loss gate (upload ``--norapid --policy overwrite`` ->
     ``ls -l`` verify -> ``git commit + push`` -> clean local batch media),
     time-windowed Turbo/Gentle concurrency, and strict ``>= 10 GiB`` disk guard.
"""

from __future__ import annotations

import argparse
import glob
import json
import logging
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sushibee.models.config import parse_shift_file
from sushibee.utils.ffmpeg import probe_duration
from sushibee.utils.file_naming import format_shift_file

from conan_pipeline.edge_aligner import refine_edges_a_jp_to_b_jp, refine_tail_tw_segments
from conan_pipeline.phase2.cloud_pcs import (
    OUT_DIR_AUDIO,
    OUT_DIR_DANMAKU,
    OUT_DIR_REPORTS,
    OUT_DIR_SHIFTS,
    OUT_DIR_SUBTITLES,
    BaiduPCSClient,
    DiskSpaceGuardError,
    free_disk_gb,
)
from conan_pipeline.phase2.engine import (
    _find_local_ocr_ass,
    _git_commit_metadata,
    _git_push_metadata,
    _is_audio_truncated,
    _sync_score_ms,
    is_turbo_window,
)
from conan_pipeline.phase2.ledger import single_instance_lock
from conan_pipeline.qa_verifier import verify_episode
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
from conan_pipeline.vision_ocr import ensure_vision_binary, ocr_video_to_srt
from conan_pipeline.phase2.qa_sample_videos import OUT_DIR_QA_SAMPLES
from conan_pipeline.phase2.realign_qa_samples import _remux_720p_mp4_inplace

OUT_DIR_VISION_OCR = "/大工程 柯南/VisionOCR字幕库"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("phase2.refresh_v2")

# Episodes with A >= 424 are 480P garbled/dropout or missing local OCR (701+);
# scan them once with native Apple Vision ANE 8fps and cache permanently!
VISION_OCR_MIN_A_EP = 424
VISION_OCR_LOW_CUE_THRESHOLD = 160


def _count_ass_dialogues(path: str) -> int:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return sum(1 for ln in fh if ln.startswith("Dialogue:"))
    except OSError:
        return 0


def _vision_srt_cache_path(repo_root: str, a_ep: int) -> str:
    return os.path.join(repo_root, "data", "vision-ocr-subtitles", f"A{a_ep:04d}_vision.srt")


def _needs_vision_ocr(repo_root: str, a_ep: int) -> bool:
    """Return True if *a_ep* should use Apple Vision ANE OCR (480P / missing / low-cue)."""
    if a_ep >= VISION_OCR_MIN_A_EP:
        return True
    old_ocr = _find_local_ocr_ass(repo_root, a_ep)
    if not old_ocr:
        return True
    if "480P" in os.path.basename(old_ocr):
        return True
    if _count_ass_dialogues(old_ocr) < VISION_OCR_LOW_CUE_THRESHOLD:
        return True
    return False


class RefreshV2Ledger:
    """SQLite state tracker for the EP1–800 v2.1 refresh."""

    def __init__(self, db_path: str) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        self.db_path = db_path
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(db_path, timeout=30.0, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL;")
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS refresh_episodes (
                b_ep INTEGER PRIMARY KEY,
                a_eps_json TEXT NOT NULL,
                title_cn TEXT DEFAULT '',
                state TEXT NOT NULL DEFAULT 'pending',
                attempts INTEGER NOT NULL DEFAULT 0,
                tier TEXT,
                method TEXT,
                speed_ratio REAL DEFAULT 1.0,
                tw_med_ms REAL,
                tail_max_ms REAL,
                tail_dead_s REAL DEFAULT 0.0,
                fallback_sec REAL DEFAULT 0.0,
                sub_source TEXT,
                sub_cues INTEGER,
                sub_lag_rm_ms REAL,
                sub_post_ms REAL,
                vision_ocr_used INTEGER DEFAULT 0,
                error_msg TEXT,
                updated_at TEXT
            )
            """
        )
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def seed_from_mapping(self, mapping_path: str, start_ep: int = 1, end_ep: int = 800) -> int:
        raw = json.load(open(mapping_path, encoding="utf-8"))
        mapping = raw.get("mapping", raw)
        inserted = 0
        with self._lock:
            for b in range(start_ep, end_ep + 1):
                entry = mapping.get(str(b)) or mapping.get(f"{b:04d}")
                if not entry:
                    continue
                if isinstance(entry, dict):
                    a_eps = [int(x) for x in entry["a_eps"]]
                    title = str(entry.get("title_cn") or entry.get("title") or "")
                else:
                    a_eps = [int(x) for x in entry]
                    title = ""
                cur = self.conn.execute(
                    "INSERT OR IGNORE INTO refresh_episodes (b_ep, a_eps_json, title_cn, state) VALUES (?, ?, ?, 'pending')",
                    (b, json.dumps(a_eps), title),
                )
                inserted += cur.rowcount
            self.conn.commit()
        return inserted

    def fetch_pending_batch(self, batch_size: int = 6, max_attempts: int = 3) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                """
                SELECT * FROM refresh_episodes
                WHERE state IN ('pending', 'retry') AND attempts < ?
                ORDER BY b_ep ASC
                LIMIT ?
                """,
                (max_attempts, batch_size),
            ).fetchall()
            return [dict(r) for r in rows]

    def mark_done(self, b_ep: int, metrics: Dict[str, Any]) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            self.conn.execute(
                """
                UPDATE refresh_episodes SET
                    state='done',
                    tier=?, method=?, speed_ratio=?, tw_med_ms=?,
                    tail_max_ms=?, tail_dead_s=?, fallback_sec=?,
                    sub_source=?, sub_cues=?, sub_lag_rm_ms=?, sub_post_ms=?,
                    vision_ocr_used=?, error_msg=NULL, updated_at=?
                WHERE b_ep=?
                """,
                (
                    metrics.get("tier"),
                    metrics.get("method"),
                    metrics.get("speed_ratio", 1.0),
                    metrics.get("tw_med_ms"),
                    metrics.get("tail_max_ms"),
                    metrics.get("tail_dead_s", 0.0),
                    metrics.get("fallback_sec", 0.0),
                    metrics.get("sub_source"),
                    metrics.get("sub_cues"),
                    metrics.get("sub_lag_rm_ms"),
                    metrics.get("sub_post_ms"),
                    1 if metrics.get("vision_ocr_used") else 0,
                    now,
                    b_ep,
                ),
            )
            self.conn.commit()

    def mark_failed(self, b_ep: int, err: str, max_attempts: int = 3) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            row = self.conn.execute(
                "SELECT attempts FROM refresh_episodes WHERE b_ep=?", (b_ep,)
            ).fetchone()
            nxt = (int(row["attempts"]) if row else 0) + 1
            st = "retry" if nxt < max_attempts else "failed"
            self.conn.execute(
                "UPDATE refresh_episodes SET state=?, attempts=?, error_msg=?, updated_at=? WHERE b_ep=?",
                (st, nxt, err[:500], now, b_ep),
            )
            self.conn.commit()

    def counts(self) -> Dict[str, int]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT state, COUNT(*) AS c FROM refresh_episodes GROUP BY state"
            ).fetchall()
            out = {"pending": 0, "retry": 0, "done": 0, "failed": 0}
            for r in rows:
                out[str(r["state"])] = int(r["c"])
            out["total"] = sum(out.values())
            return out

    def export_reports(self, reports_dir: str) -> Tuple[str, str]:
        os.makedirs(reports_dir, exist_ok=True)
        with self._lock:
            rows = [
                dict(r)
                for r in self.conn.execute(
                    "SELECT * FROM refresh_episodes ORDER BY b_ep ASC"
                ).fetchall()
            ]
        c = {"pending": 0, "retry": 0, "done": 0, "failed": 0}
        tiers = {"A": 0, "B": 0, "C": 0}
        vision_cnt = 0
        fb_cnt = 0
        for r in rows:
            c[r["state"]] = c.get(r["state"], 0) + 1
            if r["state"] == "done":
                if r.get("tier") in tiers:
                    tiers[r["tier"]] += 1
                if r.get("vision_ocr_used"):
                    vision_cnt += 1
                if (r.get("fallback_sec") or 0.0) > 0:
                    fb_cnt += 1

        now = datetime.now(timezone.utc).isoformat()
        summary = {
            "updated_at": now,
            "counts": c,
            "total": len(rows),
            "tiers": tiers,
            "vision_ocr_episodes": vision_cnt,
            "b_jp_fallback_episodes": fb_cnt,
            "failed_episodes": [
                {"b_ep": r["b_ep"], "error": r["error_msg"]}
                for r in rows if r["state"] == "failed"
            ],
        }
        j_path = os.path.join(reports_dir, "refresh_v2_progress.json")
        with open(j_path, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, indent=2, ensure_ascii=False)

        pct = (c["done"] * 100.0 / max(1, len(rows)))
        md = (
            f"# EP1–800 v2.1 全量回刷进度（Edge + B日补齐 + Vision ANE OCR + 字幕校准）\n\n"
            f"- 更新时间：`{now}`\n"
            f"- 进度：**`{c['done']} / {len(rows)}`**（`{pct:.1f}%`），待处理 `{c['pending']}`，重试 `{c['retry']}`，失败 `{c['failed']}`\n"
            f"- 分档统计：Tier A **`{tiers['A']}`** | Tier B **`{tiers['B']}`** | Tier C **`{tiers['C']}`**\n"
            f"- 已启用 `B日` 缺段原声补齐集数：**`{fb_cnt}`**\n"
            f"- 已完成 Apple Vision ANE 硬字幕重扫集数：**`{vision_cnt}`**\n"
        )
        m_path = os.path.join(reports_dir, "refresh_v2_progress.md")
        with open(m_path, "w", encoding="utf-8") as fh:
            fh.write(md)
        return j_path, m_path


class RefreshV2Runner:
    """Zero-AI deterministic rolling-batch v2.1 refresher with Apple Vision ANE OCR."""

    def __init__(
        self,
        repo_root: str,
        *,
        start_ep: int = 1,
        end_ep: int = 800,
        min_free_gb: float = 10.0,
        enable_vision_ocr: bool = True,
        turbo_start: int = 4,
        turbo_end: int = 18,
        git_push: bool = True,
    ) -> None:
        self.repo_root = repo_root
        self.start_ep = start_ep
        self.end_ep = end_ep
        self.min_free_gb = min_free_gb
        self.enable_vision_ocr = enable_vision_ocr
        self.turbo_start = turbo_start
        self.turbo_end = turbo_end
        self.git_push = git_push
        self._stop = False
        self._vision_sem = threading.Semaphore(2)
        self._mkv_lock = threading.Lock()

        self.work_root = os.path.join(repo_root, "work", "refresh_v2")
        os.makedirs(self.work_root, exist_ok=True)
        self.ledger = RefreshV2Ledger(os.path.join(repo_root, "work", "phase2", "refresh_v2_ledger.db"))
        self.cloud = BaiduPCSClient(
            catalog_cache_path=os.path.join(repo_root, "work", "phase2", "remote_catalog_cache.json"),
        )
        self.cloud.load_or_refresh_catalog(force=False)

        if self.enable_vision_ocr:
            ensure_vision_binary()

    def _install_signals(self) -> None:
        def _h(signum: int, _f: Any) -> None:
            logger.warning("Signal %d received — stopping cleanly after current batch.", signum)
            self._stop = True
        signal.signal(signal.SIGINT, _h)
        signal.signal(signal.SIGTERM, _h)

    def _check_disk(self, tag: str) -> None:
        avail = free_disk_gb(self.work_root)
        if avail < self.min_free_gb:
            raise DiskSpaceGuardError(f"[{tag}] Free disk {avail:.2f} GiB < {self.min_free_gb:.1f} GiB")

    def _ensure_vision_ocr_for_part(
        self,
        a_ep: int,
        remote_mp4: Optional[str],
        ep_tmp: str,
        pcs_parallel: int,
    ) -> Optional[str]:
        """Return cached Vision OCR .srt path for *a_ep*, running ANE OCR if missing."""
        cache_srt = _vision_srt_cache_path(self.repo_root, a_ep)
        if os.path.exists(cache_srt) and os.path.getsize(cache_srt) > 200:
            return cache_srt
        if not self.enable_vision_ocr or not remote_mp4:
            return None

        self._check_disk(f"A{a_ep}:vision_ocr")
        mp4_dir = os.path.join(ep_tmp, f"mp4_A{a_ep}")
        os.makedirs(mp4_dir, exist_ok=True)
        local_mp4: Optional[str] = None
        try:
            local_mp4 = self.cloud.download(remote_mp4, mp4_dir, parallel=pcs_parallel)
            with self._vision_sem:
                meta = ocr_video_to_srt(local_mp4, cache_srt, fps=8.0, scale=2.0, workers=2)
            logger.info(
                "[A%04d] Vision ANE OCR complete: %d lines in %.1fs -> %s",
                a_ep, meta["final_segments"], meta["timing_s"]["total"], os.path.basename(cache_srt),
            )
            return cache_srt if (os.path.exists(cache_srt) and os.path.getsize(cache_srt) > 50) else None
        finally:
            # Always delete downloaded MP4 immediately to protect Mac mini SSD!
            shutil.rmtree(mp4_dir, ignore_errors=True)

    def process_episode(
        self,
        rec: Dict[str, Any],
        batch_dir: str,
        *,
        pcs_parallel: int = 2,
    ) -> Dict[str, Any]:
        """Run complete v2.1 refresh for one episode; returns metrics + upload plan."""
        b_ep = int(rec["b_ep"])
        a_eps = json.loads(rec["a_eps_json"])
        title_cn = str(rec.get("title_cn") or "")
        ep_tag = f"EP{b_ep:04d}"
        ep_tmp = os.path.join(batch_dir, ep_tag)
        os.makedirs(ep_tmp, exist_ok=True)

        shifts_dir = os.path.join(self.repo_root, "output", "shifts")
        out_audio_dir = os.path.join(self.repo_root, "output", "audio")
        out_sub_dir = os.path.join(self.repo_root, "output", "subtitles")
        out_dm_dir = os.path.join(self.repo_root, "output", "danmaku")
        for d in (shifts_dir, out_audio_dir, out_sub_dir, out_dm_dir):
            os.makedirs(d, exist_ok=True)

        base_shift_path = os.path.join(shifts_dir, f"{ep_tag}_shift.txt")
        if not os.path.exists(base_shift_path):
            raise FileNotFoundError(f"Base shift file missing: {base_shift_path}")

        self._check_disk(ep_tag)
        remote = self.cloud.resolve_episode_remote_assets(b_ep, a_eps)
        if len(remote.a_jp_mp3) != len(a_eps) or len(remote.a_tw_mp3) != len(a_eps):
            raise FileNotFoundError(f"[{ep_tag}] Incomplete A audio assets on cloud")

        # 1. Download lightweight audio + subtitles + danmaku + REF ASS
        a_jp_local = [self.cloud.download(p, os.path.join(ep_tmp, "a_jp"), parallel=pcs_parallel) for p in remote.a_jp_mp3]
        a_tw_local = [self.cloud.download(p, os.path.join(ep_tmp, "a_tw"), parallel=pcs_parallel) for p in remote.a_tw_mp3]
        a_tw_srt_local = [self.cloud.download(p, os.path.join(ep_tmp, "a_tw"), parallel=pcs_parallel) for p in remote.a_tw_srt]
        a_tw_dm_local = [self.cloud.download(p, os.path.join(ep_tmp, "a_tw_dm"), parallel=pcs_parallel) for p in remote.a_tw_danmaku]
        a_jp_dm_local = [self.cloud.download(p, os.path.join(ep_tmp, "a_jp_dm"), parallel=pcs_parallel) for p in remote.a_jp_danmaku]
        b_ref_local = (
            self.cloud.download(remote.b_ref_ass, os.path.join(ep_tmp, "b_ref"), parallel=2)
            if remote.b_ref_ass else None
        )

        # Download B日 .m4a (with truncation safety check & MKV fallback if ever needed)
        b_jp_dir = os.path.join(ep_tmp, "b_jp")
        os.makedirs(b_jp_dir, exist_ok=True)
        b_jp_local: Optional[str] = None
        if remote.b_jp_m4a and not remote.b_jp_m4a_suspect_truncated:
            cand = self.cloud.download(remote.b_jp_m4a, b_jp_dir, parallel=pcs_parallel)
            trunc, _, _ = _is_audio_truncated(cand, ep_tmp)
            if not trunc:
                b_jp_local = cand
        if not b_jp_local:
            if not remote.b_mkv:
                raise FileNotFoundError(f"[{ep_tag}] B日 audio missing/truncated and no MKV available")
            with self._mkv_lock:
                b_jp_local = self.cloud.extract_b_m4a_from_mkv(
                    remote.b_mkv,
                    os.path.join(b_jp_dir, f"{ep_tag}_mkv_extracted.m4a"),
                    work_temp_root=os.path.join(self.work_root, "mkv_tmp"),
                    min_free_gb=self.min_free_gb,
                    pcs_parallel=pcs_parallel,
                )

        # 2. Apple Vision ANE OCR for 480P / low-cue / missing-OCR parts (cached permanently!)
        vision_srt_parts: List[str] = []
        vision_ocr_used = False
        new_vision_files: List[str] = []
        if self.enable_vision_ocr and any(_needs_vision_ocr(self.repo_root, a) for a in a_eps):
            mp4_by_idx = remote.a_tw_mp4
            all_ok = True
            for idx, a_ep in enumerate(a_eps):
                r_mp4 = mp4_by_idx[idx] if idx < len(mp4_by_idx) else None
                existed_before = os.path.exists(_vision_srt_cache_path(self.repo_root, a_ep))
                vsrt = self._ensure_vision_ocr_for_part(a_ep, r_mp4, ep_tmp, pcs_parallel)
                if vsrt:
                    vision_srt_parts.append(vsrt)
                    if not existed_before:
                        new_vision_files.append(vsrt)
                else:
                    all_ok = False
            if all_ok and len(vision_srt_parts) == len(a_eps):
                vision_ocr_used = True
            else:
                vision_srt_parts = []

        ocr_local = [
            p for a_ep in a_eps
            if (p := _find_local_ocr_ass(self.repo_root, a_ep)) is not None
        ]

        dur_b = probe_duration(b_jp_local)
        a_jp_durs = [probe_duration(p) for p in a_jp_local]
        a_tw_durs = [probe_duration(p) for p in a_tw_local]
        dur_a_jp = sum(a_jp_durs)
        dur_a_tw = sum(a_tw_durs)

        # 3. Stage 1.5 Edge Refine (Head + Tail unconstrained GCC-PHAT + backwards-jump sanitizer)
        orig_sd = parse_shift_file(base_shift_path)
        edge_res = refine_edges_a_jp_to_b_jp(a_jp_local, b_jp_local, base_shift_path)
        if (
            edge_res.head_modified
            or edge_res.tail_modified
            or edge_res.sanitized_dropped > 0
            or edge_res.fallback_ranges
        ):
            vc, tc = 0, 0
            if orig_sd.valid_ratio:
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

        # 4. Audio Apply (L1 + B日 fallback) -> L2 DSP-DP -> Tail A台↔B日 micro-adjust
        audio_out = os.path.join(out_audio_dir, f"{ep_tag}_tw.m4a")
        sub_ass_out = os.path.join(out_sub_dir, f"{ep_tag}_tw.ass")
        sub_srt_out = os.path.join(out_sub_dir, f"{ep_tag}_tw.srt")
        dm_tw_out = os.path.join(out_dm_dir, f"{ep_tag}_danmaku_tw.ass")
        dm_jp_out = os.path.join(out_dm_dir, f"{ep_tag}_danmaku_jp.ass")

        apply_res = apply_refined_audio(
            a_tw_local, base_shift_path, audio_out,
            target_duration=dur_b, speed_ratio=1.0, bitrate="192k",
            fallback_audio_path=b_jp_local, fallback_min_gap_sec=1.5,
        )
        active_shift = base_shift_path
        active_speed = 1.0
        active_method = "l1_edge"

        qa = verify_episode(
            b_ep=b_ep, a_eps=a_eps, title=title_cn,
            a_jp_paths=a_jp_local, a_tw_paths=a_tw_local,
            b_jp_path=b_jp_local, b_tw_out_path=audio_out,
            shift_file=base_shift_path,
        )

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

        # Clean stale _shift_tw.txt if active_shift is base_shift_path
        stale_tw = os.path.join(shifts_dir, f"{ep_tag}_shift_tw.txt")
        if active_shift == base_shift_path and os.path.exists(stale_tw):
            try:
                os.remove(stale_tw)
            except OSError:
                pass

        fb_ranges = list(getattr(apply_res, "fallback_ranges", []) or [])
        fb_sec = round(sum(e - s for s, e in fb_ranges), 2)

        # 5. Subtitles (v2.1: Vision ANE OCR > 720P OCR > ASR SRT, asymmetric start/end + linger)
        sub_source = "none"
        cal_stats: Dict[str, Any] = {}
        aligned_asr = None
        if a_tw_srt_local and len(a_tw_srt_local) == len(a_eps):
            aligned_asr = os.path.join(ep_tmp, f"{ep_tag}_asr_aligned.srt")
            sync_srt_parts(
                a_tw_srt_local, active_shift, aligned_asr,
                part_durations=a_tw_durs, src_duration=dur_a_tw,
                target_duration=dur_b, speed_ratio=active_speed,
            )

        if vision_srt_parts and len(vision_srt_parts) == len(a_eps):
            sub_source = "vision_ocr"
            sync_srt_parts(
                vision_srt_parts, active_shift, sub_srt_out,
                part_durations=a_tw_durs, src_duration=dur_a_tw,
                target_duration=dur_b, output_ass_path=sub_ass_out,
                speed_ratio=active_speed,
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
        elif ocr_local and len(ocr_local) == len(a_eps):
            sub_source = "ocr_ass"
            sync_ass_parts(
                ocr_local, active_shift, sub_ass_out,
                part_durations=a_tw_durs, src_duration=dur_a_tw,
                target_duration=dur_b, output_srt_path=sub_srt_out,
                scale_to_1080p=True, dedupe_ocr=True, speed_ratio=active_speed,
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
        elif aligned_asr and os.path.exists(aligned_asr):
            sub_source = "asr_srt"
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
        if a_jp_dm_local and len(a_jp_dm_local) == len(a_eps):
            sync_ass_parts(
                a_jp_dm_local, base_shift_path, dm_jp_out,
                part_durations=a_jp_durs, src_duration=dur_a_jp,
                target_duration=dur_b, scale_to_1080p=True,
                is_danmaku=True, speed_ratio=1.0,
            )

        # Build upload plan (NEVER commit copyrighted subtitles to public GitHub — back up Vision OCR .srt to private Netdisk!)
        upload_plan: List[Tuple[str, str]] = [(base_shift_path, OUT_DIR_SHIFTS)]
        if active_shift != base_shift_path and os.path.exists(active_shift):
            upload_plan.append((active_shift, OUT_DIR_SHIFTS))
        upload_plan.append((audio_out, OUT_DIR_AUDIO))
        if os.path.exists(sub_ass_out):
            upload_plan.append((sub_ass_out, OUT_DIR_SUBTITLES))
        if os.path.exists(sub_srt_out):
            upload_plan.append((sub_srt_out, OUT_DIR_SUBTITLES))
        if os.path.exists(dm_tw_out):
            upload_plan.append((dm_tw_out, OUT_DIR_DANMAKU))
        if os.path.exists(dm_jp_out):
            upload_plan.append((dm_jp_out, OUT_DIR_DANMAKU))
        for vsrt in new_vision_files:
            if os.path.exists(vsrt):
                upload_plan.append((vsrt, OUT_DIR_VISION_OCR))

        # If this episode is one of the 15 720p QA samples, keep its local/cloud 720p video in sync too!
        qa_dir = os.path.join(self.repo_root, "output", "qa_samples_720p")
        qa_mp4s = sorted(glob.glob(os.path.join(qa_dir, f"*_{ep_tag}_*_720p.mp4")))
        for mp4_p in qa_mp4s:
            _remux_720p_mp4_inplace(
                mp4_p, audio_out, sub_srt_out if os.path.exists(sub_srt_out) else None
            )
            stem = mp4_p[:-4]
            upload_plan.append((mp4_p, OUT_DIR_QA_SAMPLES))
            if os.path.exists(sub_ass_out):
                shutil.copy2(sub_ass_out, stem + ".ass")
                upload_plan.append((stem + ".ass", OUT_DIR_QA_SAMPLES))
            if os.path.exists(dm_tw_out):
                shutil.copy2(dm_tw_out, stem + ".danmaku_tw.ass")
                upload_plan.append((stem + ".danmaku_tw.ass", OUT_DIR_QA_SAMPLES))

        git_paths = [base_shift_path]
        if active_shift != base_shift_path:
            git_paths.append(active_shift)

        metrics = {
            "b_ep": b_ep,
            "tier": qa.tier,
            "method": active_method,
            "speed_ratio": round(active_speed, 6),
            "tw_med_ms": qa.tw_median_lag_ms,
            "tail_max_ms": qa.tail_max_abs_lag_ms,
            "tail_dead_s": qa.tail_dead_silence_sec,
            "fallback_sec": fb_sec,
            "sub_source": sub_source,
            "sub_cues": cal_stats.get("final_events"),
            "sub_lag_rm_ms": cal_stats.get("global_lag_removed_ms"),
            "sub_post_ms": cal_stats.get("post_calibration_median_offset_ms"),
            "vision_ocr_used": vision_ocr_used,
            "upload_plan": upload_plan,
            "git_paths": git_paths,
            "cleanup_media": [
                p for p, rd in upload_plan
                if rd not in (OUT_DIR_SHIFTS, OUT_DIR_VISION_OCR, OUT_DIR_QA_SAMPLES)
            ],
        }
        logger.info(
            "[%s] OK: Tier=%s body=%sms tail=%sms dead=%.1fs fb=%.1fs | sub=%s/%s(lag=%s,post=%s)",
            ep_tag, qa.tier, qa.tw_median_lag_ms, qa.tail_max_abs_lag_ms,
            qa.tail_dead_silence_sec, fb_sec, sub_source,
            cal_stats.get("final_events"), cal_stats.get("global_lag_removed_ms"),
            cal_stats.get("post_calibration_median_offset_ms"),
        )
        return metrics

    def run_all(self, *, batch_size: int = 6, only_eps: Optional[List[int]] = None) -> None:
        self._install_signals()
        lock_path = os.path.join(self.repo_root, "work", "phase2", "refresh_v2.lock")
        with single_instance_lock(lock_path):
            mapping_path = os.path.join(self.repo_root, "mappings", "b_to_a_mapping.json")
            self.ledger.seed_from_mapping(mapping_path, self.start_ep, self.end_ep)
            logger.info("Refresh v2.1 started for EP%d..%d | status=%s", self.start_ep, self.end_ep, self.ledger.counts())

            while not self._stop:
                if only_eps is not None:
                    with self.ledger._lock:
                        placeholders = ",".join("?" for _ in only_eps)
                        rows = self.ledger.conn.execute(
                            f"""
                            SELECT * FROM refresh_episodes
                            WHERE b_ep IN ({placeholders}) AND state IN ('pending', 'retry') AND attempts < 3
                            ORDER BY b_ep ASC
                            LIMIT ?
                            """,
                            (*only_eps, batch_size),
                        ).fetchall()
                    batch = [dict(r) for r in rows]
                else:
                    batch = self.ledger.fetch_pending_batch(batch_size=batch_size)
                if not batch:
                    break

                turbo = is_turbo_window(datetime.now().hour, self.turbo_start, self.turbo_end)
                workers = 3 if turbo else 2
                pcs_par = 6 if turbo else 2
                ep_lo, ep_hi = batch[0]["b_ep"], batch[-1]["b_ep"]
                b_tag = f"batch_{datetime.now().strftime('%Y%m%d_%H%M%S')}_EP{ep_lo:04d}-{ep_hi:04d}"
                batch_dir = os.path.join(self.work_root, "batches", b_tag)
                os.makedirs(batch_dir, exist_ok=True)
                logger.info(
                    "=== %s (%d eps, mode=%s, workers=%d, free=%.1f GiB) ===",
                    b_tag, len(batch), "turbo" if turbo else "gentle", workers, free_disk_gb(self.work_root),
                )

                results: List[Dict[str, Any]] = []
                try:
                    with ThreadPoolExecutor(max_workers=workers) as ex:
                        futs = {
                            ex.submit(self.process_episode, rec, batch_dir, pcs_parallel=pcs_par): rec
                            for rec in batch
                        }
                        for fut in as_completed(futs):
                            rec = futs[fut]
                            b_ep = int(rec["b_ep"])
                            try:
                                results.append(fut.result())
                            except DiskSpaceGuardError:
                                raise
                            except Exception as exc:
                                logger.exception("[EP%04d] FAILED: %s", b_ep, exc)
                                self.ledger.mark_failed(b_ep, str(exc))

                    if results:
                        # 1. Batch upload & ls -l verification
                        all_uploads: List[Tuple[str, str]] = []
                        all_git: List[str] = []
                        all_clean: List[str] = []
                        for r in results:
                            all_uploads.extend(r["upload_plan"])
                            all_git.extend(r["git_paths"])
                            all_clean.extend(r["cleanup_media"])

                        self.cloud.upload_batch_and_verify(
                            all_uploads, upload_workers=2 if not turbo else 3, pcs_parallel=pcs_par
                        )

                        # 2. Mark ledger done & export progress reports
                        for r in results:
                            self.ledger.mark_done(r["b_ep"], r)
                        j_rep, m_rep = self.ledger.export_reports(
                            os.path.join(self.repo_root, "output", "reports")
                        )
                        self.cloud.upload_batch_and_verify(
                            [(j_rep, OUT_DIR_REPORTS), (m_rep, OUT_DIR_REPORTS)],
                            upload_workers=1, pcs_parallel=2,
                        )
                        all_git.extend([j_rep, m_rep])

                        # 3. Git commit + push metadata & Vision OCR cache
                        ok_c, msg_c = _git_commit_metadata(
                            self.repo_root,
                            all_git,
                            f"refresh_v2({b_tag}): {len(results)} eps upgraded",
                        )
                        logger.info("Git commit: %s (%s)", ok_c, msg_c)
                        if self.git_push and ok_c:
                            ok_p, msg_p = _git_push_metadata(self.repo_root)
                            logger.info("Git push: %s (%s)", ok_p, msg_p)

                        # 4. Clean local heavy media ONLY after verified cloud upload!
                        for p in all_clean:
                            if os.path.exists(p):
                                try:
                                    os.remove(p)
                                except OSError:
                                    pass
                finally:
                    shutil.rmtree(batch_dir, ignore_errors=True)

            logger.info("Refresh v2.1 finished | final status=%s", self.ledger.counts())
            self.ledger.close()


def main() -> None:
    ap = argparse.ArgumentParser(description="EP1-800 v2.1 Rolling-Batch Refresh Engine")
    ap.add_argument("--repo-root", default="/Users/dingyi/Projects/conan-align")
    ap.add_argument("--start-ep", type=int, default=1)
    ap.add_argument("--end-ep", type=int, default=800)
    ap.add_argument("--batch-size", type=int, default=6)
    ap.add_argument("--min-free-gb", type=float, default=10.0)
    ap.add_argument("--no-vision-ocr", action="store_true")
    ap.add_argument("--no-git-push", action="store_true")
    ap.add_argument("--only", default="", help="Comma-separated B-ep list (e.g. 32,437,619,724)")
    args = ap.parse_args()

    only_eps = [int(x) for x in args.only.split(",") if x.strip()] if args.only else None
    runner = RefreshV2Runner(
        args.repo_root,
        start_ep=args.start_ep,
        end_ep=args.end_ep,
        min_free_gb=args.min_free_gb,
        enable_vision_ocr=not args.no_vision_ocr,
        git_push=not args.no_git_push,
    )
    runner.run_all(batch_size=args.batch_size, only_eps=only_eps)


if __name__ == "__main__":
    main()
