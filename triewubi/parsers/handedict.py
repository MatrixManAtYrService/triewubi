from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

from triewubi.parsers.cedict import CedictEntry

_EN_RE = re.compile(r"English \(machine transl\.\):\s*\t(.+?)\t")


def parse(path: Path) -> dict[str, CedictEntry]:
    """Parse HanDeDict English machine-translation tab.zip into CedictEntry dicts.

    Expects the zip to contain a .tab file with pipe-separated headwords
    and HTML content containing "English (machine transl.): ..." sections.
    """
    result: dict[str, CedictEntry] = {}

    with zipfile.ZipFile(path) as zf:
        for name in zf.namelist():
            if not name.endswith(".tab"):
                continue
            with zf.open(name) as f:
                for raw in io.TextIOWrapper(f, "utf-8"):
                    line = raw.strip()
                    if not line or line.startswith("#"):
                        continue

                    fields = line.split("\t")
                    headword = fields[0]

                    # Skip metadata lines
                    if (
                        headword.startswith("About")
                        or headword.startswith("Licence")
                        or headword.startswith("License")
                    ):
                        continue

                    # First pipe-separated segment is simplified Chinese
                    simplified = headword.split("|")[0]

                    m = _EN_RE.search(line)
                    if not m:
                        continue

                    definition = m.group(1).strip()
                    if not definition:
                        continue

                    if simplified not in result:
                        result[simplified] = CedictEntry(
                            simplified=simplified,
                            traditional=simplified,
                            pinyin="",
                            definitions=[definition],
                        )

    return result
