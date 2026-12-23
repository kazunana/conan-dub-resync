"""Unit tests for sushibee.models.config (shift file parsing)."""

import os
import tempfile
import pytest

from sushibee.models.config import ShiftSegment, ShiftData, parse_shift_file


# ----------------------------------------------------------------------
# ShiftSegment tests
# ----------------------------------------------------------------------

class TestShiftSegment:
    def test_basic_creation(self):
        seg = ShiftSegment(0.0, 100.0, -0.5)
        assert seg.start == 0.0
        assert seg.end == 100.0
        assert seg.shift == -0.5

    def test_contains(self):
        seg = ShiftSegment(10.0, 100.0, -1.0)
        assert seg.contains(10.0)    # inclusive start
        assert seg.contains(100.0)   # inclusive end
        assert seg.contains(55.0)
        assert not seg.contains(9.9)
        assert not seg.contains(100.1)

    def test_start_equals_end(self):
        seg = ShiftSegment(50.0, 50.0, 0.0)
        assert seg.contains(50.0)

    def test_invalid_start_gt_end(self):
        with pytest.raises(ValueError):
            ShiftSegment(100.0, 50.0, 0.0)

    def test_frozen(self):
        seg = ShiftSegment(0.0, 100.0, -0.5)
        with pytest.raises(AttributeError):
            seg.shift = 1.0  # frozen dataclass

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
    def test_non_finite_values_rejected(self, bad):
        with pytest.raises(ValueError):
            ShiftSegment(bad, 10.0, 0.0)
        with pytest.raises(ValueError):
            ShiftSegment(0.0, bad, 0.0)
        with pytest.raises(ValueError):
            ShiftSegment(0.0, 10.0, bad)


# ----------------------------------------------------------------------
# ShiftData tests
# ----------------------------------------------------------------------

class TestShiftData:
    def test_empty(self):
        sd = ShiftData()
        assert sd.is_empty
        assert sd.get_shift(0.0) == 0.0

    def test_single_segment(self):
        sd = ShiftData(segments=[ShiftSegment(0, 100, -0.5)])
        assert sd.is_single_segment
        assert sd.get_shift(50.0) == -0.5

    def test_multi_segment_lookup(self):
        sd = ShiftData(segments=[
            ShiftSegment(0, 104.5, -0.176),
            ShiftSegment(105, 1445.5, -5.098),
            ShiftSegment(1446, 1492.5, -4.889),
        ])
        # Within segments
        assert sd.get_shift(50.0) == -0.176
        assert sd.get_shift(200.0) == -5.098
        assert sd.get_shift(1450.0) == -4.889

    def test_before_first_segment(self):
        sd = ShiftData(segments=[ShiftSegment(100, 200, -1.0)])
        # Before the first segment → use first segment's shift
        assert sd.get_shift(50.0) == -1.0

    def test_after_last_segment(self):
        sd = ShiftData(segments=[ShiftSegment(100, 200, -1.0)])
        # After the last segment → use last segment's shift
        assert sd.get_shift(300.0) == -1.0

    def test_gap_between_segments(self):
        sd = ShiftData(segments=[
            ShiftSegment(0, 100, -0.5),
            ShiftSegment(105, 200, -5.0),
        ])
        # In the gap (100 < t < 105) → use preceding segment's shift
        assert sd.get_shift(102.0) == -0.5

    def test_segment_boundary(self):
        sd = ShiftData(segments=[
            ShiftSegment(0, 100, -0.5),
            ShiftSegment(105, 200, -5.0),
        ])
        # Exact boundary
        assert sd.get_shift(100.0) == -0.5
        assert sd.get_shift(105.0) == -5.0

    def test_unsorted_segments_sorted_automatically(self):
        sd = ShiftData(segments=[
            ShiftSegment(105, 200, -5.0),
            ShiftSegment(0, 100, -0.5),
        ])
        assert sd.segments[0].start == 0
        assert sd.get_shift(50.0) == -0.5
        assert sd.get_shift(150.0) == -5.0
        # Also safe if mutated out of order after construction
        sd.segments.reverse()
        assert sd.get_shift(50.0) == -0.5
        assert sd.get_shift(150.0) == -5.0


# ----------------------------------------------------------------------
# parse_shift_file tests
# ----------------------------------------------------------------------

class TestParseShiftFile:
    @pytest.fixture
    def shift_file(self, tmp_path):
        content = """# EP1 A日→B日 偏移值
# A日时长: 1493.077s, B日时长: 1496.571s
# 有效率: 2965/2986 (99.3%)
# 分段数: 3
# 格式: 起始秒 结束秒 偏移秒
0.000 104.500 -0.176
105.000 1445.500 -5.098
1446.000 1492.500 -4.889
"""
        path = tmp_path / "shift.txt"
        path.write_text(content, encoding="utf-8")
        return str(path)

    def test_parse_segments(self, shift_file):
        sd = parse_shift_file(shift_file)
        assert len(sd.segments) == 3
        assert sd.segments[0] == ShiftSegment(0.0, 104.5, -0.176)
        assert sd.segments[1] == ShiftSegment(105.0, 1445.5, -5.098)
        assert sd.segments[2] == ShiftSegment(1446.0, 1492.5, -4.889)

    def test_parse_metadata(self, shift_file):
        sd = parse_shift_file(shift_file)
        assert sd.title is not None
        assert "EP1" in sd.title
        assert sd.src_duration == 1493.077
        assert sd.dst_duration == 1496.571
        assert "2965/2986" in sd.valid_ratio
        assert "99.3%" in sd.valid_ratio
        assert sd.num_segments == 3

    def test_parse_minimal_file(self, tmp_path):
        path = tmp_path / "minimal.txt"
        path.write_text("0.0 100.0 -0.5\n", encoding="utf-8")
        sd = parse_shift_file(str(path))
        assert len(sd.segments) == 1
        assert sd.segments[0].shift == -0.5

    def test_file_not_found(self):
        with pytest.raises(FileNotFoundError):
            parse_shift_file("/nonexistent/path/shift.txt")

    def test_empty_file_raises(self, tmp_path):
        path = tmp_path / "empty.txt"
        path.write_text("# only comments\n", encoding="utf-8")
        with pytest.raises(ValueError):
            parse_shift_file(str(path))

    def test_single_line(self, tmp_path):
        path = tmp_path / "single.txt"
        path.write_text("10.0 200.0 1.5\n", encoding="utf-8")
        sd = parse_shift_file(str(path))
        assert len(sd) == 1
        assert sd.is_single_segment
        assert sd.get_shift(100.0) == 1.5

    def test_parse_bom_inline_comments_speed_ratio_and_unsorted(self, tmp_path):
        content = (
            "\ufeff# EP10 shift values\n"
            "# speed_ratio: 0.999000999\n"
            "100.0 200.0 -5.0 # part B\n"
            "0.0 99.5 -0.25 # part A\n"
        )
        path = tmp_path / "bom_shift.txt"
        path.write_text(content, encoding="utf-8")
        sd = parse_shift_file(str(path))
        assert sd.title == "EP10 shift values"
        assert sd.speed_ratio == pytest.approx(0.999000999)
        assert [s.start for s in sd.segments] == [0.0, 100.0]
        assert sd.get_shift(50.0) == -0.25
        assert sd.get_shift(150.0) == -5.0

    def test_parse_nan_segment_raises(self, tmp_path):
        path = tmp_path / "nan.txt"
        path.write_text("0.0 100.0 nan\n", encoding="utf-8")
        with pytest.raises(ValueError):
            parse_shift_file(str(path))
