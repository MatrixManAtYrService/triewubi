"""Pre-compute character relationships: homophones and popularity variants.

Two-pass approach:
  Pass 1 — Group all single characters by pinyin. Every pair starts as
           a "homophone" relationship.
  Pass 2 — Within each homophone group, identify variant pairs and
           reclassify them from homophone to variant.

Variant detection signals (directed: rare -> popular):
  A. CC-CEDICT cross-reference: definition says "variant of X" /
     "old variant of X" / "also written X", where X is in the same
     pinyin group.
  B. CC-CEDICT traditional/simplified: if cedict maps a simplified char
     to a traditional char (or vice versa) and both are in the group.
  C. Charset tier: GBK char that's either absent from cedict or has
     only cross-reference definitions → variant of the most popular
     GB2312 char in the group.

Output: related.json — keyed by character, with lists of relationships.
Homophones are capped to the top N most common to keep file size sane.
"""

from __future__ import annotations

import json
import os
import re
from collections import defaultdict
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"
_sources_env = os.environ.get("TRIEWUBI_SOURCES")
SOURCES = (
    Path(_sources_env)
    if _sources_env
    else Path(__file__).resolve().parent.parent.parent / "sources"
)

_VARIANT_RE = re.compile(r"^(?:variant of|old variant of|also written)\s+(\S)")
_CROSSREF_RE = re.compile(
    r"^(?:variant of|old variant of|also written|see |also pr\.|used in )"
)

MAX_HOMOPHONES = 5  # keep only the N most common homophones per char


def _charset_tier(charset: str) -> int:
    return 0 if charset == "GB2312" else 1


def _popularity(char: str, charset: str, freq: dict[str, int]) -> tuple[int, int, int]:
    """Lower = more popular."""
    return (_charset_tier(charset), freq.get(char, 999_999), ord(char))


def build(
    spelling_path: Path | None = None,
    freq_path: Path | None = None,
) -> dict[str, list[dict]]:
    from triewubi.parsers import cedict as cd
    from triewubi.parsers import hanzi_freq, wb_spelling

    spelling_path = spelling_path or (
        SOURCES / "rime-wubi" / "tables" / "06" / "wb_spelling.dict.yaml"
    )

    spelling = wb_spelling.parse(spelling_path)
    freq = hanzi_freq.parse(freq_path)
    cedict = cd.parse()

    # --- Pass 1: group by pinyin ---
    by_pinyin: dict[str, list[str]] = defaultdict(list)
    for char, entry in spelling.items():
        if len(char) != 1 or not entry.pinyin:
            continue
        for reading in entry.pinyin:
            by_pinyin[reading].append(char)

    # --- Build variant indices ---

    # Signal A: cedict "variant of" cross-references
    cedict_variant_of: dict[str, set[str]] = {}
    cedict_is_only_crossref: set[str] = set()
    for ch, entry in cedict.items():
        if len(ch) != 1:
            continue
        targets = set()
        for d in entry.definitions:
            m = _VARIANT_RE.match(d)
            if m:
                t = m.group(1)
                if len(t) == 1 and t != ch:
                    targets.add(t)
        if targets:
            cedict_variant_of[ch] = targets
        if entry.definitions and all(_CROSSREF_RE.match(d) for d in entry.definitions):
            cedict_is_only_crossref.add(ch)

    # Signal B: cedict traditional/simplified pairs
    trad_to_simp: dict[str, str] = {}
    simp_to_trad: dict[str, str] = {}
    for ch, entry in cedict.items():
        if len(ch) != 1:
            continue
        t = entry.traditional
        if t and len(t) == 1 and t != ch:
            simp_to_trad[ch] = t
            trad_to_simp[t] = ch

    # --- Pass 2: identify variant pairs ---
    # variant_of[a] = b means "a is a less-popular variant of b"
    variant_of: dict[str, str] = {}

    for reading, chars in by_pinyin.items():
        if len(chars) < 2:
            continue

        group_set = set(chars)
        chars_sorted = sorted(
            chars, key=lambda c: _popularity(c, spelling[c].charset, freq)
        )

        for ch in chars:
            if ch in variant_of:
                continue

            # Signal A: cedict cross-reference
            targets = cedict_variant_of.get(ch, set())
            for t in targets & group_set:
                variant_of[ch] = t
                break

            if ch in variant_of:
                continue

            # Signal B: traditional form → simplified is more popular
            simp = trad_to_simp.get(ch)
            if simp and simp in group_set and simp != ch:
                # Traditional char is variant of simplified
                ch_pop = _popularity(ch, spelling[ch].charset, freq)
                simp_pop = _popularity(simp, spelling[simp].charset, freq)
                if simp_pop < ch_pop:
                    variant_of[ch] = simp

            if ch in variant_of:
                continue

            # Signal C: GBK char absent from cedict or only cross-refs
            ch_tier = _charset_tier(spelling[ch].charset)
            if ch_tier == 1 and (ch not in cedict or ch in cedict_is_only_crossref):
                for candidate in chars_sorted:
                    if (
                        candidate != ch
                        and _charset_tier(spelling[candidate].charset) == 0
                    ):
                        variant_of[ch] = candidate
                        break

    # --- Emit relationships ---
    related: dict[str, list[dict]] = defaultdict(list)

    for reading, chars in by_pinyin.items():
        if len(chars) < 2:
            continue

        # Sort for consistent homophone selection
        chars_sorted = sorted(
            chars, key=lambda c: _popularity(c, spelling[c].charset, freq)
        )

        def _pop(ch: str) -> int:
            """Popularity rank for sorting: lower = more common."""
            return _charset_tier(spelling[ch].charset) * 1_000_000 + freq.get(
                ch, 999_999
            )

        for ch in chars:
            # Variant relationships (all of them, no cap)
            for other in chars:
                if other == ch:
                    continue
                if variant_of.get(ch) == other:
                    related[ch].append(
                        {
                            "char": other,
                            "type": "more-popular-variant",
                            "pinyin": reading,
                            "pop": _pop(other),
                        }
                    )
                elif variant_of.get(other) == ch:
                    related[ch].append(
                        {
                            "char": other,
                            "type": "less-popular-variant",
                            "pinyin": reading,
                            "pop": _pop(other),
                        }
                    )

            # Homophone relationships (capped to top-N most common)
            homophones_added = 0
            for other in chars_sorted:
                if other == ch:
                    continue
                if variant_of.get(ch) == other or variant_of.get(other) == ch:
                    continue  # already a variant
                related[ch].append(
                    {
                        "char": other,
                        "type": "homophone",
                        "pinyin": reading,
                        "pop": _pop(other),
                    }
                )
                homophones_added += 1
                if homophones_added >= MAX_HOMOPHONES:
                    break

    # Deduplicate — for variants, dedupe by (char, type) regardless of pinyin
    # (a variant relationship is structural, not per-reading)
    deduped: dict[str, list[dict]] = {}
    for char, rels in related.items():
        seen_variant: set[tuple[str, str]] = set()
        seen_homophone: set[tuple[str, str, str]] = set()
        unique = []
        for r in rels:
            if "variant" in r["type"]:
                key = (r["char"], r["type"])
                if key not in seen_variant:
                    seen_variant.add(key)
                    unique.append(r)
            else:
                key = (r["char"], r["type"], r["pinyin"])
                if key not in seen_homophone:
                    seen_homophone.add(key)
                    unique.append(r)
        type_order = {
            "more-popular-variant": 0,
            "homophone": 1,
            "less-popular-variant": 2,
        }
        unique.sort(key=lambda r: (type_order.get(r["type"], 9), r.get("pop", 999_999)))
        if unique:
            deduped[char] = unique

    return deduped


def main() -> None:
    """Build and print stats, then write JSON."""
    related = build()

    chars_with_rels = len(related)
    total_rels = sum(len(v) for v in related.values())
    by_type: dict[str, int] = defaultdict(int)
    for rels in related.values():
        for r in rels:
            by_type[r["type"]] += 1

    print(f"Characters with relationships: {chars_with_rels:,}")
    print(f"Total relationships: {total_rels:,}")
    for t, count in sorted(by_type.items()):
        print(f"  {t}: {count:,}")

    variant_pairs = set()
    for char, rels in related.items():
        for r in rels:
            if r["type"] == "more-popular-variant":
                variant_pairs.add((char, r["char"]))
    print(f"  unique variant pairs: {len(variant_pairs):,}")

    # Motivating examples
    for char in ["狗", "㺃", "苟"]:
        if char in related:
            print(f"\n{char}:")
            for r in related[char]:
                print(f"  -> {r['char']} ({r['type']}, {r['pinyin']})")

    # Trad/simp checks
    print("\n--- Trad/simp checks ---")
    for ch in ["這", "個", "們", "東", "書"]:
        if ch in related:
            variants = [r for r in related[ch] if "variant" in r["type"]]
            if variants:
                print(f"  {ch} -> {[(r['char'], r['type'][:4]) for r in variants]}")
            else:
                print(f"  {ch}: no variants detected")

    # False positive checks
    print("\n--- Should be homophones, NOT variants ---")
    for rare, common in [("布", "不"), ("苟", "狗"), ("友", "有"), ("右", "有")]:
        rels = related.get(rare, [])
        for r in rels:
            if r["char"] == common:
                label = "OK" if r["type"] == "homophone" else "BAD"
                print(f"  {rare} -> {common}: {r['type']} {label}")
                break

    out_path = DATA / "related.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(related, f, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    import os

    fsize = os.path.getsize(out_path) / 1024 / 1024
    print(f"\nWrote {chars_with_rels:,} entries to {out_path} ({fsize:.1f} MB)")


if __name__ == "__main__":
    main()
