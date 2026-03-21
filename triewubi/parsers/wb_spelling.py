from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(slots=True)
class SpellingEntry:
    character: str
    components: list[str] = field(default_factory=list)
    wubi_code: str = ""
    pinyin: list[str] = field(default_factory=list)
    charset: str = ""


def parse(path: Path) -> dict[str, SpellingEntry]:
    result: dict[str, SpellingEntry] = {}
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
            parts = line.split("\t", 1)
            if len(parts) < 2:
                continue
            char = parts[0]
            raw = parts[1]

            # Strip surrounding brackets
            if raw.startswith("[") and raw.endswith("]"):
                raw = raw[1:-1]

            # Split on comma to get fields:
            # field 0: component glyphs (PUA codepoints separated by ※)
            # field 1: wubi code
            # field 2: pinyin (may be absent)
            # field -1: charset
            fields = raw.split(",")

            entry = SpellingEntry(character=char)

            # Field 0: components — strip outer ※ then split on inner ※
            comp_raw = fields[0].strip("※")
            if comp_raw:
                entry.components = [c for c in comp_raw.split("※") if c]

            # Field 1: wubi code
            if len(fields) > 1:
                entry.wubi_code = fields[1].strip("※")

            if len(fields) == 4:
                # pinyin present
                pinyin_raw = fields[2].strip("※")
                if pinyin_raw:
                    entry.pinyin = pinyin_raw.split("_")
                entry.charset = fields[3].strip("※")
            elif len(fields) == 3:
                # no pinyin
                entry.charset = fields[2].strip("※")

            result[char] = entry
    return result
