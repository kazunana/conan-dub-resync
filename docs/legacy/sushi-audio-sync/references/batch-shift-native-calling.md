# batch_shift.py Native Calling Convention

The batch script calls sushi directly via subprocess, not docker. Here's the verified working pattern (updated for 0.5s probe density + 900s timeout + mapping table with split-episode support).

## Key differences from docker version

1. No `docker run` wrapper — call venv python3 directly
2. No `/data` mount mapping — use absolute paths as-is
3. Must set `PYTHONPATH` to sushi_src directory for internal imports
4. Timeout must be 900s (not 300s or 600s) — native py3 is ~7x slower than docker py2, and parallel adds contention
5. Must catch `subprocess.TimeoutExpired` or batch crashes on slow episodes
6. Probe density 0.5s (not 0.1s) — reduces compute 5x, single biggest performance optimization
7. **Must load episode mapping table** — B日 and A日 episode numbers are offset for most episodes

## Episode mapping table (CRITICAL)

### Direction — reversed from wiki source

The mapping table `映射表/b_to_a_mapping.json` maps **B日(日版) EP → [A日(海外版) EP, ...]**. 

萌娘百科's raw data is `{海外版→日版}`. You must **reverse** it to `{日版→[海外版,...]}` before use. Storing it raw without reversal is the #1 root cause of batch failures — the script looks up the wrong A日 file and sushi compares unrelated audio.

**Reversal code:**
```python
# Wiki gives {海外版→日版}, we need {日版→[海外版,...]}
reversed_map = {}
for overseas_ep, jp_list in wiki_raw.items():
    jp_ep = jp_list[0] if isinstance(jp_list, list) else jp_list
    reversed_map.setdefault(str(jp_ep), []).append(int(overseas_ep))
for k in reversed_map:
    reversed_map[k] = sorted(reversed_map[k])
```

**Verify by title matching:**
- B日EP34 = "山庄绷带怪人杀人事件（上集）" → A日EP35 = "山庄绷带怪人之杀人事件（上集）" ✅
- If mapping says B34→A33 = "咖啡店杀人事件" ← WRONG, direction is reversed

### load_mapping returns full lists

```python
def load_mapping(base_dir):
    """加载B日→A日映射表 (日版EP → [海外版EP, ...])"""
    mapping_path = os.path.join(base_dir, "映射表", "b_to_a_mapping.json")
    if not os.path.exists(mapping_path):
        return {}
    with open(mapping_path) as f:
        import json
        raw = json.load(f)
    # Return FULL lists for split episode support
    return {int(k): (v if isinstance(v, list) else [v]) for k, v in raw.items()}
```

### Split episodes (B日 1ep → A日 multiple eps)

36 split episodes exist where one B日 episode = multiple A日 episodes. The script must concatenate A日 files via ffmpeg concat:

```python
def process_episode(ep_num, base_dir, mapping=None):
    a_ep_nums = mapping.get(ep_num, [ep_num]) if mapping else [ep_num]
    if not isinstance(a_ep_nums, list):
        a_ep_nums = [a_ep_nums]
    
    a_jp_files = []
    for a_ep_num in a_ep_nums:
        for f in os.listdir(a_jp_dir):
            if f.startswith(f"{a_ep_num}-") and f.endswith(".mp3"):
                a_jp_files.append(os.path.join(a_jp_dir, f))
                break
    
    if len(a_jp_files) == 0:
        return None, "A日文件不存在"
    
    if len(a_jp_files) == 1:
        a_jp_file = a_jp_files[0]
    else:
        # Multiple A日 files → ffmpeg concat
        a_jp_file = os.path.join(mid_dir, "A_jp_merged.mp3")
        if not os.path.exists(a_jp_file) or os.path.getsize(a_jp_file) == 0:
            concat_list = os.path.join(mid_dir, "concat_list.txt")
            with open(concat_list, "w") as cf:
                for f in a_jp_files:
                    cf.write(f"file '{f}'\n")
            ffmpeg(["-f", "concat", "-safe", "0", "-i", concat_list, "-c", "copy", a_jp_file])
```

In `main()`:
```python
mapping = load_mapping(base_dir)
if mapping:
    print(f"已加载映射表: {len(mapping)} 条")
for ep in range(start_ep, end_ep + 1):
    segments, msg = process_episode(ep, base_dir, mapping)
```

## Working sushi call

```python
sushi_src_dir = os.path.join(base_dir, "工具", "sushi_src")
sushi_script = os.path.join(sushi_src_dir, "sushi.py")
venv_python = os.path.join(base_dir, "工具", "venv", "bin", "python3")

cmd = [
    venv_python, sushi_script,
    "--src", a_wav,       # absolute path, no /data remapping
    "--dst", b_wav,       # absolute path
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
```

## Probe density optimization

In `gen_probe_ass()`, change the interval from 0.1s to 0.5s:

```python
# Before (15000 points for 25min episode, causes 600s+ timeouts):
t += 0.1

# After (3000 points, ~350s/episode serial, ~500-600s under parallel):
t += 0.5
```

This is the single most impactful optimization. Valid match rate drops (e.g. 210/3234 = 6.5% vs 14000/14700 = 95%) but is sufficient for uniform-shift episodes where 1-3 segments suffice.

**Do NOT reduce WAV sample rate to compensate.** Tried 8000 Hz (from 12000) — causes `cv2.matchTemplate` assertion error because `--window 30` (seconds) translates to fewer frames at lower sample rates, making the pattern larger than the search window. Lower probe density instead.

## Launching parallel batches

```bash
# 5-way parallel (user prefers max throughput — "火力全开")
# Split episodes into 5 parts, write to temp files, launch 5 background loops
for ep in $(cat /tmp/conan_part_0.txt); do
    python3 -u batch_shift.py "$BASE" $ep $ep 2>&1 | sed "s/^/[A] /"
done &

for ep in $(cat /tmp/conan_part_1.txt); do
    python3 -u batch_shift.py "$BASE" $ep $ep 2>&1 | sed "s/^/[B] /"
done &
# ... etc for parts 2-4

# 2-way parallel (conservative fallback if 5-way timeouts are frequent)
cd /Volumes/仓鼠移动仓-/项目-柯南
/Volumes/仓鼠移动仓-/项目-柯南/工具/venv/bin/python3 -u 工具/batch_shift.py /Volumes/仓鼠移动仓-/项目-柯南 10 66 2>&1 | sed 's/^/[A] /' &
/Volumes/仓鼠移动仓-/项目-柯南/工具/venv/bin/python3 -u 工具/batch_shift.py /Volumes/仓鼠移动仓-/项目-柯南 67 123 2>&1 | sed 's/^/[B] /' &
```

**Parallelism guidance:** Default to 5-way (CPU cores / 2) with 900s timeout. The user explicitly wants max throughput. If >20% of episodes timeout under heavy contention, fall back to 2-way for the retry pass.

Always verify no stale sushi.py processes before launching:
```bash
ps aux | grep "sushi.py" | grep -v grep | grep -v hermes
```

## Restarting after partial failure

When restarting after partial completion, generate the missing episode list dynamically rather than re-running everything:

```python
import os
done = set()
for f in os.listdir("偏移值"):
    if f.startswith("EP") and f.endswith("_shift.txt"):
        done.add(int(f.replace("EP","").replace("_shift.txt","")))
missing = sorted(set(range(1, 124)) - done)
```

Then split missing into N parts (N = CPU cores / 2, default 5) and run each as a shell loop.

**Important:** If you discover the mapping table direction was wrong (or mapping was missing), ALL previous results are invalid (wrong A日 audio was compared). Clear all shift files and intermediate products before re-running:
```bash
rm -f 偏移值/EP*_shift.txt
rm -rf 中间产物/EP*
```
