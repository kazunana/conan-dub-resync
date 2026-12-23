"""Tests for sushibee.models.file_pair (FilePair)."""
from __future__ import annotations

from sushibee.models.file_pair import FilePair


class TestFilePair:
    def test_simple_pair(self):
        pair = FilePair(
            a_paths=["/path/to/A.mp3"],
            b_path="/path/to/B.m4a",
            episode="EP1",
            b_episode_num=1,
        )
        assert pair.is_split is False
        assert pair.is_valid
        assert pair.a_path == "/path/to/A.mp3"
        assert pair.b_path == "/path/to/B.m4a"
        assert pair.episode == "EP1"

    def test_split_pair(self):
        pair = FilePair(
            a_paths=["/path/to/A1.mp3", "/path/to/A2.mp3"],
            b_path="/path/to/B.m4a",
            episode="EP44",
            a_episode_nums=[44, 45],
            b_episode_num=44,
        )
        assert pair.is_split is True
        assert pair.is_valid
        assert pair.a_path == "/path/to/A1.mp3"
        assert pair.a_episode_nums == [44, 45]

    def test_invalid_pair_no_a(self):
        pair = FilePair(a_paths=[], b_path="/path/to/B.m4a")
        assert pair.is_valid is False

    def test_invalid_pair_no_b(self):
        pair = FilePair(a_paths=["/path/to/A.mp3"], b_path="")
        assert pair.is_valid is False

    def test_repr(self):
        pair = FilePair(
            a_paths=["/path/to/A.mp3"],
            b_path="/path/to/B.m4a",
            b_episode_num=1,
        )
        r = repr(pair)
        assert "/path/to/A.mp3" in r
        assert "/path/to/B.m4a" in r

    def test_split_repr(self):
        pair = FilePair(
            a_paths=["/path/to/A1.mp3", "/path/to/A2.mp3"],
            b_path="/path/to/B.m4a",
            b_episode_num=44,
        )
        r = repr(pair)
        assert "2 files" in r

    def test_default_episode_nums(self):
        pair = FilePair(a_paths=["/A.mp3"], b_path="/B.m4a")
        assert pair.a_episode_nums == []
        assert pair.b_episode_num is None
        assert pair.episode is None

    def test_invalid_pair_blank_a_element(self):
        pair = FilePair(a_paths=[""], b_path="/path/to/B.m4a")
        assert pair.is_valid is False

    def test_repr_zero_episode_num(self):
        pair = FilePair(a_paths=["/A.mp3"], b_path="/B.m4a", b_episode_num=0)
        assert "EP0" in repr(pair)
