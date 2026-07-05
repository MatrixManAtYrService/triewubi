from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from pathlib import Path

import structlog
from fastapi import FastAPI, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, RedirectResponse

from triewubi.keys import KeyInfo
from triewubi.keys.common import MnemonicItem
from triewubi.parsers.makemeahanzi import GraphicsEntry, HanziEntry
from triewubi.parsers.radical_atlas import RadicalForm
from triewubi.stroke_viz import (
    COLORS,
    GRAY,
    build_intermediate_payload,
    build_viz_payload,
    compute_match_diagnostics,
    compute_stroke_annotations,
    compute_stroke_colors,
)
from triewubi.engine import Session
from triewubi.trie import WubiTrie

log = structlog.get_logger()


_STATIC = Path(__file__).resolve().parent / "static"


def _build_viz_html() -> str:
    css = (_STATIC / 'viz.css').read_text()
    js = (_STATIC / 'viz.js').read_text()
    template = (_STATIC / 'viz.html').read_text()
    return template.replace('/* {{CSS}} */', css).replace('/* {{JS}} */', js)


VIZ_HTML = _build_viz_html()


@dataclass
class VersionResources:
    """Bundle of per-version resources needed to serve a Wubi version."""

    trie: WubiTrie
    graphics: dict[str, GraphicsEntry]
    hanzi: dict[str, HanziEntry]
    overrides: dict
    atlas: dict[str, list[RadicalForm]]
    keys: dict[str, KeyInfo]
    mnemonics: dict[str, list[MnemonicItem]] | None
    definition_overrides: dict | None = None
    version: str = "06"


def _inject_provenance(
    items: list[dict],
    graphics: dict[str, GraphicsEntry],
    overrides: dict,
) -> None:
    """Inject strokes/matches provenance into sources dicts."""
    for item in items:
        text = item.get("text") or item.get("char", "")
        sources = item.setdefault("sources", {})
        ge = graphics.get(text)
        if ge and ge.source:
            sources["strokes"] = ge.source
        # matches provenance: override vs makemeahanzi
        stem = item.get("stem") or item.get("code", "")
        if len(text) == 1 and text in overrides:
            char_ov = overrides[text]
            if stem in char_ov and char_ov[stem]:
                sources["matches"] = "match_overrides"
        elif "decomposition" in sources:
            sources["matches"] = sources["decomposition"]


def _apply_override(
    override: dict,
    overrides: dict,
    hanzi: dict,
    keys: dict[str, KeyInfo] | None = None,
) -> None:
    """Validate and merge a single override into the overrides dict."""
    from triewubi.keys import KEYS as _DEFAULT_KEYS

    _keys = keys or _DEFAULT_KEYS

    char = override["char"]
    stem = override["stem"]
    position = override["position"]
    radical = override["radical"]
    # Validate position is in range
    if position < 0 or position >= len(stem):
        raise ValueError(f"position {position} out of range for stem '{stem}'")
    # Rule sentinels (e.g. __id_code__, __secondary_shape_filler__)
    # mark the position as explained by a rule, not a radical match.
    from triewubi.models import RULE_SENTINELS

    if radical in RULE_SENTINELS:
        entry: dict = {"radical": radical, "stroke_map": None}
        overrides.setdefault(char, {}).setdefault(stem, {})[str(position)] = entry
        return
    # Validate radical is in the key's radical set
    key_letter = stem[position]
    ki = _keys.get(key_letter)
    if ki is None:
        raise ValueError(f"unknown key '{key_letter}'")
    if radical not in ki.radicals:
        raise ValueError(
            f"radical '{radical}' not in KEYS['{key_letter}'].radicals"
        )
    # Merge — new format includes optional stroke map
    stroke_map = override.get("stroke_map")
    entry = {"radical": radical, "stroke_map": stroke_map}
    overrides.setdefault(char, {}).setdefault(stem, {})[str(position)] = entry


def _clear_override(data: dict, overrides: dict) -> None:
    """Remove a single override position from the overrides dict."""
    char = data["char"]
    stem = data["stem"]
    position = str(data["position"])
    char_overrides = overrides.get(char, {})
    stem_overrides = char_overrides.get(stem, {})
    stem_overrides.pop(position, None)
    # Clean up empty nesting
    if not stem_overrides:
        char_overrides.pop(stem, None)
    if not char_overrides:
        overrides.pop(char, None)


def create_app(
    versions: dict[str, VersionResources],
    default_version: str = "06",
) -> FastAPI:
    app = FastAPI(title="triewubi")

    @app.get("/health")
    def health():
        return {
            "status": "ok",
            "versions": {
                v: res.trie.root.count_reachable()
                for v, res in versions.items()
            },
        }

    @app.get("/")
    def root():
        return RedirectResponse(f"/wubi/{default_version}/")

    # Global state shared across all version closures
    _global_tui: dict = {"ws": None, "version": None, "epoch": 0}
    _all_viz_clients: dict[str, list] = {}

    for ver, res in versions.items():
        _mount_version(app, ver, res, _global_tui, _all_viz_clients)

    return app


def _mount_version(
    app: FastAPI,
    version: str,
    res: VersionResources,
    _global_tui: dict,
    _all_viz_clients: dict[str, list],
) -> None:
    """Mount all routes for a single Wubi version under /wubi/{version}/."""
    from triewubi.parsers import definition_overrides as _defov_mod
    from triewubi.parsers import match_overrides

    trie = res.trie
    _graphics = res.graphics
    _hanzi = res.hanzi
    _atlas = res.atlas
    _overrides = res.overrides
    _def_overrides: dict = res.definition_overrides or _defov_mod.load()
    trie.definition_overrides = _def_overrides
    _keys = res.keys
    _mnemonics = res.mnemonics
    prefix = f"/wubi/{version}"

    # Per-version mutable state. The Session is the single owner of
    # browsing state (code buffer + committed chars), shared by the TUI
    # and all browsers. It survives client reconnects.
    session = Session(trie)
    session_lock = asyncio.Lock()
    # Stroke-color/diagnostics enrichment is expensive; cache it keyed
    # on the session's committed revision counter.
    _enrich_cache: dict = {"rev": -1, "data": {}}
    viz_clients: list[WebSocket] = []
    _all_viz_clients[version] = viz_clients
    tui_ws: list[WebSocket | None] = [None]  # mutable container for TUI ws ref
    last_viz_payload: list[dict | None] = [None]  # broadcast replay cache

    async def _broadcast_to_viz(payload: dict) -> None:
        payload["epoch"] = _global_tui.get("epoch", 0)
        last_viz_payload[0] = payload
        dead: list[WebSocket] = []
        for ws in viz_clients:
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            viz_clients.remove(ws)

    async def _push_to_tui(payload: dict) -> None:
        """Push a message to the TUI WebSocket, crossing versions if needed."""
        gws = _global_tui.get("ws")
        if gws is None:
            return
        # Tag cross-version messages so the TUI knows to switch
        if _global_tui.get("version") != version:
            payload = {**payload, "version": version}
        try:
            await gws.send_json(payload)
        except Exception:
            _global_tui["ws"] = None
            _global_tui["version"] = None

    def _build_char_stems(committed: list[dict]) -> dict[str, str]:
        """Build per-character stem lookup from committed items."""
        char_stems: dict[str, str] = {}
        for item in committed:
            text = item.get("char", "")
            if len(text) == 1:
                char_stems[text] = item.get("stem", "") or item.get("code", "")
            else:
                for ch in text:
                    if ch not in char_stems:
                        entry = trie.char_index.get(ch)
                        if entry and entry.stem:
                            char_stems[ch] = entry.stem
                        elif entry:
                            char_stems[ch] = entry.code
        return char_stems

    def _compute_enrichment(force: bool = False) -> dict:
        """Stroke colors/diagnostics/annotations for the committed chars.

        Cached on session.committed_rev; `force` busts the cache (needed
        after override saves, which change colors without changing
        the committed list).
        """
        if force or _enrich_cache["rev"] != session.committed_rev:
            committed = session.committed
            char_stems = _build_char_stems(committed)
            _enrich_cache["data"] = {
                "committed_stroke_colors": compute_stroke_colors(
                    committed, _hanzi, _graphics, char_stems,
                    trie.overrides, keys=_keys,
                ),
                "committed_match_diagnostics": compute_match_diagnostics(
                    committed, _graphics, _hanzi, char_stems,
                    trie.overrides, keys=_keys,
                ),
                "committed_stroke_annotations": compute_stroke_annotations(
                    committed, _hanzi, _graphics, char_stems, keys=_keys,
                ),
            }
            _enrich_cache["rev"] = session.committed_rev
        return _enrich_cache["data"]

    def _enriched(env: dict, force: bool = False) -> dict:
        """Attach enrichment + provenance to a state envelope."""
        try:
            env.update(_compute_enrichment(force=force))
        except Exception:
            log.exception("enrichment_error")
        _inject_provenance(env["trie"].get("matches", []), _graphics, _overrides)
        _inject_provenance(env.get("committed", []), _graphics, _overrides)
        return env

    async def _apply(mutate, sender: str, force_enrich: bool = False) -> dict:
        """Run a Session mutation and fan out the result.

        The single state-change path: mutate, enrich, broadcast to
        browsers, push to the TUI (unless it sent the message — it gets
        the envelope as its direct response). The lock spans the whole
        sequence so a suspended broadcast can't interleave with another
        handler's mutation and leave a client on stale state.
        """
        async with session_lock:
            env = mutate()
            _global_tui["epoch"] = _global_tui.get("epoch", 0) + 1
            # Execute persistence effects the engine queued (it cannot
            # write files itself). Any executed effect forces enrichment
            # so the fan-out carries recolored strokes.
            effect_ran = False
            while session.pending_effects:
                eff = session.pending_effects.pop(0)
                try:
                    data = eff["data"]
                    if eff["kind"] == "save_override":
                        _apply_override(data, _overrides, _hanzi, keys=_keys)
                    elif eff["kind"] == "clear_override":
                        _clear_override(data, _overrides)
                    else:
                        raise ValueError(f"unknown effect kind {eff['kind']}")
                    match_overrides.save(_overrides, version=version)
                    trie.overrides = _overrides
                    effect_ran = True
                    log.info("session_effect", kind=eff["kind"], data=data)
                except Exception:
                    log.exception("session_effect_error", effect=eff)
                    env.setdefault("effect_errors", []).append(
                        f"{eff.get('kind', '?')} failed"
                    )
            if effect_ran:
                # Effects change trie.overrides, which feeds the ^D
                # labeling in the hotkey legend — recompute post-effect
                env["commands"] = session.commands()
            # Keep the engine's radical stroke counts fresh for the
            # highlighted key, so a later pick sizes its rows correctly
            if session.highlight_key and session.input_locked:
                ki = _keys.get(session.highlight_key)
                session.radical_stroke_counts = {
                    rad: (len(_graphics[rad].strokes) if rad in _graphics else 4)
                    for rad in (ki.radicals if ki else [])
                }
            _enriched(env, force=force_enrich or effect_ran)
            if session.code:
                payload = build_intermediate_payload(
                    env["trie"],
                    _atlas,
                    _graphics,
                    _hanzi,
                    highlighted_key=session.highlight_key,
                    overrides=_overrides,
                    keys=_keys,
                    mnemonic_items=_mnemonics,
                )
                payload["commands"] = env["commands"]
                await _broadcast_to_viz(payload)
            elif session.committed:
                await _broadcast_viz(
                    session.committed,
                    _build_char_stems(session.committed),
                    commands=env["commands"],
                )
            else:
                payload = build_intermediate_payload(
                    trie.state(""),
                    _atlas,
                    _graphics,
                    _hanzi,
                    overrides=_overrides,
                    keys=_keys,
                    mnemonic_items=_mnemonics,
                )
                payload["commands"] = env["commands"]
                await _broadcast_to_viz(payload)
            if sender != "tui":
                await _push_to_tui({"type": "state", "state": env})
            return env

    def _build_committed_payload(
        committed: list[dict],
        char_stems: dict[str, str] | None = None,
    ) -> dict:
        """Build enriched viz payload for committed characters."""
        payload = build_viz_payload(
            committed, _graphics, _hanzi, char_stems, _overrides,
            keys=_keys, mnemonic_items=_mnemonics,
        )
        # Enrich character cards with definition/pinyin/etymology
        for ch_viz in payload.get("characters", []):
            ch = ch_viz.get("char", "")
            if not ch:
                continue
            entry = trie.char_index.get(ch)
            if entry:
                d = entry.to_dict()
                if _def_overrides:
                    from triewubi.parsers.definition_overrides import (
                        apply_to_entry_dict,
                    )

                    apply_to_entry_dict(d, ch, _def_overrides)
                ch_viz["definition"] = d.get("definition", "")
                ch_viz["pinyin"] = d.get("pinyin", [])
                ch_viz["etymology_text"] = d.get("etymology_text", "")
                ch_viz["decomposition"] = d.get("decomposition", "")
                ch_viz["traditional"] = d.get("traditional")
        # For multi-char phrases, add phrase-level definition/pinyin
        if len(committed) == 1:
            text = committed[0].get("char", "")
            if len(text) > 1:
                phrase_entry = trie.phrase_index.get(text)
                if phrase_entry:
                    pd = phrase_entry.to_dict()
                    if _def_overrides:
                        from triewubi.parsers.definition_overrides import (
                            apply_to_entry_dict,
                        )

                        apply_to_entry_dict(pd, text, _def_overrides)
                    if pd.get("definition") or pd.get("pinyin"):
                        payload["phrase"] = {
                            "text": text,
                            "definition": pd.get("definition", ""),
                            "pinyin": pd.get("pinyin", []),
                        }
        return payload

    async def _broadcast_viz(
        committed: list[dict],
        char_stems: dict[str, str] | None = None,
        commands: list | None = None,
    ) -> None:
        payload = _build_committed_payload(committed, char_stems)
        if commands is not None:
            payload["commands"] = commands
        # Project session highlight + editing state into the payload
        # (the browser renders these; shapes match what the old
        # legend_highlight:/override_state: handlers produced)
        if session.highlight_key and session.highlight_index is not None:
            payload["legend_highlight"] = session.highlight_key.upper()
            payload["legend_highlight_index"] = session.highlight_index
            detail = _build_legend_detail(
                session.highlight_key,
                session.highlight_index,
                payload,
                _graphics,
                _hanzi,
                _overrides,
            )
            if detail:
                detail["editing_state"] = {
                    "mode": session.edit_mode,
                    "selected_radical": session.edit_radical,
                    "active_stroke": session.edit_active_row,
                    "stroke_inputs": list(session.edit_stroke_rows),
                    "pending_digit": session.edit_pending_digit,
                }
                payload["legend_detail"] = detail
        # Add selection info for digit-selected items
        for item in committed:
            select_key = item.get("select_key")
            if select_key:
                code = item.get("code", "")
                node = trie.lookup(code)
                if node and len(node.entries) > 1:
                    idx = int(select_key) - 1
                    cands = []
                    for e in node.entries[:9]:
                        ch = e.text
                        ge = _graphics.get(ch)
                        strokes = []
                        if ge:
                            for p in ge.strokes:
                                strokes.append({"path": p, "color": "#888"})
                        cands.append({"char": ch, "strokes": strokes})
                    # Highlight the selected candidate's strokes
                    if idx < len(cands) and cands[idx]["strokes"]:
                        for s in cands[idx]["strokes"]:
                            s["color"] = "#eee"
                    payload.setdefault("selections", []).append(
                        {
                            "select_key": select_key,
                            "candidates": cands,
                            "selected_index": idx,
                        }
                    )

        chars = [c.get("char", "") for c in committed]
        log.info(
            "broadcast_viz",
            version=version,
            chars=chars,
            viz_clients=len(viz_clients),
            characters=len(payload.get("characters", [])),
        )
        await _broadcast_to_viz(payload)

    def _build_legend_detail(
        key_letter: str,
        key_index: int,
        payload: dict,
        graphics: dict[str, GraphicsEntry],
        hanzi: dict[str, HanziEntry],
        overrides: dict,
    ) -> dict | None:
        """Build detail panel data for a highlighted legend key."""
        from triewubi.stroke_viz import keys_per_char

        ki = _keys.get(key_letter)
        if not ki:
            return None

        # Validate the index against the legend
        legend = payload.get("legend", [])
        if key_index < 0 or key_index >= len(legend):
            return None

        # Walk the session's committed chars to find the character and
        # stem for this legend position.
        _last_committed = session.committed
        _last_char_stems = _build_char_stems(session.committed)
        char = ""
        stem = ""
        stem_pos = 0
        pos = 0
        for item in _last_committed:
            text = item.get("char", "")
            item_stem = _last_char_stems.get(text, "") if len(text) == 1 else ""
            if len(text) == 1 and item_stem:
                for sp, k in enumerate(item_stem):
                    if pos == key_index:
                        char = text
                        stem = item_stem
                        stem_pos = sp
                        break
                    pos += 1
                if char:
                    break
            else:
                # Phrase: each character contributes some keys
                kpc = keys_per_char(text, len(item.get("code", "")))
                for ci, indices in enumerate(kpc):
                    for ki_idx in indices:
                        if pos == key_index:
                            ch = text[ci] if ci < len(text) else ""
                            char = ch
                            stem = _last_char_stems.get(ch, "")
                            stem_pos = ki_idx
                            break
                        pos += 1
                    if char:
                        break
                if char:
                    break

        if not char:
            return None

        color = COLORS[key_index] if key_index < len(COLORS) else GRAY

        # Build char strokes with median data
        char_strokes = []
        ge = graphics.get(char)
        if ge:
            for i, path in enumerate(ge.strokes):
                median = ge.medians[i] if i < len(ge.medians) else []
                char_strokes.append({"path": path, "median": median})

        # Check for existing override at this position
        pos_override = overrides.get(char, {}).get(stem, {}).get(str(stem_pos))
        # Also collect all overrides for this char+stem
        all_overrides = overrides.get(char, {}).get(stem, {})

        # Build stroke data for each radical candidate
        radical_stroke_data: dict[str, list[dict]] = {}
        for rad in ki.radicals:
            rge = graphics.get(rad)
            if rge:
                rad_strokes = []
                for ri, rpath in enumerate(rge.strokes):
                    rmedian = rge.medians[ri] if ri < len(rge.medians) else []
                    rad_strokes.append({"path": rpath, "median": rmedian})
                radical_stroke_data[rad] = rad_strokes
            else:
                radical_stroke_data[rad] = []

        return {
            "key": key_letter.upper(),
            "color": color,
            "char": char,
            "stem": stem,
            "stem_position": stem_pos,
            "key_index": key_index,
            "zone": ki.zone,
            "radical_candidates": ki.radicals,
            "radical_stroke_data": radical_stroke_data,
            "char_strokes": char_strokes,
            "total_stroke_count": len(char_strokes),
            "existing_override": pos_override,
            "all_overrides": all_overrides or None,
        }

    # ---- Routes ----

    @app.get(prefix + "/", response_class=HTMLResponse)
    def viz_page(response: Response):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        return VIZ_HTML

    @app.websocket(prefix + "/ws")
    async def ws_endpoint(websocket: WebSocket):
        await websocket.accept()
        # Track global TUI; notify old version's viz clients on switch
        old_tui_version = _global_tui.get("version")
        _global_tui["ws"] = websocket
        _global_tui["version"] = version
        tui_ws[0] = websocket
        if old_tui_version and old_tui_version != version:
            old_viz = _all_viz_clients.get(old_tui_version, [])
            dead: list[WebSocket] = []
            for ws in old_viz:
                try:
                    await ws.send_json({"type": "version_switch", "version": version})
                except Exception:
                    dead.append(ws)
            for ws in dead:
                old_viz.remove(ws)
        _global_tui["epoch"] = _global_tui.get("epoch", 0) + 1
        log.info("ws_connect", version=version, endpoint=prefix + "/ws")
        # No session reset here: the shared session survives TUI
        # reconnects (a browser may have built the current state).
        try:
            while True:
                msg = await websocket.receive_text()
                _global_tui["epoch"] = _global_tui.get("epoch", 0) + 1
                # --- browse messages: routed through the shared Session ---
                if len(msg) == 1 and msg.isalpha():
                    log.debug("ws_msg", type="key", key=msg)
                    env = await _apply(lambda: session.key(msg), "tui")
                    await websocket.send_json(env)
                elif msg == "backspace":
                    log.debug("ws_msg", type="backspace")
                    env = await _apply(session.backspace, "tui")
                    await websocket.send_json(env)
                elif len(msg) == 1 and msg in "123456789":
                    log.debug("ws_msg", type="digit", key=msg)
                    env = await _apply(lambda: session.digit(msg), "tui")
                    await websocket.send_json(env)
                elif msg == "space":
                    log.debug("ws_msg", type="space")
                    env = await _apply(session.space, "tui")
                    await websocket.send_json(env)
                elif msg == "enter":
                    log.debug("ws_msg", type="enter")
                    env = await _apply(session.enter, "tui")
                    await websocket.send_json(env)
                elif msg == "up" or msg == "left":
                    env = await _apply(lambda: session.arrow(-1), "tui")
                    await websocket.send_json(env)
                elif msg == "down" or msg == "right":
                    env = await _apply(lambda: session.arrow(1), "tui")
                    await websocket.send_json(env)
                elif msg == "escape":
                    env = await _apply(session.escape, "tui")
                    await websocket.send_json(env)
                elif msg == "ctrl_d":
                    env = await _apply(session.ctrl_d, "tui")
                    await websocket.send_json(env)
                elif msg == "0":
                    env = await _apply(session.zero, "tui")
                    await websocket.send_json(env)
                elif msg == ",":
                    env = await _apply(session.comma, "tui")
                    await websocket.send_json(env)
                elif msg.startswith("highlight:"):
                    hl_key = msg[10:].strip().lower()
                    env = await _apply(lambda: session.set_highlight(hl_key), "tui")
                    await websocket.send_json(env)
                elif msg.startswith("edit:"):
                    parts = msg[5:].split(":")
                    if len(parts) == 2 and parts[1].isdigit():
                        ek, ei = parts[0].lower(), int(parts[1])
                        env = await _apply(lambda: session.edit(ek, ei), "tui")
                    else:
                        env = session.state()
                    await websocket.send_json(env)
                elif msg.startswith("pick:"):
                    body = msg[5:]
                    if body.isdigit():
                        env = await _apply(lambda: session.pick(int(body)), "tui")
                    else:
                        env = session.state()
                    await websocket.send_json(env)
                elif msg == "reset":
                    log.debug("ws_msg", type="reset")
                    env = await _apply(session.reset, "tui")
                    await websocket.send_json(env)
                elif msg == "refresh":
                    log.debug("ws_msg", type="refresh")
                    env = await _apply(session.state, "tui", force_enrich=True)
                    await websocket.send_json(env)
                elif msg == "state":
                    # Read-only query: no broadcast, no push
                    await websocket.send_json(_enriched(session.state()))
                elif msg.startswith("navigate:"):
                    nav_path = msg[9:]
                    log.info("ws_msg", type="navigate", path=nav_path)
                    env = await _apply(lambda: session.navigate(nav_path), "tui")
                    await websocket.send_json(env)
                elif msg.startswith("save_override:"):
                    try:
                        override = json.loads(msg[14:])
                        _apply_override(override, _overrides, _hanzi, keys=_keys)
                        match_overrides.save(_overrides, version=version)
                        trie.overrides = _overrides
                        log.info("save_override", version=version, override=override)
                        await websocket.send_json({"ok": True})
                    except Exception:
                        log.exception("save_override_error")
                        await websocket.send_json({"error": "invalid override"})
                    continue
                elif msg.startswith("clear_override:"):
                    try:
                        data = json.loads(msg[15:])
                        _clear_override(data, _overrides)
                        match_overrides.save(_overrides, version=version)
                        trie.overrides = _overrides
                        log.info("clear_override", version=version, data=data)
                        await websocket.send_json({"ok": True})
                    except Exception:
                        log.exception("clear_override_error")
                        await websocket.send_json({"error": "invalid clear_override"})
                    continue
                elif msg.startswith("save_definition:"):
                    try:
                        data = json.loads(msg[16:])
                        _def_overrides["replace"][data["text"]] = data["definition"]
                        _defov_mod.save(_def_overrides)
                        trie.definition_overrides = _def_overrides
                        log.info("save_definition", text=data["text"])
                        await websocket.send_json({"ok": True})
                    except Exception:
                        log.exception("save_definition_error")
                        await websocket.send_json({"error": "invalid save_definition"})
                    continue
                elif msg.startswith("clear_definition:"):
                    try:
                        data = json.loads(msg[17:])
                        _def_overrides["replace"].pop(data["text"], None)
                        _defov_mod.save(_def_overrides)
                        trie.definition_overrides = _def_overrides
                        log.info("clear_definition", text=data["text"])
                        await websocket.send_json({"ok": True})
                    except Exception:
                        log.exception("clear_definition_error")
                        await websocket.send_json({"error": "invalid clear_definition"})
                    continue
                elif msg.startswith("deprecate_definition:"):
                    try:
                        data = json.loads(msg[21:])
                        _def_overrides["deprecate"][data["text"]] = data["source"]
                        _defov_mod.save(_def_overrides)
                        trie.definition_overrides = _def_overrides
                        log.info("deprecate_definition", text=data["text"])
                        await websocket.send_json({"ok": True})
                    except Exception:
                        log.exception("deprecate_definition_error")
                        await websocket.send_json({"error": "invalid deprecate_definition"})
                    continue
                elif msg.startswith("clear_deprecation:"):
                    try:
                        data = json.loads(msg[18:])
                        _def_overrides["deprecate"].pop(data["text"], None)
                        _defov_mod.save(_def_overrides)
                        trie.definition_overrides = _def_overrides
                        log.info("clear_deprecation", text=data["text"])
                        await websocket.send_json({"ok": True})
                    except Exception:
                        log.exception("clear_deprecation_error")
                        await websocket.send_json({"error": "invalid clear_deprecation"})
                    continue
                elif msg.startswith("save_etymology:"):
                    try:
                        data = json.loads(msg[15:])
                        _def_overrides["etymology_replace"][data["text"]] = data["etymology"]
                        _defov_mod.save(_def_overrides)
                        trie.definition_overrides = _def_overrides
                        log.info("save_etymology", text=data["text"])
                        await websocket.send_json({"ok": True})
                    except Exception:
                        log.exception("save_etymology_error")
                        await websocket.send_json({"error": "invalid save_etymology"})
                    continue
                elif msg.startswith("clear_etymology:"):
                    try:
                        data = json.loads(msg[16:])
                        _def_overrides["etymology_replace"].pop(data["text"], None)
                        _defov_mod.save(_def_overrides)
                        trie.definition_overrides = _def_overrides
                        log.info("clear_etymology", text=data["text"])
                        await websocket.send_json({"ok": True})
                    except Exception:
                        log.exception("clear_etymology_error")
                        await websocket.send_json({"error": "invalid clear_etymology"})
                    continue
                elif msg.startswith("resolve:"):
                    text = msg[8:]
                    resolved = trie.resolve(text)
                    _inject_provenance(resolved, _graphics, _overrides)
                    log.info(
                        "ws_msg",
                        type="resolve",
                        text=text,
                        resolved=[r.get("char", "") for r in resolved],
                    )
                    await websocket.send_json({"resolved": resolved})
                    continue
                else:
                    log.debug("ws_msg", type="unknown", msg=msg)
        except WebSocketDisconnect:
            tui_ws[0] = None
            if _global_tui.get("version") == version:
                _global_tui["ws"] = None
                # Keep _global_tui["version"] so the next connect can
                # detect a version switch and notify viz clients.
            log.info("ws_disconnect", version=version, endpoint=prefix + "/ws")

    @app.websocket(prefix + "/ws/viz")
    async def viz_ws_endpoint(websocket: WebSocket):
        await websocket.accept()
        viz_clients.append(websocket)
        log.info("viz_connect", version=version, total_viz_clients=len(viz_clients))
        try:
            # Replay last known state so reconnecting browsers are in sync.
            # Always include the current epoch so the browser has a fresh
            # timestamp for any subsequent navigate messages.
            cur_epoch = _global_tui.get("epoch", 0)
            if last_viz_payload[0] is not None:
                replay = {
                    **last_viz_payload[0],
                    "epoch": cur_epoch,
                    "commands": session.commands(),
                }
                await websocket.send_json(replay)
            else:
                # No activity yet — show overview of all 25 keys
                initial = build_intermediate_payload(
                    trie.state(""),
                    _atlas,
                    _graphics,
                    _hanzi,
                    overrides=_overrides,
                    keys=_keys,
                    mnemonic_items=_mnemonics,
                )
                initial["epoch"] = cur_epoch
                initial["commands"] = session.commands()
                await websocket.send_json(initial)
            while True:
                msg = await websocket.receive_text()
                if msg.startswith("save_override:"):
                    try:
                        override = json.loads(msg[14:])
                        _apply_override(override, _overrides, _hanzi, keys=_keys)
                        match_overrides.save(_overrides, version=version)
                        trie.overrides = _overrides
                        log.info("viz_save_override", version=version, override=override)
                        await websocket.send_json({"ok": True})
                    except Exception:
                        log.exception("viz_save_override_error")
                        await websocket.send_json({"error": "invalid override"})
                elif msg.startswith("clear_override:"):
                    try:
                        data = json.loads(msg[15:])
                        _clear_override(data, _overrides)
                        match_overrides.save(_overrides, version=version)
                        trie.overrides = _overrides
                        log.info("viz_clear_override", version=version, data=data)
                        await websocket.send_json({"ok": True})
                    except Exception:
                        log.exception("viz_clear_override_error")
                        await websocket.send_json({"error": "invalid clear_override"})
                elif msg.startswith("save_definition:"):
                    try:
                        data = json.loads(msg[16:])
                        _def_overrides["replace"][data["text"]] = data["definition"]
                        _defov_mod.save(_def_overrides)
                        trie.definition_overrides = _def_overrides
                        log.info("viz_save_definition", text=data["text"])
                        await websocket.send_json({"ok": True})
                    except Exception:
                        log.exception("viz_save_definition_error")
                        await websocket.send_json({"error": "invalid save_definition"})
                elif msg.startswith("clear_definition:"):
                    try:
                        data = json.loads(msg[17:])
                        _def_overrides["replace"].pop(data["text"], None)
                        _defov_mod.save(_def_overrides)
                        trie.definition_overrides = _def_overrides
                        log.info("viz_clear_definition", text=data["text"])
                        await websocket.send_json({"ok": True})
                    except Exception:
                        log.exception("viz_clear_definition_error")
                        await websocket.send_json({"error": "invalid clear_definition"})
                elif msg.startswith("save_etymology:"):
                    try:
                        data = json.loads(msg[15:])
                        _def_overrides["etymology_replace"][data["text"]] = data["etymology"]
                        _defov_mod.save(_def_overrides)
                        trie.definition_overrides = _def_overrides
                        log.info("viz_save_etymology", text=data["text"])
                        await websocket.send_json({"ok": True})
                    except Exception:
                        log.exception("viz_save_etymology_error")
                        await websocket.send_json({"error": "invalid save_etymology"})
                elif msg.startswith("clear_etymology:"):
                    try:
                        data = json.loads(msg[16:])
                        _def_overrides["etymology_replace"].pop(data["text"], None)
                        _defov_mod.save(_def_overrides)
                        trie.definition_overrides = _def_overrides
                        log.info("viz_clear_etymology", text=data["text"])
                        await websocket.send_json({"ok": True})
                    except Exception:
                        log.exception("viz_clear_etymology_error")
                        await websocket.send_json({"error": "invalid clear_etymology"})
                elif msg.startswith("navigate:"):
                    rest = msg[9:]
                    # Parse optional epoch prefix: "navigate:{epoch}:{path}"
                    parts = rest.split(":", 1)
                    if len(parts) == 2 and parts[0].isdigit():
                        msg_epoch, path = int(parts[0]), parts[1]
                    else:
                        msg_epoch, path = 0, rest
                    # Reject stale navigates (browser hasn't seen latest TUI state)
                    if msg_epoch < _global_tui.get("epoch", 0):
                        log.debug(
                            "stale_navigate",
                            msg_epoch=msg_epoch,
                            state_epoch=_global_tui.get("epoch", 0),
                        )
                        continue
                    await _apply(lambda: session.navigate(path), "viz")
                    log.info("navigate_broadcast", version=version, path=path)
                elif len(msg) == 1 and msg.isalpha():
                    log.debug("viz_keystroke", key=msg)
                    await _apply(lambda: session.key(msg), "viz")
                elif msg == "backspace":
                    log.debug("viz_keystroke", key="backspace")
                    await _apply(session.backspace, "viz")
                elif len(msg) == 1 and msg in "123456789":
                    log.debug("viz_keystroke", key=msg)
                    await _apply(lambda: session.digit(msg), "viz")
                elif msg == "space":
                    log.debug("viz_keystroke", key="space")
                    await _apply(session.space, "viz")
                elif msg == "enter":
                    log.debug("viz_keystroke", key="enter")
                    await _apply(session.enter, "viz")
                elif msg == "up" or msg == "left":
                    log.debug("viz_keystroke", key=msg)
                    await _apply(lambda: session.arrow(-1), "viz")
                elif msg == "down" or msg == "right":
                    log.debug("viz_keystroke", key=msg)
                    await _apply(lambda: session.arrow(1), "viz")
                elif msg == "escape":
                    log.debug("viz_keystroke", key="escape")
                    await _apply(session.escape, "viz")
                elif msg == "ctrl_d":
                    log.debug("viz_keystroke", key="ctrl_d")
                    await _apply(session.ctrl_d, "viz")
                elif msg == "0":
                    log.debug("viz_keystroke", key="0")
                    await _apply(session.zero, "viz")
                elif msg == ",":
                    log.debug("viz_keystroke", key=",")
                    await _apply(session.comma, "viz")
                elif msg.startswith("highlight:"):
                    hl_key = msg[10:].strip().lower()
                    log.debug("viz_keystroke", key=f"highlight:{hl_key}")
                    await _apply(lambda: session.set_highlight(hl_key), "viz")
                elif msg.startswith("edit:"):
                    parts = msg[5:].split(":")
                    if len(parts) == 2 and parts[1].isdigit():
                        ek, ei = parts[0].lower(), int(parts[1])
                        log.info("viz_edit", key=ek, index=ei)
                        await _apply(lambda: session.edit(ek, ei), "viz")
                elif msg.startswith("pick:"):
                    body = msg[5:]
                    if body.isdigit():
                        log.info("viz_pick", n=int(body))
                        await _apply(lambda: session.pick(int(body)), "viz")
        except WebSocketDisconnect:
            if websocket in viz_clients:
                viz_clients.remove(websocket)
            log.info("viz_disconnect", version=version, total_viz_clients=len(viz_clients))

    @app.get(prefix + "/{path:path}", response_class=HTMLResponse)
    def viz_page_with_path(path: str, response: Response):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        return VIZ_HTML
