# Batch Apply Workflow: Generating B日 ASS from Shift Files

After all `EP{N}_shift.txt` offset files are computed by `batch_shift.py` or
`sushibee calc-batch`, generate B日 subtitle files by applying offsets to A日 ASS.

## Logic

1. For each `EP{N}_shift.txt` in `偏移值/`:
   - `N` = B日 episode number
   - Look up mapping: `B日EP{N} → A日EP[list]`
   - Find A日 ASS files: `A日/{A_ep}-{title}.ass`
2. Apply shift: `sushibee apply --input A日/xxx.ass --shift 偏移值/EPN_shift.txt --output B日/N.xxx.m4a.sushi.ass`
3. For split episodes (multiple A日 EPs → one B日 EP):
   - Apply shift to each A日 ASS separately
   - Concat: keep first file's header + `[Events]` section
   - Append only `Dialogue:` lines from subsequent files
4. Skip B日 episodes that already have ASS files

## Output naming

`{B日编号}.{A日标题}.m4a.sushi.ass` in the B日 directory.

Note: the A日 title includes the A日 episode number and video quality suffix
(e.g. `第189话 惨遭四次杀害的男子-720P 准高清-AVC`). This is preserved in the
output filename for traceability.

## Full batch script

```python
import json, os, re, subprocess

BASE = "/Volumes/仓鼠移动仓-/项目-柯南"
A_DIR = f"{BASE}/A日"
B_DIR = f"{BASE}/B日"
SHIFT_DIR = f"{BASE}/偏移值"
MAPPING = f"{BASE}/映射表/b_to_a_mapping.json"
SUSHIBEE = os.path.expanduser("~/Projects/sushi-bee/.venv/bin/sushibee")

# Load mapping
with open(MAPPING) as f:
    mapping = json.load(f)

# Index A日 ASS by episode number
a_ass = {}
for f in os.listdir(A_DIR):
    m = re.match(r'(\d+)-(.*)\.ass', f)
    if m:
        a_ass[int(m.group(1))] = (os.path.join(A_DIR, f), m.group(2))

# Index shift files
shifts = {}
for f in os.listdir(SHIFT_DIR):
    m = re.match(r'EP(\d+)_shift\.txt', f)
    if m:
        shifts[int(m.group(1))] = os.path.join(SHIFT_DIR, f)

# Find B日 episodes that already have ASS
b_existing = set()
for f in os.listdir(B_DIR):
    m = re.match(r'(\d+)\.', f)
    if m:
        b_existing.add(int(m.group(1)))

# Build task list
tasks = []
for b_ep in sorted(shifts.keys()):
    if b_ep in b_existing:
        continue
    if str(b_ep) not in mapping:
        continue
    a_eps = mapping[str(b_ep)]
    a_files = [a_ass.get(ae) for ae in a_eps if a_ass.get(ae)]
    if len(a_files) == len(a_eps):
        tasks.append((b_ep, a_eps, a_files))

for b_ep, a_eps, a_files in tasks:
    title = re.sub(r'[/\\:*?"<>|]', '_', a_files[0][1])
    out_path = os.path.join(B_DIR, f"{b_ep}.{title}.m4a.sushi.ass")
    shift_file = shifts[b_ep]

    if len(a_eps) == 1:
        # Single episode: direct apply
        subprocess.run([SUSHIBEE, "apply",
            "--input", a_files[0][0],
            "--shift", shift_file,
            "--output", out_path], capture_output=True, text=True, timeout=30)
    else:
        # Split episode: apply each part, then concat ASS
        temp_files = []
        for j, (a_path, _) in enumerate(a_files):
            temp_out = f"/tmp/batch_concat_{b_ep}_{j}.ass"
            subprocess.run([SUSHIBEE, "apply",
                "--input", a_path,
                "--shift", shift_file,
                "--output", temp_out], capture_output=True, text=True, timeout=30)
            temp_files.append(temp_out)

        # Concat: first file's header + [Events], append Dialogue lines from rest
        with open(temp_files[0], 'r', encoding='utf-8-sig') as f:
            content = f.read()
        events_idx = content.find('[Events]')
        header = content[:events_idx]
        events = content[events_idx:]
        for tf in temp_files[1:]:
            with open(tf, 'r', encoding='utf-8-sig') as f:
                sub_content = f.read()
            sub_events_idx = sub_content.find('[Events]')
            if sub_events_idx != -1:
                for line in sub_content[sub_events_idx:].split('\n'):
                    if line.startswith('Dialogue:'):
                        events += line + '\n'
        with open(out_path, 'w', encoding='utf-8-sig') as f:
            f.write(header + events)
        for tf in temp_files:
            os.remove(tf)
```

## Results (2026-07-16, Conan project)

- 822 shift files → 780 B日 ASS files (17 split episodes merged)
- 683 new + 97 existing (EP1-123) = 780 total
- 0 failures, ~30s total runtime
- Missing: 109 episodes without shift files (EP124-174 range not computed + scattered BGM failures)
