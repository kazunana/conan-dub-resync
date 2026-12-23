"""Comprehensive tests for Phase 2 Mac mini SQLite state-machine batch engine."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from conan_pipeline.phase2.cloud_pcs import (
    BaiduPCSClient,
    RemoteEntry,
    ResolvedRemoteAssets,
    UploadVerificationError,
    file_md5,
    parse_human_size,
    parse_pcs_ls_output,
)
from conan_pipeline.phase2.engine import EngineConfig, Phase2Engine, is_turbo_window
from conan_pipeline.phase2.ledger import (
    MISSING_NETFLIX_SOURCE_EPS,
    AlreadyRunningError,
    Phase2Ledger,
    single_instance_lock,
)

REPO_ROOT = str(Path(__file__).resolve().parents[3])


# ----------------------------------------------------------------------
# 1. SQLite Ledger & Smart Batching Tests
# ----------------------------------------------------------------------

def test_ledger_init_seeding_and_idempotency(tmp_path):
    db_path = str(tmp_path / "ledger.db")
    map_path = os.path.join(REPO_ROOT, "mappings", "b_to_a_mapping.json")
    titles_path = os.path.join(REPO_ROOT, "mappings", "episode_titles.json")

    with Phase2Ledger(db_path) as ledger:
        r1 = ledger.init_from_mapping(map_path, titles_path, start_ep=1, end_ep=1067)
        assert r1["inserted"] > 1000
        assert r1["marked_no_source"] == len(MISSING_NETFLIX_SOURCE_EPS)

        # Verify anchor mappings & flags
        ep34 = ledger.get_episode(34)
        assert ep34 is not None and ep34.a_eps == [35] and ep34.state == "pending" and not ep34.needs_mkv_extract

        ep174 = ledger.get_episode(174)
        assert ep174 is not None and ep174.a_eps == [185, 186, 187, 188]

        ep220 = ledger.get_episode(220)
        assert ep220 is not None and ep220.needs_mkv_extract is True

        ep970 = ledger.get_episode(970)
        assert ep970 is not None and ep970.needs_mkv_extract is True

        for miss in MISSING_NETFLIX_SOURCE_EPS:
            rec = ledger.get_episode(miss)
            assert rec is not None and rec.state == "skipped_no_source"

        # Mutate EP1 then re-init: must preserve existing state!
        ledger.transition(1, "downloaded", detail="test")
        r2 = ledger.init_from_mapping(map_path, titles_path, start_ep=1, end_ep=1067)
        assert r2["inserted"] == 0
        assert ledger.get_episode(1).state == "downloaded"


def test_ledger_batch_claiming_mkv_concurrency_and_crash_recovery(tmp_path):
    db_path = str(tmp_path / "ledger.db")
    mapping = {
        "1": [1],
        "2": [2],
        "174": [185, 186, 187, 188],
        "219": [235],
        "220": [236],
    }
    mp = tmp_path / "map.json"
    mp.write_text(json.dumps(mapping), encoding="utf-8")

    with Phase2Ledger(db_path) as ledger:
        ledger.init_from_mapping(str(mp), start_ep=1, end_ep=300)

        # Regular batch stops before MKV-extract episode 219 and respects max_parts_per_batch=5
        bid1, recs1 = ledger.claim_next_batch(batch_size=6, max_parts_per_batch=5)
        assert bid1 is not None
        assert [r.b_ep for r in recs1] == [1, 2]  # adding 174 (4 parts) would exceed 5 parts

        # Simulate crash with EP1 in 'uploaded' and EP2 in 'cleaned'
        ledger.transition(1, "uploaded", detail="crashed before clean")
        ledger.transition(2, "cleaned", detail="done")

        # Next claim MUST resume in-flight EP1 BEFORE pulling pending EP174!
        bid_resume, recs_resume = ledger.claim_next_batch(batch_size=6)
        assert bid_resume == bid1
        assert [r.b_ep for r in recs_resume] == [1]

        # Finish EP1 and EP174
        ledger.transition(1, "cleaned", detail="cleaned")
        ledger.transition(174, "cleaned", detail="cleaned")

        # Next pending is EP219 (needs_mkv_extract=1) -> MUST claim concurrency=1!
        bid_mkv, recs_mkv = ledger.claim_next_batch(batch_size=6)
        assert bid_mkv is not None
        assert [r.b_ep for r in recs_mkv] == [219]


def test_single_instance_lock_prevents_concurrent_runs(tmp_path):
    lock_p = str(tmp_path / "engine.lock")
    with single_instance_lock(lock_p):
        with pytest.raises(AlreadyRunningError, match="already holds lock"):
            with single_instance_lock(lock_p):
                pass


# ----------------------------------------------------------------------
# 2. Hardened BaiduPCS-Go Parser & Safety Gate Tests
# ----------------------------------------------------------------------

SAMPLE_PCS_LS_LONG = """
当前目录: /大工程 柯南/NETFLIX音轨/1-123 网飞日配
----
   #        FS ID          APP ID    文件大小        创建日期             修改日期                MD5(截图请打码)                                   文件(目录)
    0   328237636773894           0  35.16MB    2026-01-17 03:16:35  2026-01-17 03:16:35  e8f2523591eb904d629522c989e7fa31  1.云霄飞车杀人事件.m4a
    1   474439585321232           0  1.77MB     2026-01-16 23:37:46  2026-01-16 23:37:46  18898db6209535caa8a3fbe4d455a66b  100.初恋情人回忆事件（上集）.m4a
    2   1040307076359528          0  959.73KB   2026-01-16 23:37:46  2026-01-16 23:37:46  3f4508b2f376e36f5670904e8a169cf0  100.初恋情人回忆事件（上集）.m4a.sushi.ass
    3   632720064102977           0  -          2026-01-17 05:59:03  2026-01-17 06:33:12                                    [Erai-raws] Detective Conan - 0001 ~ 0123 [1080p][Multiple Subtitle]/
    4   299177090497666           0  -          2026-01-17 06:40:26  2026-01-17 06:48:59                                    [Fabre-RAW] Detective Conan Remastered 0219-0262 [NetflixJP] [1080p]/
"""


def test_parse_pcs_ls_long_and_bare_root_forbidden():
    entries = parse_pcs_ls_output(SAMPLE_PCS_LS_LONG)
    assert len(entries) == 5
    assert entries[0].name == "1.云霄飞车杀人事件.m4a"
    assert entries[0].md5 == "e8f2523591eb904d629522c989e7fa31"
    assert abs(entries[0].size_bytes - parse_human_size("35.16MB")) <= 1
    assert entries[1].name == "100.初恋情人回忆事件（上集）.m4a"
    assert entries[1].size_bytes < 2 * 1024 * 1024
    # Directory rows with blank MD5 column (actual BaiduPCS-Go v4.0.2-dev format!)
    assert entries[3].is_dir is True and entries[3].md5 is None
    assert entries[3].name == "[Erai-raws] Detective Conan - 0001 ~ 0123 [1080p][Multiple Subtitle]"
    assert entries[4].is_dir is True and entries[4].name.endswith("0219-0262 [NetflixJP] [1080p]")

    client = BaiduPCSClient(dry_run_upload=True)
    with pytest.raises(ValueError, match="FORBIDS bare"):
        client.ls_detailed("/")


def test_upload_and_verify_checks_norapid_size_and_md5(tmp_path):
    sample = tmp_path / "EP0001_shift.txt"
    sample.write_text("0.000 100.000 -0.500\n", encoding="utf-8")
    good_md5 = file_md5(str(sample))
    sz = sample.stat().st_size

    client = BaiduPCSClient(pcs_bin="/bin/echo", dry_run_upload=False)
    calls: List[List[str]] = []

    def fake_run_pcs(args, *, check=True, timeout=None):
        calls.append(list(args))
        r = MagicMock()
        r.returncode = 0
        r.stdout = ""
        return r

    client._run_pcs = fake_run_pcs  # type: ignore[method-assign]

    # Case 1: exact size & MD5 match -> PASS + verified --norapid & --policy overwrite flags!
    client.ls_detailed = lambda _d: [RemoteEntry("EP0001_shift.txt", sz, f"{sz}B", good_md5, False)]  # type: ignore[method-assign]
    remote_p, ret_sz = client.upload_and_verify(str(sample), "/大工程 柯南/输出偏移值")
    assert remote_p == "/大工程 柯南/输出偏移值/EP0001_shift.txt"
    assert ret_sz == sz
    assert any("upload" in c and "--norapid" in c and "--policy" in c and "overwrite" in c for c in calls)

    # Case 2: MD5 mismatch on <4MB file -> MUST raise UploadVerificationError!
    client.ls_detailed = lambda _d: [RemoteEntry("EP0001_shift.txt", sz, f"{sz}B", "0" * 32, False)]  # type: ignore[method-assign]
    with pytest.raises(UploadVerificationError, match="MD5 mismatch"):
        client.upload_and_verify(str(sample), "/大工程 柯南/输出偏移值")

    # Case 3: >= 4MB multi-chunk file accepts slice-MD5 when size matches!
    big_f = tmp_path / "EP0001_tw.m4a"
    big_f.write_bytes(b"\x00" * (4 * 1024 * 1024 + 1024))
    big_sz = big_f.stat().st_size
    client.ls_detailed = lambda _d: [RemoteEntry("EP0001_tw.m4a", big_sz, "4.00MB", "a" * 32, False)]  # type: ignore[method-assign]
    r_big, s_big = client.upload_and_verify(str(big_f), "/大工程 柯南/输出台配")
    assert r_big == "/大工程 柯南/输出台配/EP0001_tw.m4a" and s_big == big_sz

    # Case 4: missing from remote ls -l -> MUST raise UploadVerificationError!
    client.ls_detailed = lambda _d: []  # type: ignore[method-assign]
    with pytest.raises(UploadVerificationError, match="NOT found"):
        client.upload_and_verify(str(sample), "/大工程 柯南/输出偏移值")


# ----------------------------------------------------------------------
# 3. End-to-End Engine Lifecycle + Safety Gate + Retry Ladder Tests
# ----------------------------------------------------------------------

def _make_synthetic_audio(path: str, dur: float = 12.0, freq: int = 440) -> str:
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={dur}",
            "-ar", "44100", "-ac", "2", "-c:a", "aac", "-b:a", "128k",
            path,
        ],
        check=True,
        capture_output=True,
    )
    return path


class _MockCloud(BaiduPCSClient):
    """Deterministic in-memory mock cloud pointing to local fixture files."""

    def __init__(self, fixture_dir: Path, fail_upload: bool = False) -> None:
        super().__init__(dry_run_upload=False)
        self.fixture_dir = fixture_dir
        self.fail_upload = fail_upload
        self.uploaded: List[Tuple[str, str]] = []

    def resolve_episode_remote_assets(self, b_ep: int, a_eps: Sequence[int]) -> ResolvedRemoteAssets:
        return ResolvedRemoteAssets(
            b_ep=b_ep,
            a_eps=list(a_eps),
            b_jp_m4a=f"/mock/b_{b_ep}.m4a",
            b_jp_m4a_size_bytes=35 * 1024 * 1024,
            a_jp_mp3=[f"/mock/a_jp_{a}.mp3" for a in a_eps],
            a_tw_mp3=[f"/mock/a_tw_{a}.mp3" for a in a_eps],
            a_tw_srt=[f"/mock/a_tw_{a}.srt" for a in a_eps],
        )

    def download(self, remote_path: str, local_dir: str) -> str:
        os.makedirs(local_dir, exist_ok=True)
        src = self.fixture_dir / os.path.basename(remote_path)
        dst = os.path.join(local_dir, os.path.basename(remote_path))
        shutil.copy2(src, dst)
        return dst

    def upload_and_verify(self, local_path: str, remote_dir: str) -> Tuple[str, int]:
        if self.fail_upload:
            raise UploadVerificationError("simulated cloud upload failure")
        sz = os.path.getsize(local_path)
        remote_full = f"{remote_dir.rstrip('/')}/{os.path.basename(local_path)}"
        self.uploaded.append((os.path.basename(local_path), remote_dir))
        return remote_full, sz


def _setup_mock_repo(tmp_path: Path) -> Tuple[Path, Path]:
    repo = tmp_path / "repo"
    (repo / "mappings").mkdir(parents=True)
    (repo / "output" / "shifts").mkdir(parents=True)
    (repo / "output" / "reports").mkdir(parents=True)
    (repo / "work" / "phase2").mkdir(parents=True)

    # Initialize real git repo so Step 3 git-commit gate is tested for real!
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@conan.local"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "ConanTest"], check=True)

    (repo / "mappings" / "b_to_a_mapping.json").write_text(json.dumps({"1": [1]}), encoding="utf-8")
    (repo / "mappings" / "episode_titles.json").write_text(
        json.dumps({"1": {"cn": "测试集", "jp": "テスト"}}), encoding="utf-8"
    )

    # Create synthetic media fixtures
    fix = tmp_path / "fixtures"
    fix.mkdir()
    _make_synthetic_audio(str(fix / "b_1.m4a"), dur=25.0, freq=440)
    # Build matching mp3 for A日 and A台
    for name in ("a_jp_1.mp3", "a_tw_1.mp3"):
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(fix / "b_1.m4a"), "-c:a", "libmp3lame", "-b:a", "128k", str(fix / name)],
            check=True,
            capture_output=True,
        )
    (fix / "a_tw_1.srt").write_text("1\n00:00:02,000 --> 00:00:04,000\n你好柯南\n", encoding="utf-8")
    return repo, fix


def test_engine_full_lifecycle_git_commit_and_cleanup(tmp_path, monkeypatch):
    """End-to-end test: pending -> downloaded -> shifted -> applied -> verified -> uploaded -> cleaned."""
    repo, fix = _setup_mock_repo(tmp_path)

    # Bypass heavy sushi.py on synthetic sine tone by returning clean 0s shift
    def fake_shift(self, rec, batch_id):
        sh = os.path.join(self.cfg.output_root, "shifts", f"EP{rec.b_ep:04d}_shift.txt")
        os.makedirs(os.path.dirname(sh), exist_ok=True)
        Path(sh).write_text(
            "# EP0001 shift values\n# src duration: 25.000s, dst duration: 25.000s\n# valid: 48/50 (96.0%)\n0.000 25.000 0.000\n",
            encoding="utf-8",
        )
        return self.ledger.transition(rec.b_ep, "shifted", shift_path=sh, valid_rate=0.96, dur_a=25.0, dur_b=25.0)

    monkeypatch.setattr(Phase2Engine, "_step_shift", fake_shift)

    cfg = EngineConfig(
        repo_root=str(repo),
        batch_size=5,
        refinement_mode="none",
        strict_git_commit=True,
        clean_uploaded_media=True,
        min_free_gb=0.1,
    )
    cloud = _MockCloud(fix, fail_upload=False)
    engine = Phase2Engine(cfg, cloud=cloud)
    try:
        engine.ledger.init_from_mapping(
            str(repo / "mappings" / "b_to_a_mapping.json"),
            str(repo / "mappings" / "episode_titles.json"),
            start_ep=1,
            end_ep=1,
        )
        res = engine.run_one_batch()
        assert res is not None
        assert res["cleaned"] == 1
        assert res["git_committed"] is True

        rec = engine.ledger.get_episode(1)
        assert rec is not None
        assert rec.state == "cleaned"
        assert rec.tier == "A"
        assert rec.uploaded_at is not None
        assert rec.cleaned_at is not None

        # Verify uploaded files included shift, audio, subtitles, reports + 3-tier review ledgers
        up_names = {u[0] for u in cloud.uploaded}
        assert "EP0001_shift.txt" in up_names
        assert "EP0001_tw.m4a" in up_names
        assert "EP0001_tw.srt" in up_names
        assert "qa_summary.json" in up_names
        assert "phase2_progress.json" in up_names
        assert "tier_summary.csv" in up_names
        assert "tier_report.md" in up_names

        # Verify Step 4 cleaned heavy media & batch work dir while KEEPING shift + reports!
        assert not os.path.exists(rec.audio_path)
        assert os.path.exists(rec.shift_path)
        assert os.path.exists(repo / "output" / "reports" / "phase2_progress.json")
        assert os.path.exists(repo / "output" / "reports" / "tier_summary.csv")
        assert os.path.exists(repo / "output" / "reports" / "tier_report.md")
        tier_md_txt = (repo / "output" / "reports" / "tier_report.md").read_text(encoding="utf-8")
        assert "Tier A" in tier_md_txt and "EP0001" in tier_md_txt

        # Verify real Git commit landed!
        log_out = subprocess.run(["git", "-C", str(repo), "log", "--oneline"], capture_output=True, text=True, check=True).stdout
        assert "phase2(batch_" in log_out
    finally:
        engine.close()


def test_engine_refuses_cleanup_when_upload_verification_fails(tmp_path, monkeypatch):
    """Anti-data-loss guarantee: failed upload MUST block cleanup and preserve local files."""
    repo, fix = _setup_mock_repo(tmp_path)

    def fake_shift(self, rec, batch_id):
        sh = os.path.join(self.cfg.output_root, "shifts", f"EP{rec.b_ep:04d}_shift.txt")
        os.makedirs(os.path.dirname(sh), exist_ok=True)
        Path(sh).write_text("# valid: 48/50 (96.0%)\n0.000 25.000 0.000\n", encoding="utf-8")
        return self.ledger.transition(rec.b_ep, "shifted", shift_path=sh, valid_rate=0.96, dur_a=25.0, dur_b=25.0)

    monkeypatch.setattr(Phase2Engine, "_step_shift", fake_shift)

    cfg = EngineConfig(repo_root=str(repo), refinement_mode="none", clean_uploaded_media=True, min_free_gb=0.1)
    cloud = _MockCloud(fix, fail_upload=True)
    engine = Phase2Engine(cfg, cloud=cloud)
    try:
        engine.ledger.init_from_mapping(str(repo / "mappings" / "b_to_a_mapping.json"), start_ep=1, end_ep=1)
        res = engine.run_one_batch()
        assert res is not None
        assert res["cleaned"] == 0
        assert 1 in res["failed_or_retry"]

        rec = engine.ledger.get_episode(1)
        assert rec is not None
        assert rec.state == "verified"  # NOT uploaded, NOT cleaned!
        assert rec.audio_path and os.path.exists(rec.audio_path)  # Local media preserved safely!
    finally:
        engine.close()


def test_engine_retry_ladder_exhaustion_routes_to_needs_mbp(tmp_path, monkeypatch):
    """Repeated Tier C / processing errors must retry up to max_retries then stop in needs_mbp."""
    repo, fix = _setup_mock_repo(tmp_path)

    def broken_shift(self, rec, batch_id):
        raise TimeoutError("simulated sushi 900s timeout")

    monkeypatch.setattr(Phase2Engine, "_step_shift", broken_shift)

    cfg = EngineConfig(repo_root=str(repo), max_retries=3, min_free_gb=0.1)
    cloud = _MockCloud(fix, fail_upload=False)
    engine = Phase2Engine(cfg, cloud=cloud)
    try:
        engine.ledger.init_from_mapping(str(repo / "mappings" / "b_to_a_mapping.json"), start_ep=1, end_ep=1)
        engine.run_all(max_batches=5)
        rec = engine.ledger.get_episode(1)
        assert rec is not None
        assert rec.state == "needs_mbp"
        assert rec.retry_count == 3
        assert "timeout" in (rec.error_reason or "")
        # Tier C / failed episode must NEVER upload audio!
        assert not any(name.endswith(".m4a") for name, _ in cloud.uploaded)
    finally:
        engine.close()


def test_time_window_profile_and_gentle_mkv_deferral(tmp_path):
    """Turbo window [04:00, 18:00) vs Gentle window [18:00, 04:00) + MKV deferral."""
    for h in (4, 9, 12, 17):
        assert is_turbo_window(h, 4, 18) is True
    for h in (0, 3, 18, 21, 23):
        assert is_turbo_window(h, 4, 18) is False
    # Wrap-around window [22:00, 06:00)
    assert is_turbo_window(23, 22, 6) is True
    assert is_turbo_window(3, 22, 6) is True
    assert is_turbo_window(12, 22, 6) is False

    cfg = EngineConfig(repo_root=str(tmp_path), turbo_start_hour=4, turbo_end_hour=18)
    eng = Phase2Engine(cfg, ledger=Phase2Ledger(str(tmp_path / "l.db")), cloud=BaiduPCSClient(dry_run_upload=True))
    try:
        turbo_p = eng.active_concurrency_profile(now_hour=10)
        gentle_p = eng.active_concurrency_profile(now_hour=21)
        assert turbo_p.mode == "turbo" and turbo_p.compute_workers == 4 and turbo_p.download_workers == 3 and turbo_p.pcs_parallel == 8 and not turbo_p.defer_mkv
        assert gentle_p.mode == "gentle" and gentle_p.download_workers == 2 and gentle_p.compute_workers == 4 and gentle_p.pcs_parallel == 2 and gentle_p.defer_mkv
    finally:
        eng.close()

    # Verify ledger prefers non-MKV episodes when prefer_non_mkv=True, then falls back to MKV
    db_path = str(tmp_path / "defer.db")
    mp = tmp_path / "map.json"
    mp.write_text(json.dumps({"49": [50], "219": [235], "403": [437], "404": [438]}), encoding="utf-8")
    with Phase2Ledger(db_path) as ledger:
        ledger.init_from_mapping(str(mp), start_ep=1, end_ep=500)
        # EP49 and EP219 are auto-flagged needs_mkv_extract=1; EP403, EP404 are regular .m4a
        _, recs_g = ledger.claim_next_batch(batch_size=6, prefer_non_mkv=True)
        assert [r.b_ep for r in recs_g] == [403, 404]
        for r in recs_g:
            ledger.transition(r.b_ep, "cleaned")
        # Once all regular episodes are done, Gentle mode falls back to MKV (concurrency=1)
        _, recs_fb = ledger.claim_next_batch(batch_size=6, prefer_non_mkv=True)
        assert [r.b_ep for r in recs_fb] == [49]


def test_upload_batch_and_verify_single_ls_per_dir(tmp_path):
    """Batched upload must call `ls -l` ONLY once per target directory while still checking MD5."""
    f1 = tmp_path / "EP0001_shift.txt"
    f2 = tmp_path / "EP0002_shift.txt"
    f1.write_text("0.000 100.000 -0.500\n", encoding="utf-8")
    f2.write_text("0.000 100.000 +0.250\n", encoding="utf-8")

    client = BaiduPCSClient(pcs_bin="/bin/echo", dry_run_upload=False)
    pcs_calls: List[List[str]] = []
    ls_calls: List[str] = []

    def fake_run_pcs(args, *, check=True, timeout=None):
        pcs_calls.append(list(args))
        r = MagicMock()
        r.returncode = 0
        r.stdout = ""
        return r

    def fake_ls(remote_dir):
        ls_calls.append(remote_dir)
        return [
            RemoteEntry(f1.name, f1.stat().st_size, f"{f1.stat().st_size}B", file_md5(str(f1)), False),
            RemoteEntry(f2.name, f2.stat().st_size, f"{f2.stat().st_size}B", file_md5(str(f2)), False),
        ]

    client._run_pcs = fake_run_pcs  # type: ignore[method-assign]
    client.ls_detailed = fake_ls  # type: ignore[method-assign]

    res = client.upload_batch_and_verify(
        [(str(f1), "/大工程 柯南/输出偏移值"), (str(f2), "/大工程 柯南/输出偏移值")],
        upload_workers=2,
        pcs_parallel=4,
    )
    assert len(res) == 2
    assert len(ls_calls) == 1  # ONE ls -l for the whole directory!
    assert any("upload" in c and "--norapid" in c and "--policy" in c and "overwrite" in c for c in pcs_calls)

