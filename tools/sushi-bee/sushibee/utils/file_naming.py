"""
File naming rules and mapping table support for sushi-bee.

Handles:
  - Episode number extraction from filenames (regex or mapping table)
  - File pairing between source (A) and destination (B) directories
  - Split-episode mapping (one B episode → multiple A episodes)
  - Mapping table loading, validation, and reversal
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

#: Default regex patterns for episode-number extraction (tried in order).
#: The bare-number pattern only matches digit sequences that are not part
#: of a longer alphanumeric word (e.g., won't match the "3" in "here3").
DEFAULT_EPISODE_PATTERNS: List[str] = [
    r"EP?(\d+)",          # EP1, ep01, E1
    r"(\d+)-",            # 1-xxx (柯南项目格式)
    r"(\d+)\.",           # 1.xxx
    r"(?<![A-Za-z])(\d+)(?![A-Za-z])",  # bare number, not adjacent to letters
]

#: Supported audio file extensions.
AUDIO_EXTENSIONS = {".mp3", ".m4a", ".wav", ".flac", ".aac"}

#: Supported video file extensions.
VIDEO_EXTENSIONS = {".mp4", ".mkv", ".avi"}

#: Supported subtitle file extensions.
SUBTITLE_EXTENSIONS = {".ass", ".srt", ".vtt"}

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

def extract_episode_number(
    filename: str,
    patterns: Optional[List[str]] = None,
) -> Optional[int]:
    """Extract episode number from a filename.

    Tries each regex pattern in order and returns the first integer match.

    Args:
        filename: The filename (with or without path).
        patterns: List of regex patterns with a capture group for the number.
                  Defaults to :data:`DEFAULT_EPISODE_PATTERNS`.

    Returns:
        Episode number as int, or None if no match.
    """
    if patterns is None:
        patterns = DEFAULT_EPISODE_PATTERNS

    # Use just the basename for matching
    basename = os.path.basename(filename)

    for pattern in patterns:
        match = re.search(pattern, basename, re.IGNORECASE)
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
    """Scan a directory and build {episode_number: filepath} index.

    Args:
        directory: Directory to scan.
        patterns: Episode-number regex patterns.
        extensions: Set/tuple of allowed extensions (lowercase, with dot).
        recursive: Whether to recurse into subdirectories.

    Returns:
        Dict mapping episode number to first matching file path.
    """
    if extensions is None:
        extensions = MEDIA_EXTENSIONS
    extensions = set(e.lower() for e in extensions)

    result: Dict[int, str] = {}

    if not os.path.isdir(directory):
        return result

    if recursive:
        walker = Path(directory).rglob("*")
        paths = [str(p) for p in walker if p.is_file()]
    else:
        paths = [
            os.path.join(directory, f)
            for f in os.listdir(directory)
            if os.path.isfile(os.path.join(directory, f))
        ]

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
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)

    if not isinstance(raw, dict):
        raise MappingError(f"Mapping must be a JSON object, got {type(raw).__name__}")

    normalized: Dict[str, List[Union[int, str]]] = {}
    for key, value in raw.items():
        if isinstance(value, list):
            normalized[str(key)] = list(value)
        else:
            normalized[str(key)] = [value]
    return normalized


def validate_mapping(mapping: Dict) -> List[str]:
    """Validate a mapping table and return a list of warnings.

    Checks:
      - Keys are non-empty strings
      - Values are lists with at least one element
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

    Used for batch apply: matches shift files to input files by episode number.

    Args:
        input_dir: Directory containing input files.
        shift_dir: Directory containing shift files.
        mapping: Optional mapping for split-episode support.
        patterns: Episode-number regex patterns.
        input_extensions: Allowed input file extensions.
        shift_extension: Extension of shift files (default .txt).

    Returns:
        List of (input_file, shift_file) tuples.
    """
    if input_extensions is None:
        input_extensions = SUBTITLE_EXTENSIONS

    input_index = build_episode_index(input_dir, patterns, input_extensions)
    shift_index = build_episode_index(shift_dir, patterns, {shift_extension})

    pairs: List[Tuple[str, str]] = []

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
# Shift file parsing (used by batch apply)
# ---------------------------------------------------------------------------

def parse_shift_file(path: str) -> List[Tuple[float, float, float]]:
    """Parse a shift file into segments.

    Format (one segment per line, ignoring comments):
        start_sec end_sec shift_sec

    Args:
        path: Path to the shift file.

    Returns:
        List of (start, end, shift) tuples.
    """
    segments: List[Tuple[float, float, float]] = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) >= 3:
                try:
                    segments.append((float(parts[0]), float(parts[1]), float(parts[2])))
                except ValueError:
                    continue
    return segments


def format_shift_file(
    segments: List[Tuple[float, float, float]],
    episode: Union[int, str],
    src_duration: float = 0.0,
    dst_duration: float = 0.0,
    valid_count: int = 0,
    total_count: int = 0,
) -> str:
    """Format shift segments as a shift file string.

    Args:
        segments: List of (start, end, shift) tuples.
        episode: Episode identifier.
        src_duration: Source file duration in seconds.
        dst_duration: Destination file duration in seconds.
        valid_count: Number of valid probe points.
        total_count: Total probe points.

    Returns:
        Formatted shift file content string.
    """
    lines: List[str] = []
    lines.append(f"# EP{episode} shift values")
    if src_duration or dst_duration:
        lines.append(f"# src duration: {src_duration:.3f}s, dst duration: {dst_duration:.3f}s")
    if total_count > 0:
        lines.append(f"# valid: {valid_count}/{total_count} ({100*valid_count/total_count:.1f}%)")
    lines.append(f"# segments: {len(segments)}")
    lines.append("# format: start_sec end_sec shift_sec")
    for start, end, shift in segments:
        lines.append(f"{start:.3f} {end:.3f} {shift:.3f}")
    return "\n".join(lines) + "\n"
