from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CedictEntry:
    simplified: str
    traditional: str
    pinyin: str
    definitions: list[str] = field(default_factory=list)
    definition_source: str = ""
    etymology_text: str = ""


def parse() -> dict[str, CedictEntry]:
    from pycccedict.cccedict import CcCedict

    cc = CcCedict()
    result: dict[str, CedictEntry] = {}
    for entry in cc.entries:
        ce = CedictEntry(
            simplified=entry["simplified"],
            traditional=entry["traditional"],
            pinyin=entry["pinyin"],
            definitions=entry["definitions"],
        )
        result[ce.simplified] = ce
        if ce.traditional != ce.simplified:
            result[ce.traditional] = ce
    return result
