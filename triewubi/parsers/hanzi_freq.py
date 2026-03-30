"""Parse hanziDB.csv for character frequency ranks.

Source: https://github.com/Wikipedia-Hanzi-Database/hanziDB.csv
Format: CSV with columns: frequency_rank, character, pinyin, definition,
        radical, radical_code, stroke_count, hsk_level, general_standard_num
"""

from __future__ import annotations

import csv
import os
from pathlib import Path

_sources_env = os.environ.get("TRIEWUBI_SOURCES")
_sources = (
    Path(_sources_env)
    if _sources_env
    else Path(__file__).resolve().parent.parent.parent.parent / "sources"
)
HANZI_DB_CSV = _sources / "hanziDB.csv" / "hanzi_db.csv"


def parse(path: Path | None = None) -> dict[str, int]:
    """Return {character: frequency_rank} from hanziDB.csv.

    Lower rank = more frequent (1 = 的, 2 = 一, ...).
    """
    if path is None:
        path = HANZI_DB_CSV
    result: dict[str, int] = {}
    if not path.exists():
        return result
    with open(path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            char = row["character"]
            rank = int(row["frequency_rank"])
            if len(char) == 1:
                result[char] = rank
    return result
