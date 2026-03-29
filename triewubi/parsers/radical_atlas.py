"""Build a radical atlas: SVG stroke data for each Wubi 06 radical.

For each of the ~101 radicals in keys.py, produces stroke paths and medians
in two forms:

- **standalone**: the radical rendered as its own character (from graphics.txt)
- **extracted**: the radical's strokes as they appear inside a donor character,
  identified via the decomposition tree and matches field in dictionary.txt

The atlas is the data layer for intermediate keystroke visualization —
showing radicals in a ring display as the user builds a wubi code.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from triewubi.keys import KEYS, KeyInfo
from triewubi.parsers.makemeahanzi import GraphicsEntry, HanziEntry


@dataclass(slots=True)
class RadicalForm:
    source: str  # "standalone" or "extracted"
    donor: str | None  # donor character (None for standalone)
    strokes: list[str] = field(default_factory=list)  # SVG path strings
    medians: list[list[list[int]]] = field(default_factory=list)
    bbox: list[int] = field(default_factory=list)  # [x_min, y_min, x_max, y_max]


@dataclass(slots=True)
class RadicalAtlasEntry:
    radical: str
    key: str  # which key (a-y) this radical belongs to
    forms: list[RadicalForm] = field(default_factory=list)


IDS_OPS = set("⿰⿱⿲⿳⿴⿵⿶⿷⿸⿹⿺⿻")


def bbox_from_medians(medians: list[list[list[int]]]) -> list[int]:
    """Compute [x_min, y_min, x_max, y_max] from median centerline points."""
    all_x = [p[0] for stroke in medians for p in stroke]
    all_y = [p[1] for stroke in medians for p in stroke]
    if not all_x:
        return [0, 0, 0, 0]
    return [min(all_x), min(all_y), max(all_x), max(all_y)]


def _top_level_components(decomposition: str) -> list[str]:
    """Extract top-level component characters from an IDS decomposition string.

    E.g. "⿰亻也" -> ["亻", "也"], "⿱艹方" -> ["艹", "方"]
    Skips IDS operators and the unknown marker "？".
    """
    if not decomposition:
        return []
    components = []
    for ch in decomposition:
        if ch not in IDS_OPS and ch != "？":
            components.append(ch)
    return components


def _build_component_index(
    hanzi: dict[str, HanziEntry],
    graphics: dict[str, GraphicsEntry],
) -> dict[str, list[tuple[str, int, int]]]:
    """Map each component character to donor candidates.

    Returns {component_char: [(donor_char, component_index, donor_stroke_count), ...]}
    where component_index is the top-level position in the IDS decomposition.
    Only includes donors that have graphics data.
    """
    index: dict[str, list[tuple[str, int, int]]] = {}
    for char, entry in hanzi.items():
        if char not in graphics:
            continue
        if not entry.matches:
            continue
        components = _top_level_components(entry.decomposition)
        if not components:
            continue
        donor_strokes = len(graphics[char].strokes)
        for comp_idx, comp_char in enumerate(components):
            index.setdefault(comp_char, []).append((char, comp_idx, donor_strokes))
    return index


def _extract_strokes(
    radical: str,
    donor_char: str,
    component_idx: int,
    hanzi: dict[str, HanziEntry],
    graphics: dict[str, GraphicsEntry],
) -> RadicalForm | None:
    """Extract a radical's strokes from a donor character using the matches field.

    Strokes whose matches[i][0] == component_idx belong to this radical.
    Skips donors where the radical accounts for ALL strokes (no extraction value).
    """
    he = hanzi.get(donor_char)
    ge = graphics.get(donor_char)
    if not he or not ge or not he.matches:
        return None

    stroke_indices = []
    for i, m in enumerate(he.matches):
        if m is not None and len(m) > 0 and m[0] == component_idx:
            stroke_indices.append(i)

    if not stroke_indices:
        return None

    # Skip if the radical accounts for all strokes — no extraction value
    if len(stroke_indices) >= len(ge.strokes):
        return None

    strokes = [ge.strokes[i] for i in stroke_indices if i < len(ge.strokes)]
    medians = [ge.medians[i] for i in stroke_indices if i < len(ge.medians)]

    if not strokes:
        return None

    return RadicalForm(
        source="extracted",
        donor=donor_char,
        strokes=strokes,
        medians=medians,
        bbox=bbox_from_medians(medians),
    )


def _select_best_donor(
    radical: str,
    candidates: list[tuple[str, int, int]],
    hanzi: dict[str, HanziEntry],
) -> tuple[str, int] | None:
    """Pick the best donor character for extracting a radical.

    Prefers donors that are:
    - Simpler (fewer total strokes)
    - Binary decomposition (not ternary ⿲⿳)
    - Have no null matches in the radical's stroke range
    - The radical is a proper subset of the donor's strokes (not all of them)
    """
    scored: list[tuple[int, str, int]] = []
    for donor_char, comp_idx, stroke_count in candidates:
        he = hanzi.get(donor_char)
        if not he or not he.matches:
            continue
        # Count strokes belonging to this component
        comp_stroke_count = sum(
            1 for m in he.matches if m is not None and len(m) > 0 and m[0] == comp_idx
        )
        if comp_stroke_count == 0:
            continue  # no strokes matched — skip
        if comp_stroke_count >= stroke_count:
            continue  # radical IS the entire donor — no extraction value
        # Penalize ternary operators
        decomp = he.decomposition
        penalty = 5 if decomp and decomp[0] in ("⿲", "⿳") else 0
        # Check for nulls among the character's matches
        has_nulls = any(m is None for m in he.matches)
        null_penalty = 3 if has_nulls else 0
        score = stroke_count + penalty + null_penalty
        scored.append((score, donor_char, comp_idx))

    if not scored:
        return None
    scored.sort()
    return (scored[0][1], scored[0][2])


def build_atlas(
    hanzi: dict[str, HanziEntry],
    graphics: dict[str, GraphicsEntry],
    keys: dict[str, KeyInfo] | None = None,
) -> list[RadicalAtlasEntry]:
    """Build the radical atlas from makemeahanzi data.

    For each radical in the given key table:
    1. Create a standalone form from graphics.txt (if the radical is a character)
    2. Find the best donor character and extract the radical's strokes
    """
    _keys = keys or KEYS
    component_index = _build_component_index(hanzi, graphics)
    entries: list[RadicalAtlasEntry] = []

    for key_letter in sorted(_keys):
        key_info = _keys[key_letter]
        for radical in key_info.radicals:
            entry = RadicalAtlasEntry(radical=radical, key=key_letter)

            # Standalone form
            ge = graphics.get(radical)
            if ge and ge.strokes:
                entry.forms.append(
                    RadicalForm(
                        source="standalone",
                        donor=None,
                        strokes=list(ge.strokes),
                        medians=[list(m) for m in ge.medians],
                        bbox=bbox_from_medians(ge.medians),
                    )
                )

            # Extracted form from best donor
            candidates = component_index.get(radical, [])
            if candidates:
                best = _select_best_donor(radical, candidates, hanzi)
                if best:
                    donor_char, comp_idx = best
                    form = _extract_strokes(
                        radical,
                        donor_char,
                        comp_idx,
                        hanzi,
                        graphics,
                    )
                    if form:
                        entry.forms.append(form)

            entries.append(entry)

    return entries


def write_atlas(entries: list[RadicalAtlasEntry], path: Path) -> None:
    """Write the atlas as NDJSON (one line per form)."""
    with open(path, "w", encoding="utf-8") as f:
        for entry in entries:
            for form in entry.forms:
                obj = {
                    "radical": entry.radical,
                    "key": entry.key,
                    "source": form.source,
                    "donor": form.donor,
                    "strokes": form.strokes,
                    "medians": form.medians,
                    "bbox": form.bbox,
                }
                f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def parse(path: Path) -> dict[str, list[RadicalForm]]:
    """Read a radical atlas NDJSON file back into memory.

    Returns {radical: [RadicalForm, ...]} for consumption by the visualizer.
    """
    result: dict[str, list[RadicalForm]] = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            form = RadicalForm(
                source=obj["source"],
                donor=obj.get("donor"),
                strokes=obj.get("strokes", []),
                medians=obj.get("medians", []),
                bbox=obj.get("bbox", []),
            )
            result.setdefault(obj["radical"], []).append(form)
    return result
