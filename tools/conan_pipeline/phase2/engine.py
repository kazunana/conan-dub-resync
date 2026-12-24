"""Phase 2 Zero-AI Deterministic Rolling-Batch State-Machine Engine (Mac mini ready).

Executes the exact AGENTS.md §5 & docs/02 §7 lifecycle:
  pending -> downloaded -> shifted -> applied -> verified -> uploaded -> cleaned
  (+ retry_or_review -> retry ladder -> needs_mbp; skipped_no_source)

Key invariants:
  - 100% deterministic, ZERO LLM / Antigravity / PyTorch required in default ``alg2`` mode.
  - Strict Mac mini disk protection: 5-10 ep rolling batches (<= 5 GB peak),
    concurrency=1 for MKV audio extraction with immediate ``finally:`` deletion,
    and free-disk safety floor check (default >= 8.0 GiB).
  - Automatic recovery for truncated/corrupted ``1-123`` pre-extracted ``.m4a`` files
    via MKV re-extraction (learned from EP48/52/76/100 in Phase 1).
  - Automatic L1 Sushi -> 2.8s Non-Chaining GCC-PHAT rescue (learned from EP200)
    -> L2 Zero-Regression Alg2 Pure-DSP Physical DP (+ optional Alg1 Demucs M&E).
  - 4-step anti-data-loss gate before ANY file deletion:
      1) upload --norapid -> 2) ls -l size/MD5 verify -> 3) git commit -> 4) clean.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from sushibee.core.shift_applier import apply_shift
from sushibee.core.shift_calculator import ShiftCalculator, SushiConfig
from sushibee.core.transcoder import Transcoder
from sushibee.models.config import parse_shift_file
from sushibee.utils.ffmpeg import probe_duration
from sushibee.utils.file_naming import format_shift_file

from conan_pipeline.edge_aligner import (
    refine_edges_a_jp_to_b_jp,
    refine_tail_tw_segments,
)
from conan_pipeline.qa_verifier import EpisodeQAResult, save_qa_reports, verify_episode
from conan_pipeline.refiners import (
    RefinedPlan,
    apply_refined_audio,
    refine_alg1_demucs_me,
    refine_alg2_dsp_dp,
    write_refined_shift_file,
)
from conan_pipeline.run_episode import _calculate_split_shifts, _independent_window_jp_align
from conan_pipeline.subtitle_danmaku import (
    calibrate_subtitles_deterministic,
    diff_against_reference_ass,
    sync_ass_parts,
    sync_srt_parts,
)

from conan_pipeline.phase2.cloud_pcs import (
    OUT_DIR_AUDIO,
    OUT_DIR_DANMAKU,
    OUT_DIR_REPORTS,
    OUT_DIR_SHIFTS,
    OUT_DIR_SUBTITLES,
    BaiduPCSClient,
    DiskSpaceGuardError,
    UploadVerificationError,
    dir_size_mb,
    free_disk_gb,
)
from conan_pipeline.phase2.ledger import (
    EpisodeRecord,
    Phase2Ledger,
    single_instance_lock,
)

logger = logging.getLogger("phase2.engine")


def default_repo_root() -> str:
    return str(Path(__file__).resolve().parents[3])


@dataclass(frozen=True)
class ConcurrencyProfile:
    """Resolved runtime concurrency limits for the current local clock window."""
    mode: str                 # "turbo" | "gentle"
    download_workers: int
    compute_workers: int
    upload_workers: int
    pcs_parallel: int
    defer_mkv: bool


def is_turbo_window(hour: int, start_hour: int, end_hour: int) -> bool:
    """Return True if local *hour* (0-23) falls in ``[start_hour, end_hour)`` (supports wrap-around)."""
    if start_hour == end_hour:
        return True
    if start_hour < end_hour:
        return start_hour <= hour < end_hour
    return hour >= start_hour or hour < end_hour


@dataclass
class EngineConfig:
    repo_root: str = ""
    db_path: str = ""
    work_root: str = ""
    output_root: str = ""
    pcs_bin: Optional[str] = None
    batch_size: int = 8                 # AGENTS.md §5: 5-10 eps/batch
    max_parts_per_batch: int = 10       # caps split-special peak disk <= 5 GB
    min_free_gb: float = 8.0            # safety floor on Mac mini 55 GiB SSD
    max_work_gb: float = 5.0            # AGENTS.md §5: <= 5 GB peak work budget
    refinement_mode: str = "alg2"       # "none" | "alg2" | "alg2_then_alg1"
    max_retries: int = 3                # retry ladder attempts before needs_mbp
    sushi_timeout: int = 900            # AGENTS.md §7: 900s hard timeout
    mkv_download_timeout: int = 3600    # generous timeout for 1.4-3.3 GB MKVs on modest home lines
    audio_bitrate: str = "192k"
    upload_extracted_m4a: bool = False  # optionally cache MKV-extracted .m4a back to cloud
    dry_run_upload: bool = False        # verify entire pipeline without writing cloud outputs
    clean_uploaded_media: bool = True   # delete local heavy audio/sub/dm AFTER cloud ls-l + git commit
    strict_git_commit: bool = False     # if True, refuses to clean when not in a clean git repo
    git_push: bool = False              # best-effort non-blocking git push origin HEAD after commit
    keep_plots_local: bool = True       # keep tiny ~40 KB PNG diagnostic charts locally
    # Time-windowed adaptive concurrency (default Turbo: 04:00-18:00, Gentle: 18:00-04:00)
    turbo_start_hour: int = 4
    turbo_end_hour: int = 18
    turbo_download_workers: int = 3
    gentle_download_workers: int = 2    # 2 light streams avoid 1 stalled socket starving 4 CPU cores
    turbo_compute_workers: int = 4      # utilizes Apple M4 4 P-cores
    gentle_compute_workers: int = 4     # CPU compute uses 0 internet bandwidth
    turbo_upload_workers: int = 3
    gentle_upload_workers: int = 2
    turbo_pcs_parallel: int = 8
    gentle_pcs_parallel: int = 2
    defer_mkv_to_turbo: bool = True     # during Gentle hours, finish ~85MB regular eps before pulling 1.4-3.3GB MKVs

    def __post_init__(self) -> None:
        if not self.repo_root:
            self.repo_root = default_repo_root()
        if not self.work_root:
            self.work_root = os.path.join(self.repo_root, "work", "phase2")
        if not self.db_path:
            self.db_path = os.path.join(self.work_root, "ledger.db")
        if not self.output_root:
            self.output_root = os.path.join(self.repo_root, "output")


def _sync_score_ms(qa: EpisodeQAResult) -> float:
    if qa.tw_median_abs_lag_ms is None:
        return 9999.0
    s = float(qa.tw_median_abs_lag_ms)
    if qa.tw_p90_abs_lag_ms is not None:
        s += 0.30 * float(qa.tw_p90_abs_lag_ms)
    if qa.tw_drift_ms is not None:
        s += 0.25 * abs(float(qa.tw_drift_ms))
    return round(s, 2)


def _find_local_ocr_ass(repo_root: str, a_ep: int) -> Optional[str]:
    """Find best (largest) local Taiwanese OCR ASS file for *a_ep* in data/ocr-subtitles/."""
    ocr_dir = os.path.join(repo_root, "data", "ocr-subtitles")
    if not os.path.isdir(ocr_dir):
        return None
    prefix = f"{a_ep}-"
    cands = [
        os.path.join(ocr_dir, fn)
        for fn in os.listdir(ocr_dir)
        if fn.startswith(prefix) and fn.endswith(".ass")
    ]
    if not cands:
        return None
    cands.sort(key=lambda p: os.path.getsize(p), reverse=True)
    return cands[0]


def _is_audio_truncated(audio_path: str, work_dir: str) -> Tuple[bool, float, float]:
    """Verify decoded WAV duration >= 85% of container header duration (catches EP48/52/76/100!)."""
    header_dur = probe_duration(audio_path)
    tc = Transcoder(cache_dir=os.path.join(work_dir, "wav_cache"), sample_rate=12000, channels=1)
    wav_res = tc.transcode(audio_path)
    decoded_dur = probe_duration(wav_res.wav_path)
    truncated = header_dur > 60.0 and decoded_dur < header_dur * 0.85
    return truncated, decoded_dur, header_dur


def _git_commit_metadata(repo_root: str, paths_to_add: Sequence[str], message: str) -> Tuple[bool, str]:
    """Commit lightweight shifts & QA reports locally if *repo_root* is a Git repo."""
    if not os.path.isdir(os.path.join(repo_root, ".git")):
        return False, "not a git repository (skipped git commit)"

    existing = [p for p in paths_to_add if p and os.path.exists(p)]
    if not existing:
        return True, "nothing to add"

    try:
        subprocess.run(["git", "-C", repo_root, "add", "--", *existing], check=True, capture_output=True, text=True)
        # Check if anything is actually staged
        diff_r = subprocess.run(["git", "-C", repo_root, "diff", "--cached", "--quiet"], capture_output=True)
        if diff_r.returncode == 0:
            return True, "already up-to-date"
        c_r = subprocess.run(
            ["git", "-C", repo_root, "commit", "-m", message],
            capture_output=True,
            text=True,
        )
        if c_r.returncode == 0:
            return True, "committed"
        return False, f"git commit rc={c_r.returncode}: {(c_r.stderr or c_r.stdout)[:200]}"
    except Exception as exc:
        return False, f"git error: {exc}"


def _git_push_metadata(repo_root: str) -> Tuple[bool, str]:
    """Best-effort non-interactive ``git push origin HEAD`` (bypasses local HTTP proxy)."""
    if not os.path.isdir(os.path.join(repo_root, ".git")):
        return False, "not a git repository"
    try:
        rem = subprocess.run(
            ["git", "-C", repo_root, "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if rem.returncode != 0 or not rem.stdout.strip():
            return True, "no origin remote configured (local commits preserved)"
        env = dict(os.environ)
        env["GIT_TERMINAL_PROMPT"] = "0"
        for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "all_proxy"):
            env.pop(k, None)
        p_r = subprocess.run(
            ["git", "-C", repo_root, "-c", "http.proxy=", "-c", "https.proxy=", "push", "origin", "HEAD"],
            capture_output=True,
            text=True,
            timeout=60,
            env=env,
        )
        if p_r.returncode == 0:
            return True, "pushed"
        return False, f"git push rc={p_r.returncode}: {(p_r.stderr or p_r.stdout).strip()[:200]}"
    except Exception as exc:
        return False, f"git push error: {exc}"


class Phase2Engine:
    """Zero-AI deterministic rolling-batch execution engine for Phase 2."""

    def __init__(
        self,
        config: EngineConfig,
        *,
        ledger: Optional[Phase2Ledger] = None,
        cloud: Optional[BaiduPCSClient] = None,
    ) -> None:
        self.cfg = config
        self.ledger = ledger or Phase2Ledger(config.db_path)
        self._owns_ledger = ledger is None
        self.cloud = cloud or BaiduPCSClient(
            pcs_bin=config.pcs_bin,
            catalog_cache_path=os.path.join(config.work_root, "remote_catalog_cache.json"),
            dry_run_upload=config.dry_run_upload,
        )
        self._stop_requested = False
        self._mkv_lock = threading.Lock()
        self._report_lock = threading.Lock()

    def active_concurrency_profile(self, now_hour: Optional[int] = None) -> ConcurrencyProfile:
        """Select Turbo (04:00-18:00) or Gentle (18:00-04:00) concurrency settings dynamically."""
        hour = datetime.now().hour if now_hour is None else now_hour
        if is_turbo_window(hour, self.cfg.turbo_start_hour, self.cfg.turbo_end_hour):
            return ConcurrencyProfile(
                mode="turbo",
                download_workers=max(1, self.cfg.turbo_download_workers),
                compute_workers=max(1, self.cfg.turbo_compute_workers),
                upload_workers=max(1, self.cfg.turbo_upload_workers),
                pcs_parallel=max(1, self.cfg.turbo_pcs_parallel),
                defer_mkv=False,
            )
        return ConcurrencyProfile(
            mode="gentle",
            download_workers=max(1, self.cfg.gentle_download_workers),
            compute_workers=max(1, self.cfg.gentle_compute_workers),
            upload_workers=max(1, self.cfg.gentle_upload_workers),
            pcs_parallel=max(1, self.cfg.gentle_pcs_parallel),
            defer_mkv=bool(self.cfg.defer_mkv_to_turbo),
        )

    def close(self) -> None:
        if self._owns_ledger:
            self.ledger.close()

    def request_stop(self) -> None:
        self._stop_requested = True

    def _install_signal_handlers(self) -> None:
        def _handler(signum: int, _frame: Any) -> None:
            logger.warning("Received signal %d — will stop cleanly after current step.", signum)
            self._stop_requested = True

        try:
            signal.signal(signal.SIGINT, _handler)
            signal.signal(signal.SIGTERM, _handler)
        except ValueError:
            # Non-main thread (e.g. unit tests)
            pass

    def _ep_work_dir(self, batch_id: str, b_ep: int) -> str:
        return os.path.join(self.cfg.work_root, "batches", batch_id, f"EP{b_ep:04d}")

    def _check_disk_guard(self, stage_label: str) -> None:
        os.makedirs(self.cfg.work_root, exist_ok=True)
        avail = free_disk_gb(self.cfg.work_root)
        if avail < self.cfg.min_free_gb:
            raise DiskSpaceGuardError(
                f"[{stage_label}] Free disk {avail:.2f} GiB < floor {self.cfg.min_free_gb:.1f} GiB! Halting safely."
            )

    # ------------------------------------------------------------------
    # Step 1: pending -> downloaded
    # ------------------------------------------------------------------

    def _step_download(
        self,
        rec: EpisodeRecord,
        batch_id: str,
        *,
        pcs_parallel: int = 0,
    ) -> EpisodeRecord:
        ep_tag = f"EP{rec.b_ep:04d}"
        self._check_disk_guard(f"{ep_tag}:download")
        ep_work = self._ep_work_dir(batch_id, rec.b_ep)
        in_dir = os.path.join(ep_work, "in")
        os.makedirs(in_dir, exist_ok=True)

        remote = self.cloud.resolve_episode_remote_assets(rec.b_ep, rec.a_eps)
        if len(remote.a_jp_mp3) != len(rec.a_eps):
            raise FileNotFoundError(
                f"[{ep_tag}] Missing A日 .mp3 on cloud: found {len(remote.a_jp_mp3)}/{len(rec.a_eps)}"
            )
        if len(remote.a_tw_mp3) != len(rec.a_eps):
            raise FileNotFoundError(
                f"[{ep_tag}] Missing A台 .mp3 on cloud: found {len(remote.a_tw_mp3)}/{len(rec.a_eps)}"
            )

        def _dl(remote_p: str, target_dir: str) -> str:
            try:
                return self.cloud.download(remote_p, target_dir, parallel=pcs_parallel)
            except TypeError:
                return self.cloud.download(remote_p, target_dir)

        # Download B日 .m4a or extract directly from Netflix MKV if missing/suspect-truncated
        b_jp_dir = os.path.join(in_dir, "b_jp")
        os.makedirs(b_jp_dir, exist_ok=True)
        b_jp_local: Optional[str] = None
        source_mode = "preextracted_m4a"
        # Reuse clean pre-extracted/cached .m4a if present and non-truncated!
        has_clean_m4a = bool(remote.b_jp_m4a) and not remote.b_jp_m4a_suspect_truncated
        must_extract = not has_clean_m4a

        if not must_extract and remote.b_jp_m4a:
            b_jp_local = _dl(remote.b_jp_m4a, b_jp_dir)
            truncated, dec_d, hdr_d = _is_audio_truncated(b_jp_local, ep_work)
            if truncated:
                logger.warning(
                    "[%s] Pre-extracted B日 .m4a truncated (decoded %.1fs vs header %.1fs) — falling back to Netflix MKV!",
                    ep_tag, dec_d, hdr_d,
                )
                must_extract = True

        if must_extract:
            if not remote.b_mkv:
                raise FileNotFoundError(f"[{ep_tag}] B日 .m4a missing/truncated AND no Netflix MKV available!")
            extracted_path = os.path.join(b_jp_dir, f"{ep_tag}_mkv_extracted.m4a")
            with self._mkv_lock:
                b_jp_local = self.cloud.extract_b_m4a_from_mkv(
                    remote.b_mkv,
                    extracted_path,
                    work_temp_root=os.path.join(self.cfg.work_root, "mkv_tmp"),
                    min_free_gb=self.cfg.min_free_gb,
                    upload_back_to_cloud=self.cfg.upload_extracted_m4a,
                    pcs_parallel=pcs_parallel,
                    download_timeout=self.cfg.mkv_download_timeout,
                )
            source_mode = "mkv_extracted"
            self.ledger.update_fields(rec.b_ep, needs_mkv_extract=True)

        assert b_jp_local is not None
        b_ref_local = (
            _dl(remote.b_ref_ass, os.path.join(in_dir, "b_ref"))
            if remote.b_ref_ass else None
        )
        a_jp_local = [_dl(p, os.path.join(in_dir, "a_jp")) for p in remote.a_jp_mp3]
        a_jp_dm_local = [_dl(p, os.path.join(in_dir, "a_jp")) for p in remote.a_jp_danmaku]
        a_tw_local = [_dl(p, os.path.join(in_dir, "a_tw")) for p in remote.a_tw_mp3]
        a_tw_srt_local = [_dl(p, os.path.join(in_dir, "a_tw")) for p in remote.a_tw_srt]
        a_tw_dm_local = [_dl(p, os.path.join(in_dir, "a_tw_dm")) for p in remote.a_tw_danmaku]
        a_tw_ocr_local = [
            p for a_ep in rec.a_eps
            if (p := _find_local_ocr_ass(self.cfg.repo_root, a_ep)) is not None
        ]

        local_manifest = {
            "b_jp_audio": b_jp_local,
            "b_ref_ass": b_ref_local,
            "a_jp_audio": a_jp_local,
            "a_jp_danmaku": a_jp_dm_local,
            "a_tw_audio": a_tw_local,
            "a_tw_srt": a_tw_srt_local,
            "a_tw_danmaku": a_tw_dm_local,
            "a_tw_ocr_ass": a_tw_ocr_local,
        }

        return self.ledger.transition(
            rec.b_ep,
            "downloaded",
            detail=f"downloaded assets (b_jp={source_mode})",
            b_jp_source_mode=source_mode,
            local_assets_json=json.dumps(local_manifest, ensure_ascii=False),
            started_at=rec.started_at or datetime.now(timezone.utc).isoformat(),
            error_reason=None,
        )

    # ------------------------------------------------------------------
    # Step 2: downloaded / retry_or_review -> shifted
    # ------------------------------------------------------------------

    def _step_shift(self, rec: EpisodeRecord, batch_id: str) -> EpisodeRecord:
        ep_tag = f"EP{rec.b_ep:04d}"
        manifest = json.loads(rec.local_assets_json or "{}")
        a_jp_audio: List[str] = manifest["a_jp_audio"]
        b_jp_audio: str = manifest["b_jp_audio"]

        ep_work = self._ep_work_dir(batch_id, rec.b_ep)
        os.makedirs(ep_work, exist_ok=True)
        shifts_dir = os.path.join(self.cfg.output_root, "shifts")
        os.makedirs(shifts_dir, exist_ok=True)
        shift_path = os.path.join(shifts_dir, f"{ep_tag}_shift.txt")

        # Deterministic Retry Ladder parameters (docs/02 §6):
        #   attempt 0: standard window=30, max_window=60
        #   attempt 1: wider window=45, max_window=90
        #   attempt 2: independent-window GCC-PHAT direct (for 1:1) or window=60, max_window=120
        attempt = rec.retry_count
        window = 30 if attempt == 0 else (45 if attempt == 1 else 60)
        max_window = 60 if attempt == 0 else (90 if attempt == 1 else 120)

        if len(a_jp_audio) > 1:
            seg_tuples, src_dur, dst_dur, valid_count, total_count = _calculate_split_shifts(
                a_jp_audio,
                b_jp_audio,
                ep_work,
                ep_tag,
                probe_interval=0.5,
                window=window,
                max_window=max_window,
                timeout=self.cfg.sushi_timeout,
            )
        else:
            transcoder = Transcoder(
                cache_dir=os.path.join(ep_work, "wav_cache"),
                sample_rate=12000,
                channels=1,
            )
            a_res, b_res = transcoder.transcode_pair(a_jp_audio, b_jp_audio, work_dir=ep_work)
            src_dur, dst_dur = a_res.duration, b_res.duration
            dur_diff = abs(src_dur - dst_dur)
            dynamic_max_lag = min(400.0, max(65.0, dur_diff + 60.0))
            eff_max_window = int(min(300, max(max_window, dur_diff + 45.0)))
            eff_window = max(window, min(90, eff_max_window // 2)) if dur_diff > max_window - 5 else window

            if attempt >= 2:
                logger.info(
                    "[%s] Retry #%d: running non-chaining independent-window GCC-PHAT directly (max_lag=±%.0fs)",
                    ep_tag, attempt, dynamic_max_lag,
                )
                seg_tuples, valid_count, total_count = _independent_window_jp_align(
                    a_res.wav_path, b_res.wav_path, max_lag_sec=dynamic_max_lag,
                )
            else:
                calc = ShiftCalculator(
                    config=SushiConfig(
                        probe_interval=0.5,
                        window=eff_window,
                        max_window=eff_max_window,
                        max_valid_shift=max(dynamic_max_lag, float(eff_max_window) + 5.0),
                        timeout=self.cfg.sushi_timeout,
                    )
                )
                s_res = calc.calculate(
                    src_wav=a_res.wav_path,
                    dst_wav=b_res.wav_path,
                    work_dir=os.path.join(ep_work, f"sushi_work_r{attempt}"),
                    src_duration=src_dur,
                    dst_duration=dst_dur,
                    episode=ep_tag,
                )
                valid_count = s_res.valid_count
                total_count = s_res.total_count
                seg_tuples = [(s[0], s[1], s[2]) for s in s_res.segments]

                # Automatic 2.8s non-chaining GCC-PHAT rescue if Sushi diverged (<20% valid)!
                v_rate = (valid_count / total_count) if total_count > 0 else 0.0
                if v_rate < 0.20 or not seg_tuples:
                    logger.warning(
                        "[%s] Sushi valid=%.1f%% — running independent-window GCC-PHAT rescue (max_lag=±%.0fs)",
                        ep_tag, v_rate * 100, dynamic_max_lag,
                    )
                    r_segs, r_v, r_tot = _independent_window_jp_align(
                        a_res.wav_path, b_res.wav_path, max_lag_sec=dynamic_max_lag,
                    )
                    if r_segs and r_tot > 0 and (r_v / r_tot) > v_rate:
                        seg_tuples, valid_count, total_count = r_segs, r_v, r_tot

        content = format_shift_file(
            segments=seg_tuples,
            episode=f"{rec.b_ep:04d}",
            src_duration=src_dur,
            dst_duration=dst_dur,
            valid_count=valid_count,
            total_count=total_count,
        )
        with open(shift_path, "w", encoding="utf-8") as fh:
            fh.write(content)

        # Stage 1.5: Dedicated Head (intro/OP) & Tail (post-ED/preview/hint) GCC-PHAT
        # refinement + backwards-jump sanitization + Netflix-only fallback gap detection
        edge_note = ""
        try:
            edge_res = refine_edges_a_jp_to_b_jp(a_jp_audio, b_jp_audio, shift_path)
            if (
                edge_res.head_modified
                or edge_res.tail_modified
                or edge_res.sanitized_dropped > 0
                or edge_res.fallback_ranges
            ):
                seg_tuples = edge_res.segments
                body_txt = format_shift_file(
                    segments=seg_tuples,
                    episode=f"{rec.b_ep:04d}",
                    src_duration=src_dur,
                    dst_duration=dst_dur,
                    valid_count=valid_count,
                    total_count=total_count,
                )
                extra_hdr = f"# edge_refine: {edge_res.summary}\n"
                if edge_res.fallback_ranges:
                    fb_str = ", ".join(f"{s:.3f}-{e:.3f}" for s, e in edge_res.fallback_ranges if e > s)
                    if fb_str:
                        extra_hdr += f"# fallback_ranges: {fb_str}\n"
                with open(shift_path, "w", encoding="utf-8") as fh:
                    fh.write(extra_hdr + body_txt)
                edge_note = f", edge=[{edge_res.summary}]"
                logger.info("[%s] Edge refine applied: %s", ep_tag, edge_res.summary)
        except Exception as exc:
            logger.warning("[%s] Edge refine skipped due to error: %s", ep_tag, exc)

        v_rate = round(valid_count / total_count, 4) if total_count > 0 else 0.0
        return self.ledger.transition(
            rec.b_ep,
            "shifted",
            detail=f"shift calculated (attempt={attempt}, segs={len(seg_tuples)}, valid={v_rate*100:.1f}%{edge_note})",
            shift_path=shift_path,
            valid_rate=v_rate,
            dur_a=round(src_dur, 3),
            dur_b=round(dst_dur, 3),
        )

    # ------------------------------------------------------------------
    # Step 3: shifted -> applied
    # ------------------------------------------------------------------

    def _apply_media_outputs(
        self,
        rec: EpisodeRecord,
        manifest: Dict[str, Any],
        active_shift_file: str,
        *,
        speed_ratio: float = 1.0,
    ) -> Dict[str, Any]:
        ep_tag = f"EP{rec.b_ep:04d}"
        dur_b = probe_duration(manifest["b_jp_audio"])
        a_jp_durs = [probe_duration(p) for p in manifest["a_jp_audio"]]
        a_tw_durs = [probe_duration(p) for p in manifest["a_tw_audio"]]
        dur_a_tw = sum(a_tw_durs)

        audio_out = os.path.join(self.cfg.output_root, "audio", f"{ep_tag}_tw.m4a")
        sub_ass_out = os.path.join(self.cfg.output_root, "subtitles", f"{ep_tag}_tw.ass")
        sub_srt_out = os.path.join(self.cfg.output_root, "subtitles", f"{ep_tag}_tw.srt")
        dm_tw_out = os.path.join(self.cfg.output_root, "danmaku", f"{ep_tag}_danmaku_tw.ass")
        dm_jp_out = os.path.join(self.cfg.output_root, "danmaku", f"{ep_tag}_danmaku_jp.ass")
        for p in (audio_out, sub_ass_out, dm_tw_out):
            os.makedirs(os.path.dirname(p), exist_ok=True)

        # 1. Audio (single high-quality AAC encode, optional atempo + B日 fallback fill for missing gaps)
        apply_res = apply_refined_audio(
            manifest["a_tw_audio"],
            active_shift_file,
            audio_out,
            target_duration=dur_b,
            speed_ratio=speed_ratio,
            bitrate=self.cfg.audio_bitrate,
            fallback_audio_path=manifest.get("b_jp_audio"),
            fallback_min_gap_sec=1.5,
        )
        fb_ranges = list(getattr(apply_res, "fallback_ranges", []) or [])

        # 2. Taiwanese Subtitles (OCR ASS preferred + deterministic lag calibration / ASR dropout rescue / REF fallback splicing)
        sub_stats_dict = None
        actual_sub_ass = None
        actual_sub_srt = None
        ocr_list = manifest.get("a_tw_ocr_ass") or []
        srt_list = manifest.get("a_tw_srt") or []
        b_ref_ass = manifest.get("b_ref_ass")

        if ocr_list and len(ocr_list) == len(rec.a_eps):
            st = sync_ass_parts(
                ocr_list,
                active_shift_file,
                sub_ass_out,
                part_durations=a_tw_durs,
                src_duration=dur_a_tw,
                target_duration=dur_b,
                output_srt_path=sub_srt_out,
                scale_to_1080p=True,
                dedupe_ocr=True,
                speed_ratio=speed_ratio,
            )
            cal_stats = None
            with tempfile.TemporaryDirectory(prefix=f"sub_cal_{ep_tag}_") as cal_td:
                aligned_asr_srt = None
                if srt_list and len(srt_list) == len(rec.a_eps):
                    aligned_asr_srt = os.path.join(cal_td, f"{ep_tag}_asr.srt")
                    sync_srt_parts(
                        srt_list,
                        active_shift_file,
                        aligned_asr_srt,
                        part_durations=a_tw_durs,
                        src_duration=dur_a_tw,
                        target_duration=dur_b,
                        speed_ratio=speed_ratio,
                    )
                cal_stats = calibrate_subtitles_deterministic(
                    sub_ass_out,
                    sub_ass_out,
                    output_srt_path=sub_srt_out,
                    asr_aligned_srt_path=aligned_asr_srt,
                    ref_ass_path=b_ref_ass if (b_ref_ass and os.path.exists(b_ref_ass)) else None,
                    b_tw_audio_path=audio_out,
                    fallback_ranges=fb_ranges,
                    is_ocr_source=True,
                    target_duration=dur_b,
                )
            actual_sub_ass, actual_sub_srt = sub_ass_out, sub_srt_out
            sub_stats_dict = {
                "source": "ocr_ass",
                "total_in": st.total_input_events,
                "kept": cal_stats["final_events"] if cal_stats else st.kept_events,
                "calibration": cal_stats,
            }
        elif srt_list and len(srt_list) == len(rec.a_eps):
            st = sync_srt_parts(
                srt_list,
                active_shift_file,
                sub_srt_out,
                part_durations=a_tw_durs,
                src_duration=dur_a_tw,
                target_duration=dur_b,
                output_ass_path=sub_ass_out,
                speed_ratio=speed_ratio,
            )
            cal_stats = None
            if fb_ranges and b_ref_ass and os.path.exists(b_ref_ass):
                cal_stats = calibrate_subtitles_deterministic(
                    sub_ass_out,
                    sub_ass_out,
                    output_srt_path=sub_srt_out,
                    ref_ass_path=b_ref_ass,
                    fallback_ranges=fb_ranges,
                    is_ocr_source=False,
                    target_duration=dur_b,
                )
            actual_sub_ass, actual_sub_srt = sub_ass_out, sub_srt_out
            sub_stats_dict = {
                "source": "srt",
                "total_in": st.total_input_events,
                "kept": cal_stats["final_events"] if cal_stats else st.kept_events,
                "calibration": cal_stats,
            }

        if sub_stats_dict and actual_sub_ass and b_ref_ass and os.path.exists(b_ref_ass):
            sub_stats_dict["ref_diff"] = diff_against_reference_ass(actual_sub_ass, b_ref_ass)

        # 3. Danmaku: JP danmaku ALWAYS uses base A日->B日 shift; TW danmaku uses active_shift_file + speed_ratio!
        dm_stats_dict: Dict[str, Any] = {}
        actual_dm_jp = None
        actual_dm_tw = None
        base_shift = rec.shift_path or active_shift_file
        dm_jp_list = manifest.get("a_jp_danmaku") or []
        dm_tw_list = manifest.get("a_tw_danmaku") or []
        if dm_jp_list and len(dm_jp_list) == len(rec.a_eps):
            st_jp = sync_ass_parts(
                dm_jp_list,
                base_shift,
                dm_jp_out,
                part_durations=a_jp_durs,
                src_duration=sum(a_jp_durs),
                target_duration=dur_b,
                scale_to_1080p=True,
                is_danmaku=True,
                speed_ratio=1.0,
            )
            actual_dm_jp = dm_jp_out
            dm_stats_dict["jp"] = {"total_in": st_jp.total_input_events, "kept": st_jp.kept_events}

        if dm_tw_list and len(dm_tw_list) == len(rec.a_eps):
            st_tw = sync_ass_parts(
                dm_tw_list,
                active_shift_file,
                dm_tw_out,
                part_durations=a_tw_durs,
                src_duration=dur_a_tw,
                target_duration=dur_b,
                scale_to_1080p=True,
                is_danmaku=True,
                speed_ratio=speed_ratio,
            )
            actual_dm_tw = dm_tw_out
            dm_stats_dict["tw"] = {"total_in": st_tw.total_input_events, "kept": st_tw.kept_events}

        return {
            "audio_out": audio_out,
            "sub_ass_out": actual_sub_ass,
            "sub_srt_out": actual_sub_srt,
            "dm_tw_out": actual_dm_tw,
            "dm_jp_out": actual_dm_jp,
            "sub_stats": sub_stats_dict,
            "dm_stats": dm_stats_dict or None,
        }

    def _step_apply(self, rec: EpisodeRecord) -> EpisodeRecord:
        manifest = json.loads(rec.local_assets_json or "{}")
        assert rec.shift_path is not None
        out = self._apply_media_outputs(rec, manifest, rec.shift_path, speed_ratio=1.0)
        manifest["l1_sub_stats"] = out["sub_stats"]
        manifest["l1_dm_stats"] = out["dm_stats"]
        return self.ledger.transition(
            rec.b_ep,
            "applied",
            detail="applied L1 shift to audio, subtitles, danmaku",
            local_assets_json=json.dumps(manifest, ensure_ascii=False),
            audio_path=out["audio_out"],
            sub_ass_path=out["sub_ass_out"],
            sub_srt_path=out["sub_srt_out"],
            dm_tw_path=out["dm_tw_out"],
            dm_jp_path=out["dm_jp_out"],
            refinement_method="l1_baseline",
            refinement_speed_ratio=1.0,
        )

    # ------------------------------------------------------------------
    # Step 4: applied -> verified (with L2 Zero-Regression Cascade) | retry_or_review | needs_mbp
    # ------------------------------------------------------------------

    def _try_promote_plan(
        self,
        rec: EpisodeRecord,
        manifest: Dict[str, Any],
        plan: RefinedPlan,
        current_qa: EpisodeQAResult,
    ) -> Optional[Tuple[EpisodeQAResult, str]]:
        """Evaluate *plan* in a temp file and promote ONLY if strictly better than *current_qa*."""
        if not plan.applied or not plan.segments or plan.confident_count < 4:
            return None
        ep_tag = f"EP{rec.b_ep:04d}"
        dur_b = probe_duration(manifest["b_jp_audio"])
        dur_a_tw = sum(probe_duration(p) for p in manifest["a_tw_audio"])
        assert rec.shift_path is not None
        base_fb_ranges = list(parse_shift_file(rec.shift_path).fallback_ranges)
        # Also apply tail A台↔B日 cross-language micro-alignment on top of plan segments
        eff_segs, eff_fb_ranges, _ = refine_tail_tw_segments(
            manifest["a_tw_audio"],
            manifest["b_jp_audio"],
            plan.segments,
            speed_ratio=plan.speed_ratio,
            fallback_ranges=base_fb_ranges,
        )

        with tempfile.TemporaryDirectory(prefix=f"p2_eval_{ep_tag}_") as td:
            cand_shift = os.path.join(td, f"{ep_tag}_{plan.method}_shift.txt")
            cand_audio = os.path.join(td, f"{ep_tag}_{plan.method}.m4a")
            write_refined_shift_file(
                cand_shift,
                eff_segs,
                episode=f"{rec.b_ep:04d}",
                src_duration=dur_a_tw,
                dst_duration=dur_b,
                speed_ratio=plan.speed_ratio,
                method=plan.method,
                valid_count=plan.confident_count,
                total_count=len(plan.samples),
                fallback_ranges=eff_fb_ranges,
            )
            apply_refined_audio(
                manifest["a_tw_audio"],
                cand_shift,
                cand_audio,
                target_duration=dur_b,
                speed_ratio=plan.speed_ratio,
                bitrate=self.cfg.audio_bitrate,
                fallback_audio_path=manifest.get("b_jp_audio"),
                fallback_min_gap_sec=1.5,
            )
            cand_qa = verify_episode(
                b_ep=rec.b_ep,
                a_eps=rec.a_eps,
                title=rec.title_cn,
                a_jp_paths=manifest["a_jp_audio"],
                a_tw_paths=manifest["a_tw_audio"],
                b_jp_path=manifest["b_jp_audio"],
                b_tw_out_path=cand_audio,
                shift_file=rec.shift_path,
            )

        # Zero-regression safety gate
        cur_score = _sync_score_ms(current_qa)
        cand_score = _sync_score_ms(cand_qa)
        if cand_qa.dur_err > 0.5 or cand_score >= cur_score - 25.0:
            logger.info(
                "[%s] %s not promoted (cur_score=%.1fms vs cand=%.1fms, dur_err=%.3fs)",
                ep_tag, plan.method, cur_score, cand_score, cand_qa.dur_err,
            )
            return None

        # Promote: write permanent EP{B}_shift_tw.txt & re-apply media cleanly!
        tw_shift_path = os.path.join(self.cfg.output_root, "shifts", f"{ep_tag}_shift_tw.txt")
        write_refined_shift_file(
            tw_shift_path,
            eff_segs,
            episode=f"{rec.b_ep:04d}",
            src_duration=dur_a_tw,
            dst_duration=dur_b,
            speed_ratio=plan.speed_ratio,
            method=plan.method,
            valid_count=plan.confident_count,
            total_count=len(plan.samples),
            fallback_ranges=eff_fb_ranges,
        )
        out = self._apply_media_outputs(rec, manifest, tw_shift_path, speed_ratio=plan.speed_ratio)
        plot_out = (
            os.path.join(self.cfg.output_root, "reports", "plots", f"{ep_tag}_sync_qa.png")
            if self.cfg.keep_plots_local else None
        )
        final_qa = verify_episode(
            b_ep=rec.b_ep,
            a_eps=rec.a_eps,
            title=rec.title_cn,
            a_jp_paths=manifest["a_jp_audio"],
            a_tw_paths=manifest["a_tw_audio"],
            b_jp_path=manifest["b_jp_audio"],
            b_tw_out_path=out["audio_out"],
            shift_file=rec.shift_path,
            plot_output_path=plot_out,
            subtitle_stats=out["sub_stats"],
            danmaku_stats=out["dm_stats"],
            subtitle_ass=out["sub_ass_out"],
            subtitle_srt=out["sub_srt_out"],
            danmaku_tw=out["dm_tw_out"],
            danmaku_jp=out["dm_jp_out"],
        )
        final_qa.refinement_method = plan.method
        final_qa.refinement_speed_ratio = plan.speed_ratio
        final_qa.refinement_summary = plan.summary
        final_qa.l1_tw_median_lag_ms = current_qa.tw_median_lag_ms
        final_qa.l1_tw_drift_ms = current_qa.tw_drift_ms
        logger.info(
            "[%s] PROMOTED %s (atempo=%.6f): L1 %sms (Tier %s) -> FINAL %sms (Tier %s)",
            ep_tag, plan.method, plan.speed_ratio,
            current_qa.tw_median_lag_ms, current_qa.tier,
            final_qa.tw_median_lag_ms, final_qa.tier,
        )
        return final_qa, tw_shift_path

    def _step_verify(self, rec: EpisodeRecord) -> Tuple[EpisodeRecord, EpisodeQAResult]:
        ep_tag = f"EP{rec.b_ep:04d}"
        manifest = json.loads(rec.local_assets_json or "{}")
        assert rec.shift_path is not None and rec.audio_path is not None

        plot_out = (
            os.path.join(self.cfg.output_root, "reports", "plots", f"{ep_tag}_sync_qa.png")
            if self.cfg.keep_plots_local else None
        )
        qa = verify_episode(
            b_ep=rec.b_ep,
            a_eps=rec.a_eps,
            title=rec.title_cn,
            a_jp_paths=manifest["a_jp_audio"],
            a_tw_paths=manifest["a_tw_audio"],
            b_jp_path=manifest["b_jp_audio"],
            b_tw_out_path=rec.audio_path,
            shift_file=rec.shift_path,
            plot_output_path=plot_out,
            subtitle_stats=manifest.get("l1_sub_stats"),
            danmaku_stats=manifest.get("l1_dm_stats"),
            subtitle_ass=rec.sub_ass_path,
            subtitle_srt=rec.sub_srt_path,
            danmaku_tw=rec.dm_tw_path,
            danmaku_jp=rec.dm_jp_path,
        )
        qa.retry_count = rec.retry_count
        l1_med = qa.tw_median_lag_ms
        tw_shift_path: Optional[str] = None

        # L2 Zero-Regression Refinement Cascade (only on non-Tier-C episodes that benefit!)
        if qa.tier != "C" and self.cfg.refinement_mode in ("alg2", "alg2_then_alg1"):
            med_abs = float(qa.tw_median_abs_lag_ms or 0.0)
            drift_abs = abs(float(qa.tw_drift_ms or 0.0))
            needs_l2 = (qa.tier != "A") or (med_abs > 55.0) or (drift_abs > 120.0)
            if needs_l2:
                with tempfile.TemporaryDirectory(prefix=f"p2_l1bk_{ep_tag}_") as l1_td:
                    l1_audio_snap = os.path.join(l1_td, f"{ep_tag}_l1.m4a")
                    if self.cfg.refinement_mode == "alg2_then_alg1":
                        shutil.copy2(rec.audio_path, l1_audio_snap)

                    plan2 = refine_alg2_dsp_dp(
                        manifest["b_jp_audio"],
                        rec.audio_path,
                        rec.shift_path,
                        num_parts=len(manifest["a_tw_audio"]),
                    )
                    promoted2 = self._try_promote_plan(rec, manifest, plan2, qa)
                    if promoted2 is not None:
                        qa, tw_shift_path = promoted2

                    # Optional Alg 1 (Demucs M&E) fallback ONLY if Alg 2 still left lag > 80ms or Tier B
                    if self.cfg.refinement_mode == "alg2_then_alg1":
                        rem_abs = float(qa.tw_median_abs_lag_ms or 0.0)
                        if qa.tier != "A" or rem_abs > 80.0:
                            plan1 = refine_alg1_demucs_me(
                                manifest["b_jp_audio"],
                                l1_audio_snap,
                                rec.shift_path,
                                num_parts=len(manifest["a_tw_audio"]),
                            )
                            promoted1 = self._try_promote_plan(rec, manifest, plan1, qa)
                            if promoted1 is not None:
                                qa, tw_shift_path = promoted1

            # Dedicated tail A台↔B日 micro-alignment pass if preview/hint still drifts > 180ms or has dead silence
            if (qa.tail_max_abs_lag_ms is not None and qa.tail_max_abs_lag_ms > 180.0) or qa.tail_dead_silence_sec >= 2.0:
                active_sf = tw_shift_path or rec.shift_path
                sd_cur = parse_shift_file(active_sf)
                cur_spd = float(qa.refinement_speed_ratio or 1.0)
                t_segs, t_fb, n_adj = refine_tail_tw_segments(
                    manifest["a_tw_audio"],
                    manifest["b_jp_audio"],
                    [(s.start, s.end, s.shift) for s in sd_cur.segments],
                    speed_ratio=cur_spd,
                    fallback_ranges=sd_cur.fallback_ranges,
                )
                if n_adj > 0:
                    dur_b_v = probe_duration(manifest["b_jp_audio"])
                    dur_atw_v = sum(probe_duration(p) for p in manifest["a_tw_audio"])
                    tail_sf = os.path.join(self.cfg.output_root, "shifts", f"{ep_tag}_shift_tw.txt")
                    write_refined_shift_file(
                        tail_sf,
                        t_segs,
                        episode=f"{rec.b_ep:04d}",
                        src_duration=dur_atw_v,
                        dst_duration=dur_b_v,
                        speed_ratio=cur_spd,
                        method=(qa.refinement_method or "l1_baseline") + "+tail_tw",
                        fallback_ranges=t_fb,
                    )
                    out_t = self._apply_media_outputs(rec, manifest, tail_sf, speed_ratio=cur_spd)
                    qa_t = verify_episode(
                        b_ep=rec.b_ep,
                        a_eps=rec.a_eps,
                        title=rec.title_cn,
                        a_jp_paths=manifest["a_jp_audio"],
                        a_tw_paths=manifest["a_tw_audio"],
                        b_jp_path=manifest["b_jp_audio"],
                        b_tw_out_path=out_t["audio_out"],
                        shift_file=rec.shift_path,
                        plot_output_path=plot_out,
                        subtitle_stats=out_t["sub_stats"],
                        danmaku_stats=out_t["dm_stats"],
                        subtitle_ass=out_t["sub_ass_out"],
                        subtitle_srt=out_t["sub_srt_out"],
                        danmaku_tw=out_t["dm_tw_out"],
                        danmaku_jp=out_t["dm_jp_out"],
                    )
                    qa_t.refinement_method = (qa.refinement_method or "l1_baseline") + "+tail_tw"
                    qa_t.refinement_speed_ratio = cur_spd
                    qa_t.l1_tw_median_lag_ms = l1_med
                    qa = qa_t
                    tw_shift_path = tail_sf

        with self._report_lock:
            save_qa_reports([qa], os.path.join(self.cfg.output_root, "reports"))

        common_fields: Dict[str, Any] = {
            "tier": qa.tier,
            "valid_rate": qa.valid_rate,
            "dur_a": qa.dur_a,
            "dur_b": qa.dur_b,
            "dur_out": qa.dur_out,
            "dur_err": qa.dur_err,
            "rt_median_abs_lag_ms": qa.rt_median_abs_lag_ms,
            "tw_median_lag_ms": qa.tw_median_lag_ms,
            "tw_drift_ms": qa.tw_drift_ms,
            "l1_tw_median_lag_ms": l1_med,
            "tw_shift_path": tw_shift_path,
            "refinement_method": qa.refinement_method or "l1_baseline",
            "refinement_speed_ratio": qa.refinement_speed_ratio,
            "plot_path": qa.plot_path,
            "error_reason": qa.error_reason,
            "notes": "; ".join(qa.reasons),
        }

        if qa.tier in ("A", "B"):
            updated = self.ledger.transition(
                rec.b_ep,
                "verified",
                detail=f"Tier {qa.tier} (valid={qa.valid_rate*100:.1f}%, tw={qa.tw_median_lag_ms}ms, method={common_fields['refinement_method']})",
                **common_fields,
            )
            return updated, qa

        # Tier C -> retry ladder or needs_mbp
        next_retry = rec.retry_count + 1
        common_fields["retry_count"] = next_retry
        if next_retry < self.cfg.max_retries:
            updated = self.ledger.transition(
                rec.b_ep,
                "retry_or_review",
                detail=f"Tier C (retry {next_retry}/{self.cfg.max_retries}): {qa.error_reason}",
                **common_fields,
            )
        else:
            updated = self.ledger.transition(
                rec.b_ep,
                "needs_mbp",
                detail=f"Tier C exhausted {next_retry} retries: {qa.error_reason}",
                **common_fields,
            )
        return updated, qa

    # ------------------------------------------------------------------
    # Step 5 & 6: 4-Step Anti-Data-Loss Gate (verified -> uploaded -> cleaned)
    # ------------------------------------------------------------------

    def _episode_upload_plan(self, rec: EpisodeRecord) -> List[Tuple[str, str]]:
        upload_plan: List[Tuple[str, str]] = []
        if rec.shift_path and os.path.exists(rec.shift_path):
            upload_plan.append((rec.shift_path, OUT_DIR_SHIFTS))
        if rec.tw_shift_path and os.path.exists(rec.tw_shift_path):
            upload_plan.append((rec.tw_shift_path, OUT_DIR_SHIFTS))
        if rec.audio_path and os.path.exists(rec.audio_path):
            upload_plan.append((rec.audio_path, OUT_DIR_AUDIO))
        if rec.sub_ass_path and os.path.exists(rec.sub_ass_path):
            upload_plan.append((rec.sub_ass_path, OUT_DIR_SUBTITLES))
        if rec.sub_srt_path and os.path.exists(rec.sub_srt_path):
            upload_plan.append((rec.sub_srt_path, OUT_DIR_SUBTITLES))
        if rec.dm_tw_path and os.path.exists(rec.dm_tw_path):
            upload_plan.append((rec.dm_tw_path, OUT_DIR_DANMAKU))
        if rec.dm_jp_path and os.path.exists(rec.dm_jp_path):
            upload_plan.append((rec.dm_jp_path, OUT_DIR_DANMAKU))
        return upload_plan

    def _upload_episode_artifacts(self, rec: EpisodeRecord) -> EpisodeRecord:
        upload_plan = self._episode_upload_plan(rec)
        if not upload_plan:
            raise UploadVerificationError(f"EP{rec.b_ep:04d} has zero uploadable artifacts!")

        verified_map: Dict[str, int] = {}
        for local_p, remote_dir in upload_plan:
            remote_full, sz = self.cloud.upload_and_verify(local_p, remote_dir)
            verified_map[remote_full] = sz

        return self.ledger.transition(
            rec.b_ep,
            "uploaded",
            detail=f"uploaded & ls-l verified {len(verified_map)} file(s) (dry_run={self.cfg.dry_run_upload})",
            uploaded_files_json=json.dumps(verified_map, ensure_ascii=False),
            uploaded_at=datetime.now(timezone.utc).isoformat(),
        )

    def _upload_batch_verified(
        self,
        verified_recs: Sequence[EpisodeRecord],
        profile: ConcurrencyProfile,
    ) -> Tuple[List[EpisodeRecord], List[int]]:
        """Upload all verified episodes in one directory-batched pass (1 ls -l per target dir)."""
        if not verified_recs:
            return [], []

        per_ep_plans: Dict[int, Tuple[EpisodeRecord, List[Tuple[str, str]]]] = {}
        flat_items: List[Tuple[str, str]] = []
        failed_eps: List[int] = []

        for rec in verified_recs:
            plan = self._episode_upload_plan(rec)
            if not plan:
                self.ledger.update_fields(rec.b_ep, error_reason="upload_failed: zero uploadable artifacts")
                failed_eps.append(rec.b_ep)
                continue
            per_ep_plans[rec.b_ep] = (rec, plan)
            flat_items.extend(plan)

        if not flat_items:
            return [], failed_eps

        uploaded_recs: List[EpisodeRecord] = []
        try:
            verified_all = self.cloud.upload_batch_and_verify(
                flat_items,
                upload_workers=profile.upload_workers,
                pcs_parallel=profile.pcs_parallel,
            )
            for b_ep, (rec, plan) in per_ep_plans.items():
                vmap: Dict[str, int] = {}
                for lp, _rd in plan:
                    remote_full, sz = verified_all[lp]
                    vmap[remote_full] = sz
                rec_up = self.ledger.transition(
                    rec.b_ep,
                    "uploaded",
                    detail=f"batch-uploaded & ls-l verified {len(vmap)} file(s) (dry_run={self.cfg.dry_run_upload})",
                    uploaded_files_json=json.dumps(vmap, ensure_ascii=False),
                    uploaded_at=datetime.now(timezone.utc).isoformat(),
                )
                uploaded_recs.append(rec_up)
            return uploaded_recs, failed_eps
        except Exception as batch_exc:
            logger.warning(
                "Directory-batched upload hit an error (%s); isolating per-episode uploads safely...",
                batch_exc,
            )
            for b_ep, (rec, _plan) in per_ep_plans.items():
                try:
                    uploaded_recs.append(self._upload_episode_artifacts(rec))
                except Exception as exc:
                    logger.error("[EP%04d] Upload/verify failed (keeping local files safe!): %s", rec.b_ep, exc)
                    self.ledger.update_fields(rec.b_ep, error_reason=f"upload_failed: {exc}")
                    failed_eps.append(rec.b_ep)
            return uploaded_recs, failed_eps

    def _clean_episode_work_everywhere(self, b_ep: int) -> None:
        """Delete EP{b_ep:04d} work directories across ALL batch folders and prune empty parents."""
        batches_root = os.path.join(self.cfg.work_root, "batches")
        if not os.path.isdir(batches_root):
            return
        ep_tag = f"EP{b_ep:04d}"
        for bname in os.listdir(batches_root):
            bdir = os.path.join(batches_root, bname)
            if not os.path.isdir(bdir):
                continue
            ep_dir = os.path.join(bdir, ep_tag)
            if os.path.exists(ep_dir):
                shutil.rmtree(ep_dir, ignore_errors=True)
            try:
                if not os.listdir(bdir):
                    os.rmdir(bdir)
            except OSError:
                pass

    def _clean_episode_after_gates(self, rec: EpisodeRecord, batch_id: str) -> EpisodeRecord:
        """Delete batch temp inputs/WAVs (+ optional uploaded heavy media) ONLY after upload + git gates."""
        if rec.state != "uploaded" or not rec.uploaded_files_json:
            raise RuntimeError(
                f"SAFETY BLOCK: Refusing to clean EP{rec.b_ep:04d} in state={rec.state} without verified upload!"
            )

        self._clean_episode_work_everywhere(rec.b_ep)

        removed_media = 0
        if self.cfg.clean_uploaded_media and not self.cfg.dry_run_upload:
            for p in (rec.audio_path, rec.sub_ass_path, rec.sub_srt_path, rec.dm_tw_path, rec.dm_jp_path):
                if p and os.path.exists(p):
                    os.remove(p)
                    removed_media += 1

        return self.ledger.transition(
            rec.b_ep,
            "cleaned",
            detail=f"cleaned work dir (removed_media={removed_media})",
            cleaned_at=datetime.now(timezone.utc).isoformat(),
        )

    # ------------------------------------------------------------------
    # Batch & Main Loop Orchestration (Pipelined Download -> Compute -> Batch Upload)
    # ------------------------------------------------------------------

    def _needs_download(self, rec: EpisodeRecord) -> bool:
        if rec.state == "pending":
            return True
        if rec.state in ("downloaded", "retry_or_review"):
            manifest = json.loads(rec.local_assets_json or "{}")
            b_jp = manifest.get("b_jp_audio")
            return not b_jp or not os.path.exists(b_jp)
        return False

    def _compute_episode(self, rec: EpisodeRecord, batch_id: str) -> EpisodeRecord:
        """CPU-bound stage (runs in compute ThreadPool): shift -> apply -> verify + L2 Alg 2."""
        if rec.state in ("downloaded", "retry_or_review"):
            rec = self._step_shift(rec, batch_id)
        if rec.state == "shifted":
            rec = self._step_apply(rec)
        if rec.state == "applied":
            rec, _ = self._step_verify(rec)
        return rec

    def _handle_episode_error(self, rec: EpisodeRecord, exc: Exception) -> None:
        ep_tag = f"EP{rec.b_ep:04d}"
        logger.exception("[%s] Unhandled processing error: %s", ep_tag, exc)
        next_retry = rec.retry_count + 1
        next_state = "retry_or_review" if next_retry < self.cfg.max_retries else "needs_mbp"
        self.ledger.transition(
            rec.b_ep,
            next_state,
            detail=f"exception (retry {next_retry}/{self.cfg.max_retries}): {exc}",
            retry_count=next_retry,
            error_reason=str(exc)[:400],
        )
        if next_state == "needs_mbp":
            self._clean_episode_work_everywhere(rec.b_ep)
            logger.info("[%s] Cleaned terminal needs_mbp temp dirs across batches to protect SSD.", ep_tag)

    def run_one_batch(
        self,
        *,
        start_ep: Optional[int] = None,
        end_ep: Optional[int] = None,
        only_eps: Optional[Sequence[int]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Claim and execute a single rolling batch end-to-end with overlapped I/O & CPU pools."""
        profile = self.active_concurrency_profile()
        batch_id, records = self.ledger.claim_next_batch(
            batch_size=self.cfg.batch_size,
            max_parts_per_batch=self.cfg.max_parts_per_batch,
            start_ep=start_ep,
            end_ep=end_ep,
            only_eps=only_eps,
            prefer_non_mkv=profile.defer_mkv,
        )
        if not batch_id or not records:
            return None

        ep_nums = [r.b_ep for r in records]
        logger.info(
            "=== Starting %s (%d eps: %s) [mode=%s dl=%d cpu=%d up=%d pcs_p=%d defer_mkv=%s] ===",
            batch_id, len(records), ep_nums,
            profile.mode, profile.download_workers, profile.compute_workers,
            profile.upload_workers, profile.pcs_parallel, profile.defer_mkv,
        )
        batch_dir = os.path.join(self.cfg.work_root, "batches", batch_id)
        peak_work_mb = 0.0
        peak_lock = threading.Lock()
        verified_in_batch: List[EpisodeRecord] = []
        uploaded_in_batch: List[EpisodeRecord] = []
        failed_in_batch: List[int] = []

        def _sample_peak() -> None:
            nonlocal peak_work_mb
            sz = dir_size_mb(batch_dir)
            with peak_lock:
                if sz > peak_work_mb:
                    peak_work_mb = sz

        def _classify_finished(rec: EpisodeRecord) -> None:
            if rec.state == "verified":
                verified_in_batch.append(rec)
            elif rec.state == "uploaded":
                uploaded_in_batch.append(rec)
            else:
                failed_in_batch.append(rec.b_ep)
                if rec.state == "needs_mbp":
                    self._clean_episode_work_everywhere(rec.b_ep)
                    logger.info("[EP%04d] Cleaned terminal needs_mbp temp dirs across batches to protect SSD.", rec.b_ep)

        # ---- Stage A + B Overlapped: Download Pool -> Compute Pool ----
        dl_workers = max(1, min(profile.download_workers, len(records)))
        cpu_workers = max(1, min(profile.compute_workers, len(records)))

        disk_guard_exc: Optional[DiskSpaceGuardError] = None
        dl_futures: Dict[Future[EpisodeRecord], EpisodeRecord] = {}
        cpu_futures: Dict[Future[EpisodeRecord], EpisodeRecord] = {}

        with (
            ThreadPoolExecutor(max_workers=dl_workers, thread_name_prefix="p2_dl") as dl_pool,
            ThreadPoolExecutor(max_workers=cpu_workers, thread_name_prefix="p2_cpu") as cpu_pool,
        ):
            for rec in records:
                if self._stop_requested:
                    logger.warning("Stop flag set — pausing batch %s gracefully.", batch_id)
                    break
                if rec.state in ("verified", "uploaded"):
                    _classify_finished(rec)
                elif self._needs_download(rec):
                    fut = dl_pool.submit(self._step_download, rec, batch_id, pcs_parallel=profile.pcs_parallel)
                    dl_futures[fut] = rec
                else:
                    cfut = cpu_pool.submit(self._compute_episode, rec, batch_id)
                    cpu_futures[cfut] = rec

            # As each download completes, immediately hand it off to the CPU compute pool!
            for dfut in as_completed(dl_futures):
                orig_rec = dl_futures[dfut]
                try:
                    rec_dl = dfut.result()
                    _sample_peak()
                    if self._stop_requested:
                        continue
                    cfut = cpu_pool.submit(self._compute_episode, rec_dl, batch_id)
                    cpu_futures[cfut] = rec_dl
                except DiskSpaceGuardError as exc:
                    disk_guard_exc = exc
                    self._stop_requested = True
                except Exception as exc:
                    self._handle_episode_error(orig_rec, exc)
                    failed_in_batch.append(orig_rec.b_ep)

            # Collect all compute pool completions
            for cfut in as_completed(cpu_futures):
                orig_rec = cpu_futures[cfut]
                try:
                    rec_done = cfut.result()
                    _sample_peak()
                    _classify_finished(rec_done)
                except DiskSpaceGuardError as exc:
                    disk_guard_exc = exc
                    self._stop_requested = True
                except Exception as exc:
                    self._handle_episode_error(orig_rec, exc)
                    failed_in_batch.append(orig_rec.b_ep)

        if disk_guard_exc is not None:
            raise disk_guard_exc

        # Preserve deterministic episode ordering for uploads & logs
        verified_in_batch.sort(key=lambda r: r.b_ep)
        failed_in_batch = sorted(set(failed_in_batch))

        # ---- 4-Step Anti-Data-Loss Gate for this batch ----
        # Step 1 & 2: Directory-batched upload (--norapid --policy overwrite) + single ls -l per dir
        batch_uploaded, upload_failed = self._upload_batch_verified(verified_in_batch, profile)
        uploaded_in_batch.extend(batch_uploaded)
        uploaded_in_batch.sort(key=lambda r: r.b_ep)
        if upload_failed:
            failed_in_batch = sorted(set(failed_in_batch + upload_failed))

        # Export & batch-upload QA + 3-tier review reports (1 ls -l for all 6 reports!)
        reports_dir = os.path.join(self.cfg.output_root, "reports")
        prog_json = os.path.join(reports_dir, "phase2_progress.json")
        prog_md = os.path.join(reports_dir, "phase2_progress.md")
        tier_csv = os.path.join(reports_dir, "tier_summary.csv")
        tier_md = os.path.join(reports_dir, "tier_report.md")
        self.ledger.export_progress_snapshot(
            prog_json,
            prog_md,
            tier_csv_path=tier_csv,
            tier_md_path=tier_md,
        )

        qa_json = os.path.join(reports_dir, "qa_summary.json")
        needs_md = os.path.join(reports_dir, "needs_review.md")
        report_items = [
            (rpt_p, OUT_DIR_REPORTS)
            for rpt_p in (qa_json, needs_md, prog_json, prog_md, tier_csv, tier_md)
            if os.path.exists(rpt_p)
        ]
        if report_items:
            try:
                self.cloud.upload_batch_and_verify(
                    report_items,
                    upload_workers=1,
                    pcs_parallel=profile.pcs_parallel,
                )
            except Exception as exc:
                logger.warning("Report batch upload warning: %s", exc)

        # Step 3: Git commit shifts + lightweight reports locally (+ optional non-blocking push)
        commit_paths = [qa_json, needs_md, prog_json, prog_md, tier_csv, tier_md]
        for rec in uploaded_in_batch:
            if rec.shift_path:
                commit_paths.append(rec.shift_path)
            if rec.tw_shift_path:
                commit_paths.append(rec.tw_shift_path)

        git_ok, git_msg = _git_commit_metadata(
            self.cfg.repo_root,
            commit_paths,
            f"phase2({batch_id}): {len(uploaded_in_batch)} uploaded, {len(failed_in_batch)} review",
        )
        logger.info("[%s] Git commit gate: ok=%s (%s)", batch_id, git_ok, git_msg)

        git_pushed = False
        if self.cfg.git_push and git_ok:
            push_ok, push_msg = _git_push_metadata(self.cfg.repo_root)
            git_pushed = push_ok and push_msg == "pushed"
            if push_ok:
                logger.info("[%s] Git push: %s", batch_id, push_msg)
            else:
                logger.warning("[%s] Git push warning (local commit preserved): %s", batch_id, push_msg)

        # Step 4: Clean ONLY uploaded episodes (and ONLY if git gate passes when strict!)
        cleaned_count = 0
        if git_ok or not self.cfg.strict_git_commit:
            for rec in uploaded_in_batch:
                self._clean_episode_after_gates(rec, batch_id)
                cleaned_count += 1
            if os.path.isdir(batch_dir) and not os.listdir(batch_dir):
                shutil.rmtree(batch_dir, ignore_errors=True)
        else:
            logger.error("[%s] strict_git_commit=True and git commit failed — REFUSING to clean local files!", batch_id)

        # Refresh progress & tier snapshots after cleanup
        self.ledger.export_progress_snapshot(
            prog_json,
            prog_md,
            tier_csv_path=tier_csv,
            tier_md_path=tier_md,
        )
        batch_status = "completed" if not failed_in_batch else "completed_with_warnings"
        self.ledger.finish_batch(batch_id, status=batch_status, peak_work_mb=peak_work_mb, git_committed=git_ok)

        summary = {
            "batch_id": batch_id,
            "mode": profile.mode,
            "episodes": ep_nums,
            "cleaned": cleaned_count,
            "failed_or_retry": failed_in_batch,
            "peak_work_mb": round(peak_work_mb, 1),
            "git_committed": git_ok,
            "git_pushed": git_pushed,
        }
        logger.info("=== Finished %s: %s ===", batch_id, summary)
        return summary

    def _sweep_orphan_mkv_tmp(self) -> None:
        """Delete stale MKV temp leftovers and terminal/empty batch dirs from prior runs."""
        mkv_tmp = os.path.join(self.cfg.work_root, "mkv_tmp")
        if os.path.isdir(mkv_tmp):
            leftovers = os.listdir(mkv_tmp)
            if leftovers:
                logger.warning("Sweeping %d orphaned MKV temp item(s) in %s", len(leftovers), mkv_tmp)
                shutil.rmtree(mkv_tmp, ignore_errors=True)

        # Also prune any stale batch dirs belonging to already-terminal episodes
        batches_root = os.path.join(self.cfg.work_root, "batches")
        if os.path.isdir(batches_root):
            terminal_tags = {
                f"EP{r.b_ep:04d}"
                for r in self.ledger.list_episodes(states=("cleaned", "needs_mbp", "skipped_no_source"))
            }
            for bname in os.listdir(batches_root):
                bdir = os.path.join(batches_root, bname)
                if not os.path.isdir(bdir):
                    continue
                for sub in os.listdir(bdir):
                    if sub in terminal_tags:
                        shutil.rmtree(os.path.join(bdir, sub), ignore_errors=True)
                try:
                    if not os.listdir(bdir):
                        os.rmdir(bdir)
                except OSError:
                    pass

    def run_all(
        self,
        *,
        max_batches: int = 0,
        start_ep: Optional[int] = None,
        end_ep: Optional[int] = None,
        only_eps: Optional[Sequence[int]] = None,
    ) -> List[Dict[str, Any]]:
        """Run rolling batches continuously under a single-instance PID lock."""
        self._install_signal_handlers()
        lock_path = os.path.join(self.cfg.work_root, "engine.lock")
        results: List[Dict[str, Any]] = []

        with single_instance_lock(lock_path):
            self._sweep_orphan_mkv_tmp()
            batches_done = 0
            while not self._stop_requested:
                if max_batches > 0 and batches_done >= max_batches:
                    logger.info("Reached --max-batches=%d limit — stopping cleanly.", max_batches)
                    break
                res = self.run_one_batch(start_ep=start_ep, end_ep=end_ep, only_eps=only_eps)
                if res is None:
                    logger.info("No remaining pending/in-flight/retry episodes — all done!")
                    break
                results.append(res)
                batches_done += 1
        return results
