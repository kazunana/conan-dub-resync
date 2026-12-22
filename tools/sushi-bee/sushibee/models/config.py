"""
Data models for sushi-bee.

Contains:
  - ShiftSegment: a single (start_sec, end_sec, shift_sec) triple
  - ShiftData:    collection of segments + metadata parsed from a shift file
  - parse_shift_file: parse the sushi-bee shift file format

Shift file format::

    # EP1 A日→B日 偏移值
    # A日时长: 1493.077s, B日时长: 1496.571s
    # 有效率: 2965/2986 (99.3%)
    # 分段数: 3
    # 格式: 起始秒 结束秒 偏移秒
    0.000 104.500 -0.176
    105.000 1445.500 -5.098
    1446.000 1492.500 -4.889
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import List, Optional, Tuple


@dataclass(frozen=True)
class ShiftSegment:
    """A single contiguous segment with a uniform shift value.

    Attributes:
        start: segment start time in seconds (inclusive)
        end:   segment end time in seconds (inclusive)
        shift: offset to add in seconds (negative = earlier, positive = later)
    """

    start: float
    end: float
    shift: float

    def __post_init__(self) -> None:
        if self.start > self.end:
            raise ValueError(
                f"Segment start ({self.start}) > end ({self.end})"
            )

    def contains(self, t: float) -> bool:
        """Return True if *t* falls within [start, end]."""
        return self.start <= t <= self.end


@dataclass
class ShiftData:
    """Collection of shift segments with optional metadata."""

    segments: List[ShiftSegment] = field(default_factory=list)
    # Metadata extracted from comment lines (optional, may be None)
    title: Optional[str] = None
    src_duration: Optional[float] = None
    dst_duration: Optional[float] = None
    valid_ratio: Optional[str] = None  # e.g. "2965/2986 (99.3%)"
    num_segments: Optional[int] = None

    # ------------------------------------------------------------------
    # Lookup
    # ------------------------------------------------------------------

    def get_shift(self, t: float) -> float:
        """Return the shift value applicable at time *t* (seconds).

        - Before the first segment: use the first segment's shift.
        - After the last segment:   use the last segment's shift.
        - Within a segment:         use that segment's shift.
        - In a gap between segments: use the preceding segment's shift
          (fall-back to the following segment if no preceding one).
        """
        if not self.segments:
            return 0.0

        # Before the first segment
        if t < self.segments[0].start:
            return self.segments[0].shift

        # After the last segment
        if t >= self.segments[-1].end:
            return self.segments[-1].shift

        # Exact segment match
        for seg in self.segments:
            if seg.contains(t):
                return seg.shift

        # Gap between segments — use the preceding segment
        for i in range(len(self.segments) - 1):
            if self.segments[i].end < t < self.segments[i + 1].start:
                return self.segments[i].shift

        return self.segments[-1].shift

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def is_single_segment(self) -> bool:
        """True if there is exactly one segment (uniform shift)."""
        return len(self.segments) == 1

    @property
    def is_empty(self) -> bool:
        return len(self.segments) == 0

    def __len__(self) -> int:
        return len(self.segments)


# ----------------------------------------------------------------------
# Parsing
# ----------------------------------------------------------------------

def parse_shift_file(path: str) -> ShiftData:
    """Parse a sushi-bee shift file and return a :class:`ShiftData`.

    The format is::

        # comments (optional metadata)
        start_sec end_sec shift_sec
        ...

    Parameters:
        path: path to the shift file.

    Returns:
        ShiftData with segments and any parsed metadata.

    Raises:
        FileNotFoundError: if *path* does not exist.
        ValueError: if the file contains no valid data lines.
    """
    if not os.path.exists(path):
        raise FileNotFoundError(f"Shift file not found: {path}")

    segments: List[ShiftSegment] = []
    title = None
    src_duration = None
    dst_duration = None
    valid_ratio = None
    num_segments_meta = None

    with open(path, encoding="utf-8") as fh:
        for raw_line in fh:
            line = raw_line.strip()
            if not line:
                continue

            if line.startswith("#"):
                # Try to extract metadata from common comment patterns
                low = line.lower()
                if "时长" in line or "duration" in low:
                    # e.g. "# A日时长: 1493.077s, B日时长: 1496.571s"
                    # or   "# src duration: 1493.077s, dst duration: 1496.571s"
                    import re

                    matches = list(re.finditer(r"(\d+(?:\.\d+)?)\s*s\b", line))
                    if not matches:
                        matches = list(re.finditer(r"(\d+(?:\.\d+)?)", line))
                    for m in matches:
                        val = float(m.group(1))
                        if src_duration is None:
                            src_duration = val
                        elif dst_duration is None:
                            dst_duration = val
                elif "有效率" in line or "valid" in low:
                    import re

                    m = re.search(
                        r"(\d+)\s*/\s*(\d+)\s*\(([\d.]+)%\)", line
                    )
                    if m:
                        valid_ratio = (
                            f"{m.group(1)}/{m.group(2)} "
                            f"({m.group(3)}%)"
                        )
                elif "分段数" in line or "segments" in low:
                    import re

                    m = re.search(r"(\d+)", line)
                    if m:
                        num_segments_meta = int(m.group(1))
                elif "偏移值" in line or "shift" in low:
                    if title is None:
                        title = line.lstrip("#").strip()
                continue

            # Data line: "start end shift"
            parts = line.split()
            if len(parts) >= 3:
                try:
                    start = float(parts[0])
                    end = float(parts[1])
                    shift = float(parts[2])
                except ValueError:
                    continue
                segments.append(ShiftSegment(start, end, shift))

    if not segments:
        raise ValueError(f"Shift file contains no valid data: {path}")

    return ShiftData(
        segments=segments,
        title=title,
        src_duration=src_duration,
        dst_duration=dst_duration,
        valid_ratio=valid_ratio,
        num_segments=num_segments_meta,
    )
