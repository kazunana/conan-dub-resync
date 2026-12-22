#!/usr/bin/env python3
"""
根据偏移值把 A 源 ASS 字幕 / 弹幕调整到 B 日（NetflixJP）时间轴。
- 普通集: A 源 1 集 ASS → 应用 shift → B 日 ASS
- 拆分集: A 源多集 ASS 按前一分片精确时长累加 time_offset 合并 → 应用 shift → B 日 ASS
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from typing import List, Optional, Sequence, Tuple

MEDIA_EXTS = (".mp3", ".m4a", ".wav", ".flac", ".mp4", ".mkv")


def parse_shift_file(path: str) -> List[Tuple[float, float, float]]:
    """解析偏移值文件，返回 [(start, end, shift), ...]"""
    segments: List[Tuple[float, float, float]] = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line.startswith("#") or not line:
                continue
            parts = line.split()
            if len(parts) >= 3:
                segments.append((float(parts[0]), float(parts[1]), float(parts[2])))
    return segments


def time_to_seconds(time_str: str) -> float:
    """H:MM:SS.cc → 秒"""
    parts = time_str.split(":")
    if len(parts) == 3:
        h, m, s = parts
        return int(h) * 3600 + int(m) * 60 + float(s)
    elif len(parts) == 2:
        m, s = parts
        return int(m) * 60 + float(s)
    return float(time_str)


def seconds_to_time(sec: float) -> str:
    """秒 → H:MM:SS.cc"""
    if sec < 0:
        sec = 0.0
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h:d}:{m:02d}:{s:05.2f}"


def get_shift(segments: Sequence[Tuple[float, float, float]], t: float) -> float:
    """根据时间 t 找到对应的 shift 值"""
    if not segments:
        return 0.0
    if t < segments[0][0]:
        return segments[0][2]
    if t >= segments[-1][1]:
        return segments[-1][2]
    for start, end, shift in segments:
        if start <= t <= end:
            return shift
    for i in range(len(segments) - 1):
        if segments[i][1] < t < segments[i + 1][0]:
            return segments[i][2]
    return segments[-1][2]


def shift_ass_line(
    line: str,
    segments: Sequence[Tuple[float, float, float]],
    time_offset: float = 0.0,
    *,
    max_duration: Optional[float] = None,
    drop_out_of_bounds: bool = False,
) -> Optional[str]:
    """调整一行 ASS 事件（Dialogue / Comment）的时间。

    当 ``drop_out_of_bounds=True`` 时：
      - 若 ``new_end <= 0``（完全落入片头裁除区），返回 ``None`` 丢弃；
      - 若 ``max_duration`` 给定且 ``new_start >= max_duration``（超尾），返回 ``None`` 丢弃；
      - 若 ``new_start < 0 < new_end``，将 ``new_start`` 钳制到 ``0.0``；
      - 若 ``max_duration`` 给定且 ``new_end > max_duration``，将 ``new_end`` 钳制到 ``max_duration``。
    """
    match = re.match(r"((?:Dialogue|Comment):\s*-?\d+,\s*)([\d:.]+),\s*([\d:.]+)(.*)", line)
    if not match:
        return line
    prefix = match.group(1)
    start_str = match.group(2)
    end_str = match.group(3)
    rest = match.group(4)

    start = time_to_seconds(start_str) + time_offset
    end = time_to_seconds(end_str) + time_offset

    start_shift = get_shift(segments, start)
    end_shift = get_shift(segments, end)

    new_start = start + start_shift
    new_end = end + end_shift

    if drop_out_of_bounds:
        if new_end <= 0.0:
            return None
        if max_duration is not None and new_start >= max_duration:
            return None
        if new_start < 0.0:
            new_start = 0.0
        if max_duration is not None and new_end > max_duration:
            new_end = max_duration
        if new_end <= new_start:
            return None
    else:
        if new_end < 0.0:
            new_end = 0.0
        if new_start < 0.0:
            new_start = 0.0
        if max_duration is not None:
            new_start = min(new_start, max_duration)
            new_end = min(new_end, max_duration)

    return f"{prefix}{seconds_to_time(new_start)},{seconds_to_time(new_end)}{rest}"


def read_ass_header(lines: Sequence[str]) -> List[str]:
    """读取 ASS 头部（到 [Events] 及 Format 行为止）"""
    header: List[str] = []
    for i, line in enumerate(lines):
        header.append(line)
        if line.strip().lower() == "[events]":
            if i + 1 < len(lines) and lines[i + 1].strip().lower().startswith("format:"):
                header.append(lines[i + 1])
            break
    return header


def read_ass_events(lines: Sequence[str]) -> List[str]:
    """读取 ASS 事件行（Dialogue/Comment 行）"""
    in_events = False
    events: List[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.lower() == "[events]":
            in_events = True
            continue
        if in_events and (stripped.startswith("Dialogue:") or stripped.startswith("Comment:")):
            events.append(line)
    return events


def probe_media_duration_for_ass(
    ass_path: str,
    *,
    ffprobe_path: str = "ffprobe",
) -> float:
    """探测与 *ass_path* 同基名的媒体文件时长（秒）。"""
    stem, _ = os.path.splitext(ass_path)
    for ext in MEDIA_EXTS:
        media_path = stem + ext
        if os.path.exists(media_path):
            r = subprocess.run(
                [
                    ffprobe_path, "-v", "quiet",
                    "-show_entries", "format=duration",
                    "-of", "csv=p=0",
                    media_path,
                ],
                capture_output=True,
                text=True,
            )
            raw = r.stdout.strip()
            if raw and raw != "N/A":
                return float(raw)
    return 0.0


def merge_and_shift_ass_files(
    ass_files: Sequence[str],
    segments: Sequence[Tuple[float, float, float]],
    output_path: str,
    *,
    part_durations: Optional[Sequence[float]] = None,
    max_duration: Optional[float] = None,
    drop_out_of_bounds: bool = False,
    ffprobe_path: str = "ffprobe",
) -> int:
    """将单个或多个拆分集 ASS 合并并应用分段偏移，写入 *output_path*。

    多片合并时（``i > 0``），严格累加**前一分片 ``i - 1``** 的时长到 ``time_offset``。
    返回写入的事件行数。
    """
    if not ass_files:
        raise ValueError("ass_files cannot be empty")

    header: Optional[List[str]] = None
    all_events: List[str] = []
    time_offset = 0.0

    for i, ass_path in enumerate(ass_files):
        if i > 0:
            # 关键修复：累加前一分片 i - 1 的时长（绝非当前分片 i）
            if part_durations is not None:
                prev_dur = float(part_durations[i - 1])
            else:
                prev_dur = probe_media_duration_for_ass(
                    ass_files[i - 1], ffprobe_path=ffprobe_path
                )
            time_offset += prev_dur

        with open(ass_path, encoding="utf-8-sig") as f:
            lines = f.read().splitlines()

        if header is None:
            header = read_ass_header(lines)

        events = read_ass_events(lines)
        for event in events:
            shifted = shift_ass_line(
                event,
                segments,
                time_offset,
                max_duration=max_duration,
                drop_out_of_bounds=drop_out_of_bounds,
            )
            if shifted is not None:
                all_events.append(shifted)

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w", encoding="utf-8-sig") as f:
        f.write("\n".join(header or []))
        f.write("\n")
        f.write("\n".join(all_events))
        f.write("\n")

    return len(all_events)


def process_episode(b_ep, base_dir, mapping):
    """处理单集：把 A 日 ASS 调整到 B 日时间轴"""
    a_dir = os.path.join(base_dir, "A日")
    shift_dir = os.path.join(base_dir, "偏移值")
    out_dir = os.path.join(base_dir, "输出")
    os.makedirs(out_dir, exist_ok=True)

    a_eps = mapping.get(str(b_ep), [b_ep])
    if not isinstance(a_eps, list):
        a_eps = [a_eps]

    # 读取偏移值
    shift_path = os.path.join(shift_dir, f"EP{b_ep}_shift.txt")
    if not os.path.exists(shift_path):
        return False, "偏移值文件不存在"
    segments = parse_shift_file(shift_path)
    if not segments:
        return False, "偏移值为空"

    # 读取 A 日 ASS 文件
    ass_files = []
    for a_ep in a_eps:
        for f in sorted(os.listdir(a_dir)):
            if f.startswith(f"{a_ep}-") and f.endswith(".ass"):
                ass_files.append(os.path.join(a_dir, f))
                break

    if not ass_files:
        return False, "A日ASS文件不存在"

    out_path = os.path.join(out_dir, f"EP{b_ep}.ass")
    count = merge_and_shift_ass_files(ass_files, segments, out_path)

    if len(ass_files) == 1:
        return True, f"EP{b_ep}: {count}行 → {out_path}"
    return True, f"EP{b_ep}(拆分{len(ass_files)}集): {count}行 → {out_path}"


def main():
    base_dir = sys.argv[1] if len(sys.argv) > 1 else "."
    ep_start = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    ep_end = int(sys.argv[3]) if len(sys.argv) > 3 else 123

    mapping_path = os.path.join(base_dir, "映射表", "b_to_a_mapping.json")
    with open(mapping_path, encoding="utf-8") as f:
        mapping = json.load(f)

    success = 0
    failed = 0
    for ep in range(ep_start, ep_end + 1):
        ok, msg = process_episode(ep, base_dir, mapping)
        if ok:
            success += 1
            print(f"[OK] {msg}")
        else:
            failed += 1
            print(f"[SKIP] EP{ep}: {msg}")

    print(f"\n完成: {success}成功, {failed}跳过")


if __name__ == "__main__":
    main()
