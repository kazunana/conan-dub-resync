#!/usr/bin/env python3
"""
批量计算 A日→B日 偏移值
用法: python3 batch_shift.py <项目目录> [起始集] [结束集]
"""
import os, sys, re, json, subprocess, time
import numpy as np

def run(cmd, timeout=300, retries=3):
    """运行命令，失败时自动重试"""
    for attempt in range(retries):
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if r.returncode == 0:
            return r.returncode, r.stdout, r.stderr
        # 连接失败时等待重试
        if "connect" in (r.stderr + r.stdout).lower():
            print(f"    ⚠ 连接失败，重试 {attempt+1}/{retries}...")
            time.sleep(5 * (attempt + 1))
            continue
        return r.returncode, r.stdout, r.stderr
    return r.returncode, r.stdout, r.stderr

def ffprobe(path):
    r = subprocess.run(["ffprobe", "-v", "quiet", "-show_entries", "format=duration", "-of", "csv=p=0", path], capture_output=True, text=True)
    return float(r.stdout.strip()) if r.stdout.strip() else 0.0

def ffmpeg(args, timeout=60):
    subprocess.run(["ffmpeg", "-y", "-v", "quiet"] + args, timeout=timeout, capture_output=True)

def fmt_time(t):
    h = int(t // 3600); m = int((t % 3600) // 60); s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"

def gen_probe_ass(dur, path):
    lines = [
        "[Script Info]", "Title: Probe", "ScriptType: v4.00+",
        "PlayResX: 1920", "PlayResY: 1080", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        "Style: Default,Arial,48,&Hffffff,&Hffffff,&H0,&H0,0,0,0,0,100,100,0,0,1,2,0,2,10,10,10,0",
        "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"
    ]
    t = 0.0; count = 0
    while t < dur:
        lines.append(f"Dialogue: 0,{fmt_time(t)},{fmt_time(t+1.0)},Default,,0,0,0,,probe")
        t += 0.5; count += 1
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")
    return count

def parse_sushi_log(log_path):
    pattern = re.compile(r'(\d+:\d+:\d+\.\d+)-(\d+:\d+:\d+\.\d+):\s*shift:\s*([0-9.e+-]+),\s*diff:\s*([0-9.e+-]+)')
    def parse_time(t):
        h, m, s = t.split(':')
        return int(h)*3600 + int(m)*60 + float(s)
    dense = []
    with open(log_path) as f:
        for line in f:
            m = pattern.search(line)
            if m:
                t = parse_time(m.group(1))
                shift = float(m.group(3))
                diff = float(m.group(4))
                dense.append((t, shift, diff))
    valid = [s for s in dense if abs(s[1]) < 10]
    return dense, valid

def extract_segments(valid, min_seg_duration=5.0):
    """从有效点提取分段偏移"""
    if not valid:
        return [(0.0, 1500.0, 0.0)]
    
    valid.sort(key=lambda x: x[0])
    
    # 找连续段（shift变化>0.1s算跳变）
    segments = []
    current_shift = valid[0][1]
    current_start = valid[0][0]
    current_points = [valid[0]]
    
    for i in range(1, len(valid)):
        if abs(valid[i][1] - current_shift) > 0.1:
            # 跳变点
            segments.append((current_start, valid[i-1][0], current_shift, current_points))
            current_shift = valid[i][1]
            current_start = valid[i][0]
            current_points = [valid[i]]
        else:
            current_points.append(valid[i])
    segments.append((current_start, valid[-1][0], current_shift, current_points))
    
    # 合并短段
    merged = []
    for s in segments:
        if s[1] - s[0] < min_seg_duration and merged:
            merged[-1] = (merged[-1][0], s[1], merged[-1][2], merged[-1][3] + s[3])
        else:
            merged.append(s)
    
    # 取每段中位数
    result = []
    for s, e, _, points in merged:
        shifts = [p[1] for p in points]
        med = float(np.median(shifts))
        result.append((s, e, med))
    
    # 覆盖全片
    if result[0][0] > 0:
        result.insert(0, (0.0, result[0][0], result[0][2]))
    return result

def load_mapping(base_dir):
    """加载B日→A日映射表"""
    mapping_path = os.path.join(base_dir, "映射表", "b_to_a_mapping.json")
    if not os.path.exists(mapping_path):
        return {}
    with open(mapping_path) as f:
        import json
        raw = json.load(f)
    # B日集号 → A日集号列表
    return {int(k): (v if isinstance(v, list) else [v]) for k, v in raw.items()}

def process_episode(ep_num, base_dir, mapping=None):
    """处理单集：计算A日→B日偏移"""
    a_jp_dir = os.path.join(base_dir, "A日")
    b_jp_dir = os.path.join(base_dir, "B日")
    mid_dir = os.path.join(base_dir, "中间产物", f"EP{ep_num}")
    shift_dir = os.path.join(base_dir, "偏移值")
    
    os.makedirs(mid_dir, exist_ok=True)
    
    # 通过映射表找A日对应集号（可能是多个=拆分集）
    a_ep_nums = mapping.get(ep_num, [ep_num]) if mapping else [ep_num]
    if not isinstance(a_ep_nums, list):
        a_ep_nums = [a_ep_nums]
    
    # 找A日文件（可能有多个）
    a_jp_files = []
    for a_ep_num in a_ep_nums:
        for f in os.listdir(a_jp_dir):
            if f.startswith(f"{a_ep_num}-") and f.endswith(".mp3"):
                a_jp_files.append(os.path.join(a_jp_dir, f))
                break
    
    if len(a_jp_files) == 0:
        return None, "A日文件不存在"
    
    # 单个A日文件直接用
    if len(a_jp_files) == 1:
        a_jp_file = a_jp_files[0]
    else:
        # 多个A日文件需拼接（拆分集）
        a_jp_file = os.path.join(mid_dir, "A_jp_merged.mp3")
        if not os.path.exists(a_jp_file) or os.path.getsize(a_jp_file) == 0:
            # 用ffmpeg concat
            concat_list = os.path.join(mid_dir, "concat_list.txt")
            with open(concat_list, "w") as cf:
                for f in a_jp_files:
                    cf.write(f"file '{f}'\n")
            ffmpeg(["-f", "concat", "-safe", "0", "-i", concat_list, "-c", "copy", a_jp_file])
    
    # 找B日文件（用原始集号）
    b_jp_file = None
    for f in os.listdir(b_jp_dir):
        if f.startswith(f"{ep_num}.") and f.endswith(".m4a"):
            b_jp_file = os.path.join(b_jp_dir, f)
            break
        # Fabre-RAW格式
        m = re.search(r'Detective Conan (?:Remastered )?(\d+)', f)
        if m and int(m.group(1)) == ep_num and f.endswith(".m4a"):
            b_jp_file = os.path.join(b_jp_dir, f)
            break
    
    if not a_jp_file:
        return None, "A日文件不存在"
    if not b_jp_file:
        return None, "B日文件不存在"
    
    a_dur = ffprobe(a_jp_file)
    b_dur = ffprobe(b_jp_file)
    
    # 提取WAV
    a_wav = os.path.join(mid_dir, "A_jp.wav")
    b_wav = os.path.join(mid_dir, "B_jp.wav")
    
    if not os.path.exists(a_wav) or os.path.getsize(a_wav) == 0:
        ffmpeg(["-i", a_jp_file, "-ac", "1", "-ar", "12000", "-acodec", "pcm_s16le", a_wav])
    if not os.path.exists(b_wav) or os.path.getsize(b_wav) == 0:
        ffmpeg(["-i", b_jp_file, "-ac", "1", "-ar", "12000", "-acodec", "pcm_s16le", b_wav])
    
    # 生成采样字幕
    probe_ass = os.path.join(mid_dir, "probe.ass")
    gen_probe_ass(a_dur, probe_ass)
    
    # 跑Sushi A日→B日（宿主机直接调用）
    log_path = os.path.join(mid_dir, "sushi_log.txt")
    probe_out = os.path.join(mid_dir, "probe_shifted.ass")
    sushi_script = os.path.join(os.path.dirname(base_dir), "工具", "sushi_src", "sushi.py")
    # 兼容 sushi_src 在 base_dir/工具/ 下
    sushi_src_dir = os.path.join(base_dir, "工具", "sushi_src")
    sushi_script = os.path.join(sushi_src_dir, "sushi.py")
    venv_python = os.path.join(base_dir, "工具", "venv", "bin", "python3")

    cmd = [
        venv_python, sushi_script,
        "--src", a_wav,
        "--dst", b_wav,
        "--script", probe_ass,
        "-o", probe_out,
        "--max-ts-duration", "0.01", "--max-ts-distance", "0.01",
        "--window", "30", "--max-window", "60",
        "-v"
    ]

    env = os.environ.copy()
    env["PYTHONPATH"] = sushi_src_dir

    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=900, env=env)
        rc, stdout, stderr = r.returncode, r.stdout, r.stderr
    except subprocess.TimeoutExpired:
        return None, "Sushi超时(>900s)"
    
    # 解析日志
    with open(log_path, "w") as f:
        f.write(stderr)
    
    # 从stderr提取shift行
    shift_lines = [l for l in stderr.split("\n") if "shift:" in l and "diff:" in l]
    if not shift_lines:
        # 也看stdout
        shift_lines = [l for l in stdout.split("\n") if "shift:" in l and "diff:" in l]
    
    log_file = os.path.join(mid_dir, "sushi_shift_log.txt")
    with open(log_file, "w") as f:
        f.write("\n".join(shift_lines))
    
    dense, valid = parse_sushi_log(log_file)
    if not valid:
        return None, f"Sushi无有效匹配 (total={len(dense)})"
    
    segments = extract_segments(valid)
    
    # 保存偏移值
    shift_file = os.path.join(shift_dir, f"EP{ep_num}_shift.txt")
    with open(shift_file, "w") as f:
        f.write(f"# EP{ep_num} A日→B日 偏移值\n")
        f.write(f"# A日时长: {a_dur:.3f}s, B日时长: {b_dur:.3f}s\n")
        f.write(f"# 有效率: {len(valid)}/{len(dense)} ({100*len(valid)/max(len(dense),1):.1f}%)\n")
        f.write(f"# 分段数: {len(segments)}\n")
        f.write(f"# 格式: 起始秒 结束秒 偏移秒\n")
        for s, e, sh in segments:
            f.write(f"{s:.3f} {e:.3f} {sh:.3f}\n")
    
    # 清理WAV（释放空间）
    os.remove(a_wav)
    os.remove(b_wav)
    
    return segments, f"OK: {len(valid)}/{len(dense)} valid, {len(segments)} segments, shift={segments[0][2]:+.3f}s"

def main():
    base_dir = sys.argv[1] if len(sys.argv) > 1 else os.getcwd()
    start_ep = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    end_ep = int(sys.argv[3]) if len(sys.argv) > 3 else 123
    
    print(f"项目目录: {base_dir}")
    print(f"计算范围: EP{start_ep}-EP{end_ep}")
    print()
    
    results = {}
    mapping = load_mapping(base_dir)
    if mapping:
        print(f"已加载映射表: {len(mapping)} 条")
    for ep in range(start_ep, end_ep + 1):
        t0 = time.time()
        segments, msg = process_episode(ep, base_dir, mapping)
        elapsed = time.time() - t0
        
        if segments:
            results[ep] = segments
            shifts_str = ", ".join([f"{s[2]:+.3f}s" for s in segments[:3]])
            print(f"EP{ep:>3}: ✓ {msg} ({elapsed:.0f}s) [{shifts_str}]")
        else:
            print(f"EP{ep:>3}: ✗ {msg} ({elapsed:.0f}s)")
    
    # 保存汇总
    summary_path = os.path.join(base_dir, "偏移值", "shift_summary.json")
    with open(summary_path, "w") as f:
        json.dump({str(k): v for k, v in results.items()}, f, indent=2, ensure_ascii=False)
    
    success = len(results)
    total = end_ep - start_ep + 1
    print(f"\n完成: {success}/{total} 集成功")
    print(f"汇总已保存: {summary_path}")

if __name__ == "__main__":
    main()
