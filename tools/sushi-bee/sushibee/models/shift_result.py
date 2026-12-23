"""Data models for shift calculation results.

Represents the multi-segment offset file format described in design.md §3:

    # EP{N} A日→B日 偏移值
    # A日时长: 1493.077s, B日时长: 1496.571s
    # 有效率: 2965/2986 (99.3%)
    # 分段数: 3
    # 格式: 起始秒 结束秒 偏移秒
    0.000 104.500 -0.176
    105.000 1445.500 -5.098
    1446.000 1492.500 -4.889
"""
from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from typing import List, Optional, Tuple


# Type alias for a single shift segment: (start_sec, end_sec, shift_sec)
ShiftSegment = Tuple[float, float, float]

_SRC_DUR_RE = re.compile(
    r"(?:源时长|A日时长|src\s*duration|source\s*duration)\s*[:：]\s*(\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
_DST_DUR_RE = re.compile(
    r"(?:目标时长|B日时长|dst\s*duration|dest(?:ination)?\s*duration)\s*[:：]\s*(\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
_VALID_RATIO_RE = re.compile(r"(\d+)\s*/\s*(\d+)")


@dataclass
class ShiftResult:
    """Parsed result of a sushi shift calculation.

    Attributes:
        segments: List of (start, end, shift) tuples in seconds.
        source_duration: Duration of the source (A) audio in seconds.
        dest_duration: Duration of the destination (B) audio in seconds.
        valid_count: Number of valid probe points.
        total_count: Total number of probe points.
        episode: Optional episode number / label.
    """

    segments: List[ShiftSegment] = field(default_factory=list)
    source_duration: float = 0.0
    dest_duration: float = 0.0
    valid_count: int = 0
    total_count: int = 0
    episode: Optional[str] = None

    # -- Properties ----------------------------------------------------------

    @property
    def valid_ratio(self) -> float:
        """Fraction of valid probe points (0.0–1.0)."""
        if self.total_count == 0:
            return 0.0
        return self.valid_count / self.total_count

    @property
    def segment_count(self) -> int:
        return len(self.segments)

    @property
    def is_empty(self) -> bool:
        return len(self.segments) == 0

    @property
    def first_shift(self) -> float:
        """Shift value of the first segment (0.0 if empty)."""
        return self.segments[0][2] if self.segments else 0.0

    # -- Shift lookup -------------------------------------------------------

    def get_shift(self, timestamp: float) -> float:
        """Return the shift value applicable at *timestamp*.

        - Before the first segment → first segment's shift.
        - After the last segment → last segment's shift.
        - In a gap between segments → previous segment's shift.
        """
        if not self.segments:
            return 0.0
        segs = self.segments
        if len(segs) > 1 and any(
            (segs[i][0], segs[i][1]) > (segs[i + 1][0], segs[i + 1][1])
            for i in range(len(segs) - 1)
        ):
            segs = sorted(segs, key=lambda s: (s[0], s[1]))
        if timestamp < segs[0][0]:
            return segs[0][2]
        if timestamp >= segs[-1][1]:
            return segs[-1][2]
        for start, end, shift in segs:
            if start <= timestamp <= end:
                return shift
        # In a gap between two segments → use previous segment's shift.
        for i in range(len(segs) - 1):
            if segs[i][1] < timestamp < segs[i + 1][0]:
                return segs[i][2]
        return segs[-1][2]

    # -- Serialization ------------------------------------------------------

    def to_text(self) -> str:
        """Serialize to the multi-segment text format."""
        lines: List[str] = []
        ep_label = self.episode or ""
        if ep_label:
            lines.append(f"# {ep_label} 偏移值")
        lines.append(
            f"# 源时长: {self.source_duration:.3f}s, "
            f"目标时长: {self.dest_duration:.3f}s"
        )
        pct = 100.0 * self.valid_ratio
        lines.append(
            f"# 有效率: {self.valid_count}/{self.total_count} ({pct:.1f}%)"
        )
        lines.append(f"# 分段数: {self.segment_count}")
        lines.append("# 格式: 起始秒 结束秒 偏移秒")
        for start, end, shift in self.segments:
            lines.append(f"{start:.3f} {end:.3f} {shift:.3f}")
        return "\n".join(lines) + "\n"

    def save(self, path: str) -> str:
        """Write to *path* and return it."""
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(self.to_text())
        return path

    # -- Deserialization ----------------------------------------------------

    @classmethod
    def from_text(cls, text: str) -> "ShiftResult":
        """Parse the multi-segment text format.

        Comment lines (starting with ``#``) are parsed for metadata;
        data lines are ``start end shift`` floats.
        """
        segments: List[ShiftSegment] = []
        source_dur = 0.0
        dest_dur = 0.0
        valid_count = 0
        total_count = 0
        episode: Optional[str] = None

        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            if line.startswith("#"):
                lower = line.lower()
                # Parse duration metadata (supports Chinese and English formats)
                src_m = _SRC_DUR_RE.search(line)
                if src_m:
                    source_dur = float(src_m.group(1))
                dst_m = _DST_DUR_RE.search(line)
                if dst_m:
                    dest_dur = float(dst_m.group(1))
                if not src_m and not dst_m and ("时长" in line or "duration" in lower):
                    nums = re.findall(r"\d+(?:\.\d+)?", line)
                    if len(nums) >= 1 and source_dur == 0.0:
                        source_dur = float(nums[0])
                    if len(nums) >= 2 and dest_dur == 0.0:
                        dest_dur = float(nums[1])
                if "有效率" in line or "valid" in lower:
                    m = _VALID_RATIO_RE.search(line)
                    if m:
                        valid_count = int(m.group(1))
                        total_count = int(m.group(2))
                if (
                    episode is None
                    and ("偏移值" in line or "shift values" in lower or "episode" in lower)
                    and "格式" not in line
                    and "format:" not in lower
                ):
                    header = line.lstrip("#").strip()
                    header = re.sub(r"\s*(?:偏移值|shift values)\s*$", "", header, flags=re.IGNORECASE).strip()
                    episode = header or line.lstrip("#").strip()
                continue

            data_part = line.split("#", 1)[0].strip()
            parts = data_part.split()
            if len(parts) >= 3:
                try:
                    start = float(parts[0])
                    end = float(parts[1])
                    shift = float(parts[2])
                except ValueError:
                    continue
                if not (math.isfinite(start) and math.isfinite(end) and math.isfinite(shift)):
                    continue
                if start > end:
                    continue
                segments.append((start, end, shift))

        segments.sort(key=lambda s: (s[0], s[1]))

        return cls(
            segments=segments,
            source_duration=source_dur,
            dest_duration=dest_dur,
            valid_count=valid_count,
            total_count=total_count,
            episode=episode,
        )

    @classmethod
    def from_file(cls, path: str) -> "ShiftResult":
        with open(path, "r", encoding="utf-8-sig") as fh:
            return cls.from_text(fh.read())

    def __repr__(self) -> str:
        return (
            f"ShiftResult(segments={len(self.segments)}, "
            f"valid={self.valid_count}/{self.total_count}, "
            f"first_shift={self.first_shift:+.3f}s)"
        )
