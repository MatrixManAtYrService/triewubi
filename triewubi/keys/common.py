"""Shared types and constants for all Wubi versions."""

from __future__ import annotations

from dataclasses import dataclass


ZONE_NAMES = {
    1: ("横", "horizontal"),
    2: ("竖", "vertical"),
    3: ("撇", "left-falling"),
    4: ("点", "dot/press"),
    5: ("折", "turning/hook"),
}

# Structure types for the identification code (识别码).
# When a character has fewer radicals than code positions, the last
# position encodes structure_type × zone_of_last_stroke.
STRUCTURE_NAMES = {
    1: ("左右", "left-right", "⿰"),
    2: ("上下", "top-bottom", "⿱"),
    3: ("杂合", "enclosed/overlay", "⿴⿻"),
}


@dataclass(frozen=True, slots=True)
class KeyInfo:
    letter: str  # a-y
    zone: int  # 1-5
    position: int  # 1-5 within zone
    code: int  # two-digit: zone*10+position, e.g. 11 for G
    mnemonic_zh: str  # 王旁青头五一提
    radicals: list[str]  # individual radical descriptions


@dataclass(frozen=True, slots=True)
class MnemonicItem:
    zh: str  # Chinese mnemonic text ("王旁", "草头")
    en: str  # English label ("king & similar", "grass-top")
    shape: str  # Character to render as SVG
    position: str  # "full", "top", "bottom", "left", "right", "frame", "inside", "stroke", "verse", "extra"


def build_keys(
    key_data: list[tuple[str, int, int, str, list[str]]],
) -> dict[str, KeyInfo]:
    """Build a KEYS dict from version-specific KEY_DATA."""
    keys: dict[str, KeyInfo] = {}
    for letter, zone, pos, mnemonic, radicals in key_data:
        keys[letter] = KeyInfo(
            letter=letter,
            zone=zone,
            position=pos,
            code=zone * 10 + pos,
            mnemonic_zh=mnemonic,
            radicals=radicals,
        )
    return keys
