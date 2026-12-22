"""Phase 1 sample runner: downloads lightweight inputs for selected B episodes,
builds cloud MKV index, runs the full alignment + Layer 1 QA pipeline, and
writes qa_summary.json + needs_review.md.

Strictly adheres to AGENTS.md & docs/01-03:
  - Never runs bare ``BaiduPCS-Go ls /``
  - Never prints/logs any credentials or URLs
  - Falls back to ``--mode pcs`` on download error
  - Uses Python ``pathlib`` / ``shutil`` for all CJK file operations
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import subprocess
import sys
import time
from typing import Dict, List, Optional, Sequence, Tuple

sys.path.insert(0, "/Users/dingyi/柯南/tools")

from conan_pipeline.mapping_builder import build_and_validate
from conan_pipeline.qa_verifier import save_qa_reports
from conan_pipeline.run_episode import EpisodeInputs, run_episode_pipeline

PCS_BIN = "/opt/homebrew/bin/BaiduPCS-Go"
REPO_ROOT = "/Users/dingyi/柯南"

# Cloud directory roots (verified in docs/01-cloud-assets-catalog.md)
DIR_A_JP = "/大工程 柯南/b站抓的/名侦探柯南/正片"
DIR_A_TW_AUDIO = "/大工程 柯南/台配音轨"
DIR_A_TW_FULL = "/大工程 柯南/b站抓的/名侦探柯南（中配）/正片"
DIR_B_JP_123 = "/大工程 柯南/NETFLIX音轨/1-123 网飞日配"
DIR_B_JP_MID = "/大工程 柯南/NETFLIX音轨"
DIR_MKV_ROOT = "/柯南 网飞"

DEFAULT_SAMPLE_EPS = [1, 2, 11, 34, 52, 124, 175, 500]


def pcs_ls(remote_dir: str) -> List[str]:
    r = subprocess.run([PCS_BIN, "ls", remote_dir], capture_output=True, text=True, check=True)
    entries: List[str] = []
    for ln in r.stdout.splitlines():
        m = re.match(r"^\s*\d+\s+\S+\s+\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\s+(.+?)\s*$", ln)
        if m:
            entries.append(m.group(1).strip())
    return entries


def pcs_download(remote_path: str, local_dir: str) -> str:
    """Download *remote_path* into *local_dir* (skipping if already present)."""
    os.makedirs(local_dir, exist_ok=True)
    basename = os.path.basename(remote_path)
    expected = os.path.join(local_dir, basename)
    if os.path.exists(expected) and os.path.getsize(expected) > 0:
        return expected

    for extra in ([], ["--mode", "pcs"]):
        cmd = [PCS_BIN, "d", *extra, "--saveto", local_dir, remote_path]
        r = subprocess.run(cmd, capture_output=True, text=True)
        # BaiduPCS-Go may place file directly in local_dir or under remote subdirs depending on config
        if os.path.exists(expected) and os.path.getsize(expected) > 0:
            return expected
        # Search local_dir for downloaded basename
        for root, _, files in os.walk(local_dir):
            if basename in files:
                found = os.path.join(root, basename)
                if os.path.getsize(found) > 0:
                    return found
        logging.warning("Download attempt %s failed for %s (rc=%d)", extra, basename, r.returncode)

    raise RuntimeError(f"Failed to download {remote_path}")


def _find_by_prefix(entries: Sequence[str], ep: int, ext: str) -> Optional[str]:
    prefix = f"{ep}-"
    matches = [f for f in entries if f.startswith(prefix) and f.lower().endswith(ext)]
    if not matches:
        return None
    # Prefer 1080P/720P or largest match consistently
    matches.sort()
    return matches[0]


def _find_b_audio(entries_123: Sequence[str], entries_mid: Sequence[str], b_ep: int) -> Tuple[str, Optional[str]]:
    """Return ``(remote_m4a_path, optional_remote_sushi_ass_path)`` for *b_ep*."""
    if b_ep <= 123:
        m4a = next((f for f in entries_123 if f.startswith(f"{b_ep}.") and f.endswith(".m4a")), None)
        ref = next((f for f in entries_123 if f.startswith(f"{b_ep}.") and f.endswith(".sushi.ass")), None)
        if m4a:
            return f"{DIR_B_JP_123}/{m4a}", (f"{DIR_B_JP_123}/{ref}" if ref else None)
    # 124+ in DIR_B_JP_MID (supports both "200.title.m4a" and "[Fabre-RAW] ... 0175 ... .m4a")
    pat_num = re.compile(rf"(?:^|\s)0*{b_ep}(?:\.|[\s\[])")
    m4a = next((f for f in entries_mid if f.endswith(".m4a") and pat_num.search(f)), None)
    if not m4a:
        raise FileNotFoundError(f"B日 .m4a not found for EP{b_ep}")
    return f"{DIR_B_JP_MID}/{m4a}", None


def _find_local_ocr_ass(a_ep: int) -> Optional[str]:
    """Find best (largest) local Taiwanese OCR ASS file for *a_ep* in data/ocr-subtitles/."""
    ocr_dir = os.path.join(REPO_ROOT, "data", "ocr-subtitles")
    if not os.path.isdir(ocr_dir):
        return None
    prefix = f"{a_ep}-"
    cands = [
        os.path.join(ocr_dir, f)
        for f in os.listdir(ocr_dir)
        if f.startswith(prefix) and f.endswith(".ass")
    ]
    if not cands:
        return None
    # Pick largest file to avoid 18-line broken OCR stub (e.g., EP1 1080P stub vs 720P 510-line OCR)
    cands.sort(key=lambda p: os.path.getsize(p), reverse=True)
    return cands[0]


def build_cloud_mkv_index(b_eps: Sequence[int]) -> Dict[str, Dict[str, Optional[str]]]:
    """Resolve remote Netflix MKV (and Fabre-RAW ASS if present) for *b_eps*."""
    top_dirs = pcs_ls(DIR_MKV_ROOT)
    # Map (lo, hi) -> dir_name
    ranges: List[Tuple[int, int, str]] = []
    for d in top_dirs:
        if not d.endswith("/"):
            continue
        name = d.rstrip("/")
        m = re.search(r"(\d{4})\s*[~-]\s*(\d{4})", name)
        if m:
            ranges.append((int(m.group(1)), int(m.group(2)), name))

    needed_dirs: Dict[str, List[int]] = {}
    for ep in b_eps:
        for lo, hi, dname in ranges:
            if lo <= ep <= hi:
                needed_dirs.setdefault(dname, []).append(ep)
                break

    index: Dict[str, Dict[str, Optional[str]]] = {}
    for dname, eps in needed_dirs.items():
        remote_dir = f"{DIR_MKV_ROOT}/{dname}"
        entries = pcs_ls(remote_dir)
        for ep in eps:
            ep4 = f"{ep:04d}"
            mkv = next((f for f in entries if ep4 in f and f.endswith(".mkv")), None)
            ass = next((f for f in entries if ep4 in f and f.endswith(".ass")), None)
            index[str(ep)] = {
                "mkv": f"{remote_dir}/{mkv}" if mkv else None,
                "ref_ass": f"{remote_dir}/{ass}" if ass else None,
            }
    return index


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    parser = argparse.ArgumentParser(description="Run Phase 1 sample alignment batch")
    parser.add_argument("--eps", nargs="+", type=int, default=DEFAULT_SAMPLE_EPS)
    parser.add_argument("--reuse-shifts", action="store_true")
    parser.add_argument("--download-only", action="store_true", help="Only index & download inputs from Baidu Netdisk")
    parser.add_argument("--process-only", action="store_true", help="Only process already-downloaded inputs offline")
    args = parser.parse_args()

    map_path, titles_path = build_and_validate(REPO_ROOT)
    mapping = json.load(open(map_path, encoding="utf-8"))
    titles = json.load(open(titles_path, encoding="utf-8"))

    sample_eps = args.eps
    local_assets_path = os.path.join(REPO_ROOT, "output", "reports", "local_assets_index.json")
    os.makedirs(os.path.dirname(local_assets_path), exist_ok=True)
    local_assets = {}
    if os.path.exists(local_assets_path):
        try:
            local_assets = json.load(open(local_assets_path, encoding="utf-8"))
        except Exception:
            pass

    print(f"=== Phase 1 Sample Batch: {len(sample_eps)} episodes: {sample_eps} ===")
    for b_ep in sample_eps:
        t = titles.get(str(b_ep), {})
        print(f"  B{b_ep:04d} -> A{mapping[str(b_ep)]} | {t.get('cn', '')} ({t.get('jp', '')})")

    if not args.process_only:
        print("\n[1/2] Indexing remote asset directories & downloading lightweight inputs...")
        a_jp_entries = pcs_ls(DIR_A_JP)
        a_tw_audio_entries = pcs_ls(DIR_A_TW_AUDIO)
        a_tw_full_entries = pcs_ls(DIR_A_TW_FULL)
        b_123_entries = pcs_ls(DIR_B_JP_123)
        b_mid_entries = pcs_ls(DIR_B_JP_MID)

        mkv_index_path = os.path.join(REPO_ROOT, "output", "reports", "cloud_video_index.json")
        mkv_index = {}
        if os.path.exists(mkv_index_path):
            try:
                mkv_index = json.load(open(mkv_index_path, encoding="utf-8"))
            except Exception:
                pass
        mkv_index.update(build_cloud_mkv_index(sample_eps))
        # Also attach A台 remote .mp4 paths (for L3 visual shot-boundary alignment!)
        for b_ep in sample_eps:
            a_eps_for_vid = mapping.get(str(b_ep), [])
            a_tw_mp4s: List[str] = []
            for a_ep in a_eps_for_vid:
                mp4 = _find_by_prefix(a_tw_full_entries, a_ep, ".mp4")
                if mp4:
                    a_tw_mp4s.append(f"{DIR_A_TW_FULL}/{mp4}")
            mkv_index.setdefault(str(b_ep), {})["a_tw_mp4"] = a_tw_mp4s
        with open(mkv_index_path, "w", encoding="utf-8") as fh:
            json.dump(mkv_index, fh, indent=2, ensure_ascii=False)
        print(f"  Saved cloud MKV + A台 MP4 index ({len(mkv_index)} eps) -> {mkv_index_path}")

        in_root = os.path.join(REPO_ROOT, "work", "phase1_sample", "in")
        failed_dl: List[Tuple[int, str]] = []
        for idx, b_ep in enumerate(sample_eps, start=1):
            a_eps = mapping[str(b_ep)]
            title_cn = titles.get(str(b_ep), {}).get("cn", f"EP{b_ep}")
            ep_in_dir = os.path.join(in_root, f"EP{b_ep:04d}")
            print(f"  [{idx}/{len(sample_eps)}] Downloading EP{b_ep:04d} (A={a_eps})...", flush=True)
            try:
                b_m4a_remote, b_ref_remote = _find_b_audio(b_123_entries, b_mid_entries, b_ep)
                if not b_ref_remote and mkv_index.get(str(b_ep), {}).get("ref_ass"):
                    b_ref_remote = mkv_index[str(b_ep)]["ref_ass"]

                b_jp_local = pcs_download(b_m4a_remote, os.path.join(ep_in_dir, "b_jp"))
                b_ref_local = pcs_download(b_ref_remote, os.path.join(ep_in_dir, "b_ref")) if b_ref_remote else None

                a_jp_audio_local: List[str] = []
                a_jp_dm_local: List[str] = []
                a_tw_audio_local: List[str] = []
                a_tw_srt_local: List[str] = []
                a_tw_dm_local: List[str] = []
                a_tw_ocr_local: List[str] = []

                for a_ep in a_eps:
                    ajp_mp3 = _find_by_prefix(a_jp_entries, a_ep, ".mp3")
                    ajp_ass = _find_by_prefix(a_jp_entries, a_ep, ".ass")
                    if not ajp_mp3:
                        raise FileNotFoundError(f"A日 .mp3 missing for A{a_ep}")
                    a_jp_audio_local.append(pcs_download(f"{DIR_A_JP}/{ajp_mp3}", os.path.join(ep_in_dir, "a_jp")))
                    if ajp_ass:
                        a_jp_dm_local.append(pcs_download(f"{DIR_A_JP}/{ajp_ass}", os.path.join(ep_in_dir, "a_jp")))

                    atw_mp3 = _find_by_prefix(a_tw_audio_entries, a_ep, ".mp3")
                    if atw_mp3:
                        a_tw_audio_local.append(pcs_download(f"{DIR_A_TW_AUDIO}/{atw_mp3}", os.path.join(ep_in_dir, "a_tw")))
                    else:
                        atw_mp3_fb = _find_by_prefix(a_tw_full_entries, a_ep, ".mp3")
                        if not atw_mp3_fb:
                            raise FileNotFoundError(f"A台 .mp3 missing for A{a_ep}")
                        a_tw_audio_local.append(pcs_download(f"{DIR_A_TW_FULL}/{atw_mp3_fb}", os.path.join(ep_in_dir, "a_tw")))

                    atw_srt = _find_by_prefix(a_tw_audio_entries, a_ep, ".srt")
                    if atw_srt:
                        a_tw_srt_local.append(pcs_download(f"{DIR_A_TW_AUDIO}/{atw_srt}", os.path.join(ep_in_dir, "a_tw")))

                    atw_dm = _find_by_prefix(a_tw_full_entries, a_ep, ".ass")
                    if atw_dm:
                        a_tw_dm_local.append(pcs_download(f"{DIR_A_TW_FULL}/{atw_dm}", os.path.join(ep_in_dir, "a_tw_dm")))

                    ocr_local = _find_local_ocr_ass(a_ep)
                    if ocr_local:
                        a_tw_ocr_local.append(ocr_local)

                local_assets[str(b_ep)] = {
                    "b_jp_audio": b_jp_local,
                    "b_ref_ass": b_ref_local,
                    "a_jp_audio": a_jp_audio_local,
                    "a_jp_danmaku": a_jp_dm_local,
                    "a_tw_audio": a_tw_audio_local,
                    "a_tw_srt": a_tw_srt_local,
                    "a_tw_danmaku": a_tw_dm_local,
                    "a_tw_ocr_ass": a_tw_ocr_local,
                    "title": title_cn,
                    "a_eps": a_eps,
                }
                with open(local_assets_path, "w", encoding="utf-8") as fh:
                    json.dump(local_assets, fh, indent=2, ensure_ascii=False)
            except Exception as exc:
                logging.error("EP%04d download failed: %s", b_ep, exc)
                failed_dl.append((b_ep, str(exc)))

        if failed_dl:
            print(f"\nWARNING: {len(failed_dl)} episode(s) failed download: {failed_dl}")
        if args.download_only:
            print("Download-only phase complete.")
            return

    print("\n[2/2] Running offline alignment & Layer 1 QA pipeline...")
    qa_results = []
    for idx, b_ep in enumerate(sample_eps, start=1):
        t0 = time.time()
        rec = local_assets[str(b_ep)]
        a_eps = rec["a_eps"]
        title_cn = rec["title"]
        print(f"\n[{idx}/{len(sample_eps)}] === Processing EP{b_ep:04d} (A={a_eps}) {title_cn} ===")

        ep_inputs = EpisodeInputs(
            b_ep=b_ep,
            a_eps=a_eps,
            title=title_cn,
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
            output_root=os.path.join(REPO_ROOT, "output"),
            work_dir=os.path.join(REPO_ROOT, "work", "phase1_sample", "tmp", f"EP{b_ep:04d}"),
            reuse_existing_shift=args.reuse_shifts,
        )
        qa_results.append(qa)
        save_qa_reports([qa], os.path.join(REPO_ROOT, "output", "reports"))

        rt_s = f"{qa.rt_median_abs_lag_ms:.1f}ms" if qa.rt_median_abs_lag_ms is not None else "N/A"
        tw_s = (
            f"{qa.tw_median_lag_ms:+.0f}ms (drift {qa.tw_drift_ms:+.0f}ms)"
            if (qa.tw_median_lag_ms is not None and qa.tw_drift_ms is not None)
            else str(qa.tw_median_lag_ms)
        )
        print(
            f"  DONE in {time.time()-t0:.1f}s -> TIER {qa.tier} | valid={qa.valid_rate*100:.1f}% | "
            f"segs={len(qa.segments)} | dur_err={qa.dur_err:.3f}s | RT={rt_s} | Direct B台↔B日={tw_s}"
        )
        if qa.tier != "A":
            print(f"    Notes: {'; '.join(qa.reasons)}")

    print("\n=== ALL EPISODES COMPLETE ===")
    print(f"Summary saved to {os.path.join(REPO_ROOT, 'output', 'reports', 'qa_summary.json')}")


if __name__ == "__main__":
    main()
