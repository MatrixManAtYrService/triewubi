"""Integration tests: full server + WebSocket client stack."""

from __future__ import annotations

import json

from websockets.sync.client import connect as ws_connect


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def send_keys(ws, keys: str) -> dict:
    """Send a sequence of keystrokes, return the last state envelope."""
    result = None
    for ch in keys:
        ws.send(ch)
        result = json.loads(ws.recv())
    return result


def resolve(ws, text: str) -> list[dict]:
    """Send resolve: and return the resolved list."""
    ws.send(f"resolve:{text}")
    resp = json.loads(ws.recv())
    return resp["resolved"]


def reset_session(tui_ws, viz_ws=None) -> None:
    """Reset the shared server session (state persists across tests)."""
    tui_ws.send("reset")
    json.loads(tui_ws.recv())
    if viz_ws is not None:
        json.loads(viz_ws.recv())  # consume the reset broadcast


# ---------------------------------------------------------------------------
# Tests: resolve maps both ways
# ---------------------------------------------------------------------------


def test_resolve_hanzi_to_code(ws_client):
    """Resolving a hanzi character returns its wubi code."""
    resolved = resolve(ws_client, "桕")
    assert len(resolved) == 1
    assert resolved[0]["char"] == "桕"
    assert resolved[0]["code"] == "seg"


def test_resolve_code_to_hanzi(ws_client):
    """Resolving a wubi code string returns the matching character."""
    resolved = resolve(ws_client, "seg1")
    assert len(resolved) == 1
    assert resolved[0]["char"] == "桕"


def test_resolve_roundtrip(ws_client):
    """hanzi → code → hanzi produces the same character."""
    resolved_hanzi = resolve(ws_client, "桕")
    code = resolved_hanzi[0]["code"]
    # First candidate of the code should be the same character
    resolved_code = resolve(ws_client, f"{code}1")
    assert resolved_code[0]["char"] == "桕"


def test_resolve_code_digit_selects_different_candidate(ws_client):
    """seg1 and seg2 should resolve to different characters."""
    r1 = resolve(ws_client, "seg1")
    r2 = resolve(ws_client, "seg2")
    assert r1[0]["char"] != r2[0]["char"]
    assert r1[0]["code"] == r2[0]["code"] == "seg"


# ---------------------------------------------------------------------------
# Tests: viz broadcast
# ---------------------------------------------------------------------------


def test_commit_broadcasts_to_viz(server, ws_url):
    """Committing a character with graphics data broadcasts to viz clients."""
    client_ws = ws_connect(ws_url)
    reset_session(client_ws)
    expected = resolve(client_ws, "ai1")[0]["char"]  # 东

    # Connect a viz client after the reset so the replayed initial
    # state is the 25-key overview
    viz_url = ws_url.replace("/ws", "/ws/viz")
    viz_ws = ws_connect(viz_url)
    initial = json.loads(viz_ws.recv())
    assert initial["type"] == "intermediate"

    # Type the code, then commit the first candidate with space
    send_keys(client_ws, "ai")
    json.loads(viz_ws.recv())  # intermediate broadcast for "a"
    json.loads(viz_ws.recv())  # intermediate broadcast for "ai"
    client_ws.send("space")
    env = json.loads(client_ws.recv())
    assert [c["char"] for c in env["committed"]] == [expected]

    # Viz client should receive the committed broadcast
    viz_msg = json.loads(viz_ws.recv())
    assert len(viz_msg["characters"]) == 1
    assert viz_msg["characters"][0]["char"] == expected
    assert len(viz_msg["characters"][0]["strokes"]) > 0

    client_ws.close()
    viz_ws.close()


# ---------------------------------------------------------------------------
# Tests: browser navigate replaces TUI state
# ---------------------------------------------------------------------------


def test_navigate_intermediate_replaces_state(server, ws_url):
    """Browser navigating to intermediate code replaces TUI state entirely.

    After TUI commits a char, navigating to an intermediate code should
    clear committed state and set the code — not append to existing state.
    Next keystroke should append to the navigated code, not stale buffer.
    """
    viz_url = ws_url.replace("/ws", "/ws/viz")
    viz_ws = ws_connect(viz_url)
    json.loads(viz_ws.recv())  # consume initial state

    tui_ws = ws_connect(ws_url)
    reset_session(tui_ws, viz_ws)

    # TUI navigates to a committed character (东)
    tui_ws.send("navigate:东")
    json.loads(tui_ws.recv())  # consume navigate response
    viz_broadcast = json.loads(viz_ws.recv())  # consume viz broadcast
    epoch = viz_broadcast.get("epoch", 0)

    # Browser navigates to intermediate code "ab" (include epoch)
    viz_ws.send(f"navigate:{epoch}:ab")
    # TUI should receive a state push with code="ab" and trie state
    nav_msg = json.loads(tui_ws.recv())
    assert nav_msg["type"] == "state"
    state = nav_msg["state"]
    assert state["code"] == "ab"
    assert state["committed"] == []
    assert state["trie"]["input"] == "ab"

    # Next keystroke from TUI should append to "ab" → "abc"
    tui_ws.send("c")
    resp = json.loads(tui_ws.recv())
    assert resp["trie"]["input"] == "abc"

    tui_ws.close()
    viz_ws.close()


def test_navigate_committed_clears_buffer(server, ws_url):
    """Browser navigating to a committed char clears the server buffer.

    After the TUI has intermediate code, navigating to a committed char
    should clear the server buffer so the next keystroke starts fresh.
    """
    viz_url = ws_url.replace("/ws", "/ws/viz")
    viz_ws = ws_connect(viz_url)
    json.loads(viz_ws.recv())  # consume initial state

    tui_ws = ws_connect(ws_url)
    reset_session(tui_ws, viz_ws)

    # TUI types "ab" to get intermediate state
    tui_ws.send("a")
    json.loads(tui_ws.recv())
    json.loads(viz_ws.recv())  # consume viz intermediate broadcast
    tui_ws.send("b")
    json.loads(tui_ws.recv())
    viz_broadcast = json.loads(viz_ws.recv())  # consume viz intermediate broadcast
    epoch = viz_broadcast.get("epoch", 0)

    # Browser navigates to committed character 是 (include epoch)
    viz_ws.send(f"navigate:{epoch}:是")
    # TUI receives a state push with the resolved char and empty code
    nav_msg = json.loads(tui_ws.recv())
    json.loads(viz_ws.recv())  # consume viz broadcast for committed
    assert nav_msg["type"] == "state"
    state = nav_msg["state"]
    assert len(state["committed"]) >= 1
    assert state["committed"][0]["char"] == "是"
    assert state["code"] == ""

    # Input is locked while a committed char is shown (only backspace
    # decomposes) — a letter keystroke must not start a new code
    tui_ws.send("a")
    resp = json.loads(tui_ws.recv())
    assert resp["trie"]["input"] == ""
    assert resp["committed"][0]["char"] == "是"

    # Backspace decomposes back to an editable code, then keys append
    tui_ws.send("backspace")
    resp = json.loads(tui_ws.recv())
    assert resp["committed"] == []

    tui_ws.close()
    viz_ws.close()


def test_navigate_empty_resets_to_root(server, ws_url):
    """Navigating to empty path resets both TUI and server to root."""
    viz_url = ws_url.replace("/ws", "/ws/viz")
    viz_ws = ws_connect(viz_url)
    json.loads(viz_ws.recv())  # consume initial state

    tui_ws = ws_connect(ws_url)
    reset_session(tui_ws, viz_ws)

    # TUI types some keys
    tui_ws.send("a")
    json.loads(tui_ws.recv())
    viz_broadcast = json.loads(viz_ws.recv())
    epoch = viz_broadcast.get("epoch", 0)

    # Browser navigates to empty path (include epoch)
    viz_ws.send(f"navigate:{epoch}:")
    # TUI receives a state push with everything cleared
    nav_msg = json.loads(tui_ws.recv())
    assert nav_msg["type"] == "state"
    assert nav_msg["state"]["committed"] == []
    assert nav_msg["state"]["code"] == ""

    # Next keystroke starts fresh from root
    tui_ws.send("a")
    resp = json.loads(tui_ws.recv())
    assert resp["trie"]["input"] == "a"

    tui_ws.close()
    viz_ws.close()
def test_commit_missing_graphics_warns(server, ws_url, capture_structlog):
    """Committing a character without graphics data should log a warning."""
    client_ws = ws_connect(ws_url)
    reset_session(client_ws)
    # Navigate to a character that will never have graphics data —
    # trie.resolve falls back to a bare {char, code: ""} entry
    client_ws.send("navigate:\U0001f600")
    json.loads(client_ws.recv())
    client_ws.close()

    warnings = [r for r in capture_structlog if r.get("event") == "no_graphics_data"]
    # Warning fires from build_viz_payload and compute_match_diagnostics
    assert len(warnings) >= 1
    assert all(w["char"] == "\U0001f600" for w in warnings)


def test_commit_missing_graphics_empty_viz(server, ws_url):
    """Character without graphics data should produce an empty viz payload."""
    viz_url = ws_url.replace("/ws", "/ws/viz")
    viz_ws = ws_connect(viz_url)
    json.loads(viz_ws.recv())  # consume initial empty state

    client_ws = ws_connect(ws_url)
    reset_session(client_ws, viz_ws)
    # Navigate to a character that will never have graphics data
    client_ws.send("navigate:\U0001f600")
    json.loads(client_ws.recv())

    viz_msg = json.loads(viz_ws.recv())
    # No characters should be rendered (no graphics data)
    assert viz_msg["characters"] == []

    client_ws.close()
    viz_ws.close()
