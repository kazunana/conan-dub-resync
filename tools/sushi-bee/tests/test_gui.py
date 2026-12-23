"""
Tests for the sushibee GUI package.

Organized into two sections:
  1. Headless / pure-Python tests (ALWAYS executed, even when PyQt6 is absent):
       - Headless import safety & graceful missing-PyQt6 entrypoint behavior
       - Syntax / AST integrity checks across all sushibee/gui/*.py modules
       - Input validation (sample rate >= 12000 Hz redline, CJK paths, split
         episodes, in-place overwrite guards, parameter bounds)
       - Pure-Python worker orchestration (calc, calc-batch, apply, apply-batch,
         transcode temp-dir cleanup, mapping validate/reverse, cancellation,
         error isolation)
  2. Real PyQt6 widget/window/thread tests (guarded cleanly with
     ``pytest.importorskip("PyQt6")`` inside the Qt fixture so headless runs
     never fail collection or return exit code 5).
"""

from __future__ import annotations

import ast
import builtins
import json
import os
import subprocess
import sys
import tempfile
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from sushibee.gui import MISSING_PYQT6_MESSAGE, is_pyqt6_available, main as gui_main
from sushibee.gui.workers import (
    HAS_PYQT6,
    MIN_SAMPLE_RATE,
    VALID_SAMPLE_RATES,
    WorkerResult,
    normalize_channels,
    parse_input_paths,
    run_apply_batch_task,
    run_apply_task,
    run_calc_batch_task,
    run_calc_task,
    run_mapping_reverse,
    run_mapping_validate,
    run_transcode_task,
    validate_apply_batch_inputs,
    validate_apply_inputs,
    validate_calc_batch_inputs,
    validate_calc_inputs,
    validate_mapping_input,
    validate_sample_rate,
    validate_transcode_inputs,
)

GUI_PKG_DIR = Path(__file__).resolve().parent.parent / "sushibee" / "gui"


# ============================================================================
# SECTION 1: Headless / Pure-Python GUI Tests (always run without PyQt6)
# ============================================================================


class TestHeadlessBehavior:
    """Verify headless imports, syntax integrity, and missing-PyQt6 handling."""

    def test_headless_imports_do_not_require_pyqt6(self):
        import sushibee
        import sushibee.gui
        import sushibee.gui.workers

        assert callable(sushibee.gui.main)
        assert isinstance(is_pyqt6_available(), bool)
        assert MIN_SAMPLE_RATE == 12000
        assert all(sr >= 12000 for sr in VALID_SAMPLE_RATES)
        assert 8000 not in VALID_SAMPLE_RATES

    def test_worker_result_dataclass_defaults(self):
        r = WorkerResult(success=True, message="ok", data="test")
        assert r.success is True
        assert r.message == "ok"
        assert r.data == "test"
        assert r.error is None
        assert r.cancelled is False

        rc = WorkerResult(success=False, message="cancelled", cancelled=True)
        assert rc.cancelled is True

    def test_main_emits_helpful_message_when_pyqt6_missing(self, monkeypatch, capsys):
        real_import = builtins.__import__

        def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
            if name == "PyQt6" or name.startswith("PyQt6."):
                raise ModuleNotFoundError("No module named 'PyQt6'", name="PyQt6")
            return real_import(name, globals, locals, fromlist, level)

        monkeypatch.setattr(builtins, "__import__", fake_import)

        with pytest.raises(SystemExit) as exc_info:
            gui_main([])

        assert exc_info.value.code == 1
        captured = capsys.readouterr()
        assert "PyQt6" in captured.err
        assert "sushi-bee[gui]" in captured.err
        assert "Traceback" not in captured.err

    @pytest.mark.skipif(HAS_PYQT6, reason="Only applicable when PyQt6 is not installed")
    def test_cli_module_invocation_headless_graceful_exit(self):
        proc = subprocess.run(
            [sys.executable, "-m", "sushibee.gui"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert proc.returncode == 1
        assert "PyQt6" in proc.stderr
        assert "sushi-bee[gui]" in proc.stderr
        assert "Traceback" not in proc.stderr

    @pytest.mark.skipif(HAS_PYQT6, reason="Only applicable when PyQt6 is not installed")
    def test_headless_worker_stub_raises_clear_import_error(self):
        from sushibee.gui.workers import (
            ApplyBatchWorker,
            ApplyWorker,
            CalcBatchWorker,
            CalcWorker,
            TranscodeWorker,
        )

        for cls in (CalcWorker, CalcBatchWorker, ApplyWorker, ApplyBatchWorker, TranscodeWorker):
            with pytest.raises(ImportError, match="PyQt6"):
                cls()

    def test_all_gui_modules_parse_cleanly_and_obey_redlines(self):
        expected_files = [
            "__init__.py",
            "__main__.py",
            "main_window.py",
            "workers.py",
            "widgets.py",
            "styles.py",
        ]
        for fname in expected_files:
            src = (GUI_PKG_DIR / fname).read_text(encoding="utf-8")
            tree = ast.parse(src, filename=fname)
            assert tree is not None

        # Verify main_window enforces >=12000 sample rates and QThread lifecycle guards
        mw_src = (GUI_PKG_DIR / "main_window.py").read_text(encoding="utf-8")
        assert '"8000"' not in mw_src
        assert "def closeEvent(" in mw_src
        assert "deleteLater()" in mw_src
        assert "worker.finished.connect" in mw_src
        assert "self._worker.wait(" in mw_src


class TestInputValidation:
    """Verify input validation rules across all GUI tabs."""

    def test_validate_sample_rate(self):
        for ok_sr in (12000, 16000, 44100, 48000):
            assert validate_sample_rate(ok_sr) == ok_sr

        for bad_sr in (8000, 11999, 0, -12000, True, "12000"):
            with pytest.raises(ValueError):
                validate_sample_rate(bad_sr)

    def test_normalize_channels(self):
        assert normalize_channels("mono") == 1
        assert normalize_channels(1) == 1
        assert normalize_channels("stereo") == 2
        assert normalize_channels(2) == 2

        for bad in ("5.1", 0, 3, True, False, None):
            with pytest.raises(ValueError):
                normalize_channels(bad)  # type: ignore[arg-type]

    def test_parse_input_paths(self, tmp_path):
        assert parse_input_paths("") == []
        assert parse_input_paths("   ") == []
        assert parse_input_paths([" /a.mp3 ", "", "/b.mp3"]) == ["/a.mp3", "/b.mp3"]
        assert parse_input_paths("/a.mp3; /b.mp3") == ["/a.mp3", "/b.mp3"]

        # Preserve a real file whose name literally contains a semicolon
        semi_file = tmp_path / "柯南;第11集.mp3"
        semi_file.write_bytes(b"fake")
        assert parse_input_paths(str(semi_file)) == [str(semi_file)]

    def test_validate_calc_inputs(self, tmp_path):
        cjk_dir = tmp_path / "柯南 台配 样本"
        cjk_dir.mkdir()
        a1 = cjk_dir / "11-钢琴奏鸣曲(上).mp3"
        a2 = cjk_dir / "12-钢琴奏鸣曲(下).mp3"
        b1 = cjk_dir / "EP11_网飞.m4a"
        a1.write_bytes(b"a1")
        a2.write_bytes(b"a2")
        b1.write_bytes(b"b1")
        out = cjk_dir / "EP11_shift.txt"

        # Valid single and split-episode inputs (CJK paths with spaces)
        assert validate_calc_inputs(str(a1), str(b1), str(out)) == []
        assert validate_calc_inputs([str(a1), str(a2)], str(b1), str(out)) == []
        assert validate_calc_inputs(f"{a1}; {a2}", str(b1), str(out)) == []

        # Reject sample_rate < 12000
        errs = validate_calc_inputs(str(a1), str(b1), str(out), sample_rate=8000)
        assert any("12000" in e for e in errs)

        # Reject directory or trailing-slash output path, and in-place overwrite
        errs = validate_calc_inputs(str(cjk_dir), str(b1), str(cjk_dir))
        assert len(errs) >= 2
        errs_slash = validate_calc_inputs(str(a1), str(b1), str(tmp_path / "newdir") + os.sep)
        assert any("目录" in e for e in errs_slash)
        errs_inplace = validate_calc_inputs(str(a1), str(b1), str(a1))
        assert any("相同" in e for e in errs_inplace)

        # Reject bad probe_interval, window > max_window, timeout <= 0
        errs = validate_calc_inputs(
            str(a1), str(b1), str(out),
            probe_interval=0.0, window=90, max_window=60, timeout=0,
        )
        assert len(errs) == 3

    def test_validate_calc_batch_inputs(self, tmp_path):
        a_dir = tmp_path / "A日"
        b_dir = tmp_path / "B日"
        a_dir.mkdir()
        b_dir.mkdir()
        out_dir = tmp_path / "shifts"
        map_file = tmp_path / "b_to_a.json"
        map_file.write_text('{"1": [1]}', encoding="utf-8")

        assert validate_calc_batch_inputs(
            str(a_dir), str(b_dir), str(out_dir), mapping_path=str(map_file)
        ) == []

        # Reject missing mapping file & forbidden sample rate & out_dir being a file
        errs = validate_calc_batch_inputs(
            str(a_dir), str(b_dir), str(map_file),
            mapping_path=str(tmp_path / "missing.json"),
            sample_rate=8000,
            workers=16,
            retries=-1,
        )
        assert len(errs) >= 4

    def test_validate_apply_inputs(self, tmp_path):
        sub = tmp_path / "名侦探柯南_EP35.ass"
        aud1 = tmp_path / "A11_台配.mp3"
        aud2 = tmp_path / "A12_台配.mp3"
        shift = tmp_path / "EP11_shift.txt"
        out_sub = tmp_path / "EP34_aligned.ass"
        out_aud = tmp_path / "EP11_aligned.m4a"
        for p in (sub, aud1, aud2, shift):
            p.write_text("dummy", encoding="utf-8")

        # Valid single subtitle with split time_offset
        assert validate_apply_inputs(str(sub), str(shift), str(out_sub), time_offset=720.5) == []
        # Valid multi-part split audio with target_duration & bitrate
        assert validate_apply_inputs(
            [str(aud1), str(aud2)], str(shift), str(out_aud),
            target_duration=2890.5, audio_bitrate="256k",
        ) == []

        # Reject in-place overwrite (output == input)
        errs = validate_apply_inputs(str(sub), str(shift), str(sub))
        assert any("相同" in e for e in errs)

        # Reject multi-file non-audio (subtitles cannot be list-merged via apply_shift)
        errs = validate_apply_inputs([str(sub), str(aud1)], str(shift), str(out_aud))
        assert any("仅支持音频" in e for e in errs)

        # Reject non-positive target_duration and unsupported extension
        bad_file = tmp_path / "notes.xyz"
        bad_file.write_text("x", encoding="utf-8")
        errs = validate_apply_inputs(
            str(bad_file), str(shift), str(out_sub), target_duration=-5.0
        )
        assert len(errs) == 2

    def test_validate_apply_batch_inputs(self, tmp_path):
        in_dir = tmp_path / "in"
        sh_dir = tmp_path / "sh"
        in_dir.mkdir()
        sh_dir.mkdir()
        out_dir = tmp_path / "out"

        assert validate_apply_batch_inputs(str(in_dir), str(sh_dir), str(out_dir)) == []
        errs = validate_apply_batch_inputs(
            str(in_dir), str(sh_dir), str(out_dir),
            file_type="exe", mapping_path=str(tmp_path / "nope.json"),
        )
        assert len(errs) == 2

        # Reject batch in-place overwrite (output_dir == input_dir)
        errs_inplace = validate_apply_batch_inputs(str(in_dir), str(sh_dir), str(in_dir))
        assert any("相同" in e for e in errs_inplace)

    def test_validate_transcode_inputs(self, tmp_path):
        src = tmp_path / "柯南_EP1.mp3"
        src.write_bytes(b"mp3")
        dst = tmp_path / "柯南_EP1.wav"

        assert validate_transcode_inputs(str(src), str(dst), sample_rate=12000, channels="mono") == []

        # Reject sample_rate < 12000, in-place overwrite, invalid channels
        errs = validate_transcode_inputs(str(src), str(src), sample_rate=8000, channels="quad")
        assert len(errs) == 3

    def test_validate_mapping_input(self, tmp_path):
        f = tmp_path / "map.json"
        f.write_text("{}", encoding="utf-8")
        assert validate_mapping_input(str(f)) == []
        assert len(validate_mapping_input(str(tmp_path))) == 1
        assert len(validate_mapping_input("")) == 1


class TestWorkerOrchestration:
    """Test pure-Python GUI worker orchestration against real/mocked core APIs."""

    def test_run_calc_task_b_episode_priority_and_valid_metadata(self, tmp_path):
        cjk_dir = tmp_path / "测试 目录"
        cjk_dir.mkdir()
        # A35 maps to B34 (Conan bandages case!) — output header MUST use B34, not A35
        src = cjk_dir / "35-山庄绷带怪人(上).mp3"
        dst = cjk_dir / "EP34_网飞.m4a"
        src.write_bytes(b"src")
        dst.write_bytes(b"dst")
        out_shift = cjk_dir / "nested" / "EP34_shift.txt"

        src_wav = tmp_path / "src.wav"
        dst_wav = tmp_path / "dst.wav"
        src_wav.write_bytes(b"RIFF")
        dst_wav.write_bytes(b"RIFF")

        fake_transcoder = MagicMock()
        fake_transcoder.transcode.side_effect = [
            types.SimpleNamespace(wav_path=str(src_wav), duration=1490.0),
            types.SimpleNamespace(wav_path=str(dst_wav), duration=1495.0),
        ]

        fake_calc_result = types.SimpleNamespace(
            segments=[(0.0, 100.0, -0.25), (100.5, 1490.0, -5.1)],
            source_duration=1490.0,
            dest_duration=1495.0,
            valid_count=950,
            total_count=1000,
        )
        fake_calculator = MagicMock()
        fake_calculator.calculate.return_value = fake_calc_result

        captured_sushi_cfg = {}

        def fake_calc_ctor(config=None):
            captured_sushi_cfg["config"] = config
            return fake_calculator

        logs = []
        with (
            patch("sushibee.core.transcoder.Transcoder", return_value=fake_transcoder),
            patch("sushibee.utils.ffmpeg.probe_duration", side_effect=[1490.0, 1495.0]),
            patch("sushibee.core.shift_calculator.ShiftCalculator", side_effect=fake_calc_ctor),
        ):
            res = run_calc_task(
                src_path=str(src),
                dst_path=str(dst),
                output_path=str(out_shift),
                sample_rate=12000,
                probe_interval=0.5,
                timeout=900,
                window=30,
                max_window=60,
                progress_cb=logs.append,
            )

        assert res.success is True, res.message
        assert out_shift.is_file()
        text = out_shift.read_text(encoding="utf-8")
        # Must prioritize B episode (34) over A episode (35)
        assert "# EP34 shift values" in text
        assert "# EP35" not in text
        # Must include valid_count / total_count metadata
        assert "# valid: 950/1000 (95.0%)" in text
        assert "0.000 100.000 -0.250" in text
        assert "100.500 1490.000 -5.100" in text

        cfg = captured_sushi_cfg["config"]
        assert cfg.probe_interval == 0.5
        assert cfg.timeout == 900
        assert cfg.window == 30
        assert cfg.max_window == 60
        assert any("valid 950/1000" in line for line in logs)

    def test_run_calc_task_split_episode_uses_transcode_pair(self, tmp_path):
        a1 = tmp_path / "11-part1.mp3"
        a2 = tmp_path / "12-part2.mp3"
        b1 = tmp_path / "EP11_B.m4a"
        for p in (a1, a2, b1):
            p.write_bytes(b"audio")
        out_shift = tmp_path / "EP11_shift.txt"

        merged_wav = tmp_path / "merged.wav"
        dst_wav = tmp_path / "dst.wav"
        merged_wav.write_bytes(b"RIFF")
        dst_wav.write_bytes(b"RIFF")

        fake_transcoder = MagicMock()
        fake_transcoder.transcode_pair.return_value = (
            types.SimpleNamespace(wav_path=str(merged_wav), duration=2900.0),
            types.SimpleNamespace(wav_path=str(dst_wav), duration=2895.0),
        )
        fake_calculator = MagicMock()
        fake_calculator.calculate.return_value = types.SimpleNamespace(
            segments=[(0.0, 2900.0, -1.25)],
            source_duration=2900.0,
            dest_duration=2895.0,
            valid_count=500,
            total_count=550,
        )

        with (
            patch("sushibee.core.transcoder.Transcoder", return_value=fake_transcoder),
            patch("sushibee.utils.ffmpeg.probe_duration", side_effect=[2900.0, 2895.0]),
            patch("sushibee.core.shift_calculator.ShiftCalculator", return_value=fake_calculator),
        ):
            res = run_calc_task(
                src_path=f"{a1}; {a2}",
                dst_path=str(b1),
                output_path=str(out_shift),
            )

        assert res.success is True
        fake_transcoder.transcode_pair.assert_called_once()
        passed_a_paths = fake_transcoder.transcode_pair.call_args[0][0]
        assert passed_a_paths == [str(a1), str(a2)]

    def test_run_calc_task_rejects_low_sample_rate_and_handles_cancel_and_errors(self, tmp_path):
        src = tmp_path / "a.mp3"
        dst = tmp_path / "b.m4a"
        src.write_bytes(b"a")
        dst.write_bytes(b"b")
        out = tmp_path / "out.txt"

        # Low sample rate rejected without crashing
        res = run_calc_task(str(src), str(dst), str(out), sample_rate=8000)
        assert res.success is False
        assert "12000" in res.message

        # Cancelled before start
        res_cancel = run_calc_task(
            str(src), str(dst), str(out), is_cancelled=lambda: True
        )
        assert res_cancel.success is False
        assert res_cancel.cancelled is True

        # TimeoutError inside ShiftCalculator cleanly captured
        wav = tmp_path / "w.wav"
        wav.write_bytes(b"RIFF")
        fake_transcoder = MagicMock()
        fake_transcoder.transcode.return_value = types.SimpleNamespace(wav_path=str(wav))
        fake_calc = MagicMock()
        fake_calc.calculate.side_effect = TimeoutError("Sushi timed out after 900s")

        with (
            patch("sushibee.core.transcoder.Transcoder", return_value=fake_transcoder),
            patch("sushibee.utils.ffmpeg.probe_duration", return_value=100.0),
            patch("sushibee.core.shift_calculator.ShiftCalculator", return_value=fake_calc),
        ):
            res_err = run_calc_task(str(src), str(dst), str(out))

        assert res_err.success is False
        assert res_err.cancelled is False
        assert "timed out" in res_err.message
        assert res_err.error is not None

    def test_run_calc_batch_task_forwards_config_and_progress(self, tmp_path):
        src_dir = tmp_path / "A日"
        dst_dir = tmp_path / "B日"
        out_dir = tmp_path / "shifts"
        src_dir.mkdir()
        dst_dir.mkdir()
        (src_dir / "EP1.mp3").write_bytes(b"a")
        (dst_dir / "EP1.m4a").write_bytes(b"b")

        snapshots = []
        logs = []

        from sushibee.core.batch_processor import BatchProcessor

        with patch.object(
            BatchProcessor, "_fallback_calc", staticmethod(lambda pair: [(0.0, 100.0, -0.5)])
        ):
            res = run_calc_batch_task(
                src_dir=str(src_dir),
                dst_dir=str(dst_dir),
                output_dir=str(out_dir),
                workers=2,
                retries=1,
                sample_rate=16000,
                probe_interval=0.5,
                timeout=600,
                progress_cb=snapshots.append,
                log_cb=logs.append,
            )

        assert res.success is True
        assert (out_dir / "EP1_shift.txt").is_file()
        assert len(snapshots) == 1
        assert snapshots[0]["completed"] == 1
        assert snapshots[0]["success"] == 1

        # Reject sample_rate < 12000
        bad = run_calc_batch_task(str(src_dir), str(dst_dir), str(out_dir), sample_rate=8000)
        assert bad.success is False
        assert "12000" in bad.message

        # Cancelled
        canc = run_calc_batch_task(
            str(src_dir), str(dst_dir), str(out_dir), is_cancelled=lambda: True
        )
        assert canc.cancelled is True

    def test_run_apply_task_real_ass_with_time_offset_and_cjk(self, tmp_path):
        cjk_dir = tmp_path / "台版字幕 测试"
        cjk_dir.mkdir()
        ass_in = cjk_dir / "名侦探柯南_EP12_分集下.ass"
        ass_in.write_text(
            "[Script Info]\nTitle: Test\n\n"
            "[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
            "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
            "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: Default,Arial,48,&Hffffff,&Hffffff,&H0,&H0,0,0,0,0,100,100,0,0,1,2,0,2,10,10,10,0\n\n"
            "[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            "Dialogue: 0,0:00:10.00,0:00:12.00,Default,,0,0,0,,真相只有一个！\n",
            encoding="utf-8-sig",
        )
        shift_file = cjk_dir / "EP11_shift.txt"
        shift_file.write_text(
            "# EP11 shift values\n"
            "0.000 100.000 +1.000\n"
            "100.000 300.000 -2.000\n",
            encoding="utf-8",
        )
        ass_out = cjk_dir / "EP11_aligned.ass"

        logs = []
        # With time_offset=120.0, t=10s -> 130s (falls in second segment, shift=-2s) -> 128s = 0:02:08.00
        res = run_apply_task(
            input_path=str(ass_in),
            shift_path=str(shift_file),
            output_path=str(ass_out),
            time_offset=120.0,
            progress_cb=logs.append,
        )

        assert res.success is True, res.message
        assert ass_out.is_file()
        out_text = ass_out.read_text(encoding="utf-8-sig")
        assert "0:02:08.00,0:02:10.00" in out_text
        assert "真相只有一个！" in out_text
        assert any("time_offset=+120.000s" in line for line in logs)

    def test_run_apply_task_forwards_split_audio_and_target_duration(self, tmp_path):
        a1 = tmp_path / "A11_台配.mp3"
        a2 = tmp_path / "A12_台配.mp3"
        a1.write_bytes(b"mp3-1")
        a2.write_bytes(b"mp3-2")
        shift = tmp_path / "EP11_shift.txt"
        shift.write_text("0.000 100.000 +0.500\n", encoding="utf-8")
        out_m4a = tmp_path / "EP11_台配.m4a"

        fake_apply = MagicMock(
            return_value=types.SimpleNamespace(success=True, message="ok", error=None)
        )
        with patch("sushibee.core.shift_applier.apply_shift", fake_apply):
            res = run_apply_task(
                input_path=f"{a1}; {a2}",
                shift_path=str(shift),
                output_path=str(out_m4a),
                time_offset=0.0,
                target_duration=2890.25,
                audio_bitrate="256k",
            )

        assert res.success is True
        fake_apply.assert_called_once_with(
            input_path=[str(a1), str(a2)],
            shift_file=str(shift),
            output_path=str(out_m4a),
            time_offset=0.0,
            target_duration=2890.25,
            audio_bitrate="256k",
        )

    def test_run_apply_task_rejects_corrupt_shift_and_cancel(self, tmp_path):
        sub = tmp_path / "EP1.ass"
        sub.write_text("[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n", encoding="utf-8")
        bad_shift = tmp_path / "bad_shift.txt"
        bad_shift.write_text("100.0 50.0 0.0\n", encoding="utf-8")  # start > end
        out = tmp_path / "out.ass"

        res = run_apply_task(str(sub), str(bad_shift), str(out))
        assert res.success is False
        assert res.error is not None

        canc = run_apply_task(str(sub), str(bad_shift), str(out), is_cancelled=lambda: True)
        assert canc.cancelled is True

    def test_run_apply_batch_task_real_ass_batch(self, tmp_path):
        in_dir = tmp_path / "字幕 输入"
        sh_dir = tmp_path / "偏移 输出"
        out_dir = tmp_path / "成品 字幕"
        in_dir.mkdir()
        sh_dir.mkdir()

        (in_dir / "EP1.ass").write_text(
            "[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            "Dialogue: 0,0:00:05.00,0:00:07.00,Default,,0,0,0,,你好柯南\n",
            encoding="utf-8-sig",
        )
        (sh_dir / "EP1_shift.txt").write_text("0.000 100.000 +2.000\n", encoding="utf-8")

        snapshots = []
        res = run_apply_batch_task(
            input_dir=str(in_dir),
            shift_dir=str(sh_dir),
            output_dir=str(out_dir),
            file_type="ass",
            workers=1,
            retries=0,
            progress_cb=snapshots.append,
        )

        assert res.success is True, res.message
        out_file = out_dir / "EP1.ass"
        assert out_file.is_file()
        assert "0:00:07.00,0:00:09.00" in out_file.read_text(encoding="utf-8-sig")
        assert len(snapshots) == 1
        assert snapshots[0]["success"] == 1

    def test_run_transcode_task_cleans_temp_dir_and_creates_parent(self, tmp_path):
        src = tmp_path / "柯南_01.mp3"
        src.write_bytes(b"mp3")
        dst = tmp_path / "nested" / "sub" / "柯南_01.wav"

        seen_cache_dirs = []

        class FakeTranscoder:
            def __init__(self, cache_dir, *, sample_rate=12000, channels=1, overwrite=False):
                self.cache_dir = cache_dir
                self.sample_rate = sample_rate
                self.channels = channels
                seen_cache_dirs.append(cache_dir)
                assert os.path.isdir(cache_dir)

            def transcode(self, source_path, *, output_path=None):
                assert output_path == str(dst)
                assert os.path.isdir(os.path.dirname(output_path))
                Path(output_path).write_bytes(b"RIFF")
                return types.SimpleNamespace(wav_path=output_path, duration=12.5)

        with patch("sushibee.core.transcoder.Transcoder", FakeTranscoder):
            res = run_transcode_task(
                input_path=str(src),
                output_path=str(dst),
                sample_rate=16000,
                channels="stereo",
            )

        assert res.success is True
        assert dst.is_file()
        # Temporary directory MUST be cleaned up (no sushibee_t_* leak!)
        assert len(seen_cache_dirs) == 1
        assert not os.path.exists(seen_cache_dirs[0])

        # Also verify temp dir is cleaned up on error
        class FailingTranscoder(FakeTranscoder):
            def transcode(self, source_path, *, output_path=None):
                raise RuntimeError("boom")

        with patch("sushibee.core.transcoder.Transcoder", FailingTranscoder):
            res_err = run_transcode_task(str(src), str(tmp_path / "fail.wav"))

        assert res_err.success is False
        assert len(seen_cache_dirs) == 2
        assert not os.path.exists(seen_cache_dirs[1])

        # Reject sample_rate < 12000
        res_sr = run_transcode_task(str(src), str(tmp_path / "bad.wav"), sample_rate=8000)
        assert res_sr.success is False
        assert "12000" in res_sr.message

    def test_run_mapping_validate_and_reverse(self, tmp_path):
        cjk_dir = tmp_path / "映射表 目录"
        cjk_dir.mkdir()
        valid_map = cjk_dir / "b_to_a.json"
        valid_map.write_text(json.dumps({"1": [1], "11": [11, 12]}), encoding="utf-8")

        res = run_mapping_validate(str(valid_map))
        assert res.success is True
        assert "验证通过" in res.data["text"]
        assert "条目数: 2" in res.data["text"]
        assert "分集数: 1" in res.data["text"]

        dup_map = cjk_dir / "dup.json"
        dup_map.write_text(json.dumps({"1": [1], "2": [1]}), encoding="utf-8")
        res_dup = run_mapping_validate(str(dup_map))
        assert res_dup.success is False
        assert "警告" in res_dup.data["text"]

        bad_json = cjk_dir / "broken.json"
        bad_json.write_text("{not json", encoding="utf-8")
        res_bad = run_mapping_validate(str(bad_json))
        assert res_bad.success is False
        assert "错误" in res_bad.data["text"]

        out_rev = cjk_dir / "nested" / "a_to_b.json"
        res_rev = run_mapping_reverse(str(valid_map), output_path=str(out_rev))
        assert res_rev.success is True
        assert out_rev.is_file()
        saved = json.loads(out_rev.read_text(encoding="utf-8"))
        assert saved == {"1": ["1"], "11": ["11"], "12": ["11"]}


# ============================================================================
# SECTION 2: Real PyQt6 GUI Tests (auto-skipped cleanly when PyQt6 is absent)
# ============================================================================

_app = None


@pytest.fixture(scope="session")
def qapp():
    """Session-scoped QApplication fixture; skips cleanly if PyQt6 is absent."""
    pytest.importorskip("PyQt6", reason="Optional GUI dependency PyQt6 not installed")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    global _app
    if _app is None:
        from PyQt6.QtWidgets import QApplication

        _app = QApplication.instance() or QApplication(sys.argv)
    return _app


class TestGuiImports:
    """Test that all PyQt6 GUI modules import cleanly when PyQt6 is installed."""

    def test_import_styles(self, qapp):
        from sushibee.gui.styles import BG_DARK, CYAN, QSS, apply_dark_theme

        assert CYAN == "#00f0ff"
        assert BG_DARK == "#0a0e14"
        assert len(QSS) > 1000
        assert callable(apply_dark_theme)

    def test_import_workers(self, qapp):
        from sushibee.gui.workers import (
            ApplyBatchWorker,
            ApplyWorker,
            CalcBatchWorker,
            CalcWorker,
            TranscodeWorker,
            WorkerResult,
        )

        assert CalcWorker is not None
        assert CalcBatchWorker is not None
        assert ApplyWorker is not None
        assert ApplyBatchWorker is not None
        assert TranscodeWorker is not None
        assert WorkerResult is not None

    def test_import_widgets(self, qapp):
        from sushibee.gui.widgets import (
            DirPicker,
            FilePicker,
            LabeledDoubleSpinBox,
            LabeledSpinBox,
            LogPanel,
            _PathPicker,
        )

        assert FilePicker is not None
        assert DirPicker is not None
        assert LogPanel is not None
        assert LabeledSpinBox is not None
        assert LabeledDoubleSpinBox is not None
        assert _PathPicker is not None

    def test_import_main_window(self, qapp):
        from sushibee.gui.main_window import MainWindow

        assert MainWindow is not None


class TestStyles:
    """Test stylesheet generation."""

    def test_qss_contains_cyberpunk_colors_and_cjk_fonts(self, qapp):
        from sushibee.gui.styles import QSS

        assert "#00f0ff" in QSS
        assert "#0a0e14" in QSS
        assert "monospace" in QSS.lower()
        assert "PingFang SC" in QSS

    def test_qss_has_button_styles(self, qapp):
        from sushibee.gui.styles import QSS

        assert "QPushButton" in QSS
        assert "primaryButton" in QSS
        assert "cancelButton" in QSS

    def test_apply_dark_theme(self, qapp):
        from sushibee.gui.styles import apply_dark_theme

        apply_dark_theme(qapp)
        assert len(qapp.styleSheet()) > 100


class TestWidgets:
    """Test custom widget behaviors."""

    def test_file_picker_creation_and_cjk(self, qapp):
        from sushibee.gui.widgets import FilePicker

        picker = FilePicker("Test:", file_filter="*.txt")
        assert picker.path == ""
        picker.path = "/目录/名侦探柯南_EP1.txt"
        assert picker.path == "/目录/名侦探柯南_EP1.txt"

    def test_dir_picker_creation(self, qapp):
        from sushibee.gui.widgets import DirPicker

        picker = DirPicker("Dir:")
        assert picker.path == ""
        picker.path = "/some/dir"
        assert picker.path == "/some/dir"

    def test_path_picker_enabled_disables_all_buttons(self, qapp):
        from sushibee.gui.widgets import FilePicker

        picker = FilePicker("Test:", allow_dir=True, multi_file=True)
        picker.set_enabled(False)
        assert not picker._line_edit.isEnabled()
        assert not picker._browse_btn.isEnabled()
        assert not picker._dir_btn.isEnabled()
        assert not picker._multi_btn.isEnabled()
        picker.set_enabled(True)
        assert picker._dir_btn.isEnabled()
        assert picker._multi_btn.isEnabled()

    def test_log_panel_plain_text_preserves_angle_brackets(self, qapp):
        from sushibee.gui.widgets import LogPanel

        panel = LogPanel("Test Log")
        assert panel.to_plain_text() == ""
        panel.append("Line 1 <tag> 中文")
        panel.append("Line 2")
        text = panel.to_plain_text()
        assert "Line 1 <tag> 中文" in text
        assert "Line 2" in text
        panel.clear()
        assert panel.to_plain_text() == ""

    def test_labeled_spin_boxes(self, qapp):
        from sushibee.gui.widgets import LabeledDoubleSpinBox, LabeledSpinBox

        box = LabeledSpinBox("Workers:", 1, 8, 4)
        assert box.value == 4
        box.value = 6
        assert box.value == 6

        dbox = LabeledDoubleSpinBox("Probe:", 0.1, 10.0, 0.5)
        assert dbox.value == pytest.approx(0.5)
        dbox.value = 1.25
        assert dbox.value == pytest.approx(1.25)


class TestMainWindow:
    """Test main window construction, redlines, and tab structure."""

    @pytest.fixture
    def window(self, qapp):
        from sushibee.gui.main_window import MainWindow

        win = MainWindow()
        yield win
        win.close()

    def test_window_creation_and_tab_titles(self, window):
        assert window.windowTitle().startswith("sushi-bee")
        assert window._tabs.count() == 6
        expected = ["单集计算", "批量计算", "应用偏移", "批量应用", "转码", "映射表"]
        for i, title in enumerate(expected):
            assert window._tabs.tabText(i) == title

    def test_sample_rate_dropdowns_forbid_8000_and_probe_default_half_sec(self, window):
        for combo in (window._calc_sr, window._batch_calc_sr, window._transcode_sr):
            items = [combo.itemText(i) for i in range(combo.count())]
            assert "8000" not in items
            assert all(int(x) >= 12000 for x in items)
            assert combo.currentText() == "12000"

        assert window._calc_pi.value == pytest.approx(0.5)
        assert window._batch_calc_pi.value == pytest.approx(0.5)

    def test_apply_tab_has_split_and_audio_controls(self, window):
        assert hasattr(window, "_apply_time_offset")
        assert hasattr(window, "_apply_target_duration")
        assert hasattr(window, "_apply_bitrate")
        assert window._apply_time_offset.value == pytest.approx(0.0)
        assert window._apply_bitrate.currentText() == "192k"

    def test_status_bar(self, window):
        assert window.statusBar() is not None
        assert window.statusBar().currentMessage() != ""


class TestMappingTab:
    """Test mapping tab validation with real core API."""

    @pytest.fixture
    def window(self, qapp):
        from sushibee.gui.main_window import MainWindow

        win = MainWindow()
        yield win
        win.close()

    def test_mapping_validate_valid_and_split(self, window, tmp_path):
        mapping = {"1": [1], "2": [2, 3]}
        map_file = tmp_path / "map.json"
        map_file.write_text(json.dumps(mapping), encoding="utf-8")

        window._mapping_file.path = str(map_file)
        window._on_mapping_validate()

        result = window._mapping_result.toPlainText()
        assert "验证通过" in result
        assert "条目数: 2" in result
        assert "分集数: 1" in result

    def test_mapping_validate_with_warning(self, window, tmp_path):
        mapping = {"1": [1], "2": [1]}
        map_file = tmp_path / "map.json"
        map_file.write_text(json.dumps(mapping), encoding="utf-8")

        window._mapping_file.path = str(map_file)
        window._on_mapping_validate()

        result = window._mapping_result.toPlainText()
        assert "警告" in result or "⚠" in result

    def test_mapping_validate_nonexistent_file(self, window, monkeypatch):
        from PyQt6.QtWidgets import QMessageBox

        monkeypatch.setattr(QMessageBox, "warning", lambda *a, **kw: None)
        window._mapping_file.path = "/nonexistent/file.json"
        window._on_mapping_validate()
        assert isinstance(window._mapping_result.toPlainText(), str)


class TestWorkers:
    """Test QThread worker instantiation and cancellation wiring."""

    def test_worker_creation_and_cancel(self, qapp):
        from sushibee.gui.workers import (
            ApplyBatchWorker,
            ApplyWorker,
            CalcBatchWorker,
            CalcWorker,
            TranscodeWorker,
        )

        w1 = CalcWorker("/a.mp3", "/b.m4a", "/out.txt", sample_rate=12000, probe_interval=0.5)
        assert w1.sample_rate == 12000
        assert not w1.is_cancelled()
        w1.cancel()
        assert w1.is_cancelled()

        w2 = CalcBatchWorker("/a", "/b", "/out", probe_interval=0.5)
        assert w2.probe_interval == 0.5

        w3 = ApplyWorker("/in.ass", "/sh.txt", "/out.ass", time_offset=12.5, audio_bitrate="256k")
        assert w3.time_offset == 12.5
        assert w3.audio_bitrate == "256k"

        w4 = ApplyBatchWorker("/in", "/sh", "/out", file_type="ass")
        assert w4.file_type == "ass"

        w5 = TranscodeWorker("/in.mp3", "/out.wav", sample_rate=16000, channels="stereo")
        assert w5.channels == "stereo"
