"""Shift calculator: run sushi and compute multi-segment shift values.

Workflow (design.md §3):
1. Generate a probe ASS subtitle (one dialogue line per ``probe_interval``
   seconds spanning the source audio duration).
2. Invoke ``sushi.py`` with the source WAV, destination WAV, and probe ASS.
3. Parse sushi's verbose log output for ``shift:`` / ``diff:`` lines.
4. Filter invalid points (|shift| > 10s), extract segments by detecting
   shift discontinuities > 0.1s, merge short segments, take median per
   segment, and cover the full timeline.
5. Output a :class:`ShiftResult` with the multi-segment offset values.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import wave
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import numpy as np

from sushibee.models.shift_result import ShiftResult, ShiftSegment
from sushibee.utils.ffmpeg import probe_duration

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

DEFAULT_PROBE_INTERVAL = 0.5  # seconds between probe subtitle lines
DEFAULT_SUSHI_TIMEOUT = 900  # 15 minutes
DEFAULT_SUSHI_WINDOW = 30
DEFAULT_SUSHI_MAX_WINDOW = 60
MIN_SAMPLE_RATE = 12000  # AGENTS.md §7: <12000 Hz triggers cv2.matchTemplate crash

# Sushi verbose log line format:
#   0:00:00.00-0:00:01.00: shift: 0.1234567890, diff: 0.0123456789
_FLOAT_RE = r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?"
_SUSHI_SHIFT_RE = re.compile(
    rf"(\d+:\d+:\d+\.\d+)-(\d+:\d+:\d+\.\d+):\s*shift:\s*"
    rf"({_FLOAT_RE}),\s*diff:\s*({_FLOAT_RE})"
)
_SUSHI_BROKEN_RE = re.compile(
    r"Events from (\d+:\d+:\d+\.\d+) to (\d+:\d+:\d+\.\d+) will most likely be broken!"
)

# Shift values outside this range are considered invalid (mismatches).
MAX_VALID_SHIFT = 10.0  # seconds

# Shift change > this threshold = new segment boundary.
SEGMENT_BREAK_THRESHOLD = 0.1  # seconds

# Minimum segment duration; shorter segments are merged into neighbors.
MIN_SEGMENT_DURATION = 5.0  # seconds


# ---------------------------------------------------------------------------
# Probe ASS generation
# ---------------------------------------------------------------------------


def _fmt_time(t: float) -> str:
    """Format seconds as ``H:MM:SS.cc`` (ASS time format) with proper carry."""
    if t < 0:
        t = 0.0
    cs = round(t * 100)
    h = cs // 360000
    m = (cs // 6000) % 60
    s = (cs // 100) % 60
    c = cs % 100
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


def generate_probe_ass(
    duration: float,
    output_path: str,
    *,
    interval: float = DEFAULT_PROBE_INTERVAL,
) -> int:
    """Generate a probe ASS subtitle covering *duration* seconds.

    One dialogue line per *interval* seconds, each 1.0s long.
    Returns the number of dialogue lines generated.
    """
    if interval <= 0:
        raise ValueError(f"probe interval must be > 0 (got {interval})")
    lines = [
        "[Script Info]",
        "Title: Probe",
        "ScriptType: v4.00+",
        "PlayResX: 1920",
        "PlayResY: 1080",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, "
        "SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, "
        "MarginV, Encoding",
        "Style: Default,Arial,48,&Hffffff,&Hffffff,&H0,&H0,"
        "0,0,0,0,100,100,0,0,1,2,0,2,10,10,10,0",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, "
        "MarginV, Effect, Text",
    ]

    count = 0
    while True:
        t = count * interval
        if t >= duration:
            break
        lines.append(
            f"Dialogue: 0,{_fmt_time(t)},{_fmt_time(t + 1.0)},"
            f"Default,,0,0,0,,probe"
        )
        count += 1

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return count


# ---------------------------------------------------------------------------
# Sushi log parsing
# ---------------------------------------------------------------------------


def _parse_sushi_time(t: str) -> float:
    """Parse ``H:MM:SS.cc`` → seconds."""
    h, m, s = t.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def parse_sushi_log(
    log_text: str,
    *,
    max_valid_shift: float = MAX_VALID_SHIFT,
    max_diff: Optional[float] = None,
    exclude_broken_min_sec: float = 5.0,
) -> Tuple[List[Tuple[float, float, float]], List[Tuple[float, float, float]]]:
    """Parse sushi verbose log output.

    Returns ``(dense, valid)`` where:
    - ``dense``: all parsed ``(time, shift, diff)`` tuples.
    - ``valid``: subset where ``|shift| < max_valid_shift`` (and optionally ``diff <= max_diff``),
      excluding long back-filled broken spans logged by sushi (e.g. redundant split-part OP/ED).
    """
    broken_spans: List[Tuple[float, float]] = []
    dense: List[Tuple[float, float, float]] = []
    for line in log_text.splitlines():
        bm = _SUSHI_BROKEN_RE.search(line)
        if bm:
            bs = _parse_sushi_time(bm.group(1))
            be = _parse_sushi_time(bm.group(2))
            if be - bs >= exclude_broken_min_sec:
                broken_spans.append((bs, be))
            continue
        m = _SUSHI_SHIFT_RE.search(line)
        if m:
            t = _parse_sushi_time(m.group(1))
            shift = float(m.group(3))
            diff = float(m.group(4))
            dense.append((t, shift, diff))

    def _in_broken(t: float) -> bool:
        return any(bs <= t <= be for bs, be in broken_spans)

    valid = [s for s in dense if abs(s[1]) < max_valid_shift and not _in_broken(s[0])]
    if not valid:
        # Fallback without broken exclusion if every line was marked broken
        valid = [s for s in dense if abs(s[1]) < max_valid_shift]
    if max_diff is not None and valid:
        filtered = [s for s in valid if s[2] <= max_diff]
        if filtered:
            valid = filtered
    return dense, valid


# ---------------------------------------------------------------------------
# Segment extraction
# ---------------------------------------------------------------------------


def extract_segments(
    valid: List[Tuple[float, float, float]],
    *,
    break_threshold: float = SEGMENT_BREAK_THRESHOLD,
    min_duration: float = MIN_SEGMENT_DURATION,
    total_duration: Optional[float] = None,
    cover_from_zero: bool = True,
) -> List[ShiftSegment]:
    """Extract multi-segment shift values from valid probe points.

    Algorithm (ported from batch_shift.py):
    1. Sort by time.
    2. Group consecutive points where shift changes < ``break_threshold``.
    3. Merge segments shorter than ``min_duration`` into neighbors.
    4. Take median shift per segment.
    5. Prepend a segment from 0.0 if the first segment doesn't start at 0.
    """
    if not valid:
        # Fallback: single zero-shift segment
        end = total_duration if total_duration else 1500.0
        return [(0.0, end, 0.0)]

    valid = sorted(valid, key=lambda x: x[0])

    # Step 1: detect segment boundaries
    raw_segments: List[Tuple[float, float, float, list]] = []
    current_shift = valid[0][1]
    current_start = valid[0][0]
    current_points = [valid[0]]

    for i in range(1, len(valid)):
        if abs(valid[i][1] - current_shift) > break_threshold:
            raw_segments.append(
                (current_start, valid[i - 1][0], current_shift, current_points)
            )
            current_shift = valid[i][1]
            current_start = valid[i][0]
            current_points = [valid[i]]
        else:
            current_points.append(valid[i])
    raw_segments.append(
        (current_start, valid[-1][0], current_shift, current_points)
    )

    # Step 2: merge short segments into neighbors
    merged: List[Tuple[float, float, float, list]] = []
    for seg in raw_segments:
        if seg[1] - seg[0] < min_duration and merged:
            prev = merged[-1]
            merged[-1] = (
                prev[0],
                seg[1],
                prev[2],
                prev[3] + seg[3],
            )
        else:
            merged.append(seg)

    # Also merge a leading short glitch segment forward into its successor
    if len(merged) > 1 and (merged[0][1] - merged[0][0]) < min_duration:
        first = merged[0]
        second = merged[1]
        merged[1] = (first[0], second[1], second[2], first[3] + second[3])
        merged.pop(0)

    # Step 3: median shift per segment + coalesce adjacent same-shift segments
    coalesced: List[Tuple[float, float, float, list]] = []
    for s, e, _, points in merged:
        med = float(np.median([p[1] for p in points]))
        if coalesced and abs(coalesced[-1][2] - med) <= break_threshold:
            prev_s, _, _, prev_pts = coalesced[-1]
            combined = prev_pts + points
            coalesced[-1] = (
                prev_s,
                e,
                float(np.median([p[1] for p in combined])),
                combined,
            )
        else:
            coalesced.append((s, e, med, list(points)))

    result: List[ShiftSegment] = [(s, e, med) for s, e, med, _ in coalesced]

    # Step 4: cover from 0.0 (disabled for part k > 0 of split episodes so redundant OP is not kept)
    if cover_from_zero and result and result[0][0] > 0:
        result[0] = (0.0, result[0][1], result[0][2])

    return result


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _probe_wav_sample_rate(path: str) -> Optional[int]:
    """Return WAV sample rate if *path* is a readable RIFF WAVE file, else None."""
    try:
        with open(path, "rb") as fh:
            header = fh.read(12)
        if len(header) < 12 or header[:4] != b"RIFF" or header[8:12] != b"WAVE":
            return None
        with wave.open(path, "rb") as wf:
            return int(wf.getframerate())
    except (OSError, wave.Error, EOFError):
        return None


def _decode_subprocess_output(data: object) -> str:
    """Safely convert subprocess stdout/stderr (str, bytes, or None) to str."""
    if data is None:
        return ""
    if isinstance(data, bytes):
        return data.decode("utf-8", errors="replace")
    return str(data)


# ---------------------------------------------------------------------------
# Shift calculator
# ---------------------------------------------------------------------------


@dataclass
class SushiConfig:
    """Configuration for sushi invocation."""

    probe_interval: float = DEFAULT_PROBE_INTERVAL
    timeout: int = DEFAULT_SUSHI_TIMEOUT
    window: int = DEFAULT_SUSHI_WINDOW
    max_window: int = DEFAULT_SUSHI_MAX_WINDOW
    max_valid_shift: Optional[float] = None  # Defaults to max(65.0, max_window + 5.0)
    max_diff: Optional[float] = 0.45         # Reject poor-match points (diff > 0.45)
    cover_from_zero: bool = True
    sushi_script: Optional[str] = None  # Path to sushi.py
    python_executable: Optional[str] = None  # Python to run sushi with
    sample_rate: int = MIN_SAMPLE_RATE  # >= 12000 Hz (AGENTS.md §7)

    def __post_init__(self) -> None:
        if self.sample_rate < MIN_SAMPLE_RATE:
            raise ValueError(
                f"sample_rate must be >= {MIN_SAMPLE_RATE} Hz (got {self.sample_rate})"
            )
        if self.probe_interval <= 0:
            raise ValueError(
                f"probe_interval must be > 0 (got {self.probe_interval})"
            )
        if self.timeout <= 0:
            raise ValueError(f"timeout must be > 0 (got {self.timeout})")
        if self.window <= 0:
            raise ValueError(f"window must be > 0 (got {self.window})")
        if self.max_window < self.window:
            raise ValueError(
                f"max_window ({self.max_window}) must be >= window ({self.window})"
            )


class ShiftCalculator:
    """Calculate audio shift values using sushi.

    Parameters:
        config: :class:`SushiConfig` with sushi invocation parameters.
    """

    def __init__(self, config: Optional[SushiConfig] = None):
        self.config = config or SushiConfig()

        # Auto-detect sushi.py location
        if not self.config.sushi_script:
            self.config.sushi_script = self._find_sushi_script()

        # Auto-detect python executable
        if not self.config.python_executable:
            self.config.python_executable = sys.executable

    def _find_sushi_script(self) -> str:
        """Find sushi.py in common locations.

        Search order:
          1. SUSHIBEE_SUSHI_SCRIPT env var
          2. Project root (sushi.py)
          3. sushi/ subdirectory
          4. Sibling to sushibee package (../sushi_src/sushi.py)
        """
        # 1. Environment variable
        env_path = os.environ.get("SUSHIBEE_SUSHI_SCRIPT")
        if env_path and os.path.exists(env_path):
            return env_path

        pkg_dir = os.path.dirname(os.path.abspath(__file__))
        # sushibee/core/ → ../.. = project root
        project_root = os.path.dirname(os.path.dirname(pkg_dir))

        # 2. Project root
        candidate = os.path.join(project_root, "sushi.py")
        if os.path.exists(candidate):
            return candidate

        # 3. sushi/ subdirectory
        candidate = os.path.join(project_root, "sushi", "sushi.py")
        if os.path.exists(candidate):
            return candidate

        # 4. Return default (will fail with a clear error when used)
        return candidate

    # -- Public API ---------------------------------------------------------

    def calculate(
        self,
        src_wav: str,
        dst_wav: str,
        *,
        work_dir: str,
        src_duration: Optional[float] = None,
        dst_duration: Optional[float] = None,
        episode: Optional[str] = None,
    ) -> ShiftResult:
        """Run sushi and compute shift values.

        Parameters:
            src_wav: Source (A) WAV file path.
            dst_wav: Destination (B) WAV file path.
            work_dir: Directory for intermediate files (probe ASS, logs).
            src_duration: Source duration (seconds).  Probed if None.
            dst_duration: Destination duration (seconds). Probed if None.
            episode: Episode label for the result metadata.

        Returns:
            :class:`ShiftResult` with computed shift segments.
        """
        if not os.path.exists(src_wav):
            raise FileNotFoundError(f"Source WAV not found: {src_wav}")
        if not os.path.exists(dst_wav):
            raise FileNotFoundError(f"Destination WAV not found: {dst_wav}")

        # Guard sample rate >= 12000 Hz on real RIFF WAV inputs
        for label, wav_path in (("Source", src_wav), ("Destination", dst_wav)):
            wav_sr = _probe_wav_sample_rate(wav_path)
            if wav_sr is not None and wav_sr < MIN_SAMPLE_RATE:
                raise ValueError(
                    f"{label} WAV sample rate {wav_sr} Hz is below minimum "
                    f"{MIN_SAMPLE_RATE} Hz: {wav_path}"
                )

        os.makedirs(work_dir, exist_ok=True)

        # Probe durations if not provided
        if src_duration is None:
            src_duration = probe_duration(src_wav)
        if dst_duration is None:
            dst_duration = probe_duration(dst_wav)

        if src_duration <= 0:
            raise ValueError(
                f"Invalid source audio duration ({src_duration}s) for {src_wav}"
            )

        # Generate probe ASS
        probe_ass = os.path.join(work_dir, "probe.ass")
        generate_probe_ass(src_duration, probe_ass,
                           interval=self.config.probe_interval)

        probe_out = os.path.join(work_dir, "probe_shifted.ass")

        # Build sushi command
        cmd = [
            self.config.python_executable or sys.executable,
            self.config.sushi_script,
            "--src", src_wav,
            "--dst", dst_wav,
            "--script", probe_ass,
            "-o", probe_out,
            "--sample-rate", str(self.config.sample_rate),
            "--max-ts-duration", "0.01",
            "--max-ts-distance", "0.01",
            "--window", str(self.config.window),
            "--max-window", str(self.config.max_window),
            "-v",  # verbose
        ]

        # Set up environment so sushi can find its modules
        env = os.environ.copy()
        sushi_script = self.config.sushi_script or ""
        sushi_src_dir = os.path.dirname(os.path.abspath(sushi_script))
        existing_pypath = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (
            os.pathsep.join([sushi_src_dir, existing_pypath])
            if existing_pypath
            else sushi_src_dir
        )

        logger.info("Running sushi: %s", " ".join(cmd))

        log_path = os.path.join(work_dir, "sushi_log.txt")
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self.config.timeout,
                env=env,
            )
        except subprocess.TimeoutExpired as exc:
            # Persist partial output for diagnostics before propagating TimeoutError
            try:
                with open(log_path, "w", encoding="utf-8") as fh:
                    fh.write(_decode_subprocess_output(exc.stderr))
                    fh.write("\n--- stdout ---\n")
                    fh.write(_decode_subprocess_output(exc.stdout))
                    fh.write(f"\n--- timed out after {self.config.timeout}s ---\n")
            except OSError:
                pass
            raise TimeoutError(
                f"Sushi timed out after {self.config.timeout}s"
            ) from exc

        # Save log
        with open(log_path, "w", encoding="utf-8") as fh:
            fh.write(result.stderr or "")
            fh.write("\n--- stdout ---\n")
            fh.write(result.stdout or "")

        if result.returncode != 0:
            stderr_tail = (result.stderr or "")[-500:]
            logger.error("Sushi failed (rc=%d)", result.returncode)
            logger.error("stderr: %s", stderr_tail)
            raise RuntimeError(
                f"Sushi failed with exit code {result.returncode}. "
                f"Check {log_path} for details. stderr: {stderr_tail}"
            )

        # Parse shift lines from stderr (and stdout as fallback)
        log_text = result.stderr or ""
        shift_lines = [
            l for l in log_text.splitlines()
            if "shift:" in l and "diff:" in l
        ]
        if not shift_lines:
            # Fallback to stdout
            log_text = result.stdout or ""
            shift_lines = [
                l for l in log_text.splitlines()
                if "shift:" in l and "diff:" in l
            ]

        if not shift_lines:
            raise RuntimeError(
                "Sushi produced no shift lines in output. "
                f"Check {log_path} for details."
            )

        # Parse the full log (preserving broken-span warning lines!) using configured shift ceiling
        eff_max_shift = (
            self.config.max_valid_shift
            if self.config.max_valid_shift is not None
            else max(65.0, float(self.config.max_window) + 5.0)
        )
        dense, valid = parse_sushi_log(
            log_text,
            max_valid_shift=eff_max_shift,
            max_diff=self.config.max_diff,
        )

        if not valid:
            raise RuntimeError(
                f"Sushi found no valid matches (total={len(dense)}). "
                f"Check {log_path} for details."
            )

        # Extract segments
        segments = extract_segments(
            valid,
            total_duration=src_duration,
            cover_from_zero=self.config.cover_from_zero,
        )

        return ShiftResult(
            segments=segments,
            source_duration=src_duration,
            dest_duration=dst_duration,
            valid_count=len(valid),
            total_count=len(dense),
            episode=episode,
        )

    def calculate_and_save(
        self,
        src_wav: str,
        dst_wav: str,
        *,
        work_dir: str,
        output_path: str,
        **kwargs,
    ) -> ShiftResult:
        """Run :meth:`calculate` and save the result to *output_path*."""
        result = self.calculate(src_wav, dst_wav, work_dir=work_dir, **kwargs)
        result.save(output_path)
        return result
