from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True)
class WubiEntry:
    text: str
    code: str
    weight: int
    stem: str | None


def parse(path: Path) -> list[WubiEntry]:
    entries: list[WubiEntry] = []
    in_body = False
    with open(path, encoding="utf-8") as f:
        for line in f:
            if not in_body:
                if line.strip() == "...":
                    in_body = True
                continue
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) < 3:
                continue
            text = parts[0]
            code = parts[1]
            weight = int(parts[2])
            stem = parts[3] if len(parts) > 3 else None
            entries.append(WubiEntry(text=text, code=code, weight=weight, stem=stem))
    return entries
