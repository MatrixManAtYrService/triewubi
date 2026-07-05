"""Golden tests for the Session browsing state machine.

These scripts are the parity oracle for the future Haxe port: the same
keystroke sequences must produce the same state envelopes from the
generated Python and JS engines.
"""

import pytest

from triewubi.engine import Session
from triewubi.trie import WubiTrie


@pytest.fixture
def session(trie: WubiTrie) -> Session:
    return Session(trie)


def type_keys(session: Session, keys: str) -> dict:
    env = session.state()
    for ch in keys:
        env = session.key(ch)
    return env


# --- envelope shape ---


def test_initial_state_envelope(session: Session):
    env = session.state()
    assert env["code"] == ""
    assert env["committed"] == []
    assert env["input_meaning"] is None
    assert env["trie"]["input"] == ""
    assert env["trie"]["total_reachable"] > 100_000


def test_envelope_has_no_type_key(session: Session):
    """Clients discriminate push vs response by a top-level "type" key —
    the envelope must never carry one."""
    assert "type" not in session.state()
    assert "type" not in session.key("a")
    assert "type" not in session.navigate("中")


# --- typing and auto-commit ---


def test_single_key_no_commit(session: Session):
    env = type_keys(session, "a")
    assert env["code"] == "a"
    assert env["committed"] == []
    assert env["trie"]["branches"]


def test_full_code_auto_commits(session: Session):
    """aaaa is a 4-key code with no branches — commits 工 automatically."""
    env = type_keys(session, "aaaa")
    assert env["code"] == ""
    assert [c["char"] for c in env["committed"]] == ["工"]
    assert env["committed"][0]["code"] == "aaaa"
    assert env["committed"][0]["select_key"] == ""
    assert env["input_meaning"] is not None


def test_input_locked_after_commit(session: Session):
    type_keys(session, "aaaa")
    env = session.key("k")
    assert env["code"] == ""
    assert [c["char"] for c in env["committed"]] == ["工"]


def test_dead_end_rolls_over(session: Session, trie: WubiTrie):
    prefix = "khk"
    top = trie.state(prefix)["matches"][0]["text"]
    dead_key = next(
        k for k in "abcdefghijklmnopqrstuvwxy"
        if k not in trie.lookup(prefix).children
    )
    env = type_keys(session, prefix + dead_key)
    assert [c["char"] for c in env["committed"]] == [top]
    assert env["code"] == dead_key


# --- selection ---


def test_space_commits_first_match(session: Session, trie: WubiTrie):
    top = trie.state("khk")["matches"][0]["text"]
    type_keys(session, "khk")
    env = session.commit_first()
    assert [c["char"] for c in env["committed"]] == [top]
    assert env["code"] == ""


def test_commit_first_without_matches_is_noop(session: Session):
    env = session.commit_first()
    assert env["committed"] == []
    assert env["code"] == ""


def test_digit_select_records_selection(session: Session, trie: WubiTrie):
    matches = trie.state("a")["matches"]
    assert len(matches) > 1
    type_keys(session, "a")
    env = session.select(1, select_key="2")
    assert env["code"] == ""
    committed = env["committed"][0]
    assert committed["char"] == matches[1]["text"]
    assert committed["select_key"] == "2"
    sel = env["input_meaning"]["selection"]
    assert sel["select_key"] == "2"
    assert sel["selected_index"] == 1
    assert sel["candidates"][1] == matches[1]["text"]


def test_select_out_of_range_is_noop(session: Session):
    type_keys(session, "a")
    env = session.select(50, select_key="9")
    assert env["code"] == "a"
    assert env["committed"] == []


# --- backspace ---


def test_backspace_trims_code(session: Session):
    type_keys(session, "kh")
    env = session.backspace()
    assert env["code"] == "k"
    assert env["committed"] == []


def test_backspace_decomposes_commit(session: Session):
    """Undo an auto-commit: restore the code minus the last letter."""
    type_keys(session, "aaaa")
    env = session.backspace()
    assert env["committed"] == []
    assert env["code"] == "aaa"


def test_backspace_after_digit_select_restores_full_code(session: Session):
    """Undo a digit selection: restore the full code."""
    type_keys(session, "a")
    session.select(1, select_key="2")
    env = session.backspace()
    assert env["committed"] == []
    assert env["code"] == "a"


def test_backspace_on_empty_is_noop(session: Session):
    env = session.backspace()
    assert env["code"] == ""
    assert env["committed"] == []


# --- navigate ---


def test_navigate_hanzi(session: Session):
    env = session.navigate("中")
    assert [c["char"] for c in env["committed"]] == ["中"]
    assert env["code"] == ""
    assert env["input_meaning"] is not None


def test_navigate_wubi_prefix_shows_intermediate(session: Session):
    session.navigate("中")
    env = session.navigate("kh")
    assert env["code"] == "kh"
    assert env["committed"] == []
    assert env["trie"]["input"] == "kh"


def test_navigate_full_code_commits(session: Session):
    env = session.navigate("aaaa")
    assert [c["char"] for c in env["committed"]] == ["工"]
    assert env["code"] == ""


def test_navigate_empty_resets(session: Session):
    session.navigate("中")
    env = session.navigate("")
    assert env["code"] == ""
    assert env["committed"] == []


# --- reset / revision counter ---


def test_reset_clears_everything(session: Session):
    type_keys(session, "aaaa")
    env = session.reset()
    assert env["code"] == ""
    assert env["committed"] == []
    assert env["input_meaning"] is None


def test_committed_rev_tracks_mutations(session: Session):
    rev0 = session.committed_rev
    type_keys(session, "a")           # no commit
    assert session.committed_rev == rev0
    session.commit_first()            # commit
    assert session.committed_rev > rev0
    rev1 = session.committed_rev
    session.backspace()               # pop
    assert session.committed_rev > rev1


def test_keystrokes_match_resolve_code(session: Session, trie: WubiTrie):
    """Typing key-by-key must agree with the trie's batch resolver."""
    script = "aaaa"
    env = type_keys(session, script)
    expected = [d["char"] for d in trie.resolve_code(script)]
    assert [c["char"] for c in env["committed"]] == expected


# --- highlight ---


def test_arrow_cycles_committed_highlight(session: Session):
    session.navigate("中")  # stem khk → 3 key positions
    env = session.arrow(1)
    assert env["highlight_index"] == 0
    assert env["highlight_key"] == "k"
    env = session.arrow(1)
    assert env["highlight_index"] == 1
    assert env["highlight_key"] == "h"
    env = session.arrow(-1)
    assert env["highlight_index"] == 0


def test_arrow_wraps(session: Session):
    session.navigate("中")
    env = session.arrow(-1)  # from nothing, -1 lands on the last key
    assert env["highlight_index"] == 2


def test_set_highlight_cycles_occurrences_then_clears(session: Session):
    """中 stem khk: K appears at positions 0 and 2."""
    session.navigate("中")
    env = session.set_highlight("k")
    assert (env["highlight_key"], env["highlight_index"]) == ("k", 0)
    env = session.set_highlight("k")
    assert (env["highlight_key"], env["highlight_index"]) == ("k", 2)
    env = session.set_highlight("k")
    assert env["highlight_key"] is None


def test_intermediate_highlight_toggle_and_commit(session: Session, trie: WubiTrie):
    session.reset()
    type_keys(session, "kh")
    env = session.arrow(1)
    branches = trie.state("kh")["branches"]
    assert env["highlight_key"] in branches
    # Enter commits the highlighted branch key as a keystroke
    env = session.enter()
    assert env["highlight_key"] is None
    assert env["code"].startswith("kh") or env["committed"]  # key applied


def test_escape_clears_highlight(session: Session):
    session.navigate("中")
    session.arrow(1)
    env = session.escape()
    assert env["highlight_key"] is None


def test_browse_key_clears_intermediate_highlight(session: Session):
    session.reset()
    type_keys(session, "k")
    session.arrow(1)
    env = session.key("h")
    assert env["highlight_key"] is None
    assert env["code"] == "kh"


def test_backspace_clears_highlight_and_decomposes(session: Session):
    session.navigate("中")
    session.arrow(1)
    env = session.backspace()
    assert env["highlight_key"] is None
    assert env["committed"] == []  # popped in the same keystroke


# --- override editor ---


def _enter_edit(session: Session, char: str = "中") -> dict:
    session.navigate(char)
    session.arrow(1)
    return session.enter()


def test_enter_opens_editor_in_committed_view(session: Session):
    env = _enter_edit(session)
    assert env["edit_mode"] == "radical"
    assert env["highlight_key"] == "k"


def test_editor_gates_browse_keys(session: Session):
    """Letters/space/select must not mutate browse state mid-edit."""
    _enter_edit(session)
    env = session.key("a")
    assert env["edit_mode"] == "radical" and env["code"] == ""
    env = session.space()
    assert env["edit_mode"] == "radical"
    env = session.arrow(1)
    assert env["highlight_index"] == 0  # unchanged
    assert [c["char"] for c in env["committed"]] == ["中"]


def test_navigate_wins_over_edit(session: Session):
    _enter_edit(session)
    env = session.navigate("工")
    assert env["edit_mode"] == ""
    assert [c["char"] for c in env["committed"]] == ["工"]


def test_radical_select_few_candidates(session: Session, trie: WubiTrie):
    """Key K has <10 radicals — a single digit selects immediately."""
    _enter_edit(session, "中")
    radicals = trie.keys["k"].radicals
    assert len(radicals) < 10
    env = session.digit("2")
    assert env["edit_mode"] == "strokes"
    assert env["edit_radical"] == radicals[1]
    assert len(env["edit_stroke_rows"]) >= 1
    assert env["edit_active_row"] == 0


def test_radical_two_digit_pending_flow(session: Session, trie: WubiTrie):
    """Key A has ≥10 radicals — first digit buffers, 0 completes as ten."""
    _enter_edit(session, "工")
    radicals = trie.keys["a"].radicals
    assert len(radicals) >= 10
    env = session.digit("1")
    assert env["edit_pending_digit"] == "1"
    assert env["edit_mode"] == "radical"
    env = session.zero()  # "1"+"0" → index 10 → radicals[9]
    assert env["edit_mode"] == "strokes"
    assert env["edit_radical"] == radicals[9]


def test_pending_enter_confirms_single_digit(session: Session, trie: WubiTrie):
    _enter_edit(session, "工")
    radicals = trie.keys["a"].radicals
    session.digit("2")
    env = session.enter()
    assert env["edit_mode"] == "strokes"
    assert env["edit_radical"] == radicals[1]


def test_pending_backspace_cancels(session: Session):
    _enter_edit(session, "工")
    session.digit("3")
    env = session.backspace()
    assert env["edit_pending_digit"] == ""
    assert env["edit_mode"] == "radical"


def test_zero_enters_rule_mode_and_saves_sentinel(session: Session):
    _enter_edit(session)
    env = session.zero()
    assert env["edit_mode"] == "rule"
    env = session.digit("1")
    assert env["edit_mode"] == ""  # saved and exited
    assert len(session.pending_effects) == 1
    eff = session.pending_effects[0]
    assert eff["kind"] == "save_override"
    assert eff["data"]["char"] == "中"
    assert eff["data"]["radical"] == "__id_code__"
    assert eff["data"]["stroke_map"] is None


def test_strokes_input_and_save_effect(session: Session):
    _enter_edit(session)
    session.digit("1")  # select first radical → strokes mode
    rows = len(session.edit_stroke_rows)
    session.digit("1")
    session.comma()
    session.digit("2")
    env = session.state()
    assert env["edit_stroke_rows"][0] == "1,2"
    # Advance through remaining rows, then save on the last
    for _ in range(rows):
        env = session.enter()
    assert env["edit_mode"] == ""
    eff = session.pending_effects[-1]
    assert eff["kind"] == "save_override"
    assert eff["data"]["stroke_map"][0] == [0, 1]  # 1-indexed → 0-indexed
    assert len(eff["data"]["stroke_map"]) == 1  # trailing empties stripped


def test_strokes_backspace_navigation(session: Session):
    _enter_edit(session)
    session.digit("1")
    session.digit("5")
    env = session.backspace()  # trims char
    assert env["edit_stroke_rows"][0] == ""
    env = session.backspace()  # row 0 empty → back to radical mode
    assert env["edit_mode"] == "radical"
    assert env["edit_radical"] is None


def test_escape_cascade_in_editor(session: Session):
    _enter_edit(session)
    session.digit("1")  # strokes mode
    env = session.escape()
    assert env["edit_mode"] == "radical"
    env = session.escape()
    assert env["edit_mode"] == ""
    assert env["highlight_key"] == "k"  # highlight survives
    env = session.escape()
    assert env["highlight_key"] is None


def test_pick_selects_radical_directly(session: Session, trie: WubiTrie):
    _enter_edit(session, "工")
    radicals = trie.keys["a"].radicals
    session.digit("1")  # pending
    env = session.pick(4)
    assert env["edit_pending_digit"] == ""
    assert env["edit_mode"] == "strokes"
    assert env["edit_radical"] == radicals[3]
    # pick also re-selects while already in strokes mode
    env = session.pick(2)
    assert env["edit_radical"] == radicals[1]


def test_edit_message_opens_editor_atomically(session: Session):
    session.navigate("中")
    env = session.edit("h", 1)
    assert env["edit_mode"] == "radical"
    assert (env["highlight_key"], env["highlight_index"]) == ("h", 1)


def test_edit_message_validates(session: Session):
    session.navigate("中")
    env = session.edit("x", 1)  # letter mismatch at index 1 (h)
    assert env["edit_mode"] == ""
    env = session.edit("k", 99)
    assert env["edit_mode"] == ""


def test_ctrl_d_emits_clear_effect(session: Session):
    session.navigate("中")
    session.arrow(1)
    env = session.ctrl_d()
    assert env["edit_mode"] == ""
    eff = session.pending_effects[-1]
    assert eff["kind"] == "clear_override"
    assert eff["data"]["char"] == "中"
    assert eff["data"]["position"] == 0


def test_radical_stroke_counts_size_rows(session: Session, trie: WubiTrie):
    rad = trie.keys["k"].radicals[0]
    session.radical_stroke_counts = {rad: 7}
    _enter_edit(session)
    env = session.digit("1")
    assert len(env["edit_stroke_rows"]) == 7


def test_commands_track_state(session: Session):
    env = session.reset()
    assert ["a-y", "type"] in env["commands"]
    env = session.navigate("中")
    assert ["⌫", "undo"] in env["commands"]
    env = session.arrow(1)
    assert ["Enter", "edit"] in env["commands"]
    env = session.enter()
    assert ["0", "rule"] in env["commands"]
    env = session.digit("1")
    assert ["0-9,", "input"] in env["commands"]
