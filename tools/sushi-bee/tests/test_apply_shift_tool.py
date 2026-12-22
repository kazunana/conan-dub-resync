"""Tests for tools/apply_shift.py (split-episode time_offset regression & bounds)."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import pytest

FFMPEG_AVAILABLE = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None

_TOOL_PATH = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "tools", "apply_shift.py")
)
_SPEC = importlib.util.spec_from_file_location("apply_shift_tool", _TOOL_PATH)
apply_shift_tool = importlib.util.module_from_spec(_SPEC)
assert _SPEC and _SPEC.loader
_SPEC.loader.exec_module(apply_shift_tool)


def _write_ass(path, events_lines):
    content = (
        "[Script Info]\nTitle: Test\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        + "\n".join(events_lines)
        + "\n"
    )
    path.write_text(content, encoding="utf-8-sig")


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


class TestSplitEpisodeTimeOffset:
    def test_merge_three_parts_uses_previous_part_durations(self, tmp_path):
        """Regression for Bug 2: part i must accumulate duration of part i-1, not part i."""
        p1 = tmp_path / "11-part1.ass"
        p2 = tmp_path / "12-part2.ass"
        p3 = tmp_path / "13-part3.ass"
        _write_ass(p1, ["Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,P1"])
        _write_ass(p2, ["Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,P2"])
        _write_ass(p3, ["Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,P3"])

        # Asymmetric durations: [100s, 300s, 200s]
        # Cumulative offsets MUST be:
        #   part 0: 0s
        #   part 1: 100s (NOT 300s!)
        #   part 2: 100 + 300 = 400s (NOT 300 + 200 = 500s!)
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

        # P1: 1.0 + 0.0 - 0.5 = 0.50s
        assert "0:00:00.50,0:00:01.50" in events[0]
        # P2: 1.0 + 100.0 + 2.0 = 103.00s (0:01:43.00)
        assert "0:01:43.00,0:01:44.00" in events[1]
        # P3: 1.0 + 400.0 - 5.0 = 396.00s (0:06:36.00)
        assert "0:06:36.00,0:06:37.00" in events[2]

    @pytest.mark.skipif(not FFMPEG_AVAILABLE, reason="ffmpeg/ffprobe not available")
    def test_process_episode_probes_previous_mp3_duration(self, tmp_path):
        """End-to-end process_episode() test with real asymmetric MP3 durations."""
        a_dir = tmp_path / "A日"
        shift_dir = tmp_path / "偏移值"
        a_dir.mkdir()
        shift_dir.mkdir()

        # Part 11 = 2.0s, Part 12 = 5.0s (distinct so bug would cause a 3s error!)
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

        # A12 event starts at 1.0s + dur(11-special_a.mp3 ≈ 2.0s) ≈ 3.0s (NOT 6.0s!)
        a12_start = apply_shift_tool.time_to_seconds(events[1].split(",")[1])
        assert a12_start == pytest.approx(3.0, abs=0.15)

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
