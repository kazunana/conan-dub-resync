"""
SRT subtitle parser with multi-segment shift support.

Reads an SRT (SubRip) file, applies non-linear time-axis shifts (different
shift values for different time ranges), and writes the result.

SRT entry format::

    1
    00:14:21,960 --> 00:14:22,960
    HOW DID IT END UP LIKE THIS?

SRT time format: ``HH:MM:SS,mmm``  (milliseconds, 3 digits)

This module is self-contained.
"""

from __future__ import annotations

import codecs
import re
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from sushibee.models.config import ShiftData

# ----------------------------------------------------------------------
# Regexes
# ----------------------------------------------------------------------

#: Match a full SRT entry (index, timecodes, text) — used with finditer.
_SRT_ENTRY_RE = re.compile(
    r"(?P<index>\d+)\s*"
    r"(?P<start>\d{1,2}:\d{2}:\d{2},\d{3})"
    r"\s*-->\s*"
    r"(?P<end>\d{1,2}:\d{2}:\d{2},\d{3})"
    r"\s*\n"
    r"(?P<text>.*?)"                       # text (non-greedy, can be multi-line)
    r"(?=\n\s*\d+\s*\n|\Z)",              # lookahead: next entry or end
    flags=re.DOTALL,
)

#: Match a single timecode line for parsing.
_TIMECODE_RE = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2}),(\d{3})"
)


# ----------------------------------------------------------------------
# Time helpers
# ----------------------------------------------------------------------

def srt_time_to_seconds(time_str: str) -> float:
    """Convert ``HH:MM:SS,mmm`` to seconds."""
    m = _TIMECODE_RE.match(time_str.strip())
    if not m:
        raise ValueError(f"Invalid SRT time: {time_str!r}")
    h = int(m.group(1))
    mi = int(m.group(2))
    s = int(m.group(3))
    ms = int(m.group(4))
    return h * 3600 + mi * 60 + s + ms / 1000.0


def seconds_to_srt_time(sec: float) -> str:
    """Convert seconds to ``HH:MM:SS,mmm`` format.

    Negative values are clamped to zero.
    """
    if sec < 0:
        sec = 0.0
    ms_total = round(sec * 1000)
    h = int(ms_total // 3_600_000)
    m = int((ms_total % 3_600_000) // 60_000)
    s = int((ms_total % 60_000) // 1000)
    ms = int(ms_total % 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


# ----------------------------------------------------------------------
# Data classes
# ----------------------------------------------------------------------

@dataclass
class SrtEvent:
    """A single SRT subtitle entry."""

    index: int           # sequence number (1-based)
    start: float         # start time in seconds
    end: float           # end time in seconds
    text: str            # subtitle text (may contain newlines)

    def to_entry(self) -> str:
        """Serialise to SRT entry text (without trailing newline)."""
        return (
            f"{self.index}\n"
            f"{seconds_to_srt_time(self.start)} --> {seconds_to_srt_time(self.end)}\n"
            f"{self.text}"
        )


@dataclass
class SrtScript:
    """A parsed SRT file."""

    events: List[SrtEvent] = field(default_factory=list)

    @classmethod
    def from_file(cls, path: str) -> "SrtScript":
        """Read and parse an SRT file."""
        with codecs.open(path, encoding="utf-8-sig") as fh:
            text = fh.read()

        events: List[SrtEvent] = []
        for m in _SRT_ENTRY_RE.finditer(text):
            events.append(SrtEvent(
                index=int(m.group("index")),
                start=srt_time_to_seconds(m.group("start")),
                end=srt_time_to_seconds(m.group("end")),
                text=m.group("text").strip(),
            ))

        return cls(events=events)

    def to_text(self) -> str:
        """Serialise back to SRT text."""
        return "\n\n".join(ev.to_entry() for ev in self.events)

    def save_to_file(self, path: str) -> None:
        """Write the script to *path* (UTF-8)."""
        with codecs.open(path, encoding="utf-8", mode="w") as fh:
            fh.write(self.to_text())


# ----------------------------------------------------------------------
# Shift application
# ----------------------------------------------------------------------

def apply_shift_to_srt_event(
    event: SrtEvent,
    shift_data: ShiftData,
    time_offset: float = 0.0,
) -> SrtEvent:
    """Apply a (possibly multi-segment) shift to a single SRT event.

    Parameters:
        event: the SRT event to modify.
        shift_data: the shift segments.
        time_offset: additional offset added to start/end before looking up
            the shift (used for split-episode merging).

    Returns:
        A new SrtEvent with adjusted times.  The original is not mutated.
    """
    start = event.start + time_offset
    end = event.end + time_offset

    start_shift = shift_data.get_shift(start)
    end_shift = shift_data.get_shift(end)

    new_start = start + start_shift
    new_end = end + end_shift

    if new_start < 0:
        new_start = 0.0
    if new_end < 0:
        new_end = 0.0

    return SrtEvent(
        index=event.index,
        start=new_start,
        end=new_end,
        text=event.text,
    )


def apply_shift_to_srt(
    input_path: str,
    shift_data: ShiftData,
    output_path: str,
    time_offset: float = 0.0,
) -> int:
    """Apply a shift to an SRT file and write the result.

    Parameters:
        input_path: path to the input .srt file.
        shift_data: the shift segments.
        output_path: path for the output .srt file.
        time_offset: additional time offset (for split-episode merging).

    Returns:
        Number of entries shifted.
    """
    script = SrtScript.from_file(input_path)
    shifted_events = [
        apply_shift_to_srt_event(ev, shift_data, time_offset)
        for ev in script.events
    ]
    script.events = shifted_events
    script.save_to_file(output_path)
    return len(shifted_events)
