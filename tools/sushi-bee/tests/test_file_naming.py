"""Tests for sushibee.utils.file_naming."""

import json
import os
import tempfile
import pytest

from sushibee.utils.file_naming import (
    DEFAULT_EPISODE_PATTERNS,
    AUDIO_EXTENSIONS,
    VIDEO_EXTENSIONS,
    SUBTITLE_EXTENSIONS,
    MEDIA_EXTENSIONS,
    FilePair,
    BatchConfig,
    extract_episode_number,
    build_episode_index,
    load_mapping,
    validate_mapping,
    reverse_mapping,
    pair_files,
    pair_shift_files,
    parse_shift_file,
    parse_shift_metadata,
    format_shift_file,
    MappingError,
)


# ---------------------------------------------------------------------------
# extract_episode_number
# ---------------------------------------------------------------------------

class TestExtractEpisodeNumber:
    def test_ep_prefix(self):
        assert extract_episode_number("EP1-test.mp3") == 1
        assert extract_episode_number("EP01-test.mp3") == 1
        assert extract_episode_number("ep12_title.m4a") == 12

    def test_number_dash(self):
        assert extract_episode_number("1-某话.mp3") == 1
        assert extract_episode_number("42-episode.mp3") == 42

    def test_number_dot(self):
        assert extract_episode_number("1.m4a") == 1
        assert extract_episode_number("123.m4a") == 123

    def test_bare_number(self):
        assert extract_episode_number("123.mp3") == 123

    def test_no_match(self):
        assert extract_episode_number("no_number_here.mp3") is None

    def test_full_path(self):
        assert extract_episode_number("/path/to/EP5-test.mp3") == 5

    def test_custom_patterns(self):
        patterns = [r"S(\d+)E(\d+)"]
        # Only first capture group is used
        assert extract_episode_number("S01E05.mp3", patterns=patterns) == 1

    def test_case_insensitive(self):
        assert extract_episode_number("ep5_test.mp3") == 5
        assert extract_episode_number("EP5_test.mp3") == 5

    def test_detective_conan_format(self):
        # "Detective Conan Remastered 123.m4a" — no EP prefix, bare number
        assert extract_episode_number("Detective Conan Remastered 123.m4a") == 123

    @pytest.mark.parametrize(
        "filename,expected",
        [
            # Erai-raws / Fabre-RAW / codec / CRC32 / resolution noise
            ("[Erai-raws] Detective Conan - 0001 [1080p][Multiple Subtitle].mkv", 1),
            ("[Erai-raws] Detective Conan - 0034 [1080p][x264][0EBA6C01].mkv", 34),
            ("[Erai-raws] Detective Conan - 0034 [1080p][x265][3E4F8A12].mkv", 34),
            ("[Fabre-RAW] Detective Conan Remastered 0175 [NetflixJP] [1080p] [H.265] [AC3 2.0] [1E234567].mkv", 175),
            ("Conan [1080p][x265][12345678] - 0042v2.mkv", 42),
            # E265 / dates / release years must not hijack episode number
            ("Conan_E265_01.mkv", 1),
            ("2024-01-01 05.mp4", 5),
            ("Conan_20240101_EP12.mkv", 12),
            ("Detective Conan (1996) 0034.mkv", 34),
            # Standalone E-prefix fallback & SxxExx
            ("E01.mp3", 1),
            ("Conan_E05.mkv", 5),
            ("S01E05.mkv", 5),
            # Real Conan episode numbers that collide with codec/res numbers (264, 265, 480, 720, 1080)
            ("265-第265话.mp3", 265),
            ("Detective Conan - 0720 [1080p][H.264].mkv", 720),
            ("1080-第1080话-1080P 高清-AVC.ass", 1080),
            # Bilibili split episode where leading index differs from 第X话 title
            ("12-第11话 钢琴奏鸣曲《月光》杀人事件-720P 高清-AVC.ass", 12),
            # CJK brackets & episode markers
            ("名侦探柯南【第034话】山庄绷带怪人 [1080p].ass", 34),
            ("名侦探柯南【034】山庄绷带怪人.ass", 34),
            ("名侦探柯南「034」[x264][0EBA6C01].ass", 34),
            # Noise-only filenames with NO episode number must return None
            ("[SubGroup] Detective Conan [1080p][x264][0EBA6C01].mkv", None),
            ("Detective Conan (1996) [1080p][H.265][AAC2.0].mkv", None),
            ("here3.mp3", None),
        ],
    )
    def test_anime_and_conan_edge_cases(self, filename, expected):
        assert extract_episode_number(filename) == expected

    def test_extension_sets_aligned(self):
        assert {".ogg", ".wma"}.issubset(AUDIO_EXTENSIONS)
        assert {".mov", ".flv", ".webm", ".ts", ".m2ts"}.issubset(VIDEO_EXTENSIONS)
        assert {".ass", ".ssa", ".srt", ".vtt"} == SUBTITLE_EXTENSIONS


# ---------------------------------------------------------------------------
# build_episode_index
# ---------------------------------------------------------------------------

class TestBuildEpisodeIndex:
    def test_basic(self, tmp_path):
        (tmp_path / "EP1-test.mp3").write_text("")
        (tmp_path / "EP2-test.mp3").write_text("")
        (tmp_path / "EP3-test.m4a").write_text("")

        index = build_episode_index(str(tmp_path))
        assert 1 in index
        assert 2 in index
        assert 3 in index
        assert "EP1-test.mp3" in index[1]

    def test_extension_filter(self, tmp_path):
        (tmp_path / "EP1-test.mp3").write_text("")
        (tmp_path / "EP1-test.ass").write_text("")

        index = build_episode_index(str(tmp_path), extensions={".mp3"})
        assert 1 in index
        assert index[1].endswith(".mp3")

    def test_nonexistent_dir(self):
        index = build_episode_index("/nonexistent/path")
        assert index == {}

    def test_recursive(self, tmp_path):
        subdir = tmp_path / "sub"
        subdir.mkdir()
        (subdir / "EP1-test.mp3").write_text("")
        (tmp_path / "EP2-test.mp3").write_text("")

        index = build_episode_index(str(tmp_path), recursive=True)
        assert 1 in index
        assert 2 in index

    def test_no_files(self, tmp_path):
        index = build_episode_index(str(tmp_path))
        assert index == {}

    def test_deterministic_sorting_on_duplicate_episode(self, tmp_path):
        (tmp_path / "1-第1话-720P.ass").write_text("")
        (tmp_path / "1-第1话-1080P.ass").write_text("")
        index = build_episode_index(str(tmp_path), extensions={".ass"})
        assert index[1].endswith("1-第1话-1080P.ass")


# ---------------------------------------------------------------------------
# load_mapping
# ---------------------------------------------------------------------------

class TestLoadMapping:
    def test_basic(self, tmp_path):
        mapping = {"1": [1], "2": [2, 3]}  # split episode
        path = tmp_path / "map.json"
        path.write_text(json.dumps(mapping))

        result = load_mapping(str(path))
        assert result["1"] == [1]
        assert result["2"] == [2, 3]

    def test_single_value_normalized_to_list(self, tmp_path):
        mapping = {"1": 1, "2": [2, 3]}
        path = tmp_path / "map.json"
        path.write_text(json.dumps(mapping))

        result = load_mapping(str(path))
        assert result["1"] == [1]
        assert result["2"] == [2, 3]

    def test_invalid_json_type(self, tmp_path):
        path = tmp_path / "map.json"
        path.write_text(json.dumps([1, 2, 3]))

        with pytest.raises(MappingError):
            load_mapping(str(path))

    def test_string_values(self, tmp_path):
        mapping = {"A": ["B"], "C": ["D", "E"]}
        path = tmp_path / "map.json"
        path.write_text(json.dumps(mapping))

        result = load_mapping(str(path))
        assert result["A"] == ["B"]
        assert result["C"] == ["D", "E"]

    def test_utf8_bom_and_invalid_json_and_null_value(self, tmp_path):
        bom_path = tmp_path / "bom.json"
        bom_path.write_bytes(json.dumps({"1": [1], "2": None}).encode("utf-8-sig"))
        result = load_mapping(str(bom_path))
        assert result == {"1": [1], "2": []}

        bad_path = tmp_path / "bad.json"
        bad_path.write_text("{not valid json", encoding="utf-8")
        with pytest.raises(MappingError):
            load_mapping(str(bad_path))


# ---------------------------------------------------------------------------
# validate_mapping
# ---------------------------------------------------------------------------

class TestValidateMapping:
    def test_valid(self):
        mapping = {"1": [1], "2": [2, 3]}
        warnings = validate_mapping(mapping)
        assert warnings == []

    def test_duplicate_a_episode(self):
        mapping = {"1": [5], "2": [5]}  # A ep 5 used for both B1 and B2
        warnings = validate_mapping(mapping)
        assert any("5" in w for w in warnings)

    def test_empty_list(self):
        mapping = {"1": []}
        warnings = validate_mapping(mapping)
        assert len(warnings) > 0

    def test_non_dict(self):
        warnings = validate_mapping([1, 2, 3])
        assert len(warnings) > 0

    def test_non_list_value(self):
        mapping = {"1": "not_a_list"}
        warnings = validate_mapping(mapping)
        assert any("should be a list" in w for w in warnings)

    def test_null_or_blank_a_episode(self):
        warnings = validate_mapping({"1": [None, "  "]})
        assert len(warnings) == 2


# ---------------------------------------------------------------------------
# reverse_mapping
# ---------------------------------------------------------------------------

class TestReverseMapping:
    def test_basic(self):
        mapping = {"1": [1], "2": [2, 3]}
        reversed_map = reverse_mapping(mapping)
        assert reversed_map["1"] == ["1"]
        assert reversed_map["2"] == ["2"]
        assert reversed_map["3"] == ["2"]

    def test_one_to_many(self):
        # B2 maps to A2 and A3; reversing: A2→[B2], A3→[B2]
        mapping = {"2": [2, 3]}
        reversed_map = reverse_mapping(mapping)
        assert reversed_map["2"] == ["2"]
        assert reversed_map["3"] == ["2"]

    def test_string_keys(self):
        mapping = {"A": ["X", "Y"]}
        reversed_map = reverse_mapping(mapping)
        assert reversed_map["X"] == ["A"]
        assert reversed_map["Y"] == ["A"]

    def test_empty_mapping(self):
        assert reverse_mapping({}) == {}


# ---------------------------------------------------------------------------
# pair_files
# ---------------------------------------------------------------------------

class TestPairFiles:
    def test_direct_matching(self, tmp_path):
        src_dir = tmp_path / "src"
        dst_dir = tmp_path / "dst"
        src_dir.mkdir()
        dst_dir.mkdir()

        (src_dir / "EP1-test.mp3").write_text("")
        (src_dir / "EP2-test.mp3").write_text("")
        (dst_dir / "EP1-test.m4a").write_text("")
        (dst_dir / "EP2-test.m4a").write_text("")

        pairs = pair_files(str(src_dir), str(dst_dir))
        assert len(pairs) == 2
        assert pairs[0].episode == 1
        assert pairs[1].episode == 2
        assert not pairs[0].is_split

    def test_with_mapping(self, tmp_path):
        src_dir = tmp_path / "src"
        dst_dir = tmp_path / "dst"
        src_dir.mkdir()
        dst_dir.mkdir()

        # B ep 1 maps to A ep 1 and A ep 2 (split)
        (src_dir / "EP1-test.mp3").write_text("")
        (src_dir / "EP2-test.mp3").write_text("")
        (dst_dir / "EP1-test.m4a").write_text("")

        mapping = {"1": [1, 2]}
        pairs = pair_files(str(src_dir), str(dst_dir), mapping=mapping)
        assert len(pairs) == 1
        assert pairs[0].is_split
        assert len(pairs[0].src_files) == 2

    def test_no_match(self, tmp_path):
        src_dir = tmp_path / "src"
        dst_dir = tmp_path / "dst"
        src_dir.mkdir()
        dst_dir.mkdir()

        (src_dir / "EP1-test.mp3").write_text("")
        (dst_dir / "EP2-test.m4a").write_text("")

        pairs = pair_files(str(src_dir), str(dst_dir))
        assert len(pairs) == 0

    def test_file_pair_property(self):
        pair = FilePair(episode=1, dst_file="B.m4a", src_files=["A1.mp3"])
        assert pair.src_file == "A1.mp3"

        pair_split = FilePair(episode=2, dst_file="B.m4a", src_files=["A1.mp3", "A2.mp3"])
        with pytest.raises(ValueError):
            _ = pair_split.src_file


# ---------------------------------------------------------------------------
# pair_shift_files
# ---------------------------------------------------------------------------

class TestPairShiftFiles:
    def test_basic(self, tmp_path):
        input_dir = tmp_path / "input"
        shift_dir = tmp_path / "shifts"
        input_dir.mkdir()
        shift_dir.mkdir()

        (input_dir / "EP1.ass").write_text("")
        (input_dir / "EP2.ass").write_text("")
        (shift_dir / "EP1_shift.txt").write_text("# shift")
        (shift_dir / "EP2_shift.txt").write_text("# shift")

        pairs = pair_shift_files(str(input_dir), str(shift_dir))
        assert len(pairs) == 2

    def test_missing_shift(self, tmp_path):
        input_dir = tmp_path / "input"
        shift_dir = tmp_path / "shifts"
        input_dir.mkdir()
        shift_dir.mkdir()

        (input_dir / "EP1.ass").write_text("")
        (input_dir / "EP2.ass").write_text("")
        (shift_dir / "EP1_shift.txt").write_text("# shift")

        pairs = pair_shift_files(str(input_dir), str(shift_dir))
        assert len(pairs) == 1

    def test_with_mapping_remapped_and_split(self, tmp_path):
        input_dir = tmp_path / "input"
        shift_dir = tmp_path / "shifts"
        input_dir.mkdir()
        shift_dir.mkdir()

        # B34 -> A35 (offset anchor); B11 -> [A11, A12] (split episode)
        (input_dir / "11-第11话.ass").write_text("")
        (input_dir / "12-第12话.ass").write_text("")
        (input_dir / "35-山庄绷带怪人.ass").write_text("")
        (shift_dir / "EP11_shift.txt").write_text("# shift")
        (shift_dir / "EP34_shift.txt").write_text("# shift")

        mapping = {"11": [11, 12], "34": [35], "99": [100]}
        pairs = pair_shift_files(str(input_dir), str(shift_dir), mapping=mapping)
        assert len(pairs) == 3
        basenames = [(os.path.basename(i), os.path.basename(s)) for i, s in pairs]
        assert basenames == [
            ("11-第11话.ass", "EP11_shift.txt"),
            ("12-第12话.ass", "EP11_shift.txt"),
            ("35-山庄绷带怪人.ass", "EP34_shift.txt"),
        ]


# ---------------------------------------------------------------------------
# parse_shift_file
# ---------------------------------------------------------------------------

class TestParseShiftFile:
    def test_basic(self, tmp_path):
        content = """# EP1 shift
# format: start end shift
0.000 100.000 -0.176
100.000 200.000 -5.098
200.000 300.000 -4.889
"""
        path = tmp_path / "shift.txt"
        path.write_text(content)

        segments = parse_shift_file(str(path))
        assert len(segments) == 3
        assert segments[0] == (0.0, 100.0, -0.176)
        assert segments[2] == (200.0, 300.0, -4.889)

    def test_empty_file(self, tmp_path):
        path = tmp_path / "empty.txt"
        path.write_text("# only comments\n\n")

        segments = parse_shift_file(str(path))
        assert segments == []

    def test_skip_invalid_lines(self, tmp_path):
        content = """# header
0.0 100.0 -0.5
invalid line here
100.0 200.0 -1.0
"""
        path = tmp_path / "shift.txt"
        path.write_text(content)

        segments = parse_shift_file(str(path))
        assert len(segments) == 2

    def test_bom_inline_comments_speed_ratio_and_corrupt_values(self, tmp_path):
        content = (
            "# refined_method: alg2_dsp_dp\n"
            "# speed_ratio: 0.999001000\n"
            "# EP0001 shift values\n"
            "# src duration: 1494.506s, dst duration: 1496.571s\n"
            "# valid: 45/45 (100.0%)\n"
            "# segments: 2\n"
            "0.000 100.000 -0.116 # opening\n"
            "100.000 50.000 -1.000\n"       # inverted start > end -> skipped
            "nan 200.000 -1.000\n"          # NaN -> skipped
            "200.000 inf -1.000\n"          # Inf -> skipped
            "105.000 200.000 2.500#tail\n"  # inline comment without space
        )
        path = tmp_path / "EP0001_shift_tw.txt"
        path.write_bytes(content.encode("utf-8-sig"))

        segments = parse_shift_file(str(path))
        assert segments == [(0.0, 100.0, -0.116), (105.0, 200.0, 2.5)]

        meta = parse_shift_metadata(str(path))
        assert meta["refined_method"] == "alg2_dsp_dp"
        assert meta["speed_ratio"] == pytest.approx(0.999001)
        assert meta["src_duration"] == pytest.approx(1494.506)
        assert meta["dst_duration"] == pytest.approx(1496.571)
        assert meta["valid_count"] == 45
        assert meta["total_count"] == 45
        assert meta["segments"] == 2


# ---------------------------------------------------------------------------
# format_shift_file
# ---------------------------------------------------------------------------

class TestFormatShiftFile:
    def test_basic(self):
        segments = [(0.0, 100.0, -0.5), (100.0, 200.0, -1.0)]
        content = format_shift_file(segments, episode=1)

        assert "EP1" in content
        assert "0.000 100.000 -0.500" in content
        assert "segments: 2" in content

    def test_with_durations(self):
        segments = [(0.0, 100.0, -0.5)]
        content = format_shift_file(
            segments, episode=5, src_duration=100.0, dst_duration=99.5,
            valid_count=200, total_count=210,
        )

        assert "src duration: 100.000s" in content
        assert "valid: 200/210" in content

    def test_empty_segments(self):
        content = format_shift_file([], episode=1)
        assert "segments: 0" in content

    def test_speed_ratio_negative_zero_and_ep_prefix(self, tmp_path):
        content = format_shift_file(
            [(0.0, 100.0, -0.0), (100.0, 200.0, -5.098)],
            episode="EP0001",
            src_duration=200.0,
            dst_duration=195.0,
            speed_ratio=1000.0 / 1001.0,
            refined_method="alg2_dsp_dp",
        )
        assert "# EP0001 shift values" in content
        assert "# EPEP" not in content
        assert "-0.000" not in content
        assert "0.000 100.000 0.000" in content
        assert "# speed_ratio: 0.999000999" in content
        assert "# refined_method: alg2_dsp_dp" in content

        # Round-trip through parse_shift_file & parse_shift_metadata
        p = tmp_path / "rt.txt"
        p.write_text(content, encoding="utf-8")
        assert parse_shift_file(str(p)) == [(0.0, 100.0, 0.0), (100.0, 200.0, -5.098)]
        meta = parse_shift_metadata(str(p))
        assert meta["speed_ratio"] == pytest.approx(0.999000999)
        assert meta["refined_method"] == "alg2_dsp_dp"
