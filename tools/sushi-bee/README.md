# sushi-bee

sushi + ffmpeg batch processing tool — calculate and apply multi-segment audio/subtitle/video sync offsets.

## Overview

sushi-bee wraps [sushi](https://github.com/tp7/sushi) (audio synchronization tool) with ffmpeg transcoding, uniform PCM WAV audio shifting, subtitle alignment, and concurrent batch processing.

**Core workflow**: `Source A + Reference B → ffmpeg transcode (>=12000 Hz PCM WAV) → sushi calc offset → apply offset → output aligned audio/video/subtitle`

## Features

- **CLI**: 6 subcommands (`calc`, `calc-batch`, `apply`, `apply-batch`, `transcode`, `mapping`)
- **GUI**: Optional PyQt6 tabbed interface (`sushibee-gui`), keeping core/CLI headless-safe
- **Multi-segment shift**: Non-linear time-axis shifts across different time ranges
- **Split-episode support**: Concatenate multiple source A parts in uniform PCM WAV to match one reference B episode
- **File-based caching**: Avoid re-transcoding unchanged media files
- **Mapping tables**: `B → [A, ...]` episode mapping with validation and reversal

## Installation

```bash
# CLI / headless only
pip install -e .

# With optional PyQt6 GUI
pip install -e ".[gui]"

# Development + tests
pip install -e ".[dev]"
```

### Requirements

- Python ≥ 3.9 (Python 3.12 recommended)
- `ffmpeg` and `ffprobe` on `PATH`
- `sushi.py` (auto-detected in repo root, or set `SUSHIBEE_SUSHI_SCRIPT`)
- Transcoding sample rate must be **≥ 12000 Hz** (lower rates such as 8000 Hz trigger `cv2.matchTemplate` assertion failures inside `sushi.py`)

## CLI Usage

```bash
# Calculate offset for a single episode (repeat --src for split episodes)
sushibee calc --src A.mp3 --dst B.m4a --output shifts/EP1.txt \
  --sample-rate 12000 --channels mono --probe-interval 0.5 \
  --window 30 --max-window 60 --timeout 900

sushibee calc --src A11.mp3 --src A12.mp3 --dst B11.m4a --output shifts/EP11.txt

# Batch calculate with mapping table
sushibee calc-batch --src-dir A/ --dst-dir B/ --mapping map.json \
  --output-dir shifts/ --workers 4 --retries 2 \
  --sample-rate 12000 --channels mono --probe-interval 0.5 \
  --window 30 --max-window 60 --timeout 900

# Apply offset to subtitle (with optional --time-offset for split episodes)
sushibee apply --input sub.ass --shift shifts/EP1.txt --output out/EP1.ass \
  --time-offset 0.0

# Apply offset to audio (repeat --input for split-episode audio concat)
sushibee apply --input A_tw.mp3 --shift shifts/EP1.txt --output out/EP1.m4a \
  --target-duration 1496.571 --bitrate 192k

sushibee apply --input A11_tw.mp3 --input A12_tw.mp3 \
  --shift shifts/EP11.txt --output out/EP11.m4a --bitrate 192k

# Batch apply offsets
sushibee apply-batch --input-dir subs/ --shift-dir shifts/ --output-dir out/ \
  --mapping map.json --workers 4 --retries 2 --type ass

# Transcode audio/video to WAV (>=12000 Hz)
sushibee transcode --input in.m4a --output out.wav --sample-rate 12000 --channels mono

# Validate or reverse mapping table
sushibee mapping --validate map.json
sushibee mapping --reverse map.json --output reversed.json
```

Run `sushibee <command> --help` for full option details.

## Standalone Batch Scripts

For project-directory layouts (`A日/`, `B日/`, `偏移值/`, `输出/`, `映射表/b_to_a_mapping.json`):

```bash
# Batch calculate shifts (supports --sample-rate >= 12000, --window, --max-window, --timeout)
python tools/batch_shift.py <project_dir> [start_ep] [end_ep]
python tools/batch_shift.py --help

# Batch apply shifts to ASS subtitles/danmaku (merges split episodes using prior part duration)
python tools/apply_shift.py <project_dir> [ep_start] [ep_end]
python tools/apply_shift.py --help
```

## GUI Usage

```bash
sushibee-gui
# or
python -m sushibee.gui
```

## Shift File Format

```text
# EP1 A日→B日 偏移值
# A日时长: 1493.077s, B日时长: 1496.571s
# 有效率: 2965/2986 (99.3%)
# 分段数: 3
# 格式: 起始秒 结束秒 偏移秒
0.000 104.500 -0.176
105.000 1445.500 -5.098
1446.000 1492.500 -4.889
```

## Architecture

```text
sushibee/
├── cli/main.py              # Click CLI entry point (6 subcommands)
├── core/
│   ├── transcoder.py        # ffmpeg WAV transcoding with cache
│   ├── shift_calculator.py  # sushi offset calculation
│   ├── shift_applier.py     # Uniform PCM WAV audio / subtitle / video shift application
│   ├── batch_processor.py   # Concurrent batch operations
│   └── mapping.py           # Mapping table management
├── gui/                     # Optional PyQt6 GUI
├── models/
│   ├── config.py            # ShiftSegment, ShiftData, parse_shift_file
│   ├── shift_result.py      # ShiftResult with serialization
│   └── file_pair.py         # FilePair model
└── utils/
    ├── ffmpeg.py            # ffmpeg/ffprobe subprocess wrappers
    ├── ass_parser.py        # ASS subtitle parser + shift
    ├── srt_parser.py        # SRT subtitle parser + shift
    └── file_naming.py       # Episode extraction, file pairing
tools/
├── batch_shift.py           # Standalone batch shift calculator script
└── apply_shift.py           # Standalone ASS shift/merge script
```

## Testing

```bash
pytest
pytest --cov=sushibee
```

## License

MIT (inherits from sushi)
