import pytest

from triewubi.models import CommittedChar, ScreenState, TrieState
from triewubi.trie import WubiTrie


# --- Trie structure ---


def test_root_has_children(trie: WubiTrie):
    assert len(trie.root.children) > 0


def test_root_reachable_count(trie: WubiTrie):
    assert trie.root.count_reachable() > 100_000


# --- Single character lookups ---


def test_a_matches_gong(trie: WubiTrie):
    """工 has shortcode 'a' with weight 20."""
    matches = trie.candidates("a")
    texts = [e.text for e in matches]
    assert "工" in texts


def test_a_matches_ge(trie: WubiTrie):
    """戈 has shortcode 'a' with weight 10."""
    matches = trie.candidates("a")
    texts = [e.text for e in matches]
    assert "戈" in texts


def test_gong_weight_higher_than_ge(trie: WubiTrie):
    """工 (weight 20) should come before 戈 (weight 10) at code 'a'."""
    matches = trie.candidates("a")
    gong_idx = next(i for i, e in enumerate(matches) if e.text == "工")
    ge_idx = next(i for i, e in enumerate(matches) if e.text == "戈")
    assert gong_idx < ge_idx


def test_aaaa_matches_gong(trie: WubiTrie):
    """工 at full code 'aaaa' should have weight 60."""
    matches = trie.candidates("aaaa")
    gong = next((e for e in matches if e.text == "工"), None)
    assert gong is not None
    assert gong.weight == 60


def test_khk_matches_zhong(trie: WubiTrie):
    """中 has code 'khk'."""
    matches = trie.candidates("khk")
    texts = [e.text for e in matches]
    assert "中" in texts


# --- Phrase lookups ---


def test_phrase_gongqi(trie: WubiTrie):
    """工期 has code 'aaad'."""
    matches = trie.candidates("aaad")
    texts = [e.text for e in matches]
    assert "工期" in texts


# --- Enrichment ---


def test_enrichment_pinyin(trie: WubiTrie):
    """工 should have pinyin from wb_spelling."""
    matches = trie.candidates("a")
    gong = next((e for e in matches if e.text == "工"), None)
    assert gong is not None
    assert gong.spelling is not None
    assert "gōng" in gong.spelling.pinyin


def test_enrichment_definition(trie: WubiTrie):
    """工 should have a definition from makemeahanzi."""
    matches = trie.candidates("a")
    gong = next((e for e in matches if e.text == "工"), None)
    assert gong is not None
    assert gong.hanzi is not None
    assert gong.hanzi.definition is not None
    assert (
        "work" in gong.hanzi.definition.lower()
        or "labor" in gong.hanzi.definition.lower()
    )


def test_enrichment_cedict_phrase(trie: WubiTrie):
    """工期 (code 'aaad') should have a definition from CC-CEDICT."""
    matches = trie.candidates("aaad")
    gongqi = next((e for e in matches if e.text == "工期"), None)
    assert gongqi is not None
    assert gongqi.cedict is not None
    assert len(gongqi.cedict.definitions) > 0


def test_enrichment_cedict_phrase_in_dict(trie: WubiTrie):
    """Phrase definition should appear in to_dict() output."""
    matches = trie.candidates("aaad")
    gongqi = next((e for e in matches if e.text == "工期"), None)
    assert gongqi is not None
    d = gongqi.to_dict()
    assert "definition" in d
    assert d["definition"]  # not empty


def test_enrichment_cedict_single_char_prefers_hanzi(trie: WubiTrie):
    """Single chars should use makemeahanzi definition, not cedict."""
    matches = trie.candidates("a")
    gong = next((e for e in matches if e.text == "工"), None)
    assert gong is not None
    d = gong.to_dict()
    # Should come from hanzi (makemeahanzi), not cedict
    assert gong.hanzi is not None
    assert d["definition"] == gong.hanzi.definition


# --- Branches ---


def test_branches_from_a(trie: WubiTrie):
    """From 'a', there should be branches to 'aa', 'ab', etc."""
    node = trie.lookup("a")
    assert node is not None
    assert "a" in node.children  # 'aa' codes exist


def test_nonexistent_prefix(trie: WubiTrie):
    """A nonsense prefix should return None."""
    assert trie.lookup("zzzzz") is None


# --- State serialization ---


def test_state_output(trie: WubiTrie):
    state = trie.state("a")
    assert state["input"] == "a"
    assert len(state["matches"]) > 0
    assert len(state["branches"]) > 0
    assert state["total_reachable"] > 0
    for m in state["matches"]:
        assert "text" in m
        assert "code" in m
        assert "weight" in m


# --- Pydantic model round-trip ---


def test_trie_state_validates(trie: WubiTrie):
    """Server dict output should validate into TrieState."""
    raw = trie.state("ag")
    ts = TrieState.model_validate(raw)
    assert ts.input == "ag"
    assert len(ts.matches) > 0
    assert ts.matches[0].text  # not empty
    assert len(ts.input_meaning.keys) == 2
    assert ts.input_meaning.keys[0].letter == "a"
    assert ts.input_meaning.keys[1].letter == "g"


def test_trie_state_branches_have_key_info(trie: WubiTrie):
    raw = trie.state("a")
    ts = TrieState.model_validate(raw)
    assert "g" in ts.branches
    ki = ts.branches["g"].key_info
    assert ki is not None
    assert ki.zone == 1
    assert "王" in ki.radicals


def test_screen_state_json_roundtrip(trie: WubiTrie):
    """ScreenState serializes to JSON and back."""
    raw = trie.state("a")
    ss = ScreenState(
        committed=[CommittedChar(char="中", code="khk")],
        code="a",
        trie=TrieState.model_validate(raw),
    )
    json_str = ss.model_dump_json()
    restored = ScreenState.model_validate_json(json_str)
    assert restored.output == "中"
    assert restored.code == "a"
    assert len(restored.trie.matches) > 0


def test_screen_state_render_buffer(trie: WubiTrie):
    ss = ScreenState(
        committed=[
            CommittedChar(char="中", code="khk"),
            CommittedChar(char="国", code="lgyi"),
        ],
        code="",
    )
    assert ss.render_buffer() == "khklgyi\nkhklgyi\n中国"


def test_screen_state_render_buffer_with_select_keys(trie: WubiTrie):
    """Select keys appear in the codes line between committed codes."""
    ss = ScreenState(
        committed=[
            CommittedChar(char="五", code="gg", select_key="1"),
        ],
        code="g",
    )
    assert ss.render_buffer() == "gg1g\nggg\n五g"


def test_screen_state_render_buffer_with_stems(trie: WubiTrie):
    """Stem line shows full codes, typed line shows shortcodes."""
    ss = ScreenState(
        committed=[
            CommittedChar(char="目", code="h", stem="hhh", select_key="2"),
        ],
    )
    assert ss.render_buffer() == "h2\nhhh\n目"


def test_screen_state_render_buffer_empty():
    ss = ScreenState()
    assert ss.render_buffer() == ""


def test_screen_state_render_screen(trie: WubiTrie):
    raw = trie.state("a")
    ss = ScreenState(
        committed=[CommittedChar(char="中", code="khk")],
        code="a",
        trie=TrieState.model_validate(raw),
    )
    text = ss.render_screen()
    assert "中a" in text
    assert "Candidates:" in text
    assert "工" in text
    assert "Next keys:" in text


# --- Reverse lookup (resolve) ---


def test_resolve_single_char(trie: WubiTrie):
    """resolve() returns code and stem for known characters."""
    result = trie.resolve("中")
    assert len(result) == 1
    assert result[0]["char"] == "中"
    assert result[0]["code"] != ""


def test_resolve_phrase(trie: WubiTrie):
    """resolve() prefers phrase codes over individual characters."""
    result = trie.resolve("中国")
    # "中国" exists as a phrase — resolved as a single entry
    assert len(result) == 1
    assert result[0]["char"] == "中国"
    assert result[0]["code"] != ""


def test_resolve_multi_char(trie: WubiTrie):
    """resolve() splits into individual characters when no phrase exists."""
    result = trie.resolve("芳戈")
    assert len(result) == 2
    assert result[0]["char"] == "芳"
    assert result[1]["char"] == "戈"
    assert all(r["code"] != "" for r in result)


def test_resolve_unknown_char(trie: WubiTrie):
    """resolve() returns empty code for characters not in the index."""
    result = trie.resolve("\U0001f600")  # emoji, not in wubi
    assert len(result) == 1
    assert result[0]["code"] == ""


def test_resolve_roundtrip(trie: WubiTrie):
    """Characters resolved from the trie can look up back into it."""
    resolved = trie.resolve("工七")
    for r in resolved:
        candidates = trie.candidates(r["code"])
        chars = [e.text for e in candidates]
        assert r["char"] in chars


# --- Auto-commit properties ---


def test_four_key_codes_have_no_branches(trie: WubiTrie):
    """At max depth (4 keys), nodes never have children — auto-commit is safe."""
    for code in ["aaaa", "khkg", "lgyi", "gopy"]:
        node = trie.lookup(code)
        if node is not None:
            assert len(node.children) == 0, (
                f"4-key code '{code}' has unexpected branches"
            )


def test_auto_commit_four_key_codes(trie: WubiTrie):
    """4-key resolved codes always auto-commit (no branches at depth 4)."""
    for text in "国工":
        resolved = trie.resolve(text)
        code = resolved[0]["code"]
        assert len(code) == 4, f"expected 4-key code for '{text}', got '{code}'"
        node = trie.lookup(code)
        assert node is not None
        assert len(node.children) == 0


def _simulate_auto_commit(trie: WubiTrie, flat: str) -> list[str]:
    """Walk a flat code string through the trie, simulating auto-commit."""
    committed: list[str] = []
    buf = ""
    for ch in flat:
        buf += ch
        node = trie.lookup(buf)
        if node is None:
            # Dead end — commit previous buffer's top match, restart
            prev = trie.lookup(buf[:-1])
            assert prev is not None and len(prev.entries) > 0
            committed.append(prev.entries[0].text)
            buf = ch
        elif len(node.entries) > 0 and len(node.children) == 0:
            # Fully specified — auto-commit
            committed.append(node.entries[0].text)
            buf = ""
    return committed


def test_concatenated_four_key_codes_replayable(trie: WubiTrie):
    """Two 4-key codes concatenated replay correctly via auto-commit."""
    # 工(aaaa) + 国(lgyi) — both 4 keys, unambiguous
    resolved = trie.resolve("工国")
    flat = "".join(r["code"] for r in resolved)
    assert _simulate_auto_commit(trie, flat) == ["工", "国"]


def test_concatenated_mixed_codes_replayable(trie: WubiTrie):
    """3-key + 4-key codes replay via dead-end detection.

    芳(ayr) has branches, but 'ayra' is a dead end, so the auto-commit
    rolls back to 'ayr', commits 芳, and replays 'a' for the next char.
    """
    resolved = trie.resolve("芳戈")
    flat = "".join(r["code"] for r in resolved)
    assert _simulate_auto_commit(trie, flat) == ["芳", "戈"]


# --- Supplementary definition sources ---


def test_kaikki_unique_definition(trie: WubiTrie):
    """一人 (code 'ggww') has a definition only in kaikki.org Wiktionary."""
    matches = trie.candidates("ggww")
    yiren = next((e for e in matches if e.text == "一人"), None)
    assert yiren is not None
    assert yiren.cedict is not None
    d = yiren.to_dict()
    assert "definition" in d
    assert "person" in d["definition"].lower()


def test_handedict_unique_definition(trie: WubiTrie):
    """一双 (code 'ggcc') has a definition only in HanDeDict."""
    matches = trie.candidates("ggcc")
    yishuang = next((e for e in matches if e.text == "一双"), None)
    assert yishuang is not None
    assert yishuang.cedict is not None
    d = yishuang.to_dict()
    assert "definition" in d
    assert "pair" in d["definition"].lower()


# --- Priority overrides ---


def test_priority_prefer_selects_source(trie: WubiTrie):
    """一万 (code 'gggq') uses handedict via priority.json 'prefer'."""
    matches = trie.candidates("gggq")
    yiwan = next((e for e in matches if e.text == "一万"), None)
    assert yiwan is not None
    d = yiwan.to_dict()
    assert "definition" in d
    assert "ten thousand" in d["definition"].lower()


def test_priority_define_overrides_all(trie: WubiTrie):
    """一二三 (code 'gfdg') gets its definition from priority.json 'define'."""
    matches = trie.candidates("gfdg")
    yiersan = next((e for e in matches if e.text == "一二三"), None)
    assert yiersan is not None
    d = yiersan.to_dict()
    assert d["definition"] == "one two three; 1-2-3"


def test_priority_define_no_source(trie: WubiTrie):
    """一举成名 (code 'gidq') has no automated source — only priority.json."""
    matches = trie.candidates("gidq")
    entry = next((e for e in matches if e.text == "一举成名"), None)
    assert entry is not None
    d = entry.to_dict()
    assert "definition" in d
    assert "famous" in d["definition"].lower()


def test_branch_targets_small_subtree(trie: WubiTrie):
    """Branches with <= 8 reachable entries list their targets exhaustively."""
    branches = trie.state("ji")["branches"]
    t = branches["t"]
    assert t["count"] == 1
    assert [tg["text"] for tg in t["targets"]] == ["䖢"]
    assert t["targets"][0]["code"].startswith("jit")
    assert t["targets"][0]["stem"]


def test_branch_targets_deduped(trie: WubiTrie):
    """The same text at multiple codes in a subtree appears once."""
    branches = trie.state("ji")["branches"]
    g = branches["g"]
    texts = [tg["text"] for tg in g["targets"]]
    assert len(texts) == len(set(texts))
    assert "晃" in texts


def test_branch_targets_phrase_char_stems(trie: WubiTrie):
    """Phrase targets carry per-character stems for stroke highlighting."""
    branches = trie.state("ji")["branches"]
    found = False
    for b in branches.values():
        for tg in b.get("targets", []):
            if len(tg["text"]) > 1:
                found = True
                assert tg["char_stems"], f"phrase {tg['text']} missing char_stems"
    assert found, "expected at least one phrase target at prefix 'ji'"


def test_branch_targets_absent_for_large_subtree(trie: WubiTrie):
    """Root-level branches (thousands of entries) don't carry targets."""
    branches = trie.state("")["branches"]
    for b in branches.values():
        assert "targets" not in b
