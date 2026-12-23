"""Unit and real-ffmpeg integration tests for the 15-ep stratified 720p QA sample builder."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from conan_pipeline.phase2.ledger import Phase2Ledger
from conan_pipeline.phase2.qa_sample_videos import (
    count_unfinished_episodes,
    encode_720p_qa_mp4,
    select_stratified_samples,
    write_manifest_files,
)


def test_stratified_selection_spreads_10_tier_a_and_5_tier_b_evenly(tmp_path):
    db_path = str(tmp_path / "ledger.db")
    mapping = {str(ep): [ep] for ep in range(1, 801)}
    mp = tmp_path / "map.json"
    mp.write_text(json.dumps(mapping), encoding="utf-8")

    tier_b_eps = [10, 15, 22, 49, 134, 151, 177, 200, 228, 437, 489, 602, 642, 724]
    with Phase2Ledger(db_path) as ledger:
        ledger.init_from_mapping(str(mp), start_ep=1, end_ep=800)
        for ep in range(1, 801):
            t = "B" if ep in tier_b_eps else "A"
            ledger.transition(ep, "cleaned", tier=t, valid_rate=0.95, tw_median_lag_ms=12.0)

    assert count_unfinished_episodes(db_path, 1, 800) == 0

    picked = select_stratified_samples(db_path, start_ep=1, end_ep=800, n_tier_a=10, n_tier_b=5, seed=42)
    a_eps = [r["b_ep"] for r in picked if r["tier"] == "A"]
    b_eps = [r["b_ep"] for r in picked if r["tier"] == "B"]
    assert len(a_eps) == 10 and len(set(a_eps)) == 10
    assert len(b_eps) == 5 and len(set(b_eps)) == 5

    # Every 80-episode stratum [1..80], [81..160], ..., [721..800] must have exactly 1 Tier A pick!
    for i, ep in enumerate(a_eps):
        lo = 1 + i * 80
        hi = 80 + i * 80
        assert lo <= ep <= hi, f"Tier A pick {ep} outside stratum [{lo}, {hi}]"

    # Tier B picks must span early through late episode eras (not clumped)
    assert b_eps[0] <= 152 and b_eps[-1] >= 580


def test_encode_720p_qa_mp4_dual_audio_and_soft_srt_real_ffmpeg(tmp_path):
    """Real ffmpeg test: 1080p MKV + aligned TW audio + SRT -> compact 720p dual-audio faststart MP4."""
    mkv = str(tmp_path / "src_1080p.mkv")
    tw_m4a = str(tmp_path / "EP0001_tw.m4a")
    srt = str(tmp_path / "EP0001_tw.srt")
    out_mp4 = str(tmp_path / "TierA_EP0001_test_720p.mp4")

    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=24:duration=4",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
            "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
            "-metadata:s:a:0", "language=jpn",
            mkv,
        ],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "sine=frequency=880:duration=4",
            "-c:a", "aac", "-b:a", "192k",
            tw_m4a,
        ],
        check=True,
        capture_output=True,
    )
    Path(srt).write_text("1\n00:00:00,500 --> 00:00:03,500\n真相只有一个！\n", encoding="utf-8")

    enc = encode_720p_qa_mp4(
        video_mkv=mkv,
        tw_audio_path=tw_m4a,
        output_mp4=out_mp4,
        tw_srt_path=srt,
        preset="ultrafast",
    )
    assert os.path.exists(out_mp4) and enc["size_bytes"] > 0 and enc["has_soft_srt"] is True
    assert abs(enc["duration_sec"] - 4.0) < 0.5

    # Inspect streams via ffprobe: 1280x720 video, 2 AAC audio (chi default, jpn ref), 1 mov_text subtitle
    pr = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-of", "json", out_mp4],
        check=True,
        capture_output=True,
        text=True,
    )
    streams = json.loads(pr.stdout)["streams"]
    v_streams = [s for s in streams if s["codec_type"] == "video"]
    a_streams = [s for s in streams if s["codec_type"] == "audio"]
    s_streams = [s for s in streams if s["codec_type"] == "subtitle"]
    assert len(v_streams) == 1 and v_streams[0]["height"] == 720
    assert len(a_streams) == 2
    assert a_streams[0]["tags"].get("language") == "chi" and a_streams[0]["disposition"].get("default") == 1
    assert a_streams[1]["tags"].get("language") == "jpn" and a_streams[1]["disposition"].get("default") == 0
    assert len(s_streams) == 1 and s_streams[0]["codec_name"] == "mov_text"

    md_p, j_p = write_manifest_files(
        [
            {
                "b_ep": 1, "a_eps": [1], "title_cn": "云霄飞车杀人事件", "tier": "A",
                "valid_rate": 0.996, "tw_median_lag_ms": -3.5, "refinement_method": "alg2_dsp_dp",
                "refinement_speed_ratio": 0.999001, "size_mb": enc["size_mb"],
                "duration_sec": enc["duration_sec"], "mp4_name": os.path.basename(out_mp4), "status": "uploaded",
            }
        ],
        local_dir=str(tmp_path),
    )
    assert "EP0001" in Path(md_p).read_text(encoding="utf-8")
    assert json.loads(Path(j_p).read_text(encoding="utf-8"))["counts"]["tier_a"] == 1
