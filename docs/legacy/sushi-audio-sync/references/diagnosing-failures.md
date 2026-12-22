# Diagnosing Sushi Batch Failures

## Failure modes

When running sushi in batch mode, episodes fail in two ways:

1. **Timeout (>900s)** — sushi runs too long, likely due to large audio duration mismatch causing exhaustive search
2. **无有效匹配 (total=N, 0 valid)** — sushi completes but no shift points pass the validity filter (|shift| < 10s)

## Diagnostic flow

### Step 0: Check mapping table (DO THIS FIRST)

**The #1 root cause of batch failures is missing/incorrect episode mapping.** If the batch script pairs A日 and B日 files by same episode number without consulting the mapping table, 90%+ of episodes will fail because it's comparing unrelated audio.

```python
import json, os

with open("映射表/b_to_a_mapping.json") as f:
    m = json.load(f)

# Check how many mappings are NOT same-numbered
offset_count = sum(1 for k, v in m.items()
                   if (v[0] if isinstance(v, list) else v) != int(k))
print(f"异号映射: {offset_count}/{len(m)} 条")

# If offset_count > 10%, the mapping is critical and must be loaded in batch_shift.py
```

Verify the batch script loads and uses the mapping:
```python
mapping = load_mapping(base_dir)
a_ep_num = mapping.get(ep_num, ep_num)  # B日EP → A日EP
```

**Real example:** In the Detective Conan project, 112/123 episodes are offset. Running without the mapping table produced 42 failures (all "无有效匹配"). After adding the mapping, the same episodes succeeded.

### Step 1: Check duration mismatch

Only after confirming the mapping is correct, check if paired files have reasonable duration similarity:

```bash
for ep in <failed_eps>; do
  # Use the MAPPED A日 episode number, not the B日 number
  a_ep=$(python3 -c "import json; m=json.load(open('映射表/b_to_a_mapping.json')); print(m[str($ep)][0] if isinstance(m[str($ep)], list) else m[str($ep)])")
  a_file=$(ls "A日/${a_ep}-"*.mp3 2>/dev/null | head -1)
  b_file=$(ls "B日/${ep}."*.m4a 2>/dev/null | head -1)
  a_dur=$(ffprobe -v quiet -show_entries format=duration -of csv=p=0 "$a_file")
  b_dur=$(ffprobe -v quiet -show_entries format=duration -of csv=p=0 "$b_file")
  echo "EP${ep} (A日EP${a_ep}): A=${a_dur}s B=${b_dur}s"
done
```

### Step 2: Classify by mismatch magnitude

| |A - B| duration | Expected outcome | Action |
|---|---|---|---|
| < 10s | Normal sync | Usually succeeds | — |
| 10-30s | Different cuts/commercials | May succeed or partial | Retry with longer timeout |
| 30-60s | Different editing (OP/ED cuts) | Likely timeout | Try different --window params or accept failure |
| > 60s or 2x duration | Wrong file / special episode | Always fails | Check if B日 file is correct episode, or handle manually |

### Real examples from Detective Conan EP1-123 batch

**Successful episodes (with mapping, for reference):**
- EP31 (B→A日EP32): A=1472s B=1497s, diff=25s → ✓ 100/2944 valid, shift=+0.003s (123s)
- EP91 (B→A日EP94): A=1488s B=1490s, diff=2s → ✓ 14766/14715 valid
- EP109 (B→A日EP115): A=1488s B=1491s, diff=3s → ✓ 58/14705 valid (low valid count but succeeded)

**Failed — wrong mapping (before fix):**
- EP31 without mapping: A=EP31 audio vs B=EP31 audio → shift drifts to -571s, 0 valid
- EP49 without mapping: same pattern, total=2943, 0 valid
- 42 episodes all failed with "无有效匹配" because A日 and B日 episode numbers are offset by 1-7

### Step 3: Check sushi log for specific errors

```bash
cat "中间产物/EP${ep}/sushi_log.txt" | tail -20
```

Common patterns:
- `Event time outside of audio range` → probe ASS events extend beyond audio duration (normal, last few events)
- `Traceback ... TypeError: slice indices must be integers` → numpy 2.x compatibility bug (see sushi-py3-fixes.md)
- Shift values drifting (e.g. -0.4 → -0.9 → -1.4 → ... → -571) → **wrong audio pairing** (mapping table not applied)
- Empty log / no shift lines → sushi crashed or produced no output

## Retry strategy for failed episodes

1. **Verify mapping table is loaded** — re-run after confirming `load_mapping()` is called and `a_ep_num` is correct
2. **Re-run with larger timeout** (1200s) for episodes with 10-30s duration mismatch
3. **Re-run with different window params** — try `--window 60 --max-window 120` for episodes with different OP/ED structure
4. **Manual sync** for episodes with >60s mismatch — these need human judgment to identify the correct source file
5. **Skip special episodes** — multi-part specials (e.g. 95-min episodes) need separate handling

## Batch progress monitoring

```bash
# Count completed
ls 偏移值/EP*_shift.txt | wc -l

# List completed EPs
ls 偏移值/EP*_shift.txt | sed 's/.*EP//;s/_shift.txt//' | sort -n | tr '\n' ' '

# Check which EPs from a range are still missing
for ep in $(seq 1 123); do
  [ ! -f "偏移值/EP${ep}_shift.txt" ] && echo -n "$ep "
done
echo
```

## User preference: do not test with docker

The user explicitly forbade running ANY docker commands for this project, including diagnostic `docker run` test commands. OrbStack is unstable under load and the user considers docker a dead end for this workload. Always use the native venv Python.
