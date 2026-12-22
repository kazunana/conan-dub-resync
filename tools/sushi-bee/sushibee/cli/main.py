"""
sushi-bee CLI entry point (click-based).

Usage:
    sushibee calc --src A.mp3 --dst B.m4a --output shifts/EP1.txt
    sushibee calc-batch --src-dir A/ --dst-dir B/ --mapping map.json --output-dir shifts/ --workers 5
    sushibee apply --input sub.ass --shift shifts/EP1.txt --output out/EP1.ass
    sushibee apply-batch --input-dir A/ --shift-dir shifts/ --output-dir out/ --workers 5 --type ass
    sushibee transcode --input in.m4a --output out.wav --sample-rate 12000
    sushibee mapping --validate map.json
    sushibee mapping --reverse a_to_b.json --output b_to_a.json
"""

from __future__ import annotations

import json
import os
import sys
from typing import Optional

import click

from sushibee.utils.file_naming import (
    load_mapping,
    validate_mapping,
    reverse_mapping,
    pair_files,
    parse_shift_file,
)
from sushibee.core.batch_processor import (
    BatchConfig,
    BatchProcessor,
    prepare_calc_batch,
    prepare_apply_batch,
    print_progress,
)

# Optional core module imports (may not be available yet)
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


# ---------------------------------------------------------------------------
# CLI group
# ---------------------------------------------------------------------------

@click.group()
@click.version_option(version="0.1.0", prog_name="sushibee")
def cli():
    """sushi-bee: audio sync offset calculation and application tool."""


# ---------------------------------------------------------------------------
# calc - single episode shift calculation
# ---------------------------------------------------------------------------

@cli.command()
@click.option("--src", "-s", required=True, help="Source (A) audio/video file")
@click.option("--dst", "-d", required=True, help="Destination (B) audio/video file")
@click.option("--output", "-o", required=True, help="Output shift file path")
@click.option("--sample-rate", default=12000, type=click.IntRange(min=12000),
              help="Sample rate for transcoding (>=12000, default: 12000)")
@click.option("--channels", default="mono", type=click.Choice(["mono", "stereo"]))
@click.option("--probe-interval", default=0.5, type=float, help="Probe interval in seconds (default: 0.5)")
@click.option("--window", default=30, type=int, help="Sushi search window in seconds (default: 30)")
@click.option("--max-window", default=60, type=int, help="Sushi max search window in seconds (default: 60)")
@click.option("--timeout", default=900, type=int, help="Timeout in seconds (default: 900)")
def calc(src, dst, output, sample_rate, channels, probe_interval, window, max_window, timeout):
    """Calculate shift value for a single source/destination pair."""
    click.echo(f"Calculating shift: {src} → {dst}")

    if ShiftCalculator is None:
        click.echo(
            "Error: ShiftCalculator module is not available. "
            "This command requires sushibee.core.shift_calculator.",
            err=True,
        )
        sys.exit(1)
        return

    try:
        from sushibee.core.transcoder import Transcoder
        from sushibee.utils.ffmpeg import probe_duration
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            transcoder = Transcoder(
                cache_dir=tmpdir,
                sample_rate=sample_rate,
                channels=1 if channels == "mono" else 2,
            )
            sushi_config = SushiConfig(
                probe_interval=probe_interval,
                timeout=timeout,
                window=window,
                max_window=max_window,
            )
            calculator = ShiftCalculator(config=sushi_config)

            # Transcode to WAV
            src_result = transcoder.transcode(src)
            src_wav = src_result.wav_path if hasattr(src_result, "wav_path") else str(src_result)
            if not src_wav or not os.path.exists(src_wav):
                click.echo(f"Error: failed to transcode {src}", err=True)
                sys.exit(1)
                return
            dst_result = transcoder.transcode(dst)
            dst_wav = dst_result.wav_path if hasattr(dst_result, "wav_path") else str(dst_result)
            if not dst_wav or not os.path.exists(dst_wav):
                click.echo(f"Error: failed to transcode {dst}", err=True)
                sys.exit(1)
                return

            result = calculator.calculate(
                src_wav=src_wav,
                dst_wav=dst_wav,
                work_dir=tmpdir,
                src_duration=probe_duration(src_wav),
                dst_duration=probe_duration(dst_wav),
            )
            segments = result.segments
    except Exception as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)
        return

    # Write shift file with full duration & valid-ratio metadata
    from sushibee.utils.file_naming import format_shift_file, extract_episode_number

    os.makedirs(os.path.dirname(output) or ".", exist_ok=True)
    ep_num = extract_episode_number(dst) or extract_episode_number(src) or "unknown"
    seg_tuples = [(s.start, s.end, s.shift) if hasattr(s, "start") else tuple(s) for s in segments]
    content = format_shift_file(
        segments=seg_tuples,
        episode=ep_num,
        src_duration=result.source_duration,
        dst_duration=result.dest_duration,
        valid_count=result.valid_count,
        total_count=result.total_count,
    )
    with open(output, "w", encoding="utf-8") as f:
        f.write(content)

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
@click.option("--sample-rate", default=12000, type=click.IntRange(min=12000),
              help="Sample rate for transcoding (>=12000, default: 12000)")
@click.option("--probe-interval", default=0.5, type=float, help="Probe interval in seconds (default: 0.5)")
@click.option("--timeout", default=900, type=int, help="Timeout per task in seconds (default: 900)")
def calc_batch(src_dir, dst_dir, mapping, output_dir, workers, retries, sample_rate, probe_interval, timeout):
    """Batch calculate shift values for all paired files."""
    click.echo(f"Batch calc: {src_dir} → {dst_dir}")
    click.echo(f"  Output: {output_dir}, Workers: {workers}, Retries: {retries}")

    # Prepare file pairs
    file_pairs = prepare_calc_batch(
        src_dir=src_dir,
        dst_dir=dst_dir,
        output_dir=output_dir,
        mapping_path=mapping,
    )

    if not file_pairs:
        click.echo("No file pairs found. Check directories and mapping.")
        return

    click.echo(f"  Found {len(file_pairs)} file pairs")
    split_count = sum(1 for p in file_pairs if p.is_split)
    if split_count:
        click.echo(f"  Split episodes: {split_count}")

    # Configure and run batch
    config = BatchConfig(
        workers=workers,
        retries=retries,
        timeout=timeout,
        sample_rate=sample_rate,
        probe_interval=probe_interval,
    )
    processor = BatchProcessor(
        config=config,
        progress_callback=print_progress,
    )

    if ShiftCalculator is None:
        click.echo(
            "Warning: ShiftCalculator module not available. "
            "Tasks will use fallback (no real calculation).",
            err=True,
        )

    results = processor.calc_batch(file_pairs, output_dir)

    # Summary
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
@click.option("--input", "-i", "input_file", required=True, help="Input subtitle/audio/video file")
@click.option("--shift", "-s", "shift_file", required=True, help="Shift file path")
@click.option("--output", "-o", required=True, help="Output file path")
@click.option("--type", "-t", "file_type", default=None,
              type=click.Choice(["ass", "srt", "vtt", "audio", "video"]),
              help="File type (auto-detected if omitted)")
@click.option("--time-offset", default=0.0, type=float,
              help="Additional time offset in seconds before shift lookup (for split episodes)")
@click.option("--target-duration", default=None, type=float,
              help="Target B-side audio duration in seconds for tail pad/trim calibration")
@click.option("--bitrate", default="192k",
              help="Output audio bitrate for .m4a/.mp3 encoding (default: 192k)")
def apply(input_file, shift_file, output, file_type, time_offset, target_duration, bitrate):
    """Apply shift values to a single file."""
    click.echo(f"Applying shift: {shift_file} → {input_file}")

    segments = parse_shift_file(shift_file)
    if not segments:
        click.echo(f"Error: No segments in shift file: {shift_file}", err=True)
        sys.exit(1)

    # Auto-detect file type
    if file_type is None:
        ext = os.path.splitext(input_file)[1].lower()
        if ext in (".ass", ".ssa"):
            file_type = "ass"
        elif ext == ".srt":
            file_type = "srt"
        elif ext == ".vtt":
            file_type = "vtt"
        elif ext in (".mp3", ".m4a", ".wav", ".flac", ".aac", ".ogg", ".wma"):
            file_type = "audio"
        elif ext in (".mp4", ".mkv", ".avi", ".mov", ".flv", ".webm", ".ts"):
            file_type = "video"
        else:
            click.echo(f"Error: Cannot determine file type for {input_file}", err=True)
            sys.exit(1)

    if apply_shift is not None:
        apply_kwargs = {
            "input_path": input_file,
            "shift_file": shift_file,
            "output_path": output,
            "time_offset": time_offset,
        }
        if file_type == "audio":
            apply_kwargs["target_duration"] = target_duration
            apply_kwargs["audio_bitrate"] = bitrate
        result = apply_shift(**apply_kwargs)
        if not result.success:
            click.echo(f"Error: {result.error}", err=True)
            sys.exit(1)
    else:
        click.echo(
            "Error: shift_applier module is not available. "
            "This command requires sushibee.core.shift_applier.",
            err=True,
        )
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
@click.option("--type", "-t", "file_type", default="ass",
              type=click.Choice(["ass", "srt", "vtt", "audio", "video"]),
              help="File type to process")
def apply_batch(input_dir, shift_dir, output_dir, mapping, workers, retries, file_type):
    """Batch apply shift values to all matched files."""
    click.echo(f"Batch apply: {input_dir} + {shift_dir} → {output_dir}")
    click.echo(f"  Type: {file_type}, Workers: {workers}")

    input_files = prepare_apply_batch(
        input_dir=input_dir,
        shift_dir=shift_dir,
        output_dir=output_dir,
        mapping_path=mapping,
        file_type=file_type,
    )

    if not input_files:
        click.echo("No matched file pairs found.")
        return

    click.echo(f"  Found {len(input_files)} file pairs")

    config = BatchConfig(
        workers=workers,
        retries=retries,
    )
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

    results = processor.apply_batch(input_files, output_dir, file_type)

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
@click.option("--input", "-i", required=True, help="Input audio/video file")
@click.option("--output", "-o", required=True, help="Output WAV file path")
@click.option("--sample-rate", "-r", default=12000, type=click.Choice([12000, 16000, 44100, 48000]),
              help="Sample rate (>=12000, default: 12000)")
@click.option("--channels", "-c", default="mono", type=click.Choice(["mono", "stereo"]))
def transcode(input, output, sample_rate, channels):
    """Transcode audio/video to WAV for sushi processing."""
    click.echo(f"Transcoding: {input} → {output}")
    click.echo(f"  Sample rate: {sample_rate}, Channels: {channels}")

    if Transcoder is not None:
        try:
            import tempfile

            transcoder = Transcoder(
                cache_dir=tempfile.mkdtemp(prefix="sushibee_t_"),
                sample_rate=sample_rate,
                channels=1 if channels == "mono" else 2,
            )
            result = transcoder.transcode(input, output_path=output)
            click.echo(f"Done: {result.wav_path} ({result.duration:.1f}s)")
        except Exception as e:
            click.echo(f"Error during transcoding: {e}", err=True)
            sys.exit(1)
            return
    else:
        click.echo(
            "Error: Transcoder module is not available yet. "
            "This command requires sushibee.core.transcoder.",
            err=True,
        )
        sys.exit(1)
        return

    click.echo(f"Done: {output}")


# ---------------------------------------------------------------------------
# mapping - mapping table utilities
# ---------------------------------------------------------------------------

@cli.command()
@click.option("--validate", "validate_path", default=None, help="Validate a mapping JSON file")
@click.option("--reverse", "reverse_path", default=None, help="Reverse a mapping JSON file")
@click.option("--output", "-o", default=None, help="Output file (for --reverse)")
def mapping(validate_path, reverse_path, output):
    """Validate or reverse a mapping table."""
    if validate_path:
        click.echo(f"Validating: {validate_path}")
        mapping_data = load_mapping(validate_path)
        warnings = validate_mapping(mapping_data)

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
        mapping_data = load_mapping(reverse_path)
        reversed_map = reverse_mapping(mapping_data)

        if output:
            os.makedirs(os.path.dirname(output) or ".", exist_ok=True)
            with open(output, "w", encoding="utf-8") as f:
                json.dump(reversed_map, f, indent=2, ensure_ascii=False)
            click.echo(f"  Written: {output} ({len(reversed_map)} entries)")
        else:
            click.echo(json.dumps(reversed_map, indent=2, ensure_ascii=False))

    else:
        click.echo("Use --validate or --reverse. See: sushibee mapping --help")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    cli()
