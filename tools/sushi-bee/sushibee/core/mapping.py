"""Mapping table loading and validation.

Format (JSON): ``{ "B集号": [A集号, ...], ... }``

Example:
    {"42": [42], "43": [43], "44": [44, 45]}

- ``"42": [42]`` → normal 1:1 mapping
- ``"44": [44, 45]`` → split-episode: A files for EP44 and EP45
  are concatenated to match B's EP44.

Direction: keys are **B (destination)** episode numbers, values are
**A (source)** episode numbers.  This matches the Conan project
``b_to_a_mapping.json`` convention.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Union


class MappingError(Exception):
    """Raised when a mapping table is invalid."""


@dataclass
class MappingTable:
    """Validated B→A mapping table.

    Attributes:
        raw: The raw JSON dict (string keys → int or [int] values).
        entries: Normalized ``{int_b: [int_a, ...]}`` dict.
        source: File path the table was loaded from (None if constructed
            programmatically).
    """

    entries: Dict[int, List[int]] = field(default_factory=dict)
    source: Optional[str] = None

    # -- Properties ---------------------------------------------------------

    @property
    def episodes(self) -> List[int]:
        """All B episode numbers, sorted."""
        return sorted(self.entries.keys())

    @property
    def split_episodes(self) -> List[int]:
        """B episodes that map to multiple A episodes (split)."""
        return sorted(
            b_ep for b_ep, a_list in self.entries.items() if len(a_list) > 1
        )

    @property
    def is_empty(self) -> bool:
        return len(self.entries) == 0

    # -- Lookup -------------------------------------------------------------

    def get_a_episodes(self, b_episode: int) -> List[int]:
        """Return A episode list for *b_episode*.

        Falls back to ``[b_episode]`` (1:1 identity) when not in table,
        matching the batch_shift.py behavior.
        """
        if b_episode in self.entries:
            return list(self.entries[b_episode])
        return [b_episode]

    def get_a_episode(self, b_episode: int) -> int:
        """Return the single A episode for *b_episode*.

        Raises :class:`MappingError` if it's a split-episode
        (multiple A episodes).
        """
        a_list = self.get_a_episodes(b_episode)
        if len(a_list) > 1:
            raise MappingError(
                f"EP{b_episode} is a split-episode mapping to "
                f"{len(a_list)} A episodes: {a_list}. "
                f"Use get_a_episodes() instead."
            )
        return a_list[0]

    def is_split(self, b_episode: int) -> bool:
        return len(self.get_a_episodes(b_episode)) > 1

    # -- Loading ------------------------------------------------------------

    @classmethod
    def from_file(cls, path: str) -> "MappingTable":
        """Load and validate a JSON mapping file."""
        if not os.path.exists(path):
            raise MappingError(f"Mapping file not found: {path}")
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        return cls.from_dict(raw, source=path)

    @classmethod
    def from_dict(
        cls,
        raw: Dict[str, Union[int, List[int]]],
        *,
        source: Optional[str] = None,
    ) -> "MappingTable":
        """Build from a raw dict with string→int|list values."""
        entries: Dict[int, List[int]] = {}
        for key, value in raw.items():
            try:
                b_ep = int(key)
            except (ValueError, TypeError):
                raise MappingError(
                    f"Invalid B episode key '{key}' (not an integer)"
                )
            if isinstance(value, (list, tuple)):
                a_list = []
                for v in value:
                    try:
                        a_list.append(int(v))
                    except (ValueError, TypeError):
                        raise MappingError(
                            f"Invalid A episode '{v}' in entry '{key}'"
                        )
            else:
                try:
                    a_list = [int(value)]
                except (ValueError, TypeError):
                    raise MappingError(
                        f"Invalid A episode '{value}' in entry '{key}'"
                    )
            if not a_list:
                raise MappingError(f"Empty A episode list for '{key}'")
            entries[b_ep] = a_list
        return cls(entries=entries, source=source)

    # -- Validation ---------------------------------------------------------

    def validate(self) -> List[str]:
        """Run consistency checks.  Returns list of warning messages.

        Raises :class:`MappingError` on hard errors (duplicate B entries,
        non-positive episode numbers).
        """
        warnings: List[str] = []

        # Check for duplicates (shouldn't happen with dict, but check A
        # episode collisions across different B episodes — this is legal
        # but unusual and worth warning about).
        a_to_b: Dict[int, List[int]] = {}
        for b_ep, a_list in self.entries.items():
            if b_ep <= 0:
                raise MappingError(
                    f"Non-positive B episode number: {b_ep}"
                )
            for a_ep in a_list:
                if a_ep <= 0:
                    raise MappingError(
                        f"Non-positive A episode number: {a_ep} (in B:{b_ep})"
                    )
                a_to_b.setdefault(a_ep, []).append(b_ep)

        for a_ep, b_list in a_to_b.items():
            if len(b_list) > 1:
                warnings.append(
                    f"A episode {a_ep} is referenced by multiple B "
                    f"episodes: {b_list}"
                )

        # Check for non-contiguous split episodes
        for b_ep in self.split_episodes:
            a_list = self.entries[b_ep]
            if a_list != sorted(a_list):
                warnings.append(
                    f"Split episode B:{b_ep} A episodes are not in order: "
                    f"{a_list}"
                )
            # Check contiguity
            for i in range(1, len(a_list)):
                if a_list[i] != a_list[i - 1] + 1:
                    warnings.append(
                        f"Split episode B:{b_ep} A episodes are not "
                        f"contiguous: {a_list}"
                    )
                    break

        return warnings

    # -- Serialization ------------------------------------------------------

    def to_dict(self) -> Dict[str, List[int]]:
        """Serialize to JSON-compatible dict."""
        return {
            str(b_ep): list(a_list)
            for b_ep, a_list in sorted(self.entries.items())
        }

    def to_json(self, path: Optional[str] = None) -> str:
        """Serialize to JSON string (and optionally write to *path*)."""
        text = json.dumps(self.to_dict(), indent=2, ensure_ascii=False)
        if path:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text + "\n")
        return text

    def reverse(self) -> "MappingTable":
        """Return a reversed A→B mapping table.

        Each A episode maps to its B episode.  For split-episodes,
        each A episode in a split maps to the same B episode.
        """
        reversed_entries: Dict[int, List[int]] = {}
        for b_ep, a_list in self.entries.items():
            for a_ep in a_list:
                reversed_entries.setdefault(a_ep, []).append(b_ep)
        return MappingTable(entries=reversed_entries)

    def __len__(self) -> int:
        return len(self.entries)

    def __contains__(self, b_episode: int) -> bool:
        return b_episode in self.entries

    def __repr__(self) -> str:
        return (
            f"MappingTable({len(self.entries)} entries, "
            f"{len(self.split_episodes)} split)"
        )
