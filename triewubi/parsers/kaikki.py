from __future__ import annotations

import json
from pathlib import Path

from triewubi.parsers.cedict import CedictEntry


def parse(path: Path) -> dict[str, CedictEntry]:
    """Parse kaikki.org Chinese Wiktionary JSONL into CedictEntry dicts.

    Keyed by simplified Chinese headword. Entries already in CC-CEDICT
    should be filtered out by the caller via dict merge order.
    """
    result: dict[str, CedictEntry] = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            obj = json.loads(line)
            word = obj.get("word", "")

            glosses: list[str] = []
            for sense in obj.get("senses", []):
                for g in sense.get("glosses", []):
                    if g and not g.startswith("Used in") and not g.startswith("See "):
                        glosses.append(g)
                        break

            if not glosses:
                continue

            # Extract pinyin from sounds
            pinyin = ""
            for sound in obj.get("sounds", []):
                py = sound.get("zh-pron", "") or sound.get("hanyu_pinyin", "")
                if py:
                    pinyin = py
                    break

            etymology_text = obj.get("etymology_text", "").strip()

            entry = CedictEntry(
                simplified=word,
                traditional=word,
                pinyin=pinyin,
                definitions=glosses[:5],
                etymology_text=etymology_text,
            )

            # Use simplified form from forms if available
            for form in obj.get("forms", []):
                tags = form.get("tags", [])
                if "Simplified" in tags or "simplified" in tags:
                    simp = form.get("form", "")
                    if simp:
                        entry.simplified = simp
                        if simp not in result:
                            result[simp] = entry

            if word not in result:
                result[word] = entry

    return result
