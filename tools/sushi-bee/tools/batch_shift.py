#!/usr/bin/env python3
"""
批量计算 A日→B日 偏移值（独立批处理脚本）。

用法:
    python tools/batch_shift.py <项目目录> [起始集] [结束集] [--sample-rate 12000]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

MIN_SAMPLE_RATE = 12000
DEFAULT_SAMPLE_RATE = 12000
DEFAULT_PROBE_INTERVAL = 0.5
DEFAULT_WINDOW = 30
DEFAULT_MAX_WINDOW = 60
DEFAULT_TIMEOUT = 900
DEFAULT_FFMPEG_TIMEOUT = 300
DEFAULT_FFPROBE_TIMEOUT = 30
DEFAULT_MAX_VALID_SHIFT = 65.0
DEFAULT_MAX_DIFF = 0.45

AUDIO_EXTS = (".mp3", ".m4a", ".wav", ".flac", ".aac", ".ogg", ".wma")

_SHIFT_LINE_RE = re.compile(
    r"(\d+:\d+:\d+\.\d+)-(\d+:\d+:\d+\.\d+):\s*shift:\s*"
    r"([0-9.e+-]+),\s*diff:\s*([0-9.e+-]+)"
)
_BROKEN_SPAN_RE = re.compile(
    r"Events from (\d+:\d+:\d+\.\d+) to (\d+:\d+:\d+\.\d+) will most likely be broken!"
)


def find_sushi_script(base_dir: Optional[str] = None) -> Optional[str]:
    """Locate sushi.py without relying on hardcoded machine paths."""
    env_path = os.environ.get("SUSHIBEE_SUSHI_SCRIPT")
    if env_path and os.path.isfile(env_path):
        return os.path.abspath(env_path)

    # 1. Bundled sushi.py at tools/sushi-bee/sushi.py
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    bundled = os.path.join(repo_root, "sushi.py")
    if os.path.isfile(bundled):
        return bundled

    # 2. Legacy layout fallbacks relative to base_dir
    if base_dir:
        for candidate in (
            os.path.join(base_dir, "工具", "sushi_src", "sushi.py"),
            os.path.join(os.path.dirname(os.path.abspath(base_dir)), "工具", "sushi_src", "sushi.py"),
        ):
            if os.path.isfile(candidate):
                return os.path.abspath(candidate)
    return None


def ffprobe(path: str, *, timeout: int = DEFAULT_FFPROBE_TIMEOUT) -> float:
    """Return media duration in seconds (0.0 if unavailable/N/A)."""
    if not os.path.exists(path):
        raise FileNotFoundError(f"Media file not found: {path}")

    def _run_probe(extra_args: Sequence[str]) -> subprocess.CompletedProcess:
        try:
            return subprocess.run(
                ["ffprobe", "-v", "quiet", *extra_args, "-of", "csv=p=0", path],
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except FileNotFoundError as exc:
            raise RuntimeError(f"ffprobe not found on PATH: {exc}") from exc
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"ffprobe timed out after {timeout}s on {path}") from exc

    r = _run_probe(["-show_entries", "format=duration"])
    if r.returncode != 0:
        raise RuntimeError(f"ffprobe failed (rc={r.returncode}) on {path}: {(r.stderr or '')[-300:]}")

    raw = r.stdout.strip()
    if not raw or raw == "N/A":
        # Fallback to first audio stream duration when container format duration is N/A
        r2 = _run_probe(["-select_streams", "a:0", "-show_entries", "stream=duration"])
        if r2.returncode != 0:
            return 0.0
        raw = r2.stdout.strip()
        if not raw or raw == "N/A":
            return 0.0
    try:
        return float(raw)
    except ValueError:
        return 0.0


def ffmpeg(args: Sequence[str], timeout: int = DEFAULT_FFMPEG_TIMEOUT) -> subprocess.CompletedProcess:
    """Run ffmpeg and raise RuntimeError with stderr on non-zero exit or timeout."""
    cmd = ["ffmpeg", "-y", "-v", "error", *args]
    try:
        r = subprocess.run(cmd, timeout=timeout, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise RuntimeError(f"ffmpeg not found on PATH: {exc}") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"ffmpeg timed out after {timeout}s") from exc

    if r.returncode != 0:
        err_tail = (r.stderr or r.stdout or "")[-500:]
        raise RuntimeError(f"ffmpeg failed (rc={r.returncode}): {err_tail}")
    return r


def fmt_time(t: float) -> str:
    """秒 → H:MM:SS.cc（使用整数厘秒舍入，避免 59.996 → 0:00:60.00）"""
    if t <= 0.0:
        return "0:00:00.00"
    total_cs = int(round(t * 100))
    h, rem = divmod(total_cs, 360000)
    m, rem = divmod(rem, 6000)
    s, cs = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def gen_probe_ass(dur: float, path: str, interval: float = DEFAULT_PROBE_INTERVAL) -> int:
    """生成用于 sushi 密集采样的探针 ASS 字幕。"""
    if interval <= 0:
        raise ValueError(f"probe interval must be > 0, got {interval}")
    if dur <= 0:
        raise ValueError(f"duration must be > 0, got {dur}")

    lines = [
        "[Script Info]", "Title: Probe", "ScriptType: v4.00+",
        "PlayResX: 1920", "PlayResY: 1080", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        "Style: Default,Arial,48,&Hffffff,&Hffffff,&H0,&H0,0,0,0,0,100,100,0,0,1,2,0,2,10,10,10,0",
        "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    t = 0.0
    count = 0
    while t < dur:
        lines.append(f"Dialogue: 0,{fmt_time(t)},{fmt_time(t + 1.0)},Default,,0,0,0,,probe")
        t += interval
        count += 1
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return count


def _parse_time(t: str) -> float:
    h, m, s = t.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def parse_sushi_log(
    log_path: str,
    *,
    max_valid_shift: float = DEFAULT_MAX_VALID_SHIFT,
    max_diff: Optional[float] = DEFAULT_MAX_DIFF,
    exclude_broken_min_sec: float = 5.0,
) -> Tuple[List[Tuple[float, float, float]], List[Tuple[float, float, float]]]:
    """解析 sushi 详细日志文件，返回 (dense, valid)。"""
    broken_spans: List[Tuple[float, float]] = []
    dense: List[Tuple[float, float, float]] = []
    with open(log_path, encoding="utf-8", errors="replace") as f:
        for line in f:
            bm = _BROKEN_SPAN_RE.search(line)
            if bm:
                bs = _parse_time(bm.group(1))
                be = _parse_time(bm.group(2))
                if be - bs >= exclude_broken_min_sec:
                    broken_spans.append((bs, be))
                continue
            m = _SHIFT_LINE_RE.search(line)
            if m:
                t = _parse_time(m.group(1))
                shift = float(m.group(3))
                diff = float(m.group(4))
                dense.append((t, shift, diff))

    def _in_broken(t: float) -> bool:
        return any(bs <= t <= be for bs, be in broken_spans)

    valid = [s for s in dense if abs(s[1]) < max_valid_shift and not _in_broken(s[0])]
    if not valid:
        valid = [s for s in dense if abs(s[1]) < max_valid_shift]
    if max_diff is not None and valid:
        filtered = [s for s in valid if s[2] <= max_diff]
        if filtered:
            valid = filtered
    return dense, valid


def extract_segments(
    valid: Sequence[Tuple[float, float, float]],
    min_seg_duration: float = 5.0,
    total_duration: Optional[float] = None,
) -> List[Tuple[float, float, float]]:
    """从有效点提取分段偏移。"""
    if not valid:
        end = total_duration if total_duration and total_duration > 0 else 1500.0
        return [(0.0, end, 0.0)]

    ordered = sorted(valid, key=lambda x: x[0])

    # 找连续段（shift 变化 > 0.1s 算跳变）
    segments = []
    current_shift = ordered[0][1]
    current_start = ordered[0][0]
    current_points = [ordered[0]]

    for i in range(1, len(ordered)):
        if abs(ordered[i][1] - current_shift) > 0.1:
            segments.append((current_start, ordered[i - 1][0], current_shift, current_points))
            current_shift = ordered[i][1]
            current_start = ordered[i][0]
            current_points = [ordered[i]]
        else:
            current_points.append(ordered[i])
    segments.append((current_start, ordered[-1][0], current_shift, current_points))

    # 合并短段
    merged = []
    for s in segments:
        if s[1] - s[0] < min_seg_duration and merged:
            merged[-1] = (merged[-1][0], s[1], merged[-1][2], merged[-1][3] + s[3])
        else:
            merged.append(s)

    # 取每段中位数
    result: List[Tuple[float, float, float]] = []
    for s, e, _, points in merged:
        shifts = [p[1] for p in points]
        med = float(np.median(shifts))
        result.append((s, e, med))

    # 覆盖全片
    if result[0][0] > 0:
        result.insert(0, (0.0, result[0][0], result[0][2]))
    return result


def load_mapping(
    base_dir: str,
    mapping_path: Optional[str] = None,
) -> Dict[int, List[int]]:
    """加载 B日→A日 映射表。"""
    explicit = mapping_path is not None
    path = mapping_path or os.path.join(base_dir, "映射表", "b_to_a_mapping.json")
    if not os.path.isfile(path):
        if explicit:
            raise FileNotFoundError(f"Mapping file not found: {path}")
        return {}
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    if not isinstance(raw, dict):
        raise ValueError(f"Mapping JSON must be an object, got {type(raw).__name__}")
    return {
        int(k): ([int(x) for x in v] if isinstance(v, list) else [int(v)])
        for k, v in raw.items()
    }


def _write_concat_list(list_path: str, file_paths: Sequence[str]) -> None:
    """以 UTF-8 写入绝对路径并转义单引号的 ffmpeg concat 列表。"""
    with open(list_path, "w", encoding="utf-8") as cf:
        for fp in file_paths:
            escaped = os.path.abspath(fp).replace("'", r"'\''")
            cf.write(f"file '{escaped}'\n")


def _find_a_file(a_jp_dir: str, a_ep_num: int, entries: Sequence[str]) -> Optional[str]:
    """查找 A 日音轨文件（优先 Conan 标准 `{ep}-*.mp3`，次选其它音频扩展名）。"""
    prefix = f"{a_ep_num}-"
    for name in entries:
        if name.startswith(prefix) and name.lower().endswith(".mp3"):
            return os.path.join(a_jp_dir, name)
    for name in entries:
        if name.startswith(prefix) and name.lower().endswith(AUDIO_EXTS):
            return os.path.join(a_jp_dir, name)
    ep_re = re.compile(rf"^EP?0*{a_ep_num}(?:[-._\s]|$)", re.IGNORECASE)
    for name in entries:
        stem, ext = os.path.splitext(name)
        if ext.lower() in AUDIO_EXTS and ep_re.match(stem):
            return os.path.join(a_jp_dir, name)
    return None


def _find_b_file(b_jp_dir: str, ep_num: int, entries: Sequence[str]) -> Optional[str]:
    """查找 B 日（NetflixJP）音轨文件（支持 `{ep}.*.m4a`、Fabre-RAW 与 `EP{ep}`）。"""
    fabre_re = re.compile(r"Detective Conan (?:Remastered )?(\d+)")
    for name in entries:
        low = name.lower()
        if not low.endswith(".m4a"):
            continue
        if name.startswith(f"{ep_num}."):
            return os.path.join(b_jp_dir, name)
        m = fabre_re.search(name)
        if m and int(m.group(1)) == ep_num:
            return os.path.join(b_jp_dir, name)
    ep_re = re.compile(rf"^EP?0*{ep_num}(?:[-._\s]|$)", re.IGNORECASE)
    for name in entries:
        stem, ext = os.path.splitext(name)
        if ext.lower() in AUDIO_EXTS and (
            name.startswith(f"{ep_num}.") or name.startswith(f"{ep_num}-") or ep_re.match(stem)
        ):
            return os.path.join(b_jp_dir, name)
    return None


def process_episode(
    ep_num: int,
    base_dir: str,
    mapping: Optional[Dict[int, List[int]]] = None,
    *,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    window: int = DEFAULT_WINDOW,
    max_window: int = DEFAULT_MAX_WINDOW,
    timeout: int = DEFAULT_TIMEOUT,
    probe_interval: float = DEFAULT_PROBE_INTERVAL,
    sushi_script: Optional[str] = None,
    python_executable: Optional[str] = None,
) -> Tuple[Optional[List[Tuple[float, float, float]]], str]:
    """处理单集：计算 A日→B日 偏移。"""
    if sample_rate < MIN_SAMPLE_RATE:
        raise ValueError(
            f"sample_rate must be >= {MIN_SAMPLE_RATE} Hz (got {sample_rate}); "
            "lower rates cause cv2.matchTemplate assertion failures in sushi.py"
        )
    if window < 1 or max_window < window:
        raise ValueError(f"Invalid window/max_window: {window}/{max_window}")
    if timeout < 1:
        raise ValueError(f"timeout must be >= 1, got {timeout}")
    if probe_interval <= 0:
        raise ValueError(f"probe_interval must be > 0, got {probe_interval}")

    a_jp_dir = os.path.join(base_dir, "A日")
    b_jp_dir = os.path.join(base_dir, "B日")
    mid_dir = os.path.join(base_dir, "中间产物", f"EP{ep_num}")
    shift_dir = os.path.join(base_dir, "偏移值")

    if not os.path.isdir(a_jp_dir):
        return None, f"A日目录不存在: {a_jp_dir}"
    if not os.path.isdir(b_jp_dir):
        return None, f"B日目录不存在: {b_jp_dir}"

    resolved_sushi = sushi_script or find_sushi_script(base_dir)
    if not resolved_sushi or not os.path.isfile(resolved_sushi):
        return None, (
            "未找到 sushi.py（请设置 SUSHIBEE_SUSHI_SCRIPT 或 --sushi-script）"
        )

    py_exec = python_executable or sys.executable

    os.makedirs(mid_dir, exist_ok=True)
    os.makedirs(shift_dir, exist_ok=True)

    # 通过映射表找 A 日对应集号（可能是多个=拆分集）
    a_ep_nums = (
        mapping.get(ep_num, mapping.get(str(ep_num), [ep_num]))
        if mapping
        else [ep_num]
    )
    if not isinstance(a_ep_nums, list):
        a_ep_nums = [a_ep_nums]

    a_entries = sorted(os.listdir(a_jp_dir))
    a_jp_files: List[str] = []
    missing_a: List[int] = []
    for a_ep_num in a_ep_nums:
        found = _find_a_file(a_jp_dir, int(a_ep_num), a_entries)
        if found:
            a_jp_files.append(found)
        else:
            missing_a.append(int(a_ep_num))

    if missing_a:
        if not a_jp_files:
            return None, "A日文件不存在"
        return None, f"拆分集缺少A日分片: {missing_a}"

    b_entries = sorted(os.listdir(b_jp_dir))
    b_jp_file = _find_b_file(b_jp_dir, ep_num, b_entries)
    if not b_jp_file:
        return None, "B日文件不存在"

    a_wav = os.path.join(mid_dir, "A_jp.wav")
    b_wav = os.path.join(mid_dir, "B_jp.wav")
    part_wavs: List[str] = []

    try:
        # 统一解码为单声道 pcm_s16le WAV（拆分集先分片解码为同规格 WAV 再 concat）
        if len(a_jp_files) == 1:
            ffmpeg([
                "-i", a_jp_files[0],
                "-vn", "-ac", "1", "-ar", str(sample_rate), "-acodec", "pcm_s16le",
                a_wav,
            ])
        else:
            for idx, src_part in enumerate(a_jp_files):
                part_wav = os.path.join(mid_dir, f"A_part_{idx:03d}.wav")
                ffmpeg([
                    "-i", src_part,
                    "-vn", "-ac", "1", "-ar", str(sample_rate), "-acodec", "pcm_s16le",
                    part_wav,
                ])
                part_wavs.append(part_wav)
            concat_list = os.path.join(mid_dir, "concat_list.txt")
            _write_concat_list(concat_list, part_wavs)
            ffmpeg(["-f", "concat", "-safe", "0", "-i", concat_list, "-c", "copy", a_wav])

        ffmpeg([
            "-i", b_jp_file,
            "-vn", "-ac", "1", "-ar", str(sample_rate), "-acodec", "pcm_s16le",
            b_wav,
        ])

        a_dur = ffprobe(a_wav)
        b_dur = ffprobe(b_wav)
        if a_dur <= 0 or b_dur <= 0:
            return None, f"无法获取有效音频时长 (A={a_dur:.3f}s, B={b_dur:.3f}s)"

        # 生成采样字幕
        probe_ass = os.path.join(mid_dir, "probe.ass")
        gen_probe_ass(a_dur, probe_ass, interval=probe_interval)

        # 调用 sushi.py 计算 A日→B日 偏移
        log_path = os.path.join(mid_dir, "sushi_log.txt")
        probe_out = os.path.join(mid_dir, "probe_shifted.ass")
        sushi_src_dir = os.path.dirname(os.path.abspath(resolved_sushi))

        cmd = [
            py_exec,
            resolved_sushi,
            "--src", a_wav,
            "--dst", b_wav,
            "--script", probe_ass,
            "-o", probe_out,
            "--sample-rate", str(sample_rate),
            "--max-ts-duration", "0.01",
            "--max-ts-distance", "0.01",
            "--window", str(window),
            "--max-window", str(max_window),
            "-v",
        ]

        env = os.environ.copy()
        existing_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (
            sushi_src_dir + os.pathsep + existing_pp if existing_pp else sushi_src_dir
        )

        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
            rc, stdout, stderr = r.returncode, r.stdout or "", r.stderr or ""
        except subprocess.TimeoutExpired:
            return None, f"Sushi超时(>{timeout}s)"

        with open(log_path, "w", encoding="utf-8") as f:
            f.write(stderr)
            if stdout:
                f.write("\n--- stdout ---\n")
                f.write(stdout)

        if rc != 0:
            err_tail = (stderr or stdout).strip()[-300:]
            return None, f"Sushi执行失败(rc={rc}): {err_tail}"

        eff_max_shift = max(DEFAULT_MAX_VALID_SHIFT, float(max_window) + 5.0)
        dense, valid = parse_sushi_log(log_path, max_valid_shift=eff_max_shift)
        if not valid:
            return None, f"Sushi无有效匹配 (total={len(dense)})"

        segments = extract_segments(valid, total_duration=a_dur)

        # 保存偏移值
        shift_file = os.path.join(shift_dir, f"EP{ep_num}_shift.txt")
        with open(shift_file, "w", encoding="utf-8") as f:
            f.write(f"# EP{ep_num} A日→B日 偏移值\n")
            f.write(f"# A日时长: {a_dur:.3f}s, B日时长: {b_dur:.3f}s\n")
            f.write(f"# 有效率: {len(valid)}/{len(dense)} ({100 * len(valid) / max(len(dense), 1):.1f}%)\n")
            f.write(f"# 分段数: {len(segments)}\n")
            f.write("# 格式: 起始秒 结束秒 偏移秒\n")
            for s, e, sh in segments:
                f.write(f"{s:.3f} {e:.3f} {sh:.3f}\n")

        return (
            segments,
            f"OK: {len(valid)}/{len(dense)} valid, {len(segments)} segments, "
            f"shift={segments[0][2]:+.3f}s",
        )
    except Exception as exc:
        return None, str(exc)
    finally:
        # 无论成功或失败均清理大体积临时 WAV
        for temp_wav in [a_wav, b_wav, *part_wavs]:
            if os.path.exists(temp_wav):
                try:
                    os.remove(temp_wav)
                except OSError:
                    pass


def _valid_sample_rate(value: str) -> int:
    rate = int(value)
    if rate < MIN_SAMPLE_RATE:
        raise argparse.ArgumentTypeError(
            f"sample rate must be >= {MIN_SAMPLE_RATE} Hz (got {rate})"
        )
    return rate


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="批量计算 A日→B日 分段偏移值（支持拆分集自动统一 PCM WAV 拼接）。"
    )
    parser.add_argument(
        "base_dir",
        nargs="?",
        default=None,
        help="项目目录（包含 A日/、B日/、映射表/，默认当前目录）",
    )
    parser.add_argument("start_ep", nargs="?", type=int, default=1, help="起始集号（默认 1）")
    parser.add_argument("end_ep", nargs="?", type=int, default=123, help="结束集号（默认 123）")
    parser.add_argument(
        "--sample-rate",
        type=_valid_sample_rate,
        default=DEFAULT_SAMPLE_RATE,
        help=f"转码采样率（>={MIN_SAMPLE_RATE}，默认 {DEFAULT_SAMPLE_RATE}）",
    )
    parser.add_argument("--window", type=int, default=DEFAULT_WINDOW, help="Sushi 搜索窗口（秒，默认 30）")
    parser.add_argument("--max-window", type=int, default=DEFAULT_MAX_WINDOW, help="Sushi 最大搜索窗口（秒，默认 60）")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="单集超时（秒，默认 900）")
    parser.add_argument("--probe-interval", type=float, default=DEFAULT_PROBE_INTERVAL, help="探针间隔（秒，默认 0.5）")
    parser.add_argument("--sushi-script", default=None, help="自定义 sushi.py 路径")
    parser.add_argument("--python", dest="python_executable", default=None, help="运行 sushi.py 的 Python 路径")
    parser.add_argument("--mapping", default=None, help="映射表 JSON 路径（默认 <base_dir>/映射表/b_to_a_mapping.json）")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    base_dir = args.base_dir or os.getcwd()
    start_ep = args.start_ep
    end_ep = args.end_ep

    if not os.path.isdir(base_dir):
        print(f"Error: Base directory not found: {base_dir}", file=sys.stderr)
        return 1
    if start_ep > end_ep:
        print(f"Error: start_ep ({start_ep}) > end_ep ({end_ep})", file=sys.stderr)
        return 1
    if args.window < 1 or args.max_window < args.window:
        print(
            f"Error: invalid window/max-window ({args.window}/{args.max_window})",
            file=sys.stderr,
        )
        return 1
    if args.timeout < 1:
        print(f"Error: --timeout must be >= 1, got {args.timeout}", file=sys.stderr)
        return 1
    if args.probe_interval <= 0:
        print(f"Error: --probe-interval must be > 0, got {args.probe_interval}", file=sys.stderr)
        return 1

    print(f"项目目录: {base_dir}")
    print(f"计算范围: EP{start_ep}-EP{end_ep}")
    print()

    try:
        mapping = load_mapping(base_dir, mapping_path=args.mapping)
    except Exception as exc:
        print(f"Error loading mapping: {exc}", file=sys.stderr)
        return 1

    if mapping:
        print(f"已加载映射表: {len(mapping)} 条")

    results: Dict[int, List[Tuple[float, float, float]]] = {}
    for ep in range(start_ep, end_ep + 1):
        t0 = time.time()
        segments, msg = process_episode(
            ep,
            base_dir,
            mapping,
            sample_rate=args.sample_rate,
            window=args.window,
            max_window=args.max_window,
            timeout=args.timeout,
            probe_interval=args.probe_interval,
            sushi_script=args.sushi_script,
            python_executable=args.python_executable,
        )
        elapsed = time.time() - t0

        if segments:
            results[ep] = segments
            shifts_str = ", ".join(f"{s[2]:+.3f}s" for s in segments[:3])
            print(f"EP{ep:>3}: ✓ {msg} ({elapsed:.0f}s) [{shifts_str}]")
        else:
            print(f"EP{ep:>3}: ✗ {msg} ({elapsed:.0f}s)")

    # 保存汇总
    shift_dir = os.path.join(base_dir, "偏移值")
    os.makedirs(shift_dir, exist_ok=True)
    summary_path = os.path.join(shift_dir, "shift_summary.json")
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump({str(k): v for k, v in results.items()}, f, indent=2, ensure_ascii=False)
        f.write("\n")

    success = len(results)
    total = end_ep - start_ep + 1
    print(f"\n完成: {success}/{total} 集成功")
    print(f"汇总已保存: {summary_path}")
    return 1 if success < total else 0


if __name__ == "__main__":
    sys.exit(main())
