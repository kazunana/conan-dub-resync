"""Subtitle & Bilibili Danmaku alignment, normalization, and reference diff engine.

Implements docs/03-subtitle-danmaku-sync.md deterministically (zero AI/LLM):
  - Multi-part split-episode merging with exact cumulative ``time_offset``
    (part i > 0 sums exact durations of parts 0..i-1).
  - Segment shift lookup matching audio timeline (``t_dst = t_src + shift``).
  - Cut-zone & boundary cleanup:
      * Drops events completely before 0s (``end_dst <= 0``)
      * Clamps partial leading events to 0.00s
      * Drops events falling into excised negative-jump cut zones (prevents
        pile-up at segment seams or 0:00!)
      * Drops/clamps events past ``target_duration`` (B-side exact duration).
  - ASS 1920x1080 canvas normalization:
      * Scales ``PlayResX/Y``, ``Fontsize``, ``MarginL/R/V``, ``Outline``,
        ``Shadow``, and override tags ``\\pos(x,y)`` / ``\\move(x1,y1,x2,y2,...)``.
      * Preserves ``\\move`` animation timing relative to event duration.
  - Cross-check / diff against Netflix reference subtitles (``.sushi.ass``/``.ass``)
    to report missing segments (recap, OP/ED, title cards, OCR gaps).
  - Exports both ``.ass`` and plain ``.srt``.
"""

from __future__ import annotations

import codecs
import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from sushibee.core.shift_applier import TimelineAction, plan_audio_timeline
from sushibee.models.config import ShiftData, ShiftSegment, parse_shift_file
from sushibee.utils.ass_parser import (
    AssEvent,
    AssScript,
    ass_time_to_seconds,
    seconds_to_ass_time,
)
from sushibee.utils.srt_parser import (
    SrtEvent,
    SrtScript,
    seconds_to_srt_time,
)

TARGET_RES_X = 1920
TARGET_RES_Y = 1080

# Clean cross-platform CJK fallback font for normalized subtitles
DEFAULT_CJK_FONT = "Noto Sans CJK TC"

_POS_RE = re.compile(r"\\pos\(\s*([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?)\s*\)")
_MOVE_RE = re.compile(
    r"\\move\(\s*([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?)\s*,"
    r"\s*([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?)"
    r"(?:\s*,\s*([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?))?\s*\)"
)
_ASS_TAGS_RE = re.compile(r"\{[^}]*\}")


@dataclass
class SyncStats:
    """Statistics produced by subtitle or danmaku synchronization."""

    input_files: List[str] = field(default_factory=list)
    total_input_events: int = 0
    kept_events: int = 0
    dropped_negative: int = 0
    dropped_cut_zone: int = 0
    dropped_over_tail: int = 0
    dropped_degenerate: int = 0
    zero_sec_cluster_count: int = 0  # events starting in [0, 0.05s] (danmaku explosion check)
    play_res_src: Tuple[int, int] = (TARGET_RES_X, TARGET_RES_Y)
    play_res_dst: Tuple[int, int] = (TARGET_RES_X, TARGET_RES_Y)
    output_ass: Optional[str] = None
    output_srt: Optional[str] = None
    ref_diff: Optional[Dict] = None


# ----------------------------------------------------------------------
# Source-to-destination mapping consistent with plan_audio_timeline
# ----------------------------------------------------------------------

def _build_kept_source_slices(
    shift_data: ShiftData,
    src_duration: Optional[float],
    target_duration: Optional[float],
    fallback_ranges: Optional[Sequence[Tuple[float, float]]] = None,
) -> List[TimelineAction]:
    """Build exact kept source slices using the SAME timeline planner as audio."""
    est_src_dur = src_duration or shift_data.src_duration
    if not est_src_dur or est_src_dur <= 0:
        est_src_dur = max((s.end for s in shift_data.segments), default=3600.0) + 60.0
    eff_fb = fallback_ranges if fallback_ranges is not None else shift_data.fallback_ranges
    actions = plan_audio_timeline(
        shift_data.segments,
        src_duration=est_src_dur,
        target_duration=target_duration,
        fallback_ranges=eff_fb,
    )
    return [a for a in actions if a.kind == "slice"]


def _map_interval_via_slices(
    src_start: float,
    src_end: float,
    slices: Sequence[TimelineAction],
    shift_data: ShiftData,
    target_duration: Optional[float],
) -> Tuple[Optional[Tuple[float, float]], str]:
    """Map source interval ``[src_start, src_end]`` onto B-side timeline.

    Returns ``((dst_start, dst_end), "kept")`` or ``(None, drop_reason)``.
    Uses the exact kept slices from ``plan_audio_timeline`` so events inside
    excised cut zones (negative jumps) are cleanly dropped instead of piling up
    at segment seams.
    """
    if not slices:
        s_shift = shift_data.get_shift(src_start)
        e_shift = shift_data.get_shift(src_end)
        dst_s = src_start + s_shift
        dst_e = src_end + e_shift
        if dst_e <= 0.0:
            return None, "negative"
        dst_s = max(0.0, dst_s)
        if target_duration and dst_s >= target_duration:
            return None, "over_tail"
        if target_duration:
            dst_e = min(dst_e, target_duration)
        if dst_e <= dst_s + 0.01:
            return None, "degenerate"
        return (dst_s, dst_e), "kept"

    # Check if event ended before the very first kept source sample (leading trim)
    if src_end <= slices[0].src_start:
        return None, "negative"

    # Find overlapping kept slice(s)
    overlaps: List[Tuple[float, float]] = []
    for sl in slices:
        ov_s = max(src_start, sl.src_start)
        ov_e = min(src_end, sl.src_end)
        if ov_e > ov_s:
            overlaps.append((ov_s + sl.shift, ov_e + sl.shift))

    if not overlaps:
        # Either completely past the end or completely inside an excised cut zone
        if src_start >= slices[-1].src_end:
            return None, "over_tail"
        return None, "cut_zone"

    # Choose the primary overlap (longest overlap) to keep event timing crisp
    # and prevent spanning across an excised jump with wildly wrong duration.
    best_dst_s, best_dst_e = max(overlaps, key=lambda p: p[1] - p[0])

    # Preserve original event duration if it started cleanly inside a slice and
    # was not clipped by an internal jump, capped at target_duration.
    if best_dst_e <= 0.0:
        return None, "negative"
    best_dst_s = max(0.0, best_dst_s)
    if target_duration is not None and target_duration > 0:
        if best_dst_s >= target_duration:
            return None, "over_tail"
        best_dst_e = min(best_dst_e, target_duration)

    if best_dst_e <= best_dst_s + 0.01:
        return None, "degenerate"

    return (best_dst_s, best_dst_e), "kept"


# ----------------------------------------------------------------------
# ASS canvas scaling (1920x1080)
# ----------------------------------------------------------------------

def _extract_play_res(header_lines: Sequence[str]) -> Tuple[int, int]:
    res_x = 0
    res_y = 0
    for ln in header_lines:
        low = ln.strip().lower()
        if low.startswith("playresx:"):
            try:
                res_x = int(float(ln.split(":", 1)[1].strip()))
            except ValueError:
                pass
        elif low.startswith("playresy:"):
            try:
                res_y = int(float(ln.split(":", 1)[1].strip()))
            except ValueError:
                pass
    if res_x <= 0 or res_y <= 0:
        # Default ASS legacy virtual resolution when omitted is 384x288
        return (res_x or 384, res_y or 288)
    return (res_x, res_y)


def _scale_ass_header(
    header_lines: Sequence[str],
    *,
    target_x: int = TARGET_RES_X,
    target_y: int = TARGET_RES_Y,
    normalize_font: Optional[str] = None,
) -> Tuple[List[str], float, float, Tuple[int, int]]:
    src_x, src_y = _extract_play_res(header_lines)
    sx = target_x / float(src_x)
    sy = target_y / float(src_y)
    # Uniform font/stroke scale uses vertical axis (standard ASS renderer rule)
    sf = sy

    out: List[str] = []
    has_playresx = False
    has_playresy = False
    style_cols: List[str] = []
    in_styles = False

    for ln in header_lines:
        stripped = ln.strip()
        low = stripped.lower()

        if low.startswith("["):
            in_styles = low == "[v4+ styles]"

        if low.startswith("playresx:"):
            out.append(f"PlayResX: {target_x}")
            has_playresx = True
            continue
        if low.startswith("playresy:"):
            out.append(f"PlayResY: {target_y}")
            has_playresy = True
            continue

        if in_styles and low.startswith("format:"):
            style_cols = [c.strip().lower() for c in stripped.split(":", 1)[1].split(",")]
            out.append(ln)
            continue

        if in_styles and low.startswith("style:") and style_cols:
            prefix, rest = ln.split(":", 1)
            fields = rest.split(",")
            if len(fields) >= len(style_cols):
                def _scale_col(col_name: str, factor: float, is_int: bool = False) -> None:
                    if col_name in style_cols:
                        idx = style_cols.index(col_name)
                        try:
                            val = float(fields[idx].strip()) * factor
                            fields[idx] = str(int(round(val))) if is_int else f"{val:.2f}".rstrip("0").rstrip(".")
                        except ValueError:
                            pass

                if abs(sf - 1.0) > 1e-4 or abs(sx - 1.0) > 1e-4:
                    _scale_col("fontsize", sf, is_int=False)
                    _scale_col("outline", sf, is_int=False)
                    _scale_col("shadow", sf, is_int=False)
                    _scale_col("marginl", sx, is_int=True)
                    _scale_col("marginr", sx, is_int=True)
                    _scale_col("marginv", sy, is_int=True)
                if normalize_font and "fontname" in style_cols:
                    idx = style_cols.index("fontname")
                    # Preserve explicit CJK font if already sensible; replace garbled/empty
                    cur_font = fields[idx].strip()
                    if not cur_font or cur_font.lower() in ("arial", "sans-serif", "default"):
                        fields[idx] = normalize_font
                out.append(f"{prefix}:{','.join(fields)}")
                continue

        out.append(ln)

    # Inject PlayResX/PlayResY into [Script Info] if missing
    if not (has_playresx and has_playresy):
        insert_idx = 1 if (out and out[0].strip().lower() == "[script info]") else 0
        if not has_playresy:
            out.insert(insert_idx, f"PlayResY: {target_y}")
        if not has_playresx:
            out.insert(insert_idx, f"PlayResX: {target_x}")

    return out, sx, sy, (src_x, src_y)


def _scale_override_coords(rest: str, sx: float, sy: float) -> str:
    """Scale ``\\pos(x,y)`` and ``\\move(x1,y1,x2,y2[,t1,t2])`` coordinates."""
    if abs(sx - 1.0) < 1e-4 and abs(sy - 1.0) < 1e-4:
        return rest

    def _repl_pos(m: re.Match) -> str:
        x = float(m.group(1)) * sx
        y = float(m.group(2)) * sy
        return f"\\pos({x:.1f},{y:.1f})"

    def _repl_move(m: re.Match) -> str:
        x1 = float(m.group(1)) * sx
        y1 = float(m.group(2)) * sy
        x2 = float(m.group(3)) * sx
        y2 = float(m.group(4)) * sy
        if m.group(5) is not None and m.group(6) is not None:
            return f"\\move({x1:.1f},{y1:.1f},{x2:.1f},{y2:.1f},{m.group(5)},{m.group(6)})"
        return f"\\move({x1:.1f},{y1:.1f},{x2:.1f},{y2:.1f})"

    rest = _POS_RE.sub(_repl_pos, rest)
    rest = _MOVE_RE.sub(_repl_move, rest)
    return rest


def _extract_plain_text_from_ass_rest(rest: str) -> str:
    """Extract dialogue text (field 10) from AssEvent.rest and strip ASS tags."""
    # AssEvent.rest = Style,Name,MarginL,MarginR,MarginV,Effect,Text (6 commas before Text)
    parts = rest.split(",", 6)
    text = parts[6] if len(parts) >= 7 else rest
    text = _ASS_TAGS_RE.sub("", text)
    text = text.replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " ")
    return text.strip()


def _dedupe_consecutive_ocr_events(events: List[AssEvent]) -> List[AssEvent]:
    """Merge/remove duplicate identical consecutive OCR subtitle frames."""
    if not events:
        return events
    cleaned: List[AssEvent] = []
    for ev in events:
        txt = _extract_plain_text_from_ass_rest(ev.rest)
        if not txt:
            continue
        if cleaned:
            prev = cleaned[-1]
            prev_txt = _extract_plain_text_from_ass_rest(prev.rest)
            if txt == prev_txt and abs(ev.start - prev.end) <= 0.08:
                cleaned[-1] = AssEvent(
                    kind=prev.kind,
                    layer=prev.layer,
                    start=prev.start,
                    end=max(prev.end, ev.end),
                    rest=prev.rest,
                )
                continue
        cleaned.append(ev)
    return cleaned


# ----------------------------------------------------------------------
# Public sync APIs
# ----------------------------------------------------------------------

def sync_ass_parts(
    input_ass_files: Sequence[str],
    shift_file: str,
    output_ass_path: str,
    *,
    part_durations: Optional[Sequence[float]] = None,
    src_duration: Optional[float] = None,
    target_duration: Optional[float] = None,
    output_srt_path: Optional[str] = None,
    scale_to_1080p: bool = True,
    dedupe_ocr: bool = False,
    is_danmaku: bool = False,
    normalize_font: Optional[str] = DEFAULT_CJK_FONT,
    speed_ratio: float = 1.0,
) -> SyncStats:
    """Merge & shift one or more ASS files (subtitles or Bilibili danmaku) to B-side."""
    shift_data = parse_shift_file(shift_file)
    eff_target = target_duration if target_duration is not None else shift_data.dst_duration
    eff_src = src_duration
    if eff_src is None and part_durations:
        eff_src = sum(part_durations)
    if eff_src is not None and speed_ratio > 0:
        eff_src = eff_src / speed_ratio
    slices = _build_kept_source_slices(shift_data, eff_src, eff_target)

    stats = SyncStats(
        input_files=list(input_ass_files),
        output_ass=output_ass_path,
        output_srt=output_srt_path,
    )

    scaled_header: Optional[List[str]] = None
    sx = sy = 1.0
    shifted_events: List[AssEvent] = []
    time_offset = 0.0

    for idx, ass_path in enumerate(input_ass_files):
        if idx > 0:
            if part_durations is None or idx - 1 >= len(part_durations):
                raise ValueError("part_durations must be provided when merging multiple ASS files")
            time_offset += float(part_durations[idx - 1])

        script = AssScript.from_file(ass_path)
        if scaled_header is None:
            if scale_to_1080p:
                scaled_header, sx, sy, src_res = _scale_ass_header(
                    script.header,
                    normalize_font=None if is_danmaku else normalize_font,
                )
                stats.play_res_src = src_res
                stats.play_res_dst = (TARGET_RES_X, TARGET_RES_Y)
            else:
                scaled_header = list(script.header)
                src_res = _extract_play_res(script.header)
                stats.play_res_src = src_res
                stats.play_res_dst = src_res

        for ev in script.events:
            stats.total_input_events += 1
            if ev.kind.lower() != "dialogue" and is_danmaku:
                continue
            src_s = (ev.start + time_offset) / speed_ratio
            src_e = (ev.end + time_offset) / speed_ratio
            if src_e <= src_s:
                stats.dropped_degenerate += 1
                continue

            mapped, reason = _map_interval_via_slices(
                src_s, src_e, slices, shift_data, eff_target
            )
            if mapped is None:
                if reason == "negative":
                    stats.dropped_negative += 1
                elif reason == "cut_zone":
                    stats.dropped_cut_zone += 1
                elif reason == "over_tail":
                    stats.dropped_over_tail += 1
                else:
                    stats.dropped_degenerate += 1
                continue

            dst_s, dst_e = mapped
            # For danmaku, drop events pushed right onto 0.00s by a head trim
            if is_danmaku and src_s + shift_data.get_shift(src_s) < -0.5 and dst_s <= 0.05:
                stats.dropped_negative += 1
                continue

            new_rest = _scale_override_coords(ev.rest, sx, sy) if scale_to_1080p else ev.rest
            shifted_events.append(
                AssEvent(
                    kind=ev.kind,
                    layer=ev.layer,
                    start=dst_s,
                    end=dst_e,
                    rest=new_rest,
                )
            )

    shifted_events.sort(key=lambda e: (e.start, e.end))
    if dedupe_ocr:
        shifted_events = _dedupe_consecutive_ocr_events(shifted_events)

    stats.kept_events = len(shifted_events)
    stats.zero_sec_cluster_count = sum(1 for e in shifted_events if e.start <= 0.05)

    os.makedirs(os.path.dirname(os.path.abspath(output_ass_path)), exist_ok=True)
    out_script = AssScript(header=scaled_header or [], events=shifted_events)
    out_script.save_to_file(output_ass_path)

    if output_srt_path:
        os.makedirs(os.path.dirname(os.path.abspath(output_srt_path)), exist_ok=True)
        srt_events: List[SrtEvent] = []
        seq = 1
        for ev in shifted_events:
            if ev.kind.lower() != "dialogue":
                continue
            txt = _extract_plain_text_from_ass_rest(ev.rest)
            if not txt:
                continue
            srt_events.append(SrtEvent(index=seq, start=ev.start, end=ev.end, text=txt))
            seq += 1
        SrtScript(events=srt_events).save_to_file(output_srt_path)

    return stats


def sync_srt_parts(
    input_srt_files: Sequence[str],
    shift_file: str,
    output_srt_path: str,
    *,
    part_durations: Optional[Sequence[float]] = None,
    src_duration: Optional[float] = None,
    target_duration: Optional[float] = None,
    output_ass_path: Optional[str] = None,
    speed_ratio: float = 1.0,
) -> SyncStats:
    """Merge & shift one or more SRT subtitle files onto the B-side timeline."""
    shift_data = parse_shift_file(shift_file)
    eff_target = target_duration if target_duration is not None else shift_data.dst_duration
    eff_src = src_duration or (sum(part_durations) if part_durations else None)
    if eff_src is not None and speed_ratio > 0:
        eff_src = eff_src / speed_ratio
    slices = _build_kept_source_slices(shift_data, eff_src, eff_target)

    stats = SyncStats(
        input_files=list(input_srt_files),
        output_srt=output_srt_path,
        output_ass=output_ass_path,
    )

    shifted: List[SrtEvent] = []
    time_offset = 0.0

    for idx, srt_path in enumerate(input_srt_files):
        if idx > 0:
            if part_durations is None or idx - 1 >= len(part_durations):
                raise ValueError("part_durations required for multi-part SRT")
            time_offset += float(part_durations[idx - 1])

        script = SrtScript.from_file(srt_path)
        for ev in script.events:
            stats.total_input_events += 1
            src_s = (ev.start + time_offset) / speed_ratio
            src_e = (ev.end + time_offset) / speed_ratio
            mapped, reason = _map_interval_via_slices(
                src_s, src_e, slices, shift_data, eff_target
            )
            if mapped is None:
                if reason == "negative":
                    stats.dropped_negative += 1
                elif reason == "cut_zone":
                    stats.dropped_cut_zone += 1
                elif reason == "over_tail":
                    stats.dropped_over_tail += 1
                else:
                    stats.dropped_degenerate += 1
                continue
            shifted.append(SrtEvent(index=0, start=mapped[0], end=mapped[1], text=ev.text))

    shifted.sort(key=lambda e: (e.start, e.end))
    for i, ev in enumerate(shifted, start=1):
        ev.index = i

    stats.kept_events = len(shifted)
    stats.zero_sec_cluster_count = sum(1 for e in shifted if e.start <= 0.05)

    os.makedirs(os.path.dirname(os.path.abspath(output_srt_path)), exist_ok=True)
    SrtScript(events=shifted).save_to_file(output_srt_path)

    if output_ass_path:
        header = [
            "[Script Info]",
            "Title: Aligned TW Subtitle",
            "ScriptType: v4.00+",
            f"PlayResX: {TARGET_RES_X}",
            f"PlayResY: {TARGET_RES_Y}",
            "ScaledBorderAndShadow: yes",
            "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
            f"Style: Default,{DEFAULT_CJK_FONT},62,&H00FFFFFF,&H000000FF,&H00101010,&H80000000,-1,0,0,0,100,100,0,0,1,3,1.5,2,60,60,42,1",
            "",
            "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        ]
        ass_events = [
            AssEvent(
                kind="Dialogue",
                layer="0",
                start=ev.start,
                end=ev.end,
                rest=f"Default,,0,0,0,,{ev.text.replace(chr(10), r'\\N')}",
            )
            for ev in shifted
        ]
        os.makedirs(os.path.dirname(os.path.abspath(output_ass_path)), exist_ok=True)
        AssScript(header=header, events=ass_events).save_to_file(output_ass_path)

    return stats


def diff_against_reference_ass(
    aligned_ass_path: str,
    reference_ass_path: str,
    *,
    overlap_tolerance: float = 0.6,
) -> Dict:
    """Compare aligned TW ASS against a Netflix reference ASS (e.g. ``.sushi.ass``).

    Reports coverage ratio and lists unmatched reference intervals (such as
    missing OP/ED lyrics, title cards, recap, or OCR dropouts) without blindly
    overwriting Taiwanese dub terminology.
    """
    tw_script = AssScript.from_file(aligned_ass_path)
    ref_script = AssScript.from_file(reference_ass_path)

    tw_spans = [
        (ev.start, ev.end)
        for ev in tw_script.events
        if ev.kind.lower() == "dialogue" and _extract_plain_text_from_ass_rest(ev.rest)
    ]
    ref_dialogues = [
        (ev.start, ev.end, _extract_plain_text_from_ass_rest(ev.rest))
        for ev in ref_script.events
        if ev.kind.lower() == "dialogue" and _extract_plain_text_from_ass_rest(ev.rest)
    ]
    # Guard: some *.m4a.sushi.ass files in 1-123 are shifted Bilibili danmaku (>2500 lines)
    if len(ref_dialogues) > 2500:
        return {
            "reference_file": os.path.basename(reference_ass_path),
            "skipped_reason": f"reference file has {len(ref_dialogues)} events (looks like danmaku, not dialogue subtitles)",
            "tw_dialogue_count": len(tw_spans),
            "ref_dialogue_count": len(ref_dialogues),
        }

    matched = 0
    missing_samples: List[Dict] = []
    for rs, re_, rtxt in ref_dialogues:
        hit = any(
            (ts <= re_ + overlap_tolerance and te >= rs - overlap_tolerance)
            for ts, te in tw_spans
        )
        if hit:
            matched += 1
        elif len(missing_samples) < 25:
            missing_samples.append({
                "start": round(rs, 2),
                "end": round(re_, 2),
                "ref_text": rtxt[:80],
            })

    total_ref = len(ref_dialogues)
    coverage = (matched / total_ref) if total_ref > 0 else 1.0
    return {
        "reference_file": os.path.basename(reference_ass_path),
        "tw_dialogue_count": len(tw_spans),
        "ref_dialogue_count": total_ref,
        "matched_ref_count": matched,
        "coverage_ratio": round(coverage, 4),
        "unmatched_ref_count": total_ref - matched,
        "missing_samples": missing_samples,
    }


# ----------------------------------------------------------------------
# Deterministic Subtitle Calibration (OCR Lag Removal, Dropout Rescue,
# and B-side Fallback Preview Splicing — Zero AI/LLM)
# ----------------------------------------------------------------------

def _group_utterance_bursts(
    spans: Sequence[Tuple[float, float]],
    gap_threshold: float = 0.55,
) -> List[Tuple[float, float, List[int]]]:
    """Group consecutive subtitle spans separated by ``< gap_threshold`` into utterance bursts.

    Each burst is ``(burst_start, burst_end, [event_indices...])``.
    Comparing burst onsets between OCR and ASR/REF is completely invariant to
    different line-splitting styles (e.g., OCR splitting one ASR sentence into
    2-3 short lines).
    """
    if not spans:
        return []
    ordered = sorted(enumerate(spans), key=lambda x: (x[1][0], x[1][1]))
    bursts: List[Tuple[float, float, List[int]]] = []
    cur_s, cur_e = ordered[0][1]
    cur_idxs = [ordered[0][0]]
    for idx, (s, e) in ordered[1:]:
        if s <= cur_e + gap_threshold:
            cur_e = max(cur_e, e)
            cur_idxs.append(idx)
        else:
            bursts.append((cur_s, cur_e, cur_idxs))
            cur_s, cur_e = s, e
            cur_idxs = [idx]
    bursts.append((cur_s, cur_e, cur_idxs))
    return bursts


def _estimate_burst_lag_sec(
    ocr_spans: Sequence[Tuple[float, float]],
    anchor_spans: Sequence[Tuple[float, float]],
    *,
    min_lag: float = -0.45,
    max_lag: float = 1.40,
    min_matches: int = 12,
) -> Tuple[Optional[float], int, Optional[float]]:
    """Estimate robust global lag ``dt = ocr_start - anchor_start`` (seconds).

    Positive ``dt`` means OCR cues appear LATE relative to the anchor and must
    be shifted earlier by ``-dt``.  Returns ``(median_lag, match_count, mad_sec)``.
    """
    ocr_bursts = _group_utterance_bursts(ocr_spans)
    anc_bursts = _group_utterance_bursts(anchor_spans)
    if not ocr_bursts or not anc_bursts:
        return None, 0, None

    diffs: List[float] = []
    j = 0
    n_anc = len(anc_bursts)
    for os_, oe_, _ in ocr_bursts:
        while j < n_anc and anc_bursts[j][0] < os_ - max_lag - 0.5:
            j += 1
        best_dt: Optional[float] = None
        best_score = float("inf")
        for k in range(max(0, j - 1), min(n_anc, j + 5)):
            as_, ae_, _ = anc_bursts[k]
            dt = os_ - as_
            if dt < min_lag or dt > max_lag:
                continue
            # Require actual temporal overlap between the bursts (after rough tolerance)
            if min(oe_, ae_) + 0.6 < max(os_, as_):
                continue
            score = abs(dt)
            if score < best_score:
                best_score = score
                best_dt = dt
        if best_dt is not None:
            diffs.append(best_dt)

    if len(diffs) < min_matches:
        return None, len(diffs), None

    diffs.sort()
    mid = len(diffs) // 2
    med = diffs[mid] if len(diffs) % 2 == 1 else 0.5 * (diffs[mid - 1] + diffs[mid])
    abs_dev = sorted(abs(d - med) for d in diffs)
    mad = abs_dev[len(abs_dev) // 2]
    return float(med), len(diffs), float(mad)


def _estimate_vad_lag_sec(
    ocr_spans: Sequence[Tuple[float, float]],
    audio_path: str,
    *,
    max_shift_sec: float = 1.2,
) -> Optional[float]:
    """Fallback lag estimator: cross-correlate subtitle activity curve against speech-band audio energy."""
    import subprocess
    import numpy as np

    if not ocr_spans or not audio_path or not os.path.exists(audio_path):
        return None
    try:
        sr = 8000
        cmd = [
            "ffmpeg", "-v", "error", "-i", audio_path,
            "-af", "highpass=f=220,lowpass=f=3400",
            "-ac", "1", "-ar", str(sr), "-f", "f32le", "pipe:1",
        ]
        raw = subprocess.run(cmd, capture_output=True, check=True, timeout=60).stdout
        sig = np.frombuffer(raw, dtype=np.float32)
        if len(sig) < sr * 30:
            return None
        hop = int(0.05 * sr)  # 20 Hz frame grid (50ms resolution)
        n_frames = len(sig) // hop
        frames = sig[: n_frames * hop].reshape(n_frames, hop)
        rms = np.sqrt(np.mean(frames ** 2, axis=1))
        thr = float(np.percentile(rms, 45))
        speech = (rms > max(thr, 0.008)).astype(np.float32)
        # Positive onset derivative highlights start of speech lines
        speech_onset = np.maximum(0.0, np.diff(speech, prepend=0.0))

        sub_act = np.zeros(n_frames, dtype=np.float32)
        sub_onset = np.zeros(n_frames, dtype=np.float32)
        fps = 20.0
        for s, e in ocr_spans:
            i0 = max(0, min(n_frames - 1, int(round(s * fps))))
            i1 = max(i0 + 1, min(n_frames, int(round(e * fps))))
            sub_act[i0:i1] = 1.0
            sub_onset[i0] = 1.0

        # Smooth slightly (150ms kernel)
        kernel = np.array([0.25, 0.5, 0.25], dtype=np.float32)
        s_env = np.convolve(speech_onset, kernel, mode="same")
        t_env = np.convolve(sub_onset, kernel, mode="same")

        max_k = int(round(max_shift_sec * fps))
        best_k = 0
        best_val = -1.0
        # Evaluate lag k > 0 meaning OCR is LATE by k frames (shift OCR earlier by k)
        for k in range(-int(0.4 * fps), max_k + 1):
            if k >= 0:
                val = float(np.dot(t_env[k:], s_env[: n_frames - k])) + 0.3 * float(np.dot(sub_act[k:], speech[: n_frames - k]))
            else:
                kk = -k
                val = float(np.dot(t_env[: n_frames - kk], s_env[kk:])) + 0.3 * float(np.dot(sub_act[: n_frames - kk], speech[kk:]))
            if val > best_val:
                best_val = val
                best_k = k
        return float(best_k / fps)
    except Exception:
        return None


def _is_likely_op_ed_asr_hallucination(ev_start: float, ev_end: float, dur_b: float, text: str) -> bool:
    """Filter obvious Whisper singing hallucinations during OP/ED when supplementing OCR gaps."""
    dur = ev_end - ev_start
    if dur > 8.5 or dur < 0.2:
        return True
    if not text or len(text.strip()) <= 1:
        return True
    # Common Japanese/English romaji Whisper lyric artifacts during OP/ED windows
    in_op = 16.0 <= ev_start <= 112.0
    in_ed = dur_b > 600.0 and (dur_b - 135.0) <= ev_start <= (dur_b - 48.0)
    if (in_op or in_ed) and (dur > 5.0 or re.search(r"[A-Za-z]{4,}", text)):
        return True
    return False


def calibrate_subtitles_deterministic(
    aligned_ass_path: str,
    output_ass_path: str,
    *,
    output_srt_path: Optional[str] = None,
    asr_aligned_srt_path: Optional[str] = None,
    ref_ass_path: Optional[str] = None,
    b_tw_audio_path: Optional[str] = None,
    fallback_ranges: Sequence[Tuple[float, float]] = (),
    is_ocr_source: bool = True,
    target_duration: Optional[float] = None,
    local_snap_window: float = 0.40,
    end_linger_sec: float = 0.22,
    min_readable_dur_sec: float = 0.90,
    min_cue_gap_sec: float = 0.04,
) -> Dict:
    """Calibrate aligned Taiwanese subtitles deterministically (Zero AI/LLM).

    Performs five targeted fixes:
      1. **Asymmetric Start vs End OCR Lag Removal**: measures utterance-burst
         onset lag against same-source ``asr_aligned_srt`` (primary), Netflix
         ``ref_ass`` (secondary), or ``B台`` speech-onset VAD (fallback).
         Hardsubs in Detective Conan appear ``+0.35s ~ +0.55s`` late relative to
         voice onset, but disappear right around voice end (``+0.00s ~ +0.08s``).
         Therefore ``global_lag_sec`` (when positive) is subtracted from ``start``
         ONLY while preserving original ``end`` (clamped cleanly before the next
         cue's ``start``), eliminating premature subtitle disappearance!
      2. **Fine Local Burst Onset & Tail Snapping**: snaps individual OCR
         utterance burst starts within ``±local_snap_window`` onto the matched
         ASR/REF speech onset, and snaps burst tails forward when the spoken
         ASR/REF utterance extends slightly past OCR fade-out.
      3. **Natural Readability Linger**: adds up to ``end_linger_sec`` (and
         enforces ``min_readable_dur_sec`` when room exists) without colliding
         with the following cue (maintaining ``>= min_cue_gap_sec`` separation).
      4. **OCR Dropout Rescue & Gap Supplement**: when OCR has severe dropouts
         (e.g. ``EP0437`` 85 cues / ``EP0473`` 32 cues) or ``>= 12s`` dialogue
         blankouts, fills uncovered spoken intervals from ``asr_aligned_srt``.
      5. **B-side Fallback Preview Splicing**: inside ``fallback_ranges`` (where
         audio switched to ``B日`` Japanese original), drops mismatched ``A台``
         cues and splices in frame-accurate dialogue lines from ``ref_ass``.
    """
    script = AssScript.from_file(aligned_ass_path)
    default_style = "Default"
    for ln in script.header:
        if ln.strip().lower().startswith("style:"):
            parts = ln.split(":", 1)[1].split(",")
            if parts and parts[0].strip():
                default_style = parts[0].strip()
                break

    # Separate non-dialogue comments/headers vs dialogue events
    other_events = [ev for ev in script.events if ev.kind.lower() != "dialogue"]
    work_items: List[Dict] = []
    for ev in script.events:
        if ev.kind.lower() != "dialogue":
            continue
        txt = _extract_plain_text_from_ass_rest(ev.rest)
        if not txt:
            continue
        work_items.append({
            "ev": ev,
            "start": float(ev.start),
            "end": float(ev.end),
            "text": txt,
            "origin": "ocr" if is_ocr_source else "asr",
        })

    # Load optional anchors: aligned ASR SRT & Netflix REF ASS
    asr_events: List[SrtEvent] = []
    if asr_aligned_srt_path and os.path.exists(asr_aligned_srt_path):
        try:
            asr_events = [
                e for e in SrtScript.from_file(asr_aligned_srt_path).events
                if e.text.strip() and e.end > e.start + 0.05
            ]
        except Exception:
            asr_events = []

    ref_events: List[Tuple[float, float, str]] = []
    if ref_ass_path and os.path.exists(ref_ass_path):
        try:
            ref_script = AssScript.from_file(ref_ass_path)
            cands = [
                (ev.start, ev.end, _extract_plain_text_from_ass_rest(ev.rest))
                for ev in ref_script.events
                if ev.kind.lower() == "dialogue" and _extract_plain_text_from_ass_rest(ev.rest)
            ]
            # Ignore danmaku files masquerading as .ass (>2500 events)
            if len(cands) <= 2500:
                ref_events = cands
        except Exception:
            ref_events = []

    dur_b = float(target_duration or 0.0)
    if dur_b <= 0:
        all_ends = [it["end"] for it in work_items] + [e.end for e in asr_events] + [r[1] for r in ref_events]
        dur_b = max(all_ends, default=1500.0)

    # 1. Global OCR lag estimation & removal
    global_lag_sec = 0.0
    anchor_source = "none"
    matched_bursts = 0
    burst_mad_sec: Optional[float] = None
    ocr_spans = [(it["start"], it["end"]) for it in work_items if it["origin"] == "ocr"]

    if is_ocr_source and len(ocr_spans) >= 12:
        # Try ASR first (same Taiwanese audio!), then REF, then B台 VAD
        if len(asr_events) >= 20:
            med, cnt, mad = _estimate_burst_lag_sec(
                ocr_spans, [(e.start, e.end) for e in asr_events]
            )
            if med is not None and mad is not None and mad <= 0.40:
                global_lag_sec = max(-0.25, min(1.00, med))
                anchor_source = "asr_srt"
                matched_bursts = cnt
                burst_mad_sec = round(mad, 3)

        if anchor_source == "none" and len(ref_events) >= 20:
            med, cnt, mad = _estimate_burst_lag_sec(
                ocr_spans, [(r[0], r[1]) for r in ref_events]
            )
            if med is not None and mad is not None and mad <= 0.45:
                global_lag_sec = max(-0.25, min(1.00, med))
                anchor_source = "ref_ass"
                matched_bursts = cnt
                burst_mad_sec = round(mad, 3)

        if anchor_source == "none" and b_tw_audio_path:
            vad_lag = _estimate_vad_lag_sec(ocr_spans, b_tw_audio_path)
            if vad_lag is not None and -0.25 <= vad_lag <= 1.00:
                global_lag_sec = vad_lag
                anchor_source = "b_tw_vad"

        if abs(global_lag_sec) >= 0.05:
            # Asymmetric shift: hardsubs appear late by global_lag_sec (+0.35..0.55s)
            # but disappear right around voice end (~0.00..0.08s), so when global_lag_sec > 0
            # pull ONLY `start` earlier while preserving `end` (later clamped cleanly before
            # the next cue's start).  Only shift `end` when global_lag_sec < 0 (early OCR).
            for it in work_items:
                if it["origin"] != "ocr":
                    continue
                new_s = max(0.0, it["start"] - global_lag_sec)
                if global_lag_sec > 0.0:
                    new_e = max(new_s + 0.20, it["end"])
                else:
                    new_e = max(new_s + 0.20, it["end"] - global_lag_sec)
                if target_duration:
                    new_e = min(new_e, target_duration)
                it["start"] = new_s
                it["end"] = new_e

    # 2. Fine local burst-onset & burst-tail snapping (against ASR preferred, else REF)
    local_snapped_bursts = 0
    tail_extended_bursts = 0
    anchor_spans = (
        [(e.start, e.end) for e in asr_events]
        if len(asr_events) >= 20
        else ([(r[0], r[1]) for r in ref_events] if len(ref_events) >= 20 else [])
    )
    if is_ocr_source and anchor_spans and local_snap_window > 0:
        ocr_indices = [i for i, it in enumerate(work_items) if it["origin"] == "ocr"]
        ocr_sub_spans = [(work_items[i]["start"], work_items[i]["end"]) for i in ocr_indices]
        ocr_bursts = _group_utterance_bursts(ocr_sub_spans, gap_threshold=0.50)
        anc_bursts = _group_utterance_bursts(anchor_spans, gap_threshold=0.50)

        j = 0
        n_anc = len(anc_bursts)
        for b_idx, (bs, be, local_idxs) in enumerate(ocr_bursts):
            while j < n_anc and anc_bursts[j][0] < bs - local_snap_window - 0.5:
                j += 1
            best_dt: Optional[float] = None
            best_anc_end: Optional[float] = None
            best_abs = local_snap_window + 1.0
            for k in range(max(0, j - 1), min(n_anc, j + 4)):
                as_, ae_, _ = anc_bursts[k]
                dt = bs - as_
                if abs(dt) <= local_snap_window and min(be, ae_) + 0.3 >= max(bs, as_):
                    if abs(dt) < best_abs:
                        best_abs = abs(dt)
                        best_dt = dt
                        best_anc_end = ae_
            prev_end = ocr_bursts[b_idx - 1][1] if b_idx > 0 else 0.0
            next_start = ocr_bursts[b_idx + 1][0] if b_idx + 1 < len(ocr_bursts) else dur_b

            if best_dt is not None and abs(best_dt) >= 0.08:
                # Shift starts within the burst (preserving last cue's end when pulling earlier
                # so the burst tail doesn't vanish prematurely!)
                if bs - best_dt >= prev_end - 0.02 and (be - min(0.0, best_dt)) <= next_start + 0.02:
                    last_li = local_idxs[-1]
                    for li in local_idxs:
                        wi = work_items[ocr_indices[li]]
                        wi["start"] = max(0.0, wi["start"] - best_dt)
                        if li != last_li or best_dt < 0.0:
                            wi["end"] = max(wi["start"] + 0.20, wi["end"] - best_dt)
                        else:
                            wi["end"] = max(wi["start"] + 0.20, wi["end"])
                        if target_duration:
                            wi["end"] = min(wi["end"], target_duration)
                    local_snapped_bursts += 1

            # If matched ASR/REF utterance finishes slightly AFTER this OCR burst's last cue
            # (by 0.08s..0.75s) and there is clean room before next_start, extend the last cue's end!
            if best_anc_end is not None and local_idxs:
                last_wi = work_items[ocr_indices[local_idxs[-1]]]
                tail_shortfall = best_anc_end - last_wi["end"]
                if 0.08 <= tail_shortfall <= 0.75:
                    max_allowed_end = min(dur_b, next_start - min_cue_gap_sec)
                    ext_end = min(best_anc_end, max_allowed_end)
                    if ext_end > last_wi["end"] + 0.05:
                        last_wi["end"] = ext_end
                        tail_extended_bursts += 1

    # 3. Severe OCR dropout rescue & long-gap supplement from same-source ASR SRT
    asr_supplemented = 0
    dropout_rescued = False
    if is_ocr_source and len(asr_events) >= 120:
        n_ocr = len(work_items)
        severe_dropout = (n_ocr < 150) or (n_ocr < 0.45 * len(asr_events))
        if severe_dropout:
            dropout_rescued = True

        existing_spans = [(it["start"], it["end"]) for it in work_items]

        def _overlaps_existing(s: float, e: float, tol: float = 0.65) -> bool:
            return any(es <= e + tol and ee >= s - tol for es, ee in existing_spans)

        def _in_fallback(s: float, e: float) -> bool:
            mid_t = 0.5 * (s + e)
            return any(fs <= mid_t <= fe for fs, fe in fallback_ranges)

        # Build long OCR gap intervals (>= 12s without any OCR cue) for targeted supplement
        long_gaps: List[Tuple[float, float]] = []
        if not severe_dropout:
            sorted_ex = sorted(existing_spans)
            prev_t = 0.0
            for es, ee in sorted_ex:
                if es - prev_t >= 12.0:
                    long_gaps.append((prev_t + 0.5, es - 0.5))
                prev_t = max(prev_t, ee)
            if dur_b - prev_t >= 12.0:
                long_gaps.append((prev_t + 0.5, dur_b))

        for ae in asr_events:
            if _in_fallback(ae.start, ae.end):
                continue
            if _is_likely_op_ed_asr_hallucination(ae.start, ae.end, dur_b, ae.text):
                continue
            if _overlaps_existing(ae.start, ae.end):
                continue
            if not severe_dropout:
                mid_t = 0.5 * (ae.start + ae.end)
                if not any(gs <= mid_t <= ge for gs, ge in long_gaps):
                    continue
                # If REF exists, verify there is actually dialogue around this gap (prevents OP/ED singing noise)
                if ref_events and not any(rs <= ae.end + 1.5 and re_ >= ae.start - 1.5 for rs, re_, _ in ref_events):
                    continue
            safe_txt = ae.text.replace("\r\n", "\n").replace("\n", "\\N")
            work_items.append({
                "ev": AssEvent(
                    kind="Dialogue",
                    layer="0",
                    start=ae.start,
                    end=ae.end,
                    rest=f"{default_style},,0,0,0,,{safe_txt}",
                ),
                "start": float(ae.start),
                "end": float(ae.end),
                "text": ae.text.strip(),
                "origin": "asr_supplement",
            })
            existing_spans.append((ae.start, ae.end))
            asr_supplemented += 1

    # 4. Inside B日 fallback audio ranges: drop mismatched A台 cues & splice REF dialogue lines
    ref_fallback_spliced = 0
    if fallback_ranges:
        kept_items: List[Dict] = []
        for it in work_items:
            mid_t = 0.5 * (it["start"] + it["end"])
            if any(fs <= mid_t <= fe for fs, fe in fallback_ranges):
                continue
            kept_items.append(it)
        work_items = kept_items

        if ref_events:
            for rs, re_, rtxt in ref_events:
                mid_t = 0.5 * (rs + re_)
                if not any(fs <= mid_t <= fe for fs, fe in fallback_ranges):
                    continue
                safe_txt = rtxt.replace("\r\n", "\n").replace("\n", "\\N")
                work_items.append({
                    "ev": AssEvent(
                        kind="Dialogue",
                        layer="0",
                        start=rs,
                        end=re_,
                        rest=f"{default_style},,0,0,0,,{safe_txt}",
                    ),
                    "start": float(rs),
                    "end": float(re_),
                    "text": rtxt.strip(),
                    "origin": "ref_fallback",
                })
                ref_fallback_spliced += 1

    # 5. Natural readability linger, overlap cleanup, and post-calibration verification
    work_items.sort(key=lambda it: (it["start"], it["end"]))
    linger_applied = 0
    final_dialogue_events: List[AssEvent] = []
    for idx, it in enumerate(work_items):
        s = max(0.0, it["start"])
        e = it["end"]
        max_end = float(target_duration) if (target_duration is not None and target_duration > 0) else dur_b
        if idx + 1 < len(work_items):
            nxt_s = max(0.0, work_items[idx + 1]["start"])
            # Prevent overlap with the following cue (preserving clean min_cue_gap_sec)
            ceil_e = max(s + 0.15, nxt_s - min_cue_gap_sec)
            if e > ceil_e:
                e = ceil_e
            else:
                # Apply gentle readability linger + minimum readable duration for OCR cues
                if it["origin"] == "ocr" and end_linger_sec > 0:
                    target_e = max(e + end_linger_sec, s + min_readable_dur_sec)
                    new_e = min(target_e, ceil_e, max_end)
                    if new_e > e + 0.01:
                        e = new_e
                        linger_applied += 1
        else:
            if it["origin"] == "ocr" and end_linger_sec > 0:
                target_e = max(e + end_linger_sec, s + min_readable_dur_sec)
                new_e = min(target_e, max_end)
                if new_e > e + 0.01:
                    e = new_e
                    linger_applied += 1

        if target_duration is not None and target_duration > 0:
            if s >= target_duration - 0.05:
                continue
            e = min(e, target_duration)
        if e <= s + 0.05:
            continue
        ev = it["ev"]
        final_dialogue_events.append(
            AssEvent(kind=ev.kind, layer=ev.layer, start=s, end=e, rest=ev.rest)
        )

    post_med_ms: Optional[float] = None
    if anchor_spans and final_dialogue_events:
        post_lag, _, _ = _estimate_burst_lag_sec(
            [(e.start, e.end) for e in final_dialogue_events], anchor_spans, min_matches=8
        )
        if post_lag is not None:
            post_med_ms = round(post_lag * 1000.0, 1)

    all_events = other_events + final_dialogue_events
    all_events.sort(key=lambda e: (e.start, e.end))
    os.makedirs(os.path.dirname(os.path.abspath(output_ass_path)), exist_ok=True)
    AssScript(header=script.header, events=all_events).save_to_file(output_ass_path)

    if output_srt_path:
        os.makedirs(os.path.dirname(os.path.abspath(output_srt_path)), exist_ok=True)
        srt_out: List[SrtEvent] = []
        seq = 1
        for ev in final_dialogue_events:
            txt = _extract_plain_text_from_ass_rest(ev.rest)
            if not txt:
                continue
            srt_out.append(SrtEvent(index=seq, start=ev.start, end=ev.end, text=txt))
            seq += 1
        SrtScript(events=srt_out).save_to_file(output_srt_path)

    return {
        "anchor_source": anchor_source,
        "global_lag_removed_ms": round(global_lag_sec * 1000.0, 1),
        "matched_bursts": matched_bursts,
        "burst_mad_ms": round(burst_mad_sec * 1000.0, 1) if burst_mad_sec is not None else None,
        "local_snapped_bursts": local_snapped_bursts,
        "tail_extended_bursts": tail_extended_bursts,
        "linger_applied": linger_applied,
        "dropout_rescued": dropout_rescued,
        "asr_supplemented": asr_supplemented,
        "ref_fallback_spliced": ref_fallback_spliced,
        "final_events": len(final_dialogue_events),
        "post_calibration_median_offset_ms": post_med_ms,
    }
