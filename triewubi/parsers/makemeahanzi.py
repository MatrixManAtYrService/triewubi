from __future__ import annotations

import gzip
import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(slots=True)
class HanziEntry:
    character: str
    definition: str | None = None
    pinyin: list[str] = field(default_factory=list)
    decomposition: str = ""
    etymology: dict | None = None
    radical: str = ""
    matches: list[list[int] | None] = field(default_factory=list)


@dataclass(slots=True)
class GraphicsEntry:
    character: str
    strokes: list[str] = field(default_factory=list)
    medians: list[list[list[int]]] = field(default_factory=list)
    source: str = ""


def parse(path: Path) -> dict[str, HanziEntry]:
    result: dict[str, HanziEntry] = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            char = obj.get("character", "")
            if not char:
                continue
            result[char] = HanziEntry(
                character=char,
                definition=obj.get("definition"),
                pinyin=obj.get("pinyin", []),
                decomposition=obj.get("decomposition", ""),
                etymology=obj.get("etymology"),
                radical=obj.get("radical", ""),
                matches=obj.get("matches", []),
            )
    return result


def _open_jsonl(path: Path):
    """Open a .jsonl or .jsonl.gz file, returning a text-mode file object."""
    if path.suffix == ".gz" or (not path.exists() and path.with_suffix(".jsonl.gz").exists()):
        gz_path = path if path.suffix == ".gz" else path.with_suffix(".jsonl.gz")
        return gzip.open(gz_path, "rt", encoding="utf-8")
    return open(path, encoding="utf-8")


def parse_graphics(path: Path) -> dict[str, GraphicsEntry]:
    result: dict[str, GraphicsEntry] = {}
    with _open_jsonl(path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            char = obj.get("character", "")
            if not char:
                continue
            result[char] = GraphicsEntry(
                character=char,
                strokes=obj.get("strokes", []),
                medians=obj.get("medians", []),
                source=obj.get("source", ""),
            )
    return result
