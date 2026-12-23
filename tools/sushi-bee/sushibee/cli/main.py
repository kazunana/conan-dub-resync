"""
sushi-bee CLI entry point (click-based).

Usage:
    sushibee calc --src A.mp3 --dst B.m4a --output shifts/EP1.txt
    sushibee calc-batch --src-dir A/ --dst-dir B/ --mapping map.json --output-dir shifts/ --workers 4
    sushibee apply --input sub.ass --shift shifts/EP1.txt --output out/EP1.ass
    sushibee apply-batch --input-dir A/ --shift-dir shifts/ --output-dir out/ --workers 4 --type ass
    sushibee transcode --input in.m4a --output out.wav --sample-rate 12000
    sushibee mapping --validate map.json
    sushibee mapping --reverse a_to_b.json --output b_to_a.json
"""

from __future__ import annotations

import importlib.metadata
import inspect
import json
import os
import re
import sys
import tempfile
from typing import Any, Dict, Optional, Set

import click

from sushibee.utils.file_naming import (
    extract_episode_number,
    format_shift_file,
    load_mapping,
    parse_shift_file,
    reverse_mapping,
    validate_mapping,
)
from sushibee.core.batch_processor import (
    BatchConfig,
    BatchProcessor,
    prepare_apply_batch,
    prepare_calc_batch,
    print_progress,
)

# Optional core module imports (also allows clean monkeypatching in tests)
try:
    from sushibee.core.transcoder import Transcoder
except ImportError:
    Transcoder = None  # type: ignore[assignment]

try:
    from sushibee.core.shift_calculator import ShiftCalculator, SushiConfig
except ImportError:
    ShiftCalculator = None  # type: ignore[assignment]
    SushiConfig = None  # type: ignore[assignment]

try:
    from sushibee.core.shift_applier import apply_shift
except ImportError:
    apply_shift = None  # type: ignore[assignment]

try:
    from sushibee.utils.ffmpeg import probe_duration
except ImportError:
    probe_duration = None  # type: ignore[assignment]


MIN_SAMPLE_RATE = 12000

_BITRATE_RE = re.compile(r"^\d+[kKmM]?$")

_EXTENSIONS_BY_TYPE: Dict[str, Set[str]] = {
    "ass": {".ass", ".ssa"},
    "srt": {".srt"},
    "vtt": {".vtt"},
    "audio": {".mp3", ".m4a", ".wav", ".flac", ".aac", ".ogg", ".wma"},
    "video": {".mp4", ".mkv", ".avi", ".mov", ".flv", ".webm", ".ts", ".m2ts"},
}


def _get_version() -> str:
    """Resolve installed sushi-bee package version with static fallback."""
    try:
        return importlib.metadata.version("sushi-bee")
    except importlib.metadata.PackageNotFoundError:
        return "0.2.0"


def _detect_file_type(path: str) -> Optional[str]:
    """Detect CLI file_type category from file extension."""
    ext = os.path.splitext(path)[1].lower()
    for ftype, exts in _EXTENSIONS_BY_TYPE.items():
        if ext in exts:
            return ftype
    return None


def _accepts_kwarg(target: Any, name: str) -> bool:
    """Return True if *target* accepts keyword argument *name*."""
    try:
        sig = inspect.signature(target)
    except (TypeError, ValueError):
        return False
    for param in sig.parameters.values():
        if param.kind == inspect.Parameter.VAR_KEYWORD:
            return True
    return name in sig.parameters


def _validate_bitrate(bitrate: str) -> bool:
    """Return True if *bitrate* is a valid ffmpeg audio bitrate like '192k'."""
    return bool(bitrate and _BITRATE_RE.fullmatch(bitrate.strip()))


# ---------------------------------------------------------------------------
# CLI group
# ---------------------------------------------------------------------------

@click.group()
@click.version_option(version=_get_version(), prog_name="sushibee")
def cli():
    """sushi-bee: audio sync offset calculation and application tool."""


# ---------------------------------------------------------------------------
# calc - single episode shift calculation
# ---------------------------------------------------------------------------

@cli.command()
@click.option(
    "--src", "-s", required=True, multiple=True,
    help="Source (A) audio/video file (repeatable for split episodes)",
)
@click.option("--dst", "-d", required=True, help="Destination (B) audio/video file")
@click.option("--output", "-o", required=True, help="Output shift file path")
@click.option(
    "--sample-rate", default=MIN_SAMPLE_RATE, type=click.IntRange(min=MIN_SAMPLE_RATE),
    help="Sample rate for transcoding (>=12000, default: 12000)",
)
@click.option("--channels", default="mono", type=click.Choice(["mono", "stereo"]))
@click.option(
    "--probe-interval", default=0.5, type=click.FloatRange(min=0.0, min_open=True),
    help="Probe interval in seconds (>0, default: 0.5)",
)
@click.option(
    "--window", default=30, type=click.IntRange(min=1),
    help="Sushi search window in seconds (>=1, default: 30)",
)
@click.option(
    "--max-window", default=60, type=click.IntRange(min=1),
    help="Sushi max search window in seconds (>=window, default: 60)",
)
@click.option(
    "--timeout", default=900, type=click.IntRange(min=1),
    help="Timeout in seconds (>=1, default: 900)",
)
def calc(src, dst, output, sample_rate, channels, probe_interval, window, max_window, timeout):
    """Calculate shift value for a single source/destination pair."""
    src_display = " + ".join(src)
    click.echo(f"Calculating shift: {src_display} → {dst}")

    if ShiftCalculator is None or SushiConfig is None:
        click.echo(
            "Error: ShiftCalculator module is not available. "
            "This command requires sushibee.core.shift_calculator.",
            err=True,
        )
        sys.exit(1)
        return

    if Transcoder is None:
        click.echo(
            "Error: Transcoder module is not available. "
            "This command requires sushibee.core.transcoder.",
            err=True,
        )
        sys.exit(1)
        return

    if max_window < window:
        click.echo(
            f"Error: --max-window ({max_window}) must be >= --window ({window}).",
            err=True,
        )
        sys.exit(1)
        return

    for s_path in src:
        if not os.path.isfile(s_path):
            click.echo(f"Error: Source file not found: {s_path}", err=True)
            sys.exit(1)
            return

    if not os.path.isfile(dst):
        click.echo(f"Error: Destination file not found: {dst}", err=True)
        sys.exit(1)
        return

    ep_num = extract_episode_number(dst)
    if ep_num is None:
        ep_num = extract_episode_number(src[0])
    ep_label: Any = ep_num if ep_num is not None else "unknown"

    try:
        with tempfile.TemporaryDirectory(prefix="sushibee_calc_") as tmpdir:
            transcoder = Transcoder(
                cache_dir=tmpdir,
                sample_rate=sample_rate,
                channels=1 if channels == "mono" else 2,
            )
            sushi_kwargs: Dict[str, Any] = {
                "probe_interval": probe_interval,
                "timeout": timeout,
                "window": window,
                "max_window": max_window,
            }
            if _accepts_kwarg(SushiConfig, "sample_rate"):
                sushi_kwargs["sample_rate"] = sample_rate
            sushi_config = SushiConfig(**sushi_kwargs)
            calculator = ShiftCalculator(config=sushi_config)

            # Transcode to WAV (single or split-episode concat)
            if len(src) == 1:
                src_result = transcoder.transcode(src[0])
                dst_result = transcoder.transcode(dst)
            else:
                src_result, dst_result = transcoder.transcode_pair(
                    list(src), dst, work_dir=tmpdir
                )

            src_wav = src_result.wav_path if hasattr(src_result, "wav_path") else str(src_result)
            if not src_wav or not os.path.isfile(src_wav):
                click.echo(f"Error: failed to transcode {src_display}", err=True)
                sys.exit(1)
                return

            dst_wav = dst_result.wav_path if hasattr(dst_result, "wav_path") else str(dst_result)
            if not dst_wav or not os.path.isfile(dst_wav):
                click.echo(f"Error: failed to transcode {dst}", err=True)
                sys.exit(1)
                return

            src_dur = probe_duration(src_wav) if probe_duration is not None else 0.0
            if not src_dur or src_dur <= 0:
                src_dur = float(getattr(src_result, "duration", 0.0) or 0.0)
            dst_dur = probe_duration(dst_wav) if probe_duration is not None else 0.0
            if not dst_dur or dst_dur <= 0:
                dst_dur = float(getattr(dst_result, "duration", 0.0) or 0.0)

            calc_kwargs: Dict[str, Any] = {
                "src_wav": src_wav,
                "dst_wav": dst_wav,
                "work_dir": tmpdir,
                "src_duration": src_dur or None,
                "dst_duration": dst_dur or None,
            }
            if _accepts_kwarg(calculator.calculate, "episode"):
                calc_kwargs["episode"] = f"EP{ep_num}" if ep_num is not None else None

            result = calculator.calculate(**calc_kwargs)
            segments = result.segments
            if not segments:
                click.echo("Error: Sushi calculation returned no segments.", err=True)
                sys.exit(1)
                return

        out_dir = os.path.dirname(os.path.abspath(output))
        os.makedirs(out_dir, exist_ok=True)
        seg_tuples = [
            (s.start, s.end, s.shift) if hasattr(s, "start") else tuple(s)
            for s in segments
        ]
        content = format_shift_file(
            segments=seg_tuples,
            episode=ep_label,
            src_duration=result.source_duration,
            dst_duration=result.dest_duration,
            valid_count=result.valid_count,
            total_count=result.total_count,
        )
        with open(output, "w", encoding="utf-8") as f:
            f.write(content)
    except Exception as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)
        return

    click.echo(f"Shift file written: {output}")
    click.echo(f"Segments: {len(segments)}")


# ---------------------------------------------------------------------------
# calc-batch - batch shift calculation
# ---------------------------------------------------------------------------

@cli.command(name="calc-batch")
@click.option("--src-dir", "-s", required=True, help="Source (A) directory")
@click.option("--dst-dir", "-d", required=True, help="Destination (B) directory")
@click.option("--mapping", "-m", default=None, help="Mapping table JSON file")
@click.option("--output-dir", "-o", required=True, help="Output directory for shift files")
@click.option("--workers", "-w", default=4, type=click.IntRange(1, 8), help="Number of parallel workers (1-8)")
@click.option("--retries", "-r", default=2, type=click.IntRange(0, 10), help="Retry attempts on failure")
@click.option(
    "--sample-rate", default=MIN_SAMPLE_RATE, type=click.IntRange(min=MIN_SAMPLE_RATE),
    help="Sample rate for transcoding (>=12000, default: 12000)",
)
@click.option("--channels", default="mono", type=click.Choice(["mono", "stereo"]))
@click.option(
    "--probe-interval", default=0.5, type=click.FloatRange(min=0.0, min_open=True),
    help="Probe interval in seconds (>0, default: 0.5)",
)
@click.option(
    "--window", default=30, type=click.IntRange(min=1),
    help="Sushi search window in seconds (>=1, default: 30)",
)
@click.option(
    "--max-window", default=60, type=click.IntRange(min=1),
    help="Sushi max search window in seconds (>=window, default: 60)",
)
@click.option(
    "--timeout", default=900, type=click.IntRange(min=1),
    help="Timeout per task in seconds (>=1, default: 900)",
)
def calc_batch(
    src_dir,
    dst_dir,
    mapping,
    output_dir,
    workers,
    retries,
    sample_rate,
    channels,
    probe_interval,
    window,
    max_window,
    timeout,
):
    """Batch calculate shift values for all paired files."""
    click.echo(f"Batch calc: {src_dir} → {dst_dir}")
    click.echo(f"  Output: {output_dir}, Workers: {workers}, Retries: {retries}")

    if max_window < window:
        click.echo(
            f"Error: --max-window ({max_window}) must be >= --window ({window}).",
            err=True,
        )
        sys.exit(1)
        return

    if not os.path.isdir(src_dir):
        click.echo(f"Error: Source directory not found: {src_dir}", err=True)
        sys.exit(1)
        return
    if not os.path.isdir(dst_dir):
        click.echo(f"Error: Destination directory not found: {dst_dir}", err=True)
        sys.exit(1)
        return
    if mapping is not None and not os.path.isfile(mapping):
        click.echo(f"Error: Mapping file not found: {mapping}", err=True)
        sys.exit(1)
        return

    try:
        file_pairs = prepare_calc_batch(
            src_dir=src_dir,
            dst_dir=dst_dir,
            output_dir=output_dir,
            mapping_path=mapping,
        )
    except Exception as e:
        click.echo(f"Error preparing batch: {e}", err=True)
        sys.exit(1)
        return

    if not file_pairs:
        click.echo("No file pairs found. Check directories and mapping.")
        return

    click.echo(f"  Found {len(file_pairs)} file pairs")
    split_count = sum(1 for p in file_pairs if p.is_split)
    if split_count:
        click.echo(f"  Split episodes: {split_count}")

    config_kwargs: Dict[str, Any] = {
        "workers": workers,
        "retries": retries,
        "timeout": timeout,
        "sample_rate": sample_rate,
        "channels": channels,
        "probe_interval": probe_interval,
    }
    if _accepts_kwarg(BatchConfig, "window"):
        config_kwargs["window"] = window
    if _accepts_kwarg(BatchConfig, "max_window"):
        config_kwargs["max_window"] = max_window

    config = BatchConfig(**config_kwargs)
    processor = BatchProcessor(
        config=config,
        progress_callback=print_progress,
    )

    if ShiftCalculator is None or Transcoder is None:
        click.echo(
            "Warning: ShiftCalculator/Transcoder module not available. "
            "Tasks will use fallback (no real calculation).",
            err=True,
        )

    try:
        results = processor.calc_batch(file_pairs, output_dir)
    except Exception as e:
        click.echo(f"Error running batch calc: {e}", err=True)
        sys.exit(1)
        return

    success = sum(1 for r in results if r.status.value == "success")
    failed = sum(1 for r in results if r.status.value == "failed")
    click.echo(f"\nDone: {success}/{len(results)} succeeded, {failed} failed")

    for r in results:
        if r.status.value == "failed":
            click.echo(f"  ✗ EP{r.episode}: {r.message}", err=True)

    if failed > 0:
        sys.exit(1)


# ---------------------------------------------------------------------------
# apply - single file shift application
# ---------------------------------------------------------------------------

@cli.command()
@click.option(
    "--input", "-i", "input_files", required=True, multiple=True,
    help="Input subtitle/audio/video file (repeatable for split-episode audio)",
)
@click.option("--shift", "-s", "shift_file", required=True, help="Shift file path")
@click.option("--output", "-o", required=True, help="Output file path")
@click.option(
    "--type", "-t", "file_type", default=None,
    type=click.Choice(["ass", "srt", "vtt", "audio", "video"]),
    help="File type (auto-detected if omitted)",
)
@click.option(
    "--time-offset", default=0.0, type=float,
    help="Additional time offset in seconds before shift lookup (for split episodes)",
)
@click.option(
    "--target-duration", default=None, type=click.FloatRange(min=0.0, min_open=True),
    help="Target B-side audio duration in seconds (>0) for tail pad/trim calibration",
)
@click.option(
    "--sample-rate", default=None, type=click.IntRange(min=MIN_SAMPLE_RATE),
    help="Output audio sample rate (>=12000; defaults to source rate)",
)
@click.option(
    "--channels", default=None, type=click.Choice(["mono", "stereo"]),
    help="Output audio channels (defaults to source channels)",
)
@click.option(
    "--bitrate", default="192k",
    help="Output audio bitrate for .m4a/.mp3 encoding (default: 192k)",
)
def apply(
    input_files,
    shift_file,
    output,
    file_type,
    time_offset,
    target_duration,
    sample_rate,
    channels,
    bitrate,
):
    """Apply shift values to a single file (or multi-part split audio)."""
    input_display = " + ".join(input_files)
    click.echo(f"Applying shift: {shift_file} → {input_display}")

    if not _validate_bitrate(bitrate):
        click.echo(f"Error: Invalid audio bitrate: {bitrate!r} (expected e.g. '192k')", err=True)
        sys.exit(1)
        return

    if not os.path.isfile(shift_file):
        click.echo(f"Error: Shift file not found: {shift_file}", err=True)
        sys.exit(1)
        return

    for inp in input_files:
        if not os.path.isfile(inp):
            click.echo(f"Error: Input file not found: {inp}", err=True)
            sys.exit(1)
            return

    try:
        segments = parse_shift_file(shift_file)
    except Exception as e:
        click.echo(f"Error reading shift file {shift_file}: {e}", err=True)
        sys.exit(1)
        return

    if not segments:
        click.echo(f"Error: No segments in shift file: {shift_file}", err=True)
        sys.exit(1)
        return

    detected_type = _detect_file_type(input_files[0])
    if file_type is None:
        if detected_type is None:
            click.echo(f"Error: Cannot determine file type for {input_files[0]}", err=True)
            sys.exit(1)
            return
        file_type = detected_type

    if len(input_files) > 1 and file_type != "audio":
        click.echo(
            f"Error: Multiple --input files are only supported for audio, got type '{file_type}'.",
            err=True,
        )
        sys.exit(1)
        return

    if apply_shift is None:
        click.echo(
            "Error: shift_applier module is not available. "
            "This command requires sushibee.core.shift_applier.",
            err=True,
        )
        sys.exit(1)
        return

    supports_file_type = _accepts_kwarg(apply_shift, "file_type")
    if not supports_file_type and detected_type is not None:
        compatible = (
            detected_type == file_type
            or {detected_type, file_type} <= {"srt", "vtt"}
        )
        if not compatible:
            ext = os.path.splitext(input_files[0])[1] or "(none)"
            click.echo(
                f"Error: --type '{file_type}' conflicts with input extension '{ext}' "
                f"(detected '{detected_type}').",
                err=True,
            )
            sys.exit(1)
            return

    apply_kwargs: Dict[str, Any] = {
        "input_path": list(input_files) if len(input_files) > 1 else input_files[0],
        "shift_file": shift_file,
        "output_path": output,
        "time_offset": time_offset,
    }
    if supports_file_type:
        apply_kwargs["file_type"] = file_type
    if file_type == "audio":
        apply_kwargs["target_duration"] = target_duration
        apply_kwargs["audio_bitrate"] = bitrate
        if sample_rate is not None:
            apply_kwargs["sample_rate"] = sample_rate
        if channels is not None:
            apply_kwargs["channels"] = 1 if channels == "mono" else 2

    try:
        result = apply_shift(**apply_kwargs)
    except Exception as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)
        return

    if not result.success:
        click.echo(f"Error: {result.error}", err=True)
        sys.exit(1)
        return

    click.echo(f"Output: {output}")
    click.echo(f"Applied {len(segments)} segments ({result.message})")


# ---------------------------------------------------------------------------
# apply-batch - batch shift application
# ---------------------------------------------------------------------------

@cli.command(name="apply-batch")
@click.option("--input-dir", "-i", required=True, help="Input directory")
@click.option("--shift-dir", "-s", required=True, help="Shift files directory")
@click.option("--output-dir", "-o", required=True, help="Output directory")
@click.option("--mapping", "-m", default=None, help="Mapping table JSON (for split episodes)")
@click.option("--workers", "-w", default=4, type=click.IntRange(1, 8), help="Parallel workers (1-8)")
@click.option("--retries", "-r", default=2, type=click.IntRange(0, 10), help="Retry attempts")
@click.option(
    "--type", "-t", "file_type", default="ass",
    type=click.Choice(["ass", "srt", "vtt", "audio", "video"]),
    help="File type to process",
)
@click.option(
    "--bitrate", default="192k",
    help="Output audio bitrate for audio batch mode (default: 192k)",
)
def apply_batch(input_dir, shift_dir, output_dir, mapping, workers, retries, file_type, bitrate):
    """Batch apply shift values to all matched files."""
    click.echo(f"Batch apply: {input_dir} + {shift_dir} → {output_dir}")
    click.echo(f"  Type: {file_type}, Workers: {workers}")

    if not _validate_bitrate(bitrate):
        click.echo(f"Error: Invalid audio bitrate: {bitrate!r} (expected e.g. '192k')", err=True)
        sys.exit(1)
        return

    if not os.path.isdir(input_dir):
        click.echo(f"Error: Input directory not found: {input_dir}", err=True)
        sys.exit(1)
        return
    if not os.path.isdir(shift_dir):
        click.echo(f"Error: Shift directory not found: {shift_dir}", err=True)
        sys.exit(1)
        return
    if mapping is not None and not os.path.isfile(mapping):
        click.echo(f"Error: Mapping file not found: {mapping}", err=True)
        sys.exit(1)
        return

    try:
        input_files = prepare_apply_batch(
            input_dir=input_dir,
            shift_dir=shift_dir,
            output_dir=output_dir,
            mapping_path=mapping,
            file_type=file_type,
            extensions=_EXTENSIONS_BY_TYPE.get(file_type),
        )
    except Exception as e:
        click.echo(f"Error preparing batch apply: {e}", err=True)
        sys.exit(1)
        return

    if not input_files:
        click.echo("No matched file pairs found.")
        return

    click.echo(f"  Found {len(input_files)} file pairs")

    config_kwargs: Dict[str, Any] = {
        "workers": workers,
        "retries": retries,
        "file_type": file_type,
    }
    if _accepts_kwarg(BatchConfig, "audio_bitrate"):
        config_kwargs["audio_bitrate"] = bitrate

    config = BatchConfig(**config_kwargs)
    processor = BatchProcessor(
        config=config,
        progress_callback=print_progress,
    )

    if apply_shift is None:
        click.echo(
            "Warning: shift_applier module not available. "
            "Tasks will use fallback (no real application).",
            err=True,
        )

    try:
        results = processor.apply_batch(input_files, output_dir, file_type)
    except Exception as e:
        click.echo(f"Error running batch apply: {e}", err=True)
        sys.exit(1)
        return

    success = sum(1 for r in results if r.status.value == "success")
    failed = sum(1 for r in results if r.status.value == "failed")
    click.echo(f"\nDone: {success}/{len(results)} succeeded, {failed} failed")

    for r in results:
        if r.status.value == "failed":
            click.echo(f"  ✗ {r.episode}: {r.message}", err=True)

    if failed > 0:
        sys.exit(1)


# ---------------------------------------------------------------------------
# transcode - single file transcoding
# ---------------------------------------------------------------------------

@cli.command()
@click.option("--input", "-i", "input_file", required=True, help="Input audio/video file")
@click.option("--output", "-o", required=True, help="Output WAV file path")
@click.option(
    "--sample-rate", "-r", default=MIN_SAMPLE_RATE, type=click.IntRange(min=MIN_SAMPLE_RATE),
    help="Sample rate (>=12000, default: 12000)",
)
@click.option("--channels", "-c", default="mono", type=click.Choice(["mono", "stereo"]))
def transcode(input_file, output, sample_rate, channels):
    """Transcode audio/video to WAV for sushi processing."""
    click.echo(f"Transcoding: {input_file} → {output}")
    click.echo(f"  Sample rate: {sample_rate}, Channels: {channels}")

    if Transcoder is None:
        click.echo(
            "Error: Transcoder module is not available yet. "
            "This command requires sushibee.core.transcoder.",
            err=True,
        )
        sys.exit(1)
        return

    if not os.path.isfile(input_file):
        click.echo(f"Error: Input file not found: {input_file}", err=True)
        sys.exit(1)
        return

    try:
        out_dir = os.path.dirname(os.path.abspath(output))
        os.makedirs(out_dir, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="sushibee_t_") as tmpdir:
            transcoder = Transcoder(
                cache_dir=tmpdir,
                sample_rate=sample_rate,
                channels=1 if channels == "mono" else 2,
            )
            result = transcoder.transcode(input_file, output_path=output)
        click.echo(f"Done: {result.wav_path} ({result.duration:.1f}s)")
    except Exception as e:
        click.echo(f"Error during transcoding: {e}", err=True)
        sys.exit(1)
        return


# ---------------------------------------------------------------------------
# mapping - mapping table utilities
# ---------------------------------------------------------------------------

@cli.command()
@click.option("--validate", "validate_path", default=None, help="Validate a mapping JSON file")
@click.option("--reverse", "reverse_path", default=None, help="Reverse a mapping JSON file")
@click.option("--output", "-o", default=None, help="Output file (for --reverse)")
def mapping(validate_path, reverse_path, output):
    """Validate or reverse a mapping table."""
    if validate_path and reverse_path:
        click.echo("Error: Cannot specify both --validate and --reverse.", err=True)
        sys.exit(1)
        return

    if validate_path:
        click.echo(f"Validating: {validate_path}")
        if not os.path.isfile(validate_path):
            click.echo(f"Error: Mapping file not found: {validate_path}", err=True)
            sys.exit(1)
            return

        try:
            mapping_data = load_mapping(validate_path)
            warnings = validate_mapping(mapping_data)
        except Exception as e:
            click.echo(f"Error loading mapping file: {e}", err=True)
            sys.exit(1)
            return

        if not warnings:
            click.echo("  ✓ Valid")
            entries = len(mapping_data)
            split = sum(1 for v in mapping_data.values() if isinstance(v, list) and len(v) > 1)
            click.echo(f"  Entries: {entries}, Split episodes: {split}")
        else:
            click.echo(f"  ✗ {len(warnings)} warning(s):")
            for w in warnings:
                click.echo(f"    - {w}")
            sys.exit(1)

    elif reverse_path:
        click.echo(f"Reversing: {reverse_path}")
        if not os.path.isfile(reverse_path):
            click.echo(f"Error: Mapping file not found: {reverse_path}", err=True)
            sys.exit(1)
            return

        try:
            mapping_data = load_mapping(reverse_path)
            reversed_map = reverse_mapping(mapping_data)
            if output:
                out_dir = os.path.dirname(os.path.abspath(output))
                os.makedirs(out_dir, exist_ok=True)
                with open(output, "w", encoding="utf-8") as f:
                    json.dump(reversed_map, f, indent=2, ensure_ascii=False)
                    f.write("\n")
                click.echo(f"  Written: {output} ({len(reversed_map)} entries)")
            else:
                click.echo(json.dumps(reversed_map, indent=2, ensure_ascii=False))
        except Exception as e:
            click.echo(f"Error reversing mapping file: {e}", err=True)
            sys.exit(1)
            return

    else:
        click.echo("Use --validate or --reverse. See: sushibee mapping --help")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    cli()
