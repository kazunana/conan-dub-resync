"""
ASS subtitle parser with multi-segment shift support.

Reads an ASS (Advanced SubStation Alpha) file, applies non-linear time-axis
shifts (different shift values for different time ranges), and writes the
result.

ASS Dialogue format::

    Dialogue: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text

ASS time format: ``H:MM:SS.cc``  (centiseconds, 2 decimal places)

This module is self-contained — it does not depend on the legacy ``subs.py``
or ``common.py`` modules from the original sushi codebase.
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

#: Match a Dialogue or Comment line and capture the time fields.
#:   Dialogue: 0,0:00:01.42,0:00:03.36,Default,,0,0,0,,text
_EVENT_RE = re.compile(
    r"^(Dialogue|Comment):\s*"          # kind
    r"(-?\d+),"                         # layer
    r"([\d:.]+),"                       # start time
    r"([\d:.]+),"                       # end time
    r"(.*)"                             # rest (style, name, ..., text)
)


# ----------------------------------------------------------------------
# Time helpers
# ----------------------------------------------------------------------

def ass_time_to_seconds(time_str: str) -> float:
    """Convert ``H:MM:SS.cc`` (or ``MM:SS.cc``) to seconds."""
    parts = time_str.strip().split(":")
    if len(parts) == 3:
        h, m, s = parts
        return int(h) * 3600 + int(m) * 60 + float(s)
    elif len(parts) == 2:
        m, s = parts
        return int(m) * 60 + float(s)
    return float(parts[0])


def seconds_to_ass_time(sec: float) -> str:
    """Convert seconds to ``H:MM:SS.cc`` format.

    Negative values are clamped to zero.
    """
    if sec < 0:
        sec = 0.0
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h:d}:{m:02d}:{s:05.2f}"


# ----------------------------------------------------------------------
# Data classes
# ----------------------------------------------------------------------

@dataclass
class AssEvent:
    """A single ASS Dialogue/Comment line."""

    kind: str             # "Dialogue" or "Comment"
    layer: str            # raw layer field
    start: float          # start time in seconds
    end: float            # end time in seconds
    rest: str             # everything after the End time field
    raw_line: str = ""    # original line (for non-event lines / round-trip)

    @classmethod
    def from_line(cls, line: str) -> Optional["AssEvent"]:
        """Parse a single ASS line into an AssEvent.

        Returns None if the line is not a Dialogue/Comment event.
        """
        match = _EVENT_RE.match(line.strip())
        if not match:
            return None
        kind = match.group(1)
        layer = match.group(2)
        start = ass_time_to_seconds(match.group(3))
        end = ass_time_to_seconds(match.group(4))
        rest = match.group(5)
        return cls(
            kind=kind, layer=layer,
            start=start, end=end, rest=rest,
            raw_line=line.rstrip("\r\n"),
        )

    def to_line(self) -> str:
        """Serialise back to an ASS line."""
        return (
            f"{self.kind}: {self.layer},"
            f"{seconds_to_ass_time(self.start)},"
            f"{seconds_to_ass_time(self.end)},"
            f"{self.rest}"
        )


@dataclass
class AssScript:
    """A parsed ASS file: header lines + event lines."""

    header: List[str] = field(default_factory=list)   # everything up to & including Format: line in [Events]
    events: List[AssEvent] = field(default_factory=list)
    footer: List[str] = field(default_factory=list)    # any non-event lines after events (rare)

    @classmethod
    def from_file(cls, path: str) -> "AssScript":
        """Read and parse an ASS file."""
        with codecs.open(path, encoding="utf-8-sig") as fh:
            lines = fh.read().splitlines()

        header: List[str] = []
        events: List[AssEvent] = []
        footer: List[str] = []

        in_events = False
        events_format_seen = False
        for line in lines:
            stripped = line.strip()

            if stripped.lower() == "[events]":
                header.append(line)
                in_events = True
                continue

            if in_events and not events_format_seen:
                if stripped.lower().startswith("format:"):
                    header.append(line)
                    events_format_seen = True
                    continue
                # Lines before Format: in [Events] — treat as header
                header.append(line)
                continue

            if in_events and events_format_seen:
                ev = AssEvent.from_line(line)
                if ev is not None:
                    events.append(ev)
                else:
                    # Blank lines or unknown lines after Format:
                    if stripped:
                        footer.append(line)
                    else:
                        footer.append(line)
                continue

            # Before [Events]
            header.append(line)

        return cls(header=header, events=events, footer=footer)

    def to_text(self) -> str:
        """Serialise the script back to ASS text."""
        lines: List[str] = []
        lines.extend(self.header)
        lines.extend(ev.to_line() for ev in self.events)
        lines.extend(self.footer)
        return "\n".join(lines)

    def save_to_file(self, path: str) -> None:
        """Write the script to *path* (UTF-8 with BOM)."""
        with codecs.open(path, encoding="utf-8-sig", mode="w") as fh:
            fh.write(self.to_text())


# ----------------------------------------------------------------------
# Shift application
# ----------------------------------------------------------------------

def apply_shift_to_ass_event(
    event: AssEvent,
    shift_data: ShiftData,
    time_offset: float = 0.0,
) -> AssEvent:
    """Apply a (possibly multi-segment) shift to a single ASS event.

    Parameters:
        event: the ASS event to modify.
        shift_data: the shift segments.
        time_offset: additional offset added to start/end before looking up
            the shift (used for split-episode merging).

    Returns:
        A new AssEvent with adjusted times.  The original is not mutated.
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

    return AssEvent(
        kind=event.kind,
        layer=event.layer,
        start=new_start,
        end=new_end,
        rest=event.rest,
        raw_line="",
    )


def apply_shift_to_ass(
    input_path: str,
    shift_data: ShiftData,
    output_path: str,
    time_offset: float = 0.0,
) -> int:
    """Apply a shift to an ASS file and write the result.

    Parameters:
        input_path: path to the input .ass file.
        shift_data: the shift segments.
        output_path: path for the output .ass file.
        time_offset: additional time offset (for split-episode merging).

    Returns:
        Number of event lines shifted.
    """
    script = AssScript.from_file(input_path)
    shifted_events = [
        apply_shift_to_ass_event(ev, shift_data, time_offset)
        for ev in script.events
    ]
    script.events = shifted_events
    script.save_to_file(output_path)
    return len(shifted_events)
