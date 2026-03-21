from __future__ import annotations

import json
from pathlib import Path

import structlog
from fastapi import FastAPI, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse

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
from triewubi.trie import WubiTrie

log = structlog.get_logger()


_STATIC = Path(__file__).resolve().parent / "static"


def _build_viz_html() -> str:
    css = (_STATIC / 'viz.css').read_text()
    js = (_STATIC / 'viz.js').read_text()
    template = (_STATIC / 'viz.html').read_text()
    return template.replace('/* {{CSS}} */', css).replace('/* {{JS}} */', js)


VIZ_HTML = _build_viz_html()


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


def create_app(
    trie: WubiTrie,
    graphics: dict[str, GraphicsEntry] | None = None,
    hanzi: dict[str, HanziEntry] | None = None,
    atlas: dict[str, list[RadicalForm]] | None = None,
) -> FastAPI:
    from triewubi.parsers import match_overrides

    app = FastAPI(title="triewubi")
    _graphics = graphics or {}
    _hanzi = hanzi or {}
    _atlas = atlas or {}
    _overrides = match_overrides.load()
    viz_clients: list[WebSocket] = []
    tui_ws: list[WebSocket | None] = [None]  # mutable container for TUI ws ref
    last_viz_payload: dict | None = None
    last_committed: list[dict] = []
    last_char_stems: dict[str, str] = {}
    legend_highlight: dict[int, tuple[str, int]] = {}  # ws id → (key, index)

    @app.get("/health")
    def health():
        return {"status": "ok", "root_reachable": trie.root.count_reachable()}

    @app.get("/", response_class=HTMLResponse)
    def viz_page(response: Response):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        return VIZ_HTML

    async def _broadcast_to_viz(payload: dict) -> None:
        nonlocal last_viz_payload
        last_viz_payload = payload
        dead: list[WebSocket] = []
        for ws in viz_clients:
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            viz_clients.remove(ws)

    async def _push_to_tui(payload: dict) -> None:
        """Push a message to the TUI WebSocket if connected."""
        ws = tui_ws[0]
        if ws is None:
            return
        try:
            await ws.send_json(payload)
        except Exception:
            tui_ws[0] = None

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

    def _build_committed_payload(
        committed: list[dict],
        char_stems: dict[str, str] | None = None,
    ) -> dict:
        """Build enriched viz payload for committed characters."""
        payload = build_viz_payload(
            committed, _graphics, _hanzi, char_stems, _overrides
        )
        # Enrich character cards with definition/pinyin/etymology
        for ch_viz in payload.get("characters", []):
            ch = ch_viz.get("char", "")
            if not ch:
                continue
            entry = trie.char_index.get(ch)
            if entry:
                d = entry.to_dict()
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
    ) -> None:
        nonlocal last_committed, last_char_stems
        last_committed = committed
        last_char_stems = char_stems or {}
        payload = _build_committed_payload(committed, char_stems)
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
            chars=chars,
            viz_clients=len(viz_clients),
            characters=len(payload.get("characters", [])),
        )
        await _broadcast_to_viz(payload)

    @app.websocket("/ws")
    async def ws_endpoint(websocket: WebSocket):
        await websocket.accept()
        tui_ws[0] = websocket
        log.info("ws_connect", endpoint="/ws")
        buffer = ""
        try:
            while True:
                msg = await websocket.receive_text()
                committed_stroke_colors = None
                committed_match_diagnostics = None
                committed_stroke_annotations = None
                if msg == "backspace":
                    buffer = buffer[:-1]
                    log.debug("ws_msg", type="backspace", buffer=buffer)
                elif msg == "reset":
                    buffer = ""
                    log.debug("ws_msg", type="reset")
                elif msg.startswith("commit:"):
                    buffer = ""
                    try:
                        committed = json.loads(msg[7:])
                        log.info(
                            "ws_msg",
                            type="commit",
                            chars=[c.get("char", "") for c in committed],
                        )
                        char_stems = _build_char_stems(committed)
                        await _broadcast_viz(committed, char_stems)
                        committed_stroke_colors = compute_stroke_colors(
                            committed,
                            _hanzi,
                            _graphics,
                            char_stems,
                            trie.overrides,
                        )
                        committed_match_diagnostics = compute_match_diagnostics(
                            committed,
                            _graphics,
                            _hanzi,
                            char_stems,
                            trie.overrides,
                        )
                        committed_stroke_annotations = compute_stroke_annotations(
                            committed,
                            _hanzi,
                            _graphics,
                            char_stems,
                        )
                    except Exception:
                        log.exception("commit_error")
                elif msg.startswith("preview:"):
                    preview_key = msg[8:].strip().lower() or None
                    log.debug("ws_msg", type="preview", key=preview_key, buffer=buffer)
                    # Broadcast intermediate state with highlight to viz clients
                    if viz_clients:
                        response = trie.state(buffer)
                        intermediate = build_intermediate_payload(
                            response,
                            _atlas,
                            _graphics,
                            _hanzi,
                            highlighted_key=preview_key,
                            overrides=_overrides,
                        )
                        await _broadcast_to_viz(intermediate)
                    continue
                elif msg.startswith("legend_highlight:"):
                    hl_body = msg[17:].strip()
                    # Protocol: "legend_highlight:{key}:{index}" or
                    # "legend_highlight:" (clear)
                    hl_key = None
                    hl_index = None
                    if hl_body:
                        parts = hl_body.split(":")
                        hl_key = parts[0].lower() or None
                        if len(parts) > 1 and parts[1].isdigit():
                            hl_index = int(parts[1])
                    ws_id = id(websocket)
                    if hl_key is not None and hl_index is not None:
                        legend_highlight[ws_id] = (hl_key, hl_index)
                    else:
                        legend_highlight.pop(ws_id, None)
                    log.debug(
                        "ws_msg",
                        type="legend_highlight",
                        key=hl_key,
                        index=hl_index,
                    )
                    # Build detail and respond to TUI with radical stroke counts
                    detail = None
                    if (
                        hl_key
                        and hl_index is not None
                        and last_viz_payload
                        and last_viz_payload.get("characters")
                    ):
                        detail = _build_legend_detail(
                            hl_key,
                            hl_index,
                            last_viz_payload,
                            _graphics,
                            _hanzi,
                            _overrides,
                        )
                    # Respond to TUI with radical stroke counts
                    tui_resp: dict = {}
                    if detail:
                        rsc: dict[str, int] = {}
                        rsd = detail.get("radical_stroke_data", {})
                        for rad, strokes in rsd.items():
                            rsc[rad] = len(strokes)
                        tui_resp["radical_stroke_counts"] = rsc
                    await websocket.send_json(tui_resp)
                    # Re-broadcast committed view with highlight info
                    if (
                        viz_clients
                        and last_viz_payload
                        and last_viz_payload.get("characters")
                    ):
                        payload = dict(last_viz_payload)
                        if hl_key and hl_index is not None:
                            payload["legend_highlight"] = hl_key.upper()
                            payload["legend_highlight_index"] = hl_index
                            if detail:
                                payload["legend_detail"] = detail
                        else:
                            payload.pop("legend_highlight", None)
                            payload.pop("legend_highlight_index", None)
                            payload.pop("legend_detail", None)
                        await _broadcast_to_viz(payload)
                    continue
                elif msg.startswith("override_state:"):
                    # TUI sends editing state for browser mirroring
                    try:
                        edit_state = json.loads(msg[15:])
                    except Exception:
                        edit_state = {}
                    ws_id = id(websocket)
                    if (
                        viz_clients
                        and last_viz_payload
                        and last_viz_payload.get("characters")
                    ):
                        payload = dict(last_viz_payload)
                        hl_entry = legend_highlight.get(ws_id)
                        if hl_entry:
                            hl_key, hl_index = hl_entry
                            payload["legend_highlight"] = hl_key.upper()
                            payload["legend_highlight_index"] = hl_index
                            detail = _build_legend_detail(
                                hl_key,
                                hl_index,
                                payload,
                                _graphics,
                                _hanzi,
                                _overrides,
                            )
                            if detail:
                                detail["editing_state"] = edit_state
                                payload["legend_detail"] = detail
                        await _broadcast_to_viz(payload)
                    continue
                elif msg.startswith("save_override:"):
                    try:
                        override = json.loads(msg[14:])
                        _apply_override(override, _overrides, _hanzi)
                        match_overrides.save(_overrides)
                        # Update trie overrides too
                        trie.overrides = _overrides
                        log.info("save_override", override=override)
                        await websocket.send_json({"ok": True})
                    except Exception:
                        log.exception("save_override_error")
                        await websocket.send_json({"error": "invalid override"})
                    continue
                elif msg.startswith("clear_override:"):
                    try:
                        data = json.loads(msg[15:])
                        _clear_override(data, _overrides)
                        match_overrides.save(_overrides)
                        trie.overrides = _overrides
                        log.info("clear_override", data=data)
                        await websocket.send_json({"ok": True})
                    except Exception:
                        log.exception("clear_override_error")
                        await websocket.send_json({"error": "invalid clear_override"})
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
                elif len(msg) == 1 and msg.isalpha():
                    buffer += msg.lower()
                    log.debug("ws_msg", type="key", key=msg, buffer=buffer)
                else:
                    log.debug("ws_msg", type="unknown", msg=msg)
                    continue
                response = trie.state(buffer)
                _inject_provenance(
                    response.get("matches", []), _graphics, _overrides
                )
                if committed_stroke_colors is not None:
                    response["committed_stroke_colors"] = committed_stroke_colors
                if committed_match_diagnostics is not None:
                    response["committed_match_diagnostics"] = (
                        committed_match_diagnostics
                    )
                if committed_stroke_annotations is not None:
                    response["committed_stroke_annotations"] = (
                        committed_stroke_annotations
                    )
                await websocket.send_json(response)
                # Broadcast intermediate state to viz clients (skip on commit,
                # which has its own broadcast via _broadcast_viz)
                if not msg.startswith("commit:") and viz_clients:
                    intermediate = build_intermediate_payload(
                        response,
                        _atlas,
                        _graphics,
                        _hanzi,
                        overrides=_overrides,
                    )
                    await _broadcast_to_viz(intermediate)
        except WebSocketDisconnect:
            tui_ws[0] = None
            log.info("ws_disconnect", endpoint="/ws")

    @app.websocket("/ws/viz")
    async def viz_ws_endpoint(websocket: WebSocket):
        await websocket.accept()
        viz_clients.append(websocket)
        log.info("viz_connect", total_viz_clients=len(viz_clients))
        try:
            # Replay last known state so reconnecting browsers are in sync
            if last_viz_payload is not None:
                await websocket.send_json(last_viz_payload)
            else:
                # No TUI activity yet — show overview of all 25 keys
                initial = build_intermediate_payload(
                    trie.state(""),
                    _atlas,
                    _graphics,
                    _hanzi,
                    overrides=_overrides,
                )
                await websocket.send_json(initial)
            while True:
                msg = await websocket.receive_text()
                if msg.startswith("save_override:"):
                    try:
                        override = json.loads(msg[14:])
                        _apply_override(override, _overrides, _hanzi)
                        match_overrides.save(_overrides)
                        trie.overrides = _overrides
                        log.info("viz_save_override", override=override)
                        await websocket.send_json({"ok": True})
                    except Exception:
                        log.exception("viz_save_override_error")
                        await websocket.send_json({"error": "invalid override"})
                elif msg.startswith("clear_override:"):
                    try:
                        data = json.loads(msg[15:])
                        _clear_override(data, _overrides)
                        match_overrides.save(_overrides)
                        trie.overrides = _overrides
                        log.info("viz_clear_override", data=data)
                        await websocket.send_json({"ok": True})
                    except Exception:
                        log.exception("viz_clear_override_error")
                        await websocket.send_json({"error": "invalid clear_override"})
                elif msg.startswith("navigate:"):
                    path = msg[9:]
                    if not path:
                        # Root → show all 25 keys overview
                        payload = build_intermediate_payload(
                            trie.state(""),
                            _atlas,
                            _graphics,
                            _hanzi,
                            overrides=_overrides,
                        )
                        await _broadcast_to_viz(payload)
                        await _push_to_tui({
                            "type": "navigate",
                            "resolved": [],
                        })
                    else:
                        resolved = trie.resolve(path)
                        char_stems = _build_char_stems(resolved)
                        await _broadcast_viz(resolved, char_stems)
                        _inject_provenance(resolved, _graphics, _overrides)
                        await _push_to_tui({
                            "type": "navigate",
                            "resolved": resolved,
                        })
                    log.info("navigate_broadcast", path=path)
                elif len(msg) == 1 and msg.isalpha():
                    # Browser keystroke — forward to TUI for processing
                    log.debug("viz_keystroke", key=msg)
                    await _push_to_tui({
                        "type": "keystroke",
                        "key": msg.lower(),
                    })
                elif msg == "backspace":
                    log.debug("viz_keystroke", key="backspace")
                    await _push_to_tui({
                        "type": "keystroke",
                        "key": "backspace",
                    })
                elif msg in "123456789":
                    log.debug("viz_keystroke", key=msg)
                    await _push_to_tui({
                        "type": "keystroke",
                        "key": msg,
                    })
                elif msg == "space" or msg == "enter":
                    log.debug("viz_keystroke", key=msg)
                    await _push_to_tui({
                        "type": "keystroke",
                        "key": msg,
                    })
        except WebSocketDisconnect:
            if websocket in viz_clients:
                viz_clients.remove(websocket)
            log.info("viz_disconnect", total_viz_clients=len(viz_clients))

    def _apply_override(override: dict, overrides: dict, hanzi: dict) -> None:
        """Validate and merge a single override into the overrides dict."""
        from triewubi.keys import KEYS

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
        ki = KEYS.get(key_letter)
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

    def _build_legend_detail(
        key_letter: str,
        key_index: int,
        payload: dict,
        graphics: dict[str, GraphicsEntry],
        hanzi: dict[str, HanziEntry],
        overrides: dict,
    ) -> dict | None:
        """Build detail panel data for a highlighted legend key."""
        from triewubi.keys import KEYS
        from triewubi.stroke_viz import keys_per_char

        ki = KEYS.get(key_letter)
        if not ki:
            return None

        # Validate the index against the legend
        legend = payload.get("legend", [])
        if key_index < 0 or key_index >= len(legend):
            return None

        # Use last_committed + last_char_stems to find the character and stem
        # for this legend position.  The legend is built from stems, so walk
        # the committed items' stems to map legend position → (char, stem, pos_in_stem).
        char = ""
        stem = ""
        stem_pos = 0  # position of this key within the stem
        pos = 0
        for item in last_committed:
            text = item.get("char", "")
            item_stem = last_char_stems.get(text, "") if len(text) == 1 else ""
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
                code = item.get("code", "")
                for ci, indices in enumerate(kpc):
                    for ki_idx in indices:
                        if pos == key_index:
                            ch = text[ci] if ci < len(text) else ""
                            char = ch
                            stem = last_char_stems.get(ch, "")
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
        # Also collect all overrides for this char+stem (for showing all
        # already-assigned strokes across all positions)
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

    @app.get("/{path:path}", response_class=HTMLResponse)
    def viz_page_with_path(path: str, response: Response):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        return VIZ_HTML

    return app
