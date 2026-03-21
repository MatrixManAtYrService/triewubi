"""Convert GlyphWiki KAGE data to makemeahanzi-compatible graphics entries.

Loads dump_newest_only.txt, renders characters via the kage-engine Serif font,
and transforms the filled SVG outlines + control-point medians into
makemeahanzi's 1024×1024 y-up coordinate space.
"""

from __future__ import annotations

import csv
import re
import sys
from pathlib import Path

from triewubi.parsers.makemeahanzi import GraphicsEntry

# kage-engine lives in sources/kage-engine as a sibling of this project
_KAGE_DIR = str(
    Path(__file__).resolve().parent.parent.parent.parent / "sources" / "kage-engine"
)

# Scale factor from KAGE's 200×200 to makemeahanzi's 1024×1024
SCALE = 1024.0 / 200.0
# KAGE grid size (for Y-flip)
KAGE_SIZE = 200.0


def _transform(x: float, y: float) -> tuple[float, float]:
    """Transform KAGE 200×200 y-down coords to makemeahanzi 1024×1024 y-up."""
    return x * SCALE, (KAGE_SIZE - y) * SCALE


def _transform_svg_d(d: str) -> str:
    """Transform all coordinates in an SVG path `d` string from KAGE to makemeahanzi space.

    Handles M, L, Q, C, T, S, Z commands (absolute only).
    Also handles paths with coordinates embedded directly after M/L (no command letter
    between coordinate pairs), as the Serif renderer sometimes produces.
    """
    _CMD_RE = re.compile(r"([MLQCTSZ])\s*((?:[^MLQCTSZ])*)", re.IGNORECASE)
    _NUM_RE = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")

    parts: list[str] = []
    for match in _CMD_RE.finditer(d):
        cmd = match.group(1)
        nums = [float(x) for x in _NUM_RE.findall(match.group(2))]

        if cmd == "Z":
            parts.append("Z")
            continue

        # Transform coordinate pairs
        transformed: list[float] = []
        for j in range(0, len(nums) - 1, 2):
            tx, ty = _transform(nums[j], nums[j + 1])
            transformed.extend([tx, ty])

        coord_str = " ".join(f"{v:.1f}" for v in transformed)
        parts.append(f"{cmd} {coord_str}")

    return " ".join(parts)


def load_dump(path: Path) -> dict[str, str]:
    """Load GlyphWiki dump_newest_only.txt into {name: kage_data}.

    Loads ``u*`` and ``cdp-*`` entries eagerly, then transitively loads any
    other entries (``aj1-*``, ``zihai-*``, ``koseki-*``, etc.) that are
    referenced via ``99:`` component links.
    """
    # First pass: load everything into a full index, but only keep u*/cdp-*
    # in the working dump.  Store the rest in a reserve dict for transitive
    # resolution.
    dump: dict[str, str] = {}
    reserve: dict[str, str] = {}
    with open(path, encoding="utf-8") as f:
        reader = csv.reader(f, delimiter="|")
        for i, row in enumerate(reader):
            if i <= 1 or len(row) < 3:
                continue
            name = row[0].strip()
            data = row[2].strip()
            if name.startswith("u") or name.startswith("cdp-"):
                dump[name] = data
            else:
                reserve[name] = data

    # Transitive pass: scan dump for 99: refs not yet in dump, pull from
    # reserve.  Repeat until no new entries are added.
    to_scan = list(dump.values())
    while to_scan:
        next_scan: list[str] = []
        for data in to_scan:
            for stroke_data in data.split("$"):
                cols = stroke_data.split(":")
                if cols[0] == "99" and len(cols) > 7:
                    name = cols[7]
                    if name not in dump and name in reserve:
                        dump[name] = reserve[name]
                        next_scan.append(reserve[name])
        to_scan = next_scan

    # Strip @N version suffixes from 99: component references in all entries.
    # The dump only has current versions — versioned refs like "u6614-07@5"
    # won't resolve unless rewritten to their base name.
    _VERSION_RE = re.compile(r"@\d+$")
    patched = 0
    for name in list(dump):
        data = dump[name]
        if "@" not in data:
            continue
        parts = data.split("$")
        changed = False
        for pi, part in enumerate(parts):
            cols = part.split(":")
            if cols[0] == "99" and len(cols) > 7 and "@" in cols[7]:
                bare = _VERSION_RE.sub("", cols[7])
                if bare != cols[7] and bare in dump:
                    cols[7] = bare
                    parts[pi] = ":".join(cols)
                    changed = True
        if changed:
            dump[name] = "$".join(parts)
            patched += 1

    return dump


def _char_to_glyph_name(char: str) -> str:
    """Convert a character to its GlyphWiki glyph name."""
    return f"u{ord(char):x}"


def _is_self_redirect(data: str, base: str) -> bool:
    """Check if KAGE data is a single 99: redirect back to the base glyph name."""
    if "$" in data:
        return False
    cols = data.split(":")
    return cols[0] == "99" and len(cols) > 7 and cols[7] == base


def resolve_kage_data(char: str, dump: dict[str, str]) -> str | None:
    """Resolve KAGE data for a character, preferring Chinese (-g) variants.

    Skips variant entries that are just redirects back to the base glyph name,
    which would cause infinite recursion in the renderer.
    """
    base = _char_to_glyph_name(char)
    # Try Chinese variant first, then bare name, then Japanese variant
    for name in (f"{base}-g", base, f"{base}-j"):
        if name in dump:
            data = dump[name]
            if name != base and _is_self_redirect(data, base):
                continue  # skip redirect, try next variant
            return data
    return None


def _init_kage(dump: dict[str, str]):
    """Create a Kage instance with Serif font and all dump components loaded."""
    if _KAGE_DIR not in sys.path:
        sys.path.insert(0, _KAGE_DIR)
    from kage import Kage
    from kage.font.serif import Serif

    k = Kage(ignore_component_version=True)
    k.font = Serif()
    for name, data in dump.items():
        k.components.push(name, data)
    return k


def _extract_path_d(elem) -> str | None:
    """Extract the `d` attribute from an svgwrite Path element."""
    svg = elem.tostring()
    m = re.search(r'd="([^"]+)"', svg)
    return m.group(1) if m else None


def _median_from_stroke(stroke) -> list[list[int]]:
    """Extract median (centerline) points from a KAGE Stroke's control points.

    Uses the stroke's vec_1..vec_4 coordinates, transformed to makemeahanzi space.
    The control points define the stroke's path through the character.
    """
    import numpy as np

    a1 = stroke.a1_100
    points: list[tuple[float, float]] = []

    # Always start with vec_1
    v1 = (float(stroke.vec_1.x), float(stroke.vec_1.y))
    v2 = (float(stroke.vec_2.x), float(stroke.vec_2.y))
    v3 = (float(stroke.vec_3.x), float(stroke.vec_3.y))
    v4 = (float(stroke.vec_4.x), float(stroke.vec_4.y))

    if a1 == 1:
        # Straight line: vec_1 → vec_2
        points = [v1, v2]
    elif a1 in (2, 12):
        # Quadratic curve: vec_1 → vec_2 (control) → vec_3
        points = [v1]
        for i in range(1, 9):
            t = i / 8
            u = 1 - t
            x = u * u * v1[0] + 2 * u * t * v2[0] + t * t * v3[0]
            y = u * u * v1[1] + 2 * u * t * v2[1] + t * t * v3[1]
            points.append((x, y))
    elif a1 == 3:
        # Bend: vec_1 → vec_2 → vec_3
        points = [v1, v2, v3]
    elif a1 == 4:
        # OTSU curve: vec_1 → vec_2 → vec_3
        points = [v1, v2, v3]
    elif a1 == 6:
        # Cubic curve: vec_1 → vec_2,vec_3 (controls) → vec_4
        points = [v1]
        for i in range(1, 9):
            t = i / 8
            u = 1 - t
            x = (
                u**3 * v1[0]
                + 3 * u**2 * t * v2[0]
                + 3 * u * t**2 * v3[0]
                + t**3 * v4[0]
            )
            y = (
                u**3 * v1[1]
                + 3 * u**2 * t * v2[1]
                + 3 * u * t**2 * v3[1]
                + t**3 * v4[1]
            )
            points.append((x, y))
    elif a1 == 7:
        # Vertical slash: vec_1 → vec_2 then curve → vec_3 → vec_4
        points = [v1, v2]
        for i in range(1, 9):
            t = i / 8
            u = 1 - t
            x = u * u * v2[0] + 2 * u * t * v3[0] + t * t * v4[0]
            y = u * u * v2[1] + 2 * u * t * v3[1] + t * t * v4[1]
            points.append((x, y))
    else:
        # Unknown type — use available points
        points = [v1, v2]
        if not (np.isnan(v3[0]) or np.isnan(v3[1])):
            points.append(v3)
        if not (np.isnan(v4[0]) or np.isnan(v4[1])):
            points.append(v4)

    # Transform to makemeahanzi space and deduplicate adjacent points
    transformed: list[list[int]] = []
    for x, y in points:
        tx, ty = _transform(x, y)
        pt = [round(tx), round(ty)]
        if not transformed or pt != transformed[-1]:
            transformed.append(pt)

    return transformed


def convert_character(char: str, kage, dump: dict[str, str]) -> GraphicsEntry | None:
    """Convert a single character from KAGE data to a GraphicsEntry.

    Uses the Serif renderer for calligraphic filled outlines. Tracks which
    SVG path elements belong to each logical stroke by monitoring canvas
    element count during rendering.

    Medians are derived from KAGE control points (not from SVG paths).
    """
    import svgwrite

    data = resolve_kage_data(char, dump)
    if not data:
        return None

    glyph_name = _char_to_glyph_name(char)
    kage.components.push(glyph_name, data)

    # Get the flat list of Stroke objects (for medians)
    try:
        stroke_objects = kage.get_each_strokes(data)
    except Exception:
        return None
    if not stroke_objects:
        return None

    # Render with Serif: process strokes individually to track boundaries
    font = kage.font
    from kage.font.serif.serif_stroke import SerifStroke

    serif_strokes = [SerifStroke(s) for s in stroke_objects]
    font.serif_strokes = serif_strokes
    font.adjust_stroke()

    canvas = svgwrite.Drawing(size=("200", "200"))

    strokes: list[str] = []
    medians: list[list[list[int]]] = []

    for si, serif_stroke in enumerate(serif_strokes):
        # Record element count before this stroke is drawn
        before = len(canvas.elements)

        # Draw just this one stroke using the font's draw_strokes logic
        # We temporarily set serif_strokes to just this one
        saved = font.serif_strokes
        font.serif_strokes = [serif_stroke]
        font.draw_strokes(canvas)
        font.serif_strokes = saved

        after = len(canvas.elements)
        if after <= before:
            continue

        # Extract and combine all SVG paths for this stroke
        stroke_parts: list[str] = []
        for ei in range(before, after):
            d = _extract_path_d(canvas.elements[ei])
            if d:
                transformed_d = _transform_svg_d(d)
                if transformed_d:
                    stroke_parts.append(transformed_d)

        if not stroke_parts:
            continue

        # Combine multiple SVG paths into one compound path
        combined = " ".join(stroke_parts)
        strokes.append(combined)

        # Median from KAGE control points
        median = _median_from_stroke(stroke_objects[si])
        if len(median) < 2:
            # Fallback: use first/last points from outline
            median = [median[0], median[0]] if median else [[512, 512], [512, 512]]
        medians.append(median)

    if not strokes:
        return None

    return GraphicsEntry(character=char, strokes=strokes, medians=medians)


def find_missing_components(
    data: str, dump: dict[str, str], _seen: set[str] | None = None
) -> list[str]:
    """Recursively find unresolvable 99: component references in KAGE data."""
    if _seen is None:
        _seen = set()
    missing: list[str] = []
    for stroke_data in data.split("$"):
        cols = stroke_data.split(":")
        if cols[0] == "99" and len(cols) > 7:
            name = cols[7]
            if name in _seen:
                continue  # cycle
            component = dump.get(name, "")
            if not component:
                missing.append(name)
            else:
                _seen.add(name)
                missing.extend(find_missing_components(component, dump, _seen))
    return missing


def diagnose_character(
    char: str, kage, dump: dict[str, str]
) -> dict:
    """Diagnose why a character fails to render. Returns a diagnostic dict.

    Failure stages: no_kage_data, missing_components, get_strokes_exception,
    zero_strokes, serif_exception, zero_rendered, success.
    """
    import svgwrite

    codepoint = f"U+{ord(char):04X}"
    result: dict = {"char": char, "codepoint": codepoint}

    data = resolve_kage_data(char, dump)
    if not data:
        result["stage"] = "no_kage_data"
        return result

    result["kage_data"] = data

    # Check for missing components
    missing = find_missing_components(data, dump)
    result["missing_components"] = missing
    if missing:
        result["stage"] = "missing_components"
        return result

    glyph_name = _char_to_glyph_name(char)
    kage.components.push(glyph_name, data)

    # Try get_each_strokes
    try:
        stroke_objects = kage.get_each_strokes(data)
    except Exception as exc:
        result["stage"] = "get_strokes_exception"
        result["error_type"] = type(exc).__name__
        result["error_message"] = str(exc)
        return result

    if not stroke_objects:
        result["stage"] = "zero_strokes"
        return result

    # Try Serif rendering
    font = kage.font
    from kage.font.serif.serif_stroke import SerifStroke

    try:
        serif_strokes = [SerifStroke(s) for s in stroke_objects]
        font.serif_strokes = serif_strokes
        font.adjust_stroke()
    except Exception as exc:
        result["stage"] = "serif_exception"
        result["error_type"] = type(exc).__name__
        result["error_message"] = str(exc)
        return result

    canvas = svgwrite.Drawing(size=("200", "200"))
    rendered = 0

    for si, serif_stroke in enumerate(serif_strokes):
        before = len(canvas.elements)
        saved = font.serif_strokes
        font.serif_strokes = [serif_stroke]
        try:
            font.draw_strokes(canvas)
        except Exception as exc:
            font.serif_strokes = saved
            result["stage"] = "serif_exception"
            result["error_type"] = type(exc).__name__
            result["error_message"] = str(exc)
            result["stroke_index"] = si
            return result
        font.serif_strokes = saved

        after = len(canvas.elements)
        if after > before:
            rendered += 1

    if rendered == 0:
        result["stage"] = "zero_rendered"
        return result

    result["stage"] = "success"
    return result
