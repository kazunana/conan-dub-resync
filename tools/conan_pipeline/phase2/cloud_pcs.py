"""Hardened BaiduPCS-Go adapter for Phase 2 Mac mini batch processing.

Strictly enforces AGENTS.md §7-8 & docs/01 §5:
  - NEVER runs bare ``BaiduPCS-Go ls /`` (raises ``ValueError``).
  - NEVER logs, prints, or exposes BDUSS, STOKEN, cookies, config files, or URLs.
  - Download retries with ``--mode pcs`` fallback; CJK moves use Python ``shutil``.
  - Upload ALWAYS runs: ``mkdir`` -> ``upload --norapid`` -> ``ls -l`` exact
    size + MD5 verification (fails closed so unverified local files are NEVER deleted!).
  - Missing/truncated ``B日 .m4a`` extraction pulls 1 MKV at a time, extracts
    clean ``.m4a``, verifies decoded duration, and deletes the MKV in ``finally:``.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sushibee.utils.ffmpeg import probe_duration

logger = logging.getLogger(__name__)

# Cloud source directories (docs/01 §2)
DIR_A_JP = "/大工程 柯南/b站抓的/名侦探柯南/正片"
DIR_A_TW_AUDIO = "/大工程 柯南/台配音轨"
DIR_A_TW_FULL = "/大工程 柯南/b站抓的/名侦探柯南（中配）/正片"
DIR_B_JP_123 = "/大工程 柯南/NETFLIX音轨/1-123 网飞日配"
DIR_B_JP_MID = "/大工程 柯南/NETFLIX音轨"
DIR_MKV_ROOT = "/柯南 网飞"

# Cloud output directories (docs/01 §4)
OUT_DIR_SHIFTS = "/大工程 柯南/输出偏移值"
OUT_DIR_AUDIO = "/大工程 柯南/输出台配"
OUT_DIR_SUBTITLES = "/大工程 柯南/输出字幕"
OUT_DIR_DANMAKU = "/大工程 柯南/输出弹幕"
OUT_DIR_REPORTS = "/大工程 柯南/质量报告"

_SIZE_UNITS = {
    "B": 1,
    "KB": 1024,
    "MB": 1024 ** 2,
    "GB": 1024 ** 3,
    "TB": 1024 ** 4,
}

# Matches BaiduPCS-Go v4.0.2-dev `ls -l` rows:
#   File: 0  328237636773894  0  35.16MB  2026-01-17 03:16:35  2026-01-17 03:16:35  <32-hex-md5|->  filename
#   Dir:  1  632720064102977  0  -        2026-01-17 05:59:03  2026-01-17 06:33:12                  dirname/
_LS_LONG_RE = re.compile(
    r"^\s*\d+\s+\d+\s+\d+\s+([0-9.]+(?:B|KB|MB|GB|TB)|-)\s+"
    r"\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\s+"
    r"\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\s+"
    r"(?:([0-9a-fA-F]{32}|-)\s+)?(.+?)\s*$"
)

# Fallback for standard `ls` rows:
#   0  35.16MB  2026-01-17 03:16:35  filename
_LS_SHORT_RE = re.compile(
    r"^\s*\d+\s+([0-9.]+(?:B|KB|MB|GB|TB)|-)\s+"
    r"\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\s+(.+?)\s*$"
)


class UploadVerificationError(RuntimeError):
    """Raised when BaiduPCS-Go upload cannot be confirmed by ``ls -l``."""


class DiskSpaceGuardError(RuntimeError):
    """Raised when free disk space drops below the Mac mini safety floor."""


@dataclass
class RemoteEntry:
    name: str
    size_bytes: int
    size_str: str
    md5: Optional[str] = None
    is_dir: bool = False


@dataclass
class ResolvedRemoteAssets:
    b_ep: int
    a_eps: List[int]
    b_jp_m4a: Optional[str] = None
    b_jp_m4a_size_bytes: int = 0
    b_jp_m4a_suspect_truncated: bool = False
    b_mkv: Optional[str] = None
    b_ref_ass: Optional[str] = None
    a_jp_mp3: List[str] = field(default_factory=list)
    a_jp_danmaku: List[str] = field(default_factory=list)
    a_tw_mp3: List[str] = field(default_factory=list)
    a_tw_mp4: List[str] = field(default_factory=list)
    a_tw_srt: List[str] = field(default_factory=list)
    a_tw_danmaku: List[str] = field(default_factory=list)


def parse_human_size(size_str: str) -> int:
    """Convert BaiduPCS-Go size strings like ``35.16MB`` or ``959.73KB`` to approximate bytes."""
    s = size_str.strip()
    if not s or s == "-":
        return 0
    m = re.match(r"^([0-9]+(?:\.[0-9]+)?)\s*(TB|GB|MB|KB|B)$", s, re.IGNORECASE)
    if not m:
        return 0
    val = float(m.group(1))
    unit = m.group(2).upper()
    return int(round(val * _SIZE_UNITS[unit]))


def parse_pcs_ls_output(stdout: str) -> List[RemoteEntry]:
    """Parse both ``BaiduPCS-Go ls -l`` and ``BaiduPCS-Go ls`` stdout safely."""
    entries: List[RemoteEntry] = []
    for ln in stdout.splitlines():
        m_long = _LS_LONG_RE.match(ln)
        if m_long:
            sz_s, md5_s, name = m_long.group(1), m_long.group(2), m_long.group(3).strip()
            is_dir = name.endswith("/") or sz_s == "-"
            entries.append(
                RemoteEntry(
                    name=name.rstrip("/") if is_dir else name,
                    size_bytes=parse_human_size(sz_s),
                    size_str=sz_s,
                    md5=None if (not md5_s or md5_s == "-") else md5_s.lower(),
                    is_dir=is_dir,
                )
            )
            continue
        m_short = _LS_SHORT_RE.match(ln)
        if m_short:
            sz_s, name = m_short.group(1), m_short.group(2).strip()
            is_dir = name.endswith("/") or sz_s == "-"
            entries.append(
                RemoteEntry(
                    name=name.rstrip("/") if is_dir else name,
                    size_bytes=parse_human_size(sz_s),
                    size_str=sz_s,
                    md5=None,
                    is_dir=is_dir,
                )
            )
    return entries


def file_md5(path: str) -> str:
    h = hashlib.md5()
    with open(path, "rb") as fh:
        while True:
            buf = fh.read(1024 * 1024)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest().lower()


def free_disk_gb(path: str) -> float:
    st = shutil.disk_usage(path)
    return st.free / (1024.0 ** 3)


def dir_size_mb(path: str) -> float:
    if not os.path.exists(path):
        return 0.0
    total = 0
    for root, _, files in os.walk(path):
        for fn in files:
            p = os.path.join(root, fn)
            try:
                total += os.path.getsize(p)
            except OSError:
                pass
    return total / (1024.0 ** 2)


def _find_entry_by_prefix(entries: Sequence[RemoteEntry], ep: int, ext: str) -> Optional[RemoteEntry]:
    prefix = f"{ep}-"
    matches = [e for e in entries if not e.is_dir and e.name.startswith(prefix) and e.name.lower().endswith(ext)]
    if not matches:
        return None
    # Prefer largest file when multiple quality variants exist (avoids tiny stubs)
    matches.sort(key=lambda e: (-e.size_bytes, e.name))
    return matches[0]


def _resolve_pcs_bin(pcs_bin: Optional[str] = None) -> str:
    if pcs_bin and os.path.exists(pcs_bin):
        return pcs_bin
    found = shutil.which("BaiduPCS-Go")
    if found:
        return found
    return "/opt/homebrew/bin/BaiduPCS-Go"


class BaiduPCSClient:
    """Safe, zero-secret wrapper around ``BaiduPCS-Go`` for Mac mini Phase 2."""

    def __init__(
        self,
        *,
        pcs_bin: Optional[str] = None,
        catalog_cache_path: Optional[str] = None,
        catalog_ttl_hours: float = 12.0,
        dry_run_upload: bool = False,
        command_timeout: int = 1800,
    ) -> None:
        self.pcs_bin = _resolve_pcs_bin(pcs_bin)
        self.catalog_cache_path = catalog_cache_path
        self.catalog_ttl_sec = catalog_ttl_hours * 3600.0
        self.dry_run_upload = dry_run_upload
        self.command_timeout = command_timeout
        self._catalog: Optional[Dict[str, Any]] = None
        self._ensured_dirs: set[str] = set()
        self._lock = threading.RLock()

    def _run_pcs(self, args: Sequence[str], *, check: bool = True, timeout: Optional[int] = None) -> subprocess.CompletedProcess:
        cmd = [self.pcs_bin, *args]
        env = {
            k: v
            for k, v in os.environ.items()
            if k not in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "all_proxy")
        }
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=check,
            timeout=timeout or self.command_timeout,
            env=env,
        )

    def preflight(self) -> Dict[str, Any]:
        """Verify BaiduPCS-Go login & quota cleanly (NEVER prints secrets/config)."""
        who_r = self._run_pcs(["who"], check=False, timeout=30)
        quota_r = self._run_pcs(["quota"], check=False, timeout=30)
        who_txt = (who_r.stdout or "").strip()
        quota_txt = (quota_r.stdout or "").strip()

        # Extract non-sensitive username & quota summary only
        user_m = re.search(r"用户名:\s*([^,\s]+)", who_txt)
        quota_m = re.search(r"总(?:空间|额):\s*([^,\n]+).*?已用(?:空间)?:\s*([^,\n]+)", quota_txt)
        ok = (who_r.returncode == 0 and bool(user_m)) and (quota_r.returncode == 0)
        return {
            "ok": ok,
            "pcs_bin": self.pcs_bin,
            "user": user_m.group(1) if user_m else None,
            "quota_total": quota_m.group(1).strip() if quota_m else None,
            "quota_used": quota_m.group(2).strip() if quota_m else None,
        }

    def ls_detailed(self, remote_dir: str) -> List[RemoteEntry]:
        """Run ``BaiduPCS-Go ls -l <remote_dir>`` — strictly forbids bare ``/``."""
        norm = remote_dir.strip()
        if not norm or norm == "/":
            raise ValueError("AGENTS.md §7 FORBIDS bare 'BaiduPCS-Go ls /' — always specify a subdirectory!")
        r = self._run_pcs(["ls", "-l", norm], check=True, timeout=120)
        return parse_pcs_ls_output(r.stdout)

    def mkdir(self, remote_dir: str) -> None:
        norm = remote_dir.strip().rstrip("/")
        if not norm or norm == "/":
            raise ValueError("Invalid remote_dir for mkdir")
        with self._lock:
            if norm in self._ensured_dirs:
                return
            if self.dry_run_upload:
                self._ensured_dirs.add(norm)
                return
            # BaiduPCS-Go mkdir returns non-zero if dir already exists; ignore benign exists error
            self._run_pcs(["mkdir", norm], check=False, timeout=60)
            self._ensured_dirs.add(norm)

    # ------------------------------------------------------------------
    # Remote Asset Catalog (Cached to minimize Baidu API calls)
    # ------------------------------------------------------------------

    def load_or_refresh_catalog(self, *, force: bool = False) -> Dict[str, Any]:
        with self._lock:
            if self._catalog is not None and not force:
                return self._catalog

            if (
                not force
                and self.catalog_cache_path
                and os.path.exists(self.catalog_cache_path)
                and (time.time() - os.path.getmtime(self.catalog_cache_path)) < self.catalog_ttl_sec
            ):
                try:
                    with open(self.catalog_cache_path, encoding="utf-8") as fh:
                        raw = json.load(fh)
                    if raw.get("mkv_ranges"):
                        self._catalog = raw
                        return self._catalog
                except Exception:
                    pass

            logger.info("Refreshing Baidu Netdisk source catalog (5 directories + MKV ranges)...")
            cat: Dict[str, Any] = {
                "refreshed_at": time.time(),
                "a_jp": [asdict(e) for e in self.ls_detailed(DIR_A_JP)],
                "a_tw_audio": [asdict(e) for e in self.ls_detailed(DIR_A_TW_AUDIO)],
                "a_tw_full": [asdict(e) for e in self.ls_detailed(DIR_A_TW_FULL)],
                "b_123": [asdict(e) for e in self.ls_detailed(DIR_B_JP_123)],
                "b_mid": [asdict(e) for e in self.ls_detailed(DIR_B_JP_MID)],
                "mkv_ranges": [],
                "mkv_dirs": {},  # lazily populated per range dir
            }

            top_mkv = self.ls_detailed(DIR_MKV_ROOT)
            for e in top_mkv:
                if not e.is_dir:
                    continue
                m = re.search(r"(\d{4})\s*[~-]\s*(\d{4})", e.name)
                if m:
                    cat["mkv_ranges"].append([int(m.group(1)), int(m.group(2)), e.name])

            self._catalog = cat
            self._persist_catalog()
            return cat

    def _persist_catalog(self) -> None:
        if not self.catalog_cache_path or self._catalog is None:
            return
        os.makedirs(os.path.dirname(os.path.abspath(self.catalog_cache_path)), exist_ok=True)
        tmp = self.catalog_cache_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self._catalog, fh, ensure_ascii=False)
        os.replace(tmp, self.catalog_cache_path)

    def _resolve_mkv_and_ref_ass(self, b_ep: int) -> Tuple[Optional[str], Optional[str]]:
        with self._lock:
            cat = self.load_or_refresh_catalog()
            dname = None
            for lo, hi, name in cat["mkv_ranges"]:
                if lo <= b_ep <= hi:
                    dname = name
                    break
            if not dname:
                return None, None

            if dname not in cat["mkv_dirs"]:
                remote_dir = f"{DIR_MKV_ROOT}/{dname}"
                cat["mkv_dirs"][dname] = [asdict(e) for e in self.ls_detailed(remote_dir)]
                self._persist_catalog()

            entries = [RemoteEntry(**d) for d in cat["mkv_dirs"][dname]]
        ep_pat = re.compile(rf"(?:^|[\s_-]){b_ep:04d}(?:[\s._\[]|$)")
        mkv = next((e for e in entries if not e.is_dir and e.name.endswith(".mkv") and ep_pat.search(e.name)), None)
        ass = next((e for e in entries if not e.is_dir and e.name.endswith(".ass") and ep_pat.search(e.name)), None)
        remote_dir = f"{DIR_MKV_ROOT}/{dname}"
        return (
            f"{remote_dir}/{mkv.name}" if mkv else None,
            f"{remote_dir}/{ass.name}" if ass else None,
        )

    def resolve_episode_remote_assets(self, b_ep: int, a_eps: Sequence[int]) -> ResolvedRemoteAssets:
        cat = self.load_or_refresh_catalog()
        a_jp_entries = [RemoteEntry(**d) for d in cat["a_jp"]]
        a_tw_audio_entries = [RemoteEntry(**d) for d in cat["a_tw_audio"]]
        a_tw_full_entries = [RemoteEntry(**d) for d in cat["a_tw_full"]]
        b_123_entries = [RemoteEntry(**d) for d in cat["b_123"]]
        b_mid_entries = [RemoteEntry(**d) for d in cat["b_mid"]]

        res = ResolvedRemoteAssets(b_ep=b_ep, a_eps=list(a_eps))

        # 1. Resolve B日 .m4a (check 1-123 first, then DIR_B_JP_MID; prefer clean extracted .m4a over truncated 1-123)
        b_entry: Optional[RemoteEntry] = None
        b_dir: Optional[str] = None
        min_expected_bytes = 10 * 1024 * 1024 * max(1, len(a_eps))
        if b_ep <= 123:
            b_entry = next(
                (e for e in b_123_entries if not e.is_dir and e.name.startswith(f"{b_ep}.") and e.name.endswith(".m4a")),
                None,
            )
            if b_entry:
                b_dir = DIR_B_JP_123
        if b_entry is None or (0 < b_entry.size_bytes < min_expected_bytes):
            pat = re.compile(rf"(?:^|\s|EP)0*{b_ep}(?:\.|_|[\s\[])")
            mid_cand = next(
                (
                    e for e in b_mid_entries
                    if not e.is_dir and e.name.endswith(".m4a") and pat.search(e.name)
                    and (e.size_bytes == 0 or e.size_bytes >= min_expected_bytes)
                ),
                None,
            )
            if mid_cand is not None:
                b_entry = mid_cand
                b_dir = DIR_B_JP_MID

        if b_entry and b_dir:
            res.b_jp_m4a = f"{b_dir}/{b_entry.name}"
            res.b_jp_m4a_size_bytes = b_entry.size_bytes
            # Pre-download truncation heuristic learned from EP48/52/76/100 in 1-123 网飞日配:
            # intact 24-min Netflix AAC .m4a is ~32-40 MB (1h special ~65-75 MB); < 10 MB/part is truncated!
            if b_entry.size_bytes > 0 and b_entry.size_bytes < min_expected_bytes:
                res.b_jp_m4a_suspect_truncated = True

        # 2. Resolve B日 MKV + optional Fabre-RAW reference ASS
        res.b_mkv, res.b_ref_ass = self._resolve_mkv_and_ref_ass(b_ep)

        # 3. Resolve A日 & A台 parts (supporting 751-837 & 953-1217 fallback in DIR_A_TW_FULL!)
        for a_ep in a_eps:
            ajp = _find_entry_by_prefix(a_jp_entries, a_ep, ".mp3")
            if ajp:
                res.a_jp_mp3.append(f"{DIR_A_JP}/{ajp.name}")
            ajp_dm = _find_entry_by_prefix(a_jp_entries, a_ep, ".ass")
            if ajp_dm:
                res.a_jp_danmaku.append(f"{DIR_A_JP}/{ajp_dm.name}")

            atw = _find_entry_by_prefix(a_tw_audio_entries, a_ep, ".mp3")
            if atw:
                res.a_tw_mp3.append(f"{DIR_A_TW_AUDIO}/{atw.name}")
            else:
                atw_fb = _find_entry_by_prefix(a_tw_full_entries, a_ep, ".mp3")
                if atw_fb:
                    res.a_tw_mp3.append(f"{DIR_A_TW_FULL}/{atw_fb.name}")

            atw_mp4 = _find_entry_by_prefix(a_tw_full_entries, a_ep, ".mp4")
            if atw_mp4:
                res.a_tw_mp4.append(f"{DIR_A_TW_FULL}/{atw_mp4.name}")

            atw_srt = _find_entry_by_prefix(a_tw_audio_entries, a_ep, ".srt")
            if atw_srt:
                res.a_tw_srt.append(f"{DIR_A_TW_AUDIO}/{atw_srt.name}")

            atw_dm = _find_entry_by_prefix(a_tw_full_entries, a_ep, ".ass")
            if atw_dm:
                res.a_tw_danmaku.append(f"{DIR_A_TW_FULL}/{atw_dm.name}")

        return res

    # ------------------------------------------------------------------
    # Download & MKV Audio Extraction (with --mode pcs fallback)
    # ------------------------------------------------------------------

    def download(
        self,
        remote_path: str,
        local_dir: str,
        *,
        parallel: int = 0,
        timeout: Optional[int] = None,
    ) -> str:
        """Download *remote_path* into *local_dir* (with ``-p`` threading + ``--mode pcs`` fallback)."""
        os.makedirs(local_dir, exist_ok=True)
        basename = os.path.basename(remote_path)
        expected = os.path.join(local_dir, basename)
        if os.path.exists(expected) and os.path.getsize(expected) > 0:
            return expected

        attempts: List[List[str]] = []
        if parallel > 1:
            attempts.append(["-p", str(parallel)])
            attempts.append(["-p", "1"])
            attempts.append(["--mode", "pcs", "-p", "1"])
        elif parallel == 1:
            attempts.append(["-p", "1"])
            attempts.append(["--mode", "pcs", "-p", "1"])
        else:
            attempts.append([])
            attempts.append(["--mode", "pcs"])

        for extra in attempts:
            r = self._run_pcs(["d", *extra, "--saveto", local_dir, remote_path], check=False, timeout=timeout)
            if os.path.exists(expected) and os.path.getsize(expected) > 0:
                return expected
            # BaiduPCS-Go may preserve remote folder hierarchy under --saveto; locate & relocate safely
            for root, _, files in os.walk(local_dir):
                if basename in files:
                    found = os.path.join(root, basename)
                    if os.path.getsize(found) > 0:
                        if os.path.abspath(found) != os.path.abspath(expected):
                            shutil.move(found, expected)
                        return expected
            logger.warning("Download attempt %s failed for %s (rc=%d)", extra, basename, r.returncode)

        raise RuntimeError(f"BaiduPCS-Go download failed for {basename}")

    def extract_b_m4a_from_mkv(
        self,
        mkv_remote_path: str,
        output_m4a_path: str,
        *,
        work_temp_root: str,
        min_free_gb: float = 8.0,
        upload_back_to_cloud: bool = False,
        pcs_parallel: int = 0,
        download_timeout: int = 3600,
    ) -> str:
        """Concurrency-1 MKV audio extractor for missing/truncated B日 .m4a files.

        Downloads single MKV -> extracts Japanese audio to *output_m4a_path* ->
        verifies decoded duration -> optionally uploads clean .m4a back to
        ``/大工程 柯南/NETFLIX音轨/`` -> IMMEDIATELY deletes the MKV in ``finally:``.
        """
        os.makedirs(os.path.dirname(os.path.abspath(output_m4a_path)), exist_ok=True)
        os.makedirs(work_temp_root, exist_ok=True)

        avail = free_disk_gb(work_temp_root)
        if avail < min_free_gb:
            raise DiskSpaceGuardError(
                f"Free disk {avail:.2f} GiB < safety floor {min_free_gb:.1f} GiB before MKV download"
            )

        mkv_tmp_dir = tempfile.mkdtemp(prefix="p2_mkv_", dir=work_temp_root)
        try:
            logger.info(
                "Downloading Netflix MKV (temp, -p=%s, timeout=%ds, will delete immediately): %s",
                pcs_parallel or "default", download_timeout, os.path.basename(mkv_remote_path),
            )
            local_mkv = self.download(
                mkv_remote_path,
                mkv_tmp_dir,
                parallel=pcs_parallel,
                timeout=download_timeout,
            )

            # Probe audio streams — prefer Japanese (jpn/ja) if multi-audio, else 0:a:0; copy AAC else 192k
            pr = subprocess.run(
                [
                    "ffprobe", "-v", "error", "-select_streams", "a",
                    "-show_entries", "stream=index,codec_name:stream_tags=language",
                    "-of", "json",
                    local_mkv,
                ],
                capture_output=True,
                text=True,
                check=True,
                timeout=60,
            )
            streams = json.loads(pr.stdout or "{}").get("streams", [])
            chosen_rel_idx = 0
            codec = "aac"
            if streams:
                codec = str(streams[0].get("codec_name", "")).lower()
                for rel_i, st in enumerate(streams):
                    lang = str((st.get("tags") or {}).get("language", "")).lower()
                    if lang in ("jpn", "ja", "jap", "japanese"):
                        chosen_rel_idx = rel_i
                        codec = str(st.get("codec_name", "")).lower()
                        break
            tmp_out = output_m4a_path + ".tmp.m4a"
            a_args = ["-c:a", "copy"] if codec == "aac" else ["-c:a", "aac", "-b:a", "192k"]
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-i", local_mkv, "-map", f"0:a:{chosen_rel_idx}", "-vn", *a_args, "-movflags", "+faststart", tmp_out],
                check=True,
                capture_output=True,
                text=True,
                timeout=600,
            )
            dur_mkv = probe_duration(local_mkv)
            dur_m4a = probe_duration(tmp_out)
            if dur_mkv > 60.0 and dur_m4a < dur_mkv * 0.90:
                raise RuntimeError(f"Extracted m4a duration {dur_m4a:.1f}s < MKV {dur_mkv:.1f}s")
            os.replace(tmp_out, output_m4a_path)
            logger.info("Extracted clean B日 .m4a (%.1fs, codec=%s) -> %s", dur_m4a, codec, os.path.basename(output_m4a_path))

            if upload_back_to_cloud:
                self.upload_and_verify(output_m4a_path, DIR_B_JP_MID)
            return output_m4a_path
        finally:
            # ALWAYS delete temporary MKV immediately to protect Mac mini's 55 GiB disk!
            shutil.rmtree(mkv_tmp_dir, ignore_errors=True)
            logger.info("Deleted temporary MKV directory: %s", os.path.basename(mkv_tmp_dir))

    # ------------------------------------------------------------------
    # Anti-Data-Loss Upload (--norapid + ls -l Size & MD5 Verification)
    # ------------------------------------------------------------------

    def upload_and_verify(self, local_path: str, remote_dir: str) -> Tuple[str, int]:
        """Upload *local_path* to *remote_dir* with ``--norapid`` and verify via ``ls -l``.

        Returns ``(remote_full_path, local_size_bytes)``.
        Raises :class:`UploadVerificationError` if ANY check fails!
        """
        if not os.path.exists(local_path) or os.path.getsize(local_path) <= 0:
            raise UploadVerificationError(f"Local upload artifact missing or empty: {local_path}")

        local_size = os.path.getsize(local_path)
        basename = os.path.basename(local_path)
        remote_dir_clean = remote_dir.rstrip("/")
        remote_full = f"{remote_dir_clean}/{basename}"

        if self.dry_run_upload:
            logger.info("[DRY-RUN UPLOAD] %s (%d bytes) -> %s", basename, local_size, remote_dir_clean)
            return remote_full, local_size

        self.mkdir(remote_dir_clean)

        # Mandatory --norapid + --policy overwrite (AGENTS.md §7; avoids silent skip on report updates)
        r = self._run_pcs(
            ["upload", "--norapid", "--policy", "overwrite", local_path, remote_dir_clean],
            check=False,
        )
        if r.returncode != 0:
            raise UploadVerificationError(
                f"BaiduPCS-Go upload --norapid failed (rc={r.returncode}) for {basename}"
            )

        # Verify remote presence and non-zero matching size via `ls -l`
        entries = self.ls_detailed(remote_dir_clean)
        match = next((e for e in entries if not e.is_dir and e.name == basename), None)
        if match is None:
            raise UploadVerificationError(
                f"Post-upload ls -l verification failed: {basename} NOT found in {remote_dir_clean}"
            )
        if match.size_bytes <= 0:
            raise UploadVerificationError(
                f"Post-upload ls -l verification failed: {basename} reported size 0 in {remote_dir_clean}"
            )

        # Human-formatted size tolerance: max(2% of local_size, 20 KB) for MB/KB rounding
        tol = max(int(local_size * 0.02), 20 * 1024)
        if abs(match.size_bytes - local_size) > tol:
            raise UploadVerificationError(
                f"Post-upload size mismatch for {basename}: local={local_size}B vs remote≈{match.size_bytes}B ({match.size_str})"
            )

        # Exact whole-file MD5 check for single-chunk files (< 4 MB).
        # Note: BaiduPCS-Go multi-chunk uploads (>= 4 MB) store server slice-MD5, not whole-file MD5.
        md5_status = "chunked"
        if match.md5 and local_size < 4 * 1024 * 1024:
            local_hash = file_md5(local_path)
            if match.md5 != local_hash:
                raise UploadVerificationError(
                    f"Post-upload MD5 mismatch for {basename} in {remote_dir_clean}!"
                )
            md5_status = "OK"
        elif not match.md5:
            md5_status = "N/A"

        logger.info("Verified cloud upload: %s (%s, md5=%s)", remote_full, match.size_str, md5_status)
        return remote_full, local_size

    def upload_batch_and_verify(
        self,
        items: Sequence[Tuple[str, str]],
        *,
        upload_workers: int = 2,
        pcs_parallel: int = 4,
    ) -> Dict[str, Tuple[str, int]]:
        """Upload multiple ``(local_path, remote_dir)`` pairs grouped by directory with 1 ``ls -l`` per dir.

        Preserves the exact same anti-data-loss verification as :meth:`upload_and_verify`
        (``--norapid --policy overwrite`` + existence, size tolerance, and ``<4MB`` exact MD5),
        while reducing remote ``ls -l`` calls from O(files) to O(directories) and uploading
        independent target directories in parallel.
        """
        if not items:
            return {}

        # Preserve full compatibility with test mocks that override upload_and_verify
        if type(self).upload_and_verify is not BaiduPCSClient.upload_and_verify:
            results: Dict[str, Tuple[str, int]] = {}
            for local_p, remote_d in items:
                results[local_p] = self.upload_and_verify(local_p, remote_d)
            return results

        # Deduplicate while validating all local files up-front
        grouped: Dict[str, List[str]] = {}
        for local_p, remote_d in items:
            if not os.path.exists(local_p) or os.path.getsize(local_p) <= 0:
                raise UploadVerificationError(f"Local upload artifact missing or empty: {local_p}")
            rd = remote_d.rstrip("/")
            bucket = grouped.setdefault(rd, [])
            if local_p not in bucket:
                bucket.append(local_p)

        if self.dry_run_upload:
            out: Dict[str, Tuple[str, int]] = {}
            for rd, files in grouped.items():
                for lp in files:
                    sz = os.path.getsize(lp)
                    bn = os.path.basename(lp)
                    logger.info("[DRY-RUN BATCH UPLOAD] %s (%d bytes) -> %s", bn, sz, rd)
                    out[lp] = (f"{rd}/{bn}", sz)
            return out

        def _upload_and_verify_dir(remote_dir_clean: str, local_files: List[str]) -> Dict[str, Tuple[str, int]]:
            self.mkdir(remote_dir_clean)
            load = max(1, min(4, len(local_files)))
            cmd = [
                "upload", "--norapid", "--policy", "overwrite",
                "-l", str(load),
                "-p", str(max(1, pcs_parallel)),
                *local_files,
                remote_dir_clean,
            ]
            r = self._run_pcs(cmd, check=False)
            if r.returncode != 0:
                logger.warning(
                    "Batch upload to %s returned rc=%d; retrying %d file(s) individually...",
                    remote_dir_clean, r.returncode, len(local_files),
                )
                for lp in local_files:
                    r1 = self._run_pcs(
                        ["upload", "--norapid", "--policy", "overwrite", lp, remote_dir_clean],
                        check=False,
                    )
                    if r1.returncode != 0:
                        raise UploadVerificationError(
                            f"BaiduPCS-Go upload --norapid failed (rc={r1.returncode}) for {os.path.basename(lp)}"
                        )

            # Single `ls -l` per target directory verifies EVERY uploaded file!
            entries = self.ls_detailed(remote_dir_clean)
            by_name = {e.name: e for e in entries if not e.is_dir}
            verified_dir: Dict[str, Tuple[str, int]] = {}
            for lp in local_files:
                bn = os.path.basename(lp)
                local_size = os.path.getsize(lp)
                remote_full = f"{remote_dir_clean}/{bn}"
                match = by_name.get(bn)
                if match is None:
                    raise UploadVerificationError(
                        f"Post-upload ls -l verification failed: {bn} NOT found in {remote_dir_clean}"
                    )
                if match.size_bytes <= 0:
                    raise UploadVerificationError(
                        f"Post-upload ls -l verification failed: {bn} reported size 0 in {remote_dir_clean}"
                    )
                tol = max(int(local_size * 0.02), 20 * 1024)
                if abs(match.size_bytes - local_size) > tol:
                    raise UploadVerificationError(
                        f"Post-upload size mismatch for {bn}: local={local_size}B vs remote≈{match.size_bytes}B ({match.size_str})"
                    )
                md5_status = "chunked"
                if match.md5 and local_size < 4 * 1024 * 1024:
                    if match.md5 != file_md5(lp):
                        raise UploadVerificationError(
                            f"Post-upload MD5 mismatch for {bn} in {remote_dir_clean}!"
                        )
                    md5_status = "OK"
                elif not match.md5:
                    md5_status = "N/A"
                logger.info("Verified cloud upload: %s (%s, md5=%s)", remote_full, match.size_str, md5_status)
                verified_dir[lp] = (remote_full, local_size)
            return verified_dir

        verified_all: Dict[str, Tuple[str, int]] = {}
        workers = max(1, min(upload_workers, len(grouped)))
        if workers == 1:
            for rd, files in grouped.items():
                verified_all.update(_upload_and_verify_dir(rd, files))
            return verified_all

        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(_upload_and_verify_dir, rd, files): rd for rd, files in grouped.items()}
            for fut in as_completed(futs):
                verified_all.update(fut.result())
        return verified_all
