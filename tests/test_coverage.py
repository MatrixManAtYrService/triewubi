"""Tests for data coverage — ensure common characters have the data they need."""

from __future__ import annotations

from triewubi.parsers.wb_spelling import SpellingEntry
from triewubi.trie import WubiTrie


def test_all_gb2312_chars_have_graphics(trie: WubiTrie, graphics):
    """Every GB2312 single character in the trie should have stroke graphics.

    GB2312 covers ~6700 common characters — the ones a learner will actually
    encounter. These should all render in the stroke visualizer.
    """
    missing = []
    for char, entry in trie.char_index.items():
        if len(char) != 1:
            continue
        sp = entry.spelling
        if sp is None or sp.charset != "GB2312":
            continue
        if char not in graphics:
            missing.append(char)

    assert missing == [], (
        f"{len(missing)} GB2312 characters lack graphics data: {''.join(missing[:50])}"
    )


def test_all_gb2312_chars_have_definitions(trie: WubiTrie):
    """Every GB2312 single character should have a definition from some source."""
    missing = []
    for char, entry in trie.char_index.items():
        if len(char) != 1:
            continue
        sp = entry.spelling
        if sp is None or sp.charset != "GB2312":
            continue
        d = entry.to_dict()
        if not d.get("definition"):
            missing.append(char)

    assert missing == [], (
        f"{len(missing)} GB2312 characters lack definitions: {''.join(missing[:50])}"
    )


def test_candidate_graphics_coverage_by_code_length(trie: WubiTrie, graphics):
    """Report how many candidates at each code length lack graphics.

    This isn't a hard pass/fail — it documents the coverage gap so we
    notice if it gets worse. The assertion is that all GB2312 candidates
    at code lengths 1-3 have graphics (shortcodes are the most commonly
    typed).
    """
    gb_missing = []
    for code_len in range(1, 4):

        def walk(node, prefix, depth):
            if depth == code_len:
                for entry in node.entries:
                    if len(entry.text) != 1:
                        continue
                    if entry.text in graphics:
                        continue
                    sp = entry.spelling
                    if sp and sp.charset == "GB2312":
                        gb_missing.append((prefix, entry.text))
                return
            for key, child in node.children.items():
                walk(child, prefix + key, depth + 1)

        walk(trie.root, "", 0)

    assert gb_missing == [], (
        f"{len(gb_missing)} GB2312 candidates at codes 1-3 keys lack graphics: "
        + ", ".join(f"{code}→{char}" for code, char in gb_missing[:20])
    )
