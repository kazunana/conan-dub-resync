"""Unit tests for head/tail edge aligner, backwards-jump sanitizer, and deterministic subtitle calibration."""

from __future__ import annotations

import os
import pytest

from sushibee.models.config import ShiftSegment
from sushibee.utils.ass_parser import AssEvent, AssScript
from sushibee.utils.srt_parser import SrtEvent, SrtScript

from conan_pipeline.edge_aligner import (
    EdgeWindowMatch,
    _extract_edge_plateaus,
    sanitize_backwards_jumps,
)
from conan_pipeline.subtitle_danmaku import (
    _estimate_burst_lag_sec,
    _group_utterance_bursts,
    calibrate_subtitles_deterministic,
)


def _sample_ass_header() -> list[str]:
    return [
        "[Script Info]",
        "ScriptType: v4.00+",
        "PlayResX: 1920",
        "PlayResY: 1080",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        "Style: Default,Noto Sans CJK TC,62,&H00FFFFFF,&H000000FF,&H00101010,&H80000000,-1,0,0,0,100,100,0,0,1,3,1.5,2,60,60,42,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]


class TestBackwardsJumpSanitizer:
    def test_drops_ep0619_bogus_backwards_tail_segment(self):
        segs = [
            ShiftSegment(0.0, 625.5, 4.10),
            ShiftSegment(626.0, 1436.0, 4.301),
            ShiftSegment(1468.5, 1481.0, -53.484),  # dst 1415..1427.5 (< 1440.3) -> bogus!
            ShiftSegment(1481.5, 1496.5, -40.703),  # dst 1440.8..1455.8 -> real hint!
        ]
        cleaned, dropped = sanitize_backwards_jumps(segs)
        assert dropped == 1
        assert len(cleaned) == 3
        assert cleaned[-1].shift == pytest.approx(-40.703)

    def test_preserves_valid_cut_jump_like_ep0397(self):
        segs = [
            ShiftSegment(0.0, 113.0, 1.479),
            ShiftSegment(113.5, 964.0, 2.666),
            ShiftSegment(964.5, 1436.0, 3.971),    # dst_end = 1439.971
            ShiftSegment(1482.0, 1497.0, -40.924), # dst_start = 1441.076 (>= 1439.971)
        ]
        cleaned, dropped = sanitize_backwards_jumps(segs)
        assert dropped == 0
        assert len(cleaned) == 4


class TestEdgePlateauExtraction:
    def test_ep0032_like_preview_recovery_and_fallback_gaps(self):
        # Simulated tail [1430..1496]:
        #   1430..1448 locked at +16.6s
        #   1450..1460 unlocked audible (Netflix-only gap -> fallback)
        #   1462..1468 locked at +31.5s (Next Episode Preview recovered!)
        #   1472..1482 unlocked audible (Netflix-only gap -> fallback)
        #   1484..1492 locked at +46.6s (Next Conan's Hint)
        wins = []
        for t in range(1430, 1494, 2):
            if t <= 1448:
                wins.append(EdgeWindowMatch(float(t), t - 16.6, 16.6, 0.02, 24.0, 0.05, True))
            elif t <= 1460:
                wins.append(EdgeWindowMatch(float(t), 1410.0, t - 1410.0, 0.006, 8.0, 0.05, False))
            elif t <= 1468:
                wins.append(EdgeWindowMatch(float(t), t - 31.5, 31.5, 0.022, 28.0, 0.05, True))
            elif t <= 1482:
                wins.append(EdgeWindowMatch(float(t), 1412.0, t - 1412.0, 0.005, 7.5, 0.05, False))
            else:
                wins.append(EdgeWindowMatch(float(t), t - 46.6, 46.6, 0.025, 35.0, 0.05, True))

        plateaus, fallbacks = _extract_edge_plateaus(
            wins,
            win_sec=4.0,
            step_sec=2.0,
            region_start_b=1430.0,
            region_end_b=1496.0,
            min_run_locked=2,
            min_a_time=1405.0,
        )
        assert len(plateaus) == 3
        assert plateaus[0].shift == pytest.approx(16.6, abs=0.05)
        assert plateaus[1].shift == pytest.approx(31.5, abs=0.05)
        assert plateaus[2].shift == pytest.approx(46.6, abs=0.05)
        assert len(fallbacks) == 2
        assert fallbacks[0][0] == pytest.approx(1452.0, abs=1.0)
        assert fallbacks[0][1] == pytest.approx(1462.0, abs=1.0)
        assert fallbacks[1][0] == pytest.approx(1472.0, abs=1.0)
        assert fallbacks[1][1] == pytest.approx(1484.0, abs=1.0)

    def test_silent_pause_bridges_same_shift_without_fallback(self):
        wins = []
        for t in range(1370, 1420, 2):
            if 1388 <= t <= 1394:
                wins.append(EdgeWindowMatch(float(t), t + 1.6, -1.6, 0.0, 0.0, 0.001, False))
            else:
                wins.append(EdgeWindowMatch(float(t), t + 1.6, -1.6, 0.015, 20.0, 0.05, True))
        plateaus, fallbacks = _extract_edge_plateaus(
            wins,
            win_sec=4.0,
            step_sec=2.0,
            region_start_b=1370.0,
            region_end_b=1424.0,
            min_run_locked=2,
            min_a_time=1360.0,
        )
        assert len(plateaus) == 1
        assert fallbacks == []


class TestSubtitleDeterministicCalibration:
    def test_removes_systematic_ocr_lag_and_splices_ref_fallback(self, tmp_path):
        # Create OCR ASS lagged by +0.48s across 25 bursts + 1 misaligned tail cue inside fallback range
        ocr_events = []
        asr_events = []
        for k in range(25):
            base_t = 10.0 + k * 8.0
            # ASR has single merged utterance [base_t, base_t + 3.2]
            asr_events.append(SrtEvent(k + 1, base_t, base_t + 3.2, f"台词句子{k}"))
            # OCR splits it into two short lines AND lags by +0.48s!
            ocr_events.append(
                AssEvent("Dialogue", "0", base_t + 0.48, base_t + 1.88, f"Default,,0,0,0,,台词{k}前半")
            )
            ocr_events.append(
                AssEvent("Dialogue", "0", base_t + 2.08, base_t + 3.58, f"Default,,0,0,0,,台词{k}后半")
            )

        # Add bad A_tw cue inside B-side fallback preview [1450..1465]
        ocr_events.append(AssEvent("Dialogue", "0", 1455.0, 1458.0, "Default,,0,0,0,,错位旧预告"))

        # Netflix REF ASS has frame-accurate Japanese-fallback preview lines at [1452..1462]
        ref_events = [
            AssEvent("Dialogue", "0", 1452.0, 1456.0, "Default,,0,0,0,,下集预告第一句"),
            AssEvent("Dialogue", "0", 1456.5, 1461.5, "Default,,0,0,0,,下一集 名侦探柯南"),
        ]

        in_ass = str(tmp_path / "ocr.ass")
        asr_srt = str(tmp_path / "asr.srt")
        ref_ass = str(tmp_path / "ref.ass")
        out_ass = str(tmp_path / "cal.ass")
        out_srt = str(tmp_path / "cal.srt")

        AssScript(header=_sample_ass_header(), events=ocr_events).save_to_file(in_ass)
        SrtScript(events=asr_events).save_to_file(asr_srt)
        AssScript(header=_sample_ass_header(), events=ref_events).save_to_file(ref_ass)

        stats = calibrate_subtitles_deterministic(
            in_ass,
            out_ass,
            output_srt_path=out_srt,
            asr_aligned_srt_path=asr_srt,
            ref_ass_path=ref_ass,
            fallback_ranges=[(1450.0, 1465.0)],
            is_ocr_source=True,
            target_duration=1496.0,
        )
        assert stats["anchor_source"] == "asr_srt"
        assert stats["global_lag_removed_ms"] == pytest.approx(480.0, abs=20.0)
        assert abs(stats["post_calibration_median_offset_ms"]) <= 20.0
        assert stats["ref_fallback_spliced"] == 2

        cal = AssScript.from_file(out_ass)
        texts = [e.rest.split(",", 6)[-1] for e in cal.events]
        assert "错位旧预告" not in texts
        assert "下集预告第一句" in texts
        assert "下一集 名侦探柯南" in texts
        # First OCR cue should now start right at 10.00s instead of 10.48s!
        assert cal.events[0].start == pytest.approx(10.0, abs=0.05)

    def test_severe_ocr_dropout_auto_rescued_from_asr(self, tmp_path):
        # Like EP0437: OCR has only 20 cues while ASR has 150 spoken cues
        ocr_events = [
            AssEvent("Dialogue", "0", 120.0 + k * 20.0, 122.0 + k * 20.0, f"Default,,0,0,0,,OCR句{k}")
            for k in range(20)
        ]
        asr_events = [
            SrtEvent(k + 1, 120.0 + k * 6.0, 122.5 + k * 6.0, f"ASR对白{k}")
            for k in range(150)
        ]
        in_ass = str(tmp_path / "ocr_drop.ass")
        asr_srt = str(tmp_path / "asr_full.srt")
        out_ass = str(tmp_path / "rescued.ass")

        AssScript(header=_sample_ass_header(), events=ocr_events).save_to_file(in_ass)
        SrtScript(events=asr_events).save_to_file(asr_srt)

        stats = calibrate_subtitles_deterministic(
            in_ass,
            out_ass,
            asr_aligned_srt_path=asr_srt,
            is_ocr_source=True,
            target_duration=1450.0,
        )
        assert stats["dropout_rescued"] is True
        assert stats["asr_supplemented"] >= 100
        assert stats["final_events"] >= 120
