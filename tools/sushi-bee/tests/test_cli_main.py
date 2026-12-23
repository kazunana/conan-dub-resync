"""Comprehensive tests for sushibee.cli.main."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

import sushibee.cli.main as cli_mod
from sushibee.cli.main import cli
from sushibee.core.batch_processor import TaskResult, TaskStatus
from sushibee.core.shift_applier import ApplyResult
from sushibee.models.shift_result import ShiftResult

FFMPEG_AVAILABLE = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


@pytest.fixture
def runner():
    return CliRunner()


def _generate_sine_audio(path, duration=1.0, freq=440):
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={duration}",
            "-ac", "1", "-ar", "44100", str(path),
        ],
        check=True,
        capture_output=True,
    )


# ---------------------------------------------------------------------------
# CLI structure & version
# ---------------------------------------------------------------------------

class TestCLIStructure:
    def test_help(self, runner):
        result = runner.invoke(cli, ["--help"])
        assert result.exit_code == 0
        assert "sushi-bee" in result.output
        for cmd in ("calc", "calc-batch", "apply", "apply-batch", "transcode", "mapping"):
            assert cmd in result.output

    def test_version_matches_pyproject(self, runner):
        result = runner.invoke(cli, ["--version"])
        assert result.exit_code == 0
        assert "0.2.0" in result.output

    @pytest.mark.parametrize(
        "subcmd", ["calc", "calc-batch", "apply", "apply-batch", "transcode", "mapping"]
    )
    def test_subcommand_help(self, runner, subcmd):
        result = runner.invoke(cli, [subcmd, "--help"])
        assert result.exit_code == 0


# ---------------------------------------------------------------------------
# mapping subcommand
# ---------------------------------------------------------------------------

class TestMappingCommand:
    def test_validate_valid(self, runner, tmp_path):
        mapping = {"1": [1], "2": [2, 3]}
        path = tmp_path / "map.json"
        path.write_text(json.dumps(mapping), encoding="utf-8")

        result = runner.invoke(cli, ["mapping", "--validate", str(path)])

        assert result.exit_code == 0
        assert "Valid" in result.output
        assert "Split episodes: 1" in result.output

    def test_validate_with_warnings(self, runner, tmp_path):
        mapping = {"1": []}
        path = tmp_path / "map.json"
        path.write_text(json.dumps(mapping), encoding="utf-8")

        result = runner.invoke(cli, ["mapping", "--validate", str(path)])

        assert result.exit_code == 1
        assert "warning" in result.output.lower()

    def test_validate_missing_file_clean_error(self, runner, tmp_path):
        result = runner.invoke(cli, ["mapping", "--validate", str(tmp_path / "missing.json")])
        assert result.exit_code == 1
        assert "not found" in result.output.lower()

    def test_validate_corrupt_json_clean_error(self, runner, tmp_path):
        bad = tmp_path / "bad.json"
        bad.write_text("{not valid json", encoding="utf-8")
        result = runner.invoke(cli, ["mapping", "--validate", str(bad)])
        assert result.exit_code == 1
        assert "error" in result.output.lower()

    def test_validate_non_dict_json_clean_error(self, runner, tmp_path):
        bad = tmp_path / "list.json"
        bad.write_text("[1, 2, 3]", encoding="utf-8")
        result = runner.invoke(cli, ["mapping", "--validate", str(bad)])
        assert result.exit_code == 1
        assert "error" in result.output.lower()

    def test_reverse_to_file(self, runner, tmp_path):
        mapping = {"1": [1], "2": [2, 3]}
        in_path = tmp_path / "a_to_b.json"
        out_path = tmp_path / "nested" / "b_to_a.json"
        in_path.write_text(json.dumps(mapping), encoding="utf-8")

        result = runner.invoke(cli, [
            "mapping", "--reverse", str(in_path), "--output", str(out_path)
        ])

        assert result.exit_code == 0
        assert out_path.is_file()
        assert out_path.read_text(encoding="utf-8").endswith("\n")

        reversed_map = json.loads(out_path.read_text(encoding="utf-8"))
        assert reversed_map["1"] == ["1"]
        assert reversed_map["2"] == ["2"]
        assert reversed_map["3"] == ["2"]

    def test_reverse_to_stdout(self, runner, tmp_path):
        mapping = {"1": [1]}
        in_path = tmp_path / "map.json"
        in_path.write_text(json.dumps(mapping), encoding="utf-8")

        result = runner.invoke(cli, ["mapping", "--reverse", str(in_path)])

        assert result.exit_code == 0
        assert '"1"' in result.output

    def test_reverse_missing_file_clean_error(self, runner, tmp_path):
        result = runner.invoke(cli, ["mapping", "--reverse", str(tmp_path / "nope.json")])
        assert result.exit_code == 1
        assert "not found" in result.output.lower()

    def test_validate_and_reverse_mutually_exclusive(self, runner, tmp_path):
        path = tmp_path / "map.json"
        path.write_text('{"1": [1]}', encoding="utf-8")
        result = runner.invoke(cli, ["mapping", "--validate", str(path), "--reverse", str(path)])
        assert result.exit_code == 1
        assert "both" in result.output.lower()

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
        src.write_text("", encoding="utf-8")
        dst.write_text("", encoding="utf-8")

        monkeypatch.setattr(cli_mod, "ShiftCalculator", None)

        result = runner.invoke(cli, [
            "calc", "--src", str(src), "--dst", str(dst), "--output", str(out)
        ])

        assert result.exit_code == 1
        assert "not available" in result.output

    def test_calc_without_transcoder(self, runner, tmp_path, monkeypatch):
        """calc must honor module-level Transcoder=None instead of shadowing it."""
        src = tmp_path / "A.mp3"
        dst = tmp_path / "B.m4a"
        out = tmp_path / "shift.txt"
        src.write_text("", encoding="utf-8")
        dst.write_text("", encoding="utf-8")

        monkeypatch.setattr(cli_mod, "Transcoder", None)

        result = runner.invoke(cli, [
            "calc", "--src", str(src), "--dst", str(dst), "--output", str(out)
        ])

        assert result.exit_code == 1
        assert "Transcoder" in result.output

    def test_calc_rejects_below_12000_sample_rate(self, runner, tmp_path):
        """calc must reject --sample-rate < 12000 to prevent cv2.matchTemplate crash."""
        src = tmp_path / "A.mp3"
        dst = tmp_path / "B.m4a"
        out = tmp_path / "shift.txt"
        src.write_text("", encoding="utf-8")
        dst.write_text("", encoding="utf-8")

        result = runner.invoke(cli, [
            "calc", "--src", str(src), "--dst", str(dst), "--output", str(out),
            "--sample-rate", "8000",
        ])
        assert result.exit_code != 0

    def test_calc_rejects_invalid_numeric_params(self, runner, tmp_path):
        src = tmp_path / "A.mp3"
        dst = tmp_path / "B.m4a"
        out = tmp_path / "shift.txt"
        src.write_text("", encoding="utf-8")
        dst.write_text("", encoding="utf-8")

        for extra in (
            ["--probe-interval", "0"],
            ["--probe-interval", "-0.5"],
            ["--window", "0"],
            ["--max-window", "0"],
            ["--timeout", "0"],
            ["--window", "60", "--max-window", "30"],
        ):
            r = runner.invoke(cli, [
                "calc", "--src", str(src), "--dst", str(dst), "--output", str(out), *extra
            ])
            assert r.exit_code != 0, f"Expected failure for {extra}, got {r.output}"

    def test_calc_missing_input_files(self, runner, tmp_path):
        out = tmp_path / "shift.txt"
        r = runner.invoke(cli, [
            "calc", "--src", str(tmp_path / "no_a.mp3"), "--dst", str(tmp_path / "no_b.m4a"),
            "--output", str(out),
        ])
        assert r.exit_code == 1
        assert "not found" in r.output.lower()

    def test_calc_single_and_ep0_forwarding(self, runner, tmp_path, monkeypatch):
        """Verify param forwarding, no Transcoder shadowing, and EP0 preservation."""
        src = tmp_path / "名侦探 柯南" / "EP0-序章.mp3"
        dst = tmp_path / "名侦探 柯南" / "EP0-网飞.m4a"
        out = tmp_path / "输出" / "EP0_shift.txt"
        src.parent.mkdir(parents=True)
        src.write_bytes(b"fake")
        dst.write_bytes(b"fake")

        recorded = {}

        class DummyTranscoder:
            def __init__(self, cache_dir, sample_rate=12000, channels=1):
                recorded["transcoder_init"] = (sample_rate, channels)
                self.cache_dir = cache_dir

            def transcode(self, path, output_path=None):
                wav = os.path.join(self.cache_dir, os.path.basename(path) + ".wav")
                with open(wav, "wb") as f:
                    f.write(b"RIFF")
                return SimpleNamespace(wav_path=wav, duration=120.5)

        class DummyCalculator:
            def __init__(self, config):
                recorded["sushi_config"] = config

            def calculate(self, src_wav, dst_wav, work_dir, src_duration=None, dst_duration=None, episode=None):
                recorded["calc_call"] = (src_duration, dst_duration, episode)
                return ShiftResult(
                    segments=[(0.0, 120.5, -1.25)],
                    source_duration=120.5,
                    dest_duration=119.25,
                    valid_count=200,
                    total_count=240,
                    episode=episode,
                )

        monkeypatch.setattr(cli_mod, "Transcoder", DummyTranscoder)
        monkeypatch.setattr(cli_mod, "ShiftCalculator", DummyCalculator)
        monkeypatch.setattr(cli_mod, "probe_duration", lambda p: 120.5)

        result = runner.invoke(cli, [
            "calc",
            "--src", str(src),
            "--dst", str(dst),
            "--output", str(out),
            "--sample-rate", "16000",
            "--channels", "stereo",
            "--probe-interval", "0.25",
            "--window", "20",
            "--max-window", "45",
            "--timeout", "300",
        ])

        assert result.exit_code == 0, result.output
        assert recorded["transcoder_init"] == (16000, 2)
        assert recorded["sushi_config"].probe_interval == 0.25
        assert recorded["sushi_config"].window == 20
        assert recorded["sushi_config"].max_window == 45
        assert recorded["sushi_config"].timeout == 300
        assert recorded["calc_call"][2] == "EP0"

        text = out.read_text(encoding="utf-8")
        assert "# EP0 shift values" in text
        assert "0.000 120.500 -1.250" in text

    def test_calc_split_episode_repeatable_src(self, runner, tmp_path, monkeypatch):
        """Repeatable --src should invoke Transcoder.transcode_pair for split episodes."""
        src1 = tmp_path / "11-part1.mp3"
        src2 = tmp_path / "12-part2.mp3"
        dst = tmp_path / "11.m4a"
        out = tmp_path / "EP11_shift.txt"
        for p in (src1, src2, dst):
            p.write_bytes(b"fake")

        recorded = {}

        class DummyTranscoder:
            def __init__(self, cache_dir, sample_rate=12000, channels=1):
                self.cache_dir = cache_dir

            def transcode_pair(self, a_paths, b_path, work_dir=None):
                recorded["a_paths"] = list(a_paths)
                recorded["b_path"] = b_path
                a_wav = os.path.join(self.cache_dir, "a.wav")
                b_wav = os.path.join(self.cache_dir, "b.wav")
                open(a_wav, "wb").write(b"RIFF")
                open(b_wav, "wb").write(b"RIFF")
                return (
                    SimpleNamespace(wav_path=a_wav, duration=2800.0),
                    SimpleNamespace(wav_path=b_wav, duration=2795.0),
                )

        class DummyCalculator:
            def __init__(self, config):
                pass

            def calculate(self, **kwargs):
                return ShiftResult(
                    segments=[(0.0, 2800.0, -5.0)],
                    source_duration=2800.0,
                    dest_duration=2795.0,
                    valid_count=100,
                    total_count=100,
                )

        monkeypatch.setattr(cli_mod, "Transcoder", DummyTranscoder)
        monkeypatch.setattr(cli_mod, "ShiftCalculator", DummyCalculator)
        monkeypatch.setattr(cli_mod, "probe_duration", lambda p: 2800.0)

        result = runner.invoke(cli, [
            "calc", "--src", str(src1), "--src", str(src2),
            "--dst", str(dst), "--output", str(out),
        ])

        assert result.exit_code == 0, result.output
        assert recorded["a_paths"] == [str(src1), str(src2)]
        assert recorded["b_path"] == str(dst)
        assert out.is_file()


# ---------------------------------------------------------------------------
# calc-batch subcommand
# ---------------------------------------------------------------------------

class TestCalcBatchCommand:
    def test_calc_batch_no_pairs(self, runner, tmp_path):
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

    def test_calc_batch_missing_dirs_and_bad_mapping(self, runner, tmp_path):
        src_dir = tmp_path / "src"
        dst_dir = tmp_path / "dst"
        out_dir = tmp_path / "out"
        src_dir.mkdir()

        # Missing dst_dir
        r1 = runner.invoke(cli, [
            "calc-batch", "--src-dir", str(src_dir), "--dst-dir", str(dst_dir),
            "--output-dir", str(out_dir),
        ])
        assert r1.exit_code == 1
        assert "not found" in r1.output.lower()

        dst_dir.mkdir()
        # Missing mapping file
        r2 = runner.invoke(cli, [
            "calc-batch", "--src-dir", str(src_dir), "--dst-dir", str(dst_dir),
            "--mapping", str(tmp_path / "nope.json"), "--output-dir", str(out_dir),
        ])
        assert r2.exit_code == 1

        # Corrupt mapping file
        bad_map = tmp_path / "bad.json"
        bad_map.write_text("{corrupt", encoding="utf-8")
        r3 = runner.invoke(cli, [
            "calc-batch", "--src-dir", str(src_dir), "--dst-dir", str(dst_dir),
            "--mapping", str(bad_map), "--output-dir", str(out_dir),
        ])
        assert r3.exit_code == 1

    def test_calc_batch_rejects_invalid_params(self, runner, tmp_path):
        src_dir = tmp_path / "src"
        dst_dir = tmp_path / "dst"
        out_dir = tmp_path / "out"
        src_dir.mkdir()
        dst_dir.mkdir()

        for extra in (
            ["--sample-rate", "8000"],
            ["--probe-interval", "0"],
            ["--window", "60", "--max-window", "30"],
            ["--timeout", "0"],
        ):
            r = runner.invoke(cli, [
                "calc-batch", "--src-dir", str(src_dir), "--dst-dir", str(dst_dir),
                "--output-dir", str(out_dir), *extra,
            ])
            assert r.exit_code != 0

    def test_calc_batch_with_mocked_processor(self, runner, tmp_path, monkeypatch):
        src_dir = tmp_path / "src"
        dst_dir = tmp_path / "dst"
        out_dir = tmp_path / "out"
        src_dir.mkdir()
        dst_dir.mkdir()

        (src_dir / "EP1-test.mp3").write_bytes(b"")
        (dst_dir / "EP1-test.m4a").write_bytes(b"")

        captured = {}

        class DummyProcessor:
            def __init__(self, config, progress_callback=None):
                captured["config"] = config

            def calc_batch(self, pairs, output_dir):
                captured["pairs"] = pairs
                return [TaskResult(episode=1, status=TaskStatus.SUCCESS, message="OK")]

        monkeypatch.setattr(cli_mod, "BatchProcessor", DummyProcessor)

        result = runner.invoke(cli, [
            "calc-batch",
            "--src-dir", str(src_dir),
            "--dst-dir", str(dst_dir),
            "--output-dir", str(out_dir),
            "--workers", "2",
            "--retries", "0",
            "--sample-rate", "16000",
            "--channels", "stereo",
            "--timeout", "600",
        ])

        assert result.exit_code == 0, result.output
        assert "Found 1 file pairs" in result.output
        assert captured["config"].sample_rate == 16000
        assert captured["config"].channels == "stereo"
        assert captured["config"].timeout == 600
        assert len(captured["pairs"]) == 1

    def test_calc_batch_exits_nonzero_on_task_failure(self, runner, tmp_path, monkeypatch):
        src_dir = tmp_path / "src"
        dst_dir = tmp_path / "dst"
        out_dir = tmp_path / "out"
        src_dir.mkdir()
        dst_dir.mkdir()
        (src_dir / "EP1-test.mp3").write_bytes(b"")
        (dst_dir / "EP1-test.m4a").write_bytes(b"")

        class FailProcessor:
            def __init__(self, config, progress_callback=None):
                pass

            def calc_batch(self, pairs, output_dir):
                return [TaskResult(episode=1, status=TaskStatus.FAILED, message="boom")]

        monkeypatch.setattr(cli_mod, "BatchProcessor", FailProcessor)

        result = runner.invoke(cli, [
            "calc-batch", "--src-dir", str(src_dir), "--dst-dir", str(dst_dir),
            "--output-dir", str(out_dir), "--retries", "0",
        ])
        assert result.exit_code == 1
        assert "boom" in result.output


# ---------------------------------------------------------------------------
# apply subcommand
# ---------------------------------------------------------------------------

class TestApplyCommand:
    def test_apply_without_shift_applier(self, runner, tmp_path, monkeypatch):
        inp = tmp_path / "sub.ass"
        shift = tmp_path / "shift.txt"
        out = tmp_path / "out.ass"
        inp.write_text("fake ass", encoding="utf-8")
        shift.write_text("0.000 100.000 -0.500\n", encoding="utf-8")

        monkeypatch.setattr(cli_mod, "apply_shift", None)

        result = runner.invoke(cli, [
            "apply", "--input", str(inp), "--shift", str(shift), "--output", str(out)
        ])

        assert result.exit_code == 1
        assert "not available" in result.output

    def test_apply_missing_files_clean_error(self, runner, tmp_path):
        shift = tmp_path / "shift.txt"
        out = tmp_path / "out.ass"

        # Missing shift file
        r1 = runner.invoke(cli, [
            "apply", "--input", str(tmp_path / "sub.ass"),
            "--shift", str(shift), "--output", str(out),
        ])
        assert r1.exit_code == 1
        assert "not found" in r1.output.lower()

        shift.write_text("0.0 100.0 1.0\n", encoding="utf-8")
        # Missing input file
        r2 = runner.invoke(cli, [
            "apply", "--input", str(tmp_path / "sub.ass"),
            "--shift", str(shift), "--output", str(out),
        ])
        assert r2.exit_code == 1
        assert "not found" in r2.output.lower()

    def test_apply_empty_shift_file(self, runner, tmp_path):
        inp = tmp_path / "sub.ass"
        shift = tmp_path / "shift.txt"
        out = tmp_path / "out.ass"
        inp.write_text("fake ass", encoding="utf-8")
        shift.write_text("# only comments\n", encoding="utf-8")

        result = runner.invoke(cli, [
            "apply", "--input", str(inp), "--shift", str(shift), "--output", str(out)
        ])

        assert result.exit_code == 1
        assert "No segments" in result.output

    def test_apply_rejects_bad_bitrate_target_duration_sample_rate(self, runner, tmp_path):
        inp = tmp_path / "a.mp3"
        shift = tmp_path / "s.txt"
        out = tmp_path / "out.m4a"
        inp.write_bytes(b"")
        shift.write_text("0.0 10.0 0.0\n", encoding="utf-8")

        for extra in (
            ["--bitrate", "invalid"],
            ["--target-duration", "0"],
            ["--target-duration", "-5"],
            ["--sample-rate", "8000"],
        ):
            r = runner.invoke(cli, [
                "apply", "--input", str(inp), "--shift", str(shift),
                "--output", str(out), *extra,
            ])
            assert r.exit_code != 0, f"Expected failure for {extra}"

    def test_apply_time_offset_passthrough(self, runner, tmp_path):
        """apply --time-offset must forward time_offset to apply_shift."""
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
        assert script.events[0].start == pytest.approx(132.5, abs=0.01)
        assert script.events[0].end == pytest.approx(137.5, abs=0.01)

    def test_apply_audio_forwards_all_options_and_split_inputs(self, runner, tmp_path, monkeypatch):
        p1 = tmp_path / "A11.mp3"
        p2 = tmp_path / "A12.mp3"
        shift = tmp_path / "EP11_shift.txt"
        out = tmp_path / "EP11.m4a"
        p1.write_bytes(b"")
        p2.write_bytes(b"")
        shift.write_text("0.0 100.0 -1.0\n", encoding="utf-8")

        captured = {}

        def fake_apply_shift(
            input_path,
            shift_file,
            output_path,
            time_offset=0.0,
            target_duration=None,
            sample_rate=None,
            channels=None,
            audio_bitrate="192k",
            file_type=None,
        ):
            captured.update({
                "input_path": input_path,
                "shift_file": shift_file,
                "output_path": output_path,
                "time_offset": time_offset,
                "target_duration": target_duration,
                "sample_rate": sample_rate,
                "channels": channels,
                "audio_bitrate": audio_bitrate,
                "file_type": file_type,
            })
            return ApplyResult(
                success=True,
                input_path=str(input_path),
                output_path=output_path,
                shift_file=shift_file,
                num_segments=1,
                message="OK",
            )

        monkeypatch.setattr(cli_mod, "apply_shift", fake_apply_shift)

        result = runner.invoke(cli, [
            "apply",
            "--input", str(p1),
            "--input", str(p2),
            "--shift", str(shift),
            "--output", str(out),
            "--target-duration", "1496.5",
            "--sample-rate", "48000",
            "--channels", "stereo",
            "--bitrate", "256k",
        ])

        assert result.exit_code == 0, result.output
        assert captured["input_path"] == [str(p1), str(p2)]
        assert captured["target_duration"] == pytest.approx(1496.5)
        assert captured["sample_rate"] == 48000
        assert captured["channels"] == 2
        assert captured["audio_bitrate"] == "256k"
        assert captured["file_type"] == "audio"

    def test_apply_rejects_multiple_non_audio_inputs(self, runner, tmp_path):
        p1 = tmp_path / "1.ass"
        p2 = tmp_path / "2.ass"
        shift = tmp_path / "s.txt"
        out = tmp_path / "out.ass"
        p1.write_text("", encoding="utf-8")
        p2.write_text("", encoding="utf-8")
        shift.write_text("0.0 10.0 0.0\n", encoding="utf-8")

        result = runner.invoke(cli, [
            "apply", "--input", str(p1), "--input", str(p2),
            "--shift", str(shift), "--output", str(out),
        ])
        assert result.exit_code == 1
        assert "only supported for audio" in result.output.lower()

    def test_apply_catches_conflicting_type_when_core_lacks_file_type(self, runner, tmp_path, monkeypatch):
        inp = tmp_path / "sub.ass"
        shift = tmp_path / "s.txt"
        out = tmp_path / "out.m4a"
        inp.write_text("", encoding="utf-8")
        shift.write_text("0.0 10.0 0.0\n", encoding="utf-8")

        # Legacy signature without explicit file_type param (and no **kwargs)
        def legacy_strict(input_path, shift_file, output_path, time_offset=0.0):
            raise AssertionError("Should not be called")

        monkeypatch.setattr(cli_mod, "apply_shift", legacy_strict)

        result = runner.invoke(cli, [
            "apply", "--input", str(inp), "--shift", str(shift),
            "--output", str(out), "--type", "audio",
        ])
        assert result.exit_code == 1
        assert "conflicts" in result.output.lower()


# ---------------------------------------------------------------------------
# apply-batch subcommand
# ---------------------------------------------------------------------------

class TestApplyBatchCommand:
    def test_apply_batch_no_pairs(self, runner, tmp_path):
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

    def test_apply_batch_missing_dirs(self, runner, tmp_path):
        result = runner.invoke(cli, [
            "apply-batch",
            "--input-dir", str(tmp_path / "missing_in"),
            "--shift-dir", str(tmp_path / "missing_sh"),
            "--output-dir", str(tmp_path / "out"),
        ])
        assert result.exit_code == 1
        assert "not found" in result.output.lower()

    def test_apply_batch_real_ass_shift(self, runner, tmp_path):
        input_dir = tmp_path / "input"
        shift_dir = tmp_path / "shifts"
        out_dir = tmp_path / "out"
        input_dir.mkdir()
        shift_dir.mkdir()

        (input_dir / "EP1.ass").write_text(
            "[Script Info]\nTitle: Test\n\n"
            "[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            "Dialogue: 0,0:00:10.00,0:00:12.00,Default,,0,0,0,,Hello\n",
            encoding="utf-8-sig",
        )
        (shift_dir / "EP1_shift.txt").write_text("0.0 100.0 -1.5\n", encoding="utf-8")

        result = runner.invoke(cli, [
            "apply-batch",
            "--input-dir", str(input_dir),
            "--shift-dir", str(shift_dir),
            "--output-dir", str(out_dir),
            "--workers", "1",
            "--retries", "0",
        ])

        assert result.exit_code == 0, result.output
        assert "Found 1 file pairs" in result.output
        out_file = out_dir / "EP1.ass"
        assert out_file.is_file()
        assert "0:00:08.50,0:00:10.50" in out_file.read_text(encoding="utf-8-sig")

    def test_apply_batch_video_type_finds_video_files(self, runner, tmp_path, monkeypatch):
        input_dir = tmp_path / "videos"
        shift_dir = tmp_path / "shifts"
        out_dir = tmp_path / "out"
        input_dir.mkdir()
        shift_dir.mkdir()

        (input_dir / "EP1.mkv").write_bytes(b"")
        (shift_dir / "EP1_shift.txt").write_text("0.0 100.0 0.5\n", encoding="utf-8")

        captured = {}

        class DummyProcessor:
            def __init__(self, config, progress_callback=None):
                captured["config"] = config

            def apply_batch(self, pairs, output_dir, file_type):
                captured["pairs"] = pairs
                captured["file_type"] = file_type
                return [TaskResult(episode="EP1", status=TaskStatus.SUCCESS, message="OK")]

        monkeypatch.setattr(cli_mod, "BatchProcessor", DummyProcessor)

        result = runner.invoke(cli, [
            "apply-batch",
            "--input-dir", str(input_dir),
            "--shift-dir", str(shift_dir),
            "--output-dir", str(out_dir),
            "--type", "video",
        ])

        assert result.exit_code == 0, result.output
        assert len(captured["pairs"]) == 1
        assert captured["pairs"][0][0].endswith("EP1.mkv")
        assert captured["file_type"] == "video"


# ---------------------------------------------------------------------------
# transcode subcommand
# ---------------------------------------------------------------------------

class TestTranscodeCommand:
    def test_transcode_without_module(self, runner, tmp_path, monkeypatch):
        inp = tmp_path / "in.m4a"
        out = tmp_path / "out.wav"
        inp.write_bytes(b"")
        monkeypatch.setattr(cli_mod, "Transcoder", None)

        result = runner.invoke(cli, [
            "transcode", "--input", str(inp), "--output", str(out)
        ])

        assert result.exit_code == 1
        assert "not available" in result.output

    def test_transcode_missing_input(self, runner, tmp_path):
        result = runner.invoke(cli, [
            "transcode", "--input", str(tmp_path / "missing.m4a"),
            "--output", str(tmp_path / "out.wav"),
        ])
        assert result.exit_code == 1
        assert "not found" in result.output.lower()

    def test_transcode_rejects_below_12000_sample_rate(self, runner, tmp_path):
        inp = tmp_path / "in.m4a"
        inp.write_bytes(b"")
        result = runner.invoke(cli, [
            "transcode", "--input", str(inp), "--output", str(tmp_path / "out.wav"),
            "--sample-rate", "8000",
        ])
        assert result.exit_code != 0

    def test_transcode_cleans_up_temp_dir_and_prints_done_once(self, runner, tmp_path, monkeypatch):
        """Regression test: transcode must not leak mkdtemp cache_dir or print Done twice."""
        inp = tmp_path / "in.m4a"
        out = tmp_path / "nested" / "dir" / "out.wav"
        inp.write_bytes(b"fake")

        seen_cache_dirs = []

        class SpyTranscoder:
            def __init__(self, cache_dir, sample_rate=12000, channels=1):
                seen_cache_dirs.append(cache_dir)
                assert os.path.isdir(cache_dir)
                assert sample_rate == 16000
                assert channels == 2

            def transcode(self, source_path, output_path=None):
                with open(output_path, "wb") as f:
                    f.write(b"RIFF")
                return SimpleNamespace(wav_path=output_path, duration=3.5)

        monkeypatch.setattr(cli_mod, "Transcoder", SpyTranscoder)

        result = runner.invoke(cli, [
            "transcode", "--input", str(inp), "--output", str(out),
            "--sample-rate", "16000", "--channels", "stereo",
        ])

        assert result.exit_code == 0, result.output
        assert len(seen_cache_dirs) == 1
        assert not os.path.exists(seen_cache_dirs[0]), "Leaked temp cache_dir!"
        assert result.output.count("Done:") == 1
        assert out.is_file()

    @pytest.mark.skipif(not FFMPEG_AVAILABLE, reason="ffmpeg/ffprobe not available")
    def test_transcode_real_ffmpeg_cjk_path(self, runner, tmp_path):
        inp = tmp_path / "中文 目录" / "名侦探 柯南's.mp3"
        out = tmp_path / "输出 目录" / "转码.wav"
        inp.parent.mkdir(parents=True)
        _generate_sine_audio(inp, duration=1.0)

        result = runner.invoke(cli, [
            "transcode", "--input", str(inp), "--output", str(out),
            "--sample-rate", "12000", "--channels", "mono",
        ])
        assert result.exit_code == 0, result.output
        assert out.is_file() and out.stat().st_size > 0
        assert result.output.count("Done:") == 1


# ---------------------------------------------------------------------------
# Integration: calc-batch with mapping
# ---------------------------------------------------------------------------

class TestCalcBatchWithMapping:
    def test_split_episode_mapping(self, runner, tmp_path, monkeypatch):
        """calc-batch should detect split episodes from mapping."""
        src_dir = tmp_path / "src"
        dst_dir = tmp_path / "dst"
        out_dir = tmp_path / "out"
        src_dir.mkdir()
        dst_dir.mkdir()

        (src_dir / "EP1-test.mp3").write_bytes(b"")
        (src_dir / "EP2-test.mp3").write_bytes(b"")
        (dst_dir / "EP1-test.m4a").write_bytes(b"")

        mapping = {"1": [1, 2]}
        map_path = tmp_path / "map.json"
        map_path.write_text(json.dumps(mapping), encoding="utf-8")

        class DummyProcessor:
            def __init__(self, config, progress_callback=None):
                pass

            def calc_batch(self, pairs, output_dir):
                assert len(pairs) == 1
                assert pairs[0].is_split is True
                assert len(pairs[0].src_files) == 2
                return [TaskResult(episode=1, status=TaskStatus.SUCCESS, message="OK")]

        monkeypatch.setattr(cli_mod, "BatchProcessor", DummyProcessor)

        result = runner.invoke(cli, [
            "calc-batch",
            "--src-dir", str(src_dir),
            "--dst-dir", str(dst_dir),
            "--mapping", str(map_path),
            "--output-dir", str(out_dir),
            "--workers", "1",
            "--retries", "0",
        ])

        assert result.exit_code == 0, result.output
        assert "Split episodes: 1" in result.output
