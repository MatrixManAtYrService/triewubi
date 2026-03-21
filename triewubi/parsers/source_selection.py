"""Load pre-resolved definitions from source_selection.json."""

from __future__ import annotations

import json
from pathlib import Path

from triewubi.parsers.cedict import CedictEntry

SOURCE_SELECTION_JSON = (
    Path(__file__).resolve().parent.parent / "data" / "source_selection.json"
)


def load(path: Path = SOURCE_SELECTION_JSON) -> dict[str, CedictEntry]:
    """Load pre-resolved definitions from source_selection.json.

    Returns a dict keyed by text (simplified Chinese) with CedictEntry values,
    ready to pass directly to trie.build().
    """
    data = json.loads(path.read_text(encoding="utf-8"))
    result: dict[str, CedictEntry] = {}

    for text, entry in data.get("entries", {}).items():
        result[text] = CedictEntry(
            simplified=entry.get("simplified", text),
            traditional=entry.get("traditional", text),
            pinyin=entry.get("pinyin", ""),
            definitions=entry.get("definitions", []),
            definition_source=entry.get("source", ""),
            etymology_text=entry.get("etymology_text", ""),
        )

    # Manual definitions override everything
    for text, definition in data.get("define", {}).items():
        result[text] = CedictEntry(
            simplified=text,
            traditional=text,
            pinyin="",
            definitions=[definition],
            definition_source="manual",
        )

    return result
