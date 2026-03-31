from __future__ import annotations

import json
import re
from enum import Enum

from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.widgets import Footer, Header, Static
from websockets.sync.client import connect as ws_connect

from triewubi.keys import MNEMONIC_ITEMS, describe_input

# Lazy-loaded related character data
_related_data: dict[str, list[dict]] | None = None


def _get_related() -> dict[str, list[dict]]:
    global _related_data
    if _related_data is None:
        import json
        from pathlib import Path

        path = Path(__file__).parent / "data" / "related.json"
        if path.exists():
            with open(path, encoding="utf-8") as f:
                _related_data = json.load(f)
        else:
            _related_data = {}
    return _related_data

# Branch display order — clockwise around the ring matching KEY_ANGLES
_BRANCH_ORDER = "yuiophjklmnbvcxgfdsaqwert"
_BRANCH_RANK = {ch: i for i, ch in enumerate(_BRANCH_ORDER)}
from triewubi.models import (
    CommittedChar,
    InputMeaning,
    KeyMatchDiagnostic,
    ScreenState,
    SelectionDetail,
    TrieState,
    useful_decomposition,
)


import triewubi.logging  # noqa: F401 — ensure structlog is silenced by default

import structlog

log = structlog.get_logger()


class ExitMode(Enum):
    BUFFER = "buffer"
    SCREEN = "screen"
    JSON = "json"


class InputLine(Static):
    pass


class InputMeaningWidget(Static):
    pass


class CandidateList(Static):
    pass


class BranchMap(Static):
    pass


def render_input_line(s: ScreenState) -> str:
    parts: list[str] = []
    if s.output:
        parts.append(f"[green]{s.output}[/]")
    if s.code:
        parts.append(f"[bold cyan]{s.code}[/]")
    parts.append("[dim]▌[/]")
    return "".join(parts)


def _render_char_info(c: CommittedChar) -> str:
    """Render definition/pinyin/etymology for a committed character."""
    parts: list[str] = []
    header = f"[bold]{c.char}[/]"
    if c.pinyin:
        header += f"  [cyan]{', '.join(c.pinyin)}[/]"
    decomp = useful_decomposition(c.decomposition)
    if decomp:
        header += f"  [magenta]{decomp}[/]"
    if c.traditional and c.traditional != c.char:
        header += f"  [dim]trad.[/] {c.traditional}"
    parts.append(header)
    if c.definition:
        parts.append(f"[dim]{c.definition}[/]")
    if c.etymology:
        hint = c.etymology.get("hint", "")
        etype = c.etymology.get("type", "")
        if hint:
            parts.append(f"[dim italic]{etype}: {hint}[/]")
    return "\n".join(parts)


def render_input_meaning(s: ScreenState) -> str:
    meaning = s.trie.input_meaning
    if not meaning.keys and s.last_input_meaning and s.code:
        meaning = s.last_input_meaning
    # After commit (no code), show last_input_meaning if available
    if not meaning.keys and s.last_input_meaning and not s.code:
        meaning = s.last_input_meaning
    if not meaning.keys:
        return ""
    hl_idx = s.highlight_index
    parts: list[str] = []

    # In committed view, show character info above the key breakdown
    if not s.code and s.committed:
        for c in s.committed:
            parts.append(_render_char_info(c))
        parts.append("")  # blank line separator

    for ki, k in enumerate(meaning.keys):
        highlighted = hl_idx is not None and ki == hl_idx
        dimmed = hl_idx is not None and ki != hl_idx
        if k.is_id_code:
            label = k.id_code_label or "id code"
            line = f"[bold yellow]{k.letter.upper()}[/] [dim]id code: {label}[/]"
        else:
            # Prefer live_radicals (narrowed to matched) over full list
            rads = k.live_radicals if k.live_radicals is not None else k.radicals
            radicals = " ".join(rads)
            line = (
                f"[bold yellow]{k.letter.upper()}[/] {k.zone_name} [dim]{radicals}[/]"
            )
        if highlighted:
            line = f"[on #333366]{line}[/]"
        elif dimmed:
            line = f"[dim]{line}[/]"
        parts.append(line)
    if meaning.selection:
        sel = meaning.selection
        cands: list[str] = []
        for i, c in enumerate(sel.candidates):
            if i == sel.selected_index:
                cands.append(f"[bold]{c}[/]")
            else:
                cands.append(f"[dim]{c}[/]")
        parts.append(f"[bold yellow]{sel.select_key}.[/] {' '.join(cands)}")
    return "\n".join(parts)


def render_candidates(
    s: ScreenState,
    override_mode: str = "",
    override_radical: str | None = None,
    override_stroke_map: list[str] | None = None,
    override_active_row: int = 0,
    override_pending_digit: str = "",
    keys: "dict[str, KeyInfo] | None" = None,
) -> str:
    if not s.code:
        # Legend highlight: show radical candidates for the highlighted key
        if s.highlight_key and s.committed:
            return _render_legend_highlight_detail(
                s,
                override_mode,
                override_radical,
                override_stroke_map or [],
                override_active_row,
                override_pending_digit,
                keys=keys,
            )
        # Show last committed item's definition when idle
        if s.committed and s.committed[-1].definition:
            last = s.committed[-1]
            decomp = useful_decomposition(last.decomposition)
            info = f"[bold]{last.char}[/]"
            if decomp:
                info += f"  [magenta]{decomp}[/]"
            info += f"\n[dim]{last.definition}[/]"
            return info
        return "[dim]Type a-y to begin...[/]"
    matches = s.trie.matches
    if not matches:
        return f"No matches for [bold]'{s.code}'[/]"
    lines: list[str] = ["[bold]Candidates:[/]\n"]
    for i, m in enumerate(matches[:9]):
        num = i + 1
        pinyin = ", ".join(m.pinyin) if m.pinyin else ""
        charset = m.charset
        decomp = useful_decomposition(m.decomposition)
        etym = m.etymology
        rare = f" [dim]\\[{charset}][/]" if charset and charset != "GB2312" else ""

        line = f"[yellow]{num}.[/] [bold]{m.text}[/]"
        if pinyin:
            line += f"  [cyan]{pinyin}[/]"
        if decomp:
            line += f"  [magenta]{decomp}[/]"
        line += rare
        if m.definition:
            line += f"\n   [dim]{m.definition}[/]"
        if etym:
            hint = etym.get("hint", "")
            etype = etym.get("type", "")
            if hint:
                line += f"\n   [dim italic]{etype}: {hint}[/]"
        lines.append(line)
    if len(matches) > 9:
        lines.append(f"\n[dim]... and {len(matches) - 9} more[/]")
    return "\n".join(lines)


def _render_legend_highlight_detail(
    s: ScreenState,
    override_mode: str = "",
    override_radical: str | None = None,
    override_stroke_map: list[str] | None = None,
    override_active_row: int = 0,
    override_pending_digit: str = "",
    keys: "dict[str, KeyInfo] | None" = None,
) -> str:
    """Show radical candidates for the legend-highlighted key."""
    from triewubi.keys import KEYS

    _keys = keys if keys is not None else KEYS
    hl = s.highlight_key
    hl_idx = s.highlight_index
    ki = _keys.get(hl)
    if not ki:
        return ""

    # Find which committed character this key maps to
    meaning = s.last_input_meaning
    if not meaning or not meaning.keys:
        return ""

    # Use highlight_index to find the exact key entry (handles duplicate keys)
    if hl_idx is not None and hl_idx < len(meaning.keys):
        target = meaning.keys[hl_idx]
    else:
        return ""

    rads = target.live_radicals if target.live_radicals is not None else target.radicals
    is_narrowed = target.live_radicals is not None and len(target.live_radicals) < len(
        ki.radicals
    )

    lines: list[str] = []
    lines.append(f"[bold yellow]{hl.upper()}[/] {target.zone_name}")
    if is_narrowed:
        lines.append(f"  matched: [bold]{' '.join(rads)}[/]")
    else:
        lines.append(f"  [dim]unmatched — showing all {len(ki.radicals)} radicals[/]")
        lines.append(f"  {' '.join(ki.radicals)}")

    # Check for existing override
    has_existing = False
    if hl_idx is not None:
        pos = 0
        for cc in s.committed:
            cc_stem = cc.stem or cc.code
            for sp in range(len(cc_stem)):
                if pos == hl_idx:
                    from triewubi.parsers import match_overrides as _mo_mod

                    existing = _mo_mod.load().get(cc.char, {}).get(cc_stem, {}).get(
                        str(sp)
                    )
                    has_existing = existing is not None
                    break
                pos += 1

    if override_mode == "rule":
        from triewubi.models import MatchRule, RULE_LABELS

        lines.append("")
        lines.append("[bold]Select rule:[/]")
        for i, rule in enumerate(MatchRule):
            lines.append(f"  [bold]{i + 1}[/]. {RULE_LABELS.get(rule, rule)}")
        hint = "[dim]Type number · Backspace to go back"
        if has_existing:
            hint += " · Ctrl-D clear override"
        lines.append(hint + "[/]")
    elif override_mode == "radical":
        lines.append("")
        lines.append("[bold]Select radical by number:[/]")
        lines.append("  [bold]0[/]. [dim]rule/code[/]")
        pending_idx = int(override_pending_digit) - 1 if override_pending_digit else -1
        for i, rad in enumerate(ki.radicals):
            num = i + 1
            if i == pending_idx:
                lines.append(f"  [bold reverse]{num}[/]. {rad} [dim]…[/]")
            else:
                lines.append(f"  [bold]{num}[/]. {rad}")
        hint = "[dim]Type number · Backspace to cancel"
        if has_existing:
            hint += " · Ctrl-D clear override"
        lines.append(hint + "[/]")
    elif override_mode == "strokes":
        stroke_map = override_stroke_map or []
        total = len(stroke_map)
        lines.append("")
        lines.append(f"[bold]Radical:[/] {override_radical}")
        for i, row_val in enumerate(stroke_map):
            marker = "▸" if i == override_active_row else " "
            cursor = "▌" if i == override_active_row else ""
            lines.append(f"  {marker} stroke {i + 1}: {row_val}{cursor}")
        if override_active_row < total - 1:
            prompt = "Enter for next"
        else:
            prompt = "Enter to save"
        hint = f"[dim]comma-delimited char strokes · {prompt} · Backspace back"
        if has_existing:
            hint += " · Ctrl-D clear"
        lines.append(hint + "[/]")
    else:
        lines.append("")
        hints = ["Shift+letter to highlight", "Enter to edit", "Esc to clear"]
        if has_existing:
            hints.append("Ctrl-D clear override")
        lines.append(f"[dim]{' · '.join(hints)}[/]")
    return "\n".join(lines)


def _render_delete_mode(items: list[dict]) -> str:
    """Numbered list of deletable overrides."""
    if not items:
        return "[dim]No overrides to delete.[/]"
    lines: list[str] = ["[bold]Delete which override?[/] [dim](Esc to cancel)[/]\n"]
    current_char = ""
    for item in items:
        if item["char"] != current_char:
            current_char = item["char"]
            lines.append(f"[bold]{current_char}:[/]")
        num = item["num"]
        label = item["label"]
        lines.append(f"  [bold yellow]{num}[/]. {label}")
    return "\n".join(lines)


def _render_replace_mode(items: list[dict]) -> str:
    """Numbered list of editable fields."""
    if not items:
        return "[dim]No fields to edit.[/]"
    lines: list[str] = ["[bold]Edit which field?[/] [dim](Esc to cancel)[/]\n"]
    current_char = ""
    for item in items:
        if item["char"] != current_char:
            current_char = item["char"]
            lines.append(f"[bold]{current_char}:[/]")
        num = item["num"]
        label = item["label"]
        lines.append(f"  [bold yellow]{num}[/]. {label}")
    return "\n".join(lines)


def _render_text_input(field: str, char: str, buffer: str) -> str:
    """Text editing UI for definition/etymology."""
    label = "definition" if field == "definition" else "etymology"
    lines: list[str] = [
        f"[bold]New {label} for {char}:[/]",
        f"> {buffer}[dim]▌[/]",
        "",
        "[dim]Enter save · Esc cancel[/]",
    ]
    return "\n".join(lines)


def render_branches(s: ScreenState) -> str:
    branches = s.trie.branches
    if not branches:
        if s.code:
            return "[dim]No further branches[/]"
        return ""
    lines: list[str] = ["[bold]Next keys:[/]\n"]
    for key in sorted(branches, key=lambda k: _BRANCH_RANK.get(k, 99)):
        b = branches[key]
        preview = " ".join(t.text for t in b.top[:3])
        ki = b.key_info

        highlighted = key == s.highlight_key
        if highlighted:
            line = f"[on #333366][bold yellow]{key.upper()}[/]"
        else:
            line = f"[yellow]{key.upper()}[/]"
        if ki:
            # Show live_radicals if available, otherwise fall back to full list
            if b.live_radicals is not None:
                rad_str = " ".join(b.live_radicals[:5])
            else:
                rad_str = " ".join(ki.radicals[:3])
            line += f" [dim]{rad_str}[/]"
        line += f" [dim]({b.count})[/] {preview}"
        if highlighted:
            line += "[/]"
        lines.append(line)
    return "\n".join(lines)


def _build_related_list(s: ScreenState) -> list[dict]:
    """Build the full related list for the current view.

    For multi-character phrases, prepend individual constituent characters
    so the user can navigate to them directly. Handles both cases:
    - Multiple CommittedChars (phrase resolved to individual chars)
    - Single CommittedChar whose .char is a multi-char string (phrase as unit)
    """
    if s.code or not s.committed:
        return []
    last = s.committed[-1]
    related = _get_related()

    # Collect all individual characters across committed entries
    all_chars: list[str] = []
    for cc in s.committed:
        for ch in cc.char:
            all_chars.append(ch)

    # Use the last individual character for base related lookup
    last_char = all_chars[-1]
    rels = list(related.get(last_char, []))

    # For phrases, prepend constituent characters
    if len(all_chars) > 1:
        seen = {r["char"] for r in rels}
        constituents = []
        for ch in all_chars:
            if ch not in seen:
                seen.add(ch)
                constituents.append({"char": ch, "type": "constituent"})
        rels = constituents + rels
    return rels


def render_related(s: ScreenState, goto_mode: bool = False) -> str:
    """Show related characters (homophones/variants) for the last committed char."""
    rels = _build_related_list(s)
    if not rels:
        return ""

    phrase = "".join(cc.char for cc in s.committed)
    lines: list[str] = [f"[bold]Related to {phrase}:[/]\n"]
    for i, r in enumerate(rels[:9]):
        num = i + 1
        ch = r["char"]
        rtype = r["type"]
        pinyin = r.get("pinyin", "")

        if rtype == "constituent":
            tag = "[cyan]◇ char[/]"
        elif rtype == "more-popular-variant":
            tag = "[bold green]▸ common[/]"
        elif rtype == "less-popular-variant":
            tag = "[dim]◂ rare[/]"
        elif rtype == "component":
            tag = "[magenta]⊃ part[/]"
        elif rtype == "component-of":
            tag = "[dim magenta]⊂ used in[/]"
        elif rtype == "phonetic":
            tag = "[blue]♪ sound[/]"
        elif rtype == "semantic":
            tag = "[green]≡ meaning[/]"
        elif rtype == "etymology":
            tag = "[green]≡ etymology[/]"
        elif rtype == "in-phrase":
            defn = r.get("definition", "")
            tag = f"[yellow]» phrase[/]" + (f" [dim]{defn}[/]" if defn else "")
        else:
            tag = f"[cyan]{pinyin}[/]"

        if goto_mode:
            line = f"[bold yellow]{num}[/] [bold]{ch}[/]  {tag}"
        else:
            line = f"[dim]{num}.[/] [bold]{ch}[/]  {tag}"
        lines.append(line)

    if goto_mode:
        lines.append(f"\n[bold yellow]Type number to jump · Esc cancel[/]")
    else:
        lines.append(f"\n[dim]^G goto related[/]")
    return "\n".join(lines)


def render_info(s: ScreenState) -> str:
    # When previewing a branch key, show detailed info about it
    if s.highlight_key and s.highlight_key in s.trie.branches:
        return render_preview_info(s)
    prefix = s.trie.input
    reachable = s.trie.total_reachable
    if prefix:
        return f"'{prefix}' │ {reachable} reachable"
    return ""


def render_preview_info(s: ScreenState) -> str:
    """Detailed info about the currently previewed branch key."""
    key = s.highlight_key
    b = s.trie.branches[key]
    ki = b.key_info
    lines: list[str] = []
    if ki:
        lines.append(f"[bold yellow]{key.upper()}[/]  [dim]{ki.mnemonic}[/]")
        # Per-radical detail from MNEMONIC_ITEMS
        items = MNEMONIC_ITEMS.get(key, [])
        for item in items:
            if item.position == "verse":
                continue
            lines.append(f"  [bold]{item.shape}[/] {item.zh}  [cyan]{item.en}[/]")
    else:
        lines.append(f"[bold yellow]{key.upper()}[/]")
    lines.append(
        f"  [dim]{b.count} reachable[/]  "
        + " ".join(f"[bold]{t.text}[/]" for t in b.top[:5])
    )
    return "\n".join(lines)


class WubinspectApp(App):
    COMMANDS = set()
    ENABLE_COMMAND_PALETTE = False

    CSS = """
    Screen {
        layout: grid;
        grid-size: 2 4;
        grid-columns: 1fr 1fr;
        grid-rows: auto auto 1fr auto;
    }

    #input-line {
        column-span: 2;
        height: 3;
        padding: 0 1;
        background: $surface;
    }

    #input-meaning {
        column-span: 2;
        height: auto;
        max-height: 16;
        padding: 0 1;
        background: $surface-darken-1;
    }

    #candidates {
        padding: 1;
        height: 100%;
        overflow-y: auto;
    }

    #branches {
        padding: 1;
        height: 100%;
        overflow-y: auto;
    }

    """

    BINDINGS = [
        Binding("ctrl+c", "quit_buffer", "print buffer", priority=True),
        Binding("ctrl+q", "quit_screen", "print screen", priority=True),
        Binding("ctrl+j", "quit_json", "print json", priority=True),
        Binding("ctrl+b", "open_viz", "", priority=True),
    ]

    # Version switching: Ctrl+W then 1/2/3
    _VERSION_MAP = {"1": "86", "2": "98", "3": "06"}

    def __init__(
        self, url: str = "ws://127.0.0.1:8686/ws", init: str | None = None
    ) -> None:
        super().__init__()
        self.url = url
        # Derive HTTP viz URL from WebSocket URL
        self._viz_url = url.replace("ws://", "http://").split("/ws")[0]
        self.screen_state = ScreenState()
        self.exit_mode = ExitMode.BUFFER
        self._ws = None
        self._init = init
        # Extract current version from URL (e.g. /wubi/06/ws → "06")
        m = re.search(r"/wubi/(\d+)/", url)
        self._current_version: str = m.group(1) if m else "06"
        self._version_mode: bool = False  # True after Ctrl+W, waiting for digit
        # Override editing state
        self._override_mode: str = ""  # "", "radical", "rule", "strokes"
        self._override_radical: str | None = None
        self._override_stroke_map: list[str] = []  # one input per radical stroke
        self._override_active_row: int = 0  # which radical stroke row is being edited
        self._override_pending_digit: str = ""  # first digit when 10+ candidates
        self._radical_stroke_counts: dict[str, int] = {}  # from server
        self._goto_mode: bool = False  # vimium-style jump to related char
        # Unified delete / replace / text-input modes
        self._delete_mode: bool = False
        self._delete_items: list[dict] = []
        self._replace_mode: bool = False
        self._replace_items: list[dict] = []
        self._text_input_mode: bool = False
        self._text_input_buffer: str = ""
        self._text_input_field: str = ""   # "definition" or "etymology"
        self._text_input_char: str = ""    # which text entry we're editing
        self._deferred_pushes: list[dict] = []  # server pushes received during _send
        self._skip_init: bool = False  # skip reset on reconnect (cross-version navigate)

    def compose(self) -> ComposeResult:
        yield Header(show_clock=False)
        yield InputLine("[dim]▌[/]", id="input-line")
        yield InputMeaningWidget("", id="input-meaning")
        yield CandidateList("[dim]Type a-y to begin...[/]", id="candidates")
        yield BranchMap("", id="branches")
        yield Footer()

    def on_mount(self) -> None:
        self.title = "triewubi"
        self.sub_title = f"Wubi {self._current_version} trie browser"
        # Set viz URL as the ctrl+b binding description so it shows in the footer
        bindings = self._bindings.key_to_bindings.get("ctrl+b", [])
        for i, b in enumerate(bindings):
            if b.action == "open_viz":
                bindings[i] = Binding(
                    b.key, b.action, self._viz_url, priority=b.priority, show=True
                )
                break
        self._connect()

    def action_open_viz(self) -> None:
        import webbrowser

        webbrowser.open(self._viz_url)

    @work(thread=True)
    def _connect(self) -> None:
        try:
            self._ws = ws_connect(self.url)
        except Exception as e:
            self.call_from_thread(self._show_error, str(e))
            return
        if self._skip_init:
            self._skip_init = False
            self.call_from_thread(self._sync_after_version_switch)
        elif self._init:
            self.call_from_thread(self._restore_init)
        else:
            self.call_from_thread(self._load_initial_state)
        self.call_from_thread(self._start_poll)

    def _start_poll(self) -> None:
        self.set_interval(0.3, self._drain_server_pushes)

    def _drain_server_pushes(self) -> None:
        """Non-blocking drain of server-pushed messages (browser sync)."""
        if not self._ws:
            return
        # Process any pushes that arrived during _send() calls
        if self._deferred_pushes:
            pending = list(self._deferred_pushes)
            self._deferred_pushes.clear()
            for msg in pending:
                if not self._ws:
                    break
                try:
                    self._handle_server_push(msg)
                except Exception:
                    log.exception("deferred_push_error")
        # Check for new messages on the wire
        while self._ws:
            try:
                raw = self._ws.recv(timeout=0)
            except TimeoutError:
                break
            except Exception:
                break
            try:
                msg = json.loads(raw)
                if "type" in msg:
                    self._handle_server_push(msg)
            except Exception:
                log.exception("drain_push_error")

    def _handle_server_push(self, msg: dict) -> None:
        """Handle a server-pushed message (navigate or keystroke from browser)."""
        msg_type = msg.get("type")
        msg_version = msg.get("version")
        if msg_type == "navigate":
            resolved = msg.get("resolved", [])
            code = msg.get("code", "")
            trie_state = msg.get("trie_state")
            self._apply_navigation(resolved, code=code, trie_state=trie_state)
            if msg_version and msg_version != self._current_version:
                self._switch_version(msg_version, preserve_state=True)
        elif msg_type == "keystroke":
            if msg_version and msg_version != self._current_version:
                return
            key = msg.get("key", "")
            self._apply_remote_keystroke(key)

    def _apply_navigation(
        self,
        resolved: list[dict],
        code: str = "",
        trie_state: dict | None = None,
    ) -> None:
        """Apply a browser-initiated navigation.

        The server has already set its buffer, so we just update local
        state — no _send() call needed.
        """
        self._clear_highlight()
        self._exit_override_mode()
        self.screen_state.committed.clear()
        self.screen_state.code = ""
        self.screen_state.last_input_meaning = None
        self.screen_state.trie = TrieState()
        # Build committed chars from resolved items
        for item in resolved:
            ch = item["char"]
            self.screen_state.committed.append(
                CommittedChar(
                    char=ch,
                    code=item["code"],
                    stem=item.get("stem", ""),
                    select_key=item.get("select_key", ""),
                    pinyin=item.get("pinyin", []),
                    definition=item.get("definition", ""),
                    decomposition=item.get("decomposition", ""),
                    etymology=item.get("etymology"),
                    traditional=item.get("traditional"),
                    sources=item.get("sources", {}),
                    related=_get_related().get(ch, []),
                )
            )
            im = item.get("input_meaning")
            if im:
                self.screen_state.last_input_meaning = InputMeaning.model_validate(im)
        # Apply intermediate code and trie state if provided
        if code:
            self.screen_state.code = code
        if trie_state is not None:
            self.screen_state.trie = TrieState.model_validate(trie_state)
        self._refresh_display()

    def _apply_remote_keystroke(self, key: str) -> None:
        """Apply a keystroke that originated from the browser."""
        if key == "backspace":
            self._clear_highlight()
            self._do_backspace()
            return
        if key in "123456789":
            idx = int(key) - 1
            if self.screen_state.trie.matches:
                self._clear_highlight()
                self._select(idx, select_key=key)
            return
        if key == "space" or key == "enter":
            if self.screen_state.trie.matches:
                self._clear_highlight()
                self._select(0)
            return
        if len(key) == 1 and key.isalpha():
            if self._input_locked:
                return
            ch = key.lower()
            self._clear_highlight()
            self.screen_state.last_input_meaning = None
            self.screen_state.code += ch
            result = self._send(ch)
            self._update_trie(result)
            self._try_auto_commit(ch)
            self._refresh_display()

    def _load_initial_state(self) -> None:
        result = self._send("reset")
        self._update_trie(result)
        self._refresh_display()

    def _sync_after_version_switch(self) -> None:
        """After cross-version navigate, sync server buffer with local state."""
        if self.screen_state.code:
            self._replay_code(self.screen_state.code)
        else:
            result = self._send("reset")
            self._update_trie(result)
        if self.screen_state.committed:
            self._send_commit()
        self._refresh_display()

    def _restore_init(self) -> None:
        if not self._ws or not self._init:
            return
        if _is_wubi_keys(self._init):
            # Broadcast committed state first (also resets server trie),
            # then replay keystrokes to navigate to the init position.
            self._send_commit()
            result = None
            for ch in self._init:
                self.screen_state.code += ch
                result = self._send(ch)
            self._update_trie(result)
            self._init = None
            self._refresh_display()
            return
        resp = self._send(f"resolve:{self._init}")
        resolved = resp.get("resolved", []) if resp else []
        for item in resolved:
            ch = item["char"]
            self.screen_state.committed.append(
                CommittedChar(
                    char=ch,
                    code=item["code"],
                    stem=item.get("stem", ""),
                    select_key=item.get("select_key", ""),
                    definition=item.get("definition", ""),
                    sources=item.get("sources", {}),
                    related=_get_related().get(ch, []),
                )
            )
            # Preserve input meaning from the last resolved item
            im = item.get("input_meaning")
            if im:
                self.screen_state.last_input_meaning = InputMeaning.model_validate(im)
        self._send_commit()
        self._init = None
        self._refresh_display()

    def _show_error(self, msg: str) -> None:
        self.query_one("#candidates", CandidateList).update(
            f"[bold red]Connection failed:[/] {msg}\n\nIs the server running? (triewubi serve)"
        )

    def _send(self, msg: str) -> dict | None:
        if self._ws is None:
            return None
        log.debug("ws_send", msg=msg)
        self._ws.send(msg)
        # Drain any server-pushed messages that arrive before our response.
        # Pushed messages have a "type" field; responses to our send do not.
        while True:
            resp = json.loads(self._ws.recv())
            if "type" in resp:
                log.debug("ws_push_during_send", type=resp.get("type"))
                self._deferred_pushes.append(resp)
                continue
            log.debug("ws_recv", keys=list(resp.keys()) if resp else None)
            return resp

    def _active_keys(self) -> "dict[str, KeyInfo]":
        from triewubi.keys import KEYS, VERSIONS

        ver = VERSIONS.get(self._current_version)
        return ver["keys"] if ver else KEYS

    def _refresh_display(self) -> None:
        s = self.screen_state
        self.query_one("#input-line", InputLine).update(render_input_line(s))
        self.query_one("#input-meaning", InputMeaningWidget).update(
            render_input_meaning(s)
        )
        # Fold info below candidates to use the vertical space in that column
        if self._text_input_mode:
            candidates = _render_text_input(
                self._text_input_field,
                self._text_input_char,
                self._text_input_buffer,
            )
        elif self._delete_mode:
            candidates = _render_delete_mode(self._delete_items)
        elif self._replace_mode:
            candidates = _render_replace_mode(self._replace_items)
        else:
            candidates = render_candidates(
                s,
                self._override_mode,
                self._override_radical,
                self._override_stroke_map,
                self._override_active_row,
                self._override_pending_digit,
                keys=self._active_keys(),
            )
        info = render_info(s)
        if info:
            candidates += "\n\n" + info
        self.query_one("#candidates", CandidateList).update(candidates)
        branches = render_branches(s)
        if not branches and self._in_committed_view:
            branches = render_related(s, goto_mode=self._goto_mode)
        self.query_one("#branches", BranchMap).update(branches)

    def _update_trie(self, data: dict | None) -> None:
        if data:
            self.screen_state.trie = TrieState.model_validate(data)
        else:
            self.screen_state.trie = TrieState()

    def _send_commit(self) -> None:
        """Send current committed state to server for viz broadcast."""
        if not self._ws:
            return
        committed = _committed_dicts(self.screen_state.committed)
        log.info("send_commit", committed=committed)
        # commit: acts like reset but also broadcasts to viz clients
        result = self._send(f"commit:{json.dumps(committed)}")
        # Apply stroke colors and match diagnostics from server response
        if result and "committed_stroke_colors" in result:
            colors = result["committed_stroke_colors"]
            for i, c in enumerate(self.screen_state.committed):
                if i < len(colors):
                    c.stroke_colors = colors[i]
        if result and "committed_match_diagnostics" in result:
            diags = result["committed_match_diagnostics"]
            for i, c in enumerate(self.screen_state.committed):
                if i < len(diags):
                    c.match_diagnostics = [KeyMatchDiagnostic(**d) for d in diags[i]]
        if result and "committed_stroke_annotations" in result:
            annotations = result["committed_stroke_annotations"]
            for i, c in enumerate(self.screen_state.committed):
                if i < len(annotations):
                    c.stroke_annotations = annotations[i]

    def _select(self, index: int, select_key: str = "") -> None:
        matches = self.screen_state.trie.matches
        log.info(
            "select",
            index=index,
            select_key=select_key,
            num_matches=len(matches),
            code=self.screen_state.code,
        )
        if index < len(matches):
            m = matches[index]
            # Use stem for input meaning so key info matches stroke coloring
            effective_code = m.stem or self.screen_state.code
            # Prefer the server's input_meaning if it has live_radicals
            # (narrowed to the specific matched character)
            trie_im = self.screen_state.trie.input_meaning
            if (
                len(matches) == 1
                and trie_im.keys
                and any(k.live_radicals is not None for k in trie_im.keys)
            ):
                self.screen_state.last_input_meaning = trie_im
            else:
                self.screen_state.last_input_meaning = InputMeaning.model_validate(
                    describe_input(effective_code)
                )
            # When digit-selecting from multiple candidates, record the selection
            if select_key and len(matches) > 1:
                self.screen_state.last_input_meaning.selection = SelectionDetail(
                    select_key=select_key,
                    candidates=[cm.text for cm in matches[:9]],
                    selected_index=index,
                )
            self.screen_state.committed.append(
                CommittedChar(
                    char=m.text,
                    code=self.screen_state.code,
                    stem=m.stem or "",
                    select_key=select_key,
                    pinyin=m.pinyin,
                    definition=m.definition or "",
                    decomposition=m.decomposition or "",
                    etymology=m.etymology,
                    traditional=m.traditional,
                    sources=m.sources,
                    related=_get_related().get(m.text, []),
                )
            )
            self.screen_state.code = ""
            self.screen_state.trie = TrieState()
            self.screen_state.highlight_key = None
            self._send_commit()
            self._refresh_display()

    def _try_auto_commit(self, last_key: str) -> None:
        """Auto-commit when the code is fully determined or on dead-end."""
        s = self.screen_state
        log.debug(
            "try_auto_commit",
            last_key=last_key,
            code=s.code,
            matches=len(s.trie.matches),
            branches=len(s.trie.branches),
            reachable=s.trie.total_reachable,
        )
        if s.trie.matches and not s.trie.branches:
            # Fully specified — no further branches, commit top candidate
            self._select(0)
        elif s.trie.total_reachable == 0 and len(s.code) > 1:
            # Dead end — roll back last key, commit previous match, replay
            s.code = s.code[:-1]
            self._replay_code(s.code)
            if s.trie.matches:
                self._select(0)
            # Start new code with the key that caused the dead end
            s.code = last_key
            result = self._send(last_key)
            self._update_trie(result)
            # New code might also auto-commit
            self._try_auto_commit(last_key)

    def _replay_code(self, code: str) -> None:
        self._send("reset")
        result = None
        for ch in code:
            result = self._send(ch)
        self._update_trie(result)

    def _do_backspace(self) -> None:
        s = self.screen_state
        if s.code:
            s.code = s.code[:-1]
            if s.code:
                self._replay_code(s.code)
            else:
                result = self._send("reset")
                self._update_trie(result)
        elif s.committed:
            last = s.committed.pop()
            # Notify viz about the updated committed list
            self._send_commit()
            # If digit-selected, restore full code (undo the selection).
            # Otherwise restore code minus last letter (undo the keystroke).
            s.code = last.code if last.select_key else last.code[:-1]
            if s.code:
                # Replay remaining keys (buffer was reset by commit msg)
                result = None
                for ch in s.code:
                    result = self._send(ch)
                self._update_trie(result)
            else:
                result = self._send("reset")
                self._update_trie(result)
        self._refresh_display()

    def action_quit_buffer(self) -> None:
        self.exit_mode = ExitMode.BUFFER
        self.exit()

    def action_quit_screen(self) -> None:
        self.exit_mode = ExitMode.SCREEN
        self.exit()

    def action_quit_json(self) -> None:
        self.exit_mode = ExitMode.JSON
        self.exit()

    def _sorted_branches(self) -> list[str]:
        return sorted(
            self.screen_state.trie.branches,
            key=lambda k: _BRANCH_RANK.get(k, 99),
        )

    @property
    def _in_committed_view(self) -> bool:
        """True when viewing committed chars (no active code input)."""
        return bool(self.screen_state.committed) and not self.screen_state.code

    @property
    def _input_locked(self) -> bool:
        """True when new character input should be rejected.

        Once a character is committed, only backspace (to return to an
        indeterminate state) is accepted — no new keys.
        # TODO: extract to Haxe so the same guard compiles to both
        # Python (TUI) and JS (browser-only view).
        """
        return self._in_committed_view

    def _highlightable_keys(self) -> list[str]:
        """Keys that can be highlighted in the current view."""
        if self._in_committed_view:
            meaning = self.screen_state.last_input_meaning
            if meaning and meaning.keys:
                return [k.letter for k in meaning.keys]
            return []
        return self._sorted_branches()

    def _clear_highlight(self) -> None:
        self.screen_state.highlight_key = None
        self.screen_state.highlight_index = None
        self._goto_mode = False
        self._exit_override_mode()
        self._exit_delete_mode()
        self._exit_replace_mode()
        self._exit_text_input()

    def _send_highlight(self) -> None:
        """Notify server of the current highlight for viz broadcast."""
        key = self.screen_state.highlight_key or ""
        if not self._ws:
            return
        if self._in_committed_view:
            idx = self.screen_state.highlight_index
            if key and idx is not None:
                resp = self._send(f"legend_highlight:{key}:{idx}")
                if resp and "radical_stroke_counts" in resp:
                    self._radical_stroke_counts = resp["radical_stroke_counts"]
            else:
                self._send("legend_highlight:")
                self._radical_stroke_counts = {}
        else:
            self._ws.send(f"preview:{key}")

    def _set_highlight(self, key: str) -> None:
        """Set highlight to a specific key letter.

        In committed view, pressing the same key cycles through all
        occurrences of that key (e.g. H at positions 0 and 2 in stem
        "hdhd"), then clears the highlight on the next press.
        """
        keys = self._highlightable_keys()
        if key not in keys:
            return
        s = self.screen_state
        if self._in_committed_view:
            # Find all indices where this key appears
            occurrences = [i for i, k in enumerate(keys) if k == key]
            if s.highlight_key == key and s.highlight_index is not None:
                # Already highlighting this key — advance to next occurrence
                try:
                    cur_pos = occurrences.index(s.highlight_index)
                    next_pos = cur_pos + 1
                except ValueError:
                    next_pos = 0
                if next_pos >= len(occurrences):
                    # Cycled through all — clear
                    s.highlight_key = None
                    s.highlight_index = None
                else:
                    s.highlight_index = occurrences[next_pos]
                    s.highlight_key = key
            else:
                # First press of this key — highlight first occurrence
                s.highlight_key = key
                s.highlight_index = occurrences[0]
        else:
            # Branch preview mode — keys are unique, no cycling needed
            idx = keys.index(key)
            if s.highlight_key == key:
                s.highlight_key = None
                s.highlight_index = None
            else:
                s.highlight_key = key
                s.highlight_index = idx
        self._send_highlight()
        self._refresh_display()

    def _cycle_highlight(self, delta: int) -> None:
        """Move highlight by delta (+1 forward, -1 backward)."""
        keys = self._highlightable_keys()
        if not keys:
            return
        s = self.screen_state
        if s.highlight_index is None or s.highlight_index >= len(keys):
            idx = 0 if delta > 0 else len(keys) - 1
        else:
            idx = (s.highlight_index + delta) % len(keys)
        s.highlight_index = idx
        s.highlight_key = keys[idx]
        self._send_highlight()
        self._refresh_display()

    def _commit_preview(self) -> None:
        """Commit the highlighted key as an actual keystroke (intermediate view only)."""
        key = self.screen_state.highlight_key
        if not key or self._in_committed_view:
            return
        self._clear_highlight()
        self.screen_state.last_input_meaning = None
        self.screen_state.code += key
        result = self._send(key)
        self._update_trie(result)
        self._try_auto_commit(key)
        self._refresh_display()

    def _jump_to_related(self, index: int) -> None:
        """Jump to a related character by index (0-based)."""
        if not self._in_committed_view or not self.screen_state.committed:
            return
        rels = _build_related_list(self.screen_state)
        if index >= len(rels) or index >= 9:
            return
        target = rels[index]["char"]
        # Clear everything and resolve the target character
        self._clear_highlight()
        self.screen_state.committed.clear()
        self.screen_state.code = ""
        self.screen_state.last_input_meaning = None
        self.screen_state.trie = TrieState()
        # Resolve the target char via the server
        resp = self._send(f"resolve:{target}")
        if resp:
            resolved = resp.get("resolved", [])
            for item in resolved:
                ch = item["char"]
                self.screen_state.committed.append(
                    CommittedChar(
                        char=ch,
                        code=item["code"],
                        stem=item.get("stem", ""),
                        select_key=item.get("select_key", ""),
                        pinyin=item.get("pinyin", []),
                        definition=item.get("definition", ""),
                        decomposition=item.get("decomposition", ""),
                        etymology=item.get("etymology"),
                        traditional=item.get("traditional"),
                        sources=item.get("sources", {}),
                        related=_get_related().get(ch, []),
                    )
                )
                im = item.get("input_meaning")
                if im:
                    self.screen_state.last_input_meaning = InputMeaning.model_validate(im)
            self._send_commit()
        self._refresh_display()

    def _exit_override_mode(self) -> None:
        self._override_mode = ""
        self._override_radical = None
        self._override_stroke_map = []
        self._override_active_row = 0
        self._override_pending_digit = ""
        self._send_override_state()

    def _exit_delete_mode(self) -> None:
        self._delete_mode = False
        self._delete_items = []

    def _exit_replace_mode(self) -> None:
        self._replace_mode = False
        self._replace_items = []

    def _exit_text_input(self) -> None:
        self._text_input_mode = False
        self._text_input_buffer = ""
        self._text_input_field = ""
        self._text_input_char = ""

    def _build_delete_items(self) -> list[dict]:
        """Scan committed chars and find all deletable overrides."""
        from triewubi.parsers import definition_overrides as _defov_mod
        from triewubi.parsers import match_overrides as _mo_mod

        match_ov = _mo_mod.load()
        def_ov = _defov_mod.load()
        items: list[dict] = []
        num = 1

        for cc in self.screen_state.committed:
            char = cc.char
            cc_stem = cc.stem or cc.code

            # Stroke overrides for each position
            if len(char) == 1:
                char_ov = match_ov.get(char, {}).get(cc_stem, {})
                for pos_str, entry in sorted(char_ov.items()):
                    pos = int(pos_str)
                    key_letter = cc_stem[pos].upper() if pos < len(cc_stem) else "?"
                    rad = entry.get("radical", "?")
                    items.append({
                        "num": num,
                        "char": char,
                        "type": "stroke_override",
                        "label": f"Stroke override at {key_letter} (pos {pos}): {rad}",
                        "stem": cc_stem,
                        "position": pos,
                    })
                    num += 1

            # Definition replacement
            if char in def_ov.get("replace", {}):
                defn = def_ov["replace"][char]
                short = defn[:40] + "..." if len(defn) > 40 else defn
                items.append({
                    "num": num,
                    "char": char,
                    "type": "definition_replace",
                    "label": f'Definition replacement: "{short}"',
                })
                num += 1

            # Definition deprecation
            if char in def_ov.get("deprecate", {}):
                src = def_ov["deprecate"][char]
                items.append({
                    "num": num,
                    "char": char,
                    "type": "definition_deprecate",
                    "label": f"Definition deprecation: skip {src}",
                })
                num += 1

            # Etymology replacement
            if char in def_ov.get("etymology_replace", {}):
                etym = def_ov["etymology_replace"][char]
                short = etym[:40] + "..." if len(etym) > 40 else etym
                items.append({
                    "num": num,
                    "char": char,
                    "type": "etymology_replace",
                    "label": f'Etymology replacement: "{short}"',
                })
                num += 1

        return items

    def _build_replace_items(self) -> list[dict]:
        """Scan committed chars and list all editable fields."""
        items: list[dict] = []
        num = 1

        for cc in self.screen_state.committed:
            char = cc.char
            cc_stem = cc.stem or cc.code

            # Definition (always available for editing)
            defn = cc.definition
            if defn:
                short = defn[:40] + "..." if len(defn) > 40 else defn
                label = f'Definition: "{short}"'
            else:
                label = "Definition: [dim](none)[/]"
            items.append({
                "num": num,
                "char": char,
                "type": "definition",
                "label": label,
                "current": defn or "",
            })
            num += 1

            # Etymology (always available)
            etym_text = ""
            if cc.etymology:
                hint = cc.etymology.get("hint", "")
                etype = cc.etymology.get("type", "")
                etym_text = f"{etype}: {hint}" if etype and hint else hint
            if etym_text:
                short = etym_text[:40] + "..." if len(etym_text) > 40 else etym_text
                label = f'Etymology: "{short}"'
            else:
                label = "Etymology: [dim](none)[/]"
            items.append({
                "num": num,
                "char": char,
                "type": "etymology",
                "label": label,
                "current": etym_text or "",
            })
            num += 1

            # Stroke mappings for each key position
            if len(char) == 1 and cc_stem:
                for pos, key_letter in enumerate(cc_stem):
                    items.append({
                        "num": num,
                        "char": char,
                        "type": "stroke",
                        "label": f"Stroke mapping at {key_letter.upper()} (pos {pos})",
                        "stem": cc_stem,
                        "position": pos,
                        "key_letter": key_letter,
                    })
                    num += 1

        return items

    def _execute_delete(self, item: dict) -> None:
        """Delete a single override item."""
        itype = item["type"]
        char = item["char"]
        if itype == "stroke_override":
            msg = json.dumps({
                "char": char,
                "stem": item["stem"],
                "position": item["position"],
            })
            resp = self._send(f"clear_override:{msg}")
            log.debug("delete_stroke_override", resp=resp)
        elif itype == "definition_replace":
            resp = self._send(f"clear_definition:{json.dumps({'text': char})}")
            log.debug("delete_definition_replace", resp=resp)
            self._update_committed_definition(char, "")
        elif itype == "definition_deprecate":
            resp = self._send(f"clear_deprecation:{json.dumps({'text': char})}")
            log.debug("delete_definition_deprecate", resp=resp)
        elif itype == "etymology_replace":
            resp = self._send(f"clear_etymology:{json.dumps({'text': char})}")
            log.debug("delete_etymology_replace", resp=resp)
        self._exit_delete_mode()
        self._resend_after_override()

    def _save_text_input(self) -> None:
        """Send the text input buffer as a definition/etymology override."""
        char = self._text_input_char
        value = self._text_input_buffer.strip()
        field = self._text_input_field
        if field == "definition":
            if value:
                resp = self._send(
                    f"save_definition:{json.dumps({'text': char, 'definition': value})}"
                )
            else:
                resp = self._send(
                    f"clear_definition:{json.dumps({'text': char})}"
                )
            log.debug("save_definition", resp=resp)
            self._update_committed_definition(char, value)
        elif field == "etymology":
            if value:
                resp = self._send(
                    f"save_etymology:{json.dumps({'text': char, 'etymology': value})}"
                )
            else:
                resp = self._send(
                    f"clear_etymology:{json.dumps({'text': char})}"
                )
            log.debug("save_etymology", resp=resp)
        self._exit_text_input()
        self._exit_replace_mode()
        self._resend_after_override()

    def _update_committed_definition(self, char: str, definition: str) -> None:
        """Update the definition on matching CommittedChar(s) in-place."""
        for cc in self.screen_state.committed:
            if cc.char == char:
                cc.definition = definition

    def _find_legend_index(self, char: str, stem_pos: int) -> int | None:
        """Find the legend (key) index for a given char and stem position."""
        pos = 0
        for cc in self.screen_state.committed:
            cc_stem = cc.stem or cc.code
            if len(cc.char) == 1 and cc_stem:
                for sp in range(len(cc_stem)):
                    if cc.char == char and sp == stem_pos:
                        return pos
                    pos += 1
            else:
                # Phrase: skip its key count
                from triewubi.stroke_viz import keys_per_char

                kpc = keys_per_char(cc.char, len(cc.code))
                for _ci, indices in enumerate(kpc):
                    pos += len(indices)
        return None

    def _select_radical(self, rad: str) -> None:
        """Transition from radical selection to stroke mapping for the given radical."""
        self._override_radical = rad
        self._override_mode = "strokes"
        n_strokes = self._radical_stroke_counts.get(rad, 4)
        n_strokes = max(n_strokes, 1)
        self._override_stroke_map = [""] * n_strokes
        self._override_active_row = 0
        self._override_pending_digit = ""
        self._send_override_state()

    def _send_override_state(self) -> None:
        """Push current override editing state to server for browser mirroring."""
        if not self._ws or not self._in_committed_view:
            return
        state = {
            "mode": self._override_mode,
            "selected_radical": self._override_radical,
            "active_stroke": self._override_active_row,
            "stroke_inputs": list(self._override_stroke_map),
            "pending_digit": self._override_pending_digit,
        }
        self._ws.send(f"override_state:{json.dumps(state)}")

    def _clear_current_override(self) -> None:
        """Clear the override at the currently highlighted position."""
        hl_idx = self.screen_state.highlight_index
        if hl_idx is None:
            return
        meaning = self.screen_state.last_input_meaning
        if not meaning or hl_idx >= len(meaning.keys):
            return
        # Walk committed chars' stems to find char/stem/position
        pos = 0
        char = ""
        stem = ""
        stem_pos = 0
        for cc in self.screen_state.committed:
            cc_stem = cc.stem or cc.code
            for sp in range(len(cc_stem)):
                if pos == hl_idx:
                    char = cc.char
                    stem = cc_stem
                    stem_pos = sp
                    break
                pos += 1
            if char:
                break
        if not char or not stem:
            return
        msg = json.dumps(
            {"char": char, "stem": stem, "position": stem_pos}
        )
        if self._ws:
            self._ws.send(f"clear_override:{msg}")
            # Read response
            resp = self._ws.recv()
            log.debug("clear_override_resp", resp=resp)
        self._exit_override_mode()
        self._resend_after_override()

    def _resend_after_override(self) -> None:
        """After save/clear, re-send commit and highlight to refresh everything."""
        self._send_commit()
        self._send_highlight()
        self._refresh_display()

    def _save_override(self) -> None:
        """Send the override to the server."""
        hl = self.screen_state.highlight_key
        hl_idx = self.screen_state.highlight_index
        if not hl or hl_idx is None or not self._override_radical:
            return
        meaning = self.screen_state.last_input_meaning
        if not meaning or hl_idx >= len(meaning.keys):
            return
        target_idx = hl_idx

        # Build stroke_map from per-row inputs (comma-delimited, 1-indexed)
        stroke_map: list[list[int]] | None = None
        rows = list(self._override_stroke_map)
        # Strip trailing empty rows
        while rows and not rows[-1].strip():
            rows.pop()
        if rows:
            stroke_map = []
            for row_val in rows:
                nums = re.split(r"[,\s]+", row_val.strip())
                # Convert 1-indexed → 0-indexed
                indices = sorted(
                    {int(n) - 1 for n in nums if n.isdigit() and int(n) >= 1}
                )
                stroke_map.append(indices)

        # Walk committed chars' stems to map key index → (char, stem, stem_pos)
        pos = 0
        char = ""
        stem = ""
        stem_pos = 0
        for cc in self.screen_state.committed:
            cc_stem = cc.stem or cc.code
            for sp in range(len(cc_stem)):
                if pos == target_idx:
                    char = cc.char
                    stem = cc_stem
                    stem_pos = sp
                    break
                pos += 1
            if char:
                break

        if not char or not stem:
            return

        msg = json.dumps(
            {
                "char": char,
                "stem": stem,
                "position": stem_pos,
                "radical": self._override_radical,
                "stroke_map": stroke_map,
            }
        )
        self._send(f"save_override:{msg}")
        self._exit_override_mode()
        self._resend_after_override()

    def _switch_version(self, new_version: str, preserve_state: bool = False) -> None:
        """Switch to a different Wubi version.

        When preserve_state is True (cross-version navigate from browser),
        keep the current screen_state and just reconnect to sync the server.
        """
        if new_version == self._current_version:
            return
        if not preserve_state:
            chars_text = "".join(c.char for c in self.screen_state.committed)
        # Close old WebSocket
        if self._ws:
            self._ws.close()
            self._ws = None
        # Update URL and version
        self.url = self.url.replace(
            f"/wubi/{self._current_version}/", f"/wubi/{new_version}/"
        )
        self._current_version = new_version
        self._viz_url = self.url.replace("ws://", "http://").split("/ws")[0]
        # Clear transient state
        self._override_mode = ""
        self._override_radical = None
        self._override_stroke_map = []
        self._override_active_row = 0
        self._override_pending_digit = ""
        self._goto_mode = False
        self._exit_delete_mode()
        self._exit_replace_mode()
        self._exit_text_input()
        if preserve_state:
            self._skip_init = True
        else:
            self.screen_state = ScreenState()
            if chars_text:
                self._init = chars_text
        # Reconnect
        self._connect()
        # Update UI
        self.sub_title = f"Wubi {new_version} trie browser"
        bindings = self._bindings.key_to_bindings.get("ctrl+b", [])
        for i, b in enumerate(bindings):
            if b.action == "open_viz":
                bindings[i] = Binding(
                    b.key, b.action, self._viz_url, priority=b.priority, show=True
                )
                break

    def on_key(self, event) -> None:
        key = event.key
        log.debug("on_key", key=key, code=self.screen_state.code)

        # Version switching mode: waiting for digit after Ctrl+W
        if self._version_mode:
            self._version_mode = False
            if key in self._VERSION_MAP:
                self._switch_version(self._VERSION_MAP[key])
            # Any key (including escape) exits version mode
            self._refresh_display()
            event.prevent_default()
            return

        # Ctrl+W: enter version switching mode
        if key == "ctrl+w":
            self._version_mode = True
            self.query_one("#candidates", CandidateList).update(
                "[bold]Switch version:[/]  1=86  2=98  3=06"
                f"\n\n[dim]Current: Wubi {self._current_version}[/]"
            )
            event.prevent_default()
            return

        # Text input mode: captures all keys for definition/etymology editing
        if self._text_input_mode:
            if key == "escape":
                self._exit_text_input()
                # Return to replace mode item list
                self._refresh_display()
                event.prevent_default()
                return
            if key == "enter":
                self._save_text_input()
                event.prevent_default()
                return
            if key == "backspace":
                if self._text_input_buffer:
                    self._text_input_buffer = self._text_input_buffer[:-1]
                    self._refresh_display()
                event.prevent_default()
                return
            char = event.character
            if char and len(char) == 1 and char.isprintable():
                self._text_input_buffer += char
                self._refresh_display()
            event.prevent_default()
            return

        # Delete mode: select an override to delete by number
        if self._delete_mode:
            if key == "escape":
                self._exit_delete_mode()
                self._refresh_display()
                event.prevent_default()
                return
            if key in "123456789":
                idx = int(key) - 1
                if idx < len(self._delete_items):
                    self._execute_delete(self._delete_items[idx])
                event.prevent_default()
                return
            event.prevent_default()
            return

        # Replace mode: select a field to edit by number
        if self._replace_mode:
            if key == "escape":
                self._exit_replace_mode()
                self._refresh_display()
                event.prevent_default()
                return
            if key in "123456789":
                idx = int(key) - 1
                if idx < len(self._replace_items):
                    item = self._replace_items[idx]
                    if item["type"] in ("definition", "etymology"):
                        # Enter text input mode
                        self._text_input_mode = True
                        self._text_input_field = item["type"]
                        self._text_input_char = item["char"]
                        self._text_input_buffer = item.get("current", "")
                        self._refresh_display()
                    elif item["type"] == "stroke":
                        # Set highlight to the key position, enter radical selection
                        self._exit_replace_mode()
                        # Find the legend index for this char/position
                        hl_idx = self._find_legend_index(
                            item["char"], item["position"]
                        )
                        if hl_idx is not None:
                            self.screen_state.highlight_key = item["key_letter"]
                            self.screen_state.highlight_index = hl_idx
                            self._send_highlight()
                            self._override_mode = "radical"
                            self._send_override_state()
                        self._refresh_display()
                event.prevent_default()
                return
            event.prevent_default()
            return

        # Override editing mode intercepts all keys
        if self._override_mode:
            # Ctrl-D clears existing override from any editing state
            if key == "ctrl+d":
                self._clear_current_override()
                event.prevent_default()
                return
            if key == "escape":
                if self._override_mode in ("strokes", "rule"):
                    self._override_mode = "radical"
                    self._override_stroke_map = []
                    self._override_active_row = 0
                else:
                    self._exit_override_mode()
                self._send_override_state()
                self._refresh_display()
                event.prevent_default()
                return
            if self._override_mode == "radical":
                hl = self.screen_state.highlight_key
                ki = self._active_keys().get(hl) if hl else None
                if key == "backspace":
                    if self._override_pending_digit:
                        # Cancel pending digit, stay in radical mode
                        self._override_pending_digit = ""
                        self._send_override_state()
                        self._refresh_display()
                    else:
                        self._exit_override_mode()
                        self._refresh_display()
                    event.prevent_default()
                    return
                if ki and key == "enter" and self._override_pending_digit:
                    # Confirm pending digit as single-digit selection
                    idx = int(self._override_pending_digit) - 1
                    self._override_pending_digit = ""
                    if idx < len(ki.radicals):
                        self._select_radical(ki.radicals[idx])
                    self._refresh_display()
                    event.prevent_default()
                    return
                if ki and key == "0":
                    if self._override_pending_digit:
                        # e.g. "1" then "0" → select radical 10
                        idx = int(self._override_pending_digit + "0") - 1
                        self._override_pending_digit = ""
                        if idx < len(ki.radicals):
                            self._select_radical(ki.radicals[idx])
                    else:
                        # Enter rule selection sub-menu
                        self._override_mode = "rule"
                        self._send_override_state()
                    self._refresh_display()
                    event.prevent_default()
                    return
                if ki and key in "123456789":
                    if self._override_pending_digit:
                        # Second digit: combine with pending for two-digit index
                        idx = int(self._override_pending_digit + key) - 1
                        self._override_pending_digit = ""
                        if idx < len(ki.radicals):
                            self._select_radical(ki.radicals[idx])
                        self._refresh_display()
                    elif len(ki.radicals) >= 10:
                        # 10+ candidates: first digit is pending
                        self._override_pending_digit = key
                        self._send_override_state()
                        self._refresh_display()
                    else:
                        # <10 candidates: select immediately
                        idx = int(key) - 1
                        if idx < len(ki.radicals):
                            self._select_radical(ki.radicals[idx])
                        self._refresh_display()
                event.prevent_default()
                return
            if self._override_mode == "rule":
                from triewubi.models import MatchRule

                _rules = list(MatchRule)
                if key == "backspace":
                    self._override_mode = "radical"
                    self._send_override_state()
                    self._refresh_display()
                    event.prevent_default()
                    return
                if key in "123456789":
                    idx = int(key) - 1
                    if idx < len(_rules):
                        self._override_radical = _rules[idx].value
                        self._save_override()
                event.prevent_default()
                return
            if self._override_mode == "strokes":
                total = len(self._override_stroke_map)
                cur_row = self._override_stroke_map[self._override_active_row]
                if key == "enter":
                    if self._override_active_row < total - 1:
                        # Advance to next radical stroke
                        self._override_active_row += 1
                        self._send_override_state()
                        self._refresh_display()
                    else:
                        # Last stroke — save
                        self._save_override()
                    event.prevent_default()
                    return
                if key == "backspace":
                    if cur_row:
                        # Delete last char of input
                        self._override_stroke_map[
                            self._override_active_row
                        ] = cur_row[:-1]
                        self._send_override_state()
                        self._refresh_display()
                    elif self._override_active_row > 0:
                        # Go back to previous radical stroke
                        self._override_active_row -= 1
                        self._send_override_state()
                        self._refresh_display()
                    else:
                        # On stroke 0 with empty input — back to radical selection
                        self._override_mode = "radical"
                        self._override_radical = None
                        self._override_stroke_map = []
                        self._override_active_row = 0
                        self._send_override_state()
                        self._refresh_display()
                    event.prevent_default()
                    return
                char = event.character
                if char and (char.isdigit() or char == ","):
                    self._override_stroke_map[self._override_active_row] += char
                    self._send_override_state()
                    self._refresh_display()
                event.prevent_default()
                return
            event.prevent_default()
            return

        # Ctrl-D: with highlight → clear that specific override (existing)
        # Without highlight, in committed view → enter unified delete mode
        if key == "ctrl+d":
            if self.screen_state.highlight_key and self._in_committed_view:
                self._clear_current_override()
            elif self._in_committed_view:
                items = self._build_delete_items()
                if items:
                    self._delete_mode = True
                    self._delete_items = items
                    self._refresh_display()
            event.prevent_default()
            return

        # Goto-related mode: digit selects, escape/ctrl+g cancels
        if self._goto_mode:
            if key in "123456789":
                idx = int(key) - 1
                self._goto_mode = False
                self._jump_to_related(idx)
                event.prevent_default()
                return
            if key in ("escape", "ctrl+g"):
                self._goto_mode = False
                self._refresh_display()
                event.prevent_default()
                return
            # Any other key exits goto mode and falls through
            self._goto_mode = False
            self._refresh_display()

        # Ctrl+R enters replace/edit mode (committed view only)
        if key == "ctrl+r" and self._in_committed_view:
            items = self._build_replace_items()
            if items:
                self._replace_mode = True
                self._replace_items = items
                self._refresh_display()
            event.prevent_default()
            return

        # Ctrl+G toggles goto-related mode (committed view only)
        if key == "ctrl+g" and self._in_committed_view:
            if self.screen_state.committed and _build_related_list(self.screen_state):
                self._goto_mode = True
                self._refresh_display()
            event.prevent_default()
            return

        # Escape clears highlight
        if key == "escape":
            if self.screen_state.highlight_key:
                self._clear_highlight()
                self._send_highlight()
                self._refresh_display()
            event.prevent_default()
            return

        # Arrow keys cycle the highlight
        if key in ("down", "right"):
            self._cycle_highlight(1)
            event.prevent_default()
            return
        if key in ("up", "left"):
            self._cycle_highlight(-1)
            event.prevent_default()
            return

        # Enter: in committed view with highlight → enter override edit mode
        # In intermediate view → commit preview
        # Otherwise → select top candidate
        if key == "space" or key == "enter":
            if (
                key == "enter"
                and self.screen_state.highlight_key
                and self._in_committed_view
            ):
                self._override_mode = "radical"
                self._send_override_state()
                self._refresh_display()
                event.prevent_default()
                return
            if (
                key == "enter"
                and self.screen_state.highlight_key
                and not self._in_committed_view
            ):
                self._commit_preview()
                event.prevent_default()
                return
            if self.screen_state.trie.matches:
                self._clear_highlight()
                self._select(0)
            event.prevent_default()
            return

        if key in "123456789":
            idx = int(key) - 1
            log.info(
                "digit_select",
                key=key,
                idx=idx,
                num_matches=len(self.screen_state.trie.matches),
            )
            if self.screen_state.trie.matches:
                self._clear_highlight()
                self._select(idx, select_key=key)
            event.prevent_default()
            return

        if key == "backspace":
            self._clear_highlight()
            self._do_backspace()
            event.prevent_default()
            return

        char = event.character
        if char and len(char) == 1 and char.isalpha():
            # Uppercase letter → set highlight (works in both views)
            if char.isupper():
                self._set_highlight(char.lower())
                event.prevent_default()
                return
            if self._input_locked:
                event.prevent_default()
                return
            # Lowercase letter → normal keystroke, clear highlight
            ch = char.lower()
            self._clear_highlight()
            self.screen_state.last_input_meaning = None
            self.screen_state.code += ch
            result = self._send(ch)
            self._update_trie(result)
            self._try_auto_commit(ch)
            self._refresh_display()
            event.prevent_default()
            return

    def on_unmount(self) -> None:
        if self._ws:
            self._ws.close()


def _committed_dicts(committed: list[CommittedChar]) -> list[dict]:
    """Serialize committed chars for the server commit: message."""
    return [
        {
            "char": c.char,
            "code": c.code,
            "stem": c.stem,
            **({"select_key": c.select_key} if c.select_key else {}),
        }
        for c in committed
    ]


def _is_wubi_keys(s: str) -> bool:
    """True if the string looks like wubi key codes (lowercase a-y only)."""
    return bool(s) and all(c in "abcdefghijklmnopqrstuvwxy" for c in s)


def run_headless(url: str, init: str, mode: ExitMode) -> None:
    """Connect, resolve characters, print output, and exit — no TUI."""
    ws = ws_connect(url)
    try:
        s = ScreenState()

        if _is_wubi_keys(init):
            # Replay as keystrokes to navigate the trie
            ws.send("reset")
            json.loads(ws.recv())  # discard reset response
            result = None
            for ch in init:
                s.code += ch
                ws.send(ch)
                result = json.loads(ws.recv())
            if result:
                s.trie = TrieState.model_validate(result)
        else:
            ws.send(f"resolve:{init}")
            resp = json.loads(ws.recv())
            resolved = resp.get("resolved", [])

            for item in resolved:
                ch = item["char"]
                s.committed.append(
                    CommittedChar(
                        char=ch,
                        code=item["code"],
                        stem=item.get("stem", ""),
                        select_key=item.get("select_key", ""),
                        pinyin=item.get("pinyin", []),
                        definition=item.get("definition", ""),
                        decomposition=item.get("decomposition", ""),
                        etymology=item.get("etymology"),
                        traditional=item.get("traditional"),
                        sources=item.get("sources", {}),
                        related=_get_related().get(ch, []),
                    )
                )
                im = item.get("input_meaning")
                if im:
                    s.last_input_meaning = InputMeaning.model_validate(im)

            # Send commit to get stroke colors from the server
            ws.send(f"commit:{json.dumps(_committed_dicts(s.committed))}")
            commit_resp = json.loads(ws.recv())
            if "committed_stroke_colors" in commit_resp:
                colors = commit_resp["committed_stroke_colors"]
                for i, c in enumerate(s.committed):
                    if i < len(colors):
                        c.stroke_colors = colors[i]
            if "committed_match_diagnostics" in commit_resp:
                diags = commit_resp["committed_match_diagnostics"]
                for i, c in enumerate(s.committed):
                    if i < len(diags):
                        c.match_diagnostics = [
                            KeyMatchDiagnostic(**d) for d in diags[i]
                        ]
            if "committed_stroke_annotations" in commit_resp:
                annotations = commit_resp["committed_stroke_annotations"]
                for i, c in enumerate(s.committed):
                    if i < len(annotations):
                        c.stroke_annotations = annotations[i]

        match mode:
            case ExitMode.BUFFER:
                text = s.render_buffer()
                if text:
                    print(text)
            case ExitMode.SCREEN:
                print(s.render_screen())
            case ExitMode.JSON:
                print(s.model_dump_json(indent=2))
    finally:
        ws.close()


def run(url: str = "ws://127.0.0.1:8686/ws", init: str | None = None) -> None:
    app = WubinspectApp(url=url, init=init)
    app.run()
    s = app.screen_state
    match app.exit_mode:
        case ExitMode.BUFFER:
            text = s.render_buffer()
            if text:
                print(text)
        case ExitMode.SCREEN:
            print(s.render_screen())
        case ExitMode.JSON:
            print(s.model_dump_json(indent=2))
