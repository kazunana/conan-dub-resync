"""
ASS subtitle parser with multi-segment shift support.

Reads an ASS (Advanced SubStation Alpha) / SSA file, applies non-linear
time-axis shifts (different shift values for different time ranges), and
writes the result.

ASS Dialogue format::

    Dialogue: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text

ASS time format: ``H:MM:SS.cc``  (centiseconds, 2 decimal places)

This module is self-contained — it does not depend on the legacy ``subs.py``
or ``common.py`` modules from the original sushi codebase.
"""

from __future__ import annotations

import codecs
import math
import os
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

from sushibee.models.config import ShiftData

# ----------------------------------------------------------------------
# Regexes
# ----------------------------------------------------------------------

#: Match a Dialogue or Comment line (ASS ``Layer`` or SSA ``Marked=N``)
#: while preserving trailing whitespace and commas inside the Text field.
_EVENT_RE = re.compile(
    r"^\s*(Dialogue|Comment)\s*:\s*"      # kind
    r"((?:Marked=)?-?\d+)\s*,\s*"         # layer (or SSA Marked=N)
    r"([^,]+?)\s*,\s*"                    # start time
    r"([^,]+?)\s*,"                       # end time
    r"(.*)$",                             # rest (style, name, ..., text)
    flags=re.IGNORECASE,
)

#: Strict ASS timestamp matcher: optional leading sign, H:MM:SS.cc or MM:SS.cc or SS.cc
_ASS_TIME_RE = re.compile(
    r"^\s*(?P<sign>-)?"
    r"(?:(?P<h>\d+):(?P<m>\d+):(?P<s>\d+(?:[.,]\d+)?)"
    r"|(?P<m2>\d+):(?P<s2>\d+(?:[.,]\d+)?)"
    r"|(?P<s3>\d+(?:[.,]\d+)?))\s*$",
    flags=re.ASCII,
)

#: Match an INI-style section header such as ``[Events]`` or ``[Fonts]``.
_SECTION_RE = re.compile(r"^\[[^\]]+\]$")


# ----------------------------------------------------------------------
# Encoding helper (UTF-8-SIG / UTF-16 / UTF-32 / GBK / Big5 / CP932 / CP1252)
# ----------------------------------------------------------------------

def _score_cjk_candidate(enc: str, text: str) -> float:
    """Score decoded text plausibility for legacy CJK encodings."""
    score = 0.0
    sampled = 0
    for ch in text:
        cp = ord(ch)
        if cp < 0x80:
            continue
        sampled += 1
        if sampled > 8192:
            break
        if 0xE000 <= cp <= 0xF8FF or cp == 0xFFFD:
            score -= 15.0
        elif 0xFF61 <= cp <= 0xFF9F:  # half-width katakana (common Shift-JIS mojibake)
            score -= 5.0
        elif unicodedata.category(ch).startswith(("C", "Cn")):
            score -= 10.0
        elif 0x3040 <= cp <= 0x30FF:  # Hiragana / Katakana
            score += 3.5 if enc == "cp932" else 1.5
        elif 0x3000 <= cp <= 0x303F or 0xFF01 <= cp <= 0xFF5E:
            score += 2.5
        elif 0x4E00 <= cp <= 0x9FFF:
            if enc == "gb18030":
                b = ch.encode("gb18030")
                if len(b) == 2 and 0xB0 <= b[0] <= 0xD7 and 0xA1 <= b[1] <= 0xFE:
                    score += 3.0
                else:
                    score += 0.5
            elif enc == "cp950":
                b = ch.encode("cp950")
                if len(b) == 2 and 0xA4 <= b[0] <= 0xC6:
                    score += 3.0
                else:
                    score += 0.5
            elif enc == "cp932":
                b = ch.encode("cp932")
                if len(b) == 2 and 0x88 <= b[0] <= 0x98:
                    score += 2.5
                else:
                    score += 0.5
            else:
                score += 1.0
        else:
            score -= 2.0
    return score


def _decode_subtitle_bytes(raw: bytes) -> str:
    """Decode raw subtitle bytes handling BOMs and CJK/Western fallbacks."""
    if not raw:
        return ""

    # 1. Explicit BOM checks (UTF-32 must be checked before UTF-16-LE!)
    if raw.startswith(codecs.BOM_UTF8):
        return raw.decode("utf-8-sig")
    if raw.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        return raw.decode("utf-32").lstrip("\ufeff")
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return raw.decode("utf-16").lstrip("\ufeff")

    # 2. Strict UTF-8 (covers ASCII and UTF-8 without BOM)
    try:
        return raw.decode("utf-8").lstrip("\ufeff")
    except UnicodeDecodeError:
        pass

    # 3. BOM-less UTF-16 heuristic (frequent null bytes on even/odd positions)
    if len(raw) >= 4 and len(raw) % 2 == 0:
        half = len(raw) // 2
        even_nulls = raw[0::2].count(0)
        odd_nulls = raw[1::2].count(0)
        if odd_nulls > half * 0.3 and even_nulls < half * 0.05:
            try:
                return raw.decode("utf-16-le").lstrip("\ufeff")
            except UnicodeDecodeError:
                pass
        if even_nulls > half * 0.3 and odd_nulls < half * 0.05:
            try:
                return raw.decode("utf-16-be").lstrip("\ufeff")
            except UnicodeDecodeError:
                pass

    # 4. CJK multi-byte fallback: distinguish GB18030/GBK, Big5/CP950, CP932
    candidates = []
    for enc in ("gb18030", "cp950", "cp932"):
        try:
            decoded = raw.decode(enc)
            candidates.append((_score_cjk_candidate(enc, decoded), enc, decoded))
        except UnicodeDecodeError:
            continue
    if candidates:
        candidates.sort(key=lambda item: item[0], reverse=True)
        if candidates[0][0] > 0:
            return candidates[0][2].lstrip("\ufeff")

    # 5. Western 8-bit fallback
    return raw.decode("cp1252", errors="replace").lstrip("\ufeff")


# ----------------------------------------------------------------------
# Time helpers
# ----------------------------------------------------------------------

def ass_time_to_seconds(time_str: str) -> float:
    """Convert ``H:MM:SS.cc`` (or ``MM:SS.cc`` / ``SS.cc``) to seconds.

    Raises:
        ValueError: if *time_str* is not a valid ASS timestamp.
    """
    m = _ASS_TIME_RE.match(time_str)
    if not m:
        raise ValueError(f"Invalid ASS time: {time_str!r}")

    sign = -1.0 if m.group("sign") else 1.0
    if m.group("h") is not None:
        total = (
            int(m.group("h")) * 3600
            + int(m.group("m")) * 60
            + float(m.group("s").replace(",", "."))
        )
    elif m.group("m2") is not None:
        total = (
            int(m.group("m2")) * 60
            + float(m.group("s2").replace(",", "."))
        )
    else:
        total = float(m.group("s3").replace(",", "."))

    return sign * total


def seconds_to_ass_time(sec: float) -> str:
    """Convert seconds to ``H:MM:SS.cc`` format.

    Uses integer centisecond half-up rounding so values like ``59.995``
    carry cleanly to ``0:01:00.00`` instead of producing ``0:00:60.00``.
    Negative values are clamped to zero.

    Raises:
        ValueError: if *sec* is NaN or infinite.
    """
    if not math.isfinite(sec):
        raise ValueError(f"Invalid ASS time (non-finite): {sec!r}")
    if sec <= 0.0:
        return "0:00:00.00"

    cs_total = int(math.floor(sec * 100.0 + 0.5 + 1e-9))
    h, rem = divmod(cs_total, 360_000)
    m, rem = divmod(rem, 6_000)
    s, cs = divmod(rem, 100)
    return f"{h:d}:{m:02d}:{s:02d}.{cs:02d}"


# ----------------------------------------------------------------------
# Data classes
# ----------------------------------------------------------------------

@dataclass
class AssEvent:
    """A single ASS Dialogue/Comment line."""

    kind: str             # "Dialogue" or "Comment"
    layer: str            # raw layer field (e.g. "0", "-1", or "Marked=0")
    start: float          # start time in seconds
    end: float            # end time in seconds
    rest: str             # everything after the End time field
    raw_line: str = ""    # original line (for non-event lines / round-trip)

    @classmethod
    def from_line(cls, line: str) -> Optional["AssEvent"]:
        """Parse a single ASS line into an AssEvent.

        Returns None if the line is not a valid Dialogue/Comment event.
        """
        raw = line.rstrip("\r\n")
        match = _EVENT_RE.match(raw)
        if not match:
            return None
        kind = match.group(1).capitalize()
        layer = match.group(2)
        try:
            start = ass_time_to_seconds(match.group(3))
            end = ass_time_to_seconds(match.group(4))
        except ValueError:
            return None
        rest = match.group(5)
        return cls(
            kind=kind,
            layer=layer,
            start=start,
            end=end,
            rest=rest,
            raw_line=raw,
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
    """A parsed ASS file: header lines + event lines + footer lines."""

    header: List[str] = field(default_factory=list)   # everything up to & including Format: line in [Events]
    events: List[AssEvent] = field(default_factory=list)
    footer: List[str] = field(default_factory=list)    # trailing lines / sections after [Events]
    # Non-event lines (e.g. `;` comments or blank lines) interleaved inside [Events],
    # keyed by the index of the event they precede.
    _event_extras: Dict[int, List[str]] = field(
        default_factory=dict, repr=False, compare=False
    )

    @classmethod
    def from_text(cls, text: str) -> "AssScript":
        """Parse ASS content from a string."""
        lines = text.lstrip("\ufeff").splitlines()

        header: List[str] = []
        events: List[AssEvent] = []
        footer: List[str] = []
        event_extras: Dict[int, List[str]] = {}
        pending_extras: List[str] = []

        # State machine: "header" -> "events_head" -> "events" -> "footer"
        state = "header"

        for line in lines:
            stripped = line.strip()

            if state == "header":
                header.append(line)
                if stripped.lower() == "[events]":
                    state = "events_head"
                continue

            if state == "events_head":
                if stripped.lower().startswith("format:"):
                    header.append(line)
                    state = "events"
                    continue
                if _SECTION_RE.match(stripped) and stripped.lower() != "[events]":
                    footer.append(line)
                    state = "footer"
                    continue
                ev = AssEvent.from_line(line)
                if ev is not None:
                    # [Events] had no Format: line; start collecting events directly
                    events.append(ev)
                    state = "events"
                else:
                    header.append(line)
                continue

            if state == "events":
                if _SECTION_RE.match(stripped) and stripped.lower() != "[events]":
                    # Flush trailing non-event lines from [Events] into footer
                    if pending_extras:
                        footer.extend(pending_extras)
                        pending_extras = []
                    footer.append(line)
                    state = "footer"
                    continue

                ev = AssEvent.from_line(line)
                if ev is not None:
                    if pending_extras:
                        event_extras[len(events)] = pending_extras
                        pending_extras = []
                    events.append(ev)
                else:
                    pending_extras.append(line)
                continue

            # state == "footer"
            footer.append(line)

        if pending_extras:
            footer.extend(pending_extras)

        return cls(
            header=header,
            events=events,
            footer=footer,
            _event_extras=event_extras,
        )

    @classmethod
    def from_file(cls, path: str) -> "AssScript":
        """Read and parse an ASS file with automatic encoding/BOM detection."""
        with open(path, "rb") as fh:
            raw = fh.read()
        return cls.from_text(_decode_subtitle_bytes(raw))

    def to_text(self) -> str:
        """Serialise the script back to ASS text."""
        lines: List[str] = []
        lines.extend(self.header)
        for idx, ev in enumerate(self.events):
            if idx in self._event_extras:
                lines.extend(self._event_extras[idx])
            lines.append(ev.to_line())
        # Preserve any extras whose index exceeds a shortened events list
        for idx in sorted(k for k in self._event_extras if k >= len(self.events)):
            lines.extend(self._event_extras[idx])
        lines.extend(self.footer)
        return "\n".join(lines)

    def save_to_file(self, path: str) -> None:
        """Write the script to *path* (UTF-8 with BOM)."""
        parent = os.path.dirname(os.path.abspath(path))
        if parent:
            os.makedirs(parent, exist_ok=True)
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

    if new_start < 0.0:
        new_start = 0.0
    if new_end < 0.0:
        new_end = 0.0
    if new_end < new_start:
        new_end = new_start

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


def merge_and_shift_ass(
    input_paths: Sequence[str],
    part_durations: Sequence[float],
    shift_data: ShiftData,
    output_path: str,
) -> int:
    """Merge multi-part split-episode ASS files with cumulative offsets and shift.

    Part 0 uses ``time_offset = 0.0``; each subsequent part ``i > 0`` adds
    ``part_durations[i - 1]`` (the preceding part's duration) to ``time_offset``.

    Parameters:
        input_paths: ordered list of ASS files belonging to the split episode.
        part_durations: durations (seconds) of at least the first ``len(input_paths) - 1`` parts.
        shift_data: multi-segment shift data on the concatenated A timeline.
        output_path: path for the merged, shifted .ass output file.

    Returns:
        Total number of event lines written.
    """
    if not input_paths:
        raise ValueError("input_paths must not be empty")
    if len(input_paths) > 1 and len(part_durations) < len(input_paths) - 1:
        raise ValueError(
            f"part_durations requires at least {len(input_paths) - 1} entries "
            f"for {len(input_paths)} parts, got {len(part_durations)}"
        )

    merged_header: Optional[List[str]] = None
    merged_events: List[AssEvent] = []
    merged_footer: List[str] = []
    time_offset = 0.0

    for i, path in enumerate(input_paths):
        if i > 0:
            prev_dur = float(part_durations[i - 1])
            if not math.isfinite(prev_dur) or prev_dur < 0.0:
                raise ValueError(f"Invalid part duration at index {i - 1}: {prev_dur!r}")
            time_offset += prev_dur

        script = AssScript.from_file(path)
        if merged_header is None:
            merged_header = list(script.header)
        for ev in script.events:
            merged_events.append(apply_shift_to_ass_event(ev, shift_data, time_offset))
        if i == len(input_paths) - 1:
            merged_footer = list(script.footer)

    out_script = AssScript(
        header=merged_header or [],
        events=merged_events,
        footer=merged_footer,
    )
    out_script.save_to_file(output_path)
    return len(merged_events)
