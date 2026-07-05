"""Pydantic models defining the authoritative screen state.

Everything displayed in the UI and everything serialized on exit
derives from these types.
"""

from __future__ import annotations

import re
from enum import StrEnum

from pydantic import BaseModel, Field

from triewubi.keys import MNEMONIC_ITEMS, MnemonicItem


class MatchRule(StrEnum):
    """Sentinel values for override positions explained by a rule, not a stroke match."""

    ID_CODE = "__id_code__"
    SECONDARY_SHAPE_FILLER = "__secondary_shape_filler__"


RULE_SENTINELS: set[str] = set(MatchRule)

RULE_LABELS: dict[str, str] = {
    MatchRule.ID_CODE: "id code (识别码)",
    MatchRule.SECONDARY_SHAPE_FILLER: "L filler (末笔补码)",
}

# IDS operators: ⿰⿱⿲⿳⿴⿵⿶⿷⿸⿹⿺⿻
_IDS_AND_UNKNOWN = re.compile(r"^[⿰-⿻？]+$")


def useful_decomposition(d: str) -> str:
    """Return decomposition if it contains at least one real component.

    Filters out bare '？' (atomic) and operator+？-only strings like '⿰？？'
    (structure known but components unnamed). Keeps mixed cases like '⿰⿱？谷又'
    where some components are identified.
    """
    if not d or d == "？" or _IDS_AND_UNKNOWN.fullmatch(d):
        return ""
    return d


class KeyDetail(BaseModel):
    letter: str
    zone: int
    zone_name: str
    position: int
    code: int
    mnemonic: str
    radicals: list[str]
    position_in_code: int
    role: str
    live_radicals: list[str] | None = None
    is_id_code: bool = False
    id_code_label: str = ""
    rule: str = ""
    rule_label: str = ""


class SelectionDetail(BaseModel):
    select_key: str  # "1", "2", etc.
    candidates: list[str]  # all candidate texts at that node
    selected_index: int  # 0-based index of the selected candidate


class InputMeaning(BaseModel):
    keys: list[KeyDetail] = []
    narrative: list[str] = []
    selection: SelectionDetail | None = None


class TopEntry(BaseModel):
    text: str
    weight: int


class BranchTarget(BaseModel):
    text: str
    code: str
    stem: str = ""
    char_stems: dict[str, str] = {}


class BranchInfo(BaseModel):
    count: int
    top: list[TopEntry] = []
    key_info: KeyDetail | None = None
    live_radicals: list[str] | None = None
    targets: list[BranchTarget] | None = None


class CandidateMatch(BaseModel):
    text: str
    code: str
    weight: int
    stem: str | None = None
    pinyin: list[str] = []
    charset: str = ""
    definition: str | None = None
    decomposition: str = ""
    etymology: dict | None = None
    traditional: str | None = None
    sources: dict[str, str] = {}


class TrieState(BaseModel):
    input: str = ""
    input_meaning: InputMeaning = Field(default_factory=InputMeaning)
    matches: list[CandidateMatch] = []
    branches: dict[str, BranchInfo] = {}
    total_reachable: int = 0


class KeyMatchDiagnostic(BaseModel):
    key: str
    matched: bool
    tooltip: str = ""


class CommittedChar(BaseModel):
    char: str
    code: str
    stem: str = ""
    select_key: str = ""
    pinyin: list[str] = []
    definition: str = ""
    decomposition: str = ""
    etymology: dict | None = None
    traditional: str | None = None
    sources: dict[str, str] = {}
    stroke_colors: list[list[int] | None] | None = None
    stroke_annotations: list[list[dict] | None] | None = None
    match_diagnostics: list[KeyMatchDiagnostic] | None = None
    related: list[dict] = []


class ScreenState(BaseModel):
    committed: list[CommittedChar] = []
    code: str = ""
    trie: TrieState = Field(default_factory=TrieState)
    last_input_meaning: InputMeaning | None = None
    highlight_key: str | None = None
    highlight_index: int | None = None
    mnemonic_items: dict[str, list[MnemonicItem]] | None = Field(default=None, exclude=True)

    @property
    def output(self) -> str:
        return "".join(c.char for c in self.committed)

    def render_buffer(self) -> str:
        """Committed characters + partial code on three lines — for ctrl-c.

        Line 1: typed keys (code + selection key per char) and any partial code
        Line 2: stems (full wubi codes) and any partial code
        Line 3: hanzi characters and any partial code
        """
        typed = "".join(c.code + c.select_key for c in self.committed) + self.code
        stems = (
            "".join(
                (c.stem or c.code)
                + (c.select_key if c.select_key and c.stem and c.stem == c.code else "")
                for c in self.committed
            )
            + self.code
        )
        hanzi = self.output + self.code
        if not typed and not hanzi:
            return ""
        return f"{typed}\n{stems}\n{hanzi}"

    def render_screen(self) -> str:
        """Human-readable text of everything on screen — for ctrl-q."""
        lines: list[str] = []

        # Input line
        text = self.output + self.code
        if text:
            lines.append(f"Input: {text}")
        lines.append("")

        # Committed characters
        if self.committed:
            for c in self.committed:
                decomp = useful_decomposition(c.decomposition)
                parts = [c.char, c.code + c.select_key]
                if decomp:
                    parts.append(decomp)
                lines.append("  ".join(parts))
                if c.definition:
                    lines.append(f"  {c.definition}")
            lines.append("")

        # Input meaning
        meaning = self.trie.input_meaning
        if not meaning.keys and self.last_input_meaning:
            meaning = self.last_input_meaning
        if meaning.keys:
            for k in meaning.keys:
                if k.is_id_code:
                    label = k.id_code_label or "id code"
                    lines.append(f"{k.letter.upper()} id code: {label}")
                else:
                    rads = (
                        k.live_radicals if k.live_radicals is not None else k.radicals
                    )
                    radicals = " ".join(rads)
                    lines.append(f"{k.letter.upper()} {k.zone_name} {radicals}")
            if meaning.selection:
                sel = meaning.selection
                parts = []
                for i, c in enumerate(sel.candidates):
                    if i == sel.selected_index:
                        parts.append(c)
                    else:
                        parts.append(f"({c})")
                lines.append(f"{sel.select_key}. {' '.join(parts)}")
            lines.append("")

        # Candidates
        if self.trie.matches:
            lines.append("Candidates:")
            for i, m in enumerate(self.trie.matches[:9]):
                num = i + 1
                pinyin = ", ".join(m.pinyin) if m.pinyin else ""
                decomp = useful_decomposition(m.decomposition)
                parts = [f"  {num}. {m.text}"]
                if pinyin:
                    parts.append(pinyin)
                if decomp:
                    parts.append(decomp)
                lines.append("  ".join(parts))
                if m.definition:
                    lines.append(f"     {m.definition}")
                if m.etymology:
                    hint = m.etymology.get("hint", "")
                    etype = m.etymology.get("type", "")
                    if hint:
                        lines.append(f"     {etype}: {hint}")
            if len(self.trie.matches) > 9:
                lines.append(f"  ... and {len(self.trie.matches) - 9} more")
            lines.append("")

        # Branches — display order shared with the engine
        from triewubi.engine import BRANCH_ORDER

        _branch_rank = {ch: i for i, ch in enumerate(BRANCH_ORDER)}
        if self.trie.branches:
            lines.append("Next keys:")
            for key in sorted(
                self.trie.branches, key=lambda k: _branch_rank.get(k, 99)
            ):
                b = self.trie.branches[key]
                preview = " ".join(t.text for t in b.top[:3])
                marker = " >>>" if key == self.highlight_key else ""
                line = f"  {key.upper()}{marker}"
                if b.key_info:
                    if b.live_radicals is not None:
                        rad_str = " ".join(b.live_radicals[:5])
                    else:
                        rad_str = " ".join(b.key_info.radicals[:3])
                    line += f" {rad_str}"
                line += f" ({b.count}) {preview}"
                lines.append(line)
            lines.append("")

        # Preview detail
        if self.highlight_key and self.highlight_key in self.trie.branches:
            b = self.trie.branches[self.highlight_key]
            ki = b.key_info
            if ki:
                lines.append(f"Preview: {self.highlight_key.upper()}  {ki.mnemonic}")
                _mnemonics = self.mnemonic_items if self.mnemonic_items is not None else MNEMONIC_ITEMS
                items = _mnemonics.get(self.highlight_key, []) if _mnemonics else []
                for item in items:
                    if item.position == "verse":
                        continue
                    lines.append(f"  {item.shape} {item.zh}  {item.en}")
            lines.append(
                f"  {b.count} reachable: {' '.join(t.text for t in b.top[:5])}"
            )
            lines.append("")

        lines.append(f"{self.trie.total_reachable} entries reachable")
        return "\n".join(lines)
