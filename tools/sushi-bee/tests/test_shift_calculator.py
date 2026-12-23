"""Tests for sushibee.core.shift_calculator.

These tests cover the pure-Python logic (probe ASS generation, log parsing,
segment extraction) without invoking sushi.  The sushi invocation itself
is tested separately via integration tests.
"""
from __future__ import annotations

import os
import wave
from unittest import mock

import pytest

from sushibee.core.shift_calculator import (
    DEFAULT_PROBE_INTERVAL,
    DEFAULT_SUSHI_TIMEOUT,
    MIN_SAMPLE_RATE,
    SushiConfig,
    ShiftCalculator,
    _fmt_time,
    extract_segments,
    generate_probe_ass,
    parse_sushi_log,
)
from sushibee.models.shift_result import ShiftResult


# ---------------------------------------------------------------------------
# generate_probe_ass
# ---------------------------------------------------------------------------


class TestGenerateProbeAss:
    def test_generates_file(self, tmp_path):
        path = str(tmp_path / "probe.ass")
        count = generate_probe_ass(10.0, path)
        assert os.path.exists(path)
        assert count > 0

    def test_line_count_matches_duration(self, tmp_path):
        """10s / 0.5s interval = 20 lines."""
        path = str(tmp_path / "probe.ass")
        count = generate_probe_ass(10.0, path, interval=0.5)
        assert count == 20

    def test_custom_interval(self, tmp_path):
        """10s / 1.0s interval = 10 lines."""
        path = str(tmp_path / "probe.ass")
        count = generate_probe_ass(10.0, path, interval=1.0)
        assert count == 10

    def test_contains_dialogue_lines(self, tmp_path):
        path = str(tmp_path / "probe.ass")
        generate_probe_ass(5.0, path)
        with open(path) as fh:
            content = fh.read()
        assert "[Events]" in content
        assert "Dialogue:" in content
        assert "probe" in content

    def test_contains_style_section(self, tmp_path):
        path = str(tmp_path / "probe.ass")
        generate_probe_ass(5.0, path)
        with open(path) as fh:
            content = fh.read()
        assert "[V4+ Styles]" in content
        assert "Style: Default" in content

    def test_zero_duration(self, tmp_path):
        """Duration of 0 → no dialogue lines."""
        path = str(tmp_path / "probe.ass")
        count = generate_probe_ass(0.0, path)
        assert count == 0

    def test_creates_parent_dir(self, tmp_path):
        path = str(tmp_path / "subdir" / "probe.ass")
        generate_probe_ass(5.0, path)
        assert os.path.exists(path)

    def test_rejects_non_positive_interval(self, tmp_path):
        with pytest.raises(ValueError):
            generate_probe_ass(5.0, str(tmp_path / "probe.ass"), interval=0.0)
        with pytest.raises(ValueError):
            generate_probe_ass(5.0, str(tmp_path / "probe.ass"), interval=-0.5)

    def test_fmt_time_rounding_carry_and_clamp(self):
        assert _fmt_time(59.996) == "0:01:00.00"
        assert _fmt_time(3599.999) == "1:00:00.00"
        assert _fmt_time(-2.5) == "0:00:00.00"


# ---------------------------------------------------------------------------
# parse_sushi_log
# ---------------------------------------------------------------------------


class TestParseSushiLog:
    def test_parse_single_line(self):
        log = "0:00:00.00-0:00:01.00: shift: 0.1234567890, diff: 0.0123456789"
        dense, valid = parse_sushi_log(log)
        assert len(dense) == 1
        assert dense[0] == (0.0, 0.1234567890, 0.0123456789)
        assert len(valid) == 1

    def test_parse_multiple_lines(self):
        log = "\n".join([
            "0:00:00.00-0:00:01.00: shift: 0.100, diff: 0.01",
            "0:00:01.00-0:00:02.00: shift: 0.120, diff: 0.02",
            "0:00:02.00-0:00:03.00: shift: 0.110, diff: 0.01",
        ])
        dense, valid = parse_sushi_log(log)
        assert len(dense) == 3
        assert len(valid) == 3

    def test_filters_invalid_shifts(self):
        """Shifts > 10s are invalid."""
        log = "\n".join([
            "0:00:00.00-0:00:01.00: shift: 0.100, diff: 0.01",
            "0:00:01.00-0:00:02.00: shift: 15.000, diff: 0.50",
            "0:00:02.00-0:00:03.00: shift: -12.00, diff: 0.60",
            "0:00:03.00-0:00:04.00: shift: 0.130, diff: 0.02",
        ])
        dense, valid = parse_sushi_log(log)
        assert len(dense) == 4
        assert len(valid) == 2  # only first and last are valid

    def test_empty_log(self):
        dense, valid = parse_sushi_log("")
        assert dense == []
        assert valid == []

    def test_no_shift_lines(self):
        log = "some random output\nno shift here"
        dense, valid = parse_sushi_log(log)
        assert dense == []

    def test_negative_shift(self):
        log = "0:00:00.00-0:00:01.00: shift: -0.500, diff: 0.01"
        dense, valid = parse_sushi_log(log)
        assert len(valid) == 1
        assert valid[0][1] == -0.500

    def test_scientific_notation(self):
        log = "\n".join([
            "0:00:00.00-0:00:01.00: shift: 1.0e-2, diff: 5.0e-3",
            "0:00:01.00-0:00:02.00: shift: -2.5E-01, diff: 1.2E-02",
        ])
        dense, valid = parse_sushi_log(log)
        assert len(dense) == 2
        assert dense[0][1] == pytest.approx(0.01)
        assert dense[1][1] == pytest.approx(-0.25)

    def test_time_parsing(self):
        """Hours:minutes:seconds.centiseconds → seconds."""
        log = "1:02:03.45-1:02:04.45: shift: 0.100, diff: 0.01"
        dense, valid = parse_sushi_log(log)
        # 1*3600 + 2*60 + 3.45 = 3723.45
        assert dense[0][0] == pytest.approx(3723.45)

    def test_excludes_long_broken_spans(self):
        """Long back-filled broken spans (e.g. redundant split-part OP) must be excluded."""
        log = "\n".join([
            "Events from 0:00:00.00 to 0:01:50.00 will most likely be broken!",
            "0:00:10.00-0:00:11.00: shift: 10.000, diff: 0.02",
            "0:01:40.00-0:01:41.00: shift: 10.000, diff: 0.02",
            "0:01:55.00-0:01:56.00: shift: 10.000, diff: 0.02",
        ])
        dense, valid = parse_sushi_log(log, max_valid_shift=65.0)
        assert len(dense) == 3
        assert len(valid) == 1
        assert valid[0][0] == pytest.approx(115.0)


# ---------------------------------------------------------------------------
# extract_segments
# ---------------------------------------------------------------------------


class TestExtractSegments:
    def test_single_segment(self):
        """All points with similar shift → single segment."""
        valid = [(i * 0.5, 0.1, 0.01) for i in range(20)]
        segments = extract_segments(valid, total_duration=10.0)
        # Should have at most 2 segments (0.0→first, then main)
        assert len(segments) <= 2
        assert segments[-1][2] == pytest.approx(0.1, abs=0.01)

    def test_two_segments(self):
        """Shift jump > 0.1s creates a segment boundary."""
        valid = []
        # First 20 points: shift ~0.1
        for i in range(20):
            valid.append((i * 0.5, 0.1, 0.01))
        # Next 20 points: shift ~0.5
        for i in range(20, 40):
            valid.append((i * 0.5, 0.5, 0.01))

        segments = extract_segments(valid, total_duration=10.0)
        assert len(segments) >= 2
        # First segment shift ~0.1, second ~0.5
        shifts = [s[2] for s in segments]
        assert min(shifts) == pytest.approx(0.1, abs=0.05)
        assert max(shifts) == pytest.approx(0.5, abs=0.05)

    def test_empty_valid(self):
        """No valid points → fallback segment."""
        segments = extract_segments([], total_duration=100.0)
        assert len(segments) == 1
        assert segments[0][2] == 0.0
        assert segments[0][1] == 100.0

    def test_covers_from_zero(self):
        """First segment should start at 0.0."""
        valid = [(5.0, 0.1, 0.01), (10.0, 0.1, 0.01)]
        segments = extract_segments(valid, total_duration=20.0)
        assert segments[0][0] == 0.0

    def test_merges_short_segments(self):
        """Very short segments are merged into neighbors."""
        valid = []
        for i in range(20):
            shift = 0.1 if i < 8 else 0.2
            valid.append((i * 0.5, shift, 0.01))
        # Insert a single point with different shift (short segment)
        valid.insert(8, (4.0, 0.9, 0.01))
        valid.sort(key=lambda x: x[0])

        segments = extract_segments(
            valid, min_duration=5.0, total_duration=10.0
        )
        # The single-point segment (duration 0) should be merged
        for s, e, _ in segments:
            if s == 4.0 and e == 4.0:
                pytest.fail("Short segment not merged")

    def test_median_shift(self):
        """Segment shift should be the median of its points."""
        valid = [
            (0.0, 0.1, 0.01),
            (0.5, 0.15, 0.01),
            (1.0, 0.1, 0.01),
            (1.5, 0.2, 0.01),
            (2.0, 0.1, 0.01),
        ]
        segments = extract_segments(valid, total_duration=3.0)
        # All within threshold → one segment, median of [0.1, 0.15, 0.1, 0.2, 0.1]
        assert len(segments) <= 2  # may have 0→first padding
        main_shift = segments[-1][2]
        # Median of [0.1, 0.1, 0.1, 0.15, 0.2] = 0.1
        assert main_shift == pytest.approx(0.1, abs=0.02)

    def test_merges_leading_short_glitch_segment(self):
        """A short glitch at t=0 must merge forward into the main segment."""
        valid = [(0.0, -3.5, 0.02)] + [(0.5 + i * 0.5, 1.2, 0.01) for i in range(40)]
        segments = extract_segments(valid, min_duration=5.0, total_duration=25.0)
        assert len(segments) == 1
        assert segments[0][0] == 0.0
        assert segments[0][2] == pytest.approx(1.2, abs=0.01)

    def test_coalesces_adjacent_same_shift_after_glitch_merge(self):
        """Short glitch between two identical-shift regions must not leave a fake split."""
        valid = (
            [(i * 0.5, -1.0, 0.01) for i in range(30)]
            + [(15.0, 4.0, 0.02), (15.5, 4.0, 0.02)]
            + [(16.0 + i * 0.5, -1.0, 0.01) for i in range(30)]
        )
        segments = extract_segments(valid, min_duration=5.0, total_duration=35.0)
        assert len(segments) == 1
        assert segments[0][2] == pytest.approx(-1.0, abs=0.01)

    def test_cover_from_zero_false_preserves_nonzero_start(self):
        valid = [(10.0, 0.5, 0.01), (20.0, 0.5, 0.01)]
        segments = extract_segments(valid, cover_from_zero=False)
        assert segments[0][0] == pytest.approx(10.0)


# ---------------------------------------------------------------------------
# SushiConfig
# ---------------------------------------------------------------------------


class TestSushiConfig:
    def test_defaults(self):
        config = SushiConfig()
        assert config.probe_interval == 0.5
        assert config.timeout == 900
        assert config.window == 30
        assert config.max_window == 60

    def test_custom_values(self):
        config = SushiConfig(
            probe_interval=1.0,
            timeout=600,
            window=20,
            max_window=40,
            sample_rate=16000,
        )
        assert config.probe_interval == 1.0
        assert config.timeout == 600
        assert config.sample_rate == 16000

    def test_validation_guards(self):
        with pytest.raises(ValueError, match="12000"):
            SushiConfig(sample_rate=8000)
        with pytest.raises(ValueError):
            SushiConfig(probe_interval=0)
        with pytest.raises(ValueError):
            SushiConfig(timeout=0)
        with pytest.raises(ValueError):
            SushiConfig(window=30, max_window=10)


# ---------------------------------------------------------------------------
# ShiftCalculator (mocked — no real sushi invocation)
# ---------------------------------------------------------------------------


class TestShiftCalculatorInit:
    def test_auto_find_sushi_script(self):
        calc = ShiftCalculator()
        # Should find sushi.py in the project root
        assert calc.config.sushi_script is not None
        # It may or may not exist depending on test env, but path should be set
        assert calc.config.sushi_script != ""

    def test_custom_config(self):
        config = SushiConfig(
            sushi_script="/custom/sushi.py",
            python_executable="/custom/python3",
        )
        calc = ShiftCalculator(config=config)
        assert calc.config.sushi_script == "/custom/sushi.py"
        assert calc.config.python_executable == "/custom/python3"


class TestShiftCalculatorCalculate:
    def test_calculate_with_mock_sushi(self, tmp_path):
        """Mock subprocess.run to simulate sushi output."""
        # Create dummy WAV files
        src_wav = str(tmp_path / "src.wav")
        dst_wav = str(tmp_path / "dst.wav")
        for p in [src_wav, dst_wav]:
            with open(p, "wb") as fh:
                fh.write(b"\x00" * 100)

        # Mock sushi output: several shift lines
        mock_log_lines = []
        for i in range(20):
            t = i * 0.5
            shift = 0.1 if i < 10 else 0.5
            h = int(t // 3600)
            m = int((t % 3600) // 60)
            s = t % 60
            time_str = f"{h}:{m:02d}:{s:05.2f}"
            mock_log_lines.append(
                f"{time_str}-{time_str}: shift: {shift:.10f}, diff: 0.01"
            )
        mock_stderr = "\n".join(mock_log_lines)

        mock_result = mock.Mock()
        mock_result.returncode = 0
        mock_result.stdout = ""
        mock_result.stderr = mock_stderr

        config = SushiConfig(
            sushi_script="/fake/sushi.py",
            python_executable="python3",
        )
        calc = ShiftCalculator(config=config)

        with mock.patch("subprocess.run", return_value=mock_result):
            result = calc.calculate(
                src_wav,
                dst_wav,
                work_dir=str(tmp_path / "work"),
                src_duration=10.0,
                dst_duration=10.0,
                episode="EP1",
            )

        assert isinstance(result, ShiftResult)
        assert len(result.segments) >= 1
        assert result.source_duration == 10.0
        assert result.dest_duration == 10.0
        assert result.episode == "EP1"
        assert result.valid_count > 0
        assert result.total_count > 0

    def test_calculate_no_shift_lines_raises(self, tmp_path):
        """When sushi produces no shift lines, raise RuntimeError."""
        src_wav = str(tmp_path / "src.wav")
        dst_wav = str(tmp_path / "dst.wav")
        for p in [src_wav, dst_wav]:
            with open(p, "wb") as fh:
                fh.write(b"\x00" * 100)

        mock_result = mock.Mock()
        mock_result.returncode = 0
        mock_result.stdout = ""
        mock_result.stderr = "no shift lines here"

        config = SushiConfig(
            sushi_script="/fake/sushi.py",
            python_executable="python3",
        )
        calc = ShiftCalculator(config=config)

        with mock.patch("subprocess.run", return_value=mock_result):
            with pytest.raises(RuntimeError, match="no shift lines"):
                calc.calculate(
                    src_wav,
                    dst_wav,
                    work_dir=str(tmp_path / "work"),
                    src_duration=10.0,
                    dst_duration=10.0,
                )

    def test_calculate_timeout(self, tmp_path):
        """Sushi timeout → TimeoutError."""
        import subprocess as sp

        src_wav = str(tmp_path / "src.wav")
        dst_wav = str(tmp_path / "dst.wav")
        for p in [src_wav, dst_wav]:
            with open(p, "wb") as fh:
                fh.write(b"\x00" * 100)

        config = SushiConfig(
            sushi_script="/fake/sushi.py",
            python_executable="python3",
            timeout=1,
        )
        calc = ShiftCalculator(config=config)

        with mock.patch(
            "subprocess.run",
            side_effect=sp.TimeoutExpired(cmd="sushi", timeout=1),
        ):
            with pytest.raises(TimeoutError):
                calc.calculate(
                    src_wav,
                    dst_wav,
                    work_dir=str(tmp_path / "work"),
                    src_duration=10.0,
                    dst_duration=10.0,
                )

    def test_calculate_nonexistent_wav(self, tmp_path):
        config = SushiConfig(
            sushi_script="/fake/sushi.py",
            python_executable="python3",
        )
        calc = ShiftCalculator(config=config)
        with pytest.raises(FileNotFoundError):
            calc.calculate(
                "/nonexistent/src.wav",
                "/nonexistent/dst.wav",
                work_dir=str(tmp_path / "work"),
            )

    def test_calculate_forwards_sample_rate_and_rejects_nonzero_rc(self, tmp_path):
        src_wav = str(tmp_path / "src.wav")
        dst_wav = str(tmp_path / "dst.wav")
        for p in [src_wav, dst_wav]:
            with open(p, "wb") as fh:
                fh.write(b"\x00" * 100)

        # Even if partial shift lines were printed before crash, rc != 0 MUST raise
        mock_result = mock.Mock()
        mock_result.returncode = 2
        mock_result.stdout = ""
        mock_result.stderr = (
            "0:00:00.00-0:00:01.00: shift: 0.100, diff: 0.01\n"
            "ERROR: cv2.matchTemplate assertion failed\n"
        )

        config = SushiConfig(
            sushi_script="/fake/sushi.py",
            python_executable="python3",
            sample_rate=16000,
        )
        calc = ShiftCalculator(config=config)

        with mock.patch("subprocess.run", return_value=mock_result) as run_mock:
            with pytest.raises(RuntimeError, match="exit code 2"):
                calc.calculate(
                    src_wav, dst_wav,
                    work_dir=str(tmp_path / "work"),
                    src_duration=10.0, dst_duration=10.0,
                )
            cmd = run_mock.call_args[0][0]
            assert "--sample-rate" in cmd
            assert cmd[cmd.index("--sample-rate") + 1] == "16000"

    def test_calculate_timeout_writes_partial_bytes_log(self, tmp_path):
        import subprocess as sp

        src_wav = str(tmp_path / "src.wav")
        dst_wav = str(tmp_path / "dst.wav")
        for p in [src_wav, dst_wav]:
            with open(p, "wb") as fh:
                fh.write(b"\x00" * 100)

        config = SushiConfig(
            sushi_script="/fake/sushi.py",
            python_executable="python3",
            timeout=1,
        )
        calc = ShiftCalculator(config=config)
        work_dir = tmp_path / "work"
        timeout_exc = sp.TimeoutExpired(
            cmd="sushi", timeout=1, output=b"partial out", stderr=b"partial err"
        )
        with mock.patch("subprocess.run", side_effect=timeout_exc):
            with pytest.raises(TimeoutError):
                calc.calculate(
                    src_wav, dst_wav,
                    work_dir=str(work_dir),
                    src_duration=10.0, dst_duration=10.0,
                )
        log_text = (work_dir / "sushi_log.txt").read_text(encoding="utf-8")
        assert "partial err" in log_text
        assert "timed out" in log_text

    def test_calculate_rejects_low_sample_rate_real_wav(self, tmp_path):
        def _make_wav(path: str, sr: int) -> None:
            with wave.open(path, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(b"\x00\x00" * sr)

        src_wav = str(tmp_path / "low_8k.wav")
        dst_wav = str(tmp_path / "ok_12k.wav")
        _make_wav(src_wav, 8000)
        _make_wav(dst_wav, 12000)

        calc = ShiftCalculator(config=SushiConfig(sushi_script="/fake/sushi.py"))
        with pytest.raises(ValueError, match="12000"):
            calc.calculate(
                src_wav, dst_wav,
                work_dir=str(tmp_path / "work"),
                src_duration=1.0, dst_duration=1.0,
            )


# ---------------------------------------------------------------------------
# ShiftResult integration (save/load roundtrip)
# ---------------------------------------------------------------------------


class TestShiftResultRoundtrip:
    def test_save_and_load(self, tmp_path):
        original = ShiftResult(
            segments=[(0.0, 100.0, -0.176), (100.5, 200.0, -5.098)],
            source_duration=1493.077,
            dest_duration=1496.571,
            valid_count=2965,
            total_count=2986,
            episode="EP1",
        )
        path = str(tmp_path / "shift.txt")
        original.save(path)

        loaded = ShiftResult.from_file(path)
        assert loaded.segment_count == 2
        assert loaded.source_duration == pytest.approx(1493.077, abs=0.001)
        assert loaded.dest_duration == pytest.approx(1496.571, abs=0.001)
        assert loaded.valid_count == 2965
        assert loaded.total_count == 2986
        assert loaded.episode == "EP1"
        assert loaded.segments[0] == (0.0, 100.0, -0.176)
        # Roundtrip to_text should be idempotent (no duplicated "偏移值")
        assert loaded.to_text() == original.to_text()

    def test_from_text_english_and_ab_headers(self):
        english = (
            "# EP42 shift values\n"
            "# src duration: 1400.123s, dst duration: 1412.456s\n"
            "# valid: 1800/2000 (90.0%)\n"
            "# segments: 1\n"
            "0.000 1400.000 -2.500\n"
        )
        res = ShiftResult.from_text(english)
        assert res.episode == "EP42"
        assert res.source_duration == pytest.approx(1400.123)
        assert res.dest_duration == pytest.approx(1412.456)
        assert res.valid_count == 1800
        assert res.total_count == 2000

        cn_ab = (
            "# EP1 A日→B日 偏移值\n"
            "# A日时长: 1493.077s, B日时长: 1496.571s\n"
            "# 有效率: 2965/2986 (99.3%)\n"
            "105.000 200.000 -5.000\n"
            "0.000 104.500 -0.176\n"
        )
        res2 = ShiftResult.from_text(cn_ab)
        assert res2.source_duration == pytest.approx(1493.077)
        assert res2.dest_duration == pytest.approx(1496.571)
        assert res2.segments[0][0] == 0.0
        assert res2.get_shift(50.0) == pytest.approx(-0.176)

    def test_get_shift_within_segment(self):
        result = ShiftResult(
            segments=[(0.0, 100.0, -0.1), (100.0, 200.0, -5.0)]
        )
        assert result.get_shift(50.0) == -0.1
        assert result.get_shift(150.0) == -5.0

    def test_get_shift_before_first(self):
        result = ShiftResult(segments=[(10.0, 100.0, -0.1)])
        assert result.get_shift(5.0) == -0.1

    def test_get_shift_after_last(self):
        result = ShiftResult(segments=[(0.0, 100.0, -0.1)])
        assert result.get_shift(150.0) == -0.1

    def test_get_shift_in_gap(self):
        result = ShiftResult(
            segments=[(0.0, 50.0, -0.1), (60.0, 100.0, -5.0)]
        )
        # In the gap between 50 and 60 → use first segment's shift
        assert result.get_shift(55.0) == -0.1

    def test_empty_result(self):
        result = ShiftResult()
        assert result.is_empty
        assert result.get_shift(100.0) == 0.0
        assert result.first_shift == 0.0
