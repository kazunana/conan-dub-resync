"""File pairing model for batch processing.

Represents a single A→B pairing that will be processed together.

- **Simple pair**: one source (A) file → one destination (B) file.
- **Split-episode pair**: multiple A files (concatenated) → one B file.
  The ``a_paths`` list will have >1 entry; the caller is responsible for
  concatenating them before running sushi.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class FilePair:
    """A source→destination file pairing.

    Attributes:
        a_paths: One or more source (A) file paths.  When length > 1,
            the files must be concatenated (split-episode).
        b_path: Destination (B) file path (always single).
        episode: Episode number or label (e.g. ``"EP42"``).
        a_episode_nums: Original episode numbers for A files
            (used by mapping table).  May differ from episode when
            split-episode mapping is in effect.
        b_episode_num: Episode number for B file.
    """

    a_paths: List[str] = field(default_factory=list)
    b_path: str = ""
    episode: Optional[str] = None
    a_episode_nums: List[int] = field(default_factory=list)
    b_episode_num: Optional[int] = None

    # -- Properties ----------------------------------------------------------

    @property
    def is_split(self) -> bool:
        """True when multiple A files need concatenation."""
        return len(self.a_paths) > 1

    @property
    def a_path(self) -> str:
        """Primary A path (first file).  Use ``a_paths`` for all."""
        return self.a_paths[0] if self.a_paths else ""

    @property
    def is_valid(self) -> bool:
        """Both A and B paths must be non-empty."""
        return bool(self.a_paths and all(self.a_paths) and self.b_path)

    # -- Convenience --------------------------------------------------------

    def __repr__(self) -> str:
        a_desc = (
            f"[{len(self.a_paths)} files]"
            if self.is_split
            else self.a_path
        )
        ep = f" EP{self.b_episode_num}" if self.b_episode_num is not None else ""
        return f"FilePair({a_desc} → {self.b_path}{ep})"
