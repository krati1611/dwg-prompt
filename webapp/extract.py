"""DWG → structured text extraction.

Pragmatic, memory-safe path proven on the FH NY file: convert the DWG to JSON
with LibreDWG `dwgread`, then scan that JSON line-by-line (it is pretty-printed,
one field per line) pulling TEXT/MTEXT string values. No full json.load — safe
on the memory-tight host even for 100 MB+ JSON.

This intentionally relies on text only (room names + `X SQM` area labels +
title-block text). Geometry-based room detection is a later upgrade; for prompt
generation the labels carry the semantics.
"""
from __future__ import annotations

import re
import subprocess
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

# --- text cleaning (mirrors src/dwgrender/cleantext.py) -----------------------
_FONT = re.compile(r"\\f[^;]*;")
_CMD = re.compile(r"\\[A-Za-z][^;\\]*;")
_BRACES = re.compile(r"[{}]")
_AREA = re.compile(r"^(?P<name>.*?)\s*(?P<sqm>\d+(?:\.\d+)?)\s*SQM\b", re.IGNORECASE)
_TEXT_LINE = re.compile(r'"(?:text|text_value)"\s*:\s*"(?P<val>(?:[^"\\]|\\.)*)"')

_ROOM_WORDS = ("BEDROOM", "BATHROOM", "HALL", "STORAGE", "TERRACE", "POOL",
               "LIVING", "KITCHEN", "DINING", "TOILET", "LOBBY", "CORRIDOR",
               "ENTRANCE", "PANTRY", "CLOSET", "WARDROBE", "OFFICE", "SUITE",
               "BALCONY", "GARDEN", "DECK", "STAIR", "LAUNDRY", "STUDY")
# Words that mark a string as a sheet title / annotation, not a room label.
_ROOM_REJECT = ("DIMENSION", "AREA", "LAYOUT", "DISTRIBUTION", "LEVEL", "LEVES",
                "SECTION", "ELEVATION", "DETAIL", "PLAN", "PIPE", "DRAIN",
                "ACCESS", "SCHEDULE", "LEGEND", "TYPE", "&", " AND ", "VILLA")
# Title-block / boilerplate strings we never want as room or project content.
_NOISE = ("SHEET TITTLE", "SHEET NUMBER", "SCALE", "REVISION", "REV_",
          "LOCATION", "CLIENT", "DATE", "INTERIOR ARCHITECT", "@ A", "@A",
          "DRAWING", "PROJECT NORTH", "NORTH", "NTS")


def _clean(raw: str) -> str:
    s = raw.replace("\\P", " ").replace('\\"', '"')
    s = _FONT.sub("", s)
    s = _CMD.sub("", s)
    s = _BRACES.sub("", s)
    s = s.replace("%%p", "±").replace("%%P", "±").replace("%%d", "°")
    return re.sub(r"\s+", " ", s).strip()


def parse_area_label(text: str):
    m = _AREA.search(text)
    if not m:
        return None
    name = m.group("name").strip() or None
    return (name, float(m.group("sqm")))


@dataclass
class Extraction:
    project: str = ""
    rooms: list = field(default_factory=list)        # [{"name", "sqm"}]
    total_area: float | None = None
    area_labels: list = field(default_factory=list)  # [{"name", "sqm"}]
    text_count: int = 0
    warnings: list = field(default_factory=list)

    def to_dict(self):
        return {
            "project": self.project,
            "rooms": self.rooms,
            "total_area": self.total_area,
            "area_labels": self.area_labels,
            "text_count": self.text_count,
            "warnings": self.warnings,
        }


def _dwg_to_json(dwg_path: Path, json_path: Path) -> None:
    proc = subprocess.run(
        ["dwgread", "-O", "JSON", "-o", str(json_path), str(dwg_path)],
        capture_output=True, text=True, timeout=300,
    )
    # dwgread can exit non-zero / crash at cleanup yet still write a usable file.
    if not json_path.exists() or json_path.stat().st_size == 0:
        raise RuntimeError(
            "dwgread produced no JSON. stderr: " + (proc.stderr or "")[-500:]
        )


def _iter_text_values(json_path: Path):
    with open(json_path, "r", errors="replace") as f:
        for line in f:
            m = _TEXT_LINE.search(line)
            if m:
                cleaned = _clean(m.group("val"))
                if cleaned:
                    yield cleaned


def _looks_like_project(t: str) -> bool:
    up = t.upper()
    if any(n in up for n in _NOISE):
        return False
    if parse_area_label(t):
        return False
    # project titles tend to be longish phrases with letters, not pure numbers
    return len(t) >= 6 and any(c.isalpha() for c in t) and not up.startswith("VILLA ")


def extract_from_json(json_path: Path) -> Extraction:
    ex = Extraction()
    name_counter: Counter = Counter()
    area_seen = set()
    project_counter: Counter = Counter()

    for t in _iter_text_values(json_path):
        ex.text_count += 1
        up = t.upper()
        area = parse_area_label(t)
        if area:
            nm, sqm = area
            key = (nm or "", sqm)
            if key not in area_seen:
                area_seen.add(key)
                ex.area_labels.append({"name": (nm.title() if nm else None), "sqm": sqm})
            continue
        # standalone room-name labels: must contain a room word, be short, and
        # not look like a sheet title / annotation.
        if (len(t) <= 25
                and any(w in up for w in _ROOM_WORDS)
                and not any(n in up for n in _NOISE)
                and not any(r in f" {up} " for r in _ROOM_REJECT)):
            name_counter[t.title()] += 1
        if _looks_like_project(t):
            project_counter[t] += 1

    # rooms: prefer named area labels, fall back to bare room-name texts
    rooms: dict = {}
    for a in ex.area_labels:
        if a["name"] and any(w in a["name"].upper() for w in _ROOM_WORDS):
            rooms[a["name"]] = a["sqm"]
    for nm in name_counter:
        rooms.setdefault(nm, None)
    ex.rooms = [{"name": k, "sqm": v} for k, v in rooms.items()]

    # total = largest "VILLA ... SQM" / largest named area, else max label
    villa_totals = [a["sqm"] for a in ex.area_labels
                    if a["name"] and "VILLA" in a["name"].upper()]
    if villa_totals:
        ex.total_area = max(villa_totals)
    elif ex.area_labels:
        ex.total_area = max(a["sqm"] for a in ex.area_labels)

    if project_counter:
        ex.project = project_counter.most_common(1)[0][0]
    if not ex.rooms:
        ex.warnings.append("No room labels found — drawing may not be a floor plan.")
    if not ex.area_labels:
        ex.warnings.append("No 'X SQM' area labels found — areas unavailable.")
    return ex


def extract_from_dwg(dwg_path: str | Path) -> Extraction:
    dwg_path = Path(dwg_path)
    with tempfile.TemporaryDirectory() as td:
        json_path = Path(td) / "drawing.json"
        _dwg_to_json(dwg_path, json_path)
        return extract_from_json(json_path)
