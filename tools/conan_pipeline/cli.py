"""Clean deterministic CLI interface for Phase 1 & Phase 2 (Mac mini zero-AI batch).

Usage examples:
  # Process a single local episode
  python -m conan_pipeline.cli run-local \
    --b-ep 34 --a-eps 35 --title "山庄绷带怪人（上）" \
    --a-jp work/a35_jp.mp3 --a-tw work/a35_tw.mp3 --b-jp work/b34.m4a \
    --output-root output

  # Rebuild and validate full B->A mapping table from mappings/目录.xlsx
  python -m conan_pipeline.cli build-mapping --repo-root /Users/dingyi/柯南
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from conan_pipeline.mapping_builder import build_and_validate
from conan_pipeline.qa_verifier import save_qa_reports
from conan_pipeline.run_episode import EpisodeInputs, run_episode_pipeline


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    parser = argparse.ArgumentParser(prog="conan-pipeline")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_map = sub.add_parser("build-mapping", help="Build and validate b_to_a_mapping.json")
    p_map.add_argument("--repo-root", default="/Users/dingyi/柯南")

    p_run = sub.add_parser("run-local", help="Run deterministic alignment + QA on one local episode")
    p_run.add_argument("--b-ep", type=int, required=True)
    p_run.add_argument("--a-eps", type=int, nargs="+", required=True)
    p_run.add_argument("--title", default="")
    p_run.add_argument("--a-jp", nargs="+", required=True, help="A日 audio file(s)")
    p_run.add_argument("--a-tw", nargs="+", required=True, help="A台 audio file(s)")
    p_run.add_argument("--b-jp", required=True, help="B日 NetflixJP reference audio")
    p_run.add_argument("--ocr-ass", nargs="*", default=[], help="Local Taiwanese OCR ASS file(s)")
    p_run.add_argument("--srt", nargs="*", default=[], help="Fallback Taiwanese SRT file(s)")
    p_run.add_argument("--dm-jp", nargs="*", default=[], help="A日 Bilibili danmaku ASS file(s)")
    p_run.add_argument("--dm-tw", nargs="*", default=[], help="A台 Bilibili danmaku ASS file(s)")
    p_run.add_argument("--b-ref-ass", default=None, help="Optional Netflix reference ASS")
    p_run.add_argument("--output-root", default="/Users/dingyi/柯南/output")
    p_run.add_argument("--work-dir", default=None)
    p_run.add_argument("--bitrate", default="192k")
    p_run.add_argument("--timeout", type=int, default=900)
    p_run.add_argument("--reuse-shift", action="store_true")

    args = parser.parse_args()

    if args.cmd == "build-mapping":
        m_path, t_path = build_and_validate(args.repo_root)
        print(json.dumps({"mapping": m_path, "titles": t_path}, ensure_ascii=False))
        return

    if args.cmd == "run-local":
        ep_in = EpisodeInputs(
            b_ep=args.b_ep,
            a_eps=args.a_eps,
            title=args.title or f"EP{args.b_ep:04d}",
            a_jp_audio=args.a_jp,
            a_tw_audio=args.a_tw,
            b_jp_audio=args.b_jp,
            a_tw_ocr_ass=args.ocr_ass,
            a_tw_srt=args.srt,
            a_jp_danmaku=args.dm_jp,
            a_tw_danmaku=args.dm_tw,
            b_ref_ass=args.b_ref_ass,
        )
        qa = run_episode_pipeline(
            ep_in,
            output_root=args.output_root,
            work_dir=args.work_dir,
            timeout=args.timeout,
            audio_bitrate=args.bitrate,
            reuse_existing_shift=args.reuse_shift,
        )
        save_qa_reports([qa], os.path.join(args.output_root, "reports"))
        print(json.dumps({
            "b_ep": qa.b_ep,
            "tier": qa.tier,
            "valid_rate": qa.valid_rate,
            "dur_err": qa.dur_err,
            "rt_median_abs_lag_ms": qa.rt_median_abs_lag_ms,
            "tw_median_lag_ms": qa.tw_median_lag_ms,
            "reasons": qa.reasons,
        }, ensure_ascii=False))
        if qa.tier == "C":
            sys.exit(2)


if __name__ == "__main__":
    main()
