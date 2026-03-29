"""Shared test fixtures for triewubi."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Generator

import pytest
import uvicorn
from websockets.sync.client import connect as ws_connect

from triewubi.parsers import (
    makemeahanzi,
    source_selection,
    wb_spelling,
    wubi_dict,
)
from triewubi.trie import WubiTrie, build

SOURCES = Path(__file__).resolve().parent.parent.parent / "sources"
DATA = Path(__file__).resolve().parent.parent / "triewubi" / "data"

WUBI_DICT = SOURCES / "rime-wubi" / "tables" / "06" / "wubi.dict.yaml"
SPELLING_DICT = SOURCES / "rime-wubi" / "tables" / "06" / "wb_spelling.dict.yaml"
HANZI_DICT = SOURCES / "makemeahanzi" / "dictionary.txt"
GRAPHICS_DICT = SOURCES / "makemeahanzi" / "graphics.txt"
SOURCE_SELECTION = DATA / "source_selection.json"


# ---------------------------------------------------------------------------
# Data fixtures (session-scoped, shared across all test files)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def _definitions() -> dict:
    if not SOURCE_SELECTION.exists():
        pytest.skip(
            f"source_selection.json not found: {SOURCE_SELECTION}\n"
            "Run 'triewubi build-definitions' first."
        )
    return source_selection.load(SOURCE_SELECTION)


@pytest.fixture(scope="session")
def hanzi() -> dict:
    if not HANZI_DICT.exists():
        pytest.skip(f"Source not found: {HANZI_DICT}")
    return makemeahanzi.parse(HANZI_DICT)


@pytest.fixture(scope="session")
def graphics() -> dict:
    if not GRAPHICS_DICT.exists():
        pytest.skip(f"Source not found: {GRAPHICS_DICT}")
    return makemeahanzi.parse_graphics(GRAPHICS_DICT)


@pytest.fixture(scope="session")
def trie(_definitions) -> WubiTrie:
    if not WUBI_DICT.exists():
        pytest.skip(f"Source not found: {WUBI_DICT}")
    entries = wubi_dict.parse(WUBI_DICT)
    spelling = wb_spelling.parse(SPELLING_DICT) if SPELLING_DICT.exists() else {}
    hanzi_data = makemeahanzi.parse(HANZI_DICT) if HANZI_DICT.exists() else {}
    return build(entries, spelling, hanzi_data, _definitions)


# ---------------------------------------------------------------------------
# Server fixture (session-scoped, runs in daemon thread)
# ---------------------------------------------------------------------------

SERVER_PORT = 18765  # Use a non-default port to avoid conflicts


@pytest.fixture(scope="session")
def server(trie, hanzi, graphics) -> Generator[str, None, None]:
    """Start a triewubi server in a daemon thread, yield the base URL."""
    from triewubi.keys import KEYS, MNEMONIC_ITEMS
    from triewubi.parsers import match_overrides
    from triewubi.server import VersionResources, create_app

    versions = {
        "06": VersionResources(
            trie=trie,
            graphics=graphics,
            hanzi=hanzi,
            overrides=match_overrides.load(version="06"),
            atlas={},
            keys=KEYS,
            mnemonics=MNEMONIC_ITEMS,
            version="06",
        ),
    }
    app = create_app(versions)
    config = uvicorn.Config(app, host="127.0.0.1", port=SERVER_PORT, log_level="error")
    srv = uvicorn.Server(config)

    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()

    # Poll health endpoint until ready
    import httpx

    base = f"http://127.0.0.1:{SERVER_PORT}"
    for _ in range(60):
        try:
            r = httpx.get(f"{base}/health", timeout=0.5)
            if r.status_code == 200:
                break
        except httpx.ConnectError:
            pass
        time.sleep(0.25)
    else:
        pytest.fail("Server did not start in time")

    yield base

    srv.should_exit = True


@pytest.fixture
def ws_url(server) -> str:
    """WebSocket URL for the test server."""
    return f"ws://127.0.0.1:{SERVER_PORT}/wubi/06/ws"


@pytest.fixture
def ws_client(ws_url):
    """A connected WebSocket client. Closes automatically after the test."""
    ws = ws_connect(ws_url)
    yield ws
    ws.close()


# ---------------------------------------------------------------------------
# Log capture fixture
# ---------------------------------------------------------------------------


@pytest.fixture
def capture_structlog():
    """Capture structlog records emitted during a test.

    Returns a list of dicts. Each dict is the structured log event.
    """
    import structlog

    captured: list[dict] = []

    def capture_processor(logger, method_name, event_dict):
        captured.append({**event_dict, "level": method_name})
        raise structlog.DropEvent

    old_config = structlog.get_config()

    structlog.configure(
        processors=[capture_processor],
        wrapper_class=structlog.stdlib.BoundLogger,
        logger_factory=structlog.PrintLoggerFactory(),
    )

    yield captured

    # Restore previous config
    structlog.configure(**old_config)
