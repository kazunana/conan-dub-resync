"""Build & validate full ``mappings/b_to_a_mapping.json`` from ``mappings/目录.xlsx``."""

from __future__ import annotations

import json
import os
import xml.etree.ElementTree as ET
import zipfile
from typing import Dict, List, Tuple


def parse_catalog_xlsx(xlsx_path: str) -> Tuple[Dict[str, List[int]], Dict[str, Dict[str, str]]]:
    """Parse ``目录.xlsx`` into ``(b_to_a_mapping, episode_titles)``."""
    with zipfile.ZipFile(xlsx_path) as z:
        ns = {"a": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        ss: List[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall("a:si", ns):
                ss.append("".join(t.text or "" for t in si.findall(".//a:t", ns)))

        sheet = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
        rows = []
        for r in sheet.findall(".//a:row", ns):
            row_dict: Dict[str, str] = {}
            for c in r.findall("a:c", ns):
                ref = c.attrib.get("r", "")
                col = "".join(ch for ch in ref if ch.isalpha())
                t = c.attrib.get("t")
                v = c.find("a:v", ns)
                if v is None or v.text is None:
                    val = ""
                elif t == "s":
                    val = ss[int(v.text)]
                else:
                    val = v.text
                row_dict[col] = val.strip()
            rows.append([row_dict.get(col, "") for col in ("A", "B", "C", "D", "E")])

    mapping: Dict[str, List[int]] = {}
    titles: Dict[str, Dict[str, str]] = {}
    cur_b: int | None = None

    for r in rows[1:]:
        b_str, a_str, manga, jp_title, cn_title = r
        if b_str and b_str.isdigit():
            cur_b = int(b_str)
            mapping[str(cur_b)] = []
            titles[str(cur_b)] = {
                "jp": jp_title,
                "cn": cn_title,
                "manga": manga,
            }
        if a_str and a_str.isdigit() and cur_b is not None:
            a_ep = int(a_str)
            if a_ep not in mapping[str(cur_b)]:
                mapping[str(cur_b)].append(a_ep)

    return mapping, titles


def build_and_validate(repo_root: str) -> Tuple[str, str]:
    xlsx_path = os.path.join(repo_root, "mappings", "目录.xlsx")
    ref123_path = os.path.join(repo_root, "mappings", "b_to_a_mapping_1-123.json")
    out_map = os.path.join(repo_root, "mappings", "b_to_a_mapping.json")
    out_titles = os.path.join(repo_root, "mappings", "episode_titles.json")

    mapping, titles = parse_catalog_xlsx(xlsx_path)

    # Validate 100% agreement with 1-123 reference
    with open(ref123_path, encoding="utf-8") as fh:
        ref123 = json.load(fh)
    mismatches = [
        (k, mapping.get(k), v) for k, v in ref123.items() if mapping.get(k) != v
    ]
    if mismatches:
        raise ValueError(f"Mapping mismatches against 1-123 reference: {mismatches[:5]}")

    # Validate critical anchors from AGENTS.md
    assert mapping["11"] == [11, 12], f"B11 mismatch: {mapping['11']}"
    assert mapping["34"] == [35], f"B34 mismatch: {mapping['34']}"
    assert mapping["174"] == [185, 186, 187, 188], f"B174 mismatch: {mapping['174']}"

    with open(out_map, "w", encoding="utf-8") as fh:
        json.dump(mapping, fh, indent=2, ensure_ascii=False)
    with open(out_titles, "w", encoding="utf-8") as fh:
        json.dump(titles, fh, indent=2, ensure_ascii=False)

    return out_map, out_titles


if __name__ == "__main__":
    root = "/Users/dingyi/柯南"
    m_path, t_path = build_and_validate(root)
    m = json.load(open(m_path, encoding="utf-8"))
    splits = sum(1 for v in m.values() if len(v) > 1)
    print(f"Built {m_path}: {len(m)} B episodes, {splits} split specials. Titles: {t_path}")
