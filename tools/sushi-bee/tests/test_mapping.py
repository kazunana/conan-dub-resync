"""Tests for sushibee.core.mapping (MappingTable)."""
from __future__ import annotations

import json
import os

import pytest

from sushibee.core.mapping import MappingError, MappingTable


# ---------------------------------------------------------------------------
# from_dict / from_file
# ---------------------------------------------------------------------------


class TestLoading:
    def test_simple_mapping(self):
        raw = {"1": [1], "2": [2], "3": [3]}
        table = MappingTable.from_dict(raw)
        assert len(table) == 3
        assert table.get_a_episodes(1) == [1]
        assert table.get_a_episodes(2) == [2]

    def test_split_mapping(self):
        raw = {"44": [44, 45]}
        table = MappingTable.from_dict(raw)
        assert table.is_split(44)
        assert table.get_a_episodes(44) == [44, 45]
        assert 44 in table.split_episodes

    def test_scalar_values(self):
        """Values can be plain ints, not just lists."""
        raw = {"1": 1, "2": 2}
        table = MappingTable.from_dict(raw)
        assert table.get_a_episodes(1) == [1]

    def test_mixed_types(self):
        raw = {"1": 1, "2": [2], "3": [3, 4]}
        table = MappingTable.from_dict(raw)
        assert table.get_a_episodes(1) == [1]
        assert table.get_a_episodes(2) == [2]
        assert table.get_a_episodes(3) == [3, 4]

    def test_from_file(self, tmp_path):
        raw = {"1": [1], "2": [2]}
        path = str(tmp_path / "mapping.json")
        with open(path, "w") as fh:
            json.dump(raw, fh)
        table = MappingTable.from_file(path)
        assert len(table) == 2
        assert table.source == path

    def test_from_file_not_found(self):
        with pytest.raises(MappingError):
            MappingTable.from_file("/nonexistent/mapping.json")

    def test_invalid_key(self):
        with pytest.raises(MappingError):
            MappingTable.from_dict({"abc": [1]})

    def test_invalid_value(self):
        with pytest.raises(MappingError):
            MappingTable.from_dict({"1": "xyz"})

    def test_empty_a_list(self):
        with pytest.raises(MappingError):
            MappingTable.from_dict({"1": []})

    def test_rejects_non_dict_and_invalid_json_file(self, tmp_path):
        with pytest.raises(MappingError):
            MappingTable.from_dict([1, 2])  # type: ignore[arg-type]

        bad_json = tmp_path / "bad.json"
        bad_json.write_text("{not valid json", encoding="utf-8")
        with pytest.raises(MappingError):
            MappingTable.from_file(str(bad_json))

        list_json = tmp_path / "list.json"
        list_json.write_text("[1, 2, 3]", encoding="utf-8")
        with pytest.raises(MappingError):
            MappingTable.from_file(str(list_json))

    def test_from_file_with_utf8_bom(self, tmp_path):
        path = tmp_path / "bom.json"
        path.write_text('\ufeff{"1": [1, 2]}', encoding="utf-8")
        table = MappingTable.from_file(str(path))
        assert table.get_a_episodes(1) == [1, 2]

    def test_rejects_bool_float_and_duplicate_keys(self):
        with pytest.raises(MappingError):
            MappingTable.from_dict({"1": [True]})  # type: ignore[list-item]
        with pytest.raises(MappingError):
            MappingTable.from_dict({True: [1]})  # type: ignore[dict-item]
        with pytest.raises(MappingError):
            MappingTable.from_dict({"1": [1.5]})  # type: ignore[list-item]
        with pytest.raises(MappingError):
            MappingTable.from_dict({"1": [1], "01": [2]})


# ---------------------------------------------------------------------------
# Lookup
# ---------------------------------------------------------------------------


class TestLookup:
    def test_identity_fallback(self):
        """B episode not in table → returns [b_episode]."""
        table = MappingTable()
        assert table.get_a_episodes(99) == [99]

    def test_get_a_episode_single(self):
        table = MappingTable.from_dict({"1": [1]})
        assert table.get_a_episode(1) == 1

    def test_get_a_episode_split_raises(self):
        table = MappingTable.from_dict({"44": [44, 45]})
        with pytest.raises(MappingError):
            table.get_a_episode(44)

    def test_contains(self):
        table = MappingTable.from_dict({"1": [1]})
        assert 1 in table
        assert 2 not in table

    def test_get_a_episode_empty_entry_raises(self):
        table = MappingTable(entries={1: []})
        with pytest.raises(MappingError):
            table.get_a_episode(1)


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


class TestValidation:
    def test_valid_table(self):
        table = MappingTable.from_dict({"1": [1], "2": [2], "3": [3]})
        warnings = table.validate()
        assert warnings == []

    def test_non_positive_episode(self):
        table = MappingTable.from_dict({"0": [1]})
        with pytest.raises(MappingError):
            table.validate()

    def test_non_positive_a_episode(self):
        table = MappingTable.from_dict({"1": [0]})
        with pytest.raises(MappingError):
            table.validate()

    def test_non_contiguous_split_warning(self):
        table = MappingTable.from_dict({"10": [10, 20]})
        warnings = table.validate()
        assert len(warnings) > 0
        assert any("contiguous" in w for w in warnings)

    def test_shared_a_episode_warning(self):
        """A episode referenced by multiple B episodes → warning."""
        table = MappingTable.from_dict({"1": [5], "2": [5]})
        warnings = table.validate()
        assert len(warnings) > 0
        assert any("multiple B" in w for w in warnings)

    def test_duplicate_a_within_single_split_entry(self):
        table = MappingTable.from_dict({"44": [44, 44]})
        warnings = table.validate()
        assert any("duplicate A" in w for w in warnings)
        assert not any("multiple B" in w for w in warnings)

    def test_validate_empty_entry_raises(self):
        table = MappingTable(entries={1: []})
        with pytest.raises(MappingError):
            table.validate()


# ---------------------------------------------------------------------------
# Serialization
# ---------------------------------------------------------------------------


class TestSerialization:
    def test_to_dict(self):
        table = MappingTable.from_dict({"1": [1], "2": [2, 3]})
        d = table.to_dict()
        assert d == {"1": [1], "2": [2, 3]}

    def test_to_json_roundtrip(self, tmp_path):
        table = MappingTable.from_dict({"1": [1], "44": [44, 45]})
        path = str(tmp_path / "roundtrip.json")
        table.to_json(path)
        loaded = MappingTable.from_file(path)
        assert loaded.entries == table.entries

    def test_to_json_string(self):
        table = MappingTable.from_dict({"1": [1]})
        text = table.to_json()
        assert '"1"' in text

    def test_to_json_creates_parent_dir(self, tmp_path):
        table = MappingTable.from_dict({"1": [1]})
        path = str(tmp_path / "nested" / "dir" / "map.json")
        table.to_json(path)
        assert os.path.exists(path)


# ---------------------------------------------------------------------------
# Reverse
# ---------------------------------------------------------------------------


class TestReverse:
    def test_simple_reverse(self):
        table = MappingTable.from_dict({"1": [1], "2": [2]})
        rev = table.reverse()
        assert rev.get_a_episodes(1) == [1]  # A→B reversed
        assert rev.get_a_episodes(2) == [2]

    def test_split_reverse(self):
        """Split-episode: B:44→A:[44,45] becomes A:44→B:[44], A:45→B:[44]."""
        table = MappingTable.from_dict({"44": [44, 45]})
        rev = table.reverse()
        assert rev.get_a_episodes(44) == [44]
        assert rev.get_a_episodes(45) == [44]

    def test_reverse_deduplicates_and_sorts(self):
        table = MappingTable.from_dict({"10": [5, 5], "2": [5]})
        rev = table.reverse()
        assert rev.get_a_episodes(5) == [2, 10]


# ---------------------------------------------------------------------------
# Properties
# ---------------------------------------------------------------------------


class TestProperties:
    def test_episodes_sorted(self):
        table = MappingTable.from_dict({"3": [3], "1": [1], "2": [2]})
        assert table.episodes == [1, 2, 3]

    def test_split_episodes(self):
        table = MappingTable.from_dict(
            {"1": [1], "2": [2], "44": [44, 45]}
        )
        assert table.split_episodes == [44]

    def test_is_empty(self):
        assert MappingTable().is_empty
        assert not MappingTable.from_dict({"1": [1]}).is_empty

    def test_repr(self):
        table = MappingTable.from_dict({"1": [1], "44": [44, 45]})
        r = repr(table)
        assert "2 entries" in r
        assert "1 split" in r
