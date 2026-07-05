from __future__ import annotations

from dataclasses import dataclass, field

from triewubi.keys import KEYS, KeyInfo, describe_branch, describe_input
from triewubi.parsers.cedict import CedictEntry
from triewubi.parsers.makemeahanzi import HanziEntry
from triewubi.parsers.wb_spelling import SpellingEntry
from triewubi.parsers.wubi_dict import WubiEntry

# When a branch's subtree holds this many entries or fewer, branches_summary
# includes the full target list so the UI can show the actual destinations
# instead of the key's representative radicals.
BRANCH_TARGET_LIMIT = 8


@dataclass(slots=True)
class TrieEntry:
    text: str
    code: str
    weight: int
    stem: str | None = None
    spelling: SpellingEntry | None = None
    hanzi: HanziEntry | None = None
    cedict: CedictEntry | None = None

    def to_dict(self) -> dict:
        d: dict = {
            "text": self.text,
            "code": self.code,
            "weight": self.weight,
        }
        sources: dict[str, str] = {}
        if self.stem:
            d["stem"] = self.stem
        if self.spelling:
            d["pinyin"] = self.spelling.pinyin
            d["charset"] = self.spelling.charset
            sources["pinyin"] = "wb_spelling"
            sources["charset"] = "wb_spelling"
        if self.hanzi:
            d["definition"] = self.hanzi.definition
            d["decomposition"] = self.hanzi.decomposition
            sources["definition"] = "makemeahanzi"
            sources["decomposition"] = "makemeahanzi"
            if self.hanzi.etymology:
                d["etymology"] = self.hanzi.etymology
                sources["etymology"] = "makemeahanzi"
        # Fall through to cedict if hanzi has no definition, or if no hanzi at all
        if self.cedict and not d.get("definition"):
            d["definition"] = "; ".join(self.cedict.definitions)
            sources["definition"] = self.cedict.definition_source
            if not d.get("pinyin"):
                d["pinyin"] = [self.cedict.pinyin]
                sources["pinyin"] = self.cedict.definition_source
            if self.cedict.traditional != self.cedict.simplified:
                d["traditional"] = self.cedict.traditional
        # Etymology text: prefer kaikki (rich prose), fall back to makemeahanzi
        if self.cedict and self.cedict.etymology_text:
            d["etymology_text"] = self.cedict.etymology_text
        elif self.hanzi and self.hanzi.etymology:
            etym = self.hanzi.etymology
            hint = etym.get("hint", "")
            etype = etym.get("type", "")
            if hint:
                d["etymology_text"] = f"{etype}: {hint}" if etype else hint
        d["sources"] = sources
        return d


@dataclass
class TrieNode:
    children: dict[str, TrieNode] = field(default_factory=dict)
    entries: list[TrieEntry] = field(default_factory=list)
    live_radicals: dict[str, set[str]] = field(default_factory=dict)

    def count_reachable(self) -> int:
        total = len(self.entries)
        for child in self.children.values():
            total += child.count_reachable()
        return total

    def collect_entries(self) -> list[TrieEntry]:
        out = list(self.entries)
        for _, child in sorted(self.children.items()):
            out.extend(child.collect_entries())
        return out


class WubiTrie:
    def __init__(self, keys: dict[str, KeyInfo] | None = None) -> None:
        self.root = TrieNode()
        self.char_index: dict[str, TrieEntry] = {}
        self.phrase_index: dict[str, TrieEntry] = {}
        self.hanzi: dict[str, HanziEntry] = {}
        self.overrides: dict | None = None
        self.definition_overrides: dict | None = None
        self.keys: dict[str, KeyInfo] = keys or KEYS

    def insert(self, entry: TrieEntry) -> None:
        node = self.root
        for ch in entry.code:
            if ch not in node.children:
                node.children[ch] = TrieNode()
            node = node.children[ch]
        node.entries.append(entry)
        node.entries.sort(key=lambda e: -e.weight)

    def lookup(self, prefix: str) -> TrieNode | None:
        node = self.root
        for ch in prefix:
            if ch not in node.children:
                return None
            node = node.children[ch]
        return node

    def candidates(self, prefix: str) -> list[TrieEntry]:
        node = self.lookup(prefix)
        if node is None:
            return []
        return node.entries

    def branches_summary(self, prefix: str) -> dict[str, dict]:
        node = self.lookup(prefix)
        if node is None:
            return {}
        summary: dict[str, dict] = {}
        for key, child in sorted(node.children.items()):
            top = child.entries[:3]
            branch_info = describe_branch(prefix, key, keys=self.keys)
            count = child.count_reachable()
            d: dict = {
                "count": count,
                "top": [{"text": e.text, "weight": e.weight} for e in top],
                "key_info": branch_info,
            }
            if count <= BRANCH_TARGET_LIMIT:
                # Dedupe by text: the same char can sit at several codes in
                # the subtree, but it's one destination visually.
                seen: set[str] = set()
                targets = []
                for e in sorted(
                    child.collect_entries(), key=lambda e: (-e.weight, e.code)
                ):
                    if e.text in seen:
                        continue
                    seen.add(e.text)
                    targets.append(self._target_summary(e))
                d["targets"] = targets
            if child.live_radicals:
                # For this branch key, report which of that key's radicals
                # are live in the subtree
                live = child.live_radicals.get(key)
                if live is not None:
                    d["live_radicals"] = sorted(live)
            summary[key] = d
        return summary

    def _target_summary(self, e: TrieEntry) -> dict:
        """Compact description of a reachable entry for branch target display.

        Phrases carry per-character stems (from char_index) so the viz can
        color the stroke belonging to a specific key position within each
        character.
        """
        d: dict = {"text": e.text, "code": e.code, "stem": e.stem or ""}
        if len(e.text) > 1:
            char_stems: dict[str, str] = {}
            for ch in e.text:
                ce = self.char_index.get(ch)
                if ce is not None:
                    char_stems[ch] = ce.stem or ce.code
            if char_stems:
                d["char_stems"] = char_stems
        return d

    def _apply_def_overrides(self, d: dict, text: str) -> dict:
        """Apply definition_overrides to a to_dict() result if loaded."""
        if self.definition_overrides:
            from triewubi.parsers.definition_overrides import apply_to_entry_dict

            apply_to_entry_dict(d, text, self.definition_overrides)
        return d

    def resolve(self, text: str) -> list[dict]:
        """Resolve a string to a list of {char, code, stem, ...} dicts.

        Detects input type: if all ASCII (letters + digits), treats it as
        a wubi code string. Otherwise treats it as hanzi and uses greedy
        longest-match (prefers phrase codes over individual character codes).
        """
        if text.isascii() and all(c.isalpha() or c.isdigit() for c in text):
            return self.resolve_code(text)

        result = []
        i = 0
        while i < len(text):
            # Try longest phrase match first (max wubi phrase = ~4 chars)
            best_entry = None
            best_len = 0
            for end in range(min(i + 4, len(text)), i, -1):
                phrase = text[i:end]
                entry = self.phrase_index.get(phrase) if len(phrase) > 1 else None
                if entry:
                    best_entry = entry
                    best_len = end - i
                    break

            if best_entry:
                d = best_entry.to_dict()
                phrase_text = text[i : i + best_len]
                self._apply_def_overrides(d, phrase_text)
                result.append(
                    {
                        "char": phrase_text,
                        "code": best_entry.code,
                        "stem": "",
                        "pinyin": d.get("pinyin", []),
                        "definition": d.get("definition", ""),
                        "decomposition": d.get("decomposition", ""),
                        "etymology": d.get("etymology"),
                        "traditional": d.get("traditional"),
                        "sources": d.get("sources", {}),
                        "input_meaning": describe_input(best_entry.code, keys=self.keys),
                    }
                )
                i += best_len
            else:
                # Fall back to single character
                ch = text[i]
                entry = self.char_index.get(ch)
                if entry:
                    d = entry.to_dict()
                    self._apply_def_overrides(d, ch)
                    code = entry.stem or entry.code
                    if self.hanzi:
                        from triewubi.keys import describe_input_for_char

                        im = describe_input_for_char(
                            code, ch, self.hanzi, self.overrides, keys=self.keys
                        )
                    else:
                        im = describe_input(code, keys=self.keys)
                    result.append(
                        {
                            "char": ch,
                            "code": code,
                            "stem": entry.stem or "",
                            "pinyin": d.get("pinyin", []),
                            "definition": d.get("definition", ""),
                            "decomposition": d.get("decomposition", ""),
                            "etymology": d.get("etymology"),
                            "traditional": d.get("traditional"),
                            "sources": d.get("sources", {}),
                            "input_meaning": im,
                        }
                    )
                else:
                    result.append(
                        {
                            "char": ch,
                            "code": "",
                            "stem": "",
                            "definition": "",
                            "input_meaning": describe_input("", keys=self.keys),
                        }
                    )
                i += 1
        return result

    def resolve_code(self, code_str: str) -> list[dict]:
        """Resolve a wubi code string (letters + digits) to characters.

        Simulates the TUI keystroke logic: letters build a prefix,
        digits select a candidate (1-indexed), and auto-commit fires
        when no branches remain.
        """
        result = []
        buffer = ""

        def _commit(
            entry: TrieEntry,
            typed_code: str,
            select_key: str = "",
            candidates: list[TrieEntry] | None = None,
        ) -> None:
            d = entry.to_dict()
            effective_code = entry.stem or typed_code
            if len(entry.text) == 1 and self.hanzi:
                from triewubi.keys import describe_input_for_char

                im = describe_input_for_char(
                    effective_code, entry.text, self.hanzi, self.overrides,
                    keys=self.keys,
                )
            else:
                im = describe_input(effective_code, keys=self.keys)
            if select_key and candidates and len(candidates) > 1:
                idx = next(
                    (i for i, c in enumerate(candidates) if c.text == entry.text), 0
                )
                im["selection"] = {
                    "select_key": select_key,
                    "candidates": [c.text for c in candidates[:9]],
                    "selected_index": idx,
                }
            result.append(
                {
                    "char": entry.text,
                    "code": typed_code,
                    "stem": entry.stem or "",
                    "select_key": select_key,
                    "definition": d.get("definition", ""),
                    "sources": d.get("sources", {}),
                    "input_meaning": im,
                }
            )

        def _auto_commit() -> None:
            nonlocal buffer
            node = self.lookup(buffer)
            if node and node.entries and not node.children:
                _commit(node.entries[0], buffer)
                buffer = ""

        for ch in code_str:
            if ch.isdigit():
                idx = int(ch) - 1
                node = self.lookup(buffer)
                if node and idx < len(node.entries):
                    _commit(
                        node.entries[idx],
                        buffer,
                        select_key=ch,
                        candidates=node.entries,
                    )
                    buffer = ""
                continue

            if ch.isalpha():
                ch = ch.lower()
                tentative = buffer + ch
                node = self.lookup(tentative)
                if node is None and buffer:
                    # Dead end — commit current buffer's top match, start new code
                    prev_node = self.lookup(buffer)
                    if prev_node and prev_node.entries:
                        _commit(prev_node.entries[0], buffer)
                    buffer = ch
                else:
                    buffer = tentative
                _auto_commit()

        # Flush remaining buffer
        if buffer:
            node = self.lookup(buffer)
            if node and node.entries:
                _commit(node.entries[0], buffer)

        return result

    def state(self, prefix: str) -> dict:
        node = self.lookup(prefix)
        if node is None:
            return {
                "input": prefix,
                "input_meaning": describe_input(prefix, keys=self.keys),
                "matches": [],
                "branches": {},
                "total_reachable": 0,
            }

        # When there's a single match, narrow the input_meaning radicals
        # to only those actually used by the matched character.
        entries = node.entries
        matches = [self._apply_def_overrides(e.to_dict(), e.text) for e in entries]
        if len(entries) == 1 and self.hanzi:
            text = entries[0].text
            if len(text) == 1:
                from triewubi.keys import describe_input_for_char

                stem = entries[0].stem or prefix
                input_meaning = describe_input_for_char(
                    stem, text, self.hanzi, self.overrides, keys=self.keys
                )
            else:
                # Phrase: narrow each character's assigned keys using per-char stems
                from triewubi.radical_matching import identify_live_radicals
                from triewubi.stroke_viz import keys_per_char

                input_meaning = describe_input(prefix, keys=self.keys)
                kpc = keys_per_char(text, len(prefix))
                for char_idx, key_indices in enumerate(kpc):
                    if not key_indices:
                        continue
                    ch = text[char_idx]
                    ch_entry = self.char_index.get(ch)
                    ch_stem = (ch_entry.stem or ch_entry.code) if ch_entry else ""
                    if not ch_stem:
                        continue
                    live = identify_live_radicals(
                        ch, ch_stem, self.hanzi, self.overrides, keys=self.keys
                    )
                    for ki in key_indices:
                        letter = prefix[ki]
                        if letter in live:
                            input_meaning["keys"][ki]["live_radicals"] = sorted(
                                live[letter]
                            )
        else:
            input_meaning = describe_input(prefix, keys=self.keys)

        return {
            "input": prefix,
            "input_meaning": input_meaning,
            "matches": matches,
            "branches": self.branches_summary(prefix),
            "total_reachable": node.count_reachable(),
        }


def build(
    wubi_entries: list[WubiEntry],
    spelling: dict[str, SpellingEntry],
    hanzi: dict[str, HanziEntry],
    cedict: dict[str, CedictEntry] | None = None,
    *,
    compute_live_radicals: bool = True,
    overrides: dict | None = None,
    definition_overrides: dict | None = None,
    keys: dict[str, KeyInfo] | None = None,
) -> WubiTrie:
    cedict = cedict or {}
    trie = WubiTrie(keys=keys)
    trie.hanzi = hanzi
    trie.overrides = overrides
    trie.definition_overrides = definition_overrides
    for we in wubi_entries:
        entry = TrieEntry(
            text=we.text,
            code=we.code,
            weight=we.weight,
            stem=we.stem,
        )
        # Enrich single characters with metadata
        if len(we.text) == 1:
            entry.spelling = spelling.get(we.text)
            entry.hanzi = hanzi.get(we.text)
        # Enrich all entries with CC-CEDICT definitions
        entry.cedict = cedict.get(we.text)
        trie.insert(entry)
        # Build reverse index: prefer entries with stem, then longest code
        if len(we.text) == 1:
            existing = trie.char_index.get(we.text)
            if existing is None or (
                (entry.stem and not existing.stem)
                or (len(entry.code) > len(existing.code))
            ):
                trie.char_index[we.text] = entry
        # Build phrase index: prefer shortest code (most efficient input)
        elif len(we.text) > 1:
            existing = trie.phrase_index.get(we.text)
            if existing is None or len(entry.code) < len(existing.code):
                trie.phrase_index[we.text] = entry

    if compute_live_radicals:
        from triewubi.radical_matching import compute_trie_live_radicals

        compute_trie_live_radicals(trie.root, hanzi, overrides, keys=trie.keys)

    return trie
