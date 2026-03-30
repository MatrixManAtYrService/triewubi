"""Extract structural character relationships for the navigation graph.

Relationship types:
  component    — char's top-level IDS components
  component-of — reverse: chars that use this as a component (top 5)
  phonetic     — pictophonetic sound component
  semantic     — pictophonetic meaning component
  etymology    — CJK chars mentioned in ideographic/pictographic hints
  in-phrase    — multi-char phrases containing this char (top 5)
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"

# IDS operator arities (shared with stroke_viz.py)
_IDS_ARITY: dict[str, int] = {
    "⿰": 2, "⿱": 2, "⿴": 2, "⿵": 2, "⿶": 2, "⿷": 2,
    "⿸": 2, "⿹": 2, "⿺": 2, "⿻": 2, "⿲": 3, "⿳": 3,
}

MAX_COMPONENT_OF = 5
MAX_IN_PHRASE = 5

# CJK Unified Ideographs + Extension A
_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")


def _parse_ids_subtree(chars: list[str], start: int) -> tuple[str, int]:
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


def build(
    hanzi_path: Path | None = None,
    wubi_path: Path | None = None,
    spelling_path: Path | None = None,
    definitions_path: Path | None = None,
) -> dict[str, list[dict]]:
    from triewubi.parsers import hanzi_freq, makemeahanzi, source_selection, wb_spelling
    from triewubi.parsers import wubi_dict as wd

    hanzi_path = hanzi_path or (DATA / "dictionary.jsonl")
    wubi_path = wubi_path or (DATA / "06" / "wubi.dict.yaml")
    spelling_path = spelling_path or (DATA / "06" / "wb_spelling.dict.yaml")
    definitions_path = definitions_path or source_selection.SOURCE_SELECTION_JSON

    hanzi = makemeahanzi.parse(hanzi_path)
    wubi_entries = wd.parse(wubi_path)
    spelling = wb_spelling.parse(spelling_path)
    definitions = source_selection.load(definitions_path)
    freq = hanzi_freq.parse()

    # Set of navigable single characters (everything in the wubi dict)
    navigable: set[str] = set()
    for e in wubi_entries:
        if len(e.text) == 1:
            navigable.add(e.text)

    # Popularity helper (lower = more popular)
    def _pop(char: str) -> int:
        sp = spelling.get(char)
        tier = 0 if sp and sp.charset == "GB2312" else 1
        return tier * 1_000_000 + freq.get(char, 999_999)

    related: dict[str, list[dict]] = defaultdict(list)

    # --- 1. component: char → its top-level IDS parts ---
    # Also build reverse map for component-of
    component_reverse: dict[str, list[tuple[str, int]]] = defaultdict(list)

    for char, entry in hanzi.items():
        if char not in navigable:
            continue
        parts = _parse_top_components(entry.decomposition)
        for part in parts:
            # Only single-char components that are navigable
            if len(part) == 1 and part in navigable and part != char:
                related[char].append({"char": part, "type": "component"})
                component_reverse[part].append((char, _pop(char)))

    # --- 2. component-of: part → chars using it (top N by popularity) ---
    for part, users in component_reverse.items():
        users.sort(key=lambda x: x[1])
        for char, pop in users[:MAX_COMPONENT_OF]:
            related[part].append({"char": char, "type": "component-of", "pop": pop})

    # --- 3. phonetic / semantic (pictophonetic etymology) ---
    for char, entry in hanzi.items():
        if char not in navigable or not entry.etymology:
            continue
        et = entry.etymology
        if et.get("type") == "pictophonetic":
            phonetic = et.get("phonetic", "")
            if len(phonetic) == 1 and phonetic in navigable and phonetic != char:
                related[char].append({"char": phonetic, "type": "phonetic"})
            semantic = et.get("semantic", "")
            if len(semantic) == 1 and semantic in navigable and semantic != char:
                related[char].append({"char": semantic, "type": "semantic"})

    # --- 4. etymology: CJK chars from ideographic/pictographic hints ---
    # Build set of existing component targets per char to avoid duplicates
    component_targets: dict[str, set[str]] = defaultdict(set)
    for char, rels in related.items():
        for r in rels:
            if r["type"] == "component":
                component_targets[char].add(r["char"])

    for char, entry in hanzi.items():
        if char not in navigable or not entry.etymology:
            continue
        et = entry.etymology
        if et.get("type") in ("ideographic", "pictographic") and et.get("hint"):
            hint_chars = _CJK_RE.findall(et["hint"])
            seen: set[str] = set()
            for hc in hint_chars:
                if (
                    hc != char
                    and hc in navigable
                    and hc not in seen
                    and hc not in component_targets.get(char, set())
                ):
                    seen.add(hc)
                    related[char].append({"char": hc, "type": "etymology"})

    # --- 5. in-phrase: char → phrases containing it (top N by weight) ---
    # Collect all multi-char phrases
    phrase_by_char: dict[str, list[tuple[str, int]]] = defaultdict(list)
    phrase_defs: dict[str, str] = {}

    for e in wubi_entries:
        if len(e.text) <= 1:
            continue
        for ch in set(e.text):
            if ch in navigable:
                phrase_by_char[ch].append((e.text, e.weight))
        # Cache definition
        if e.text not in phrase_defs:
            defn = definitions.get(e.text)
            if defn and defn.definitions:
                full = "; ".join(defn.definitions)
                phrase_defs[e.text] = full[:50]

    for char, phrases in phrase_by_char.items():
        # Deduplicate phrase texts, keep highest weight
        best: dict[str, int] = {}
        for text, weight in phrases:
            if text not in best or weight > best[text]:
                best[text] = weight
        ranked = sorted(best.items(), key=lambda x: -x[1])
        for text, _weight in ranked[:MAX_IN_PHRASE]:
            edge: dict[str, str] = {"char": text, "type": "in-phrase"}
            defn = phrase_defs.get(text)
            if defn:
                edge["definition"] = defn
            related[char].append(edge)

    return dict(related)
