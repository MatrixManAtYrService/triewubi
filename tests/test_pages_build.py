"""Schema and fidelity tests for the static-site serializers."""

from __future__ import annotations

import json

import pytest

from triewubi.keys import KEYS, MNEMONIC_ITEMS, describe_input, describe_input_for_char
from triewubi.pages_build import serialize_keys, serialize_trie


@pytest.fixture(scope="module")
def trie_json(trie) -> dict:
    """Lean serialization without the im table (structure checks)."""
    return serialize_trie(trie, version="06", include_im=False)


def _walk(node_json: dict, code: str = ""):
    yield code, node_json
    for k, child in node_json.get("c", {}).items():
        yield from _walk(child, code + k)


def test_trie_roundtrips_json(trie_json):
    # Must survive a JSON round-trip unchanged (no sets, tuples, objects)
    assert json.loads(json.dumps(trie_json, ensure_ascii=False)) == trie_json


def test_trie_counts_match(trie, trie_json):
    assert trie_json["root"]["n"] == trie.root.count_reachable()
    node = trie.lookup("a")
    assert trie_json["root"]["c"]["a"]["n"] == node.count_reachable()


def test_trie_entries_ordered_and_lean(trie, trie_json):
    node = trie.lookup("aaaa")
    assert node is not None and node.entries
    ej = trie_json["root"]["c"]["a"]["c"]["a"]["c"]["a"]["c"]["a"]["e"]
    assert [e["t"] for e in ej] == [e.text for e in node.entries]
    assert [e["w"] for e in ej] == [e.weight for e in node.entries]
    for e in ej:
        assert "d" not in e  # lean mode has no fat dict


def test_trie_children_sorted(trie_json):
    for _code, node in _walk(trie_json["root"]):
        keys = list(node.get("c", {}))
        assert keys == sorted(keys)


def test_trie_live_radicals_are_sorted_lists(trie_json):
    found = 0
    for _code, node in _walk(trie_json["root"]):
        for _k, rads in node.get("lr", {}).items():
            assert isinstance(rads, list)
            assert rads == sorted(rads)
            found += 1
        if found > 50:
            break
    assert found > 0  # live radicals were computed and serialized


def test_char_index_resolvable(trie, trie_json):
    for text, (code, idx) in list(trie_json["cx"].items())[:200]:
        node = trie.lookup(code)
        assert node is not None
        assert node.entries[idx].text == text
        assert trie.char_index[text].code == code


def test_phrase_index_resolvable(trie, trie_json):
    assert trie_json["px"]
    for text, (code, idx) in list(trie_json["px"].items())[:200]:
        node = trie.lookup(code)
        assert node.entries[idx].text == text


def test_fat_entries_carry_definitions(trie):
    # Serialize just enough of the trie: fat mode on the full trie is
    # exercised by the parity oracle; here we spot-check the schema.
    doc = serialize_trie(trie, version="06", fat=True, include_im=False)
    node = doc["root"]["c"]["a"]["c"]["a"]["c"]["a"]["c"]["a"]
    e = node["e"][0]
    assert e["d"]["text"] == e["t"]
    assert e["d"]["code"] == "aaaa"
    assert "definition" in e["d"]


def test_im_blocks_reproduce_describe_input_for_char(trie):
    doc = serialize_trie(trie, version="06", fat=False, include_im=True)
    im = doc["im"]
    assert im, "im table should not be empty"
    checked = 0
    for key, block in list(im.items()):
        text, _, prefix = key.partition("|")
        if len(text) != 1:
            continue
        narrowed = describe_input_for_char(
            prefix, text, trie.hanzi, trie.overrides, keys=trie.keys
        )
        plain = describe_input(prefix, keys=trie.keys)
        # Applying the block to the plain result must reproduce the
        # narrowed keys exactly.
        for kd_plain, kd_narrow in zip(plain["keys"], narrowed["keys"]):
            letter = kd_plain["letter"]
            pos = kd_plain["position_in_code"] - 1
            if letter in block.get("live", {}):
                kd_plain["live_radicals"] = block["live"][letter]
            for id_pos, label in block.get("id", []):
                if id_pos == pos:
                    kd_plain["is_id_code"] = True
                    kd_plain["id_code_label"] = label
            assert kd_plain == kd_narrow, key
        checked += 1
        if checked >= 50:
            break
    assert checked > 0


def test_im_omitted_when_no_narrowing(trie):
    doc = serialize_trie(trie, version="06", include_im=True)
    # Every stored block must be non-empty (empty diffs are omitted).
    for key, block in doc["im"].items():
        assert block, key
        assert set(block) <= {"live", "id", "lvp"}


def test_keys_serialization_schema(trie, graphics):
    doc = serialize_keys("06", KEYS, {}, graphics, MNEMONIC_ITEMS)
    assert doc["version"] == "06"
    assert len(doc["colors"]) == 4
    assert len(doc["keys"]) == 25
    k = doc["keys"]["a"]
    assert k["zone"] == 1 and k["letter"] == "a"
    assert k["radicals"]
    rad = k["radicals"][0]
    assert rad in k["radicals_atlas"] and rad in k["radicals_graphics"]
    # graphics variant: path + zone int per stroke, no medians
    gviz = k["radicals_graphics"][rad]
    for s in gviz["strokes"]:
        assert set(s) == {"path", "zone"}
        assert isinstance(s["zone"], int)
    # atlas variant falls back to graphics data (empty atlas here) and
    # carries medians + bbox
    aviz = k["radicals_atlas"][rad]
    assert aviz["bbox"] == [0, 0, 1024, 1024]
    for s in aviz["strokes"]:
        assert "path" in s
    # 06 has mnemonics
    assert k["mnemonic_groups_atlas"] or k["mnemonic_groups_graphics"]
    g = (k["mnemonic_groups_graphics"] or k["mnemonic_groups_atlas"])[0]
    assert {"zh", "en", "shape_char", "position", "strokes", "bbox"} <= set(g)
    # Must survive JSON round-trip
    assert json.loads(json.dumps(doc, ensure_ascii=False)) == doc


def test_keys_serialization_no_mnemonics():
    from triewubi.keys import VERSIONS

    doc = serialize_keys("86", VERSIONS["86"]["keys"], {}, {}, None)
    assert doc["keys"]["a"]["mnemonic_groups_atlas"] == []
    assert doc["keys"]["a"]["mnemonic_groups_graphics"] == []


def test_index_html_bootstrap_ordering():
    """The static page must define TW_STATIC, engine.js, and the local
    transport BEFORE the inlined viz.js runs its transport seam —
    otherwise the page silently falls back to the WebSocket transport
    and shows "Reconnecting..." forever."""
    from triewubi.pages_build import _build_index_html

    html = _build_index_html("06", ["06", "86", "98"], "teststamp")
    tw_static = html.index('window.TW_STATIC = {"version": "06"')
    engine = html.index('src="../../assets/engine.js"')
    local = html.index("window.createLocalTransport = function")
    seam = html.index("const transport = (window.TW_STATIC")
    assert tw_static < engine < local < seam
    # viz.js is actually inlined (marker consumed)
    assert "{{JS}}" not in html and "{{CSS}}" not in html
    # cache-buster stamp reaches the page
    assert '"stamp": "teststamp"' in html
