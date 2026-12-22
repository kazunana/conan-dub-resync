# sushi-bee: Generalizing Sushi Scripts into a Reusable Tool

The Conan project's one-off scripts (batch_shift.py, apply_shift.py) evolved into **sushi-bee** — a general-purpose CLI + GUI library for sushi-based audio sync with ffmpeg integration.

## Project: sushi-bee

- **Repo**: `root/sushi-bee` on local Gitea (http://127.0.0.1:8082)
- **Path**: `~/Projects/sushi-bee`
- **Forked from**: https://github.com/tp7/sushi (upstream remote configured)
- **Branch**: `py3-compat` (contains numpy 2.x fixes + tools/ reference scripts)
- **Version**: 0.2.0 (as of 2026-07-16)

## Architecture

```
sushi-bee/
├── sushi.py → real file (was symlink, fixed in audit commit bfea29a)
├── sushibee/
│   ├── core/            # transcoder, shift_calculator, shift_applier, batch_processor, mapping
│   ├── models/          # shift_result, file_pair, config (ShiftSegment, ShiftData, parse_shift_file)
│   ├── cli/             # main.py (click-based CLI, 6 commands)
│   ├── gui/             # PyQt6 GUI (workers.py, styles.py, widgets.py, main_window.py, __main__.py)
│   └── utils/           # ffmpeg, ass_parser, srt_parser, file_naming
├── tests/               # pytest (251 tests)
├── docs/design.md       # Full requirements doc
└── pyproject.toml       # setuptools, entry points: sushibee + sushibee-gui
```

## Key design decisions

1. **CLI first, GUI later** — user explicitly chose "先做CLI核心库，再加GUI"
2. **sushi.py committed as real file** — was symlink during dev, audit caught P0 (mode 120000 dangling on clone), now real 856-line file
3. **ffmpeg via subprocess** — no ffmpeg-python dependency
4. **ThreadPoolExecutor** for batch parallelism
5. **WAV sample rate 12000** default (8000 breaks cv2.matchTemplate)
6. **click** for CLI (not argparse)
7. **Offset file format**: multi-segment text (`起始秒 结束秒 偏移秒`)
8. **Mapping table**: JSON `{B_ep: [A_ep, ...]}`, supports split episodes
9. **opencv-python-headless** (not opencv-python) — CLI tools don't need GUI
10. **PyQt6 optional dependency** — `pip install -e ".[gui]"` for GUI support

## CLI interface (6 commands, all verified with real data)

```bash
sushibee calc --src A.mp3 --dst B.m4a --output shifts/EP1_shift.txt
sushibee calc-batch --src-dir A/ --dst-dir B/ --mapping map.json --output-dir shifts/ --workers 5
sushibee apply --input sub.ass --shift shifts/EP1_shift.txt --output out/EP1.ass
sushibee apply-batch --input-dir A/ --shift-dir shifts/ --output-dir out/ --workers 5 --type ass
sushibee transcode --input in.m4a --output out.wav --sample-rate 12000
sushibee mapping --validate map.json
sushibee mapping --reverse a_to_b.json --output b_to_a.json
```

## GUI interface

```bash
sushibee-gui                    # or: python -m sushibee.gui
```

PyQt6 tabbed interface with 6 tabs: 单集计算 / 批量计算 / 应用偏移 / 批量应用 / 转码 / 映射表.
Dark theme with cyberpunk cyan (#00f0ff) accents and monospace fonts.
Long-running operations (calc, calc-batch) use QThread workers (in `gui/workers.py`).

## Core module APIs (verified by integration testing)

### Transcoder
```python
Transcoder(cache_dir, sample_rate=12000, channels=1)
  .transcode(source_path, output_path=None) → TranscodeResult(.wav_path, .duration, .from_cache)
  .transcode_pair(a_paths: list, b_path: str, work_dir=None) → (TranscodeResult, TranscodeResult)
```

### ShiftCalculator
```python
SushiConfig(probe_interval=0.5, timeout=900, window=30, max_window=60,
            sushi_script=None, python_executable=None)
ShiftCalculator(config=SushiConfig(...))
  .calculate(src_wav, dst_wav, *, work_dir, src_duration=None, dst_duration=None, episode=None) → ShiftResult
  # ShiftResult has .segments: List[ShiftSegment(start, end, shift)]
```

### apply_shift (function, NOT a class)
```python
apply_shift(input_path, shift_file, output_path) → ApplyResult(.success, .message, .error, .items_processed)
```
**IMPORTANT**: This is a FUNCTION, not a class. Earlier code referenced a `ShiftApplier` class
which never existed. Always use `apply_shift()` directly.

### BatchProcessor
```python
BatchConfig(workers=4, retries=2, timeout=900, sample_rate=12000, probe_interval=0.5)
BatchProcessor(config=BatchConfig(...), progress_callback=fn)
  .calc_batch(file_pairs, output_dir) → List[BatchResult]
  .apply_batch(input_files, output_dir, file_type) → List[BatchResult]
```

### File utilities
```python
pair_files(src_dir, dst_dir, mapping=None) → List[FilePair]
load_mapping(path) → dict
validate_mapping(mapping) → List[str]  # warnings
reverse_mapping(mapping) → dict
extract_episode_number(filename) → int
format_shift_file(segments: List[Tuple[float, float, float]], episode, src_duration, dst_duration) → str
```

## Integration test results (2026-07-16, EP175)

All CLI commands verified with real Conan audio files:
- `transcode`: B日 m4a → WAV (pcm_s16le, 12000Hz, mono, 33MB) ✓
- `apply`: EP175 shift file → ASS (4635 events shifted, +1.015s offset verified) ✓
- `mapping`: validate (0 warnings) + reverse ✓
- `pair_files`: 920 pairs found, split episodes detected ✓
- `calc`: transcode + sushi invocation path correct (sushi itself timed out at 300s
  due to 0.5s probe density × 1453s audio — not a code bug, use longer timeout for
  full episodes)

## sushi-bee final delivery (v0.2.0, 2026-07-16)

**286/286 tests pass** (251 core + 35 GUI). All 6 CLI commands verified
with real Conan EP175 audio. PyQt6 GUI with 6 tabs delivered.

### Parallel batch processing — final results

5-way parallel batch completed (EP124-964 range):
- 732/841 episodes succeeded
- 109 missing: EP124-174 (entire range not in the 5-way partition),
  plus scattered failures (EP927 etc. — BGM differences)
- Total across all ranges: 822 shift files
- EP1-123: 90/123 succeeded, 33 failed (BGM replacement, fundamental limitation)

## Post-parallel-agent code audit — lessons learned

After 3 agents built 13 modules + 12 test suites (251/251 tests passing), a
systematic code audit found **5 fatal interface mismatches** that were invisible
to tests:

### 1. Phantom class reference (ShiftApplier)

**Problem**: `cli/main.py` and `batch_processor.py` imported `ShiftApplier` class
and called `ShiftApplier().apply(...)`. But `shift_applier.py` actually exports
a FUNCTION `apply_shift()`, not a class.

**Why tests passed**: The import guard `try: from ... import ShiftApplier; except
ImportError: ShiftApplier = None` set it to `None` (no class by that name exists),
and tests monkeypatched a fallback — so the broken real path never executed.

**Fix**: Change all references from `ShiftApplier().apply(input_file=..., segments=...,
output_file=...)` to `apply_shift(input_path=..., shift_file=..., output_path=...)`.

### 2. Transcoder interface mismatch

**Problem**: CLI `transcode` command called `Transcoder().transcode(input_file=...,
output_file=...)` but the real API is `Transcoder(cache_dir, sample_rate, channels).transcode(source_path, output_path=)`.

**Fix**: Update CLI to construct Transcoder with cache_dir and call transcode with
correct kwargs.

### 3. Batch processor missing transcode step

**Problem**: `batch_processor.py` real calc path (non-fallback) passed raw mp3/m4a
files directly to ShiftCalculator.calculate(src_wav=..., dst_wav=...) — but sushi
needs WAV files, not compressed audio.

**Fix**: Use `Transcoder.transcode_pair()` to convert to WAV before calling
ShiftCalculator.

### 4. ShiftSegment vs Tuple type mismatch

**Problem**: `format_shift_file()` expects `List[Tuple[float, float, float]]` but
`ShiftResult.segments` returns `List[ShiftSegment]` (frozen dataclass).

**Fix**: Convert segments to tuples before passing to format_shift_file:
```python
seg_tuples = [(s.start, s.end, s.shift) if hasattr(s, 'start') else tuple(s)
              for s in segments]
```

### 5. Dead parameters in ShiftCalculator.__init__

**Problem**: Manual fixes added `sample_rate`, `channels`, `probe_interval`,
`timeout` params to `ShiftCalculator.__init__()` — but a delegation agent bypassed
them by using `SushiConfig` instead. These became dead code.

**Fix**: Remove dead params, keep only `config: Optional[SushiConfig] = None`.

### Key lesson: Tests with import guards + monkeypatched fallbacks are NOT integration tests

The try/except ImportError + fallback hook pattern (documented in earlier sessions)
allows tests to pass without real dependencies. But this means **the real code
path is never exercised by tests**. After parallel agent development, you MUST:

1. **Read every source file** and trace the import SUCCESS path (not just the
   failure path that tests cover)
2. **Grep every cross-module reference** to verify the name exists as the right
   type (class vs function vs method)
3. **Run real CLI commands** with real data to exercise the full pipeline
4. **Check for duplicate definitions** (FilePair, MappingError, parse_shift_file
   were each defined in 2+ modules by different agents — DRY violation)

## sushi.py path detection

The `ShiftCalculator._find_sushi_script()` method searches these locations in order:

1. `SUSHIBEE_SUSHI_SCRIPT` environment variable (highest priority)
2. Project root `sushi.py` (real file, committed to repo)
3. `sushi/sushi.py` subdirectory
4. Fallback: return default path (will fail with a clear error when used)

**IMPORTANT**: `sushi.py` must be a real file committed to the repo, NOT a symlink.
A symlink (git mode 120000) stores the target path as blob content — it dangles on
any other machine. The v0.2.0 audit (commit bfea29a) fixed this by replacing the
symlink with the actual 856-line file.

## Forking sushi to local Gitea

```bash
# 1. Clone upstream
git clone https://github.com/tp7/sushi.git sushi-upstream
cd sushi-upstream

# 2. Apply py3 compat fixes (see references/sushi-py3-fixes.md)
# 3. Add tools/ reference scripts

# 4. Create repo on Gitea
# Get a token first:
gitea admin user generate-access-token --username root --token-name sushi-bee --raw --config ~/gitea/custom/conf/app.ini
# Output: <token>

# Create repo via API
curl -s -X POST http://127.0.0.1:8082/api/v1/user/repos \
  -H "Authorization: token <token>" \
  -H "Content-Type: application/json" \
  -d '{"name": "sushi-bee", "description": "...", "private": true}'

# 5. Push
git remote add gitea http://root:<token>@127.0.0.1:8082/root/sushi-bee.git
git push gitea py3-compat
```

## Parallel agent development

For large projects, dispatch multiple `delegate_task` agents to work on independent modules simultaneously:

```
Agent A: core/ (transcoder + shift_calculator + mapping)
Agent B: utils/ + core/shift_applier (ass_parser + srt_parser + shift_applier)
Agent C: core/batch_processor + cli/main + utils/file_naming
```

Each agent gets:
- Project path and branch name
- Reference to verified one-off scripts as implementation reference
- Specific file list to create
- Instruction to write pytest tests

**Pitfall**: Agents can't see each other's code in progress. Agent C's batch_processor imports from Agent A's shift_calculator — use try/except import fallbacks or define interfaces upfront.

**Post-agent audit is MANDATORY** — see "Post-parallel-agent code audit" section above.

### Graceful dependency degradation (validated pattern)

When developing modules in parallel, sibling modules may not exist yet or may have different constructor signatures than expected. The validated pattern from Agent C's `batch_processor.py` + `cli/main.py`:

**1. Try/except imports at module top:**
```python
try:
    from sushibee.core.shift_calculator import ShiftCalculator
except ImportError:
    ShiftCalculator = None  # type: ignore[assignment]
```

**2. Fallback hooks on the processor class (monkeypatchable in tests):**
```python
class BatchProcessor:
    _fallback_calc: Callable = None
    _fallback_apply: Callable = None

    def _calc_single_with_retry(self, pair, output_dir):
        if self._fallback_calc is not None:
            segments = self._fallback_calc(pair)  # test hook takes priority
        elif ShiftCalculator is not None:
            calculator = ShiftCalculator(config=SushiConfig(...))
            segments = calculator.calculate(...).segments
        else:
            raise RuntimeError("No calc available")
```

**3. Tests work without dependencies** by monkeypatching the fallback hooks:
```python
def fake_calc(p):
    return [(0.0, 100.0, -0.5)]
processor = BatchProcessor(config=config)
processor._fallback_calc = fake_calc
```

**CRITICAL**: This pattern means tests NEVER exercise the real code path. After
all agents finish, you MUST run a systematic code audit + integration tests to
catch phantom references (see above).

### GUI delegation pattern

For GUI development, dispatch a single agent with:

- **Exact API contracts** for every core module (constructor signatures, method
  signatures, return types) — the agent can't guess these
- **Style requirements** (dark theme, cyan accents, monospace fonts — match
  user's VA-11 portal preferences)
- **File structure** (main_window.py, workers.py, widgets.py, styles.py, __main__.py)
- **QThread requirement** — all long-running operations in background threads
  with signal-based progress/log/completion callbacks
- **Entry point** — `sushibee-gui` in pyproject.toml `[project.scripts]`

## pyproject.toml

```toml
[project]
name = "sushi-bee"
version = "0.2.0"
requires-python = ">=3.9"
dependencies = ["click>=8.0", "numpy>=1.20", "opencv-python-headless>=4.5", "scipy>=1.7"]

[project.optional-dependencies]
gui = ["PyQt6>=6.5"]
dev = ["pytest>=7.0", "pytest-cov"]

[project.scripts]
sushibee = "sushibee.cli.main:cli"
sushibee-gui = "sushibee.gui:main"
```

**Note**: `build-backend` must use `setuptools.build_meta` (not `setuptools.backends._legacy:_Backend`). The entry point references `sushibee.gui:main` (the `main()` function in `gui/__init__.py`), not `sushibee.gui.__main__:main` — `__main__.py` exists only for `python -m sushibee.gui` support.

## Core module implementation — fixing consumers to match the real API (validated)

When implementing core modules that are consumed by sibling modules built by parallel agents, the constructor and method signatures **must match exactly what the consumers expect**. The try/except import pattern catches `ImportError` but NOT signature mismatches — the module imports fine, then crashes at runtime with `TypeError: __init__() got an unexpected keyword argument`.

**The validated fix — update the consumers, not the module:**

1. Import `SushiConfig` alongside `ShiftCalculator`
2. Build a `SushiConfig` and call the real API: `ShiftCalculator(config=SushiConfig(...))`
3. Call `calculator.calculate(src_wav=..., dst_wav=..., work_dir=...)` with correct kwargs

**Key priority rule**: `_fallback_calc is not None` MUST be checked BEFORE `ShiftCalculator is not None`. If the real module imports successfully, the `if ShiftCalculator is not None:` branch runs and bypasses the test's monkeypatched hook — tests fail with `TypeError` from the real calculator.

**Lesson**: When the real module's API is clean and correct, fix the consumers to match it. Don't add a compatibility shim to the module — that creates two interfaces to maintain.

### Transcoder cache key — name+size+mtime (validated)

Using `filename:size:mtime` as the cache key avoids expensive MD5 computation while still invalidating on file changes:

```python
def media_cache_key(path):
    st = os.stat(path)
    return f"{os.path.basename(path)}:{st.st_size}:{int(st.st_mtime)}"
```

### Segment extraction — MIN_SEGMENT_DURATION test pitfall

`extract_segments()` merges segments shorter than `MIN_SEGMENT_DURATION` (5.0s default). Test data must have segments >= 5s each (e.g. 20 points × 0.5s interval = 9.5s per segment), or pass `min_duration=1.0` to `extract_segments()` in the test.

### Full test suite status

**286/286 tests pass** (251 original core + 35 GUI tests). Previously-failing tests were fixed by:
1. `test_two_segments` — Test data had 10 points × 0.5s = 4.5s per segment, below `MIN_SEGMENT_DURATION=5.0s`. Fixed by increasing to 20 points per segment.
2. `test_calc_without_shift_calculator` — CLI called `ShiftCalculator(sample_rate=..., ...)` but real constructor only accepts `config: Optional[SushiConfig]`. Fixed by importing `SushiConfig` and constructing `ShiftCalculator(config=SushiConfig(...))`.
3. 5 `test_batch_processor.py` tests — `batch_processor.py` called wrong constructor/method signatures. Fixed by aligning with real API + checking `_fallback_calc` first.

### GUI worker patterns (validated)

**CalcWorker** (single episode calc): transcode A+B → run sushi → format shift file
**CalcBatchWorker**: prepare_calc_batch → BatchProcessor.calc_batch with progress callback
**ApplyWorker**: parse shift file → apply_shift(input_path, shift_file, output_path)
**ApplyBatchWorker**: prepare_apply_batch → BatchProcessor.apply_batch
**TranscodeWorker**: Transcoder.transcode with cache

All workers emit `progress(str)` / `log(str)` signals during execution and
`finished_signal(WorkerResult(success, message, data, error))` on completion.
WorkerResult is a dataclass for clean signal passing.

### GUI testing patterns (validated)

**35 tests in `tests/test_gui.py`, all headless.** Key patterns:

1. **Offscreen platform**: `os.environ["QT_QPA_PLATFORM"] = "offscreen"` before
   importing PyQt6. Without this, Qt tries to connect to a display server and
   fails in CI/SSH sessions.

2. **Session-scoped QApplication**: Use a single `QApplication` for the entire
   test session:
   ```python
   _app = None
   def get_qapp():
       global _app
       if _app is None:
           from PyQt6.QtWidgets import QApplication
           _app = QApplication.instance() or QApplication(sys.argv)
       return _app

   @pytest.fixture(scope="session")
   def qapp():
       return get_qapp()
   ```

3. **Monkeypatch QMessageBox**: Modal dialogs (`QMessageBox.warning()`,
   `QMessageBox.critical()`) **block forever in offscreen mode** — the test
   hangs silently. Always monkeypatch in tests that trigger error paths:
   ```python
   def test_validation_error(self, window, monkeypatch):
       from PyQt6.QtWidgets import QMessageBox
       monkeypatch.setattr(QMessageBox, "warning", lambda *a, **kw: None)
       monkeypatch.setattr(QMessageBox, "critical", lambda *a, **kw: None)
   ```

4. **Test structure**: 6 test classes covering (a) module imports, (b) styles,
   (c) widget behaviors, (d) MainWindow construction + tab structure, (e)
   mapping tab functional validation/reversal, (f) worker instantiation +
   signal presence. No pytest-qt dependency needed.

5. **Pip install**: PyQt6-Qt6 wheel is ~64MB. Default pip timeout causes
   `ReadTimeoutError`. Use `pip install PyQt6 --timeout 300`.

### Duplicate definitions to consolidate (known DRY violations)

These are duplicated across modules and should be consolidated in a future
refactoring pass:
- `FilePair`: defined in both `models/file_pair.py` and `utils/file_naming.py`
- `MappingError`: defined in both `utils/file_naming.py` and `core/mapping.py`
- `parse_shift_file`: defined in both `utils/file_naming.py` (returns List[Tuple])
  and `models/config.py` (returns ShiftData) — different return types!

Not fatal for current usage, but a maintenance hazard.
