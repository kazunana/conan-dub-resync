"""Tests for sushibee.cli.main."""

import json
import os
import pytest
from click.testing import CliRunner

from sushibee.cli.main import cli


@pytest.fixture
def runner():
    return CliRunner()


# ---------------------------------------------------------------------------
# CLI structure
# ---------------------------------------------------------------------------

class TestCLIStructure:
    def test_help(self, runner):
        result = runner.invoke(cli, ["--help"])
        assert result.exit_code == 0
        assert "sushi-bee" in result.output
        assert "calc" in result.output
        assert "calc-batch" in result.output
        assert "apply" in result.output
        assert "apply-batch" in result.output
        assert "transcode" in result.output
        assert "mapping" in result.output

    def test_version(self, runner):
        result = runner.invoke(cli, ["--version"])
        assert result.exit_code == 0
        assert "0.1.0" in result.output


# ---------------------------------------------------------------------------
# mapping subcommand
# ---------------------------------------------------------------------------

class TestMappingCommand:
    def test_validate_valid(self, runner, tmp_path):
        mapping = {"1": [1], "2": [2, 3]}
        path = tmp_path / "map.json"
        path.write_text(json.dumps(mapping))

        result = runner.invoke(cli, ["mapping", "--validate", str(path)])

        assert result.exit_code == 0
        assert "Valid" in result.output

    def test_validate_with_warnings(self, runner, tmp_path):
        mapping = {"1": []}
        path = tmp_path / "map.json"
        path.write_text(json.dumps(mapping))

        result = runner.invoke(cli, ["mapping", "--validate", str(path)])

        assert result.exit_code == 1
        assert "warning" in result.output.lower()

    def test_reverse_to_file(self, runner, tmp_path):
        mapping = {"1": [1], "2": [2, 3]}
        in_path = tmp_path / "a_to_b.json"
        out_path = tmp_path / "b_to_a.json"
        in_path.write_text(json.dumps(mapping))

        result = runner.invoke(cli, [
            "mapping", "--reverse", str(in_path), "--output", str(out_path)
        ])

        assert result.exit_code == 0
        assert os.path.exists(out_path)

        with open(out_path) as f:
            reversed_map = json.load(f)
        assert reversed_map["1"] == ["1"]
        assert reversed_map["2"] == ["2"]
        assert reversed_map["3"] == ["2"]

    def test_reverse_to_stdout(self, runner, tmp_path):
        mapping = {"1": [1]}
        in_path = tmp_path / "map.json"
        in_path.write_text(json.dumps(mapping))

        result = runner.invoke(cli, ["mapping", "--reverse", str(in_path)])

        assert result.exit_code == 0
        assert '"1"' in result.output

    def test_no_action(self, runner):
        result = runner.invoke(cli, ["mapping"])
        assert result.exit_code == 0
        assert "--validate" in result.output or "--reverse" in result.output


# ---------------------------------------------------------------------------
# calc subcommand
# ---------------------------------------------------------------------------

class TestCalcCommand:
    def test_calc_without_shift_calculator(self, runner, tmp_path, monkeypatch):
        """calc should fail gracefully when ShiftCalculator is unavailable."""
        src = tmp_path / "A.mp3"
        dst = tmp_path / "B.m4a"
        out = tmp_path / "shift.txt"
        src.write_text("")
        dst.write_text("")

        # Simulate ShiftCalculator not being available
        import sushibee.cli.main as cli_mod
        monkeypatch.setattr(cli_mod, "ShiftCalculator", None)

        result = runner.invoke(cli, [
            "calc", "--src", str(src), "--dst", str(dst), "--output", str(out)
        ])

        # Should exit with error since ShiftCalculator isn't available
        assert result.exit_code == 1
        assert "not available" in result.output


# ---------------------------------------------------------------------------
# calc-batch subcommand
# ---------------------------------------------------------------------------

class TestCalcBatchCommand:
    def test_calc_batch_no_pairs(self, runner, tmp_path):
        """calc-batch should handle empty directories gracefully."""
        src_dir = tmp_path / "src"
        dst_dir = tmp_path / "dst"
        out_dir = tmp_path / "out"
        src_dir.mkdir()
        dst_dir.mkdir()

        result = runner.invoke(cli, [
            "calc-batch",
            "--src-dir", str(src_dir),
            "--dst-dir", str(dst_dir),
            "--output-dir", str(out_dir),
        ])

        assert result.exit_code == 0
        assert "No file pairs" in result.output

    def test_calc_batch_with_fallback(self, runner, tmp_path):
        """calc-batch should run with fallback when ShiftCalculator is unavailable."""
        src_dir = tmp_path / "src"
        dst_dir = tmp_path / "dst"
        out_dir = tmp_path / "out"
        src_dir.mkdir()
        dst_dir.mkdir()

        (src_dir / "EP1-test.mp3").write_text("")
        (dst_dir / "EP1-test.m4a").write_text("")

        result = runner.invoke(cli, [
            "calc-batch",
            "--src-dir", str(src_dir),
            "--dst-dir", str(dst_dir),
            "--output-dir", str(out_dir),
            "--workers", "1",
        ])

        # Should find 1 pair, and attempt processing (may fail without calc module)
        assert "1 file pairs" in result.output or "Found 1" in result.output


# ---------------------------------------------------------------------------
# apply subcommand
# ---------------------------------------------------------------------------

class TestApplyCommand:
    def test_apply_without_shift_applier(self, runner, tmp_path, monkeypatch):
        """apply should fail gracefully when apply_shift is unavailable."""
        inp = tmp_path / "sub.ass"
        shift = tmp_path / "shift.txt"
        out = tmp_path / "out.ass"

        inp.write_text("fake ass")
        shift.write_text("0.000 100.000 -0.500\n")

        # Simulate apply_shift being unavailable
        import sushibee.cli.main as cli_mod
        monkeypatch.setattr(cli_mod, "apply_shift", None)

        result = runner.invoke(cli, [
            "apply", "--input", str(inp), "--shift", str(shift), "--output", str(out)
        ])

        assert result.exit_code == 1
        assert "not available" in result.output

    def test_apply_empty_shift_file(self, runner, tmp_path):
        """apply should fail when shift file is empty."""
        inp = tmp_path / "sub.ass"
        shift = tmp_path / "shift.txt"
        out = tmp_path / "out.ass"

        inp.write_text("fake ass")
        shift.write_text("# only comments\n")

        result = runner.invoke(cli, [
            "apply", "--input", str(inp), "--shift", str(shift), "--output", str(out)
        ])

        assert result.exit_code == 1
        assert "No segments" in result.output

    def test_apply_time_offset_passthrough(self, runner, tmp_path):
        """apply --time-offset must forward time_offset to apply_shift (Bug 3)."""
        inp = tmp_path / "part2.ass"
        shift = tmp_path / "shift.txt"
        out = tmp_path / "out.ass"

        inp.write_text(
            "[Script Info]\nTitle: Test\n\n"
            "[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            "Dialogue: 0,0:00:10.00,0:00:15.00,Default,,0,0,0,,Split line\n",
            encoding="utf-8-sig",
        )
        shift.write_text(
            "0.000 100.000 -1.000\n"
            "100.000 300.000 +2.500\n",
            encoding="utf-8",
        )

        result = runner.invoke(cli, [
            "apply",
            "--input", str(inp),
            "--shift", str(shift),
            "--output", str(out),
            "--time-offset", "120.0",
        ])

        assert result.exit_code == 0, result.output
        from sushibee.utils.ass_parser import AssScript
        script = AssScript.from_file(str(out))
        # (10 + 120) + 2.5 = 132.5s
        assert script.events[0].start == pytest.approx(132.5, abs=0.01)
        assert script.events[0].end == pytest.approx(137.5, abs=0.01)

    def test_calc_rejects_below_12000_sample_rate(self, runner, tmp_path):
        """calc must reject --sample-rate < 12000 to prevent cv2.matchTemplate crash."""
        src = tmp_path / "A.mp3"
        dst = tmp_path / "B.m4a"
        out = tmp_path / "shift.txt"
        src.write_text("")
        dst.write_text("")

        result = runner.invoke(cli, [
            "calc", "--src", str(src), "--dst", str(dst), "--output", str(out),
            "--sample-rate", "8000",
        ])
        assert result.exit_code != 0


# ---------------------------------------------------------------------------
# apply-batch subcommand
# ---------------------------------------------------------------------------

class TestApplyBatchCommand:
    def test_apply_batch_no_pairs(self, runner, tmp_path):
        """apply-batch should handle empty directories."""
        input_dir = tmp_path / "input"
        shift_dir = tmp_path / "shifts"
        out_dir = tmp_path / "out"
        input_dir.mkdir()
        shift_dir.mkdir()

        result = runner.invoke(cli, [
            "apply-batch",
            "--input-dir", str(input_dir),
            "--shift-dir", str(shift_dir),
            "--output-dir", str(out_dir),
        ])

        assert result.exit_code == 0
        assert "No matched" in result.output

    def test_apply_batch_with_files(self, runner, tmp_path):
        """apply-batch should find matched pairs."""
        input_dir = tmp_path / "input"
        shift_dir = tmp_path / "shifts"
        out_dir = tmp_path / "out"
        input_dir.mkdir()
        shift_dir.mkdir()

        (input_dir / "EP1.ass").write_text("content")
        (shift_dir / "EP1_shift.txt").write_text("0.0 100.0 -0.5\n")

        result = runner.invoke(cli, [
            "apply-batch",
            "--input-dir", str(input_dir),
            "--shift-dir", str(shift_dir),
            "--output-dir", str(out_dir),
            "--workers", "1",
        ])

        assert "1 file pairs" in result.output or "Found 1" in result.output


# ---------------------------------------------------------------------------
# transcode subcommand
# ---------------------------------------------------------------------------

class TestTranscodeCommand:
    def test_transcode_without_module(self, runner, tmp_path):
        """transcode should fail gracefully when Transcoder is unavailable or interface mismatches."""
        inp = tmp_path / "in.m4a"
        out = tmp_path / "out.wav"
        inp.write_text("")

        result = runner.invoke(cli, [
            "transcode", "--input", str(inp), "--output", str(out)
        ])

        assert result.exit_code == 1
        assert "not available" in result.output or "mismatch" in result.output or "Error" in result.output


# ---------------------------------------------------------------------------
# Integration: calc-batch with mapping
# ---------------------------------------------------------------------------

class TestCalcBatchWithMapping:
    def test_split_episode_mapping(self, runner, tmp_path):
        """calc-batch should detect split episodes from mapping."""
        src_dir = tmp_path / "src"
        dst_dir = tmp_path / "dst"
        out_dir = tmp_path / "out"
        src_dir.mkdir()
        dst_dir.mkdir()

        (src_dir / "EP1-test.mp3").write_text("")
        (src_dir / "EP2-test.mp3").write_text("")
        (dst_dir / "EP1-test.m4a").write_text("")

        mapping = {"1": [1, 2]}
        map_path = tmp_path / "map.json"
        map_path.write_text(json.dumps(mapping))

        result = runner.invoke(cli, [
            "calc-batch",
            "--src-dir", str(src_dir),
            "--dst-dir", str(dst_dir),
            "--mapping", str(map_path),
            "--output-dir", str(out_dir),
            "--workers", "1",
        ])

        assert "Split episodes: 1" in result.output
