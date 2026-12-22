"""Tests for sushibee.core.batch_processor."""

import os
import time
import json
import tempfile
import pytest
from unittest.mock import patch, MagicMock

from sushibee.core.batch_processor import (
    BatchConfig,
    BatchProcessor,
    BatchProgress,
    TaskResult,
    TaskStatus,
    prepare_calc_batch,
    prepare_apply_batch,
    print_progress,
)
from sushibee.utils.file_naming import FilePair


# ---------------------------------------------------------------------------
# BatchProgress
# ---------------------------------------------------------------------------

class TestBatchProgress:
    def test_initial_state(self):
        p = BatchProgress()
        assert p.total == 0
        assert p.completed == 0
        assert p.progress_percent == 0.0

    def test_progress_percent(self):
        p = BatchProgress(total=10, completed=5)
        assert p.progress_percent == 50.0

    def test_success_rate(self):
        p = BatchProgress(total=10, completed=5, success=4)
        assert p.success_rate == 80.0

    def test_eta_calculation(self):
        p = BatchProgress(total=10, completed=5, elapsed=50.0)
        p.update_eta()
        # avg_per_task = 50/5 = 10, remaining = 5, eta = 50
        assert p.eta == 50.0

    def test_eta_zero_completed(self):
        p = BatchProgress(total=10, completed=0)
        p.update_eta()
        assert p.eta == 0.0

    def test_snapshot(self):
        p = BatchProgress(total=4, completed=2, success=1, failed=1)
        p.start_time = time.time() - 10
        snap = p.snapshot()
        assert snap["total"] == 4
        assert snap["completed"] == 2
        assert snap["success"] == 1
        assert snap["failed"] == 1
        assert "progress_percent" in snap
        assert "eta" in snap


# ---------------------------------------------------------------------------
# TaskResult
# ---------------------------------------------------------------------------

class TestTaskResult:
    def test_default(self):
        r = TaskResult(episode=1)
        assert r.status == TaskStatus.PENDING
        assert r.attempts == 0

    def test_success(self):
        r = TaskResult(
            episode=1,
            status=TaskStatus.SUCCESS,
            message="OK",
            segments=[(0, 100, -0.5)],
        )
        assert r.status == TaskStatus.SUCCESS
        assert len(r.segments) == 1


# ---------------------------------------------------------------------------
# BatchProcessor - calc_batch
# ---------------------------------------------------------------------------

class TestCalcBatch:
    def test_single_pair_success(self, tmp_path):
        """Test calc_batch with a single pair using fallback."""
        pair = FilePair(episode=1, dst_file=str(tmp_path / "B.m4a"), src_files=[str(tmp_path / "A.mp3")])

        # Create dummy files so existence checks pass
        (tmp_path / "A.mp3").write_text("")
        (tmp_path / "B.m4a").write_text("")

        output_dir = str(tmp_path / "output")

        def fake_calc(p):
            return [(0.0, 100.0, -0.5)]

        config = BatchConfig(workers=1, retries=0)
        processor = BatchProcessor(config=config)

        # Monkeypatch fallback
        processor._fallback_calc = fake_calc

        results = processor.calc_batch([pair], output_dir)

        assert len(results) == 1
        assert results[0].status == TaskStatus.SUCCESS
        assert results[0].episode == 1
        assert results[0].segments == [(0.0, 100.0, -0.5)]
        assert results[0].output_path is not None
        assert os.path.exists(results[0].output_path)

    def test_multiple_pairs_concurrent(self, tmp_path):
        """Test calc_batch with multiple pairs."""
        pairs = []
        for i in range(1, 6):
            src = str(tmp_path / f"EP{i}-A.mp3")
            dst = str(tmp_path / f"EP{i}-B.m4a")
            open(src, "w").close()
            open(dst, "w").close()
            pairs.append(FilePair(episode=i, dst_file=dst, src_files=[src]))

        output_dir = str(tmp_path / "output")

        def fake_calc(p):
            return [(0.0, 100.0, -0.1 * p.episode)]

        config = BatchConfig(workers=3, retries=0)
        processor = BatchProcessor(config=config)
        processor._fallback_calc = fake_calc

        results = processor.calc_batch(pairs, output_dir)

        assert len(results) == 5
        success_count = sum(1 for r in results if r.status == TaskStatus.SUCCESS)
        assert success_count == 5

        for r in results:
            assert os.path.exists(r.output_path)

    def test_retry_on_failure(self, tmp_path):
        """Test that failed tasks are retried."""
        pair = FilePair(episode=1, dst_file=str(tmp_path / "B.m4a"), src_files=[str(tmp_path / "A.mp3")])
        (tmp_path / "A.mp3").write_text("")
        (tmp_path / "B.m4a").write_text("")

        output_dir = str(tmp_path / "output")

        call_count = {"n": 0}

        def flaky_calc(p):
            call_count["n"] += 1
            if call_count["n"] < 2:
                raise RuntimeError("Temporary failure")
            return [(0.0, 50.0, -0.3)]

        config = BatchConfig(workers=1, retries=2)
        processor = BatchProcessor(config=config)
        processor._fallback_calc = flaky_calc

        results = processor.calc_batch([pair], output_dir)

        assert len(results) == 1
        assert results[0].status == TaskStatus.SUCCESS
        assert results[0].attempts == 2
        assert call_count["n"] == 2

    def test_failure_after_all_retries(self, tmp_path):
        """Test that tasks fail after exhausting retries."""
        pair = FilePair(episode=1, dst_file=str(tmp_path / "B.m4a"), src_files=[str(tmp_path / "A.mp3")])
        (tmp_path / "A.mp3").write_text("")
        (tmp_path / "B.m4a").write_text("")

        output_dir = str(tmp_path / "output")

        def always_fail(p):
            raise RuntimeError("Permanent failure")

        config = BatchConfig(workers=1, retries=1)
        processor = BatchProcessor(config=config)
        processor._fallback_calc = always_fail

        results = processor.calc_batch([pair], output_dir)

        assert len(results) == 1
        assert results[0].status == TaskStatus.FAILED
        assert results[0].attempts == 2  # 1 retry + 1 initial

    def test_progress_callback(self, tmp_path):
        """Test that progress callback is called."""
        pairs = []
        for i in range(1, 4):
            src = str(tmp_path / f"A{i}.mp3")
            dst = str(tmp_path / f"B{i}.m4a")
            open(src, "w").close()
            open(dst, "w").close()
            pairs.append(FilePair(episode=i, dst_file=dst, src_files=[src]))

        snapshots = []

        def callback(snap):
            snapshots.append(dict(snap))

        output_dir = str(tmp_path / "output")

        config = BatchConfig(workers=2, retries=0)
        processor = BatchProcessor(config=config, progress_callback=callback)
        processor._fallback_calc = lambda p: [(0.0, 10.0, 0.0)]

        processor.calc_batch(pairs, output_dir)

        assert len(snapshots) == 3
        assert snapshots[-1]["completed"] == 3
        assert snapshots[-1]["success"] == 3

    def test_split_episode(self, tmp_path):
        """Test calc_batch with a split episode (multiple src files)."""
        pair = FilePair(
            episode=1,
            dst_file=str(tmp_path / "B.m4a"),
            src_files=[str(tmp_path / "A1.mp3"), str(tmp_path / "A2.mp3")],
            is_split=True,
        )
        (tmp_path / "A1.mp3").write_text("")
        (tmp_path / "A2.mp3").write_text("")
        (tmp_path / "B.m4a").write_text("")

        output_dir = str(tmp_path / "output")

        def fake_calc(p):
            assert p.is_split
            assert len(p.src_files) == 2
            return [(0.0, 200.0, -0.5)]

        config = BatchConfig(workers=1, retries=0)
        processor = BatchProcessor(config=config)
        processor._fallback_calc = fake_calc

        results = processor.calc_batch([pair], output_dir)

        assert len(results) == 1
        assert results[0].status == TaskStatus.SUCCESS


# ---------------------------------------------------------------------------
# BatchProcessor - apply_batch
# ---------------------------------------------------------------------------

class TestApplyBatch:
    def test_single_file_success(self, tmp_path):
        """Test apply_batch with a single file."""
        input_file = str(tmp_path / "EP1.ass")
        shift_file = str(tmp_path / "EP1_shift.txt")

        (tmp_path / "EP1.ass").write_text("fake ass content")
        (tmp_path / "EP1_shift.txt").write_text("0.000 100.000 -0.500\n")

        output_dir = str(tmp_path / "output")

        def fake_apply(input_file, segments, output_path, file_type):
            with open(output_path, "w") as f:
                f.write("shifted content")

        config = BatchConfig(workers=1, retries=0)
        processor = BatchProcessor(config=config)
        processor._fallback_apply = fake_apply

        results = processor.apply_batch(
            [(input_file, shift_file)], output_dir, "ass"
        )

        assert len(results) == 1
        assert results[0].status == TaskStatus.SUCCESS
        assert os.path.exists(results[0].output_path)

    def test_multiple_files(self, tmp_path):
        """Test apply_batch with multiple files."""
        input_files = []
        for i in range(1, 4):
            inp = str(tmp_path / f"EP{i}.ass")
            shf = str(tmp_path / f"EP{i}_shift.txt")
            (tmp_path / f"EP{i}.ass").write_text(f"content {i}")
            (tmp_path / f"EP{i}_shift.txt").write_text("0.0 100.0 -0.5\n")
            input_files.append((inp, shf))

        output_dir = str(tmp_path / "output")

        def fake_apply(input_file, segments, output_path, file_type):
            with open(output_path, "w") as f:
                f.write("ok")

        config = BatchConfig(workers=2, retries=0)
        processor = BatchProcessor(config=config)
        processor._fallback_apply = fake_apply

        results = processor.apply_batch(input_files, output_dir, "ass")

        assert len(results) == 3
        assert all(r.status == TaskStatus.SUCCESS for r in results)

    def test_empty_shift_file_fails(self, tmp_path):
        """Test that empty shift file causes failure."""
        input_file = str(tmp_path / "EP1.ass")
        shift_file = str(tmp_path / "EP1_shift.txt")

        (tmp_path / "EP1.ass").write_text("content")
        (tmp_path / "EP1_shift.txt").write_text("# only comments\n")

        output_dir = str(tmp_path / "output")

        config = BatchConfig(workers=1, retries=0)
        processor = BatchProcessor(config=config)

        results = processor.apply_batch(
            [(input_file, shift_file)], output_dir, "ass"
        )

        assert len(results) == 1
        assert results[0].status == TaskStatus.FAILED


# ---------------------------------------------------------------------------
# prepare_calc_batch / prepare_apply_batch
# ---------------------------------------------------------------------------

class TestPrepareFunctions:
    def test_prepare_calc_batch_direct(self, tmp_path):
        """Test prepare_calc_batch without mapping."""
        src_dir = tmp_path / "src"
        dst_dir = tmp_path / "dst"
        out_dir = tmp_path / "out"
        src_dir.mkdir()
        dst_dir.mkdir()

        (src_dir / "EP1-test.mp3").write_text("")
        (dst_dir / "EP1-test.m4a").write_text("")

        pairs = prepare_calc_batch(
            src_dir=str(src_dir),
            dst_dir=str(dst_dir),
            output_dir=str(out_dir),
        )

        assert len(pairs) == 1
        assert pairs[0].episode == 1
        assert os.path.isdir(str(out_dir))

    def test_prepare_calc_batch_with_mapping(self, tmp_path):
        """Test prepare_calc_batch with mapping file."""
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

        pairs = prepare_calc_batch(
            src_dir=str(src_dir),
            dst_dir=str(dst_dir),
            output_dir=str(out_dir),
            mapping_path=str(map_path),
        )

        assert len(pairs) == 1
        assert pairs[0].is_split
        assert len(pairs[0].src_files) == 2

    def test_prepare_apply_batch(self, tmp_path):
        """Test prepare_apply_batch."""
        input_dir = tmp_path / "input"
        shift_dir = tmp_path / "shifts"
        out_dir = tmp_path / "out"
        input_dir.mkdir()
        shift_dir.mkdir()

        (input_dir / "EP1.ass").write_text("")
        (shift_dir / "EP1_shift.txt").write_text("# shift")

        pairs = prepare_apply_batch(
            input_dir=str(input_dir),
            shift_dir=str(shift_dir),
            output_dir=str(out_dir),
        )

        assert len(pairs) == 1
        assert os.path.isdir(str(out_dir))


# ---------------------------------------------------------------------------
# Workers clamping
# ---------------------------------------------------------------------------

class TestWorkerClamping:
    def test_clamp_low(self):
        assert BatchProcessor._clamp_workers(0) == 1
        assert BatchProcessor._clamp_workers(-5) == 1

    def test_clamp_high(self):
        assert BatchProcessor._clamp_workers(10) == 8
        assert BatchProcessor._clamp_workers(100) == 8

    def test_in_range(self):
        assert BatchProcessor._clamp_workers(4) == 4
        assert BatchProcessor._clamp_workers(8) == 8


# ---------------------------------------------------------------------------
# print_progress
# ---------------------------------------------------------------------------

class TestPrintProgress:
    def test_print_progress(self, capsys):
        snapshot = {
            "total": 10,
            "completed": 5,
            "success": 4,
            "failed": 1,
            "running": 0,
            "progress_percent": 50.0,
            "success_rate": 80.0,
            "elapsed": 30.0,
            "eta": 30.0,
        }
        print_progress(snapshot)
        captured = capsys.readouterr()
        assert "5/10" in captured.out
        assert "50%" in captured.out
