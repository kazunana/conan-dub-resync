#!/usr/bin/env python3
"""
根据偏移值把 A 源 ASS 字幕 / 弹幕调整到 B 日（NetflixJP）时间轴。
- 普通集: A 源 1 集 ASS → 应用 shift → B 日 ASS
- 拆分集: A 源多集 ASS 按前一分片精确时长累加 time_offset 合并 → 应用 shift → B 日 ASS
"""
from __future__ import annotations

import argparse
import json
import logging
import math
import os
import re
import subprocess
import sys
from typing import Dict, List, Optional, Sequence, Tuple, Union

logger = logging.getLogger(__name__)

MEDIA_EXTS = (
    ".mp3", ".m4a", ".wav", ".flac", ".aac", ".ogg", ".wma",
    ".mp4", ".mkv", ".mov", ".webm", ".ts",
)
ASS_EXTS = (".ass", ".ssa")
DEFAULT_FFPROBE_TIMEOUT = 30
_FALLBACK_ENCODINGS = ("utf-8-sig", "gb18030", "big5")


def parse_shift_file(path: str) -> List[Tuple[float, float, float]]:
    """解析偏移值文件，返回 [(start, end, shift), ...]"""
    segments: List[Tuple[float, float, float]] = []
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            parts = line.split()
            if len(parts) >= 3:
                try:
                    start, end, shift = float(parts[0]), float(parts[1]), float(parts[2])
                except ValueError:
                    continue
                if all(math.isfinite(v) for v in (start, end, shift)) and start <= end:
                    segments.append((start, end, shift))
    return segments


def time_to_seconds(time_str: str) -> float:
    """H:MM:SS.cc → 秒"""
    parts = time_str.split(":")
    if len(parts) == 3:
        h, m, s = parts
        return int(h) * 3600 + int(m) * 60 + float(s)
    if len(parts) == 2:
        m, s = parts
        return int(m) * 60 + float(s)
    return float(time_str)


def seconds_to_time(sec: float) -> str:
    """秒 → H:MM:SS.cc（使用整数厘秒舍入，避免 59.996 → 0:00:60.00 进位错误）"""
    if sec <= 0.0:
        return "0:00:00.00"
    total_cs = int(round(sec * 100))
    h, rem = divmod(total_cs, 360000)
    m, rem = divmod(rem, 6000)
    s, cs = divmod(rem, 100)
    return f"{h:d}:{m:02d}:{s:02d}.{cs:02d}"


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
        if new_end < new_start:
            new_end = new_start

    return f"{prefix}{seconds_to_time(new_start)},{seconds_to_time(new_end)}{rest}"


def _read_text_with_fallback(path: str) -> str:
    """读取 ASS 文本：仅当存在 UTF-16 BOM 时按 UTF-16 解码，否则依次尝试 UTF-8-SIG / GB18030 / Big5。"""
    with open(path, "rb") as f:
        raw = f.read()

    # UTF-16 without BOM silently decodes any even-length GB18030/Big5 bytes as mojibake.
    if raw.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        return raw.decode("utf-32")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")

    last_err: Optional[Exception] = None
    for enc in _FALLBACK_ENCODINGS:
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, UnicodeError) as exc:
            last_err = exc
    raise UnicodeDecodeError(
        "utf-8-sig", b"", 0, 1, f"Unable to decode {path}: {last_err}"
    )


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
        if stripped.startswith("[") and stripped.endswith("]"):
            in_events = stripped.lower() == "[events]"
            continue
        if in_events and (stripped.startswith("Dialogue:") or stripped.startswith("Comment:")):
            events.append(line)
    return events


def probe_media_duration_for_ass(
    ass_path: str,
    *,
    ffprobe_path: str = "ffprobe",
    timeout: int = DEFAULT_FFPROBE_TIMEOUT,
) -> float:
    """探测与 *ass_path* 同基名的媒体文件时长（秒）。"""
    stem, _ = os.path.splitext(ass_path)
    for ext in MEDIA_EXTS:
        media_path = stem + ext
        if os.path.isfile(media_path):
            try:
                r = subprocess.run(
                    [
                        ffprobe_path, "-v", "quiet",
                        "-show_entries", "format=duration",
                        "-of", "csv=p=0",
                        media_path,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                )
            except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
                logger.warning("ffprobe failed for %s: %s", media_path, exc)
                return 0.0
            if r.returncode != 0:
                continue
            raw = r.stdout.strip()
            if raw and raw != "N/A":
                try:
                    return float(raw)
                except ValueError:
                    continue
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
    if part_durations is not None and len(part_durations) < len(ass_files) - 1:
        raise ValueError(
            f"part_durations length ({len(part_durations)}) must be >= len(ass_files) - 1 "
            f"({len(ass_files) - 1})"
        )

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
            if prev_dur <= 0.0:
                logger.warning(
                    "Split part %d predecessor '%s' has non-positive duration (%.3fs); "
                    "time_offset may be inaccurate",
                    i, ass_files[i - 1], prev_dur,
                )
            time_offset += prev_dur

        lines = _read_text_with_fallback(ass_path).splitlines()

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
    out_lines = list(header or []) + all_events
    with open(output_path, "w", encoding="utf-8-sig") as f:
        f.write("\n".join(out_lines))
        f.write("\n")

    return len(all_events)


def _find_ass_for_episode(a_dir: str, a_ep: Union[int, str], entries: Sequence[str]) -> Optional[str]:
    """在 *entries*（已排序目录文件名列表）中查找对应 *a_ep* 的 ASS/SSA 文件。"""
    ep_str = str(a_ep)
    # 1. Conan B站标准命名：{a_ep}-标题.ass
    for name in entries:
        low = name.lower()
        if name.startswith(f"{ep_str}-") and low.endswith(ASS_EXTS):
            return os.path.join(a_dir, name)
    # 2. 兼容 EP{a_ep} 前缀命名
    ep_re = re.compile(rf"^EP?0*{re.escape(ep_str)}(?:[-._\s]|$)", re.IGNORECASE)
    for name in entries:
        stem, ext = os.path.splitext(name)
        if ext.lower() in ASS_EXTS and ep_re.match(stem):
            return os.path.join(a_dir, name)
    return None


def process_episode(
    b_ep: int,
    base_dir: str,
    mapping: Dict,
    *,
    max_duration: Optional[float] = None,
    drop_out_of_bounds: bool = False,
) -> Tuple[bool, str]:
    """处理单集：把 A 日 ASS 调整到 B 日时间轴"""
    a_dir = os.path.join(base_dir, "A日")
    shift_dir = os.path.join(base_dir, "偏移值")
    out_dir = os.path.join(base_dir, "输出")

    if not os.path.isdir(a_dir):
        return False, f"A日目录不存在: {a_dir}"

    a_eps = mapping.get(str(b_ep), mapping.get(b_ep, [b_ep]))
    if not isinstance(a_eps, list):
        a_eps = [a_eps]

    # 读取偏移值
    shift_path = os.path.join(shift_dir, f"EP{b_ep}_shift.txt")
    if not os.path.isfile(shift_path):
        return False, "偏移值文件不存在"
    try:
        segments = parse_shift_file(shift_path)
    except Exception as exc:
        return False, f"偏移值解析失败: {exc}"
    if not segments:
        return False, "偏移值为空"

    # 读取 A 日 ASS 文件（拆分集要求所有分片全部存在，禁止静默缺片）
    dir_entries = sorted(os.listdir(a_dir))
    ass_files: List[str] = []
    missing_eps: List[Union[int, str]] = []
    for a_ep in a_eps:
        found = _find_ass_for_episode(a_dir, a_ep, dir_entries)
        if found:
            ass_files.append(found)
        else:
            missing_eps.append(a_ep)

    if missing_eps:
        if not ass_files:
            return False, "A日ASS文件不存在"
        return False, f"拆分集缺少A日ASS分片: {missing_eps}"

    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"EP{b_ep}.ass")
    try:
        count = merge_and_shift_ass_files(
            ass_files,
            segments,
            out_path,
            max_duration=max_duration,
            drop_out_of_bounds=drop_out_of_bounds,
        )
    except Exception as exc:
        return False, f"应用偏移失败: {exc}"

    if len(ass_files) == 1:
        return True, f"EP{b_ep}: {count}行 → {out_path}"
    return True, f"EP{b_ep}(拆分{len(ass_files)}集): {count}行 → {out_path}"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="根据偏移值将 A 源 ASS 字幕 / 弹幕对齐到 B 日时间轴（支持拆分集多片合并）。"
    )
    parser.add_argument(
        "base_dir",
        nargs="?",
        default=".",
        help="项目目录（包含 A日/、偏移值/、映射表/，默认当前目录）",
    )
    parser.add_argument("ep_start", nargs="?", type=int, default=1, help="起始集号（默认 1）")
    parser.add_argument("ep_end", nargs="?", type=int, default=123, help="结束集号（默认 123）")
    parser.add_argument(
        "--mapping",
        default=None,
        help="映射表 JSON 路径（默认 <base_dir>/映射表/b_to_a_mapping.json）",
    )
    parser.add_argument(
        "--max-duration",
        type=float,
        default=None,
        help="目标最大时长（秒），用于超尾钳制或丢弃",
    )
    parser.add_argument(
        "--drop-out-of-bounds",
        action="store_true",
        help="丢弃完全落入片头裁除区或超尾区的事件",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if not os.path.isdir(args.base_dir):
        print(f"Error: Base directory not found: {args.base_dir}", file=sys.stderr)
        return 1

    if args.ep_start > args.ep_end:
        print(
            f"Error: ep_start ({args.ep_start}) > ep_end ({args.ep_end})",
            file=sys.stderr,
        )
        return 1

    if args.max_duration is not None and args.max_duration <= 0:
        print(
            f"Error: --max-duration must be > 0, got {args.max_duration}",
            file=sys.stderr,
        )
        return 1

    mapping_path = args.mapping or os.path.join(args.base_dir, "映射表", "b_to_a_mapping.json")
    if not os.path.isfile(mapping_path):
        print(f"Error: Mapping file not found: {mapping_path}", file=sys.stderr)
        return 1

    try:
        with open(mapping_path, encoding="utf-8") as f:
            mapping = json.load(f)
        if not isinstance(mapping, dict):
            raise ValueError("mapping JSON root must be an object")
    except Exception as exc:
        print(f"Error loading mapping file '{mapping_path}': {exc}", file=sys.stderr)
        return 1

    success = 0
    failed = 0
    for ep in range(args.ep_start, args.ep_end + 1):
        ok, msg = process_episode(
            ep,
            args.base_dir,
            mapping,
            max_duration=args.max_duration,
            drop_out_of_bounds=args.drop_out_of_bounds,
        )
        if ok:
            success += 1
            print(f"[OK] {msg}")
        else:
            failed += 1
            print(f"[SKIP] EP{ep}: {msg}")

    print(f"\n完成: {success}成功, {failed}跳过")
    return 1 if failed > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
