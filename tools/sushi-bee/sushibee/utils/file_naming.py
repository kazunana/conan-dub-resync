"""
File naming rules and mapping table support for sushi-bee.

Handles:
  - Episode number extraction from filenames (regex or mapping table)
  - File pairing between source (A) and destination (B) directories
  - Split-episode mapping (one B episode → multiple A episodes)
  - Mapping table loading, validation, and reversal
  - Shift file parsing, metadata extraction, and formatting
"""

from __future__ import annotations

import json
import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple, Union

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

#: Technical / metadata noise patterns stripped before default episode matching
#: so tokens like ``1080p``, ``x264``, ``H.265``, ``[0EBA6C01]``, ``2024-01-01``,
#: or ``AAC2.0`` are never mistaken for episode numbers.
_NOISE_PATTERNS: Tuple[re.Pattern[str], ...] = (
    # 8-hex-digit CRC32 checksums inside ASCII or CJK brackets, e.g. [0EBA6C01]
    re.compile(r"[\[\(【（「『]\s*[0-9A-Fa-f]{8}\s*[\]\)】）」』]"),
    # ISO / delimited dates: 2024-01-01, 2024.01.01, 2024_01_01
    re.compile(
        r"(?<![A-Za-z0-9])(?:19|20)\d{2}[-_./](?:0?[1-9]|1[0-2])[-_./](?:0?[1-9]|[12]\d|3[01])(?![A-Za-z0-9])"
    ),
    # Compact 8-digit dates: 20240101
    re.compile(
        r"(?<![A-Za-z0-9])(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])(?![A-Za-z0-9])"
    ),
    # Bracketed release years: (1996), [2024], 【2023】
    re.compile(r"[\[\(【（「『]\s*(?:19[5-9]\d|20\d{2})\s*[\]\)】）」』]"),
    # Frame dimensions: 1920x1080, 1280x720
    re.compile(r"(?<![A-Za-z0-9])\d{3,4}x\d{3,4}(?![A-Za-z0-9])", re.IGNORECASE),
    # Resolutions: 2160p, 1080p, 1080P, 720p, 480P, 1080i
    re.compile(
        r"(?<![A-Za-z0-9])(?:2160|1440|1080|720|576|480|360)[pi](?![A-Za-z0-9])",
        re.IGNORECASE,
    ),
    # Bit depth: 10bit, 10-bit, 8bit
    re.compile(r"(?<![A-Za-z0-9])(?:8|10|12)-?bit(?![A-Za-z0-9])", re.IGNORECASE),
    # Frame rate: 23.976fps, 24fps, 60fps
    re.compile(r"(?<![A-Za-z0-9])\d+(?:\.\d+)?fps(?![A-Za-z0-9])", re.IGNORECASE),
    # Video codecs with numeric identifiers: x264, x265, h264, h265, H.264, H.265, HEVC265
    re.compile(
        r"(?<![A-Za-z0-9])(?:[xh]\.?|hevc\.?)26[45](?![A-Za-z0-9])",
        re.IGNORECASE,
    ),
    # Audio codecs with channel layout: AAC2.0, DDP5.1, AC3 2.0, FLAC 2.0
    re.compile(
        r"(?<![A-Za-z0-9])(?:AAC|AC-?3|E-?AC-?3|DDP?|FLAC|OPUS|DTS(?:-?HD)?)\s*\d\.\d(?![A-Za-z0-9])",
        re.IGNORECASE,
    ),
    # Standalone channel layouts: 2.0, 5.1, 7.1
    re.compile(r"(?<![A-Za-z0-9.])[257]\.[01](?:\s*ch)?(?![A-Za-z0-9.])", re.IGNORECASE),
    # Other codec tokens containing digits: AC3, EAC3, AV1, VP9, MP3, MP4, MPEG2, MPEG4
    re.compile(
        r"(?<![A-Za-z0-9])(?:E-?AC-?3|AC-?3|AV1|VP9|MP[34]|MPEG[24]?)(?![A-Za-z0-9])",
        re.IGNORECASE,
    ),
)

#: Default regex patterns for episode-number extraction (tried in order on the
#: noise-sanitized filename stem).
DEFAULT_EPISODE_PATTERNS: List[str] = [
    # 1. Explicit Season+Episode (e.g. S01E05 -> 5)
    r"(?<![A-Za-z0-9])S\d+E(\d+)(?=(?:v\d+)?(?![A-Za-z0-9]))",
    # 2. Explicit EP / Episode prefix (e.g. EP1, ep01, EP0034_shift, Episode 42)
    r"(?<![A-Za-z0-9])(?:EP|Episode)[._\-\s]?(\d+)(?=(?:v\d+)?(?![A-Za-z0-9]))",
    # 3. Leading episode number with separator (Bilibili / Conan format: 1-xxx, 200.title)
    r"^(\d+)(?:v\d+)?\s*[-–—._]",
    # 4. Entire stem is just a number (e.g. 1.m4a, 123.mp3)
    r"^(\d+)$",
    # 5. Explicit CJK episode marker (e.g. 第34话, 第034集, 第11話)
    r"第\s*(\d+)\s*[话話集回幕期]",
    # 6. Fansub dash-delimited episode number (e.g. Detective Conan - 0034 [1080p])
    r"(?:\s|^)[-–—]\s*(\d+)(?:v\d+)?(?=\s|$|[\[\(【（「『._\-])",
    # 7. Bracketed 1-4 digit episode number (ASCII & CJK brackets: [034], 【34】, 「34」)
    r"[\[\(【（「『]\s*(\d{1,4})(?:v\d+)?\s*[\]\)】）」』]",
    # 8. Bare number not adjacent to ASCII letters/digits/decimals (e.g. Remastered 123, Conan_E265_01)
    r"(?<![A-Za-z0-9.])(\d+)(?=(?:v\d+)?(?![A-Za-z0-9.]))",
    # 9. Standalone E-prefix fallback (e.g. E01.mp3, Conan_E05.mkv) only when no other number matched
    r"(?<![A-Za-z0-9])E(\d+)(?=(?:v\d+)?(?![A-Za-z0-9]))",
]

#: Supported audio file extensions (aligned with sushibee.utils.ffmpeg & shift_applier).
AUDIO_EXTENSIONS = {".mp3", ".m4a", ".wav", ".flac", ".aac", ".ogg", ".wma"}

#: Supported video file extensions (aligned with sushibee.utils.ffmpeg & shift_applier).
VIDEO_EXTENSIONS = {".mp4", ".mkv", ".avi", ".mov", ".flv", ".webm", ".ts", ".m2ts"}

#: Supported subtitle file extensions (aligned with shift_applier).
SUBTITLE_EXTENSIONS = {".ass", ".ssa", ".srt", ".vtt"}

#: All supported media extensions (audio + video).
MEDIA_EXTENSIONS = AUDIO_EXTENSIONS | VIDEO_EXTENSIONS


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------

@dataclass
class FilePair:
    """A paired source (A) and destination (B) file for shift calculation.

    For split episodes, ``src_files`` may contain multiple entries that
    should be concatenated before processing.
    """

    episode: Union[int, str]
    dst_file: str
    src_files: List[str] = field(default_factory=list)
    is_split: bool = False

    @property
    def src_file(self) -> str:
        """Return the single source file, or raise if split."""
        if len(self.src_files) != 1:
            raise ValueError(
                f"Episode {self.episode} has {len(self.src_files)} source files; "
                f"use src_files list instead of src_file."
            )
        return self.src_files[0]


@dataclass
class BatchConfig:
    """Configuration for batch processing file pairing."""

    src_dir: str = ""
    dst_dir: str = ""
    mapping: Optional[Dict[str, List[Union[int, str]]]] = None
    pattern: Optional[str] = None
    extensions: Union[Tuple[str, ...], set] = field(default_factory=lambda: AUDIO_EXTENSIONS)
    recursive: bool = False


# ---------------------------------------------------------------------------
# Episode number extraction
# ---------------------------------------------------------------------------

def _sanitize_stem_for_episode(stem: str) -> str:
    """Remove non-episode technical/date/CRC tokens from a filename stem."""
    cleaned = stem
    for pat in _NOISE_PATTERNS:
        cleaned = pat.sub(" ", cleaned)
    return cleaned.strip()


def extract_episode_number(
    filename: str,
    patterns: Optional[List[str]] = None,
) -> Optional[int]:
    """Extract episode number from a filename.

    Tries each regex pattern in order and returns the first integer match.
    When *patterns* is omitted, uses :data:`DEFAULT_EPISODE_PATTERNS` on the
    extension-stripped, noise-sanitized filename stem so tags such as
    ``1080p``, ``x264``, ``H.265``, ``[0EBA6C01]``, or dates ``2024-01-01``
    do not produce false positives.

    Args:
        filename: The filename (with or without path).
        patterns: Optional list of custom regex patterns with a capture group
                  for the number (matched verbatim against the basename).

    Returns:
        Episode number as int, or None if no match.
    """
    basename = os.path.basename(filename)

    if patterns is not None:
        for pattern in patterns:
            match = re.search(pattern, basename, re.IGNORECASE)
            if match:
                try:
                    return int(match.group(1))
                except (ValueError, IndexError):
                    continue
        return None

    stem, _ = os.path.splitext(basename)
    cleaned = _sanitize_stem_for_episode(stem)

    for pattern in DEFAULT_EPISODE_PATTERNS:
        match = re.search(pattern, cleaned, re.IGNORECASE)
        if match:
            try:
                return int(match.group(1))
            except (ValueError, IndexError):
                continue
    return None


def build_episode_index(
    directory: str,
    patterns: Optional[List[str]] = None,
    extensions: Optional[Union[Tuple[str, ...], set]] = None,
    recursive: bool = False,
) -> Dict[int, str]:
    """Scan a directory and build a deterministic ``{episode_number: filepath}`` index.

    Args:
        directory: Directory to scan.
        patterns: Episode-number regex patterns.
        extensions: Set/tuple of allowed extensions (lowercase, with dot).
        recursive: Whether to recurse into subdirectories.

    Returns:
        Dict mapping episode number to first matching file path (sorted order).
    """
    if extensions is None:
        extensions = MEDIA_EXTENSIONS
    extensions = {e.lower() for e in extensions}

    result: Dict[int, str] = {}

    if not os.path.isdir(directory):
        return result

    if recursive:
        walker = Path(directory).rglob("*")
        paths = sorted(str(p) for p in walker if p.is_file())
    else:
        paths = sorted(
            os.path.join(directory, f)
            for f in os.listdir(directory)
            if os.path.isfile(os.path.join(directory, f))
        )

    for filepath in paths:
        ext = os.path.splitext(filepath)[1].lower()
        if ext not in extensions:
            continue
        ep = extract_episode_number(filepath, patterns)
        if ep is not None and ep not in result:
            result[ep] = filepath

    return result


# ---------------------------------------------------------------------------
# Mapping table
# ---------------------------------------------------------------------------

class MappingError(Exception):
    """Raised when a mapping table is invalid."""


def load_mapping(path: str) -> Dict[str, List[Union[int, str]]]:
    """Load a mapping table from JSON.

    Expected format: ``{"B_episode": ["A_ep1", "A_ep2", ...], ...}``

    Keys are strings (JSON keys must be strings). Values can be a single
    value or a list; both are normalised to a list.

    Args:
        path: Path to the JSON file.

    Returns:
        Dict mapping B episode (str key) to list of A episodes.
    """
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            raw = json.load(f)
    except json.JSONDecodeError as exc:
        raise MappingError(f"Invalid JSON in mapping file {path}: {exc}") from exc

    if not isinstance(raw, dict):
        raise MappingError(f"Mapping must be a JSON object, got {type(raw).__name__}")

    normalized: Dict[str, List[Union[int, str]]] = {}
    for key, value in raw.items():
        if isinstance(value, list):
            normalized[str(key)] = list(value)
        elif value is None:
            normalized[str(key)] = []
        else:
            normalized[str(key)] = [value]
    return normalized


def validate_mapping(mapping: Dict) -> List[str]:
    """Validate a mapping table and return a list of warnings.

    Checks:
      - Keys are non-empty strings
      - Values are lists with at least one valid element
      - No empty or null A episode entries
      - No duplicate A episodes across different B episodes
        (would mean an A file is used for two different B episodes)

    Returns:
        List of warning messages (empty if valid).
    """
    warnings: List[str] = []

    if not isinstance(mapping, dict):
        return ["Mapping must be a dict"]

    seen_a_eps: Dict[str, str] = {}  # a_ep → b_ep that uses it

    for b_ep, a_eps in mapping.items():
        if not isinstance(b_ep, str) or not b_ep.strip():
            warnings.append(f"Empty or non-string B episode key: {b_ep!r}")

        if not isinstance(a_eps, list):
            warnings.append(f"B episode {b_ep}: value should be a list, got {type(a_eps).__name__}")
            continue

        if len(a_eps) == 0:
            warnings.append(f"B episode {b_ep}: empty A episode list")

        for a_ep in a_eps:
            if a_ep is None or (isinstance(a_ep, str) and not a_ep.strip()):
                warnings.append(f"B episode {b_ep}: invalid/empty A episode entry {a_ep!r}")
                continue
            a_key = str(a_ep)
            if a_key in seen_a_eps:
                warnings.append(
                    f"A episode {a_key} is mapped to both B{seen_a_eps[a_key]} and B{b_ep}"
                )
            else:
                seen_a_eps[a_key] = str(b_ep)

    return warnings


def reverse_mapping(mapping: Dict) -> Dict[str, List[str]]:
    """Reverse a mapping table (A→B becomes B→A).

    Input format:  ``{B_ep: [A_ep1, A_ep2, ...]}``
    Output format: ``{A_ep: [B_ep]}`` (one-to-many → many-to-one)

    Note: If an A episode maps to multiple B episodes (which is unusual),
    all B episodes will be listed.

    Args:
        mapping: The mapping dict (B → list of A).

    Returns:
        Reversed mapping dict (A → list of B).
    """
    reversed_map: Dict[str, List[str]] = {}

    for b_ep, a_eps in mapping.items():
        if not isinstance(a_eps, list):
            a_eps = [a_eps]
        for a_ep in a_eps:
            a_key = str(a_ep)
            if a_key not in reversed_map:
                reversed_map[a_key] = []
            reversed_map[a_key].append(str(b_ep))

    return reversed_map


# ---------------------------------------------------------------------------
# File pairing
# ---------------------------------------------------------------------------

def pair_files(
    src_dir: str,
    dst_dir: str,
    mapping: Optional[Dict] = None,
    patterns: Optional[List[str]] = None,
    extensions: Optional[Union[Tuple[str, ...], set]] = None,
) -> List[FilePair]:
    """Pair source (A) files with destination (B) files.

    If a mapping table is provided, it is used to determine which A
    episodes correspond to each B episode. Otherwise, episode numbers
    are extracted from filenames and matched directly.

    Args:
        src_dir: Source (A) directory.
        dst_dir: Destination (B) directory.
        mapping: Optional mapping dict ``{B_ep: [A_ep, ...]}``.
        patterns: Episode-number regex patterns for fallback matching.
        extensions: Allowed file extensions.

    Returns:
        List of :class:`FilePair` objects, one per B episode.
    """
    if extensions is None:
        extensions = MEDIA_EXTENSIONS

    src_index = build_episode_index(src_dir, patterns, extensions)
    dst_index = build_episode_index(dst_dir, patterns, extensions)

    pairs: List[FilePair] = []

    if mapping:
        # Use mapping: iterate over B episodes in mapping
        for b_ep_key, a_eps in mapping.items():
            if not isinstance(a_eps, list):
                a_eps = [a_eps]

            # Find B file by episode number
            b_ep_int = _to_int(b_ep_key)
            dst_file = dst_index.get(b_ep_int) if b_ep_int is not None else None

            # Also try string-based lookup
            if dst_file is None:
                dst_file = _find_by_key(dst_index, b_ep_key)

            if dst_file is None:
                continue

            # Find A files
            src_files: List[str] = []
            for a_ep in a_eps:
                a_int = _to_int(a_ep)
                src_file = src_index.get(a_int) if a_int is not None else None
                if src_file is None:
                    src_file = _find_by_key(src_index, a_ep)
                if src_file:
                    src_files.append(src_file)

            if not src_files:
                continue

            pairs.append(FilePair(
                episode=b_ep_int if b_ep_int is not None else b_ep_key,
                dst_file=dst_file,
                src_files=src_files,
                is_split=len(src_files) > 1,
            ))
    else:
        # Direct matching by episode number
        for ep_num, dst_file in sorted(dst_index.items()):
            src_file = src_index.get(ep_num)
            if src_file:
                pairs.append(FilePair(
                    episode=ep_num,
                    dst_file=dst_file,
                    src_files=[src_file],
                    is_split=False,
                ))

    return pairs


def pair_shift_files(
    input_dir: str,
    shift_dir: str,
    mapping: Optional[Dict] = None,
    patterns: Optional[List[str]] = None,
    input_extensions: Optional[Union[Tuple[str, ...], set]] = None,
    shift_extension: str = ".txt",
) -> List[Tuple[str, str]]:
    """Pair input files (subtitles/audio) with shift files.

    Used for batch apply:
      - When *mapping* (``{B_ep: [A_ep, ...]}``) is provided, matches each B
        shift file in *shift_dir* to its mapped A input file(s) in *input_dir*.
      - Otherwise matches shift files to input files directly by episode number.

    Args:
        input_dir: Directory containing input files.
        shift_dir: Directory containing shift files.
        mapping: Optional B→A mapping for remapped/split-episode support.
        patterns: Episode-number regex patterns.
        input_extensions: Allowed input file extensions.
        shift_extension: Extension of shift files (default .txt).

    Returns:
        List of ``(input_file, shift_file)`` tuples.
    """
    if input_extensions is None:
        input_extensions = SUBTITLE_EXTENSIONS

    input_index = build_episode_index(input_dir, patterns, input_extensions)
    shift_index = build_episode_index(shift_dir, patterns, {shift_extension})

    pairs: List[Tuple[str, str]] = []

    if mapping:
        for b_ep_key, a_eps in mapping.items():
            if not isinstance(a_eps, list):
                a_eps = [a_eps]

            shift_file = _find_by_key(shift_index, b_ep_key)
            if shift_file is None:
                continue

            for a_ep in a_eps:
                input_file = _find_by_key(input_index, a_ep)
                if input_file is not None:
                    pairs.append((input_file, shift_file))
    else:
        for ep_num, input_file in sorted(input_index.items()):
            shift_file = shift_index.get(ep_num)
            if shift_file:
                pairs.append((input_file, shift_file))

    return pairs


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _to_int(value) -> Optional[int]:
    """Try to convert a value to int."""
    try:
        return int(value)
    except (ValueError, TypeError):
        return None


def _find_by_key(index: Dict[int, str], key) -> Optional[str]:
    """Find a file in an episode index by string or int key."""
    int_key = _to_int(key)
    if int_key is not None and int_key in index:
        return index[int_key]
    return None


# ---------------------------------------------------------------------------
# Shift file parsing & formatting (used by batch apply and pipeline)
# ---------------------------------------------------------------------------

def parse_shift_file(path: str) -> List[Tuple[float, float, float]]:
    """Parse a shift file into segments.

    Format (one segment per line, ignoring ``#`` comments and blank lines)::

        start_sec end_sec shift_sec

    Skips malformed lines, non-finite values (NaN/Inf), and inverted segments
    (``start > end``).

    Args:
        path: Path to the shift file.

    Returns:
        List of ``(start, end, shift)`` tuples.
    """
    segments: List[Tuple[float, float, float]] = []
    with open(path, "r", encoding="utf-8-sig") as f:
        for raw_line in f:
            line = raw_line.split("#", 1)[0].strip()
            if not line:
                continue
            parts = line.split()
            if len(parts) < 3:
                continue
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
    return segments


def parse_shift_metadata(path: str) -> Dict[str, Union[str, int, float]]:
    """Extract metadata headers (e.g. ``# speed_ratio:``, durations) from a shift file.

    Recognizes comment headers emitted by :func:`format_shift_file` and
    ``conan_pipeline.refiners`` (such as ``# speed_ratio: 0.999001000`` and
    ``# refined_method: alg2_dsp_dp``).
    """
    meta: Dict[str, Union[str, int, float]] = {}
    with open(path, "r", encoding="utf-8-sig") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line.startswith("#"):
                continue
            body = line.lstrip("#").strip()
            low = body.lower()

            if low.startswith("speed_ratio:"):
                val_str = body.split(":", 1)[1].strip()
                try:
                    val = float(val_str)
                    if math.isfinite(val) and val > 0.0:
                        meta["speed_ratio"] = val
                except ValueError:
                    pass
            elif low.startswith("refined_method:"):
                method = body.split(":", 1)[1].strip()
                if method:
                    meta["refined_method"] = method
            elif "src duration:" in low or "dst duration:" in low or "时长" in body:
                src_m = re.search(r"(?:src\s*duration|A日时长|源时长)\s*[:：]\s*(\d+(?:\.\d+)?)", body, re.IGNORECASE)
                dst_m = re.search(r"(?:dst\s*duration|B日时长|目标时长)\s*[:：]\s*(\d+(?:\.\d+)?)", body, re.IGNORECASE)
                if src_m:
                    meta["src_duration"] = float(src_m.group(1))
                if dst_m:
                    meta["dst_duration"] = float(dst_m.group(1))
            elif low.startswith("valid:") or "有效率" in body:
                vm = re.search(r"(\d+)\s*/\s*(\d+)", body)
                if vm:
                    meta["valid_count"] = int(vm.group(1))
                    meta["total_count"] = int(vm.group(2))
            elif low.startswith("segments:") or "分段数" in body:
                sm = re.search(r"(\d+)", body)
                if sm:
                    meta["segments"] = int(sm.group(1))
    return meta


def _clean_zero(val: float) -> float:
    """Avoid formatting ``-0.0`` as ``'-0.000'``."""
    return 0.0 if abs(val) < 1e-12 else val


def format_shift_file(
    segments: Sequence[Tuple[float, float, float]],
    episode: Union[int, str],
    src_duration: float = 0.0,
    dst_duration: float = 0.0,
    valid_count: int = 0,
    total_count: int = 0,
    *,
    speed_ratio: Optional[float] = None,
    refined_method: Optional[str] = None,
) -> str:
    """Format shift segments as a shift file string.

    Args:
        segments: Sequence of ``(start, end, shift)`` tuples.
        episode: Episode identifier (int or string; existing ``EP`` prefix is not doubled).
        src_duration: Source file duration in seconds.
        dst_duration: Destination file duration in seconds.
        valid_count: Number of valid probe points.
        total_count: Total probe points.
        speed_ratio: Optional atempo speed ratio header (``# speed_ratio: ...``).
        refined_method: Optional refinement method header (``# refined_method: ...``).

    Returns:
        Formatted shift file content string.
    """
    lines: List[str] = []
    if refined_method:
        lines.append(f"# refined_method: {refined_method}")
    if speed_ratio is not None and math.isfinite(speed_ratio) and speed_ratio > 0.0:
        lines.append(f"# speed_ratio: {speed_ratio:.9f}")

    ep_label = (
        episode
        if isinstance(episode, str) and episode.upper().startswith("EP")
        else f"EP{episode}"
    )
    lines.append(f"# {ep_label} shift values")
    if src_duration or dst_duration:
        lines.append(f"# src duration: {src_duration:.3f}s, dst duration: {dst_duration:.3f}s")
    if total_count > 0:
        lines.append(f"# valid: {valid_count}/{total_count} ({100*valid_count/total_count:.1f}%)")
    lines.append(f"# segments: {len(segments)}")
    lines.append("# format: start_sec end_sec shift_sec")
    for start, end, shift in segments:
        lines.append(
            f"{_clean_zero(start):.3f} {_clean_zero(end):.3f} {_clean_zero(shift):.3f}"
        )
    return "\n".join(lines) + "\n"
