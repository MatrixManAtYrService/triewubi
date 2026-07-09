"""Wubi key layout: zones, positions, radicals, and mnemonics.

This is the structural knowledge layer — it explains what each keystroke
*means* in terms of character composition.

Version-specific radical tables live in wubi06.py, wubi86.py, wubi98.py.
This module defaults to Wubi 06 and re-exports everything consumers need.

All public functions accept an optional ``keys`` parameter to override the
default Wubi 06 key table, enabling multi-version support.
"""

from __future__ import annotations

from triewubi.keys.common import (
    STRUCTURE_NAMES,
    ZONE_NAMES,
    KeyInfo,
    MnemonicItem,
    build_keys,
)
from triewubi.keys.wubi06 import KEY_DATA, MNEMONIC_ITEMS
from triewubi.keys.wubi06 import KEY_DATA as KEY_DATA_06
from triewubi.keys.wubi06 import MNEMONIC_ITEMS as MNEMONIC_ITEMS_06
from triewubi.keys import wubi86, wubi98

# Default to Wubi 06
KEYS: dict[str, KeyInfo] = build_keys(KEY_DATA)

# ---------------------------------------------------------------------------
# Version registry — all three Wubi versions
# ---------------------------------------------------------------------------

VERSIONS: dict[str, dict] = {
    "86": {
        "key_data": wubi86.KEY_DATA,
        "keys": build_keys(wubi86.KEY_DATA),
        "mnemonics": None,
    },
    "98": {
        "key_data": wubi98.KEY_DATA,
        "keys": build_keys(wubi98.KEY_DATA),
        "mnemonics": None,
    },
    "06": {
        "key_data": KEY_DATA_06,
        "keys": build_keys(KEY_DATA_06),
        "mnemonics": MNEMONIC_ITEMS_06,
    },
}

VALID_VERSIONS = frozenset(VERSIONS)

__all__ = [
    "KEYS",
    "KEY_DATA",
    "KeyInfo",
    "MNEMONIC_ITEMS",
    "MnemonicItem",
    "STRUCTURE_NAMES",
    "VALID_VERSIONS",
    "VERSIONS",
    "ZONE_NAMES",
    "build_keys",
    "describe_branch",
    "describe_input",
    "describe_input_for_char",
    "key_info_dict",
]


def key_info_dict(
    letter: str,
    keys: dict[str, KeyInfo] | None = None,
) -> dict | None:
    _keys = keys or KEYS
    k = _keys.get(letter.lower())
    if k is None:
        return None
    zone_zh, zone_en = ZONE_NAMES[k.zone]
    return {
        "letter": k.letter,
        "zone": k.zone,
        "zone_name": f"{zone_zh} ({zone_en})",
        "position": k.position,
        "code": k.code,
        "mnemonic": k.mnemonic_zh,
        "radicals": k.radicals,
    }


def describe_input(
    prefix: str,
    keys: dict[str, KeyInfo] | None = None,
) -> dict:
    """Describe the structural meaning of each keystroke in a wubi prefix.

    Returns a narrative explaining what the user has expressed so far
    about the character they're building.
    """
    if not prefix:
        return {"keys": [], "narrative": []}

    result_keys = []
    for i, ch in enumerate(prefix):
        info = key_info_dict(ch, keys=keys)
        if info is None:
            continue
        info["position_in_code"] = i + 1
        info["role"] = _position_role(i, len(prefix))
        result_keys.append(info)

    narrative = _build_narrative(result_keys)
    return {"keys": result_keys, "narrative": narrative}


def _position_role(index: int, code_len: int) -> str:
    """What role does this position play in character construction?"""
    if index == 0:
        return "first radical"
    if index == 1:
        return "second radical"
    if index == 2 and code_len <= 3:
        return "last radical or identification code"
    if index == 2:
        return "third radical"
    if index == 3:
        return "last radical or identification code"
    return "extended"


def _build_narrative(keys: list[dict]) -> list[str]:
    """Build a human-readable explanation of what the input means."""
    if not keys:
        return []

    parts = []
    for k in keys:
        # Prefer live_radicals (narrowed) over full radicals list
        rads = k.get("live_radicals") or k["radicals"][:4]
        radicals_str = " ".join(rads)
        parts.append(
            f"[{k['letter'].upper()}] zone {k['zone']} {k['zone_name']}: "
            f"{radicals_str} — {k['role']}"
        )
    return parts


def describe_input_for_char(
    prefix: str,
    char: str,
    hanzi: dict | None = None,
    overrides: dict | None = None,
    keys: dict[str, KeyInfo] | None = None,
    decompositions: dict[str, str] | None = None,
) -> dict:
    """Like describe_input, but narrows radicals to the matched ones.

    When hanzi data is available, uses identify_live_radicals to filter
    each key's radical list to only those actually used by the character.
    Also detects identification code positions (识别码).

    *decompositions* is an optional precomputed {char: decomposition}
    map; when omitted it is derived from *hanzi* (bulk callers like the
    pages-build serializer pass it to avoid rebuilding it per call).
    """
    _keys = keys or KEYS
    result = describe_input(prefix, keys=_keys)
    if not hanzi or not char:
        return result

    from triewubi.radical_matching import identify_live_radicals

    live = identify_live_radicals(char, prefix, hanzi, overrides, keys=_keys)
    for key_dict in result["keys"]:
        letter = key_dict["letter"]
        if letter in live:
            key_dict["live_radicals"] = sorted(live[letter])

    # Detect identification code positions
    he = hanzi.get(char)
    if he and he.decomposition and he.decomposition != "？":
        from triewubi.stroke_viz import (
            _id_code_keys,
            _parse_top_components,
            _per_component_leaf_counts,
        )

        components = _parse_top_components(he.decomposition)
        decomps = decompositions
        if decomps is None:
            decomps = {
                ch: hanzi[ch].decomposition for ch in hanzi if hanzi[ch].decomposition
            }
        n_effective = sum(_per_component_leaf_counts(components, decomps, len(prefix)))
        id_positions = _id_code_keys(prefix, n_effective)
        # Remove positions that have manual overrides (those are radicals, not id codes)
        if overrides:
            override_positions = overrides.get(char, {}).get(prefix, {})
            id_positions -= {int(p) for p in override_positions}
        if id_positions:
            # Determine structure type from the IDS operator
            ids_op = he.decomposition[0] if he.decomposition else ""
            if ids_op == "⿰" or ids_op == "⿲":
                structure = "left-right"
            elif ids_op == "⿱" or ids_op == "⿳":
                structure = "top-bottom"
            else:
                structure = "enclosed"
            for key_dict in result["keys"]:
                pos = key_dict["position_in_code"] - 1  # 0-based
                if pos in id_positions:
                    key_dict["is_id_code"] = True
                    _, zone_en = ZONE_NAMES[key_dict["zone"]]
                    key_dict["id_code_label"] = f"{structure} + {zone_en}"

    # Rebuild narrative with filtered radicals
    result["narrative"] = _build_narrative(result["keys"])
    return result


def describe_branch(
    prefix: str,
    next_key: str,
    keys: dict[str, KeyInfo] | None = None,
) -> dict:
    """Describe what choosing a particular next key would mean structurally."""
    new_prefix = prefix + next_key
    info = key_info_dict(next_key, keys=keys)
    if info is None:
        return {}
    pos = len(new_prefix) - 1
    info["position_in_code"] = pos + 1
    info["role"] = _position_role(pos, len(new_prefix))
    return info
