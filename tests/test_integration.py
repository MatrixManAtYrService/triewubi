"""Integration tests: full server + WebSocket client stack."""

from __future__ import annotations

import json

from websockets.sync.client import connect as ws_connect


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def send_keys(ws, keys: str) -> dict:
    """Send a sequence of keystrokes, return the last server response."""
    result = None
    for ch in keys:
        if ch.isdigit():
            # Digits aren't sent as keystrokes — they're selection keys.
            # The caller should use resolve: or commit: instead.
            raise ValueError(f"Use resolve: for code strings with digits, got {ch!r}")
        ws.send(ch)
        result = json.loads(ws.recv())
    return result


def resolve(ws, text: str) -> list[dict]:
    """Send resolve: and return the resolved list."""
    ws.send(f"resolve:{text}")
    resp = json.loads(ws.recv())
    return resp["resolved"]


def commit(ws, committed: list[dict]) -> dict:
    """Send commit: and return the server response."""
    ws.send(f"commit:{json.dumps(committed)}")
    return json.loads(ws.recv())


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
    # Connect a viz client
    viz_url = ws_url.replace("/ws", "/ws/viz")
    viz_ws = ws_connect(viz_url)
    # Consume the initial state (overview with all 25 keys)
    initial = json.loads(viz_ws.recv())
    assert initial["type"] == "intermediate"

    # Connect a regular client and commit a character with known graphics (东)
    client_ws = ws_connect(ws_url)
    committed = [{"char": "东", "code": "ai", "stem": "ai"}]
    client_ws.send(f"commit:{json.dumps(committed)}")
    json.loads(client_ws.recv())  # consume client response

    # Viz client should receive the broadcast
    viz_msg = json.loads(viz_ws.recv())
    assert len(viz_msg["characters"]) == 1
    assert viz_msg["characters"][0]["char"] == "东"
    assert len(viz_msg["characters"][0]["strokes"]) > 0

    client_ws.close()
    viz_ws.close()


def test_commit_missing_graphics_warns(server, ws_url, capture_structlog):
    """Committing a character without graphics data should log a warning."""
    client_ws = ws_connect(ws_url)
    # 枂 (seg2) has no graphics data in makemeahanzi
    committed = [{"char": "枂", "code": "seg", "stem": "seg"}]
    client_ws.send(f"commit:{json.dumps(committed)}")
    json.loads(client_ws.recv())
    client_ws.close()

    warnings = [r for r in capture_structlog if r.get("event") == "no_graphics_data"]
    # Warning fires from build_viz_payload and compute_match_diagnostics
    assert len(warnings) >= 1
    assert all(w["char"] == "枂" for w in warnings)


def test_commit_missing_graphics_empty_viz(server, ws_url):
    """Character without graphics data should produce an empty viz payload."""
    viz_url = ws_url.replace("/ws", "/ws/viz")
    viz_ws = ws_connect(viz_url)
    json.loads(viz_ws.recv())  # consume initial empty state

    client_ws = ws_connect(ws_url)
    committed = [{"char": "枂", "code": "seg", "stem": "seg"}]
    client_ws.send(f"commit:{json.dumps(committed)}")
    json.loads(client_ws.recv())

    viz_msg = json.loads(viz_ws.recv())
    # No characters should be rendered (no graphics data)
    assert viz_msg["characters"] == []

    client_ws.close()
    viz_ws.close()
