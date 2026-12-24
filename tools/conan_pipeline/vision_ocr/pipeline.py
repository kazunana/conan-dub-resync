#!/usr/bin/env python3
"""
High-accuracy, fine-grained hardsub OCR pipeline for 480P/720P Detective Conan videos.
Features:
  1. Adaptive letterbox detection + bottom subtitle ROI + bottom-right watermark masking.
  2. Fast ffmpeg piped ROI decoding at configurable FPS (default 8fps = 125ms granularity).
  3. White-text HSV foreground mask change detection (robust to background motion).
  4. Multi-frame representative sampling (up to 3 frames/segment) + Lanczos upscaling.
  5. Batched Apple Vision (ANE via Swift CLI) or RapidOCR (ONNXRuntime) recognition.
  6. Confidence-weighted multi-frame voting + adjacent duplicate merging -> SRT/ASS/JSON output.
"""
import argparse
import concurrent.futures
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

_MODULE_DIR = Path(__file__).resolve().parent
_VISION_SWIFT = _MODULE_DIR / "vision_ocr.swift"
_VISION_BIN_DEFAULT = _MODULE_DIR / ".bin" / "vision_ocr"
_COMPILE_LOCK = threading.Lock()


def _resolve_bin(name: str) -> str:
    return shutil.which(name) or f"/opt/homebrew/bin/{name}"


FFMPEG_BIN = _resolve_bin("ffmpeg")
FFPROBE_BIN = _resolve_bin("ffprobe")


def ensure_vision_binary(bin_path: Optional[Path] = None) -> Path:
    """Compile ``vision_ocr.swift`` on demand into a native arm64 binary (cached)."""
    target = Path(bin_path) if bin_path else _VISION_BIN_DEFAULT
    with _COMPILE_LOCK:
        if (
            target.exists()
            and os.access(target, os.X_OK)
            and target.stat().st_mtime >= _VISION_SWIFT.stat().st_mtime
        ):
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp_bin = target.with_suffix(".tmp")
        cmd = [
            "swiftc", "-O",
            str(_VISION_SWIFT),
            "-o", str(tmp_bin),
            "-framework", "Vision",
            "-framework", "AppKit",
        ]
        subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=120)
        os.replace(tmp_bin, target)
        return target


def probe_video(video_path: str) -> tuple[int, int, float]:
    cmd = [
        FFPROBE_BIN, "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,duration:format=duration",
        "-of", "json", video_path,
    ]
    out = subprocess.check_output(cmd, text=True, timeout=30)
    data = json.loads(out)
    info = data["streams"][0]
    dur_raw = info.get("duration") or (data.get("format") or {}).get("duration")
    if not dur_raw or dur_raw == "N/A":
        raise RuntimeError(f"Could not determine video duration for {video_path}")
    return int(info["width"]), int(info["height"]), float(dur_raw)


def detect_roi(video_path: str, w: int, h: int, duration: float) -> tuple[int, int, int, int]:
    """
    Sample ~20 evenly spaced frames to robustly locate bottom content edge y_bot
    (handling both 16:9 letterbox and 4:3 full-height 480P/720P videos).
    Returns (x1, y1, roi_w, roi_h).
    """
    sample_ts = np.linspace(duration * 0.08, duration * 0.92, 18)
    y_bots = []
    for ts in sample_ts:
        cmd = [
            FFMPEG_BIN, "-v", "error", "-ss", f"{ts:.2f}", "-i", video_path,
            "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-",
        ]
        raw = subprocess.check_output(cmd)
        if len(raw) != w * h:
            continue
        gray = np.frombuffer(raw, dtype=np.uint8).reshape((h, w))
        row_mean = gray.mean(axis=1)
        # Skip nearly black frames
        if row_mean.max() < 20.0:
            continue
        y_bot = h
        for y in range(h - 1, int(h * 0.5), -1):
            if row_mean[y] > 12.0:
                y_bot = y + 1
                break
        y_bots.append(y_bot)

    med_y_bot = int(np.median(y_bots)) if y_bots else h
    # Bottom subtitle band sits in ~14.8% of frame height above med_y_bot
    # Enforce even coordinates/dimensions for yuv420p crop alignment!
    y1 = max(0, (med_y_bot - int(h * 0.148)) & ~1)
    y2 = min(h, (med_y_bot + 4) & ~1)
    # Mask bottom-right "名侦探柯南" watermark (starts at ~0.825 * w)
    x1 = 0
    roi_w = int(w * 0.825) & ~1
    roi_h = (y2 - y1) & ~1
    return x1, y1, roi_w, roi_h


def white_text_mask(bgr: np.ndarray) -> np.ndarray:
    """
    Extract binary mask of white/light subtitle strokes with dark outline/contrast
    in their local 7x7 neighborhood (rejects flat white clouds/walls/shirts).
    """
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    v = hsv[:, :, 2]
    s = hsv[:, :, 1]
    white = (v >= 188) & (s <= 68)
    # Dark outline/shadow exists within 7x7 neighborhood of genuine hardsub strokes
    local_min = cv2.erode(v, np.ones((7, 7), np.uint8))
    has_outline = local_min <= 135
    mask = (white & has_outline).astype(np.uint8)
    if mask.any():
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    return mask


def mask_iou(a: np.ndarray, b: np.ndarray) -> float:
    inter = int(np.logical_and(a, b).sum())
    union = int(np.logical_or(a, b).sum())
    if union == 0:
        return 1.0
    return inter / union


@dataclass
class Segment:
    start_idx: int
    end_idx: int
    start_t: float
    end_t: float
    rep_frames: list[tuple[float, np.ndarray]] = field(default_factory=list)
    text: str = ""
    confidence: float = 0.0


def extract_segments(
    video_path: str,
    roi: tuple[int, int, int, int],
    fps: float = 8.0,
    min_white_px: int = 80,
    iou_thresh: float = 0.52,
    min_dur: float = 0.24,
) -> list[Segment]:
    """
    Stream cropped ROI frames via ffmpeg at `fps`, detect subtitle presence & change
    using white-text foreground mask IoU, and keep up to 3 representative frames per segment.
    """
    x1, y1, rw, rh = roi
    # Scale white pixel threshold smoothly for 720P/1080P while keeping 480P exact (~80px)
    eff_min_white = max(55, int(round(min_white_px * max(1.0, (rw * rh) / 42000.0))))
    vf = f"fps={fps},crop={rw}:{rh}:{x1}:{y1}"
    cmd = [
        FFMPEG_BIN, "-v", "error", "-i", video_path,
        "-vf", vf, "-f", "rawvideo", "-pix_fmt", "bgr24", "-",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, bufsize=rw * rh * 3 * 16)
    assert proc.stdout is not None

    frame_bytes = rw * rh * 3
    dt = 1.0 / fps
    segments: list[Segment] = []

    cur_start: Optional[int] = None
    cur_frames: list[tuple[int, np.ndarray]] = []
    cur_ref_mask: Optional[np.ndarray] = None
    empty_streak = 0
    # Allow 1-frame transient dropout without splitting
    max_gap_frames = 1 if fps >= 5.0 else 0

    def flush_segment(end_idx: int):
        nonlocal cur_start, cur_frames, cur_ref_mask
        if cur_start is not None and cur_frames:
            t0 = cur_start * dt
            t1 = (end_idx + 1) * dt
            if (t1 - t0) >= min_dur:
                n = len(cur_frames)
                if n == 1:
                    picks = [0]
                elif n == 2:
                    picks = [0, 1]
                elif n <= 5:
                    picks = [0, n // 2, n - 1]
                else:
                    # Avoid very first/last frame fade-in/out; include early, mid, late
                    picks = [max(0, int(n * 0.12)), n // 2, min(n - 1, int(n * 0.85))]
                    picks = sorted(set(picks))
                reps = [(cur_frames[p][0] * dt, cur_frames[p][1]) for p in picks]
                segments.append(Segment(
                    start_idx=cur_start,
                    end_idx=end_idx,
                    start_t=t0,
                    end_t=t1,
                    rep_frames=reps,
                ))
        cur_start = None
        cur_frames = []
        cur_ref_mask = None

    idx = 0
    while True:
        buf = proc.stdout.read(frame_bytes)
        if len(buf) < frame_bytes:
            break
        frame = np.frombuffer(buf, dtype=np.uint8).reshape((rh, rw, 3)).copy()
        # Focus mask check on central horizontal band (avoid edge artifacts)
        m = white_text_mask(frame)
        white_px = int(m[:, int(rw * 0.04):int(rw * 0.96)].sum())

        if white_px < eff_min_white:
            if cur_start is not None:
                empty_streak += 1
                if empty_streak > max_gap_frames:
                    flush_segment(cur_frames[-1][0])
                    empty_streak = 0
        else:
            empty_streak = 0
            if cur_start is None:
                cur_start = idx
                cur_frames = [(idx, frame)]
                cur_ref_mask = m
            else:
                assert cur_ref_mask is not None
                sim = mask_iou(cur_ref_mask, m)
                if sim >= iou_thresh:
                    cur_frames.append((idx, frame))
                    # Update reference mask occasionally for slow background bleed
                    if len(cur_frames) % 8 == 0:
                        cur_ref_mask = m
                else:
                    # Subtitle changed directly to a new line
                    flush_segment(cur_frames[-1][0])
                    cur_start = idx
                    cur_frames = [(idx, frame)]
                    cur_ref_mask = m
        idx += 1

    if cur_start is not None and cur_frames:
        flush_segment(cur_frames[-1][0])
    proc.stdout.close()
    proc.wait()
    return segments


def preprocess_roi_frame(frame: np.ndarray, scale: float = 2.0, sharpen: bool = False) -> np.ndarray:
    if scale > 1.0:
        out = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_LANCZOS4)
    else:
        out = frame
    if sharpen:
        blur = cv2.GaussianBlur(out, (0, 0), 1.1)
        out = cv2.addWeighted(out, 1.45, blur, -0.45, 0)
    return out


def _run_vision_worker(paths: list[str], vision_bin: Optional[Path] = None) -> dict[str, tuple[str, float]]:
    if not paths:
        return {}
    bin_path = ensure_vision_binary(vision_bin)
    proc = subprocess.Popen(
        [str(bin_path), "--stdin", "--langs", "zh-Hans,zh-Hant,en-US"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    stdout_data, _ = proc.communicate("\n".join(paths) + "\n", timeout=600)
    res = {}
    for line in stdout_data.splitlines():
        line = line.strip()
        if not line:
            continue
        obj = json.loads(line)
        boxes = obj.get("boxes", [])
        # Keep boxes with reasonable vertical span (filter tiny background specks)
        good_boxes = [b for b in boxes if b["h"] >= 0.22 and b["confidence"] >= 0.25]
        if not good_boxes:
            good_boxes = [b for b in boxes if b["confidence"] >= 0.30]
        if good_boxes:
            # Sort left to right
            good_boxes.sort(key=lambda b: b["x"])
            text = " ".join(b["text"].strip() for b in good_boxes if b["text"].strip())
            conf = sum(b["confidence"] for b in good_boxes) / len(good_boxes)
        else:
            text, conf = "", 0.0
        res[obj["path"]] = (text, conf)
    proc.wait()
    return res


def run_ocr_vision(paths: list[str], workers: int = 3) -> dict[str, tuple[str, float]]:
    bin_path = ensure_vision_binary()
    if workers <= 1 or len(paths) < 40:
        return _run_vision_worker(paths, bin_path)
    chunks = [paths[i::workers] for i in range(workers)]
    merged = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(_run_vision_worker, ch, bin_path) for ch in chunks]
        for fut in futs:
            merged.update(fut.result())
    return merged


def run_ocr_rapidocr(paths: list[str]) -> dict[str, tuple[str, float]]:
    from rapidocr_onnxruntime import RapidOCR
    engine = RapidOCR()
    res = {}
    for p in paths:
        out, _ = engine(p)
        if out:
            out_sorted = sorted(out, key=lambda x: x[0][0][0])
            text = " ".join(r[1].strip() for r in out_sorted if r[1].strip())
            conf = sum(float(r[2]) for r in out_sorted) / len(out_sorted)
        else:
            text, conf = "", 0.0
        res[p] = (text, conf)
    return res


def norm_cmp(s: str) -> str:
    s = s.strip().replace("(", "（").replace(")", "）")
    return re.sub(r"[\s\u3000\"“”‘’'`.,，。！？!?·\-—_:：;；]+", "", s).lower()


def levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        curr = [i]
        for j, cb in enumerate(b, 1):
            curr.append(min(curr[-1] + 1, prev[j] + 1, prev[j - 1] + (0 if ca == cb else 1)))
        prev = curr
    return prev[-1]


def cjk_count(s: str) -> int:
    return sum(1 for ch in s if "\u4e00" <= ch <= "\u9fff")


def is_junk_text(s: str, conf: float) -> bool:
    ns = norm_cmp(s)
    if not ns:
        return True
    # Single non-CJK symbol or tiny low-conf artifact
    if len(ns) == 1 and cjk_count(ns) == 0:
        return True
    if len(ns) == 1 and conf < 0.45:
        return True
    # Pure punctuation/digits artifact
    if re.fullmatch(r"[\d\W_]+", ns) and len(ns) <= 2:
        return True
    return False


def vote_segment_text(candidates: list[tuple[str, float]]) -> tuple[str, float]:
    """Select best text from multi-frame OCR candidates via agreement + confidence."""
    valid = [(t.strip(), c) for t, c in candidates if not is_junk_text(t, c)]
    if not valid:
        return "", 0.0
    if len(valid) == 1:
        return valid[0]

    # Group by normalized text
    groups: dict[str, list[tuple[str, float]]] = {}
    for t, c in valid:
        k = norm_cmp(t)
        groups.setdefault(k, []).append((t, c))

    # Score each group: count * 1.5 + max_conf + slight bonus for clean CJK ratio
    def group_score(items: list[tuple[str, float]]) -> float:
        cnt = len(items)
        max_c = max(c for _, c in items)
        avg_c = sum(c for _, c in items) / cnt
        best_t = max(items, key=lambda x: x[1])[0]
        # Penalize obvious garbled symbols or trailing junk
        weird = sum(1 for ch in best_t if ch in "礻藦檸款家丨丿丶")
        return cnt * 1.2 + max_c * 1.0 + avg_c * 0.5 - weird * 0.35

    best_group = max(groups.values(), key=group_score)
    best_item = max(best_group, key=lambda x: (x[1], len(x[0])))
    return best_item


def merge_adjacent_segments(segments: list[Segment]) -> list[Segment]:
    """Merge consecutive segments with identical or near-identical subtitle text."""
    merged: list[Segment] = []
    for seg in segments:
        if not seg.text:
            continue
        if merged:
            prev = merged[-1]
            gap = seg.start_t - prev.end_t
            na, nb = norm_cmp(prev.text), norm_cmp(seg.text)
            if gap <= 0.45 and na and nb:
                dist = levenshtein(na, nb)
                max_len = max(len(na), len(nb))
                sim = 1.0 - dist / max(1, max_len)
                if sim >= 0.80 or (max_len >= 4 and (na in nb or nb in na)):
                    prev.end_t = max(prev.end_t, seg.end_t)
                    prev.end_idx = seg.end_idx
                    # Keep higher confidence / longer cleaner text
                    if seg.confidence > prev.confidence + 0.08 or (
                        abs(seg.confidence - prev.confidence) <= 0.08 and len(seg.text) > len(prev.text)
                    ):
                        prev.text = seg.text
                        prev.confidence = seg.confidence
                    continue
        merged.append(seg)
    return merged


def fmt_srt_time(t: float) -> str:
    ms = int(round(max(0.0, t) * 1000))
    hh = ms // 3600000
    ms %= 3600000
    mm = ms // 60000
    ms %= 60000
    ss = ms // 1000
    ms %= 1000
    return f"{hh:02d}:{mm:02d}:{ss:02d},{ms:03d}"


def write_srt(segments: list[Segment], path: Path):
    lines = []
    for i, s in enumerate(segments, 1):
        lines.append(f"{i}\n{fmt_srt_time(s.start_t)} --> {fmt_srt_time(s.end_t)}\n{s.text}\n")
    path.write_text("\n".join(lines), encoding="utf-8")


def run_pipeline(
    video_path: str,
    out_prefix: Path,
    engine: str = "vision",
    fps: float = 8.0,
    scale: float = 2.0,
    sharpen: bool = False,
    workers: int = 3,
    write_json: bool = True,
) -> dict:
    t_total0 = time.perf_counter()
    w, h, duration = probe_video(video_path)

    t0 = time.perf_counter()
    roi = detect_roi(video_path, w, h, duration)
    t_roi = time.perf_counter() - t0

    t0 = time.perf_counter()
    segments = extract_segments(video_path, roi, fps=fps)
    t_seg = time.perf_counter() - t0

    tmp_dir = Path(tempfile.mkdtemp(prefix="conan_ocr_"))
    try:
        t0 = time.perf_counter()
        all_paths = []
        seg_path_map: list[list[str]] = []
        for si, seg in enumerate(segments):
            spaths = []
            for fi, (_, frame) in enumerate(seg.rep_frames):
                proc_img = preprocess_roi_frame(frame, scale=scale, sharpen=sharpen)
                p = str(tmp_dir / f"s{si:04d}_f{fi}.png")
                cv2.imwrite(p, proc_img)
                all_paths.append(p)
                spaths.append(p)
            seg_path_map.append(spaths)
        t_prep = time.perf_counter() - t0

        t0 = time.perf_counter()
        if engine == "vision":
            ocr_map = run_ocr_vision(all_paths, workers=workers)
        elif engine == "rapidocr":
            ocr_map = run_ocr_rapidocr(all_paths)
        else:
            raise ValueError(f"Unsupported engine: {engine}")
        t_ocr = time.perf_counter() - t0
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    for seg, spaths in zip(segments, seg_path_map):
        cands = [ocr_map.get(p, ("", 0.0)) for p in spaths]
        seg.text, seg.confidence = vote_segment_text(cands)

    final_segs = merge_adjacent_segments(segments)
    t_total = time.perf_counter() - t_total0

    srt_path = Path(str(out_prefix) + ".srt")
    srt_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_srt = srt_path.with_suffix(".tmp.srt")
    write_srt(final_segs, tmp_srt)
    os.replace(tmp_srt, srt_path)

    meta = {
        "video": os.path.basename(video_path),
        "width": w,
        "height": h,
        "duration_s": round(duration, 2),
        "roi": {"x1": roi[0], "y1": roi[1], "w": roi[2], "h": roi[3]},
        "engine": engine,
        "fps": fps,
        "scale": scale,
        "sharpen": sharpen,
        "raw_segments": len(segments),
        "ocr_frames": len(all_paths),
        "final_segments": len(final_segs),
        "timing_s": {
            "roi_detect": round(t_roi, 2),
            "frame_scan": round(t_seg, 2),
            "prep_write": round(t_prep, 2),
            "ocr": round(t_ocr, 2),
            "total": round(t_total, 2),
        },
        "items": [
            {
                "start": round(s.start_t, 3),
                "end": round(s.end_t, 3),
                "text": s.text,
                "conf": round(s.confidence, 3),
            }
            for s in final_segs
        ],
    }
    if write_json:
        json_path = Path(str(out_prefix) + ".json")
        json_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


def ocr_video_to_srt(
    video_path: str,
    output_srt_path: str,
    *,
    fps: float = 8.0,
    scale: float = 2.0,
    workers: int = 3,
) -> dict:
    """High-level helper: run Apple Vision ANE OCR on *video_path* and write *output_srt_path*."""
    out_p = Path(output_srt_path)
    prefix = out_p.with_suffix("") if out_p.suffix.lower() == ".srt" else out_p
    meta = run_pipeline(
        video_path,
        prefix,
        engine="vision",
        fps=fps,
        scale=scale,
        workers=workers,
        write_json=False,
    )
    actual_srt = Path(str(prefix) + ".srt")
    if actual_srt != out_p:
        os.replace(actual_srt, out_p)
    return meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video", help="Input video path")
    ap.add_argument("-o", "--out-prefix", required=True, help="Output prefix (writes .srt and .json)")
    ap.add_argument("--engine", choices=["vision", "rapidocr"], default="vision")
    ap.add_argument("--fps", type=float, default=8.0)
    ap.add_argument("--scale", type=float, default=2.0)
    ap.add_argument("--sharpen", action="store_true")
    ap.add_argument("--workers", type=int, default=2)
    args = ap.parse_args()

    meta = run_pipeline(
        args.video,
        Path(args.out_prefix),
        engine=args.engine,
        fps=args.fps,
        scale=args.scale,
        sharpen=args.sharpen,
        workers=args.workers,
    )
    print(
        f"Done {meta['video']} [{meta['engine']}@{meta['fps']}fps]: "
        f"{meta['final_segments']} lines (from {meta['raw_segments']} raw segs, {meta['ocr_frames']} OCR frames) "
        f"in {meta['timing_s']['total']}s (scan={meta['timing_s']['frame_scan']}s, ocr={meta['timing_s']['ocr']}s)"
    )


if __name__ == "__main__":
    main()
