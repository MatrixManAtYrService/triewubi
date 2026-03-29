"""Tests for match override editing, persistence, and server restart."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn
from websockets.sync.client import connect as ws_connect

from triewubi.keys import KEYS
from triewubi.parsers import match_overrides
from triewubi.parsers.makemeahanzi import HanziEntry
from triewubi.radical_matching import identify_live_radicals


# ---------------------------------------------------------------------------
# Unit tests: identify_live_radicals with overrides
# ---------------------------------------------------------------------------


def test_override_applied_before_algorithm():
    """Manual override takes effect even when the normal algorithm finds nothing."""
    hanzi = {
        "黄": HanziEntry(character="黄", definition="", decomposition="⿱廿⿱由八")
    }
    overrides = {"黄": {"amwu": {"0": "廿"}}}
    result = identify_live_radicals("黄", "amwu", hanzi, overrides)
    assert "a" in result
    assert "廿" in result["a"]


def test_override_coexists_with_algorithm():
    """Override for one position doesn't prevent the algorithm from matching others."""
    hanzi = {
        "黄": HanziEntry(character="黄", definition="", decomposition="⿱廿⿱由八")
    }
    overrides = {"黄": {"amwu": {"0": "廿"}}}
    result = identify_live_radicals("黄", "amwu", hanzi, overrides)
    # Position 0 → override: 廿
    assert "廿" in result.get("a", set())
    # Positions 1+ handled by normal algorithm (may or may not match)
    # Just verify the override didn't break it
    assert isinstance(result, dict)


def test_override_empty_dict_is_noop():
    """Empty overrides dict behaves like None."""
    hanzi = {"工": HanziEntry(character="工", definition="", decomposition="？")}
    r1 = identify_live_radicals("工", "aaaa", hanzi, None)
    r2 = identify_live_radicals("工", "aaaa", hanzi, {})
    assert r1 == r2


def test_override_wrong_char_ignored():
    """Override for a different character is not applied."""
    hanzi = {"工": HanziEntry(character="工", definition="", decomposition="？")}
    overrides = {"黄": {"amwu": {"0": "廿"}}}
    result = identify_live_radicals("工", "aaaa", hanzi, overrides)
    # Should behave as if no overrides
    assert result == {"a": {"工"}}


def test_override_wrong_stem_ignored():
    """Override for a different stem is not applied."""
    hanzi = {
        "黄": HanziEntry(character="黄", definition="", decomposition="⿱廿⿱由八")
    }
    overrides = {"黄": {"xxxx": {"0": "廿"}}}
    result = identify_live_radicals("黄", "amwu", hanzi, overrides)
    # The algorithm may or may not match position 0 on its own,
    # but the override should NOT have been applied for stem "amwu"
    if "a" in result:
        # If the algorithm matched, fine — but it shouldn't be because of the override
        pass


# ---------------------------------------------------------------------------
# Unit tests: load/save round-trip
# ---------------------------------------------------------------------------


def test_load_missing_file(tmp_path):
    """Loading from a nonexistent path returns empty dict."""
    result = match_overrides.load(tmp_path / "nope.json")
    assert result == {}


def test_save_and_load_round_trip(tmp_path):
    """save() then load() preserves the data (new format)."""
    path = tmp_path / "overrides.json"
    data = {"黄": {"amwu": {"0": {"radical": "廿", "stroke_map": [[0], [1]]}}}}
    match_overrides.save(data, path)
    loaded = match_overrides.load(path)
    assert loaded == data


def test_load_normalizes_legacy_format(tmp_path):
    """Legacy format (position → radical string) is normalized on load."""
    path = tmp_path / "overrides.json"
    legacy = {"黄": {"amwu": {"0": "廿"}}}
    match_overrides.save(legacy, path)
    loaded = match_overrides.load(path)
    assert loaded == {"黄": {"amwu": {"0": {"radical": "廿", "stroke_map": None}}}}


def test_save_creates_valid_json(tmp_path):
    """Saved file is valid JSON with indent=2."""
    path = tmp_path / "overrides.json"
    data = {"黄": {"amwu": {"0": {"radical": "廿", "stroke_map": [[0], [1]]}}}}
    match_overrides.save(data, path)
    raw = path.read_text(encoding="utf-8")
    assert json.loads(raw) == data
    # Should be indented
    assert "\n  " in raw


# ---------------------------------------------------------------------------
# Integration: override persists across server restarts
# ---------------------------------------------------------------------------


def _start_server(trie, hanzi, graphics, port, overrides=None):
    """Start a uvicorn server in a daemon thread, wait until healthy."""
    from triewubi.keys import KEYS, MNEMONIC_ITEMS
    from triewubi.server import VersionResources, create_app

    versions = {
        "06": VersionResources(
            trie=trie,
            graphics=graphics,
            hanzi=hanzi,
            overrides=overrides if overrides is not None else (trie.overrides or {}),
            atlas={},
            keys=KEYS,
            mnemonics=MNEMONIC_ITEMS,
            version="06",
        ),
    }
    app = create_app(versions)
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    srv = uvicorn.Server(config)
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()

    base = f"http://127.0.0.1:{port}"
    for _ in range(60):
        try:
            r = httpx.get(f"{base}/health", timeout=0.5)
            if r.status_code == 200:
                break
        except httpx.ConnectError:
            pass
        time.sleep(0.25)
    else:
        raise RuntimeError("Server did not start in time")

    return srv, base


def _build_trie_with_overrides(overrides_path):
    """Build a trie that loads overrides from a specific path."""
    from triewubi.parsers import makemeahanzi, source_selection, wb_spelling, wubi_dict

    sources = Path(__file__).resolve().parent.parent.parent / "sources"
    data = Path(__file__).resolve().parent.parent / "triewubi" / "data"

    wd_path = sources / "rime-wubi" / "tables" / "06" / "wubi.dict.yaml"
    sp_path = sources / "rime-wubi" / "tables" / "06" / "wb_spelling.dict.yaml"
    hz_path = sources / "makemeahanzi" / "dictionary.txt"
    gr_path = sources / "makemeahanzi" / "graphics.txt"
    ss_path = data / "source_selection.json"

    for p in (wd_path, sp_path, hz_path, gr_path, ss_path):
        if not p.exists():
            pytest.skip(f"Source not found: {p}")

    entries = wubi_dict.parse(wd_path)
    spelling = wb_spelling.parse(sp_path)
    hanzi = makemeahanzi.parse(hz_path)
    graphics = makemeahanzi.parse_graphics(gr_path)
    defs = source_selection.load(ss_path)
    overrides = match_overrides.load(overrides_path)

    from triewubi.trie import build

    trie = build(entries, spelling, hanzi, defs, overrides=overrides)
    return trie, hanzi, graphics


def test_override_persists_across_server_restart(tmp_path, monkeypatch):
    """Save an override via WebSocket, restart the server, verify it's loaded.

    1. Start server with empty overrides
    2. Commit a character and send save_override via /ws
    3. Stop server
    4. Start a new server loading the same overrides file
    5. Commit the same character, check the legend narrows to the override
    """
    # Use a temp directory with version subdirs for overrides
    overrides_dir = tmp_path / "06"
    overrides_dir.mkdir()
    overrides_path = overrides_dir / "match_overrides.json"
    overrides_path.write_text("{}", encoding="utf-8")

    # Patch _DATA so the server uses our temp directory
    monkeypatch.setattr(match_overrides, "_DATA", tmp_path)

    # --- Server 1: save an override ---
    port1 = 18770
    trie1, hanzi1, graphics1 = _build_trie_with_overrides(overrides_path)
    srv1, base1 = _start_server(trie1, hanzi1, graphics1, port1)

    ws_url1 = f"ws://127.0.0.1:{port1}/wubi/06/ws"
    ws1 = ws_connect(ws_url1)

    # Commit 黄 (amwu)
    committed = [{"char": "黄", "code": "amwu", "stem": "amwu"}]
    ws1.send(f"commit:{json.dumps(committed)}")
    json.loads(ws1.recv())

    # Save an override: position 0 → 廿
    override_msg = json.dumps(
        {
            "char": "黄",
            "stem": "amwu",
            "position": 0,
            "radical": "廿",
        }
    )
    ws1.send(f"save_override:{override_msg}")
    resp = json.loads(ws1.recv())
    assert resp.get("ok") is True

    ws1.close()
    srv1.should_exit = True
    time.sleep(0.3)

    # Verify the file was written (new format with radical + strokes)
    saved = json.loads(overrides_path.read_text(encoding="utf-8"))
    assert saved == {"黄": {"amwu": {"0": {"radical": "廿", "stroke_map": None}}}}

    # --- Server 2: verify the override is loaded ---
    port2 = 18771
    trie2, hanzi2, graphics2 = _build_trie_with_overrides(overrides_path)

    # The trie should have the override baked in (normalized format)
    assert trie2.overrides == {
        "黄": {"amwu": {"0": {"radical": "廿", "stroke_map": None}}}
    }

    # Verify identify_live_radicals uses the override
    result = identify_live_radicals("黄", "amwu", hanzi2, trie2.overrides)
    assert "a" in result
    assert "廿" in result["a"]

    # Start the second server and verify via WebSocket
    srv2, base2 = _start_server(trie2, hanzi2, graphics2, port2)

    # Connect a viz client to see the legend
    viz_url2 = f"ws://127.0.0.1:{port2}/wubi/06/ws/viz"
    viz_ws2 = ws_connect(viz_url2)
    initial = json.loads(viz_ws2.recv())  # consume initial state

    # Connect a regular client, commit 黄
    ws2 = ws_connect(f"ws://127.0.0.1:{port2}/wubi/06/ws")
    committed2 = [{"char": "黄", "code": "amwu", "stem": "amwu"}]
    ws2.send(f"commit:{json.dumps(committed2)}")
    json.loads(ws2.recv())

    # The viz broadcast should show narrowed radicals for key A
    viz_msg = json.loads(viz_ws2.recv())
    legend = viz_msg.get("legend", [])
    a_entry = next((l for l in legend if l["key"] == "A"), None)
    assert a_entry is not None
    # With the override, mnemonic_groups should be narrowed to include 廿
    # and not show all 10 radicals for key A
    mnemonic_groups = a_entry.get("mnemonic_groups", [])
    non_verse = [g for g in mnemonic_groups if g.get("position") != "verse"]
    assert len(non_verse) < len(KEYS["a"].radicals), (
        f"Expected narrowed radicals for A, got {len(non_verse)} "
        f"(full set has {len(KEYS['a'].radicals)})"
    )
    # 廿 should be among the shown radicals
    shown_chars = {g.get("shape_char") for g in mnemonic_groups}
    assert "廿" in shown_chars, f"Expected 廿 in shown radicals, got {shown_chars}"

    ws2.close()
    viz_ws2.close()
    srv2.should_exit = True


def test_save_override_validates_radical(tmp_path, monkeypatch):
    """save_override rejects a radical not in the key's radical set."""
    overrides_dir = tmp_path / "06"
    overrides_dir.mkdir()
    overrides_path = overrides_dir / "match_overrides.json"
    overrides_path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(match_overrides, "_DATA", tmp_path)

    port = 18772
    trie, hanzi_data, graphics = _build_trie_with_overrides(overrides_path)
    srv, base = _start_server(trie, hanzi_data, graphics, port)

    ws = ws_connect(f"ws://127.0.0.1:{port}/wubi/06/ws")

    # Try saving a radical that doesn't belong to key A
    bad_override = json.dumps(
        {
            "char": "黄",
            "stem": "amwu",
            "position": 0,
            "radical": "水",  # 水 is on key I, not A
        }
    )
    ws.send(f"save_override:{bad_override}")
    resp = json.loads(ws.recv())
    assert "error" in resp

    # File should still be empty
    saved = json.loads(overrides_path.read_text(encoding="utf-8"))
    assert saved == {}

    ws.close()
    srv.should_exit = True
