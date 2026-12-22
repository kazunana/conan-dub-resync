#!/usr/bin/env python3
"""Conan AV Sync Studio — Local Web Server & Baidu Netdisk Range Clip Proxy.

Features:
  - Streams 1080p/720p Netflix MKV verification clips directly from Baidu Netdisk
    via bounded HTTP Range requests (~15-25 MB per 25s clip, zero full-MKV wait!)
    OR reads locally cached MKVs in ``work/preview/``.
  - Serves sample-exact synchronized ``B台`` (aligned TW) and ``B日`` (Netflix JP)
    audio clips + dual-channel RMS waveforms for visual & Web Audio A/B / 50-50
    echo-lock / L-JP R-TW split-ear verification.
  - Serves aligned Taiwanese subtitles (``.ass``/``.srt``) and Bilibili danmaku
    (``_danmaku_tw.ass`` / ``_danmaku_jp.ass``) as JSON for live canvas rendering.
  - Persists human QA verdicts to ``output/reports/human_reviews.json``.
  - ZERO credentials, cookies, or direct CDN URLs are ever exposed to clients or logs.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import wave
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

REPO_ROOT = "/Users/dingyi/柯南"
PCS_BIN = "/opt/homebrew/bin/BaiduPCS-Go"
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
CLIPS_DIR = os.path.join(REPO_ROOT, "work", "preview", "clips")
LOCAL_MKV_DIR = os.path.join(REPO_ROOT, "work", "preview", "mkv")
REPORTS_DIR = os.path.join(REPO_ROOT, "output", "reports")

sys.path.insert(0, os.path.join(REPO_ROOT, "tools"))

from sushibee.models.config import parse_shift_file
from sushibee.utils.ass_parser import AssScript
from sushibee.utils.srt_parser import SrtScript

logger = logging.getLogger("sync_inspector")


# ----------------------------------------------------------------------
# Baidu Netdisk Bounded-Range Proxy (never logs or leaks URLs/secrets)
# ----------------------------------------------------------------------

class _LocateCacheEntry:
    def __init__(self, url: str, ua: str, total_size: int):
        self.url = url
        self.ua = ua
        self.total_size = total_size
        self.created_at = time.time()
        self.head_cache: Optional[bytes] = None  # first 1 MB (EBML header)
        self.tail_cache: Optional[bytes] = None  # last 2 MB (Matroska Cues)
        self.tail_offset: int = 0


class BaiduRangeProxy:
    """Internal localhost HTTP Range proxy that rewrites ffmpeg open-ended
    ranges into bounded 4 MB chunks accepted by Baidu PCS CDN."""

    CHUNK_WINDOW = 4 * 1024 * 1024  # 4 MB bounded range
    TTL_SEC = 600  # 10 min URL cache

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: Dict[str, _LocateCacheEntry] = {}  # remote_path -> entry
        self._tokens: Dict[str, str] = {}  # token -> remote_path
        self._server: Optional[ThreadingHTTPServer] = None
        self._port: int = 0

    def start(self) -> int:
        if self._server is not None:
            return self._port

        proxy_ref = self

        class _Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args: Any) -> None:
                pass

            def do_GET(self) -> None:
                token = self.path.lstrip("/").split("?", 1)[0]
                remote_path = proxy_ref._tokens.get(token)
                if not remote_path:
                    self.send_error(404)
                    return

                try:
                    entry = proxy_ref._get_or_resolve(remote_path)
                except Exception:
                    self.send_error(502)
                    return

                total = entry.total_size
                rng = self.headers.get("Range", "")
                m = re.match(r"bytes=(\d+)-(\d*)", rng)
                start = int(m.group(1)) if m else 0
                end = int(m.group(2)) if (m and m.group(2)) else (total - 1)
                end = min(end, total - 1)
                if start >= total or end < start:
                    self.send_error(416)
                    return

                length = end - start + 1
                self.send_response(206 if m else 200)
                self.send_header("Content-Type", "video/x-matroska")
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(length))
                if m:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
                self.send_header("Connection", "close")
                self.end_headers()

                pos = start
                try:
                    # Serve from head/tail cache if range hits cached header/Cues
                    if entry.head_cache and pos < len(entry.head_cache):
                        hi_c = min(end + 1, len(entry.head_cache))
                        self.wfile.write(entry.head_cache[pos:hi_c])
                        pos = hi_c

                    if entry.tail_cache and pos >= entry.tail_offset and pos <= end:
                        rel_s = pos - entry.tail_offset
                        rel_e = min(end + 1 - entry.tail_offset, len(entry.tail_cache))
                        if rel_e > rel_s:
                            self.wfile.write(entry.tail_cache[rel_s:rel_e])
                            pos = entry.tail_offset + rel_e

                    while pos <= end:
                        hi = min(pos + proxy_ref.CHUNK_WINDOW - 1, end)
                        req = urllib.request.Request(
                            entry.url,
                            headers={
                                "User-Agent": entry.ua,
                                "Range": f"bytes={pos}-{hi}",
                            },
                        )
                        with urllib.request.urlopen(req, timeout=25) as resp:
                            while True:
                                buf = resp.read(65536)
                                if not buf:
                                    break
                                self.wfile.write(buf)
                        pos = hi + 1
                except (BrokenPipeError, ConnectionResetError):
                    pass
                except Exception:
                    pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self._port

    def _get_or_resolve(self, remote_path: str) -> _LocateCacheEntry:
        with self._lock:
            cached = self._entries.get(remote_path)
            if cached and (time.time() - cached.created_at) < self.TTL_SEC:
                return cached

        r = subprocess.run(
            [PCS_BIN, "locate", remote_path],
            capture_output=True,
            text=True,
            timeout=25,
        )
        ua_m = re.search(r"User-Agent\s*设置为:\s*(.+)", r.stdout)
        ua = ua_m.group(1).strip() if ua_m else "netdisk"
        urls = re.findall(r"https?://[^\s]+", r.stdout)
        if not urls:
            raise RuntimeError("BaiduPCS-Go locate returned no usable links")

        good_url: Optional[str] = None
        total_size = 0
        for u in urls:
            try:
                req = urllib.request.Request(u, headers={"User-Agent": ua, "Range": "bytes=0-1"})
                with urllib.request.urlopen(req, timeout=12) as resp:
                    cr = resp.headers.get("Content-Range", "")
                    if "/" in cr:
                        total_size = int(cr.split("/")[-1])
                        good_url = u
                        break
            except Exception:
                continue

        if not good_url or total_size <= 0:
            raise RuntimeError("Could not validate HTTP Range support on remote file")

        entry = _LocateCacheEntry(good_url, ua, total_size)
        # Pre-cache first 512 KB (MKV header) and last 1 MB (MKV Cues seek table)
        try:
            head_end = min(512 * 1024 - 1, total_size - 1)
            req_h = urllib.request.Request(good_url, headers={"User-Agent": ua, "Range": f"bytes=0-{head_end}"})
            with urllib.request.urlopen(req_h, timeout=15) as rh:
                entry.head_cache = rh.read()

            tail_len = min(1024 * 1024, total_size)
            tail_start = total_size - tail_len
            req_t = urllib.request.Request(
                good_url,
                headers={"User-Agent": ua, "Range": f"bytes={tail_start}-{total_size - 1}"},
            )
            with urllib.request.urlopen(req_t, timeout=15) as rt:
                entry.tail_cache = rt.read()
                entry.tail_offset = tail_start
        except Exception:
            pass

        with self._lock:
            self._entries[remote_path] = entry
        return entry

    def get_proxy_url(self, remote_path: str) -> str:
        port = self.start()
        import hashlib
        token = hashlib.md5(remote_path.encode("utf-8")).hexdigest()[:16]
        with self._lock:
            self._tokens[token] = remote_path
        # Pre-warm resolution
        self._get_or_resolve(remote_path)
        return f"http://127.0.0.1:{port}/{token}"


PROXY = BaiduRangeProxy()
CLIP_LOCKS_GUARD = threading.Lock()
CLIP_LOCKS: Dict[str, threading.Lock] = {}


def _get_clip_lock(key: str) -> threading.Lock:
    with CLIP_LOCKS_GUARD:
        if key not in CLIP_LOCKS:
            CLIP_LOCKS[key] = threading.Lock()
        return CLIP_LOCKS[key]


# ----------------------------------------------------------------------
# Data & Metadata Helpers
# ----------------------------------------------------------------------

def _load_json(path: str, default: Any) -> Any:
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        except Exception:
            return default
    return default


def _find_local_mkv(b_ep: int) -> Optional[str]:
    if not os.path.isdir(LOCAL_MKV_DIR):
        return None
    ep4 = f"{b_ep:04d}"
    for f in sorted(os.listdir(LOCAL_MKV_DIR)):
        if f.endswith((".mkv", ".mp4")) and ep4 in f:
            return os.path.join(LOCAL_MKV_DIR, f)
    return None


def _build_checkpoints(ep_rec: Dict[str, Any], local_rec: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Generate smart one-click verification checkpoints for an episode."""
    dur_b = float(ep_rec.get("dur_b") or 1440.0)
    segs = ep_rec.get("segments") or []
    cps: List[Dict[str, Any]] = []

    def _add(label: str, t: float, tag: str, desc: str = "") -> None:
        t_clamped = round(max(0.0, min(max(0.0, dur_b - 15.0), t)), 1)
        cps.append({"label": label, "time": t_clamped, "tag": tag, "desc": desc})

    _add("片头开场", 4.0, "intro", "检查片头无截断、无0秒弹幕堆积")
    if dur_b > 130:
        _add("OP结束/标题卡", 102.0, "title", "核对OP结束切入与标题卡字幕/音效")

    # Segment shift jump checkpoints (start 6s before the jump on timeline B!)
    for idx in range(1, len(segs)):
        prev_s = segs[idx - 1]
        cur_s = segs[idx]
        jump_b = cur_s[0] + cur_s[2]
        delta = cur_s[2] - prev_s[2]
        if 8.0 < jump_b < dur_b - 12.0:
            _add(
                f"切点 #{idx} ({delta:+.2f}s)",
                max(0.0, jump_b - 6.0),
                "cut",
                f"偏移跳变 {prev_s[2]:+.3f}s → {cur_s[2]:+.3f}s (B={jump_b:.1f}s)",
            )

    # Split-episode seam checkpoint (Part 1 -> Part 2)
    a_tw_list = local_rec.get("a_tw_audio") or []
    if len(a_tw_list) > 1 and os.path.exists(a_tw_list[0]):
        try:
            from sushibee.utils.ffmpeg import probe_duration
            p1_dur = probe_duration(a_tw_list[0])
            # Approximate B timestamp of seam
            shift_at_seam = segs[-1][2] if segs else 0.0
            for s0, s1, sh in segs:
                if s0 <= p1_dur <= s1:
                    shift_at_seam = sh
                    break
            seam_b = p1_dur + shift_at_seam
            _add("特辑拼接缝", max(0.0, seam_b - 8.0), "seam", f"分集拼接边界 B≈{seam_b:.1f}s")
        except Exception:
            pass

    # Mid-episode dialogue checkpoints
    for frac, lbl in ((0.35, "中段对白①"), (0.65, "中段对白②")):
        _add(lbl, dur_b * frac, "dialogue", "核对密集对白口型、台版字幕与BGM同步")

    # Worst-lag cross-language QA anchor (if any anchor > 100ms)
    tw_anchors = ep_rec.get("tw_anchors") or []
    conf_tw = [a for a in tw_anchors if a.get("confident")]
    if conf_tw:
        worst = max(conf_tw, key=lambda a: abs(a.get("lag_ms", 0)))
        if abs(worst.get("lag_ms", 0)) >= 90:
            _add(
                f"QA最大偏差({worst['lag_ms']:+.0f}ms)",
                max(0.0, worst["time_sec"] - 8.0),
                "warn",
                f"直检 B台↔B日 峰值延迟 {worst['lag_ms']:+.0f}ms (z={worst['zscore']})",
            )

    if dur_b > 120:
        _add("片尾 ED/预告", max(0.0, dur_b - 85.0), "ed", "检查ED歌曲对齐与末尾无提前截断")

    return cps


def get_episodes_catalog() -> List[Dict[str, Any]]:
    summary = _load_json(os.path.join(REPORTS_DIR, "qa_summary.json"), {"episodes": []})
    cloud_idx = _load_json(os.path.join(REPORTS_DIR, "cloud_video_index.json"), {})
    local_idx = _load_json(os.path.join(REPORTS_DIR, "local_assets_index.json"), {})
    reviews = _load_json(os.path.join(REPORTS_DIR, "human_reviews.json"), {})

    out: List[Dict[str, Any]] = []
    for ep_rec in summary.get("episodes", []):
        ep_str = str(ep_rec["b_ep"])
        b_ep = int(ep_rec["b_ep"])
        local_rec = local_idx.get(ep_str, {})
        cloud_rec = cloud_idx.get(ep_str, {})
        local_mkv = _find_local_mkv(b_ep)

        out.append({
            **ep_rec,
            "has_local_mkv": local_mkv is not None,
            "has_cloud_mkv": bool(cloud_rec.get("mkv")),
            "has_b_jp_audio": bool(local_rec.get("b_jp_audio") and os.path.exists(local_rec["b_jp_audio"])),
            "has_subtitles": bool(ep_rec.get("subtitle_ass") and os.path.exists(ep_rec["subtitle_ass"])),
            "has_ref_subtitles": bool(local_rec.get("b_ref_ass") and os.path.exists(local_rec["b_ref_ass"])),
            "has_danmaku_tw": bool(ep_rec.get("danmaku_tw") and os.path.exists(ep_rec["danmaku_tw"])),
            "has_danmaku_jp": bool(ep_rec.get("danmaku_jp") and os.path.exists(ep_rec["danmaku_jp"])),
            "has_l1_backup": os.path.exists(os.path.join(REPO_ROOT, "output", "audio", f"EP{b_ep:04d}_tw_l1.m4a")),
            "checkpoints": _build_checkpoints(ep_rec, local_rec),
            "human_review": reviews.get(ep_str),
        })
    return out


# ----------------------------------------------------------------------
# Clip Generation (Video, Dual Audio, Dual Waveform, Muxed Export)
# ----------------------------------------------------------------------

def ensure_video_clip(b_ep: int, start: float, dur: float) -> str:
    """Return path to cached browser-playable silent H.264 MP4 clip for ``[start, start+dur]``."""
    os.makedirs(CLIPS_DIR, exist_ok=True)
    start_q = round(max(0.0, start), 1)
    dur_q = round(max(5.0, min(60.0, dur)), 1)
    out_path = os.path.join(CLIPS_DIR, f"EP{b_ep:04d}_v_{start_q:.1f}_{dur_q:.1f}.mp4")

    lock = _get_clip_lock(out_path)
    with lock:
        if os.path.exists(out_path) and os.path.getsize(out_path) > 5000:
            return out_path

        local_mkv = _find_local_mkv(b_ep)
        if local_mkv:
            src_input = local_mkv
        else:
            cloud_idx = _load_json(os.path.join(REPORTS_DIR, "cloud_video_index.json"), {})
            remote_mkv = (cloud_idx.get(str(b_ep)) or {}).get("mkv")
            if not remote_mkv:
                raise FileNotFoundError(f"No local or cloud MKV found for EP{b_ep:04d}")
            src_input = PROXY.get_proxy_url(remote_mkv)

        tmp_out = out_path + ".tmp.mp4"
        cmd = [
            "ffmpeg", "-y", "-v", "error",
            "-ss", f"{start_q:.3f}",
            "-i", src_input,
            "-t", f"{dur_q:.3f}",
            "-an", "-sn",
            "-vf", "scale=1280:-2",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-pix_fmt", "yuv420p",
            "-avoid_negative_ts", "make_zero",
            "-movflags", "+faststart",
            tmp_out,
        ]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        if r.returncode != 0 or not os.path.exists(tmp_out) or os.path.getsize(tmp_out) < 2000:
            if os.path.exists(tmp_out):
                os.remove(tmp_out)
            raise RuntimeError(f"ffmpeg video clip extraction failed: {r.stderr[:250]}")
        os.replace(tmp_out, out_path)
        return out_path


def ensure_audio_clip(b_ep: int, track: str, start: float, dur: float) -> str:
    """Slice sample-exact WAV clip for ``track`` ('tw', 'tw_l1', or 'jp') over ``[start, start+dur]``."""
    os.makedirs(CLIPS_DIR, exist_ok=True)
    start_q = round(max(0.0, start), 1)
    dur_q = round(max(5.0, min(60.0, dur)), 1)
    out_path = os.path.join(CLIPS_DIR, f"EP{b_ep:04d}_a_{track}_{start_q:.1f}_{dur_q:.1f}.wav")

    if track == "tw":
        src = os.path.join(REPO_ROOT, "output", "audio", f"EP{b_ep:04d}_tw.m4a")
    elif track == "tw_l1":
        src = os.path.join(REPO_ROOT, "output", "audio", f"EP{b_ep:04d}_tw_l1.m4a")
    else:
        local_idx = _load_json(os.path.join(REPORTS_DIR, "local_assets_index.json"), {})
        src = (local_idx.get(str(b_ep)) or {}).get("b_jp_audio", "")

    if not src or not os.path.exists(src):
        raise FileNotFoundError(f"Audio track '{track}' not found for EP{b_ep:04d}")

    lock = _get_clip_lock(out_path)
    with lock:
        if (
            os.path.exists(out_path)
            and os.path.getsize(out_path) > 1000
            and os.path.getmtime(out_path) >= os.path.getmtime(src)
        ):
            return out_path

        tmp_out = out_path + ".tmp.wav"
        # Use accurate output seek (fast decode on audio) for sample-exact start alignment
        cmd = [
            "ffmpeg", "-y", "-v", "error",
            "-i", src,
            "-ss", f"{start_q:.3f}",
            "-t", f"{dur_q:.3f}",
            "-vn", "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le",
            tmp_out,
        ]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if r.returncode != 0 or not os.path.exists(tmp_out):
            if os.path.exists(tmp_out):
                os.remove(tmp_out)
            raise RuntimeError(f"ffmpeg audio slice failed: {r.stderr[:250]}")
        os.replace(tmp_out, out_path)
        return out_path


def compute_dual_waveform(
    b_ep: int, start: float, dur: float, bins: int = 800, tw_track: str = "tw"
) -> Dict[str, Any]:
    """Compute normalized RMS envelope arrays for both B日 (JP) and B台 (TW)."""
    def _env(wav_path: str) -> List[float]:
        with wave.open(wav_path, "rb") as wf:
            ch = wf.getnchannels()
            raw = wf.readframes(wf.getnframes())
        arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        if ch > 1:
            arr = arr.reshape(-1, ch).mean(axis=1)
        if arr.size == 0:
            return [0.0] * bins
        step = max(1, len(arr) // bins)
        usable = (len(arr) // step) * step
        chunks = arr[:usable].reshape(-1, step)
        rms = np.sqrt(np.mean(chunks ** 2, axis=1))
        peak = float(np.max(rms)) if rms.size else 1.0
        if peak > 1e-5:
            rms = rms / peak
        # Resample to exact *bins* length
        x_old = np.linspace(0, 1, len(rms))
        x_new = np.linspace(0, 1, bins)
        out = np.interp(x_new, x_old, rms)
        return [round(float(v), 3) for v in out]

    tw_wav = ensure_audio_clip(b_ep, tw_track, start, dur)
    jp_wav = ensure_audio_clip(b_ep, "jp", start, dur)
    return {
        "start": round(max(0.0, start), 1),
        "dur": round(max(5.0, min(60.0, dur)), 1),
        "bins": bins,
        "tw": _env(tw_wav),
        "jp": _env(jp_wav),
    }


def export_muxed_clip(b_ep: int, start: float, dur: float, offset_ms: int = 0, tw_track: str = "tw") -> str:
    """Mux video + aligned B台 audio (with optional offset_ms) + B日 audio into MP4."""
    v_path = ensure_video_clip(b_ep, start, dur)
    tw_wav = ensure_audio_clip(b_ep, tw_track, start, dur)
    jp_wav = ensure_audio_clip(b_ep, "jp", start, dur)

    out_path = os.path.join(
        CLIPS_DIR, f"EP{b_ep:04d}_mux_{round(start,1):.1f}_{round(dur,1):.1f}_off{offset_ms}.mp4"
    )
    if offset_ms > 0:
        tw_filter = f"[1:a]adelay={offset_ms}|{offset_ms},atrim=0:{dur:.3f},asetpts=PTS-STARTPTS[atw]"
    elif offset_ms < 0:
        trim_s = abs(offset_ms) / 1000.0
        tw_filter = f"[1:a]atrim=start={trim_s:.4f},asetpts=PTS-STARTPTS[atw]"
    else:
        tw_filter = "[1:a]acopy[atw]"

    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-i", v_path,
        "-i", tw_wav,
        "-i", jp_wav,
        "-filter_complex", tw_filter,
        "-map", "0:v:0", "-map", "[atw]", "-map", "2:a:0",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
        "-metadata:s:a:0", "language=zho", "-metadata:s:a:0", "title=台配国语(B台)",
        "-metadata:s:a:1", "language=jpn", "-metadata:s:a:1", "title=网飞原声(B日)",
        "-shortest", "-movflags", "+faststart",
        out_path,
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=60)
    return out_path


# ----------------------------------------------------------------------
# Subtitle & Danmaku JSON Parsers
# ----------------------------------------------------------------------

_TAG_STRIP = re.compile(r"\{[^}]*\}")
_COLOR_RE = re.compile(r"\\c&H([0-9A-Fa-f]{6})&")


def _parse_ass_color_to_hex(rest: str) -> str:
    m = _COLOR_RE.search(rest)
    if not m:
        return "#FFFFFF"
    bgr = m.group(1)
    # ASS &HBBGGRR& -> #RRGGBB
    return f"#{bgr[4:6]}{bgr[2:4]}{bgr[0:2]}"


def load_subtitles_json(b_ep: int, src: str = "tw") -> List[Dict[str, Any]]:
    if src == "ref":
        local_idx = _load_json(os.path.join(REPORTS_DIR, "local_assets_index.json"), {})
        ref_path = (local_idx.get(str(b_ep)) or {}).get("b_ref_ass", "")
        if not ref_path or not os.path.exists(ref_path):
            return []
        ass_path = ref_path
        srt_path = ""
    else:
        ass_path = os.path.join(REPO_ROOT, "output", "subtitles", f"EP{b_ep:04d}_tw.ass")
        srt_path = os.path.join(REPO_ROOT, "output", "subtitles", f"EP{b_ep:04d}_tw.srt")

    events: List[Dict[str, Any]] = []
    if ass_path and os.path.exists(ass_path):
        script = AssScript.from_file(ass_path)
        # Skip danmaku-sized files when loading dialogue reference subtitles
        if src == "ref" and len(script.events) > 2500:
            return []
        for ev in script.events:
            if ev.kind.lower() != "dialogue":
                continue
            parts = ev.rest.split(",", 6)
            raw_txt = parts[6] if len(parts) >= 7 else ev.rest
            txt = _TAG_STRIP.sub("", raw_txt).replace("\\N", "\n").replace("\\n", "\n").strip()
            if txt:
                events.append({"s": round(ev.start, 2), "e": round(ev.end, 2), "t": txt})
    elif srt_path and os.path.exists(srt_path):
        script = SrtScript.from_file(srt_path)
        for ev in script.events:
            events.append({"s": round(ev.start, 2), "e": round(ev.end, 2), "t": ev.text})
    return events


def load_danmaku_json(b_ep: int, src: str, start: float, end: float) -> List[Dict[str, Any]]:
    fname = f"EP{b_ep:04d}_danmaku_{'tw' if src == 'tw' else 'jp'}.ass"
    path = os.path.join(REPO_ROOT, "output", "danmaku", fname)
    if not os.path.exists(path):
        return []
    script = AssScript.from_file(path)
    out: List[Dict[str, Any]] = []
    for ev in script.events:
        if ev.kind.lower() != "dialogue":
            continue
        if ev.end < start - 1.0 or ev.start > end + 1.0:
            continue
        parts = ev.rest.split(",", 6)
        raw_txt = parts[6] if len(parts) >= 7 else ev.rest
        mode = "scroll"
        if "\\pos(" in raw_txt:
            mode = "top"
        color = _parse_ass_color_to_hex(raw_txt)
        txt = _TAG_STRIP.sub("", raw_txt).replace("\\N", " ").strip()
        if txt:
            out.append({
                "s": round(ev.start, 2),
                "e": round(ev.end, 2),
                "t": txt[:80],
                "c": color,
                "m": mode,
            })
    return out[:600]


# ----------------------------------------------------------------------
# HTTP Request Handler
# ----------------------------------------------------------------------

class StudioHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        logger.info("%s - %s", self.address_string(), fmt % args)

    def _send_json(self, obj: Any, status: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: str, content_type: str, download_name: Optional[str] = None) -> None:
        if not os.path.exists(path):
            self.send_error(404)
            return
        size = os.path.getsize(path)
        rng = self.headers.get("Range")
        start = 0
        end = size - 1
        status = 200
        if rng:
            m = re.match(r"bytes=(\d+)-(\d*)", rng)
            if m:
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else size - 1
                end = min(end, size - 1)
                status = 206

        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if download_name:
            self.send_header("Content-Disposition", f'attachment; filename="{download_name}"')
        self.end_headers()

        with open(path, "rb") as fh:
            fh.seek(start)
            remaining = length
            while remaining > 0:
                buf = fh.read(min(65536, remaining))
                if not buf:
                    break
                try:
                    self.wfile.write(buf)
                except (BrokenPipeError, ConnectionResetError):
                    break
                remaining -= len(buf)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        def _q_int(k: str, default: int = 0) -> int:
            try:
                return int(qs.get(k, [str(default)])[0])
            except ValueError:
                return default

        def _q_float(k: str, default: float = 0.0) -> float:
            try:
                return float(qs.get(k, [str(default)])[0])
            except ValueError:
                return default

        def _q_str(k: str, default: str = "") -> str:
            return qs.get(k, [default])[0]

        try:
            if path in ("/", "/index.html"):
                self._send_file(os.path.join(STATIC_DIR, "index.html"), "text/html; charset=utf-8")
                return

            if path == "/api/episodes":
                self._send_json({"episodes": get_episodes_catalog()})
                return

            if path == "/api/video-clip":
                ep = _q_int("ep")
                start = _q_float("start", 0.0)
                dur = _q_float("dur", 25.0)
                clip_path = ensure_video_clip(ep, start, dur)
                self._send_file(clip_path, "video/mp4")
                return

            if path == "/api/audio-clip":
                ep = _q_int("ep")
                track = _q_str("track", "tw")
                start = _q_float("start", 0.0)
                dur = _q_float("dur", 25.0)
                wav_path = ensure_audio_clip(ep, track, start, dur)
                self._send_file(wav_path, "audio/wav")
                return

            if path == "/api/waveform":
                ep = _q_int("ep")
                start = _q_float("start", 0.0)
                dur = _q_float("dur", 25.0)
                tw_tr = _q_str("tw_track", "tw")
                wf = compute_dual_waveform(ep, start, dur, tw_track=tw_tr)
                self._send_json(wf)
                return

            if path == "/api/subtitles":
                ep = _q_int("ep")
                src = _q_str("src", "tw")
                self._send_json({"events": load_subtitles_json(ep, src)})
                return

            if path == "/api/danmaku":
                ep = _q_int("ep")
                src = _q_str("src", "tw")
                start = _q_float("start", 0.0)
                end = _q_float("end", 30.0)
                self._send_json({"events": load_danmaku_json(ep, src, start, end)})
                return

            if path == "/api/qa-plot":
                ep = _q_int("ep")
                plot_p = os.path.join(REPORTS_DIR, "plots", f"EP{ep:04d}_sync_qa.png")
                self._send_file(plot_p, "image/png")
                return

            if path == "/api/export-mux":
                ep = _q_int("ep")
                start = _q_float("start", 0.0)
                dur = _q_float("dur", 25.0)
                off = _q_int("offset_ms", 0)
                mp4_path = export_muxed_clip(ep, start, dur, off)
                self._send_file(mp4_path, "video/mp4", download_name=os.path.basename(mp4_path))
                return

            self.send_error(404)
        except Exception as exc:
            logger.exception("Request error for %s", path)
            self._send_json({"error": str(exc)}, status=500)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
        data = json.loads(body or "{}")

        if parsed.path == "/api/review":
            ep = str(data.get("b_ep", ""))
            verdict = data.get("verdict", "PASS")
            offset_ms = int(data.get("offset_ms", 0))
            note = str(data.get("note", ""))
            rev_path = os.path.join(REPORTS_DIR, "human_reviews.json")
            reviews = _load_json(rev_path, {})
            reviews[ep] = {
                "verdict": verdict,
                "observed_offset_ms": offset_ms,
                "note": note,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
            os.makedirs(REPORTS_DIR, exist_ok=True)
            with open(rev_path, "w", encoding="utf-8") as fh:
                json.dump(reviews, fh, indent=2, ensure_ascii=False)
            self._send_json({"ok": True, "review": reviews[ep]})
            return

        self.send_error(404)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    parser = argparse.ArgumentParser(description="Conan AV Sync Studio Web Server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    os.makedirs(CLIPS_DIR, exist_ok=True)
    server = ThreadingHTTPServer((args.host, args.port), StudioHandler)
    print(f"Conan AV Sync Studio running at http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down Conan AV Sync Studio.")
        server.shutdown()


if __name__ == "__main__":
    main()
