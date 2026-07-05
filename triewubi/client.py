from __future__ import annotations

import json
import re
from enum import Enum

from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.widgets import Header, Static
from websockets.sync.client import connect as ws_connect

from triewubi.keys import MNEMONIC_ITEMS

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

# Branch display order — single source of truth lives in the engine
from triewubi.engine import BRANCH_ORDER as _BRANCH_ORDER

_BRANCH_RANK = {ch: i for i, ch in enumerate(_BRANCH_ORDER)}
from triewubi.models import (
    CommittedChar,
    InputMeaning,
    KeyMatchDiagnostic,
    ScreenState,
    TrieState,
    useful_decomposition,
)


import triewubi.logging  # noqa: F401 — ensure structlog is silenced by default

import structlog

log = structlog.get_logger()


def _apply_env_to_state(s: ScreenState, env: dict) -> None:
    """Apply a server state envelope to a ScreenState.

    The server owns browsing state (code buffer + committed chars);
    the client validates the envelope into pydantic models and adds
    client-only enrichment (related characters).
    """
    s.code = env.get("code", "")
    s.trie = TrieState.model_validate(env["trie"]) if env.get("trie") else TrieState()
    s.committed = [
        CommittedChar(
            char=item.get("char", ""),
            code=item.get("code", ""),
            stem=item.get("stem", "") or "",
            select_key=item.get("select_key", "") or "",
            pinyin=item.get("pinyin") or [],
            definition=item.get("definition") or "",
            decomposition=item.get("decomposition") or "",
            etymology=item.get("etymology"),
            traditional=item.get("traditional"),
            sources=item.get("sources") or {},
            related=_get_related().get(item.get("char", ""), []),
        )
        for item in env.get("committed", [])
    ]
    im = env.get("input_meaning")
    s.last_input_meaning = InputMeaning.model_validate(im) if im else None
    s.highlight_key = env.get("highlight_key")
    s.highlight_index = env.get("highlight_index")
    # Server-computed enrichment for committed chars
    colors = env.get("committed_stroke_colors") or []
    for i, c in enumerate(s.committed):
        if i < len(colors):
            c.stroke_colors = colors[i]
    diags = env.get("committed_match_diagnostics") or []
    for i, c in enumerate(s.committed):
        if i < len(diags):
            c.match_diagnostics = [KeyMatchDiagnostic(**d) for d in diags[i]]
    annotations = env.get("committed_stroke_annotations") or []
    for i, c in enumerate(s.committed):
        if i < len(annotations):
            c.stroke_annotations = annotations[i]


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


class CommandsBar(Static):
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

    if override_mode == "rule":
        from triewubi.models import MatchRule, RULE_LABELS

        lines.append("")
        lines.append("[bold]Select rule:[/]")
        for i, rule in enumerate(MatchRule):
            lines.append(f"  [bold]{i + 1}[/]. {RULE_LABELS.get(rule, rule)}")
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
    elif override_mode == "strokes":
        stroke_map = override_stroke_map or []
        lines.append("")
        lines.append(f"[bold]Radical:[/] {override_radical}")
        for i, row_val in enumerate(stroke_map):
            marker = "▸" if i == override_active_row else " "
            cursor = "▌" if i == override_active_row else ""
            lines.append(f"  {marker} stroke {i + 1}: {row_val}{cursor}")
    return "\n".join(lines)


def _render_delete_mode(items: list[dict]) -> str:
    """Numbered list of deletable overrides."""
    if not items:
        return "[dim]No overrides to delete.[/]"
    lines: list[str] = ["[bold]Delete which override?[/]\n"]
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
    lines: list[str] = ["[bold]Edit which field?[/]\n"]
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

    #commands {
        dock: bottom;
        height: auto;
        max-height: 3;
        padding: 0 1;
        background: $surface;
    }

    """

    BINDINGS = [
        Binding("ctrl+c", "quit_buffer", "print buffer", priority=True, show=False),
        Binding("ctrl+q", "quit_screen", "print screen", priority=True, show=False),
        Binding("ctrl+j", "quit_json", "print json", priority=True, show=False),
        Binding("ctrl+b", "open_viz", "", priority=True, show=False),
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
        self._server_commands: list = []  # hotkey legend from the engine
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
        yield CommandsBar("", id="commands")

    def on_mount(self) -> None:
        self.title = "triewubi"
        self.sub_title = f"Wubi {self._current_version} trie browser"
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
        """Handle a server-pushed state change (browser-originated)."""
        msg_type = msg.get("type")
        msg_version = msg.get("version")
        if msg_type == "state":
            # Close TUI-local modal UIs, but do NOT touch highlight/edit
            # state — that arrives in the envelope (a browser may have
            # set it, and it must render here)
            self._exit_local_modes()
            self._apply_server_state(msg.get("state"))
            if msg_version and msg_version != self._current_version:
                self._switch_version(msg_version, preserve_state=True)

    def _apply_server_state(self, env: dict | None) -> None:
        """Apply a state envelope from the server and refresh."""
        if not env:
            return
        _apply_env_to_state(self.screen_state, env)
        # Mirror the engine's override-editor state for the renderers
        self._override_mode = env.get("edit_mode", "")
        self._override_radical = env.get("edit_radical")
        self._override_stroke_map = list(env.get("edit_stroke_rows", []))
        self._override_active_row = env.get("edit_active_row", 0)
        self._override_pending_digit = env.get("edit_pending_digit", "")
        self._server_commands = env.get("commands") or []
        for err in env.get("effect_errors") or []:
            log.warning("effect_error", error=err)
        self._refresh_display()

    def _load_initial_state(self) -> None:
        # Query without mutating: the shared session may already hold
        # state built by a browser before the TUI attached.
        self._apply_server_state(self._send("state"))

    def _sync_after_version_switch(self) -> None:
        """After cross-version navigate, adopt the new version's session."""
        self._apply_server_state(self._send("state"))

    def _restore_init(self) -> None:
        if not self._ws or not self._init:
            return
        if _is_wubi_keys(self._init):
            # Replay keystrokes to navigate to the init position
            self._send("reset")
            env = None
            for ch in self._init:
                env = self._send(ch)
            self._apply_server_state(env)
        else:
            self._apply_server_state(self._send(f"navigate:{self._init}"))
        self._init = None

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

    def _compute_commands(self) -> list[tuple[str, str]]:
        """Return available commands for the current state."""
        s = self.screen_state

        if self._version_mode:
            return [("1", "86"), ("2", "98"), ("3", "06"), ("any", "cancel")]

        if self._text_input_mode:
            return [("Enter", "save"), ("Esc", "cancel"), ("\u232b", "delete char")]

        if self._delete_mode:
            return [("1-9", "delete"), ("Esc", "cancel")]

        if self._replace_mode:
            return [("1-9", "edit"), ("Esc", "cancel")]

        if self._goto_mode:
            return [("1-9", "jump"), ("Esc", "cancel")]

        # Engine-owned states (browse, highlight, override editing):
        # the shared legend comes from the server envelope; the TUI
        # appends its local-only commands.
        cmds: list[tuple[str, str]] = [
            (k, d) for k, d in (self._server_commands or [])
        ]

        if self._override_mode:
            return cmds

        if self._in_committed_view:
            if not s.highlight_key:
                cmds.append(("^R", "replace"))
                if self._build_delete_items():
                    cmds.append(("^D", "delete"))
                cmds.extend([("^G", "related"), ("^W", "version")])
        elif not s.code:
            cmds.append(("^W", "version"))

        return cmds

    def _render_commands(self) -> str:
        """Format current commands as Rich markup with quit row below."""
        cmds = self._compute_commands()
        parts = [f"[bold yellow]{key}[/] [dim]{desc}[/]" for key, desc in cmds]
        line1 = "  ".join(parts)
        quit_cmds = [
            ("^C", "print buffer"),
            ("^Q", "print screen"),
            ("^J", "print json"),
        ]
        quit_parts = [f"[bold yellow]{k}[/] [dim]{d}[/]" for k, d in quit_cmds]
        line2 = "  ".join(quit_parts)
        return f"{line1}\n{line2}"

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
        self.query_one("#commands", CommandsBar).update(self._render_commands())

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

    def _exit_local_modes(self) -> None:
        """Close TUI-local modal UIs.

        Highlight and override-edit state live in the server Session
        now — only the local goto/delete/replace/text-input modes are
        the TUI's to clear.
        """
        self._goto_mode = False
        self._exit_delete_mode()
        self._exit_replace_mode()
        self._exit_text_input()

    def _jump_to_related(self, index: int) -> None:
        """Jump to a related character by index (0-based)."""
        if not self._in_committed_view or not self.screen_state.committed:
            return
        rels = _build_related_list(self.screen_state)
        if index >= len(rels) or index >= 9:
            return
        target = rels[index]["char"]
        self._exit_local_modes()
        self._apply_server_state(self._send(f"navigate:{target}"))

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

    def _resend_after_override(self) -> None:
        """After a raw save/clear message, refresh server state.

        refresh forces the server to recompute stroke-color enrichment
        (an override save changes colors without changing the committed
        list) and rebroadcasts to browsers.
        """
        self._apply_server_state(self._send("refresh"))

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
            self.query_one("#commands", CommandsBar).update(self._render_commands())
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
                        # Open the override editor at this key position
                        # (atomic edit: message — same path as a browser
                        # legend click)
                        self._exit_replace_mode()
                        hl_idx = self._find_legend_index(
                            item["char"], item["position"]
                        )
                        if hl_idx is not None:
                            self._apply_server_state(
                                self._send(f"edit:{item['key_letter']}:{hl_idx}")
                            )
                        self._refresh_display()
                event.prevent_default()
                return
            event.prevent_default()
            return

        # Override editing mode intercepts all keys
        if self._override_mode:
            # The editor state machine lives in the server Session —
            # forward edit keys verbatim, swallow everything else so the
            # modal capture feel is preserved.
            if key == "ctrl+d":
                self._apply_server_state(self._send("ctrl_d"))
            elif key == "escape":
                self._apply_server_state(self._send("escape"))
            elif key == "backspace":
                self._apply_server_state(self._send("backspace"))
            elif key == "enter":
                self._apply_server_state(self._send("enter"))
            elif key in "123456789":
                self._apply_server_state(self._send(key))
            elif key == "0":
                self._apply_server_state(self._send("0"))
            elif event.character == ",":
                self._apply_server_state(self._send(","))
            event.prevent_default()
            return

        # Ctrl-D: with highlight → clear that specific override (existing)
        # Without highlight, in committed view → enter unified delete mode
        if key == "ctrl+d":
            if self.screen_state.highlight_key and self._in_committed_view:
                self._apply_server_state(self._send("ctrl_d"))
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

        # Escape clears highlight (engine-side cascade)
        if key == "escape":
            if self.screen_state.highlight_key:
                self._apply_server_state(self._send("escape"))
            event.prevent_default()
            return

        # Arrow keys cycle the highlight (engine-side)
        if key in ("down", "right", "up", "left"):
            self._exit_local_modes()
            self._apply_server_state(self._send(key))
            event.prevent_default()
            return

        # Enter/space: edit-mode entry, commit preview, or first-candidate
        # commit — the engine decides from its own state
        if key == "space" or key == "enter":
            self._exit_local_modes()
            self._apply_server_state(self._send(key))
            event.prevent_default()
            return

        if key in "123456789":
            log.info("digit", key=key)
            self._exit_local_modes()
            self._apply_server_state(self._send(key))
            event.prevent_default()
            return

        if key == "backspace":
            self._exit_local_modes()
            self._apply_server_state(self._send("backspace"))
            event.prevent_default()
            return

        char = event.character
        if char and len(char) == 1 and char.isalpha():
            # Uppercase letter → highlight (works in both views)
            if char.isupper():
                self._exit_local_modes()
                self._apply_server_state(self._send(f"highlight:{char.lower()}"))
                event.prevent_default()
                return
            if self._input_locked:
                event.prevent_default()
                return
            # Lowercase letter → normal keystroke
            self._exit_local_modes()
            self._apply_server_state(self._send(char.lower()))
            event.prevent_default()
            return

    def on_unmount(self) -> None:
        if self._ws:
            self._ws.close()


def _is_wubi_keys(s: str) -> bool:
    """True if the string looks like wubi key codes (lowercase a-y only)."""
    return bool(s) and all(c in "abcdefghijklmnopqrstuvwxy" for c in s)


def run_headless(url: str, init: str, mode: ExitMode) -> None:
    """Connect, resolve characters, print output, and exit — no TUI."""
    ws = ws_connect(url)

    def send(msg: str) -> dict:
        ws.send(msg)
        # Skip pushed messages — connecting to /ws registers us as the
        # global TUI, so browser activity can inject "type" pushes.
        while True:
            resp = json.loads(ws.recv())
            if "type" not in resp:
                return resp

    try:
        s = ScreenState()

        if _is_wubi_keys(init):
            # Replay as keystrokes to navigate the trie. The server
            # auto-commits fully-determined codes during replay.
            send("reset")
            env = None
            for ch in init:
                env = send(ch)
        else:
            env = send(f"navigate:{init}")
        if env:
            _apply_env_to_state(s, env)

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
