"""Phase 2 Mac mini Batch Engine CLI.

Commands:
  preflight      Verify Python 3.12, ffmpeg, free disk, BaiduPCS-Go login/quota, mapping anchor
  init           Seed SQLite WAL ledger from mappings/b_to_a_mapping.json (1..1067)
  status         Display live state-machine progress dashboard
  run            Execute rolling small batches (pending -> cleaned) with 4-step safety gate
  retry          Re-queue failed / needs_mbp / Tier B episodes back to pending or retry_or_review
  reset-ep       Reset specific episode(s) to a target state
  export-report  Export phase2_progress.json & phase2_progress.md snapshot
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

# Ensure `tools/` is importable whether installed editable or run directly
_TOOLS_DIR = str(Path(__file__).resolve().parents[2])
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

from conan_pipeline.mapping_builder import build_and_validate
from conan_pipeline.phase2.cloud_pcs import BaiduPCSClient, free_disk_gb
from conan_pipeline.phase2.engine import EngineConfig, Phase2Engine, default_repo_root
from conan_pipeline.phase2.ledger import VALID_STATES, AlreadyRunningError, Phase2Ledger


def _cmd_preflight(args: argparse.Namespace) -> int:
    repo = args.repo_root
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    py_ok = sys.version_info[:2] == (3, 12)

    ffmpeg_ok = False
    ffmpeg_ver = "missing"
    try:
        r = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True, timeout=10)
        if r.returncode == 0 and r.stdout:
            ffmpeg_ok = True
            ffmpeg_ver = r.stdout.splitlines()[0]
    except Exception:
        pass

    deps: Dict[str, bool] = {}
    for mod in ("numpy", "scipy", "cv2", "click", "sushibee"):
        try:
            __import__(mod)
            deps[mod] = True
        except ImportError:
            deps[mod] = False

    # Mapping anchor verification (AGENTS.md §2: B34 <-> A35!)
    map_path = os.path.join(repo, "mappings", "b_to_a_mapping.json")
    map_ok = False
    map_count = 0
    if os.path.exists(map_path):
        m = json.load(open(map_path, encoding="utf-8"))
        map_count = len(m)
        map_ok = (m.get("34") == [35]) and (m.get("11") == [11, 12]) and (m.get("174") == [185, 186, 187, 188])

    avail_gb = round(free_disk_gb(repo), 2)
    disk_ok = avail_gb >= args.min_free_gb

    pcs = BaiduPCSClient(pcs_bin=args.pcs_bin)
    pcs_info = pcs.preflight()

    git_repo = os.path.isdir(os.path.join(repo, ".git"))
    report = {
        "repo_root": repo,
        "python": {"version": py_ver, "ok": py_ok},
        "ffmpeg": {"version": ffmpeg_ver, "ok": ffmpeg_ok},
        "dependencies": deps,
        "mapping": {"path": map_path, "episodes": map_count, "anchor_B34_A35_ok": map_ok},
        "disk": {"free_gib": avail_gb, "min_floor_gib": args.min_free_gb, "ok": disk_ok},
        "baidupcs": pcs_info,
        "git_repo_initialized": git_repo,
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    all_ok = py_ok and ffmpeg_ok and all(deps.values()) and map_ok and disk_ok and pcs_info["ok"]
    return 0 if all_ok else 1


def _cmd_init(args: argparse.Namespace) -> int:
    repo = args.repo_root
    map_path = os.path.join(repo, "mappings", "b_to_a_mapping.json")
    titles_path = os.path.join(repo, "mappings", "episode_titles.json")
    if not os.path.exists(map_path):
        map_path, titles_path = build_and_validate(repo)

    db_path = args.db or os.path.join(repo, "work", "phase2", "ledger.db")
    with Phase2Ledger(db_path) as ledger:
        res = ledger.init_from_mapping(map_path, titles_path, start_ep=args.start, end_ep=args.end)
        summary = ledger.get_summary()
    print(json.dumps({"db_path": db_path, "init": res, "states": summary["states"]}, indent=2, ensure_ascii=False))
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    db_path = args.db or os.path.join(args.repo_root, "work", "phase2", "ledger.db")
    if not os.path.exists(db_path):
        print(f"Ledger not found at {db_path}. Run `init` first.", file=sys.stderr)
        return 1
    with Phase2Ledger(db_path) as ledger:
        summary = ledger.get_summary()
    if args.json:
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        return 0

    st = summary["states"]
    tr = summary["tiers"]
    print(f"=== Phase 2 Mac mini Ledger ({db_path}) ===")
    print(
        f"Progress : {summary['completed_or_skipped']}/{summary['total_episodes']} "
        f"({summary['completion_pct']}%) | Free Disk: {free_disk_gb(args.repo_root):.2f} GiB"
    )
    print(
        f"States   : pending={st['pending']} | downloaded={st['downloaded']} | shifted={st['shifted']} | "
        f"applied={st['applied']} | verified={st['verified']} | uploaded={st['uploaded']} | "
        f"cleaned={st['cleaned']} | retry={st['retry_or_review']} | needs_mbp={st['needs_mbp']} | "
        f"skipped_no_source={st['skipped_no_source']}"
    )
    print(f"Tiers    : Tier A={tr['A']} | Tier B={tr['B']} | Tier C={tr['C']}")
    print(f"Refiners : {summary['refinement_methods']}")
    if summary["needs_mbp"]:
        print(f"\nNeeds MBP Triage ({len(summary['needs_mbp'])}):")
        for item in summary["needs_mbp"][:20]:
            print(f"  EP{item['b_ep']:04d} A={item['a_eps']} retries={item['retry_count']} | {item['error_reason']}")
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    cfg = EngineConfig(
        repo_root=args.repo_root,
        db_path=args.db or "",
        pcs_bin=args.pcs_bin,
        batch_size=args.batch_size,
        max_parts_per_batch=args.max_parts,
        min_free_gb=args.min_free_gb,
        refinement_mode=args.refinement,
        max_retries=args.max_retries,
        sushi_timeout=args.timeout,
        audio_bitrate=args.bitrate,
        upload_extracted_m4a=args.upload_extracted_m4a,
        dry_run_upload=args.dry_run_upload,
        clean_uploaded_media=not args.keep_local_media,
        strict_git_commit=args.strict_git,
        git_push=args.git_push,
        turbo_start_hour=args.turbo_start,
        turbo_end_hour=args.turbo_end,
        turbo_download_workers=args.turbo_dl_workers,
        gentle_download_workers=args.gentle_dl_workers,
        turbo_compute_workers=args.turbo_cpu_workers,
        gentle_compute_workers=args.gentle_cpu_workers,
        turbo_upload_workers=args.turbo_up_workers,
        gentle_upload_workers=args.gentle_up_workers,
        turbo_pcs_parallel=args.turbo_pcs_parallel,
        gentle_pcs_parallel=args.gentle_pcs_parallel,
        defer_mkv_to_turbo=not args.no_defer_mkv,
        mkv_download_timeout=args.mkv_timeout,
    )
    engine = Phase2Engine(cfg)
    try:
        batches = engine.run_all(
            max_batches=args.max_batches,
            start_ep=args.start,
            end_ep=args.end,
            only_eps=args.eps,
        )
        print(json.dumps({"batches_executed": len(batches), "results": batches}, indent=2, ensure_ascii=False))
        return 0
    except AlreadyRunningError as exc:
        logging.getLogger("phase2.cli").info("Another Phase 2 instance is already running (%s) — exiting cleanly.", exc)
        return 0
    finally:
        engine.close()


def _cmd_retry(args: argparse.Namespace) -> int:
    db_path = args.db or os.path.join(args.repo_root, "work", "phase2", "ledger.db")
    with Phase2Ledger(db_path) as ledger:
        targets = ledger.list_episodes(states=("needs_mbp", "retry_or_review"))
        requeued: List[int] = []
        for r in targets:
            if args.eps and r.b_ep not in args.eps:
                continue
            ledger.transition(r.b_ep, "pending", detail="manual retry reset", retry_count=0, error_reason=None)
            requeued.append(r.b_ep)
    print(json.dumps({"requeued_count": len(requeued), "episodes": requeued}, ensure_ascii=False))
    return 0


def _cmd_reset_ep(args: argparse.Namespace) -> int:
    db_path = args.db or os.path.join(args.repo_root, "work", "phase2", "ledger.db")
    with Phase2Ledger(db_path) as ledger:
        for ep in args.eps:
            ledger.transition(ep, args.to, detail=f"manual reset -> {args.to}", retry_count=0, error_reason=None)
    print(json.dumps({"reset": args.eps, "to": args.to}, ensure_ascii=False))
    return 0


def _cmd_export_report(args: argparse.Namespace) -> int:
    db_path = args.db or os.path.join(args.repo_root, "work", "phase2", "ledger.db")
    rpt_dir = os.path.join(args.repo_root, "output", "reports")
    j_path = os.path.join(rpt_dir, "phase2_progress.json")
    m_path = os.path.join(rpt_dir, "phase2_progress.md")
    c_path = os.path.join(rpt_dir, "tier_summary.csv")
    t_path = os.path.join(rpt_dir, "tier_report.md")
    with Phase2Ledger(db_path) as ledger:
        ledger.export_progress_snapshot(j_path, m_path, tier_csv_path=c_path, tier_md_path=t_path)
    print(json.dumps({"json": j_path, "markdown": m_path, "tier_csv": c_path, "tier_md": t_path}, ensure_ascii=False))
    return 0


def main(argv: List[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    parser = argparse.ArgumentParser(
        prog="conan-phase2",
        description="Phase 2 Mac mini Zero-AI SQLite State-Machine Batch Engine",
    )
    parser.add_argument("--repo-root", default=default_repo_root())
    parser.add_argument("--db", default="", help="Override SQLite ledger path (default: <repo>/work/phase2/ledger.db)")
    parser.add_argument("--pcs-bin", default=None, help="Path to BaiduPCS-Go binary")

    sub = parser.add_subparsers(dest="cmd", required=True)

    p_pre = sub.add_parser("preflight", help="Check Python 3.12, ffmpeg, disk, BaiduPCS-Go, mapping anchor")
    p_pre.add_argument("--min-free-gb", type=float, default=8.0)

    p_init = sub.add_parser("init", help="Seed SQLite ledger from mappings/b_to_a_mapping.json")
    p_init.add_argument("--start", type=int, default=1)
    p_init.add_argument("--end", type=int, default=1067)

    p_st = sub.add_parser("status", help="Show SQLite state-machine dashboard")
    p_st.add_argument("--json", action="store_true")

    p_run = sub.add_parser("run", help="Run rolling batches end-to-end")
    p_run.add_argument("--batch-size", type=int, default=6, help="Regular episodes per rolling batch (5-10)")
    p_run.add_argument("--max-parts", type=int, default=10, help="Max A-parts per batch to keep peak <= 5 GB")
    p_run.add_argument("--max-batches", type=int, default=0, help="Stop after N batches (0 = run until finished)")
    p_run.add_argument("--start", type=int, default=None, help="Start B日 episode filter")
    p_run.add_argument("--end", type=int, default=None, help="End B日 episode filter")
    p_run.add_argument("--eps", type=int, nargs="*", default=None, help="Explicit subset of B日 episodes")
    p_run.add_argument("--refinement", choices=["none", "alg2", "alg2_then_alg1"], default="alg2")
    p_run.add_argument("--max-retries", type=int, default=3)
    p_run.add_argument("--timeout", type=int, default=900)
    p_run.add_argument("--bitrate", default="192k")
    p_run.add_argument("--min-free-gb", type=float, default=8.0)
    p_run.add_argument("--upload-extracted-m4a", action="store_true", help="Upload MKV-extracted B日 .m4a back to cloud")
    p_run.add_argument("--dry-run-upload", action="store_true", help="Do not write to Baidu Netdisk (local verification)")
    p_run.add_argument("--keep-local-media", action="store_true", help="Keep local audio/sub/dm after upload (MBP mode)")
    p_run.add_argument("--strict-git", action="store_true", help="Refuse cleanup if local git commit fails")
    p_run.add_argument("--git-push", action="store_true", help="Best-effort non-blocking git push origin HEAD after commit")
    p_run.add_argument("--turbo-start", type=int, default=4, help="Turbo high-concurrency start hour (0-23, default 4 = 04:00)")
    p_run.add_argument("--turbo-end", type=int, default=18, help="Turbo high-concurrency end hour (0-23, default 18 = 18:00)")
    p_run.add_argument("--turbo-dl-workers", type=int, default=3, help="Download workers during Turbo window")
    p_run.add_argument("--gentle-dl-workers", type=int, default=2, help="Download workers during Gentle window")
    p_run.add_argument("--turbo-cpu-workers", type=int, default=4, help="CPU compute workers during Turbo window")
    p_run.add_argument("--gentle-cpu-workers", type=int, default=4, help="CPU compute workers during Gentle window")
    p_run.add_argument("--turbo-up-workers", type=int, default=3, help="Upload directory workers during Turbo window")
    p_run.add_argument("--gentle-up-workers", type=int, default=2, help="Upload directory workers during Gentle window")
    p_run.add_argument("--turbo-pcs-parallel", type=int, default=8, help="BaiduPCS-Go -p threads during Turbo window")
    p_run.add_argument("--gentle-pcs-parallel", type=int, default=2, help="BaiduPCS-Go -p threads during Gentle window")
    p_run.add_argument("--no-defer-mkv", action="store_true", help="Do not defer heavy MKV downloads out of Gentle window")
    p_run.add_argument("--mkv-timeout", type=int, default=3600, help="Timeout (sec) for single MKV download")

    p_rt = sub.add_parser("retry", help="Re-queue needs_mbp / retry_or_review episodes")
    p_rt.add_argument("--eps", type=int, nargs="*", default=None)

    p_rs = sub.add_parser("reset-ep", help="Force-reset specific episode(s) to a given state")
    p_rs.add_argument("--eps", type=int, nargs="+", required=True)
    p_rs.add_argument("--to", choices=list(VALID_STATES), default="pending")

    sub.add_parser("export-report", help="Export phase2_progress.json & phase2_progress.md")

    args = parser.parse_args(argv)
    dispatch = {
        "preflight": _cmd_preflight,
        "init": _cmd_init,
        "status": _cmd_status,
        "run": _cmd_run,
        "retry": _cmd_retry,
        "reset-ep": _cmd_reset_ep,
        "export-report": _cmd_export_report,
    }
    return dispatch[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
