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
    merge_and_shift_ass,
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
        assert seconds_to_ass_time(1.004) == "0:00:01.00"
        assert seconds_to_ass_time(1.006) == "0:00:01.01"
        assert seconds_to_ass_time(1.016) == "0:00:01.02"

    def test_format_rounding_carry_boundaries(self):
        # .995 / .996 must carry cleanly into next second/minute/hour (never :60.00!)
        assert seconds_to_ass_time(0.995) == "0:00:01.00"
        assert seconds_to_ass_time(8.995) == "0:00:09.00"
        assert seconds_to_ass_time(59.995) == "0:01:00.00"
        assert seconds_to_ass_time(59.996) == "0:01:00.00"
        assert seconds_to_ass_time(119.995) == "0:02:00.00"
        assert seconds_to_ass_time(3599.995) == "1:00:00.00"
        assert seconds_to_ass_time(3599.996) == "1:00:00.00"
        assert seconds_to_ass_time(-0.0) == "0:00:00.00"

    def test_format_non_finite_raises(self):
        with pytest.raises(ValueError):
            seconds_to_ass_time(float("nan"))
        with pytest.raises(ValueError):
            seconds_to_ass_time(float("inf"))

    def test_parse_edge_cases(self):
        assert ass_time_to_seconds("01:02.50") == pytest.approx(62.50)
        assert ass_time_to_seconds("-0:00:01.42") == pytest.approx(-1.42)
        for bad in ("", "1:02:03:04", "0:-1:00.00", "not-a-time"):
            with pytest.raises(ValueError):
                ass_time_to_seconds(bad)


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

    def test_commas_override_tags_and_trailing_spaces_preserved(self):
        line = r"Dialogue: 0,0:00:01.42,0:00:03.36,Default,Conan,0,0,0,,{\pos(100,200)}Hello, world, it's me!  "
        ev = AssEvent.from_line(line)
        assert ev is not None
        assert ev.rest == r"Default,Conan,0,0,0,,{\pos(100,200)}Hello, world, it's me!  "
        assert ev.to_line() == line

    def test_case_insensitive_ssa_marked_and_malformed_timestamps(self):
        ev_lower = AssEvent.from_line("dialogue: 0, 0:00:01.00, 0:00:02.00,Default,,0,0,0,,hi")
        assert ev_lower is not None
        assert ev_lower.kind == "Dialogue"

        ev_ssa = AssEvent.from_line("Dialogue: Marked=0,0:00:01.00,0:00:02.00,Default,,0,0,0,,ssa line")
        assert ev_ssa is not None
        assert ev_ssa.layer == "Marked=0"
        assert ev_ssa.to_line().startswith("Dialogue: Marked=0,")

        assert AssEvent.from_line("Dialogue: 0,bad,0:00:02.00,Default,,0,0,0,,bad") is None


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

    @pytest.mark.parametrize(
        "encoding,sample_text",
        [
            ("utf-8-sig", "真相永远只有一个！"),
            ("utf-8", "真相永远只有一个！"),
            ("utf-16", "真相永遠只有一個！"),
            ("utf-16-le", "真相永遠只有一個！"),
            ("utf-16-be", "真相永遠只有一個！"),
            ("gbk", "名侦探柯南 云霄飞车杀人事件 拜托啊，目暮警官！"),
            ("big5", "名偵探柯南 雲霄飛車殺人事件 拜託啊，目暮警官！"),
            ("cp932", "真実はいつもひとつ！名探偵コナン"),
        ],
    )
    def test_encoding_and_bom_fallbacks(self, tmp_path, encoding, sample_text):
        ass_text = (
            "[Script Info]\nTitle: Encoding Test\n\n"
            "[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            f"Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,{sample_text}\n"
        )
        path = tmp_path / f"sub_{encoding}.ass"
        raw = ass_text.encode(encoding)
        # Ensure even-length GBK/Big5 payloads never fall into BOM-less UTF-16 trap
        if encoding in ("gbk", "big5") and len(raw) % 2 != 0:
            raw += b" "
        path.write_bytes(raw)

        script = AssScript.from_file(str(path))
        assert len(script.events) == 1
        assert sample_text in script.events[0].rest

    def test_preserves_interleaved_comments_and_post_events_sections(self, tmp_path):
        ass_text = (
            "[Script Info]\nTitle: Sections\n\n"
            "[V4+ Styles]\n"
            "Format: Name, Fontname\n"
            "Style: Default,Noto Sans\n\n"
            "[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            "; Opening\n"
            "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Line 1\n"
            "; Part A\n"
            "Comment: 0,0:00:02.50,0:00:03.50,Default,,0,0,0,,Timing note\n"
            "Dialogue: 0,0:00:05.00,0:00:06.00,Default,,0,0,0,,Line 2\n"
            "\n"
            "[Aegisub Extradata]\n"
            "Data: 1,a,b\n"
        )
        path = tmp_path / "sections.ass"
        path.write_text(ass_text, encoding="utf-8")

        script = AssScript.from_file(str(path))
        assert len(script.events) == 3
        assert script.events[1].kind == "Comment"
        assert "[Aegisub Extradata]" in script.footer
        assert "Data: 1,a,b" in script.footer

        rendered_lines = script.to_text().splitlines()
        idx_opening = rendered_lines.index("; Opening")
        idx_line1 = next(i for i, l in enumerate(rendered_lines) if "Line 1" in l)
        idx_part_a = rendered_lines.index("; Part A")
        idx_note = next(i for i, l in enumerate(rendered_lines) if "Timing note" in l)
        idx_extra = rendered_lines.index("[Aegisub Extradata]")
        assert idx_opening < idx_line1 < idx_part_a < idx_note < idx_extra

    def test_events_without_format_line(self, tmp_path):
        ass_text = (
            "[Script Info]\nTitle: No Format\n\n"
            "[Events]\n"
            "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Direct event\n"
        )
        path = tmp_path / "no_format.ass"
        path.write_text(ass_text, encoding="utf-8")
        script = AssScript.from_file(str(path))
        assert len(script.events) == 1
        assert script.events[0].rest.endswith("Direct event")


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

    def test_inverted_cross_segment_event_clamped(self):
        """A steep negative jump must never invert end < start."""
        sd = ShiftData(segments=[
            ShiftSegment(0, 100, -0.1),
            ShiftSegment(101, 200, -10.0),
        ])
        ev = AssEvent(kind="Dialogue", layer="0", start=99.0, end=105.0, rest=",,")
        shifted = apply_shift_to_ass_event(ev, sd)
        assert shifted.start == pytest.approx(98.9)
        assert shifted.end == pytest.approx(98.9)
        assert shifted.end >= shifted.start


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

    def test_merge_and_shift_ass_split_episode(self, tmp_path):
        part1 = tmp_path / "part1.ass"
        part2 = tmp_path / "part2.ass"
        part3 = tmp_path / "part3.ass"

        header = (
            "[Script Info]\nTitle: Split EP\n\n"
            "[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        )
        part1.write_text(
            header + "Dialogue: 0,0:00:10.00,0:00:12.00,Default,,0,0,0,,Part 1\n",
            encoding="utf-8-sig",
        )
        part2.write_text(
            header + "Dialogue: 0,0:00:05.00,0:00:07.00,Default,,0,0,0,,Part 2\n",
            encoding="utf-8-sig",
        )
        part3.write_text(
            header + "Dialogue: 0,0:00:02.00,0:00:04.00,Default,,0,0,0,,Part 3\n",
            encoding="utf-8-sig",
        )

        # Unequal durations to prove cumulative offset sums part[i-1], not part[i]!
        part_durations = [100.0, 250.0, 999.0]
        sd = ShiftData(segments=[
            ShiftSegment(0.0, 100.0, +1.0),
            ShiftSegment(100.0, 350.0, -2.0),
            ShiftSegment(350.0, 1500.0, +3.0),
        ])
        out_path = tmp_path / "nested" / "merged.ass"
        count = merge_and_shift_ass(
            [str(part1), str(part2), str(part3)],
            part_durations,
            sd,
            str(out_path),
        )
        assert count == 3
        merged = AssScript.from_file(str(out_path))
        assert len(merged.events) == 3
        # Part 1: 10 + 0 + 1 = 11
        assert merged.events[0].start == pytest.approx(11.0)
        # Part 2: 5 + 100 - 2 = 103
        assert merged.events[1].start == pytest.approx(103.0)
        # Part 3: 2 + (100 + 250) + 3 = 355
        assert merged.events[2].start == pytest.approx(355.0)

    def test_merge_and_shift_ass_validation(self, tmp_path):
        sd = ShiftData(segments=[ShiftSegment(0, 100, 0.0)])
        with pytest.raises(ValueError):
            merge_and_shift_ass([], [], sd, str(tmp_path / "out.ass"))
        p = tmp_path / "a.ass"
        p.write_text("[Events]\nDialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,x\n")
        with pytest.raises(ValueError):
            merge_and_shift_ass([str(p), str(p)], [], sd, str(tmp_path / "out.ass"))
        with pytest.raises(ValueError):
            merge_and_shift_ass([str(p), str(p)], [-5.0], sd, str(tmp_path / "out.ass"))
