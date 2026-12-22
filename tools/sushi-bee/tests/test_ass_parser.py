"""Unit tests for sushibee.utils.ass_parser."""

import codecs
import os
import pytest

from sushibee.models.config import ShiftData, ShiftSegment
from sushibee.utils.ass_parser import (
    AssEvent,
    AssScript,
    ass_time_to_seconds,
    seconds_to_ass_time,
    apply_shift_to_ass_event,
    apply_shift_to_ass,
)


# ----------------------------------------------------------------------
# Time conversion tests
# ----------------------------------------------------------------------

class TestAssTimeConversion:
    def test_parse_standard(self):
        assert ass_time_to_seconds("0:00:01.42") == pytest.approx(1.42)
        assert ass_time_to_seconds("1:02:03.45") == pytest.approx(3723.45)
        assert ass_time_to_seconds("0:18:50.98") == pytest.approx(1130.98)

    def test_parse_hours(self):
        assert ass_time_to_seconds("1:30:00.00") == pytest.approx(5400.0)

    def test_format_standard(self):
        assert seconds_to_ass_time(1.42) == "0:00:01.42"
        assert seconds_to_ass_time(1130.98) == "0:18:50.98"
        assert seconds_to_ass_time(3723.45) == "1:02:03.45"

    def test_format_zero(self):
        assert seconds_to_ass_time(0.0) == "0:00:00.00"

    def test_format_negative_clamped(self):
        assert seconds_to_ass_time(-5.0) == "0:00:00.00"

    def test_roundtrip(self):
        for t in [0.0, 1.42, 1130.98, 3723.45, 59.99, 3599.99]:
            assert ass_time_to_seconds(seconds_to_ass_time(t)) == pytest.approx(t, abs=0.005)

    def test_format_centisecond_precision(self):
        # ASS uses 2 decimal places (centiseconds)
        # Python's format uses banker's rounding (round-half-to-even)
        assert seconds_to_ass_time(1.004) == "0:00:01.00"
        assert seconds_to_ass_time(1.006) == "0:00:01.01"
        assert seconds_to_ass_time(1.016) == "0:00:01.02"


# ----------------------------------------------------------------------
# AssEvent tests
# ----------------------------------------------------------------------

class TestAssEvent:
    def test_parse_dialogue(self):
        line = "Dialogue: 0,0:00:01.42,0:00:03.36,Default,,0,0,0,,Hello World"
        ev = AssEvent.from_line(line)
        assert ev is not None
        assert ev.kind == "Dialogue"
        assert ev.layer == "0"
        assert ev.start == pytest.approx(1.42)
        assert ev.end == pytest.approx(3.36)
        assert ev.rest == "Default,,0,0,0,,Hello World"

    def test_parse_comment(self):
        line = "Comment: 0,0:00:01.42,0:00:03.36,Default,,0,0,0,,A comment"
        ev = AssEvent.from_line(line)
        assert ev is not None
        assert ev.kind == "Comment"

    def test_parse_non_event_returns_none(self):
        assert AssEvent.from_line("Format: Layer, Start, End, ...") is None
        assert AssEvent.from_line("[Events]") is None
        assert AssEvent.from_line("") is None
        assert AssEvent.from_line("Style: Default,...") is None

    def test_to_line(self):
        line = "Dialogue: 0,0:00:01.42,0:00:03.36,Default,,0,0,0,,Hello"
        ev = AssEvent.from_line(line)
        result = ev.to_line()
        # Should produce the same logical line
        assert "Dialogue: 0," in result
        assert "0:00:01.42" in result
        assert "0:00:03.36" in result
        assert "Hello" in result

    def test_negative_layer(self):
        line = "Dialogue: -1,0:00:01.42,0:00:03.36,Default,,0,0,0,,Text"
        ev = AssEvent.from_line(line)
        assert ev is not None
        assert ev.layer == "-1"


# ----------------------------------------------------------------------
# AssScript tests
# ----------------------------------------------------------------------

class TestAssScript:
    SAMPLE_ASS = """[Script Info]
Title: Test Script

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Open Sans,36,&H00FFFFFF,&H000000FF,&H00020713,&H00000000,-1,0,0,0,100,100,0,0,1,1.7,0,2,0,0,28,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:01.42,0:00:03.36,Default,,0,0,0,,First line
Dialogue: 0,0:00:03.36,0:00:05.93,Default,,0,0,0,,Second line
Comment: 0,0:00:05.93,0:00:07.00,Default,,0,0,0,,A comment
"""

    def test_from_file(self, tmp_path):
        path = tmp_path / "test.ass"
        path.write_text(self.SAMPLE_ASS, encoding="utf-8-sig")
        script = AssScript.from_file(str(path))
        assert len(script.events) == 3
        assert script.events[0].start == pytest.approx(1.42)
        assert script.events[1].start == pytest.approx(3.36)
        assert script.events[2].kind == "Comment"

    def test_roundtrip(self, tmp_path):
        path = tmp_path / "test.ass"
        path.write_text(self.SAMPLE_ASS, encoding="utf-8-sig")
        script = AssScript.from_file(str(path))

        out_path = tmp_path / "out.ass"
        script.save_to_file(str(out_path))
        # Re-read and verify events
        script2 = AssScript.from_file(str(out_path))
        assert len(script2.events) == 3
        for orig, rt in zip(script.events, script2.events):
            assert orig.start == pytest.approx(rt.start)
            assert orig.end == pytest.approx(rt.end)
            assert orig.kind == rt.kind


# ----------------------------------------------------------------------
# Shift application tests
# ----------------------------------------------------------------------

class TestApplyShiftToAssEvent:
    def test_single_segment_shift(self):
        sd = ShiftData(segments=[ShiftSegment(0, 9999, -0.5)])
        ev = AssEvent(
            kind="Dialogue", layer="0",
            start=10.0, end=15.0,
            rest="Default,,0,0,0,,Text",
        )
        shifted = apply_shift_to_ass_event(ev, sd)
        assert shifted.start == pytest.approx(9.5)
        assert shifted.end == pytest.approx(14.5)
        # Original not mutated
        assert ev.start == 10.0

    def test_multi_segment_shift(self):
        sd = ShiftData(segments=[
            ShiftSegment(0, 100, -0.176),
            ShiftSegment(105, 200, -5.098),
        ])
        # Event in first segment
        ev1 = AssEvent(kind="Dialogue", layer="0", start=50.0, end=55.0, rest=",,")
        s1 = apply_shift_to_ass_event(ev1, sd)
        assert s1.start == pytest.approx(50.0 - 0.176)
        assert s1.end == pytest.approx(55.0 - 0.176)

        # Event in second segment
        ev2 = AssEvent(kind="Dialogue", layer="0", start=150.0, end=160.0, rest=",,")
        s2 = apply_shift_to_ass_event(ev2, sd)
        assert s2.start == pytest.approx(150.0 - 5.098)
        assert s2.end == pytest.approx(160.0 - 5.098)

    def test_negative_result_clamped(self):
        sd = ShiftData(segments=[ShiftSegment(0, 9999, -10.0)])
        ev = AssEvent(kind="Dialogue", layer="0", start=5.0, end=8.0, rest=",,")
        shifted = apply_shift_to_ass_event(ev, sd)
        assert shifted.start == 0.0
        assert shifted.end == 0.0

    def test_time_offset(self):
        sd = ShiftData(segments=[ShiftSegment(0, 9999, -1.0)])
        ev = AssEvent(kind="Dialogue", layer="0", start=5.0, end=10.0, rest=",,")
        # time_offset=100 means the event is treated as starting at 105s
        shifted = apply_shift_to_ass_event(ev, sd, time_offset=100.0)
        # (5+100) + (-1) = 104, (10+100)+(-1) = 109
        assert shifted.start == pytest.approx(104.0)
        assert shifted.end == pytest.approx(109.0)

    def test_cross_segment_event(self):
        """An event that spans two segments with different shifts."""
        sd = ShiftData(segments=[
            ShiftSegment(0, 100, -0.176),
            ShiftSegment(105, 200, -5.098),
        ])
        # Start is in segment 1, end is in segment 2
        ev = AssEvent(kind="Dialogue", layer="0", start=98.0, end=110.0, rest=",,")
        shifted = apply_shift_to_ass_event(ev, sd)
        # Start uses segment 1's shift, end uses segment 2's shift
        assert shifted.start == pytest.approx(98.0 - 0.176)
        assert shifted.end == pytest.approx(110.0 - 5.098)


class TestApplyShiftToAss:
    def test_full_file_shift(self, tmp_path):
        ass_content = """[Script Info]
Title: Test

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:10.00,0:00:15.00,Default,,0,0,0,,Line 1
Dialogue: 0,0:01:30.00,0:01:35.00,Default,,0,0,0,,Line 2
"""
        in_path = tmp_path / "input.ass"
        in_path.write_text(ass_content, encoding="utf-8-sig")
        out_path = tmp_path / "output.ass"

        sd = ShiftData(segments=[ShiftSegment(0, 9999, -0.5)])
        count = apply_shift_to_ass(str(in_path), sd, str(out_path))

        assert count == 2
        assert out_path.exists()

        # Read back and verify
        script = AssScript.from_file(str(out_path))
        assert script.events[0].start == pytest.approx(9.5)
        assert script.events[0].end == pytest.approx(14.5)
        assert script.events[1].start == pytest.approx(89.5)
        assert script.events[1].end == pytest.approx(94.5)

    def test_multi_segment_file_shift(self, tmp_path):
        ass_content = """[Script Info]
Title: Test

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:50.00,0:00:55.00,Default,,0,0,0,,Early
Dialogue: 0,0:02:00.00,0:02:05.00,Default,,0,0,0,,Late
"""
        in_path = tmp_path / "input.ass"
        in_path.write_text(ass_content, encoding="utf-8-sig")
        out_path = tmp_path / "output.ass"

        sd = ShiftData(segments=[
            ShiftSegment(0, 100, -0.176),
            ShiftSegment(105, 9999, -5.098),
        ])
        count = apply_shift_to_ass(str(in_path), sd, str(out_path))

        assert count == 2
        script = AssScript.from_file(str(out_path))
        # 50s is in segment 1 → shift -0.176 (result serialized at centisecond precision)
        assert script.events[0].start == pytest.approx(50.0 - 0.176, abs=0.01)
        # 120s is in segment 2 → shift -5.098
        assert script.events[1].start == pytest.approx(120.0 - 5.098, abs=0.01)
