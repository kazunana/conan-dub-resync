"""Smoke tests for Conan AV Sync Studio backend."""

from __future__ import annotations

import os
import sys

sys.path.insert(0, "/Users/dingyi/柯南/tools")

from sync_inspector.server import _build_checkpoints, _parse_ass_color_to_hex


def test_parse_ass_color_to_hex():
    assert _parse_ass_color_to_hex("{\\c&H00FFAA&}hello") == "#AAFF00"
    assert _parse_ass_color_to_hex("plain text") == "#FFFFFF"


def test_build_checkpoints_generates_cuts_and_dialogues():
    ep_rec = {
        "b_ep": 1,
        "dur_b": 1496.5,
        "segments": [
            [0.0, 104.5, -0.176],
            [105.0, 1445.5, -5.098],
            [1446.0, 1492.5, -4.889],
        ],
        "tw_anchors": [
            {"time_sec": 550.0, "lag_ms": -620.0, "zscore": 9.1, "confident": True},
        ],
    }
    cps = _build_checkpoints(ep_rec, {})
    tags = [c["tag"] for c in cps]
    assert "intro" in tags
    assert "title" in tags
    assert "cut" in tags
    assert "dialogue" in tags
    assert "warn" in tags
    assert "ed" in tags
