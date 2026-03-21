"""Tests for the related characters feature."""

from __future__ import annotations

import json

import pytest

from triewubi.client import (
    _get_related,
    render_related,
)
from triewubi.models import CommittedChar, ScreenState


# ---------------------------------------------------------------------------
# Unit tests for render_related (no server needed)
# ---------------------------------------------------------------------------


def test_render_related_shows_variants():
    """render_related shows variant relationships for a committed char."""
    s = ScreenState(
        committed=[CommittedChar(char="㺃", code="qtak", stem="qtak")]
    )
    output = render_related(s)
    assert "狗" in output
    assert "common" in output


def test_render_related_shows_homophones():
    """render_related shows homophone relationships."""
    s = ScreenState(
        committed=[CommittedChar(char="狗", code="qtqk", stem="qtqk")]
    )
    output = render_related(s)
    assert "苟" in output


def test_render_related_empty_when_typing():
    """render_related returns empty when code is active (not committed view)."""
    s = ScreenState(
        committed=[CommittedChar(char="狗", code="qtqk", stem="qtqk")],
        code="a",
    )
    assert render_related(s) == ""


def test_render_related_empty_no_committed():
    """render_related returns empty when nothing committed."""
    s = ScreenState()
    assert render_related(s) == ""


def test_render_related_goto_mode_shows_hints():
    """In goto mode, numbers are highlighted as jump targets."""
    s = ScreenState(
        committed=[CommittedChar(char="㺃", code="qtak", stem="qtak")]
    )
    normal = render_related(s, goto_mode=False)
    goto = render_related(s, goto_mode=True)
    assert "^G goto" in normal
    assert "Type number to jump" in goto
    assert "[bold yellow]1[/]" in goto


# ---------------------------------------------------------------------------
# Related data integrity
# ---------------------------------------------------------------------------


def test_related_data_loads():
    """related.json loads and contains expected entries."""
    related = _get_related()
    assert len(related) > 0
    assert "㺃" in related
    assert "狗" in related


def test_related_data_variant_structure():
    """Variant entries point in both directions."""
    related = _get_related()
    # 㺃 should have more-popular-variant pointing to 狗
    rels_rare = related["㺃"]
    variant_targets = [r for r in rels_rare if r["type"] == "more-popular-variant"]
    assert any(r["char"] == "狗" for r in variant_targets), (
        f"㺃 should point to 狗 as more-popular-variant, got {variant_targets}"
    )
    # 狗 should have less-popular-variant pointing to 㺃
    rels_common = related["狗"]
    less_pop = [r for r in rels_common if r["type"] == "less-popular-variant"]
    assert any(r["char"] == "㺃" for r in less_pop), (
        f"狗 should point to 㺃 as less-popular-variant, got {less_pop}"
    )


def test_related_homophones_not_variants():
    """Different words with same pinyin are homophones, not variants."""
    related = _get_related()
    # 苟 and 狗 share pinyin gǒu but are different words
    rels = related.get("苟", [])
    for r in rels:
        if r["char"] == "狗":
            assert r["type"] == "homophone", (
                f"苟→狗 should be homophone, got {r['type']}"
            )
            break


# ---------------------------------------------------------------------------
# Integration: jump_to_related logic (exercises websocket resolve)
# ---------------------------------------------------------------------------


def test_jump_resolves_target(ws_client):
    """Resolving a related character's target works via websocket."""
    related = _get_related()
    rels = related.get("㺃", [])
    assert len(rels) > 0

    # Find the more-popular-variant (should be 狗)
    target = None
    for r in rels:
        if r["type"] == "more-popular-variant":
            target = r["char"]
            break
    assert target == "狗"

    # Resolve it via the server (same as _jump_to_related does)
    ws_client.send(f"resolve:{target}")
    resp = json.loads(ws_client.recv())
    resolved = resp["resolved"]
    assert len(resolved) == 1
    assert resolved[0]["char"] == "狗"
    assert resolved[0]["code"] == "qtqk"


# ---------------------------------------------------------------------------
# Goto mode: key handling logic
# ---------------------------------------------------------------------------


def test_goto_ctrl_g_key_is_standard():
    """ctrl+g is a standard terminal key that Textual can receive."""
    # ctrl+g = ASCII 7 (BEL). Verify Textual parses it correctly.
    from textual._xterm_parser import XTermParser

    parser = XTermParser()
    events = list(parser.feed("\x07"))  # ctrl+g = ASCII 7
    key_names = [e.key for e in events if hasattr(e, "key")]
    assert "ctrl+g" in key_names, f"Expected ctrl+g, got {key_names}"
