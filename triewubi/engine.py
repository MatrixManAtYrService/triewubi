"""Server-side browsing state machine.

Session owns the code buffer and committed characters — state that was
previously split between the TUI client (select/auto-commit/backspace
logic) and the server (code buffer). Both WebSocket endpoints route
browse messages here, so the browser can drive the full browse loop
with no TUI attached.

Pure and synchronous by design: no FastAPI, Textual, or pydantic
imports. State is plain dicts. This module is the seed for the Haxe
port that will compile to both Python (server/TUI) and JS (the static
read-only site), so keep its dependency surface to the trie and the
keys module.
"""

from __future__ import annotations

import re

from triewubi.keys import describe_input
from triewubi.trie import WubiTrie

# Branch display order — clockwise around the ring matching KEY_ANGLES.
# Single source of truth; client.py and models.py import from here.
BRANCH_ORDER = "yuiophjklmnbvcxgfdsaqwert"
_BRANCH_RANK = {ch: i for i, ch in enumerate(BRANCH_ORDER)}


class Session:
    """Shared browsing state for one Wubi version.

    Global by design: one session per server; concurrent editors run
    separate servers and reconcile through PRs. Highlight and override
    editing are session state too, so the TUI and browsers stay in
    lockstep (a stale highlight can survive on an abandoned version's
    session after a version switch — harmless, rendering is always
    envelope-driven on reattach).
    """

    def __init__(self, trie: WubiTrie) -> None:
        self.trie = trie
        self.code: str = ""
        self.committed: list[dict] = []
        self.last_input_meaning: dict | None = None
        # Bumped on every mutation of `committed`; the server keys its
        # expensive stroke-color/diagnostics enrichment cache on this.
        self.committed_rev: int = 0
        # Highlight: a key position in the committed legend, or a branch
        # key in the intermediate view.
        self.highlight_key: str | None = None
        self.highlight_index: int | None = None
        # Override editor: "", "radical", "rule", or "strokes"
        self.edit_mode: str = ""
        self.edit_radical: str | None = None
        self.edit_stroke_rows: list[str] = []
        self.edit_active_row: int = 0
        self.edit_pending_digit: str = ""
        # Injected by the server (needs graphics data): radical → stroke
        # count, used to size the strokes-mode input rows.
        self.radical_stroke_counts: dict[str, int] = {}
        # Persistence requests the engine cannot perform itself; the
        # server drains and executes these after each mutation.
        self.pending_effects: list[dict] = []

    @property
    def input_locked(self) -> bool:
        """Once a character is committed, only backspace is accepted."""
        return bool(self.committed) and not self.code

    def state(self) -> dict:
        if self.input_locked:
            # Committed view: no active code. Present an empty trie so
            # renderers show committed-view panes (e.g. related chars),
            # not the root branch map.
            trie_state: dict = {
                "input": "",
                "input_meaning": describe_input("", keys=self.trie.keys),
                "matches": [],
                "branches": {},
                "total_reachable": 0,
            }
        else:
            trie_state = self.trie.state(self.code)
        return {
            "code": self.code,
            "committed": list(self.committed),
            "input_meaning": self.last_input_meaning,
            "trie": trie_state,
            "highlight_key": self.highlight_key,
            "highlight_index": self.highlight_index,
            "edit_mode": self.edit_mode,
            "edit_radical": self.edit_radical,
            "edit_stroke_rows": list(self.edit_stroke_rows),
            "edit_active_row": self.edit_active_row,
            "edit_pending_digit": self.edit_pending_digit,
            "commands": self.commands(),
        }

    # -- browse mutators; each returns the full state envelope --
    # A browse mutation always drops highlight/edit state first: typing,
    # selecting, or navigating invalidates the position being edited.

    def key(self, ch: str) -> dict:
        if self.edit_mode:
            # Letters are not valid edit input — swallow, like the TUI's
            # override dispatch did
            return self.state()
        ch = ch.lower()
        if self.input_locked:
            return self.state()
        self._clear_highlight()
        self.last_input_meaning = None
        self.code += ch
        self._auto_commit(ch)
        return self.state()

    def backspace(self) -> dict:
        if self.edit_mode == "radical":
            if self.edit_pending_digit:
                self.edit_pending_digit = ""
            else:
                self._exit_edit()
            return self.state()
        if self.edit_mode == "rule":
            self.edit_mode = "radical"
            return self.state()
        if self.edit_mode == "strokes":
            cur_row = self.edit_stroke_rows[self.edit_active_row]
            if cur_row:
                self.edit_stroke_rows[self.edit_active_row] = cur_row[:-1]
            elif self.edit_active_row > 0:
                self.edit_active_row -= 1
            else:
                # On stroke 0 with empty input — back to radical selection
                self.edit_mode = "radical"
                self.edit_radical = None
                self.edit_stroke_rows = []
                self.edit_active_row = 0
            return self.state()
        # No edit mode: a highlight is cleared by the same keystroke that
        # performs the browse backspace (TUI behavior)
        self._clear_highlight()
        if self.code:
            self.code = self.code[:-1]
        elif self.committed:
            last = self.committed.pop()
            self.committed_rev += 1
            # If digit-selected, restore full code (undo the selection).
            # Otherwise restore code minus last letter (undo the keystroke).
            code = last.get("code", "")
            self.code = code if last.get("select_key") else code[:-1]
        return self.state()

    def digit(self, d: str) -> dict:
        """A digit keystroke — candidate select or edit-mode input."""
        if self.edit_mode == "radical":
            self._radical_digit(d)
            return self.state()
        if self.edit_mode == "rule":
            self._rule_digit(d)
            return self.state()
        if self.edit_mode == "strokes":
            self.edit_stroke_rows[self.edit_active_row] += d
            return self.state()
        return self.select(int(d) - 1, select_key=d)

    def zero(self) -> dict:
        """The 0 key: rule-mode entry / two-digit completion / stroke input."""
        if self.edit_mode == "radical":
            if self.edit_pending_digit:
                # e.g. "1" then "0" → select radical 10
                idx = int(self.edit_pending_digit + "0") - 1
                self.edit_pending_digit = ""
                radicals = self._edit_radicals()
                if idx < len(radicals):
                    self._select_radical(radicals[idx])
            else:
                # Enter rule selection sub-menu
                self.edit_mode = "rule"
        elif self.edit_mode == "strokes":
            self.edit_stroke_rows[self.edit_active_row] += "0"
        return self.state()

    def comma(self) -> dict:
        if self.edit_mode == "strokes":
            self.edit_stroke_rows[self.edit_active_row] += ","
        return self.state()

    def enter(self) -> dict:
        """Enter: edit-mode navigation, edit entry, or commit."""
        if self.edit_mode == "radical":
            if self.edit_pending_digit:
                # Confirm pending digit as single-digit selection
                idx = int(self.edit_pending_digit) - 1
                self.edit_pending_digit = ""
                radicals = self._edit_radicals()
                if idx < len(radicals):
                    self._select_radical(radicals[idx])
            return self.state()
        if self.edit_mode == "rule":
            return self.state()
        if self.edit_mode == "strokes":
            if self.edit_active_row < len(self.edit_stroke_rows) - 1:
                self.edit_active_row += 1
            else:
                self._save_override_effect()
            return self.state()
        if self.highlight_key is not None:
            if self.input_locked:
                # Committed view: open the override editor
                self.edit_mode = "radical"
                self.edit_radical = None
                self.edit_stroke_rows = []
                self.edit_active_row = 0
                self.edit_pending_digit = ""
                return self.state()
            # Intermediate view: commit the highlighted branch key
            key = self.highlight_key
            self._clear_highlight()
            return self.key(key)
        return self.space()

    def space(self) -> dict:
        if self.edit_mode:
            return self.state()
        self._clear_highlight()
        self._select(0)
        return self.state()

    def arrow(self, delta: int) -> dict:
        """Cycle the highlight (down/right = +1, up/left = -1)."""
        if self.edit_mode:
            return self.state()
        keys = self._highlightable_keys()
        if not keys:
            return self.state()
        if self.highlight_index is None or self.highlight_index >= len(keys):
            idx = 0 if delta > 0 else len(keys) - 1
        else:
            idx = (self.highlight_index + delta) % len(keys)
        self.highlight_index = idx
        self.highlight_key = keys[idx]
        return self.state()

    def set_highlight(self, key: str) -> dict:
        """Shift+letter: highlight a key (cycling repeat occurrences)."""
        if self.edit_mode:
            return self.state()
        key = key.lower()
        keys = self._highlightable_keys()
        if key not in keys:
            return self.state()
        if self.input_locked:
            # Committed view: same key cycles through its occurrences,
            # then clears on the pass after the last one
            occurrences = [i for i, k in enumerate(keys) if k == key]
            if self.highlight_key == key and self.highlight_index is not None:
                try:
                    cur_pos = occurrences.index(self.highlight_index)
                    next_pos = cur_pos + 1
                except ValueError:
                    next_pos = 0
                if next_pos >= len(occurrences):
                    self._clear_highlight()
                else:
                    self.highlight_index = occurrences[next_pos]
                    self.highlight_key = key
            else:
                self.highlight_key = key
                self.highlight_index = occurrences[0]
        else:
            # Branch preview — keys are unique, toggle on/off
            if self.highlight_key == key:
                self._clear_highlight()
            else:
                self.highlight_key = key
                self.highlight_index = keys.index(key)
        return self.state()

    def edit(self, key: str, index: int) -> dict:
        """Click-to-edit: highlight a legend position and open the editor.

        Atomic (one message) so another client's mutation cannot land
        between the highlight and the editor opening.
        """
        if not self.input_locked:
            return self.state()
        im = self.last_input_meaning or {}
        keys = im.get("keys", [])
        if index < 0 or index >= len(keys):
            return self.state()
        if keys[index].get("letter", "").lower() != key.lower():
            return self.state()
        self.highlight_key = key.lower()
        self.highlight_index = index
        self.edit_mode = "radical"
        self.edit_radical = None
        self.edit_stroke_rows = []
        self.edit_active_row = 0
        self.edit_pending_digit = ""
        return self.state()

    def pick(self, n: int) -> dict:
        """Click on radical badge n (1-based): select it directly.

        Valid in radical and strokes mode; bypasses two-digit buffering.
        """
        if self.edit_mode not in ("radical", "strokes"):
            return self.state()
        self.edit_pending_digit = ""
        radicals = self._edit_radicals()
        if 0 <= n - 1 < len(radicals):
            self._select_radical(radicals[n - 1])
        return self.state()

    def escape(self) -> dict:
        """Escape cascade: strokes/rule → radical → exit edit → clear highlight."""
        if self.edit_mode in ("strokes", "rule"):
            self.edit_mode = "radical"
            self.edit_stroke_rows = []
            self.edit_active_row = 0
        elif self.edit_mode == "radical":
            self._exit_edit()
        elif self.highlight_key is not None:
            self._clear_highlight()
        return self.state()

    def ctrl_d(self) -> dict:
        """Clear the override at the highlighted position (any edit state)."""
        if self.edit_mode or (self.highlight_key is not None and self.input_locked):
            self._clear_override_effect()
        return self.state()

    def select(self, index: int, select_key: str = "") -> dict:
        if self.edit_mode:
            return self.state()
        self._clear_highlight()
        self._select(index, select_key)
        return self.state()

    def commit_first(self) -> dict:
        return self.space()

    def reset(self) -> dict:
        self._clear_highlight()
        self._exit_edit()
        self.code = ""
        self.last_input_meaning = None
        if self.committed:
            self.committed = []
            self.committed_rev += 1
        return self.state()

    def navigate(self, path: str) -> dict:
        """Jump to a URL-style path: hanzi, wubi code, or empty (root).

        Navigation wins over an in-progress edit (browser char-link
        clicks must always work).
        """
        self._clear_highlight()
        self._exit_edit()
        self.last_input_meaning = None
        if not path:
            return self.reset()
        is_wubi_prefix = (
            path.isascii()
            and path.isalpha()
            and all("a" <= c <= "y" for c in path.lower())
        )
        node = self.trie.lookup(path.lower()) if is_wubi_prefix else None
        if node is not None and node.children:
            # Branches remain — show the intermediate view, don't commit
            if self.committed:
                self.committed = []
                self.committed_rev += 1
            self.code = path.lower()
        else:
            self.committed = self.trie.resolve(path)
            self.committed_rev += 1
            self.code = ""
            for item in self.committed:
                if item.get("input_meaning"):
                    self.last_input_meaning = item["input_meaning"]
        return self.state()

    # -- hotkey legend --

    def commands(self) -> list[list[str]]:
        """Available hotkeys for the current engine-owned state.

        Core keys only — each UI appends its local extras (the TUI adds
        ^R/^G/^W and its delete-mode entry; the browser renders this
        verbatim).
        """
        if self.edit_mode == "radical":
            return [
                ["0", "rule"], ["1-9", "select radical"],
                ["⌫", "back"], ["^D", "clear"], ["Esc", "back"],
            ]
        if self.edit_mode == "rule":
            return [["1-9", "select rule"], ["⌫", "back"], ["^D", "clear"]]
        if self.edit_mode == "strokes":
            enter_label = (
                "next" if self.edit_active_row < len(self.edit_stroke_rows) - 1
                else "save"
            )
            return [
                ["0-9,", "input"], ["Enter", enter_label],
                ["⌫", "back"], ["^D", "clear"],
            ]
        if self.input_locked:
            if self.highlight_key:
                cmds = [["Enter", "edit"], ["↑↓", "cycle"]]
                if self._override_at_highlight() is not None:
                    cmds.append(["^D", "clear"])
                cmds.append(["Esc", "clear"])
                return cmds
            return [["⌫", "undo"], ["⇧+key", "highlight"]]
        if self.code:
            if self.highlight_key:
                return [["Enter", "commit preview"], ["↑↓", "cycle"], ["Esc", "clear"]]
            return [
                ["a-y", "type"], ["1-9", "select"], ["⏎", "first"],
                ["⌫", "back"], ["⇧+key", "preview"],
            ]
        return [["a-y", "type"]]

    # -- internals --

    def _clear_highlight(self) -> None:
        self.highlight_key = None
        self.highlight_index = None
        self._exit_edit()

    def _exit_edit(self) -> None:
        self.edit_mode = ""
        self.edit_radical = None
        self.edit_stroke_rows = []
        self.edit_active_row = 0
        self.edit_pending_digit = ""

    def _highlightable_keys(self) -> list[str]:
        if self.input_locked:
            im = self.last_input_meaning or {}
            return [k.get("letter", "") for k in im.get("keys", [])]
        if not self.code:
            return []
        branches = self.trie.state(self.code)["branches"]
        return sorted(branches, key=lambda k: _BRANCH_RANK.get(k, 99))

    def _edit_radicals(self) -> list[str]:
        """Radical candidates for the highlighted key (full table)."""
        ki = self.trie.keys.get(self.highlight_key or "")
        return list(ki.radicals) if ki else []

    def _radical_digit(self, d: str) -> None:
        radicals = self._edit_radicals()
        if not radicals:
            return
        if self.edit_pending_digit:
            # Second digit: combine with pending for two-digit index
            idx = int(self.edit_pending_digit + d) - 1
            self.edit_pending_digit = ""
            if idx < len(radicals):
                self._select_radical(radicals[idx])
        elif len(radicals) >= 10:
            # 10+ candidates: first digit is pending
            self.edit_pending_digit = d
        else:
            idx = int(d) - 1
            if idx < len(radicals):
                self._select_radical(radicals[idx])

    def _rule_digit(self, d: str) -> None:
        from triewubi.models import MatchRule

        rules = list(MatchRule)
        idx = int(d) - 1
        if idx < len(rules):
            self.edit_radical = rules[idx].value
            self._save_override_effect()

    def _select_radical(self, rad: str) -> None:
        """Transition from radical selection to stroke mapping."""
        self.edit_radical = rad
        self.edit_mode = "strokes"
        n_strokes = max(self.radical_stroke_counts.get(rad, 4), 1)
        self.edit_stroke_rows = [""] * n_strokes
        self.edit_active_row = 0
        self.edit_pending_digit = ""

    def _walk_to_highlight(self) -> tuple[str, str, int] | None:
        """Map highlight_index to (char, stem, stem_position).

        Walks the committed items' stems, counting flat key positions.
        Note: intentionally mirrors the historical client walk; it can
        disagree with the legend's keys_per_char walk for phrases
        (pre-existing mismatch, documented not fixed).
        """
        hl_idx = self.highlight_index
        if hl_idx is None:
            return None
        im = self.last_input_meaning or {}
        if hl_idx >= len(im.get("keys", [])):
            return None
        pos = 0
        for cc in self.committed:
            cc_stem = cc.get("stem") or cc.get("code", "")
            for sp in range(len(cc_stem)):
                if pos == hl_idx:
                    return cc.get("char", ""), cc_stem, sp
                pos += 1
        return None

    def _override_at_highlight(self) -> dict | None:
        target = self._walk_to_highlight()
        if target is None or not self.trie.overrides:
            return None
        char, stem, sp = target
        return self.trie.overrides.get(char, {}).get(stem, {}).get(str(sp))

    def _save_override_effect(self) -> None:
        """Emit a save_override effect for the server to persist."""
        if self.highlight_key is None or not self.edit_radical:
            return
        # Parse per-row inputs (comma-delimited, 1-indexed)
        stroke_map: list[list[int]] | None = None
        rows = list(self.edit_stroke_rows)
        while rows and not rows[-1].strip():
            rows.pop()
        if rows:
            stroke_map = []
            for row_val in rows:
                nums = re.split(r"[,\s]+", row_val.strip())
                indices = sorted(
                    {int(n) - 1 for n in nums if n.isdigit() and int(n) >= 1}
                )
                stroke_map.append(indices)
        target = self._walk_to_highlight()
        if target is None:
            return
        char, stem, sp = target
        if not char or not stem:
            return
        self.pending_effects.append(
            {
                "kind": "save_override",
                "data": {
                    "char": char,
                    "stem": stem,
                    "position": sp,
                    "radical": self.edit_radical,
                    "stroke_map": stroke_map,
                },
            }
        )
        self._exit_edit()

    def _clear_override_effect(self) -> None:
        """Emit a clear_override effect for the server to persist."""
        target = self._walk_to_highlight()
        if target is None:
            return
        char, stem, sp = target
        if not char or not stem:
            return
        self.pending_effects.append(
            {
                "kind": "clear_override",
                "data": {"char": char, "stem": stem, "position": sp},
            }
        )
        self._exit_edit()

    def _select(self, index: int, select_key: str = "") -> None:
        st = self.trie.state(self.code)
        matches = st["matches"]
        if index >= len(matches):
            return
        m = matches[index]
        # Use stem for input meaning so key info matches stroke coloring
        effective_code = m.get("stem") or self.code
        # Prefer the trie's input_meaning when it was narrowed to the
        # matched character (single match with live_radicals)
        trie_im = st["input_meaning"]
        if len(matches) == 1 and any(
            k.get("live_radicals") is not None for k in trie_im.get("keys", [])
        ):
            input_meaning = trie_im
        else:
            input_meaning = describe_input(effective_code, keys=self.trie.keys)
        if select_key and len(matches) > 1:
            input_meaning["selection"] = {
                "select_key": select_key,
                "candidates": [cm["text"] for cm in matches[:9]],
                "selected_index": index,
            }
        self.last_input_meaning = input_meaning
        self.committed.append(
            {
                "char": m["text"],
                "code": self.code,
                "stem": m.get("stem", ""),
                "select_key": select_key,
                "pinyin": m.get("pinyin", []),
                "definition": m.get("definition", ""),
                "decomposition": m.get("decomposition", ""),
                "etymology": m.get("etymology"),
                "traditional": m.get("traditional"),
                "sources": m.get("sources", {}),
                "input_meaning": input_meaning,
            }
        )
        self.committed_rev += 1
        self.code = ""

    def _auto_commit(self, last_key: str) -> None:
        """Auto-commit when the code is fully determined or on dead-end."""
        st = self.trie.state(self.code)
        if st["matches"] and not st["branches"]:
            # Fully specified — no further branches, commit top candidate
            self._select(0)
        elif st["total_reachable"] == 0 and len(self.code) > 1:
            # Dead end — roll back last key, commit previous match,
            # then start a new code with the key that caused the dead end
            self.code = self.code[:-1]
            prev = self.trie.state(self.code)
            if prev["matches"]:
                self._select(0)
            self.code = last_key
            self._auto_commit(last_key)
