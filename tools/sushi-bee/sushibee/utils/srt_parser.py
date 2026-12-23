"""
SRT subtitle parser with multi-segment shift support.

Reads an SRT (SubRip) / VTT-style file, applies non-linear time-axis shifts
(different shift values for different time ranges), and writes the result.

SRT entry format::

    1
    00:14:21,960 --> 00:14:22,960
    HOW DID IT END UP LIKE THIS?

SRT time format: ``HH:MM:SS,mmm``  (milliseconds, 3 digits)

This module is self-contained.
"""

from __future__ import annotations

import codecs
import math
import os
import re
import unicodedata
from dataclasses import dataclass, field
from typing import List

from sushibee.models.config import ShiftData

# ----------------------------------------------------------------------
# Regexes
# ----------------------------------------------------------------------

#: Match a single timecode (comma or dot separator, 1-3 fractional digits).
_TIMECODE_RE = re.compile(
    r"^\s*(\d+):(\d{2}):(\d{2})[,.](\d{1,3})\s*$",
    flags=re.ASCII,
)

#: Match a timecode range line, allowing optional trailing cue settings
#: (e.g. SubRip coordinates ``X1:...`` or WebVTT alignment settings).
_TIMECODE_LINE_RE = re.compile(
    r"^\s*(?P<start>\d+:\d{2}:\d{2}[,.]\d{1,3})"
    r"\s*-->\s*"
    r"(?P<end>\d+:\d{2}:\d{2}[,.]\d{1,3})"
    r"(?:\s+.*)?$",
    flags=re.ASCII,
)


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
        elif 0xFF61 <= cp <= 0xFF9F:
            score -= 5.0
        elif unicodedata.category(ch).startswith(("C", "Cn")):
            score -= 10.0
        elif 0x3040 <= cp <= 0x30FF:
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

    if raw.startswith(codecs.BOM_UTF8):
        return raw.decode("utf-8-sig")
    if raw.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        return raw.decode("utf-32").lstrip("\ufeff")
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return raw.decode("utf-16").lstrip("\ufeff")

    try:
        return raw.decode("utf-8").lstrip("\ufeff")
    except UnicodeDecodeError:
        pass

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

    return raw.decode("cp1252", errors="replace").lstrip("\ufeff")


# ----------------------------------------------------------------------
# Time helpers
# ----------------------------------------------------------------------

def srt_time_to_seconds(time_str: str) -> float:
    """Convert ``HH:MM:SS,mmm`` (or ``HH:MM:SS.mmm``) to seconds.

    Raises:
        ValueError: if *time_str* is not a valid SRT timecode.
    """
    m = _TIMECODE_RE.match(time_str)
    if not m:
        raise ValueError(f"Invalid SRT time: {time_str!r}")
    h = int(m.group(1))
    mi = int(m.group(2))
    s = int(m.group(3))
    ms_str = m.group(4).ljust(3, "0")
    ms = int(ms_str)
    return h * 3600 + mi * 60 + s + ms / 1000.0


def seconds_to_srt_time(sec: float) -> str:
    """Convert seconds to ``HH:MM:SS,mmm`` format.

    Uses integer millisecond half-up rounding so values like ``59.9995``
    carry cleanly to ``00:01:00,000``.  Negative values are clamped to zero.

    Raises:
        ValueError: if *sec* is NaN or infinite.
    """
    if not math.isfinite(sec):
        raise ValueError(f"Invalid SRT time (non-finite): {sec!r}")
    if sec <= 0.0:
        return "00:00:00,000"

    ms_total = int(math.floor(sec * 1000.0 + 0.5 + 1e-9))
    h, rem = divmod(ms_total, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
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
    def from_text(cls, text: str) -> "SrtScript":
        """Parse SRT content from a string.

        Handles CRLF/LF/CR line endings, BOM, comma or dot millisecond
        separators, multi-line cues (including numeric-only text lines),
        empty cues, missing blank lines between cues, and missing or
        malformed cue indices.
        """
        normalized = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
        lines = normalized.split("\n")

        # Locate every timecode line first so numeric subtitle text lines
        # or empty cues can never prematurely split a cue.
        tc_matches = []
        for idx, line in enumerate(lines):
            m = _TIMECODE_LINE_RE.match(line)
            if m:
                tc_matches.append((idx, m))

        if not tc_matches:
            return cls(events=[])

        # Determine for each cue whether the line immediately preceding its
        # timecode line is a cue index (valid integer or malformed header
        # separated by a blank line) so we know the exact text bounds.
        cue_header_starts: List[int] = []
        cue_indices: List[int] = []

        for k, (tc_idx, _m) in enumerate(tc_matches):
            prev_tc_idx = tc_matches[k - 1][0] if k > 0 else -1
            prev_idx = tc_idx - 1

            if prev_idx > prev_tc_idx:
                prev_stripped = lines[prev_idx].strip()
                if prev_stripped.isascii() and prev_stripped.isdigit():
                    # Standard integer cue index (even if blank line was omitted)
                    cue_header_starts.append(prev_idx)
                    cue_indices.append(int(prev_stripped))
                    continue

                if prev_stripped:
                    # Non-digit line right before timecode: treat as malformed cue
                    # index only when separated from the previous cue by a blank
                    # line (or when it is the very first cue).
                    is_separated = (
                        prev_idx == 0
                        or (prev_idx - 1 > prev_tc_idx and not lines[prev_idx - 1].strip())
                    )
                    if is_separated:
                        cue_header_starts.append(prev_idx)
                        cue_indices.append(k + 1)
                        continue

            # No index line present (or preceded directly by previous cue's text)
            cue_header_starts.append(tc_idx)
            cue_indices.append(k + 1)

        events: List[SrtEvent] = []
        for k, (tc_idx, m) in enumerate(tc_matches):
            text_start = tc_idx + 1
            text_end = cue_header_starts[k + 1] if k + 1 < len(tc_matches) else len(lines)

            cue_lines = lines[text_start:text_end]
            # Strip trailing blank separator lines while keeping internal newlines
            while cue_lines and not cue_lines[-1].strip():
                cue_lines.pop()
            cue_text = "\n".join(cue_lines).strip()

            events.append(SrtEvent(
                index=cue_indices[k],
                start=srt_time_to_seconds(m.group("start")),
                end=srt_time_to_seconds(m.group("end")),
                text=cue_text,
            ))

        return cls(events=events)

    @classmethod
    def from_file(cls, path: str) -> "SrtScript":
        """Read and parse an SRT file with automatic encoding/BOM detection."""
        with open(path, "rb") as fh:
            raw = fh.read()
        return cls.from_text(_decode_subtitle_bytes(raw))

    def to_text(self) -> str:
        """Serialise back to SRT text."""
        return "\n\n".join(ev.to_entry() for ev in self.events)

    def save_to_file(self, path: str) -> None:
        """Write the script to *path* (UTF-8)."""
        parent = os.path.dirname(os.path.abspath(path))
        if parent:
            os.makedirs(parent, exist_ok=True)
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

    if new_start < 0.0:
        new_start = 0.0
    if new_end < 0.0:
        new_end = 0.0
    if new_end < new_start:
        new_end = new_start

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
