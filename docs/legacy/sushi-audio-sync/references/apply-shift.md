# apply_shift.py — Offset Application to ASS Subtitles

After `batch_shift.py` calculates per-segment offsets (`偏移值/EP{N}_shift.txt`), `apply_shift.py` reads those offsets and adjusts A日 ASS subtitle timestamps to align with B日 audio.

## Location

`工具/apply_shift.py` in the project directory.

## What it does

1. Reads `偏移值/EP{N}_shift.txt` (multi-segment offset data)
2. Reads A日 ASS file(s) for the mapped episode
3. For each Dialogue line, looks up the shift value for that timestamp's segment
4. Applies the shift to Start/End times
5. Outputs adjusted ASS to `输出/EP{N}.ass`

## Key design decisions

### Multi-segment shift interpolation

Offset files contain multiple segments with different shift values (e.g. EP7 has 16 segments ranging from -1.297s to +0.106s). The script finds the correct segment for each subtitle's timestamp:

```python
def get_shift(segments, t):
    """Find shift value for time t. Handles gaps between segments."""
    if t < segments[0][0]:
        return segments[0][2]  # before first segment → use first
    if t >= segments[-1][1]:
        return segments[-1][2]  # after last segment → use last
    for start, end, shift in segments:
        if start <= t <= end:
            return shift
    # In a gap between segments → use preceding segment's shift
    for i in range(len(segments) - 1):
        if segments[i][1] < t < segments[i+1][0]:
            return segments[i][2]
    return segments[-1][2]
```

### Split episode merging

For split episodes (B日 1ep → A日 multiple eps), the script:
1. Reads each A日 ASS file sequentially
2. Applies a `time_offset` to subsequent files (cumulative duration of previous files)
3. Merges all Dialogue lines into a single output ASS

```python
time_offset = 0.0
for i, ass_path in enumerate(ass_files):
    events = read_ass_events(lines)
    if i > 0:
        # Add previous file's duration as offset
        mp3_path = ass_path.replace(".ass", ".mp3")
        time_offset += ffprobe_duration(mp3_path)
    for event in events:
        shifted = shift_ass_line(event, segments, time_offset)
        all_events.append(shifted)
```

### ASS time format conversion

ASS uses `H:MM:SS.cc` (centiseconds). The conversion functions handle this:

```python
def time_to_seconds(time_str):
    """H:MM:SS.cc → float seconds"""
    parts = time_str.split(":")
    if len(parts) == 3:
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    return float(time_str)

def seconds_to_time(sec):
    """float seconds → H:MM:SS.cc"""
    if sec < 0: sec = 0
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h:d}:{m:02d}:{s:05.2f}"
```

### Header preservation

The script preserves the original ASS header (Script Info, V4+ Styles, Events Format line) and only modifies Dialogue/Comment event lines.

## Usage

```bash
# Single episode
python3 工具/apply_shift.py /path/to/project 1 1

# Batch (EP1-123)
python3 工具/apply_shift.py /path/to/project 1 123
```

Episodes without offset files (`偏移值/EP{N}_shift.txt` not found) are skipped with a message — no error.

## Interpreting valid rates for output quality

| Valid rate | Shift reliability | Action |
|------------|------------------|--------|
| ≥50% | High confidence | Use directly, offsets are accurate |
| 5-50% | Medium confidence | Usable but spot-check timing |
| <5% with shift≈0 | Low match but likely correct | If shift is near 0 (±0.5s), the audio is already aligned — sushi just couldn't find enough match points. The offset is still usable. |
| <5% with shift>2s | Suspicious | May indicate mapping error or audio mismatch. Verify manually. |
| Failed (no file) | No offset available | These episodes (33/123 in the Conan project) have correct title mapping but sushi found zero matches — likely BGM replacement or significant audio differences. Need manual sync or alternative approach. |

## Known limitations

- Only processes `.ass` files (not `.srt`)
- Does not strip Danmaku (弹幕) comments — these are preserved in output
- For split episodes, assumes A日 files are in numerical order (sorted by episode number)
- `time_offset` for split episodes uses ffprobe on the `.mp3` file (same path as `.ass` with extension swapped)
