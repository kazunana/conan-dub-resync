# sushi-bee

sushi + ffmpeg batch processing tool — calculate and apply audio sync offsets.

## Overview

sushi-bee wraps [sushi](https://github.com/tp7/sushi) (audio synchronization tool) with ffmpeg transcoding and batch processing capabilities.

**Core workflow**: `Source A + Reference B → ffmpeg transcode → sushi calc offset → apply offset → output aligned audio/video/subtitle`

## Features

- **CLI**: 6 commands for single/batch calc, apply, transcode, mapping
- **GUI**: PyQt6 tabbed interface with background processing
- **Multi-segment shift**: non-linear time-axis shifts (different offsets for different time ranges)
- **Split-episode support**: concat multiple A files to match one B file
- **File-based caching**: avoid re-transcoding identical files
- **Mapping tables**: B→A episode mapping with validation and reversal

## Installation

```bash
# CLI only
pip install -e .

# With GUI
pip install -e ".[gui]"

# Development
pip install -e ".[gui,dev]"
```

### Requirements

- Python ≥ 3.9
- ffmpeg + ffprobe on PATH
- sushi.py (auto-detected, or set `SUSHIBEE_SUSHI_SCRIPT` env var)

## CLI Usage

```bash
# Calculate offset for a single episode
sushibee calc --src A.mp3 --dst B.m4a --output shifts/EP1.txt

# Batch calculate with mapping table
sushibee calc-batch --src-dir A/ --dst-dir B/ --mapping map.json --output-dir shifts/ --workers 5

# Apply offset to subtitle
sushibee apply --input sub.ass --shift shifts/EP1.txt --output out/EP1.ass

# Batch apply offsets
sushibee apply-batch --input-dir subs/ --shift-dir shifts/ --output-dir out/ --workers 5 --type ass

# Transcode audio to WAV
sushibee transcode --input in.m4a --output out.wav --sample-rate 12000

# Validate or reverse mapping table
sushibee mapping --validate map.json
sushibee mapping --reverse map.json --output reversed.json
```

## GUI Usage

```bash
sushibee-gui
# or
python -m sushibee.gui
```

## Shift File Format

```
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

```
sushibee/
├── cli/main.py          # Click CLI entry point (6 commands)
├── core/
│   ├── transcoder.py    # ffmpeg WAV transcoding with cache
│   ├── shift_calculator.py  # sushi offset calculation
│   ├── shift_applier.py # Apply offsets to subtitles/audio/video
│   ├── batch_processor.py   # Concurrent batch operations
│   └── mapping.py       # Mapping table management
├── gui/                 # PyQt6 GUI (optional)
├── models/
│   ├── config.py        # ShiftSegment, ShiftData, parse_shift_file
│   ├── shift_result.py  # ShiftResult with serialization
│   └── file_pair.py     # FilePair model
└── utils/
    ├── ffmpeg.py        # ffmpeg/ffprobe subprocess wrappers
    ├── ass_parser.py    # ASS subtitle parser + shift
    ├── srt_parser.py    # SRT subtitle parser + shift
    └── file_naming.py   # Episode extraction, file pairing
```

## Testing

```bash
pytest                    # 251 tests
pytest --cov=sushibee    # with coverage
```

## License

MIT (inherits from sushi)
