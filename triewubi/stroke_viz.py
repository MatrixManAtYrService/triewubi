"""Compute stroke colors for Wubi character visualization.

Maps wubi keystrokes to character strokes via the decomposition tree,
producing colored SVG data for browser rendering.
"""

from __future__ import annotations

import math

from triewubi.keys import KEYS, MNEMONIC_ITEMS, ZONE_NAMES, KeyInfo, MnemonicItem
from triewubi.parsers.makemeahanzi import GraphicsEntry, HanziEntry
from triewubi.parsers.radical_atlas import RadicalForm

COLORS = ["#0077BB", "#EE7733", "#009988", "#CC3377"]  # blue, orange, teal, magenta
GRAY = "#888888"
QWERTY = "qwertyuiophjklmxcvbnasdfg"  # clockwise from top-left matching ring layout
_QWERTY_ORDER = {ch: i for i, ch in enumerate(QWERTY)}

# --- IDS parsing ---

_IDS_ARITY: dict[str, int] = {
    "⿰": 2,
    "⿱": 2,
    "⿴": 2,
    "⿵": 2,
    "⿶": 2,
    "⿷": 2,
    "⿸": 2,
    "⿹": 2,
    "⿺": 2,
    "⿻": 2,
    "⿲": 3,
    "⿳": 3,
}


def _parse_ids_subtree(chars: list[str], start: int) -> tuple[str, int]:
    """Parse one IDS subtree, return (component_string, end_index)."""
    if start >= len(chars):
        return ("", start)
    ch = chars[start]
    if ch in _IDS_ARITY:
        arity = _IDS_ARITY[ch]
        pos = start + 1
        children: list[str] = []
        for _ in range(arity):
            child, pos = _parse_ids_subtree(chars, pos)
            children.append(child)
        return (ch + "".join(children), pos)
    return (ch, start + 1)


def _parse_top_components(decomposition: str) -> list[str]:
    """Parse an IDS string and return the top-level component names."""
    if not decomposition:
        return []
    chars = list(decomposition)
    if chars[0] not in _IDS_ARITY:
        return [decomposition]
    arity = _IDS_ARITY[chars[0]]
    pos = 1
    components: list[str] = []
    for _ in range(arity):
        comp, pos = _parse_ids_subtree(chars, pos)
        components.append(comp)
    return components


def classify_stroke(median: list[list[int]]) -> int:
    """Classify a stroke's type from its median (centerline) points.

    Returns a zone number matching the wubi zones:
        1 = 横 horizontal
        2 = 竖 vertical
        3 = 撇 left-falling
        4 = 点 dot/press (includes right-falling)
        5 = 折 turning/hook
        0 = unknown
    """
    if len(median) < 2:
        return 0

    # Check for sharp turns at individual points.
    # Threshold 75° filters out gentle curves in 撇 strokes (~60°) while
    # catching clear direction changes.  Real 折 strokes that bend gradually
    # (like 口's second stroke) are caught by the half-turn check below.
    if len(median) >= 3:
        for i in range(1, len(median) - 1):
            v1x = median[i][0] - median[i - 1][0]
            v1y = median[i][1] - median[i - 1][1]
            v2x = median[i + 1][0] - median[i][0]
            v2y = median[i + 1][1] - median[i][1]
            mag1 = math.hypot(v1x, v1y)
            mag2 = math.hypot(v2x, v2y)
            if mag1 > 20 and mag2 > 20:
                cos_a = (v1x * v2x + v1y * v2y) / (mag1 * mag2)
                cos_a = max(-1.0, min(1.0, cos_a))
                if math.acos(cos_a) > math.pi * 5 / 12:  # 75°
                    return 5  # turning/hook

    # Check for gradual turns: compare first-half vs second-half direction.
    # Kept at 60° — this catches 折 strokes like 口, 七, 巨 whose bends
    # are spread over many points rather than concentrated at one vertex.
    if len(median) >= 4:
        mid = len(median) // 2
        dx1 = median[mid][0] - median[0][0]
        dy1 = median[mid][1] - median[0][1]
        dx2 = median[-1][0] - median[mid][0]
        dy2 = median[-1][1] - median[mid][1]
        mag1 = math.hypot(dx1, dy1)
        mag2 = math.hypot(dx2, dy2)
        if mag1 > 20 and mag2 > 20:
            cos_a = (dx1 * dx2 + dy1 * dy2) / (mag1 * mag2)
            cos_a = max(-1.0, min(1.0, cos_a))
            if math.acos(cos_a) > math.pi / 3:
                return 5  # turning/hook

    # Overall direction (makemeahanzi: y increases upward)
    dx = median[-1][0] - median[0][0]
    dy = median[-1][1] - median[0][1]
    abs_dx = abs(dx)
    abs_dy = abs(dy)
    length = math.hypot(dx, dy)

    # Very short stroke → dot
    if length < 150:
        return 4

    # 撇 priority: any stroke going down-left with meaningful leftward
    # movement is left-falling.  This catches both 平撇 (flat, like 手's
    # first stroke) and 竖撇 (steep, like 白's first stroke).  A true 竖
    # drifts at most a few percent horizontally.
    if dx < 0 and dy < 0 and abs_dx > abs_dy * 0.15:
        return 3  # left-falling (撇)

    if abs_dx > abs_dy * 1.5:
        return 1  # horizontal
    if abs_dy > abs_dx * 1.5:
        return 2  # vertical
    if dx < 0:
        return 3  # left-falling (撇)
    return 4  # right-falling / press (点/捺)


def keys_per_char(text: str, num_keys: int) -> list[list[int]]:
    """Assign global key indices to each character in a phrase.

    Follows wubi phrase encoding rules:
    - 1-char: all keys -> char 0
    - 2-char: keys 0,1 -> char 0; keys 2,3 -> char 1
    - 3-char: key 0 -> char 0; key 1 -> char 1; keys 2,3 -> char 2
    - 4+ char: key 0 -> char 0; key 1 -> char 1; key 2 -> char 2; key 3 -> last char
    """
    n = len(text)
    if n == 1:
        return [list(range(num_keys))]
    elif n == 2:
        return [
            [i for i in range(min(num_keys, 2))],
            [i for i in range(2, num_keys)],
        ]
    elif n == 3:
        return [
            [0] if num_keys > 0 else [],
            [1] if num_keys > 1 else [],
            [i for i in range(2, num_keys)],
        ]
    else:
        result: list[list[int]] = []
        for ci in range(n):
            if ci == 0:
                result.append([0] if num_keys > 0 else [])
            elif ci == 1:
                result.append([1] if num_keys > 1 else [])
            elif ci == 2:
                result.append([2] if num_keys > 2 else [])
            elif ci == n - 1:
                result.append([3] if num_keys > 3 else [])
            else:
                result.append([])
        return result


def _color_for_key(key_index: int) -> str:
    """Get the color for a key index, clamping to the palette size."""
    return COLORS[min(key_index, len(COLORS) - 1)]


def _split_strokes_to_keys(
    stroke_indices: list[int],
    keys: list[int],
) -> dict[int, list[int]]:
    """Assign key indices to strokes by splitting them proportionally among keys.

    When there are more keys than strokes, a single stroke receives multiple
    keys (enabling split-color rendering in the browser).
    """
    n_strokes = len(stroke_indices)
    n_keys = len(keys)
    result: dict[int, list[int]] = {si: [] for si in stroke_indices}
    if n_strokes == 0:
        return result
    if n_keys >= n_strokes:
        # More keys than strokes: iterate keys, assign each to a stroke
        for ki_idx in range(n_keys):
            si_idx = min(ki_idx * n_strokes // n_keys, n_strokes - 1)
            result[stroke_indices[si_idx]].append(keys[ki_idx])
    else:
        # More strokes than keys: each stroke gets one key
        for j, si in enumerate(stroke_indices):
            ki = min(j * n_keys // n_strokes, n_keys - 1)
            result[si].append(keys[ki])
    return result


def _primary(assignments: list[list[int] | None]) -> list[int | None]:
    """Extract the primary (first) key from each multi-key assignment."""
    return [a[0] if a else None for a in assignments]


def _is_key_face(stem: str) -> bool:
    """Check if stem represents a key-face character (e.g. 大 stem dddd)."""
    return len(stem) == 4 and len(set(stem)) == 1


def _id_code_keys(stem: str, n_components: int) -> set[int]:
    """Return the set of stem positions that are identification codes.

    An identification code (识别码) is the trailing key(s) in a stem
    when the number of top-level components is fewer than the stem length.
    The last ``len(stem) - n_components`` keys encode structure × zone,
    not radicals.  Returns an empty set when there's no surplus.
    """
    if not stem or n_components <= 0 or n_components >= len(stem):
        return set()
    return set(range(n_components, len(stem)))


def _leaf_radical_count(
    comp_str: str,
    decompositions: dict[str, str] | None,
    max_depth: int = 3,
) -> int:
    """Count leaf-level radicals by recursively decomposing a component.

    A component that decomposes into N sub-components contributes N leaf
    radicals (recursively).  A component with no further decomposition
    contributes 1.
    """
    if max_depth <= 0 or not decompositions:
        return 1
    # Try to decompose: either inline IDS (len > 1) or lookup in decompositions
    if len(comp_str) == 1:
        decomp = decompositions.get(comp_str, "")
        if decomp and decomp != "？":
            sub = _parse_top_components(decomp)
            if len(sub) > 1:
                return sum(_leaf_radical_count(s, decompositions, max_depth - 1) for s in sub)
        return 1
    sub = _parse_top_components(comp_str)
    if len(sub) > 1:
        return sum(_leaf_radical_count(s, decompositions, max_depth - 1) for s in sub)
    return 1


def _per_component_leaf_counts(
    components: list[str],
    decompositions: dict[str, str] | None,
    stem_len: int,
) -> list[int]:
    """Compute leaf radical counts per top-level component.

    Recursively decomposes each component until the total count reaches
    stem_len or we can't decompose further.  This tells us how many
    stem keys each component should receive.
    """
    counts = [_leaf_radical_count(c, decompositions, max_depth=3) for c in components]
    # Cap total to stem_len (at most 1 trailing id code is common;
    # don't over-decompose past what the stem needs)
    total = sum(counts)
    if total > stem_len:
        # Scale back: use raw top-level count as fallback
        counts = [1] * len(components)
    return counts


def _assign_strokes_to_keys(
    matches: list[list[int] | None],
    key_indices: list[int],
    num_strokes: int,
    *,
    stem: str = "",
    decompositions: dict[str, str] | None = None,
    decomposition: str = "",
) -> list[list[int] | None]:
    """Map each stroke to key indices based on its decomposition component.

    Uses a single sequential component-based algorithm:
    1. No keys → all None
    2. Key-face (stem xxxx) → all strokes get first key
    3. Atomic (all matches None) → split proportionally across keys
    4. Normal → group by matches[i][0], distribute keys to components

    When *decompositions* is provided, recursively decomposes components
    to get a more accurate leaf-radical count.  This improves key
    distribution and identification code detection for characters whose
    top-level decomposition has fewer components than the stem has keys.

    Returns a list of lists of key indices per stroke.  Most strokes get
    a single-element list, but when there are more keys than strokes (e.g.
    一 with stem ggll and 1 stroke), a stroke may receive multiple keys
    for split-color rendering.  None means unmapped.
    """
    if not key_indices:
        return [None] * num_strokes

    # Key-face: all strokes belong to the single repeated key
    if _is_key_face(stem):
        return [[key_indices[0]]] * num_strokes

    # Collect unique top-level component indices from matches
    top_components: set[int] = set()
    for m in matches:
        if m is not None and len(m) > 0:
            top_components.add(m[0])

    if not top_components:
        # All matches are null (atomic character like 人).
        all_strokes = list(range(num_strokes))
        stroke_key_map = _split_strokes_to_keys(all_strokes, key_indices)
        return [stroke_key_map.get(i) for i in range(num_strokes)]

    sorted_components = sorted(top_components)
    n_comp = len(sorted_components)

    # Get per-component leaf radical counts via recursive decomposition.
    # This lets us distribute keys proportionally and detect id codes
    # more accurately (e.g. 命 ⿹令口: 令→3 leaves + 口→1 = 4, matching
    # stem "wgkb" length 4, so no id codes).
    comp_names: list[str] = []
    if decompositions and decomposition:
        comp_names = _parse_top_components(decomposition)
    leaf_counts = (
        _per_component_leaf_counts(comp_names, decompositions, len(stem))
        if comp_names and len(comp_names) == n_comp
        else [1] * n_comp
    )
    total_leaves = sum(leaf_counts)

    # Identification code keys don't represent radicals — exclude them.
    # Use total_leaves instead of n_comp for more accurate detection.
    id_positions = _id_code_keys(stem, total_leaves)
    radical_keys = [ki for pos, ki in enumerate(key_indices) if pos not in id_positions]
    if not radical_keys:
        radical_keys = list(key_indices)
    num_radical_keys = len(radical_keys)

    # Distribute keys to components weighted by leaf radical count.
    # Each component gets keys proportional to its leaf count.
    comp_keys: dict[int, list[int]] = {}
    key_cursor = 0
    for i, comp_idx in enumerate(sorted_components):
        if i < n_comp - 1:
            n_keys = max(1, leaf_counts[i] * num_radical_keys // total_leaves)
            n_keys = min(n_keys, num_radical_keys - key_cursor - (n_comp - 1 - i))
            n_keys = max(1, n_keys)
            comp_keys[comp_idx] = radical_keys[key_cursor : key_cursor + n_keys]
            key_cursor += n_keys
        else:
            # Last component gets remaining keys
            comp_keys[comp_idx] = radical_keys[key_cursor:]

    # Group stroke indices by their top-level component
    comp_strokes: dict[int, list[int]] = {c: [] for c in sorted_components}
    for i in range(num_strokes):
        match = matches[i] if i < len(matches) else None
        if match is not None and len(match) > 0:
            comp_idx = match[0]
            if comp_idx in comp_strokes:
                comp_strokes[comp_idx].append(i)

    # Assign keys per component
    stroke_key_map: dict[int, list[int]] = {}
    for comp_idx in sorted_components:
        keys = comp_keys[comp_idx]
        strokes = comp_strokes[comp_idx]

        if len(keys) <= 1 or len(strokes) == 0:
            key = keys[0] if keys else key_indices[-1]
            for si in strokes:
                stroke_key_map[si] = [key]
        else:
            # Multiple keys for this component — try deeper match paths
            sub_groups = _subdivide_component(comp_idx, strokes, matches, len(keys))

            if len(sub_groups) >= len(keys):
                sorted_sub_keys = sorted(sub_groups.keys())
                for gi, sk in enumerate(sorted_sub_keys):
                    ki = min(gi, len(keys) - 1)
                    for si in sub_groups[sk]:
                        stroke_key_map[si] = [keys[ki]]
            else:
                stroke_key_map.update(_split_strokes_to_keys(strokes, keys))

    return [stroke_key_map.get(i) for i in range(num_strokes)]


def _subdivide_component(
    comp_idx: int,
    strokes: list[int],
    matches: list[list[int] | None],
    n_keys: int,
    max_depth: int = 5,
) -> dict[tuple, list[int]]:
    """Find the shallowest match-path depth that yields >= n_keys sub-groups.

    Tries depth 2, 3, ... up to max_depth.  Returns the sub-groups at the
    first depth that has enough divisions, or the deepest tried.
    """
    best: dict[tuple, list[int]] = {}
    for depth in range(2, max_depth + 1):
        groups: dict[tuple, list[int]] = {}
        for si in strokes:
            m = matches[si] if si < len(matches) else None
            if m is not None and len(m) >= depth:
                key = tuple(m[:depth])
            elif m is not None:
                key = tuple(m)
            else:
                key = (comp_idx,)
            groups.setdefault(key, []).append(si)
        best = groups
        if len(groups) >= n_keys:
            break
    return best


def _inherit_neighbors(assignments: list[list[int] | None]) -> list[list[int] | None]:
    """Fill None entries by inheriting from the nearest non-None neighbor.

    Handles connecting/residual strokes not mapped to any component
    in the decomposition tree (e.g. 巨 → ⿷匚？).
    """
    result = list(assignments)
    for i in range(len(result)):
        if result[i] is None:
            val = None
            for j in range(i + 1, len(result)):
                if result[j] is not None:
                    val = result[j]
                    break
            if val is None:
                for j in range(i - 1, -1, -1):
                    if result[j] is not None:
                        val = result[j]
                        break
            result[i] = val
    return result


def _annotate_strokes(
    assignments: list[int | None],
    matches: list[list[int] | None],
    stem: str,
    decomposition: str,
    key_indices: list[int],
    *,
    active_stem_positions: set[int] | None = None,
    phrase_code: str = "",
    char_global_keys: list[int] | None = None,
    keys: dict[str, KeyInfo] | None = None,
) -> list[dict]:
    """Produce per-stroke annotations explaining why each stroke got its color.

    Each annotation is a dict with keys: key, key_index, component, reason.
    When active_stem_positions is provided, strokes assigned to inactive
    stem positions are annotated as gray.
    """
    components = _parse_top_components(decomposition) if decomposition else []

    # Build component index → component name mapping
    comp_names: dict[int, str] = {}
    if components:
        for ci, name in enumerate(components):
            comp_names[ci] = name

    annotations: list[dict] = []
    for i, assignment in enumerate(assignments):
        ann: dict = {}
        if not key_indices or assignment is None:
            ann["reason"] = "no decomposition data available"
            annotations.append(ann)
            continue

        # Which stem position does this assignment correspond to?
        stem_pos = None
        for sp, ki in enumerate(key_indices):
            if ki == assignment:
                stem_pos = sp
                break

        # Check if this stem position is active (typed by user)
        if active_stem_positions is not None and stem_pos not in active_stem_positions:
            ann["reason"] = "gray: not covered by typed keys"
            annotations.append(ann)
            continue

        key_letter = (
            stem[stem_pos].upper()
            if stem and stem_pos is not None and stem_pos < len(stem)
            else "?"
        )

        # Use phrase-level key letter if available
        if char_global_keys is not None and stem_pos is not None:
            # Map stem_pos back to the global key index
            local_idx = (
                list(active_stem_positions or set()).index(stem_pos)
                if active_stem_positions and stem_pos in active_stem_positions
                else 0
            )
            if local_idx < len(char_global_keys):
                gk = char_global_keys[local_idx]
                if gk < len(phrase_code):
                    key_letter = phrase_code[gk].upper()

        ann["key"] = key_letter
        ann["key_index"] = assignment

        if _is_key_face(stem):
            ann["component"] = stem[0].upper()
            ann["reason"] = f"key-face radical on key {key_letter}"
            annotations.append(ann)
            continue

        # Check if all matches are None (atomic)
        all_null = all(m is None for m in matches)
        if all_null:
            ann["reason"] = "atomic character, strokes split across keys"
            annotations.append(ann)
            continue

        # Normal case — identify component
        m = matches[i] if i < len(matches) else None
        if m is not None and len(m) > 0:
            comp_idx = m[0]
            comp_name = comp_names.get(comp_idx, "?")
            ann["component"] = comp_name
            _keys = keys or KEYS
            k = _keys.get(key_letter.lower())
            zone_name = ""
            if k:
                zone_zh, zone_en = ZONE_NAMES[k.zone]
                zone_name = f" (zone {k.zone}, {zone_zh})"
            ann["reason"] = f"component {comp_name} → key {key_letter}{zone_name}"
        else:
            ann["reason"] = "inherited from neighboring stroke"

        annotations.append(ann)

    return annotations


def stroke_colors_for_char(
    matches: list[list[int] | None],
    key_indices: list[int],
    num_strokes: int,
    *,
    stem: str = "",
) -> list[str | list[str]]:
    """Map each stroke to hex color(s) based on its decomposition component.

    Returns a list of colors per stroke.  Most strokes get a single hex
    string, but when multiple keys claim a stroke (more keys than strokes),
    a list of hex strings is returned for split-color rendering.
    """
    assignments = _assign_strokes_to_keys(
        matches,
        key_indices,
        num_strokes,
        stem=stem,
    )
    assignments = _inherit_neighbors(assignments)
    result: list[str | list[str]] = []
    for a in assignments:
        if a is None:
            result.append(GRAY)
        elif len(a) > 1:
            result.append([_color_for_key(ki) for ki in a])
        else:
            result.append(_color_for_key(a[0]))
    return result


def _expand_active_by_component(
    assignments: list[list[int] | None],
    matches: list[list[int] | None],
    active_stem_positions: list[int],
    active_color_indices: list[int],
) -> dict[int, int]:
    """Expand active stem positions to cover entire top-level components.

    When a typed key activates stem position P, and P's strokes belong to
    component C, ALL stem positions whose strokes also belong to C inherit
    that color.  This ensures that typing S for 奇 (⿱大可) colors all of
    可, not just the sub-portion assigned to stem position 1.

    Accepts multi-key assignments (list of key indices per stroke) but uses
    the primary (first) key for component mapping.

    Returns a mapping from stem position → color index.
    """
    pos_to_color = dict(zip(active_stem_positions, active_color_indices))

    # Find which top-level component each stem position primarily maps to
    pos_to_comp: dict[int, int | None] = {}
    for i, a in enumerate(assignments):
        if a is None:
            continue
        # Handle multi-key: map each key in the list to its component
        keys_list = a if isinstance(a, list) else [a]
        for ki in keys_list:
            if ki in pos_to_comp:
                continue
            m = matches[i] if i < len(matches) else None
            if m is not None and len(m) > 0:
                pos_to_comp[ki] = m[0]
            elif ki not in pos_to_comp:
                pos_to_comp[ki] = None

    # For each active position, find its component and propagate
    comp_to_color: dict[int, int] = {}
    for pos, color in pos_to_color.items():
        comp = pos_to_comp.get(pos)
        if comp is not None and comp not in comp_to_color:
            comp_to_color[comp] = color

    # Expand: any stem position belonging to an active component gets that color
    expanded = dict(pos_to_color)
    for pos, comp in pos_to_comp.items():
        if pos not in expanded and comp is not None and comp in comp_to_color:
            expanded[pos] = comp_to_color[comp]

    return expanded


def stroke_color_indices_for_char(
    matches: list[list[int] | None],
    num_strokes: int,
    stem_key_count: int,
    active_stem_positions: list[int],
    active_color_indices: list[int],
    *,
    stem: str = "",
    decompositions: dict[str, str] | None = None,
    decomposition: str = "",
) -> list[int]:
    """Compute 1-based color indices using stem-aware key masking.

    Assigns strokes to keys using the full stem (all stem_key_count keys),
    then colors strokes whose assigned key is in active_stem_positions.
    When a typed key touches a component, all strokes of that component
    are colored (not just the sub-portion assigned to that stem position).
    Returns 0 for gray (unassigned or masked out by inactive keys).
    """
    full_keys = list(range(stem_key_count))
    assignments = _assign_strokes_to_keys(
        matches,
        full_keys,
        num_strokes,
        stem=stem,
        decompositions=decompositions,
        decomposition=decomposition,
    )
    assignments = _inherit_neighbors(assignments)
    pos_to_color = _expand_active_by_component(
        assignments,
        matches,
        active_stem_positions,
        active_color_indices,
    )
    primary = _primary(assignments)
    return [pos_to_color.get(a, 0) for a in primary]


def compute_stroke_colors(
    committed: list[dict],
    hanzi: dict[str, HanziEntry],
    graphics: dict[str, GraphicsEntry],
    char_stems: dict[str, str],
    overrides: dict | None = None,
    keys: dict[str, KeyInfo] | None = None,
) -> list[list[list[int] | None]]:
    """Compute stroke color indices for all committed items.

    char_stems maps individual characters to their full wubi stem code.

    Returns list (per item) of list (per char in item) of list (per stroke)
    of int. Color indices are 1-based (1-4); 0 means gray/uncolored.
    None for a character means no graphics data available.
    """
    decomps = {ch: he.decomposition for ch, he in hanzi.items() if he.decomposition}
    result: list[list[list[int] | None]] = []

    for item in committed:
        text = item["char"]
        code = item["code"]
        num_phrase_keys = len(code)
        # Global key indices per character in the phrase
        char_key_indices = keys_per_char(text, num_phrase_keys)

        item_colors: list[list[int] | None] = []
        for ci, ch in enumerate(text):
            ge = graphics.get(ch)
            if ge is None:
                item_colors.append(None)
                continue

            he = hanzi.get(ch)
            matches = he.matches if he else []
            num_strokes = len(ge.strokes)

            # Full stem for this individual character
            char_stem = char_stems.get(ch, "")
            stem_key_count = len(char_stem) if char_stem else num_strokes

            # Which global keys does this character get from the phrase?
            global_keys = char_key_indices[ci] if ci < len(char_key_indices) else []

            # Map typed phrase keys to stem positions.
            # For a single-char input, all stem keys are active.
            # For a 4-char phrase, each char gets 1 typed key → only
            # that key's stem position is active (rest are gray).
            active_stem_positions: list[int] = []
            active_color_indices: list[int] = []
            for gki, gk in enumerate(global_keys):
                # Which stem position does this global key correspond to?
                # keys_per_char assigns keys sequentially, and stem positions
                # map 1:1 to the keys assigned to this character.
                stem_pos = gki
                if stem_pos < stem_key_count:
                    active_stem_positions.append(stem_pos)
                    active_color_indices.append(gk + 1)

            decomp = he.decomposition if he else ""
            colors = stroke_color_indices_for_char(
                matches,
                num_strokes,
                stem_key_count,
                active_stem_positions,
                active_color_indices,
                stem=char_stem,
                decompositions=decomps,
                decomposition=decomp,
            )
            # Zone filtering: grey out strokes whose zone doesn't match
            # their assigned key's zone.
            if char_stem and ge:
                from triewubi.radical_matching import get_zone_grey_strokes

                _keys = keys or KEYS
                # Override strokes: use radical stroke classification
                zg = get_zone_grey_strokes(ch, char_stem, overrides, graphics, keys=_keys)
                override_stroke_set: set[int] = set()
                if overrides:
                    from triewubi.radical_matching import get_stroke_overrides

                    so = get_stroke_overrides(ch, char_stem, overrides)
                    for indices in so.values():
                        override_stroke_set.update(indices)
                # Non-override strokes: classify character stroke directly
                full_keys = list(range(stem_key_count))
                decomp = he.decomposition if he else ""
                asgn = _assign_strokes_to_keys(
                    matches,
                    full_keys,
                    num_strokes,
                    stem=char_stem,
                    decompositions=decomps,
                    decomposition=decomp,
                )
                asgn = _primary(_inherit_neighbors(asgn))
                for si, pos in enumerate(asgn):
                    if si in override_stroke_set or si in zg or pos is None:
                        continue
                    if pos < len(char_stem):
                        ki = _keys.get(char_stem[pos])
                        if ki and si < len(ge.medians) and ge.medians[si]:
                            if classify_stroke(ge.medians[si]) != ki.zone:
                                zg.add(si)
                if zg:
                    colors = [0 if i in zg else c for i, c in enumerate(colors)]
            item_colors.append(colors)

        result.append(item_colors)

    return result


def compute_stroke_annotations(
    committed: list[dict],
    hanzi: dict[str, HanziEntry],
    graphics: dict[str, GraphicsEntry],
    char_stems: dict[str, str],
    keys: dict[str, KeyInfo] | None = None,
) -> list[list[list[dict] | None]]:
    """Compute per-stroke annotations for all committed items.

    Returns list (per item) of list (per char) of list (per stroke) of dict.
    None for a character means no graphics data available.
    """
    decomps = {ch: he.decomposition for ch, he in hanzi.items() if he.decomposition}
    result: list[list[list[dict] | None]] = []

    for item in committed:
        text = item["char"]
        code = item["code"]
        num_phrase_keys = len(code)
        char_key_indices = keys_per_char(text, num_phrase_keys)

        item_annotations: list[list[dict] | None] = []
        for ci, ch in enumerate(text):
            ge = graphics.get(ch)
            if ge is None:
                item_annotations.append(None)
                continue

            he = hanzi.get(ch)
            matches = he.matches if he else []
            decomposition = he.decomposition if he else ""
            num_strokes = len(ge.strokes)

            char_stem = char_stems.get(ch, "")
            stem_key_count = len(char_stem) if char_stem else num_strokes
            full_keys = list(range(stem_key_count))

            # Determine which stem positions are active (typed by user),
            # then expand to cover entire components
            global_keys = char_key_indices[ci] if ci < len(char_key_indices) else []
            typed_positions = list(range(min(len(global_keys), stem_key_count)))
            typed_colors = list(range(len(typed_positions)))

            assignments = _assign_strokes_to_keys(
                matches,
                full_keys,
                num_strokes,
                stem=char_stem,
                decompositions=decomps,
                decomposition=decomposition,
            )
            assignments = _inherit_neighbors(assignments)

            expanded = _expand_active_by_component(
                assignments,
                matches,
                typed_positions,
                typed_colors,
            )
            active_stem_positions = set(expanded.keys())

            # Use the phrase-level code for key letters in annotations
            phrase_code = code
            annotations = _annotate_strokes(
                _primary(assignments),
                matches,
                char_stem,
                decomposition,
                full_keys,
                active_stem_positions=active_stem_positions,
                phrase_code=phrase_code,
                char_global_keys=global_keys,
                keys=keys,
            )
            item_annotations.append(annotations)

        result.append(item_annotations)

    return result


def _collect_item_matches(
    item: dict,
    graphics: dict[str, GraphicsEntry],
    hanzi: dict[str, HanziEntry],
    char_stems: dict[str, str] | None,
    overrides: dict | None = None,
    keys: dict[str, KeyInfo] | None = None,
    decompositions: dict[str, str] | None = None,
) -> tuple[
    list[list[int]],
    list[set[int]],
    list[dict | None],
    dict[int, tuple[int, int]],
    str,
]:
    """Shared helper: compute per-character matched positions for one item.

    Returns (char_keys, char_matched, char_vizs, global_to_char, legend_code).
    char_vizs contains the viz dict (or None) for each character — caller
    can extract characters from it or ignore it.
    """
    text = item["char"]
    code = item["code"]
    stem = item.get("stem", "") or code

    effective_code = stem if stem else code
    num_keys = len(effective_code)
    char_keys = keys_per_char(text, num_keys)

    # Check for phrase-level overrides (keyed by full phrase text + stem)
    phrase_overrides: dict = {}
    if overrides and len(text) > 1:
        phrase_overrides = overrides.get(text, {}).get(stem, {})

    char_matched: list[set[int]] = []
    char_vizs: list[dict | None] = []
    for ci, ch in enumerate(text):
        ki = char_keys[ci] if ci < len(char_keys) else []
        if char_stems and ch in char_stems:
            ch_stem = char_stems[ch]
        elif len(text) == 1:
            ch_stem = stem
        else:
            ch_stem = ""
        from triewubi.radical_matching import (
            get_stroke_overrides,
            get_zone_grey_strokes,
        )

        so = get_stroke_overrides(ch, ch_stem, overrides) if ch_stem else {}
        zg = (
            get_zone_grey_strokes(ch, ch_stem, overrides, graphics, keys=keys)
            if ch_stem
            else set()
        )

        # Merge phrase-level overrides for this character's positions.
        # Phrase overrides use global stem positions; remap to local
        # (0-based within this character's key range).
        if phrase_overrides and ki:
            has_phrase_ov = False
            for local_pos, global_pos in enumerate(ki):
                pos_ov = phrase_overrides.get(str(global_pos))
                if pos_ov and isinstance(pos_ov, dict):
                    stroke_map = pos_ov.get("stroke_map")
                    if stroke_map:
                        all_indices = sorted(
                            {si for group in stroke_map if group for si in group}
                        )
                        if all_indices:
                            so[local_pos] = all_indices
                            has_phrase_ov = True
            # Ensure ch_stem is set so build_char_viz enters the
            # stem-aware branch that applies stroke overrides.
            if has_phrase_ov and not ch_stem:
                ch_stem = "".join(stem[gk] for gk in ki if gk < len(stem))
            # Compute zone grey strokes from phrase-level overrides.
            # Remap global positions → local so the zone check uses
            # the correct key letter from ch_stem.
            if has_phrase_ov and ch_stem:
                from triewubi.radical_matching import (
                    _zone_grey_from_overrides,
                )
                phrase_zg = _zone_grey_from_overrides(
                    phrase_overrides, ki, ch_stem, graphics, keys=keys,
                )
                zg = zg | phrase_zg
        viz = build_char_viz(
            ch,
            ki,
            graphics,
            hanzi,
            stem=ch_stem,
            stroke_overrides=so or None,
            zone_grey_strokes=zg or None,
            keys=keys,
            decompositions=decompositions,
        )
        if viz:
            char_matched.append(viz.pop("_matched", set()))
        else:
            char_matched.append(set())
        char_vizs.append(viz)

    global_to_char: dict[int, tuple[int, int]] = {}
    for ci, keys in enumerate(char_keys):
        for sp, gk in enumerate(keys):
            global_to_char[gk] = (ci, sp)

    legend_code = stem if stem else code
    return char_keys, char_matched, char_vizs, global_to_char, legend_code


def _is_key_matched(
    i: int,
    global_to_char: dict[int, tuple[int, int]],
    char_matched: list[set[int]],
) -> tuple[bool, int, int]:
    """Check whether legend position i matched, return (matched, char_idx, stem_pos)."""
    char_idx, stem_pos = global_to_char.get(i, (0, 0))
    matched = (
        stem_pos in char_matched[char_idx] if char_idx < len(char_matched) else True
    )
    return matched, char_idx, stem_pos


def compute_match_diagnostics(
    committed: list[dict],
    graphics: dict[str, GraphicsEntry],
    hanzi: dict[str, HanziEntry],
    char_stems: dict[str, str] | None = None,
    overrides: dict | None = None,
    keys: dict[str, KeyInfo] | None = None,
) -> list[list[dict]]:
    """Compute per-key match diagnostics for all committed items.

    Returns list (per item) of list (per key position in stem) of dicts:
    {"key": "T", "matched": True/False, "tooltip": "..."}

    This surfaces the same matched/unmatched info that the browser legend
    shows, making it available in the -j JSON output.
    """
    decomps = {ch: he.decomposition for ch, he in hanzi.items() if he.decomposition}
    result: list[list[dict]] = []

    for item in committed:
        text = item["char"]
        _keys = keys or KEYS
        _, char_matched, _, global_to_char, legend_code = _collect_item_matches(
            item,
            graphics,
            hanzi,
            char_stems,
            keys=_keys,
        )

        # Detect key-face stems for any character in the item
        stem = item.get("stem", "") or item.get("code", "")
        is_kf = _is_key_face(stem)

        diagnostics: list[dict] = []
        for i, key_letter in enumerate(legend_code):
            k = _keys.get(key_letter.lower())
            if not k:
                continue

            if is_kf:
                # Key-face: all keys are "matched" — it's the key's own radical
                diag: dict = {"key": key_letter.upper(), "matched": True}
                diag["tooltip"] = f"key-face radical on key {key_letter.upper()}"
                diagnostics.append(diag)
                continue

            matched, char_idx, stem_pos = _is_key_matched(
                i, global_to_char, char_matched
            )

            # Check if this stem position is an identification code
            ch = text[char_idx] if char_idx < len(text) else "?"
            ch_stem = char_stems.get(ch, "") if char_stems else ""
            he = hanzi.get(ch)
            decomp = he.decomposition if he else "?"
            components = (
                _parse_top_components(decomp) if decomp and decomp != "？" else []
            )
            n_effective = (
                sum(_per_component_leaf_counts(components, decomps, len(ch_stem)))
                if components
                else 0
            )
            pos_override = (
                overrides.get(ch, {}).get(ch_stem, {}).get(str(stem_pos))
                if overrides
                else None
            )
            has_override = bool(pos_override)
            # Check if override is a rule sentinel (id code, filler, etc.)
            from triewubi.models import RULE_SENTINELS, RULE_LABELS

            override_radical = (
                pos_override.get("radical", "")
                if has_override and isinstance(pos_override, dict)
                else ""
            )
            rule_override = override_radical in RULE_SENTINELS
            is_id_code = bool(
                ch_stem
                and (
                    (rule_override and override_radical == "__id_code__")
                    or (not has_override and stem_pos in _id_code_keys(ch_stem, n_effective))
                )
            )

            if rule_override:
                diag = {
                    "key": key_letter.upper(),
                    "matched": False,
                    "tooltip": RULE_LABELS.get(override_radical, override_radical),
                    "rule": override_radical,
                }
            elif is_id_code:
                diag = {
                    "key": key_letter.upper(),
                    "matched": False,
                    "tooltip": "identification code (识别码)",
                }
            elif not matched:
                rad_names = ", ".join(k.radicals[:4])
                diag = {
                    "key": key_letter.upper(),
                    "matched": False,
                    "tooltip": (
                        f"{key_letter.upper()}'s radicals ({rad_names}) "
                        f"not found in {ch} ({decomp})"
                    ),
                }
            else:
                diag = {"key": key_letter.upper(), "matched": True}
            diagnostics.append(diag)
        result.append(diagnostics)

    return result


def build_char_viz(
    char: str,
    key_indices: list[int],
    graphics: dict[str, GraphicsEntry],
    hanzi: dict[str, HanziEntry],
    *,
    stem: str = "",
    stroke_overrides: dict[int, list[int]] | None = None,
    zone_grey_strokes: set[int] | None = None,
    keys: dict[str, KeyInfo] | None = None,
    decompositions: dict[str, str] | None = None,
) -> dict | None:
    """Build visualization data for a single character.

    *decompositions* is an optional precomputed {char: decomposition}
    map; when omitted it is derived from *hanzi* (bulk callers like the
    pages-build card precompute pass it to avoid rebuilding it per call).
    """
    ge = graphics.get(char)
    if ge is None:
        import structlog

        structlog.get_logger().warning("no_graphics_data", char=char)
        return None

    he = hanzi.get(char)
    matches = he.matches if he else []
    num_strokes = len(ge.strokes)

    matched_positions: set[int] = set()

    if stem:
        # Use full stem for assignment — each stem position gets its own
        # internal index, then map active positions to global colors.
        stem_key_count = len(stem)
        full_keys = list(range(stem_key_count))
        decomp = he.decomposition if he else ""
        decomps = decompositions
        if decomps is None:
            decomps = {
                ch: he_.decomposition for ch, he_ in hanzi.items() if he_.decomposition
            }
        assignments = _assign_strokes_to_keys(
            matches,
            full_keys,
            num_strokes,
            stem=stem,
            decompositions=decomps,
            decomposition=decomp,
        )
        assignments = _inherit_neighbors(assignments)

        # Apply stroke-level overrides: pin specific strokes to stem positions.
        # When any overrides exist, non-overridden strokes become None (grey)
        # so the proportional-split fallback doesn't bleed through.
        if stroke_overrides:
            override_strokes: set[int] = set()
            for stem_pos, stroke_indices in stroke_overrides.items():
                for si in stroke_indices:
                    if 0 <= si < num_strokes:
                        if si in override_strokes:
                            # Multiple stem positions share this stroke —
                            # accumulate keys for split-color rendering.
                            assignments[si].append(stem_pos)
                        else:
                            assignments[si] = [stem_pos]
                        override_strokes.add(si)
            for si in range(num_strokes):
                if si not in override_strokes:
                    assignments[si] = None

        # Only stem positions covered by key_indices are active.
        # key_indices are the global phrase-level keys for this char.
        active_positions = list(range(min(len(key_indices), stem_key_count)))
        active_colors_int = list(range(len(active_positions)))

        # Expand to cover entire components, then map to hex colors
        # (but don't expand overridden strokes — they are pinned)
        expanded = _expand_active_by_component(
            assignments,
            matches,
            active_positions,
            active_colors_int,
        )
        # Build int→hex color mapping from the global key indices
        int_to_hex: dict[int, str] = {}
        for gki, gk in enumerate(key_indices):
            int_to_hex[gki] = _color_for_key(gk)
        matched_positions = set(expanded.keys())

        # Zone filtering: grey out strokes whose zone doesn't match
        # their assigned key's zone.  Override-supplied zone_grey_strokes
        # takes precedence (it uses the radical's stroke classification);
        # for non-overridden strokes, classify the character stroke directly.
        _zg = set(zone_grey_strokes) if zone_grey_strokes else set()
        _override_strokes = set()
        if stroke_overrides:
            for indices in stroke_overrides.values():
                _override_strokes.update(indices)
        primary_asgn = _primary(assignments)
        _keys = keys or KEYS
        for si, pos in enumerate(primary_asgn):
            if si in _override_strokes or si in _zg or pos is None:
                continue
            if pos < len(stem):
                ki = _keys.get(stem[pos])
                if ki and si < len(ge.medians) and ge.medians[si]:
                    if classify_stroke(ge.medians[si]) != ki.zone:
                        _zg.add(si)

        colors: list[str | list[str]] = []
        for i, a in enumerate(assignments):
            if i in _zg or a is None:
                colors.append(GRAY)
            elif len(a) > 1:
                # Multi-key stroke: collect colors for split rendering
                multi = [int_to_hex.get(expanded.get(ki, -1), GRAY) for ki in a]
                colors.append(multi)
            else:
                colors.append(int_to_hex.get(expanded.get(a[0], -1), GRAY))
    else:
        colors = stroke_colors_for_char(
            matches,
            key_indices,
            num_strokes,
        )
        matched_positions = set(range(len(key_indices)))

    strokes = []
    for i, path in enumerate(ge.strokes):
        c = colors[i]
        stroke: dict = {"path": path}
        if isinstance(c, list):
            stroke["colors"] = c
            stroke["color"] = c[0]  # fallback for non-split consumers
        else:
            stroke["color"] = c
        # Include median as SVG path for drawing animation
        if i < len(ge.medians) and ge.medians[i]:
            pts = ge.medians[i]
            d = f"M {pts[0][0]} {pts[0][1]}"
            for pt in pts[1:]:
                d += f" L {pt[0]} {pt[1]}"
            stroke["median"] = d
        strokes.append(stroke)

    return {"char": char, "strokes": strokes, "_matched": matched_positions}


def _mnemonic_groups_viz(
    key_letter: str,
    atlas: dict[str, list[RadicalForm]],
    color: str,
    zone: int | None = None,
    graphics: dict[str, GraphicsEntry] | None = None,
    mnemonic_items: dict[str, list[MnemonicItem]] | None = None,
) -> list[dict]:
    """Build mnemonic group visualization data for a key.

    Returns a list of dicts, one per MnemonicItem, with shape SVG strokes,
    position type, English label, and Chinese text.  Verse items are included
    in the list (so the concatenation invariant is visible) but flagged for
    the renderer to hide.
    """
    if mnemonic_items is None:
        return []  # wubi86/98: no mnemonics; browser falls through to l.radicals
    _mnemonics = mnemonic_items
    items = _mnemonics.get(key_letter.lower(), [])
    groups: list[dict] = []
    for item in items:
        viz = _radical_strokes_viz(
            item.shape,
            atlas,
            color,
            zone,
            graphics,
        )
        groups.append(
            {
                "zh": item.zh,
                "en": item.en,
                "shape_char": item.shape,
                "position": item.position,
                "strokes": viz["strokes"],
                "bbox": viz.get("bbox", [0, 0, 0, 0]),
            }
        )
    return groups


def build_viz_payload(
    committed: list[dict],
    graphics: dict[str, GraphicsEntry],
    hanzi: dict[str, HanziEntry],
    char_stems: dict[str, str] | None = None,
    overrides: dict | None = None,
    keys: dict[str, KeyInfo] | None = None,
    mnemonic_items: dict[str, list[MnemonicItem]] | None = None,
    decompositions: dict[str, str] | None = None,
) -> dict:
    """Build the full visualization payload for all committed characters."""
    if not committed:
        return {"characters": [], "legend": []}

    characters: list[dict] = []
    legend: list[dict] = []

    for item in committed:
        text = item["char"]
        stem = item.get("stem", "") or item.get("code", "")
        _keys = keys or KEYS
        _, char_matched, char_vizs, global_to_char, legend_code = _collect_item_matches(
            item, graphics, hanzi, char_stems, overrides, keys=_keys,
            decompositions=decompositions,
        )

        for ci, viz in enumerate(char_vizs):
            if viz:
                ch = text[ci] if ci < len(text) else ""
                ch_stem = (
                    char_stems.get(ch, "")
                    if char_stems and ch in char_stems
                    else (stem if len(text) == 1 else "")
                )
                has_char_ov = bool(
                    overrides and overrides.get(ch, {}).get(ch_stem)
                )
                has_phrase_ov = bool(
                    overrides
                    and len(text) > 1
                    and overrides.get(text, {}).get(stem)
                )
                viz["needs_override"] = not (has_char_ov or has_phrase_ov)
                characters.append(viz)

        # Build legend from stem so shortcodes show full structure.
        # Each stem position gets its own entry (even repeated letters like
        # 目 stem hhhh → four H entries, each a different color).
        # Untyped keys appear in gray.
        for i, key_letter in enumerate(legend_code):
            if i >= len(COLORS):
                continue
            k = _keys.get(key_letter.lower())
            if not k:
                continue
            zone_zh, zone_en = ZONE_NAMES[k.zone]
            color = COLORS[i]

            matched, char_idx, stem_pos = _is_key_matched(
                i,
                global_to_char,
                char_matched,
            )

            ch = text[char_idx] if char_idx < len(text) else "?"
            ch_stem = char_stems.get(ch, "") if char_stems else ""
            he = hanzi.get(ch)
            decomp = he.decomposition if he else "?"

            # Narrow radicals to only those used by this character.
            # For overrides, look up by *position* (not key letter) so that
            # repeated letters like the two D's in "dhfd" get independent values.
            #
            # Two override sources: per-character (ch + ch_stem + stem_pos) and
            # phrase-level (text + item stem + global position i).  Phrase-level
            # overrides are needed for multi-char items like 式子 where the
            # override is stored under the phrase text, not individual chars.
            from triewubi.radical_matching import identify_live_radicals

            live = (
                identify_live_radicals(ch, ch_stem, hanzi, overrides, keys=_keys) if ch_stem else {}
            )
            live_rads = live.get(key_letter.lower())
            # Resolve the effective override for this legend position:
            # try per-character first, then phrase-level.
            _eff_stem_overrides: dict = {}
            _eff_pos_ov = None
            _eff_stem_pos = stem_pos
            if overrides and stem_pos is not None:
                if ch_stem:
                    _eff_stem_overrides = overrides.get(ch, {}).get(ch_stem, {})
                    _eff_pos_ov = _eff_stem_overrides.get(str(stem_pos))
                if not _eff_pos_ov and len(text) > 1:
                    phrase_ov = overrides.get(text, {}).get(stem, {})
                    _eff_pos_ov = phrase_ov.get(str(i))
                    if _eff_pos_ov:
                        _eff_stem_overrides = phrase_ov
                        _eff_stem_pos = i
            # If there's a position-specific override, use only that radical.
            # If another position with the same key letter has an override but
            # this one doesn't, don't inherit — the live_radicals result for
            # this key letter may be tainted by the other position's override.
            if _eff_pos_ov:
                rad = _eff_pos_ov["radical"] if isinstance(_eff_pos_ov, dict) else _eff_pos_ov
                from triewubi.models import RULE_SENTINELS as _RS, RULE_LABELS as _RL

                if rad in _RS:
                    live_rads = None  # marked as rule, not a radical
                else:
                    live_rads = {rad}
            elif _eff_stem_overrides and _eff_stem_pos is not None:
                _check_stem = ch_stem if ch_stem else stem
                if any(
                    int(p) != _eff_stem_pos
                    and int(p) < len(_check_stem)
                    and _check_stem[int(p)] == key_letter
                    for p in _eff_stem_overrides
                ):
                    # Another position shares this key letter and has an override,
                    # but this position doesn't — don't use the merged result.
                    live_rads = None
            # Check if this position has a rule sentinel override
            _ov_rad = ""
            if _eff_pos_ov:
                _ov_rad = _eff_pos_ov.get("radical", "") if isinstance(_eff_pos_ov, dict) else ""
            from triewubi.models import RULE_SENTINELS as _RS2, RULE_LABELS as _RL2

            is_rule_entry = live_rads is None and _ov_rad in _RS2

            if is_rule_entry:
                entry: dict = {
                    "key": key_letter.upper(),
                    "color": color,
                    "is_id_code": _ov_rad == "__id_code__",
                    "id_code_label": "识别码 (override)" if _ov_rad == "__id_code__" else "",
                    "rule": _ov_rad,
                    "rule_label": _RL2.get(_ov_rad, _ov_rad),
                    "matched": False,
                }
                legend.append(entry)
                continue

            show_radicals = sorted(live_rads) if live_rads else k.radicals

            radicals_viz = []
            for rad in show_radicals:
                ge = graphics.get(rad)
                if ge is None:
                    radicals_viz.append({"char": rad, "strokes": []})
                    continue
                strokes = []
                for j, p in enumerate(ge.strokes):
                    median = ge.medians[j] if j < len(ge.medians) else []
                    stroke_zone = classify_stroke(median)
                    c = color if stroke_zone == k.zone else GRAY
                    strokes.append({"path": p, "color": c})
                radicals_viz.append({"char": rad, "strokes": strokes})

            all_mnemonic_groups = _mnemonic_groups_viz(
                key_letter,
                {},
                color,
                k.zone,
                graphics,
                mnemonic_items=mnemonic_items,
            )
            # Filter mnemonic groups to only matched radicals when known
            if live_rads:
                mnemonic_groups = [
                    g
                    for g in all_mnemonic_groups
                    if g["shape_char"] in live_rads or g["position"] == "verse"
                ]
            else:
                mnemonic_groups = all_mnemonic_groups

            entry = {
                "key": key_letter.upper(),
                "color": color,
                "zone_name": f"{zone_zh} ({zone_en})",
                "radicals": radicals_viz,
                "mnemonic_groups": mnemonic_groups,
                "all_mnemonic_groups": all_mnemonic_groups,
                "matched": matched,
            }
            if not matched:
                rad_names = ", ".join(k.radicals[:4])
                entry["tooltip"] = (
                    f"{key_letter.upper()}'s radicals ({rad_names}) "
                    f"not found in {ch} ({decomp})"
                )
            legend.append(entry)

    return {"characters": characters, "legend": legend}


def _radical_strokes_viz(
    radical: str,
    atlas: dict[str, list[RadicalForm]],
    color: str,
    zone: int | None = None,
    graphics: dict[str, GraphicsEntry] | None = None,
) -> dict:
    """Build SVG stroke data for a radical from the atlas.

    When *zone* and *graphics* are provided, only strokes whose classified
    type matches the key's zone are colored; others are gray.  This mirrors
    the legend's zone-aware highlighting.
    """
    forms = atlas.get(radical, [])
    # Prefer standalone form from atlas
    form = None
    for f in forms:
        if f.source == "standalone":
            form = f
            break
    if not form and forms:
        form = forms[0]

    # Fall back to graphics dict when the atlas has no entry
    ge = graphics.get(radical) if graphics is not None else None
    if not form and ge is None:
        return {"char": radical, "strokes": [], "bbox": [0, 0, 0, 0]}

    # Use atlas paths when available, otherwise graphics paths
    paths = form.strokes if form else ge.strokes
    medians_src = form.medians if form else ge.medians
    bbox = form.bbox if form else [0, 0, 1024, 1024]

    strokes = []
    for i, path in enumerate(paths):
        stroke_color = color
        # Zone-aware coloring: use graphics medians for classification
        classify_medians = ge.medians if ge and i < len(ge.medians) else medians_src
        if zone is not None and i < len(classify_medians) and classify_medians[i]:
            stroke_zone = classify_stroke(classify_medians[i])
            if stroke_zone != zone:
                stroke_color = GRAY
        s: dict = {"path": path, "color": stroke_color}
        if i < len(medians_src) and medians_src[i]:
            pts = medians_src[i]
            d = f"M {pts[0][0]} {pts[0][1]}"
            for pt in pts[1:]:
                d += f" L {pt[0]} {pt[1]}"
            s["median"] = d
        strokes.append(s)
    return {"char": radical, "strokes": strokes, "bbox": bbox}


def _partial_char_strokes(
    ch: str,
    stem: str,
    hl_pos: int,
    color: str,
    graphics: dict[str, GraphicsEntry],
    hanzi: dict[str, HanziEntry],
) -> list[dict]:
    """Stroke data for *ch* with only stem position *hl_pos* colored.

    Strokes are assigned across the full stem, then only the highlighted
    position keeps *color*; every other stroke is gray.
    """
    ge = graphics.get(ch)
    if ge is None:
        return []
    he = hanzi.get(ch)
    ms = he.matches if he else []
    n = len(ge.strokes)
    key_indices = list(range(max(len(stem), hl_pos + 1)))
    assignments = _inherit_neighbors(
        _assign_strokes_to_keys(ms, key_indices, n, stem=stem)
    )
    strokes = []
    for i, path in enumerate(ge.strokes):
        a = assignments[i] if i < len(assignments) else None
        c = color if (a and hl_pos in a) else GRAY
        strokes.append({"path": path, "color": c})
    return strokes


def _branch_target_viz(
    target: dict,
    hl_pos: int,
    color: str,
    graphics: dict[str, GraphicsEntry],
    hanzi: dict[str, HanziEntry],
) -> dict:
    """Build viz data for one branch target (single char or phrase).

    *hl_pos* is the global key position the branch letter would occupy
    (i.e. the length of the typed prefix).  Only strokes belonging to that
    position are colored; for phrases the position is remapped to the
    owning character's local stem position via keys_per_char().
    """
    text = target.get("text", "")
    full_code = target.get("code", "")
    chars: list[dict] = []
    if len(text) == 1:
        stem = target.get("stem") or full_code
        chars.append({
            "char": text,
            "strokes": _partial_char_strokes(
                text, stem, hl_pos, color, graphics, hanzi
            ),
        })
    else:
        kpc = keys_per_char(text, len(full_code))
        char_stems = target.get("char_stems") or {}
        for ci, ch in enumerate(text):
            key_list = kpc[ci] if ci < len(kpc) else []
            if hl_pos in key_list:
                strokes = _partial_char_strokes(
                    ch,
                    char_stems.get(ch, ""),
                    key_list.index(hl_pos),
                    color,
                    graphics,
                    hanzi,
                )
            else:
                ge = graphics.get(ch)
                strokes = (
                    [{"path": p, "color": GRAY} for p in ge.strokes] if ge else []
                )
            chars.append({"char": ch, "strokes": strokes})
    return {"text": text, "chars": chars}


def build_intermediate_payload(
    trie_state: dict,
    atlas: dict[str, list[RadicalForm]],
    graphics: dict[str, GraphicsEntry],
    hanzi: dict[str, HanziEntry],
    highlighted_key: str | None = None,
    overrides: dict | None = None,
    keys: dict[str, KeyInfo] | None = None,
    mnemonic_items: dict[str, list[MnemonicItem]] | None = None,
) -> dict:
    """Build visualization payload for intermediate keystroke states.

    Shows radicals for the current key(s) in the center, with a ring of
    available next keys around them.  When *highlighted_key* is set, that
    branch is visually emphasised and its candidates are shown in the center.
    """
    _keys = keys or KEYS
    code = trie_state.get("input", "")
    branches = trie_state.get("branches", {})

    if not code and not branches:
        return {"type": "intermediate", "input": "", "center": None, "ring": []}

    if not code:
        # Empty input: show all 25 keys with their 1-char shortcodes
        ring = []
        for key_letter in sorted(branches, key=lambda k: _QWERTY_ORDER.get(k, 99)):
            branch = branches[key_letter]
            ki = _keys.get(key_letter)
            if not ki:
                continue
            zone_zh, zone_en = ZONE_NAMES[ki.zone]
            color = COLORS[0]
            ring_radicals = []
            for rad in ki.radicals:
                ring_radicals.append(
                    _radical_strokes_viz(rad, atlas, color, ki.zone, graphics)
                )
            count = branch["count"] if isinstance(branch, dict) else branch.count
            top = branch.get("top", []) if isinstance(branch, dict) else []
            top_text = " ".join(
                (t["text"] if isinstance(t, dict) else t.text) for t in top[:2]
            )
            ring.append(
                {
                    "letter": key_letter.upper(),
                    "zone_name": f"{zone_zh} ({zone_en})",
                    "color": color,
                    "count": count,
                    "top_text": top_text,
                    "radicals": ring_radicals,
                    "mnemonic_groups": _mnemonic_groups_viz(
                        key_letter,
                        atlas,
                        color,
                        ki.zone,
                        graphics,
                        mnemonic_items=mnemonic_items,
                    ),
                }
            )
        result = {
            "type": "intermediate",
            "input": "",
            "center": {"mode": "overview"},
            "ring": ring,
        }
        _apply_highlight(
            result, highlighted_key, branches, code, atlas, graphics, hanzi,
            overrides, keys=_keys, mnemonic_items=mnemonic_items,
        )
        return result

    # --- Center ---
    center: dict
    matches = trie_state.get("matches", [])

    if matches:
        # Show top candidate characters with partial coloring
        candidates = []
        for m in matches[:4]:
            char = m["text"] if isinstance(m, dict) else m.text
            ge = graphics.get(char) if len(char) == 1 else None
            if ge:
                he = hanzi.get(char)
                ms = he.matches if he else []
                key_indices = list(range(len(code)))
                colors = stroke_colors_for_char(ms, key_indices, len(ge.strokes))
                strokes = []
                for i, path in enumerate(ge.strokes):
                    c = colors[i]
                    s: dict = {"path": path}
                    if isinstance(c, list):
                        s["colors"] = c
                        s["color"] = c[0]
                    else:
                        s["color"] = c
                    if i < len(ge.medians) and ge.medians[i]:
                        pts = ge.medians[i]
                        d = f"M {pts[0][0]} {pts[0][1]}"
                        for pt in pts[1:]:
                            d += f" L {pt[0]} {pt[1]}"
                        s["median"] = d
                    strokes.append(s)
                cand_stem = (
                    m.get("stem", "") if isinstance(m, dict) else getattr(m, "stem", "")
                ) or code
                candidates.append({
                    "char": char,
                    "strokes": strokes,
                    "needs_override": not bool(
                        overrides and overrides.get(char, {}).get(cand_stem)
                    ),
                })
            else:
                cand_stem = (
                    m.get("stem", "") if isinstance(m, dict) else getattr(m, "stem", "")
                ) or code
                candidates.append({
                    "char": char,
                    "strokes": [],
                    "needs_override": not bool(
                        overrides and overrides.get(char, {}).get(cand_stem)
                    ),
                })
        keys_info = []
        for i, ch in enumerate(code):
            ki = _keys.get(ch)
            if ki:
                zone_zh, zone_en = ZONE_NAMES[ki.zone]
                keys_info.append(
                    {
                        "letter": ch.upper(),
                        "zone_name": f"{zone_zh} ({zone_en})",
                        "color": COLORS[min(i, len(COLORS) - 1)],
                    }
                )
        center = {
            "mode": "candidates",
            "candidates": candidates,
            "keys_info": keys_info,
        }
    else:
        # No matches — show radicals for the typed keys as narrative
        # Build keys_info for all typed keys (narrative stays visible)
        keys_info = []
        for i, ch in enumerate(code):
            ki = _keys.get(ch)
            if ki:
                zone_zh, zone_en = ZONE_NAMES[ki.zone]
                keys_info.append(
                    {
                        "letter": ch.upper(),
                        "zone_name": f"{zone_zh} ({zone_en})",
                        "color": COLORS[min(i, len(COLORS) - 1)],
                    }
                )
        if len(code) == 1:
            key_info = _keys.get(code[0])
            if key_info:
                color = COLORS[0]
                radicals = [
                    _radical_strokes_viz(rad, atlas, color, key_info.zone, graphics)
                    for rad in key_info.radicals
                ]
                zone_zh, zone_en = ZONE_NAMES[key_info.zone]
                center_mnemonic_groups = _mnemonic_groups_viz(
                    code[0],
                    atlas,
                    color,
                    key_info.zone,
                    graphics,
                    mnemonic_items=mnemonic_items,
                )
                center = {
                    "mode": "radicals",
                    "radicals": radicals,
                    "mnemonic_groups": center_mnemonic_groups,
                    "key_info": keys_info[0] if keys_info else None,
                }
            else:
                center = {"mode": "radicals", "radicals": [], "key_info": None}
        else:
            center = {
                "mode": "candidates",
                "candidates": [],
                "keys_info": keys_info,
            }

    # --- Ring ---
    branches = trie_state.get("branches", {})
    ring = []
    for key_letter in sorted(branches, key=lambda k: _QWERTY_ORDER.get(k, 99)):
        branch = branches[key_letter]
        ki = _keys.get(key_letter)
        if not ki:
            continue
        zone_zh, zone_en = ZONE_NAMES[ki.zone]
        # Ring color: this would be the next key position
        next_pos = len(code)
        color = COLORS[min(next_pos, len(COLORS) - 1)]

        # Use live_radicals to filter which radicals to show in the ring
        live = (
            branch.get("live_radicals")
            if isinstance(branch, dict)
            else getattr(branch, "live_radicals", None)
        )
        live_set = set(live) if live else None

        ring_radicals = []
        for rad in ki.radicals:
            if live_set is not None and rad not in live_set:
                continue
            ring_radicals.append(
                _radical_strokes_viz(rad, atlas, color, ki.zone, graphics)
            )

        count = branch["count"] if isinstance(branch, dict) else branch.count
        top = branch.get("top", []) if isinstance(branch, dict) else []
        top_text = " ".join(
            (t["text"] if isinstance(t, dict) else t.text) for t in top[:3]
        )
        ring_entry = {
            "letter": key_letter.upper(),
            "zone_name": f"{zone_zh} ({zone_en})",
            "color": color,
            "count": count,
            "top_text": top_text,
            "radicals": ring_radicals,
            "mnemonic_groups": _mnemonic_groups_viz(
                key_letter,
                atlas,
                color,
                ki.zone,
                graphics,
                mnemonic_items=mnemonic_items,
            ),
        }
        # Small subtree: show the actual reachable targets instead of the
        # key's representative radicals (see WubiTrie.branches_summary).
        raw_targets = (
            branch.get("targets")
            if isinstance(branch, dict)
            else getattr(branch, "targets", None)
        )
        if raw_targets:
            ring_entry["targets"] = [
                _branch_target_viz(t, next_pos, color, graphics, hanzi)
                for t in raw_targets
            ]
        ring.append(ring_entry)

    result: dict = {
        "type": "intermediate",
        "input": code,
        "center": center,
        "ring": ring,
    }
    _apply_highlight(
        result, highlighted_key, branches, code, atlas, graphics, hanzi,
        overrides, keys=_keys, mnemonic_items=mnemonic_items,
    )
    return result


def _apply_highlight(
    result: dict,
    highlighted_key: str | None,
    branches: dict,
    code: str,
    atlas: dict[str, list[RadicalForm]],
    graphics: dict[str, GraphicsEntry],
    hanzi: dict[str, HanziEntry],
    overrides: dict | None = None,
    keys: dict[str, KeyInfo] | None = None,
    mnemonic_items: dict[str, list[MnemonicItem]] | None = None,
) -> None:
    """Add highlight/preview data to an intermediate payload in place."""
    _keys = keys or KEYS
    if not highlighted_key or highlighted_key not in branches:
        return
    result["highlighted"] = highlighted_key.upper()
    branch = branches[highlighted_key]
    hi_ki = _keys.get(highlighted_key)
    if hi_ki:
        zone_zh, zone_en = ZONE_NAMES[hi_ki.zone]
        next_pos = len(code)
        hi_color = COLORS[min(next_pos, len(COLORS) - 1)]
        result["highlight_info"] = {
            "letter": highlighted_key.upper(),
            "zone_name": f"{zone_zh} ({zone_en})",
            "color": hi_color,
            "mnemonic_groups": _mnemonic_groups_viz(
                highlighted_key,
                atlas,
                hi_color,
                hi_ki.zone,
                graphics,
                mnemonic_items=mnemonic_items,
            ),
        }
    top = branch.get("top", []) if isinstance(branch, dict) else []
    preview_candidates = []
    for t in top[:6]:
        char = t["text"] if isinstance(t, dict) else t.text
        ge = graphics.get(char) if len(char) == 1 else None
        if ge:
            he = hanzi.get(char)
            ms = he.matches if he else []
            preview_code = code + highlighted_key
            key_indices = list(range(len(preview_code)))
            colors = stroke_colors_for_char(ms, key_indices, len(ge.strokes))
            strokes = []
            for i, path in enumerate(ge.strokes):
                c = colors[i]
                s: dict = {"path": path}
                if isinstance(c, list):
                    s["colors"] = c
                    s["color"] = c[0]
                else:
                    s["color"] = c
                if i < len(ge.medians) and ge.medians[i]:
                    pts = ge.medians[i]
                    d = f"M {pts[0][0]} {pts[0][1]}"
                    for pt in pts[1:]:
                        d += f" L {pt[0]} {pt[1]}"
                    s["median"] = d
                strokes.append(s)
            cand_stem = (
                t.get("stem", "") if isinstance(t, dict) else getattr(t, "stem", "")
            ) or preview_code
            preview_candidates.append({
                "char": char,
                "strokes": strokes,
                "needs_override": not bool(
                    overrides and overrides.get(char, {}).get(cand_stem)
                ),
            })
        else:
            cand_stem = (
                t.get("stem", "") if isinstance(t, dict) else getattr(t, "stem", "")
            ) or (code + highlighted_key)
            preview_candidates.append({
                "char": char,
                "strokes": [],
                "needs_override": not bool(
                    overrides and overrides.get(char, {}).get(cand_stem)
                ),
            })
    result["preview_candidates"] = preview_candidates
