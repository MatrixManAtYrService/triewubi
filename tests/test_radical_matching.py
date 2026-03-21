"""Tests for radical matching and live_radicals computation."""

import pytest

from triewubi.keys import KEYS
from triewubi.parsers.makemeahanzi import HanziEntry
from triewubi.radical_matching import identify_live_radicals
from triewubi.trie import WubiTrie


# --- Unit tests for identify_live_radicals ---


def _make_hanzi(decomposition: str) -> HanziEntry:
    return HanziEntry(character="X", definition="", decomposition=decomposition)


def test_key_face_character_in_radicals():
    """Key-face character (stem xxxx) that IS in the radical list."""
    hanzi = {"工": HanziEntry(character="工", definition="", decomposition="？")}
    result = identify_live_radicals("工", "aaaa", hanzi)
    assert result == {"a": {"工"}}


def test_key_face_character_not_in_radicals():
    """Key-face character not in radicals list → empty result."""
    hanzi = {"㠭": HanziEntry(character="㠭", definition="", decomposition="")}
    result = identify_live_radicals("㠭", "aaaa", hanzi)
    # 㠭 is not in KEYS['a'].radicals, so should return empty
    assert result == {}


def test_direct_component_match():
    """Component directly matches a radical in the key's list."""
    # 东 decomposes to ⿻七小, stem position 0 is 'a', 七 is in KEYS['a']
    hanzi = {"东": HanziEntry(character="东", definition="", decomposition="⿻七小")}
    result = identify_live_radicals("东", "aii", hanzi)
    assert "a" in result
    assert "七" in result["a"]


def test_recursive_component_match():
    """Component decomposes further, sub-component matches key's radical."""
    # Simulate: char has decomposition ⿰占灬
    # 占 is not a radical on key H, but 占 decomposes to ⿱卜口
    # 卜 IS a radical on key H
    hanzi = {
        "X": HanziEntry(character="X", definition="", decomposition="⿰占灬"),
        "占": HanziEntry(character="占", definition="", decomposition="⿱卜口"),
    }
    result = identify_live_radicals("X", "hko", hanzi)
    # Position 0 is key 'h', 占's sub-component 卜 is in KEYS['h'].radicals
    assert "h" in result
    assert "卜" in result["h"]


def test_no_decomposition_char_is_radical():
    """Character with no decomposition that IS a radical on its stem key."""
    hanzi = {"人": HanziEntry(character="人", definition="", decomposition="？")}
    result = identify_live_radicals("人", "wwww", hanzi)
    # 人 is in KEYS['w'].radicals, so it should match as key-face
    assert "w" in result
    assert "人" in result["w"]


def test_no_decomposition_no_match():
    """Character with no decomposition that is NOT a radical → empty."""
    hanzi = {"㐅": HanziEntry(character="㐅", definition="", decomposition="")}
    result = identify_live_radicals("㐅", "ab", hanzi)
    assert result == {}


def test_empty_stem():
    result = identify_live_radicals("工", "", {})
    assert result == {}


def test_stem_longer_than_components():
    """Identification code positions (beyond components) are skipped."""
    # 2 components but 3-key stem — third position is ID code
    hanzi = {"X": HanziEntry(character="X", definition="", decomposition="⿰工口")}
    result = identify_live_radicals("X", "aka", hanzi)
    # Should match 工→a and 口→k, but NOT try to match position 2
    assert "a" in result
    assert "工" in result["a"]
    assert "k" in result
    assert "口" in result["k"]


# --- Integration tests with real data ---


def test_live_radicals_computed_on_trie(trie: WubiTrie):
    """live_radicals should be populated after build."""
    assert trie.root.live_radicals
    # Root should have entries for most of the 25 keys
    assert len(trie.root.live_radicals) >= 20


def test_live_radicals_narrow_with_depth(trie: WubiTrie):
    """Deeper nodes should have equal or fewer live radicals per key."""
    root_lr = trie.root.live_radicals
    # Pick a key that has live_radicals at root
    for key_letter in "aghiw":
        root_set = root_lr.get(key_letter, set())
        if not root_set:
            continue
        # Check one level deeper
        child = trie.root.children.get(key_letter)
        if child and child.live_radicals:
            child_set = child.live_radicals.get(key_letter, set())
            assert child_set <= root_set, (
                f"Key {key_letter}: child has radicals not in root "
                f"({child_set - root_set})"
            )


def test_live_radicals_in_branches_summary(trie: WubiTrie):
    """branches_summary should include live_radicals where available."""
    state = trie.state("a")
    branches = state["branches"]
    # At depth 1, there should be some branches with narrowed live_radicals
    found_narrowed = False
    for key, branch in branches.items():
        lr = branch.get("live_radicals")
        if lr is not None:
            ki = KEYS[key]
            if len(lr) < len(ki.radicals):
                found_narrowed = True
                # Every live radical must be in the key's radical list
                for rad in lr:
                    assert rad in ki.radicals, (
                        f"live radical {rad} not in KEYS[{key}].radicals"
                    )
    assert found_narrowed, "Expected at least one narrowed branch at prefix 'a'"


def test_live_radicals_ag_a_is_narrow(trie: WubiTrie):
    """At prefix 'ag', branch 'a' should be heavily narrowed."""
    state = trie.state("ag")
    branch_a = state["branches"].get("a")
    if branch_a is None:
        pytest.skip("No branch 'a' at prefix 'ag'")
    lr = branch_a.get("live_radicals")
    assert lr is not None
    assert len(lr) < len(KEYS["a"].radicals)
    # 艹 should be one of the survivors (草 compounds common under ag->a)
    assert "艹" in lr


def test_live_radicals_only_contain_key_radicals(trie: WubiTrie):
    """Every radical in live_radicals must belong to that key's radical set."""
    state = trie.state("")
    for key, branch in state["branches"].items():
        lr = branch.get("live_radicals")
        if lr is None:
            continue
        ki = KEYS[key]
        key_rads = set(ki.radicals)
        for rad in lr:
            assert rad in key_rads, (
                f"Branch {key}: live radical '{rad}' not in KEYS[{key}].radicals"
            )
