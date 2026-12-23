"""Tests for tools/apply_shift.py (split-episode time_offset, rounding, bounds & CLI)."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys

import pytest

FFMPEG_AVAILABLE = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None

_TOOL_PATH = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "tools", "apply_shift.py")
)
_SPEC = importlib.util.spec_from_file_location("apply_shift_tool", _TOOL_PATH)
apply_shift_tool = importlib.util.module_from_spec(_SPEC)
assert _SPEC and _SPEC.loader
_SPEC.loader.exec_module(apply_shift_tool)


def _write_ass(path, events_lines, encoding="utf-8-sig", extra_footer=""):
    content = (
        "[Script Info]\nTitle: Test\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        + "\n".join(events_lines)
        + "\n"
        + extra_footer
    )
    path.write_text(content, encoding=encoding)


def _generate_audio(path, duration):
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}",
            "-ac", "1", "-ar", "44100", str(path),
        ],
        check=True,
        capture_output=True,
    )


class TestTimeFormattingAndParsing:
    def test_seconds_to_time_carry_rounding(self):
        """Regression: 59.996s must roll over to 0:01:00.00 (never 0:00:60.00)."""
        assert apply_shift_tool.seconds_to_time(59.996) == "0:01:00.00"
        assert apply_shift_tool.seconds_to_time(3599.996) == "1:00:00.00"
        assert apply_shift_tool.seconds_to_time(0.0) == "0:00:00.00"
        assert apply_shift_tool.seconds_to_time(-5.2) == "0:00:00.00"
        assert apply_shift_tool.seconds_to_time(125.346) == "0:02:05.35"

    def test_parse_shift_file_bom_and_malformed_lines(self, tmp_path):
        shift_file = tmp_path / "shift.txt"
        shift_file.write_text(
            "# comment\nbad line here\n0.0 100.0 -1.5 # inline comment\n"
            "100.0 foo 2.0\nnan 10.0 0.0\n20.0 10.0 0.0\n100.0 200.0 +2.5\n",
            encoding="utf-8-sig",
        )
        segs = apply_shift_tool.parse_shift_file(str(shift_file))
        assert segs == [(0.0, 100.0, -1.5), (100.0, 200.0, 2.5)]

    def test_shift_ass_line_clamps_inverted_interval_on_negative_jump(self):
        # Dialogue spans [9.0, 11.0]; segment jumps from 0.0 to -5.0 at t=10.0
        # new_start = 9.0, new_end = 6.0 -> clamped to 9.0 when drop_out_of_bounds=False
        segments = [(0.0, 9.9, 0.0), (10.0, 50.0, -5.0)]
        line = "Dialogue: 0,0:00:09.00,0:00:11.00,Default,,0,0,0,,Jump"
        kept = apply_shift_tool.shift_ass_line(line, segments, drop_out_of_bounds=False)
        assert kept is not None
        assert "0:00:09.00,0:00:09.00" in kept
        dropped = apply_shift_tool.shift_ass_line(line, segments, drop_out_of_bounds=True)
        assert dropped is None

    def test_read_ass_events_stops_at_next_section(self):
        lines = [
            "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
            "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Real",
            "[Fonts]",
            "Dialogue: 0,0:00:03.00,0:00:04.00,Default,,0,0,0,,NotInEvents",
        ]
        events = apply_shift_tool.read_ass_events(lines)
        assert len(events) == 1
        assert "Real" in events[0]


class TestSplitEpisodeTimeOffset:
    def test_merge_three_parts_uses_previous_part_durations(self, tmp_path):
        """Regression for Bug 2: part i must accumulate duration of part i-1, not part i."""
        p1 = tmp_path / "11-part1.ass"
        p2 = tmp_path / "12-part2.ass"
        p3 = tmp_path / "13-part3.ass"
        _write_ass(p1, ["Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,P1"])
        _write_ass(p2, ["Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,P2"])
        _write_ass(p3, ["Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,P3"])

        segments = [
            (0.0, 99.0, -0.5),
            (100.0, 399.0, +2.0),
            (400.0, 600.0, -5.0),
        ]
        out_path = str(tmp_path / "merged.ass")
        count = apply_shift_tool.merge_and_shift_ass_files(
            [str(p1), str(p2), str(p3)],
            segments,
            out_path,
            part_durations=[100.0, 300.0, 200.0],
        )
        assert count == 3

        lines = open(out_path, encoding="utf-8-sig").read().splitlines()
        events = [l for l in lines if l.startswith("Dialogue:")]
        assert len(events) == 3

        assert "0:00:00.50,0:00:01.50" in events[0]
        assert "0:01:43.00,0:01:44.00" in events[1]
        assert "0:06:36.00,0:06:37.00" in events[2]

    def test_merge_rejects_short_part_durations(self, tmp_path):
        p1 = tmp_path / "1.ass"
        p2 = tmp_path / "2.ass"
        p3 = tmp_path / "3.ass"
        for p in (p1, p2, p3):
            _write_ass(p, [])
        with pytest.raises(ValueError, match="part_durations"):
            apply_shift_tool.merge_and_shift_ass_files(
                [str(p1), str(p2), str(p3)],
                [(0.0, 100.0, 0.0)],
                str(tmp_path / "out.ass"),
                part_durations=[10.0],
            )

    def test_merge_handles_gb18030_even_length_utf16_bom_and_cjk_paths(self, tmp_path):
        """Regression: even-length GB18030 must NOT be mojibake-decoded as UTF-16; UTF-16 BOM must work."""
        cjk_dir = tmp_path / "中文 字幕's"
        cjk_dir.mkdir()

        # Construct a GB18030 ASS file with guaranteed EVEN byte length
        p_gb = cjk_dir / "1-云霄飞车杀人事件.ass"
        dialogue = "Dialogue: 0,0:00:05.00,0:00:07.00,Default,,0,0,0,,名侦探柯南字幕"
        _write_ass(p_gb, [dialogue], encoding="gb18030")
        if len(p_gb.read_bytes()) % 2 != 0:
            _write_ass(p_gb, [dialogue + "!"], encoding="gb18030")
        assert len(p_gb.read_bytes()) % 2 == 0, "Expected even-length GB18030 bytes"

        out_gb = cjk_dir / "输出" / "EP1_gb.ass"
        count = apply_shift_tool.merge_and_shift_ass_files([str(p_gb)], [(0.0, 100.0, +1.0)], str(out_gb))
        assert count == 1
        text = out_gb.read_text(encoding="utf-8-sig")
        assert "0:00:06.00,0:00:08.00" in text
        assert "名侦探柯南字幕" in text

        # Also verify UTF-16 with BOM still decodes cleanly
        p_u16 = cjk_dir / "2-utf16.ass"
        _write_ass(p_u16, ["Dialogue: 0,0:00:10.00,0:00:12.00,Default,,0,0,0,,台版字幕"], encoding="utf-16")
        out_u16 = cjk_dir / "输出" / "EP2_u16.ass"
        count_u16 = apply_shift_tool.merge_and_shift_ass_files([str(p_u16)], [(0.0, 100.0, -2.0)], str(out_u16))
        assert count_u16 == 1
        text_u16 = out_u16.read_text(encoding="utf-8-sig")
        assert "0:00:08.00,0:00:10.00" in text_u16
        assert "台版字幕" in text_u16

    @pytest.mark.skipif(not FFMPEG_AVAILABLE, reason="ffmpeg/ffprobe not available")
    def test_process_episode_probes_previous_mp3_duration(self, tmp_path):
        """End-to-end process_episode() test with real asymmetric MP3 durations."""
        a_dir = tmp_path / "A日"
        shift_dir = tmp_path / "偏移值"
        a_dir.mkdir()
        shift_dir.mkdir()

        _generate_audio(a_dir / "11-special_a.mp3", duration=2.0)
        _generate_audio(a_dir / "12-special_b.mp3", duration=5.0)
        _write_ass(a_dir / "11-special_a.ass", ["Dialogue: 0,0:00:01.00,0:00:01.50,Default,,0,0,0,,A11"])
        _write_ass(a_dir / "12-special_b.ass", ["Dialogue: 0,0:00:01.00,0:00:01.50,Default,,0,0,0,,A12"])

        (shift_dir / "EP11_shift.txt").write_text("0.0 100.0 0.0\n", encoding="utf-8")
        mapping = {"11": [11, 12]}

        ok, msg = apply_shift_tool.process_episode(11, str(tmp_path), mapping)
        assert ok, msg

        out_file = tmp_path / "输出" / "EP11.ass"
        events = [l for l in out_file.read_text(encoding="utf-8-sig").splitlines() if l.startswith("Dialogue:")]
        assert len(events) == 2

        a12_start = apply_shift_tool.time_to_seconds(events[1].split(",")[1])
        assert a12_start == pytest.approx(3.0, abs=0.15)

    def test_process_episode_fails_on_partial_split_episode(self, tmp_path):
        """Regression: missing part 12 of split EP11=[11,12] must NOT silently succeed."""
        a_dir = tmp_path / "A日"
        shift_dir = tmp_path / "偏移值"
        a_dir.mkdir()
        shift_dir.mkdir()

        _write_ass(a_dir / "11-part1.ass", ["Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,OnlyP1"])
        (shift_dir / "EP11_shift.txt").write_text("0.0 100.0 0.0\n", encoding="utf-8")

        ok, msg = apply_shift_tool.process_episode(11, str(tmp_path), {"11": [11, 12]})
        assert not ok
        assert "12" in msg
        assert not (tmp_path / "输出" / "EP11.ass").exists()

    def test_process_episode_missing_a_dir(self, tmp_path):
        ok, msg = apply_shift_tool.process_episode(1, str(tmp_path), {"1": [1]})
        assert not ok
        assert "不存在" in msg

    def test_drop_out_of_bounds_and_max_duration(self, tmp_path):
        p = tmp_path / "danmaku.ass"
        _write_ass(p, [
            "Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,CompletelyCut",
            "Dialogue: 0,0:00:04.00,0:00:08.00,Default,,0,0,0,,PartialCut",
            "Dialogue: 0,0:00:20.00,0:00:25.00,Default,,0,0,0,,OverTail",
            "Dialogue: 0,0:00:30.00,0:00:35.00,Default,,0,0,0,,WayPastTail",
        ])
        segments = [(0.0, 100.0, -5.0)]
        out = str(tmp_path / "cleaned.ass")
        count = apply_shift_tool.merge_and_shift_ass_files(
            [str(p)], segments, out, max_duration=18.0, drop_out_of_bounds=True
        )
        assert count == 2
        events = [l for l in open(out, encoding="utf-8-sig").read().splitlines() if l.startswith("Dialogue:")]
        assert "0:00:00.00,0:00:03.00" in events[0] and "PartialCut" in events[0]
        assert "0:00:15.00,0:00:18.00" in events[1] and "OverTail" in events[1]

    def test_probe_media_handles_timeout_and_missing_binary(self, tmp_path, monkeypatch):
        ass_path = tmp_path / "1-test.ass"
        mp3_path = tmp_path / "1-test.mp3"
        ass_path.write_text("", encoding="utf-8")
        mp3_path.write_bytes(b"fake")

        def raise_timeout(*args, **kwargs):
            assert kwargs.get("timeout") is not None
            raise subprocess.TimeoutExpired(cmd="ffprobe", timeout=1)

        monkeypatch.setattr(apply_shift_tool.subprocess, "run", raise_timeout)
        assert apply_shift_tool.probe_media_duration_for_ass(str(ass_path)) == 0.0


class TestApplyShiftCLI:
    def test_help_subprocess(self):
        r = subprocess.run(
            [sys.executable, _TOOL_PATH, "--help"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert r.returncode == 0
        assert "base_dir" in r.stdout

    def test_cli_exit_codes(self, tmp_path):
        # Nonexistent base_dir -> exit 1
        assert apply_shift_tool.main([str(tmp_path / "no_such_dir"), "1", "1"]) == 1
        # Invalid episode range -> exit 1
        assert apply_shift_tool.main([str(tmp_path), "10", "5"]) == 1
        # Invalid --max-duration -> exit 1
        assert apply_shift_tool.main([str(tmp_path), "1", "1", "--max-duration", "0"]) == 1
        # Missing mapping file -> exit 1
        assert apply_shift_tool.main([str(tmp_path), "1", "1"]) == 1

        # Valid mapping + valid episode -> exit 0
        (tmp_path / "映射表").mkdir()
        (tmp_path / "映射表" / "b_to_a_mapping.json").write_text(
            json.dumps({"1": [1]}), encoding="utf-8"
        )
        (tmp_path / "A日").mkdir()
        (tmp_path / "偏移值").mkdir()
        _write_ass(
            tmp_path / "A日" / "1-测试.ass",
            ["Dialogue: 0,0:00:05.00,0:00:06.00,Default,,0,0,0,,Hi"],
        )
        (tmp_path / "偏移值" / "EP1_shift.txt").write_text("0.0 100.0 +1.0\n", encoding="utf-8")

        assert apply_shift_tool.main([str(tmp_path), "1", "1"]) == 0
        assert (tmp_path / "输出" / "EP1.ass").is_file()

        # Missing episode 2 -> exit 1
        assert apply_shift_tool.main([str(tmp_path), "1", "2"]) == 1
