from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from triewubi.parsers.cedict import CedictEntry

PRIORITY_JSON = Path(__file__).resolve().parent.parent / "priority.json"

VALID_SOURCES = {"cedict", "kaikki", "handedict"}


@dataclass
class PriorityOverrides:
    """Parsed priority.json: source preferences and direct definition overrides."""

    prefer: dict[str, str] = field(default_factory=dict)
    define: dict[str, CedictEntry] = field(default_factory=dict)


def parse(path: Path = PRIORITY_JSON) -> PriorityOverrides:
    """Load priority overrides from priority.json.

    Format:
        {
          "prefer": {"一万": "handedict"},
          "define": {"一二三": "one two three; 1-2-3"}
        }

    "prefer" selects which source wins for a given entry.
    "define" provides a hand-written definition (highest priority).
    """
    if not path.exists():
        return PriorityOverrides()
    data = json.loads(path.read_text(encoding="utf-8"))
    result = PriorityOverrides()

    for text, source in data.get("prefer", {}).items():
        if source not in VALID_SOURCES:
            msg = f"priority.json: unknown source {source!r} for {text!r} (valid: {VALID_SOURCES})"
            raise ValueError(msg)
        result.prefer[text] = source

    for text, definition in data.get("define", {}).items():
        result.define[text] = CedictEntry(
            simplified=text,
            traditional=text,
            pinyin="",
            definitions=[definition],
        )

    return result
