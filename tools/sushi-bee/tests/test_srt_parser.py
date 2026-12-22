"""Unit tests for sushibee.utils.srt_parser."""

import codecs
import pytest

from sushibee.models.config import ShiftData, ShiftSegment
from sushibee.utils.srt_parser import (
    SrtEvent,
    SrtScript,
    srt_time_to_seconds,
    seconds_to_srt_time,
    apply_shift_to_srt_event,
    apply_shift_to_srt,
)


# ----------------------------------------------------------------------
# Time conversion tests
# ----------------------------------------------------------------------

class TestSrtTimeConversion:
    def test_parse_standard(self):
        assert srt_time_to_seconds("00:00:01,500") == pytest.approx(1.5)
        assert srt_time_to_seconds("00:14:21,960") == pytest.approx(861.96)
        assert srt_time_to_seconds("01:02:03,456") == pytest.approx(3723.456)

    def test_format_standard(self):
        assert seconds_to_srt_time(1.5) == "00:00:01,500"
        assert seconds_to_srt_time(861.96) == "00:14:21,960"
        assert seconds_to_srt_time(3723.456) == "01:02:03,456"

    def test_format_zero(self):
        assert seconds_to_srt_time(0.0) == "00:00:00,000"

    def test_format_negative_clamped(self):
        assert seconds_to_srt_time(-5.0) == "00:00:00,000"

    def test_roundtrip(self):
        for t in [0.0, 1.5, 861.96, 3723.456, 59.999, 3599.999]:
            assert srt_time_to_seconds(seconds_to_srt_time(t)) == pytest.approx(t, abs=0.001)

    def test_format_millisecond_precision(self):
        # SRT uses 3-digit millisecond precision
        assert seconds_to_srt_time(1.0004) == "00:00:01,000"
        assert seconds_to_srt_time(1.0006) == "00:00:01,001"
        assert seconds_to_srt_time(1.005) == "00:00:01,005"


# ----------------------------------------------------------------------
# SrtEvent tests
# ----------------------------------------------------------------------

class TestSrtEvent:
    def test_to_entry(self):
        ev = SrtEvent(index=1, start=1.5, end=3.0, text="Hello World")
        entry = ev.to_entry()
        assert "1\n" in entry
        assert "00:00:01,500" in entry
        assert "00:00:03,000" in entry
        assert "Hello World" in entry

    def test_to_entry_multiline_text(self):
        ev = SrtEvent(index=2, start=10.0, end=15.0, text="Line 1\nLine 2")
        entry = ev.to_entry()
        assert "Line 1\nLine 2" in entry


# ----------------------------------------------------------------------
# SrtScript tests
# ----------------------------------------------------------------------

class TestSrtScript:
    SAMPLE_SRT = """1
00:00:01,500 --> 00:00:03,000
First subtitle

2
00:00:10,000 --> 00:00:15,500
Second subtitle
with two lines

3
00:01:30,000 --> 00:01:35,250
Third subtitle
"""

    def test_from_file(self, tmp_path):
        path = tmp_path / "test.srt"
        path.write_text(self.SAMPLE_SRT, encoding="utf-8-sig")
        script = SrtScript.from_file(str(path))
        assert len(script.events) == 3
        assert script.events[0].index == 1
        assert script.events[0].start == pytest.approx(1.5)
        assert script.events[0].end == pytest.approx(3.0)
        assert script.events[0].text == "First subtitle"
        assert script.events[1].text == "Second subtitle\nwith two lines"
        assert script.events[2].start == pytest.approx(90.0)

    def test_roundtrip(self, tmp_path):
        path = tmp_path / "test.srt"
        path.write_text(self.SAMPLE_SRT, encoding="utf-8-sig")
        script = SrtScript.from_file(str(path))

        out_path = tmp_path / "out.srt"
        script.save_to_file(str(out_path))
        script2 = SrtScript.from_file(str(out_path))
        assert len(script2.events) == len(script.events)
        for orig, rt in zip(script.events, script2.events):
            assert orig.index == rt.index
            assert orig.start == pytest.approx(rt.start)
            assert orig.end == pytest.approx(rt.end)
            assert orig.text == rt.text


# ----------------------------------------------------------------------
# Shift application tests
# ----------------------------------------------------------------------

class TestApplyShiftToSrtEvent:
    def test_single_segment_shift(self):
        sd = ShiftData(segments=[ShiftSegment(0, 9999, -0.5)])
        ev = SrtEvent(index=1, start=10.0, end=15.0, text="Hello")
        shifted = apply_shift_to_srt_event(ev, sd)
        assert shifted.start == pytest.approx(9.5)
        assert shifted.end == pytest.approx(14.5)
        # Original not mutated
        assert ev.start == 10.0

    def test_multi_segment_shift(self):
        sd = ShiftData(segments=[
            ShiftSegment(0, 100, -0.176),
            ShiftSegment(105, 200, -5.098),
        ])
        ev1 = SrtEvent(index=1, start=50.0, end=55.0, text="Early")
        s1 = apply_shift_to_srt_event(ev1, sd)
        assert s1.start == pytest.approx(50.0 - 0.176)
        assert s1.end == pytest.approx(55.0 - 0.176)

        ev2 = SrtEvent(index=2, start=150.0, end=160.0, text="Late")
        s2 = apply_shift_to_srt_event(ev2, sd)
        assert s2.start == pytest.approx(150.0 - 5.098)
        assert s2.end == pytest.approx(160.0 - 5.098)

    def test_negative_result_clamped(self):
        sd = ShiftData(segments=[ShiftSegment(0, 9999, -10.0)])
        ev = SrtEvent(index=1, start=5.0, end=8.0, text="Clipped")
        shifted = apply_shift_to_srt_event(ev, sd)
        assert shifted.start == 0.0
        assert shifted.end == 0.0

    def test_time_offset(self):
        sd = ShiftData(segments=[ShiftSegment(0, 9999, -1.0)])
        ev = SrtEvent(index=1, start=5.0, end=10.0, text="Offset")
        shifted = apply_shift_to_srt_event(ev, sd, time_offset=100.0)
        assert shifted.start == pytest.approx(104.0)
        assert shifted.end == pytest.approx(109.0)

    def test_cross_segment_event(self):
        """An event that spans two segments with different shifts."""
        sd = ShiftData(segments=[
            ShiftSegment(0, 100, -0.176),
            ShiftSegment(105, 200, -5.098),
        ])
        ev = SrtEvent(index=1, start=98.0, end=110.0, text="Cross")
        shifted = apply_shift_to_srt_event(ev, sd)
        assert shifted.start == pytest.approx(98.0 - 0.176)
        assert shifted.end == pytest.approx(110.0 - 5.098)


class TestApplyShiftToSrt:
    def test_full_file_shift(self, tmp_path):
        srt_content = """1
00:00:10,000 --> 00:00:15,000
First line

2
00:01:30,000 --> 00:01:35,000
Second line
"""
        in_path = tmp_path / "input.srt"
        in_path.write_text(srt_content, encoding="utf-8-sig")
        out_path = tmp_path / "output.srt"

        sd = ShiftData(segments=[ShiftSegment(0, 9999, -0.5)])
        count = apply_shift_to_srt(str(in_path), sd, str(out_path))

        assert count == 2
        assert out_path.exists()

        script = SrtScript.from_file(str(out_path))
        assert script.events[0].start == pytest.approx(9.5)
        assert script.events[0].end == pytest.approx(14.5)
        assert script.events[1].start == pytest.approx(89.5)
        assert script.events[1].end == pytest.approx(94.5)

    def test_multi_segment_file_shift(self, tmp_path):
        srt_content = """1
00:00:50,000 --> 00:00:55,000
Early

2
00:02:00,000 --> 00:02:05,000
Late
"""
        in_path = tmp_path / "input.srt"
        in_path.write_text(srt_content, encoding="utf-8-sig")
        out_path = tmp_path / "output.srt"

        sd = ShiftData(segments=[
            ShiftSegment(0, 100, -0.176),
            ShiftSegment(105, 9999, -5.098),
        ])
        count = apply_shift_to_srt(str(in_path), sd, str(out_path))

        assert count == 2
        script = SrtScript.from_file(str(out_path))
        assert script.events[0].start == pytest.approx(50.0 - 0.176)
        assert script.events[1].start == pytest.approx(120.0 - 5.098)
