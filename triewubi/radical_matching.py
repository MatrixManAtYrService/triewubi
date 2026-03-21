"""Match characters to their specific radicals from each key's radical set.

Given a character's stem and decomposition, identifies which specific
radical from each key's set was used to build the character.  This
enables the UI to narrow the displayed radicals as the user types
deeper into the trie.
"""

from __future__ import annotations

from triewubi.keys import KEYS
from triewubi.parsers.makemeahanzi import HanziEntry, GraphicsEntry
from triewubi.stroke_viz import _parse_top_components


def _radical_set_for_key(key_letter: str) -> set[str]:
    """Return the set of radicals for a key letter."""
    ki = KEYS.get(key_letter)
    if ki is None:
        return set()
    return set(ki.radicals)


def identify_live_radicals(
    char: str,
    stem: str,
    hanzi: dict[str, HanziEntry],
    overrides: dict | None = None,
) -> dict[str, set[str]]:
    """For a character, return which radicals from each key are 'live'.

    Returns: {key_letter: {radical_char, ...}} — only keys where a
    specific radical was identified.  Keys where we can't determine
    the radical are omitted (caller falls back to showing all).

    *overrides*: optional dict from match_overrides.json — structure is
    {char: {stem: {position_str: {"radical": str, "strokes": [int]|null}}}}.
    Legacy format (position_str → radical_str) is also accepted.
    Overrides are applied before the normal algorithm for positions they cover.
    """
    if not stem:
        return {}

    result: dict[str, set[str]] = {}

    # Apply manual overrides first
    if overrides:
        from triewubi.models import RULE_SENTINELS

        char_overrides = overrides.get(char, {}).get(stem, {})
        for pos_str, value in char_overrides.items():
            radical = value["radical"] if isinstance(value, dict) else value
            if radical in RULE_SENTINELS:
                continue  # rule sentinels are not radicals
            pos = int(pos_str)
            if pos < len(stem):
                key = stem[pos]
                result.setdefault(key, set()).add(radical)

    # Key-face: stem is xxxx (all same letter) — the character itself
    # is the radical on that key
    if len(stem) >= 4 and len(set(stem)) == 1:
        key = stem[0]
        if char in _radical_set_for_key(key):
            result[key] = {char}
        # else: char is a key-face but not in the radicals list
        # (e.g. 㠭 on key A) — we can't narrow, so return empty
        return result

    he = hanzi.get(char)
    if not he or not he.decomposition:
        # No decomposition data — try matching the character itself
        # against stem keys (works for simple radicals like 人, 大)
        for i, key in enumerate(stem):
            if char in _radical_set_for_key(key):
                result.setdefault(key, set()).add(char)
        return result

    decomp = he.decomposition
    components = _parse_top_components(decomp)

    if not components:
        return result

    # Map components to stem positions.
    # The stem encodes: first radical, second radical, ..., last radical
    # (plus possibly an identification code at the end).
    # Components from IDS map to stem positions in order.
    for i, comp in enumerate(components):
        if i >= len(stem):
            break
        key = stem[i]
        key_radicals = _radical_set_for_key(key)

        # Direct match: component is one of the key's radicals
        if comp in key_radicals:
            result.setdefault(key, set()).add(comp)
            continue

        # Recursive match: component decomposes further, and one of
        # its sub-components matches the key's radical list.
        # First try parsing the component itself as IDS (handles inline
        # expressions like ⿱由八), then fall back to hanzi lookup.
        sub_components = _parse_top_components(comp) if len(comp) > 1 else []
        if not sub_components:
            comp_he = hanzi.get(comp)
            if comp_he and comp_he.decomposition:
                sub_components = _parse_top_components(comp_he.decomposition)
        for sub in sub_components:
            if sub in key_radicals:
                result.setdefault(key, set()).add(sub)
                break  # first match wins for this position

    # For stems longer than components (identification code positions),
    # we don't try to match — those positions don't map to radicals
    # in the same way.

    return result


def compute_trie_live_radicals(
    node,  # TrieNode — forward ref to avoid circular import
    hanzi: dict[str, HanziEntry],
    overrides: dict | None = None,
) -> dict[str, set[str]]:
    """Compute live_radicals for a node and all descendants (bottom-up).

    Returns and sets node.live_radicals = {key_letter: {radicals...}}.
    The set for each key is the union of all radicals from that key
    that are used by any character reachable from this node.
    """
    from collections import defaultdict

    result: defaultdict[str, set[str]] = defaultdict(set)

    # From entries at this node
    for entry in node.entries:
        if len(entry.text) == 1 and (entry.stem or entry.code):
            stem = entry.stem or entry.code
            per_key = identify_live_radicals(entry.text, stem, hanzi, overrides)
            for key, rads in per_key.items():
                result[key] |= rads

    # From children (bottom-up union)
    for _key_letter, child in node.children.items():
        child_radicals = compute_trie_live_radicals(child, hanzi, overrides)
        for key, rads in child_radicals.items():
            result[key] |= rads

    node.live_radicals = dict(result) if result else {}
    return dict(result)


def get_stroke_overrides(
    char: str,
    stem: str,
    overrides: dict | None,
) -> dict[int, list[int]]:
    """Extract stroke-level overrides for a character.

    Returns {stem_position: [stroke_indices]} for positions that have
    stroke mapping data.  Flattens stroke_map (per-radical-stroke → char strokes)
    into a single list of all character stroke indices for this position.
    Positions without stroke data are omitted.
    """
    if not overrides:
        return {}
    char_overrides = overrides.get(char, {}).get(stem, {})
    result: dict[int, list[int]] = {}
    for pos_str, value in char_overrides.items():
        if not isinstance(value, dict):
            continue
        stroke_map = value.get("stroke_map")
        if stroke_map:
            # Flatten: stroke_map[i] = [char stroke indices for radical stroke i]
            all_indices = sorted({si for group in stroke_map if group for si in group})
            if all_indices:
                result[int(pos_str)] = all_indices
    return result


def get_zone_grey_strokes(
    char: str,
    stem: str,
    overrides: dict | None,
    graphics: dict[str, GraphicsEntry] | None,
) -> set[int]:
    """Return character stroke indices that should be grey (non-zone).

    For each override position with a stroke_map, checks each radical stroke
    against the key's zone using classify_stroke.  Character strokes mapped to
    a non-zone radical stroke are returned in the set — they should not be
    colored even though they belong to a matched stem position.
    """
    from triewubi.stroke_viz import classify_stroke

    if not overrides or not graphics:
        return set()
    char_overrides = overrides.get(char, {}).get(stem, {})
    # Track per-stroke: True = zone (colored), False = non-zone (grey).
    # Process positions in order; last-one-wins on conflicts.
    stroke_is_zone: dict[int, bool] = {}
    for pos_str in sorted(char_overrides.keys(), key=int):
        value = char_overrides[pos_str]
        if not isinstance(value, dict):
            continue
        stroke_map = value.get("stroke_map")
        radical = value.get("radical", "")
        if not stroke_map or not radical:
            continue
        pos = int(pos_str)
        if pos >= len(stem):
            continue
        key_letter = stem[pos]
        ki = KEYS.get(key_letter)
        if ki is None:
            continue
        zone = ki.zone
        rge = graphics.get(radical)
        if not rge:
            continue
        for ri, char_indices in enumerate(stroke_map):
            if not char_indices:
                continue
            rad_median = rge.medians[ri] if ri < len(rge.medians) else []
            stroke_zone = classify_stroke(rad_median)
            is_zone = stroke_zone == zone
            for si in char_indices:
                stroke_is_zone[si] = is_zone
    return {si for si, is_zone in stroke_is_zone.items() if not is_zone}


def _zone_grey_from_overrides(
    phrase_overrides: dict,
    ki: list[int],
    ch_stem: str,
    graphics: dict[str, GraphicsEntry] | None,
) -> set[int]:
    """Compute zone-grey strokes from phrase-level overrides.

    *ki* maps local positions to global stem positions.
    *ch_stem* is the per-character stem derived from the phrase stem.
    """
    from triewubi.stroke_viz import classify_stroke

    if not graphics:
        return set()
    stroke_is_zone: dict[int, bool] = {}
    for local_pos, global_pos in enumerate(ki):
        pos_ov = phrase_overrides.get(str(global_pos))
        if not pos_ov or not isinstance(pos_ov, dict):
            continue
        stroke_map = pos_ov.get("stroke_map")
        radical = pos_ov.get("radical", "")
        if not stroke_map or not radical:
            continue
        if local_pos >= len(ch_stem):
            continue
        key_letter = ch_stem[local_pos]
        k = KEYS.get(key_letter)
        if k is None:
            continue
        zone = k.zone
        rge = graphics.get(radical)
        if not rge:
            continue
        for ri, char_indices in enumerate(stroke_map):
            if not char_indices:
                continue
            rad_median = rge.medians[ri] if ri < len(rge.medians) else []
            stroke_zone = classify_stroke(rad_median)
            is_zone = stroke_zone == zone
            for si in char_indices:
                stroke_is_zone[si] = is_zone
    return {si for si, is_zone in stroke_is_zone.items() if not is_zone}
