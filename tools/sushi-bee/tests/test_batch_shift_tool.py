"""Tests for tools/batch_shift.py (hardening, split episodes, CJK paths, CLI)."""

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
    os.path.join(os.path.dirname(__file__), "..", "tools", "batch_shift.py")
)
_SPEC = importlib.util.spec_from_file_location("batch_shift_tool", _TOOL_PATH)
batch_shift_tool = importlib.util.module_from_spec(_SPEC)
assert _SPEC and _SPEC.loader
_SPEC.loader.exec_module(batch_shift_tool)


def _generate_audio(path, duration=1.0, freq=440):
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={duration}",
            "-ac", "1", "-ar", "44100", str(path),
        ],
        check=True,
        capture_output=True,
    )


class TestHelpersAndInvariants:
    def test_fmt_time_carry_rounding(self):
        """Regression: 59.996s must format as 0:01:00.00 (never 0:00:60.00)."""
        assert batch_shift_tool.fmt_time(59.996) == "0:01:00.00"
        assert batch_shift_tool.fmt_time(3599.996) == "1:00:00.00"
        assert batch_shift_tool.fmt_time(0.0) == "0:00:00.00"
        assert batch_shift_tool.fmt_time(-2.5) == "0:00:00.00"

    def test_find_sushi_script_bundled_and_env(self, tmp_path, monkeypatch):
        monkeypatch.delenv("SUSHIBEE_SUSHI_SCRIPT", raising=False)
        found = batch_shift_tool.find_sushi_script()
        assert found is not None
        assert os.path.isfile(found)
        assert os.path.basename(found) == "sushi.py"

        custom = tmp_path / "custom_sushi.py"
        custom.write_text("# dummy\n", encoding="utf-8")
        monkeypatch.setenv("SUSHIBEE_SUSHI_SCRIPT", str(custom))
        assert batch_shift_tool.find_sushi_script() == str(custom)

    def test_write_concat_list_escapes_quotes_and_cjk(self, tmp_path):
        list_path = tmp_path / "concat.txt"
        p1 = tmp_path / "名侦探's 柯南" / "part 1.wav"
        batch_shift_tool._write_concat_list(str(list_path), [str(p1)])
        content = list_path.read_text(encoding="utf-8")
        assert r"'\''" in content
        assert "名侦探" in content
        assert os.path.isabs(str(p1))

    def test_parse_sushi_log_large_shifts_and_broken_spans(self, tmp_path):
        """Regression: must accept |shift| > 10s (up to max_valid_shift) and exclude broken spans."""
        log = tmp_path / "sushi.log"
        lines = [
            "WARNING: Events from 0:00:00.00 to 0:00:20.00 will most likely be broken!",
        ]
        # Broken span points (should be excluded)
        for i in range(10):
            lines.append(f"0:00:{i:02d}.00-0:00:{i+1:02d}.00: shift: 0.000000, diff: 0.900000")
        # Valid points with -25.5s shift (> 10s!)
        for i in range(30, 50):
            lines.append(f"0:00:{i:02d}.00-0:00:{i+1:02d}.00: shift: -25.500000, diff: 0.050000")
        # Outlier > 65s
        lines.append("0:01:00.00-0:01:01.00: shift: -120.000000, diff: 0.010000")
        log.write_text("\n".join(lines) + "\n", encoding="utf-8")

        dense, valid = batch_shift_tool.parse_sushi_log(str(log))
        assert len(dense) == 31
        assert len(valid) == 20
        assert all(pytest.approx(-25.5) == s[1] for s in valid)

    def test_extract_segments_multi_and_empty_fallback(self):
        assert batch_shift_tool.extract_segments([], total_duration=420.0) == [(0.0, 420.0, 0.0)]

        pts = (
            [(float(t), -1.0, 0.05) for t in range(5, 25)]
            + [(float(t), +3.5, 0.05) for t in range(25, 45)]
        )
        segs = batch_shift_tool.extract_segments(pts, min_seg_duration=5.0)
        assert segs[0][0] == 0.0
        assert segs[0][2] == pytest.approx(-1.0)
        assert segs[-1][2] == pytest.approx(3.5)

    def test_ffmpeg_raises_on_nonzero_exit(self, monkeypatch):
        """Regression: ffmpeg() must never silently swallow non-zero return codes."""
        def fake_run(*args, **kwargs):
            return subprocess.CompletedProcess(args[0], 1, stdout="", stderr="invalid input file")

        monkeypatch.setattr(batch_shift_tool.subprocess, "run", fake_run)
        with pytest.raises(RuntimeError, match="ffmpeg failed"):
            batch_shift_tool.ffmpeg(["-i", "bad.mp3", "out.wav"])

    def test_ffprobe_handles_na_gracefully(self, tmp_path, monkeypatch):
        dummy = tmp_path / "a.wav"
        dummy.write_bytes(b"RIFF")

        calls = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            assert kwargs.get("timeout") is not None
            return subprocess.CompletedProcess(cmd, 0, stdout="N/A\n", stderr="")

        monkeypatch.setattr(batch_shift_tool.subprocess, "run", fake_run)
        assert batch_shift_tool.ffprobe(str(dummy)) == 0.0
        assert len(calls) == 2  # format duration + stream duration fallback

    def test_ffprobe_fallback_timeout_raises_runtime_error(self, tmp_path, monkeypatch):
        """Regression: timeout on stream=duration fallback must raise RuntimeError, not TimeoutExpired."""
        dummy = tmp_path / "a.wav"
        dummy.write_bytes(b"RIFF")

        call_idx = {"n": 0}

        def fake_run(cmd, **kwargs):
            call_idx["n"] += 1
            if call_idx["n"] == 1:
                return subprocess.CompletedProcess(cmd, 0, stdout="N/A\n", stderr="")
            raise subprocess.TimeoutExpired(cmd=cmd, timeout=5)

        monkeypatch.setattr(batch_shift_tool.subprocess, "run", fake_run)
        with pytest.raises(RuntimeError, match="timed out"):
            batch_shift_tool.ffprobe(str(dummy), timeout=5)

    def test_process_episode_rejects_low_sample_rate(self, tmp_path):
        with pytest.raises(ValueError, match="12000"):
            batch_shift_tool.process_episode(1, str(tmp_path), sample_rate=8000)


class TestProcessEpisodeAndCLI:
    def test_help_subprocess(self):
        r = subprocess.run(
            [sys.executable, _TOOL_PATH, "--help"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert r.returncode == 0
        assert "--sample-rate" in r.stdout

    def test_cli_validation_errors(self, tmp_path):
        # Nonexistent base_dir -> exit 1 without creating directories
        missing_dir = tmp_path / "does_not_exist"
        assert batch_shift_tool.main([str(missing_dir), "1", "1"]) == 1
        assert not missing_dir.exists()
        # start_ep > end_ep
        assert batch_shift_tool.main([str(tmp_path), "10", "5"]) == 1
        # max_window < window
        assert batch_shift_tool.main([str(tmp_path), "1", "1", "--window", "60", "--max-window", "30"]) == 1
        # explicit missing mapping
        assert batch_shift_tool.main([str(tmp_path), "1", "1", "--mapping", str(tmp_path / "nope.json")]) == 1
        # sample rate < 12000 rejected by argparse (SystemExit(2))
        with pytest.raises(SystemExit) as exc:
            batch_shift_tool.main([str(tmp_path), "1", "1", "--sample-rate", "8000"])
        assert exc.value.code != 0

    def test_process_episode_fails_on_partial_split(self, tmp_path):
        """Missing part 12 in split mapping {11: [11, 12]} must fail, not proceed with part 11."""
        (tmp_path / "A日").mkdir()
        (tmp_path / "B日").mkdir()
        (tmp_path / "A日" / "11-part1.mp3").write_bytes(b"")
        (tmp_path / "B日" / "11.title.m4a").write_bytes(b"")

        segs, msg = batch_shift_tool.process_episode(11, str(tmp_path), mapping={11: [11, 12]})
        assert segs is None
        assert "12" in msg

    @pytest.mark.skipif(not FFMPEG_AVAILABLE, reason="ffmpeg/ffprobe not available")
    def test_process_episode_split_cjk_end_to_end_and_cleanup(self, tmp_path):
        """Real ffmpeg split-episode WAV concat + fake sushi.py verifying shift output & WAV cleanup."""
        proj = tmp_path / "项目 柯南's"
        a_dir = proj / "A日"
        b_dir = proj / "B日"
        a_dir.mkdir(parents=True)
        b_dir.mkdir(parents=True)

        _generate_audio(a_dir / "11-钢琴奏鸣曲'上.mp3", duration=1.5, freq=440)
        _generate_audio(a_dir / "12-钢琴奏鸣曲'下.mp3", duration=1.5, freq=660)
        _generate_audio(b_dir / "Detective Conan Remastered 11.m4a", duration=3.0, freq=440)

        # Fake sushi.py that verifies --sample-rate & WAV existence and prints verbose shifts
        fake_sushi = tmp_path / "fake_sushi.py"
        fake_sushi.write_text(
            "import argparse, os, sys\n"
            "p = argparse.ArgumentParser()\n"
            "p.add_argument('--src'); p.add_argument('--dst'); p.add_argument('--script')\n"
            "p.add_argument('-o'); p.add_argument('--sample-rate', type=int)\n"
            "p.add_argument('--max-ts-duration'); p.add_argument('--max-ts-distance')\n"
            "p.add_argument('--window'); p.add_argument('--max-window')\n"
            "p.add_argument('-v', action='store_true')\n"
            "a = p.parse_args()\n"
            "assert a.sample_rate == 16000, f'bad sr {a.sample_rate}'\n"
            "assert os.path.isfile(a.src) and os.path.getsize(a.src) > 0\n"
            "assert os.path.isfile(a.dst) and os.path.getsize(a.dst) > 0\n"
            "for i in range(0, 12):\n"
            "    sys.stderr.write(f'0:00:{i:02d}.00-0:00:{i+1:02d}.00: shift: -1.500000, diff: 0.020000\\n')\n",
            encoding="utf-8",
        )

        # Note: 偏移值/ does NOT exist yet — process_episode must auto-create it!
        segs, msg = batch_shift_tool.process_episode(
            11,
            str(proj),
            mapping={11: [11, 12]},
            sample_rate=16000,
            sushi_script=str(fake_sushi),
            python_executable=sys.executable,
        )
        assert segs is not None, msg
        assert segs[0][2] == pytest.approx(-1.5)

        shift_file = proj / "偏移值" / "EP11_shift.txt"
        assert shift_file.is_file()
        content = shift_file.read_text(encoding="utf-8")
        assert "# EP11 A日→B日 偏移值" in content
        assert "-1.500" in content

        # Verify all temporary WAVs were cleaned up
        mid_dir = proj / "中间产物" / "EP11"
        leftover_wavs = [f for f in os.listdir(mid_dir) if f.endswith(".wav")]
        assert leftover_wavs == []

    @pytest.mark.skipif(not FFMPEG_AVAILABLE, reason="ffmpeg/ffprobe not available")
    def test_process_episode_cleans_wavs_on_sushi_failure(self, tmp_path):
        """Temporary WAVs must be removed even when sushi.py exits non-zero."""
        a_dir = tmp_path / "A日"
        b_dir = tmp_path / "B日"
        a_dir.mkdir()
        b_dir.mkdir()
        _generate_audio(a_dir / "1-a.mp3", duration=1.0)
        _generate_audio(b_dir / "1.b.m4a", duration=1.0)

        failing_sushi = tmp_path / "fail_sushi.py"
        failing_sushi.write_text(
            "import sys; sys.stderr.write('boom error\\n'); sys.exit(2)\n",
            encoding="utf-8",
        )

        segs, msg = batch_shift_tool.process_episode(
            1,
            str(tmp_path),
            sushi_script=str(failing_sushi),
            python_executable=sys.executable,
        )
        assert segs is None
        assert "rc=2" in msg
        assert "boom error" in msg

        mid_dir = tmp_path / "中间产物" / "EP1"
        assert [f for f in os.listdir(mid_dir) if f.endswith(".wav")] == []
