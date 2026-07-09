# triewubi — Architecture

## What this is

A Wubi input method trie browser for learning. Supports Wubi 86, 98,
and 06 (default). Two processes plus an optional browser companion:

- **`triewubi`** — Primary entry point. Starts the server in the background,
  then connects the TUI client. Accepts positional init arg and client flags
  directly (e.g. `triewubi 一无是处 -j`). Default port: 8686.
  `-b`/`--browser` switches to the STATIC browser-only mode instead
  (no server, no TUI — the engine runs as Haxe-compiled JS in the page;
  see `agent_primers/publishing_modes.md`).
- **`triewubi-ctl serve`** — FastAPI/uvicorn server that loads source files
  at startup, builds an in-memory prefix trie, and exposes it over WebSocket.
  Also serves a browser-based stroke visualizer at `GET /`.
- **`triewubi-ctl client`** — Textual TUI that connects to the server. Each
  keystroke queries the trie and the full screen updates to show what that
  keystroke means structurally, what characters match, and what branches remain.
- **Browser (`http://host:8686/`)** — Shows committed characters with
  animated, color-coded strokes. Supports URL-based navigation: paths like
  `/一`, `/一针见血`, `/ggll`, `/ggll2` resolve directly to committed views.
  See `agent_primers/stroke_viz.md` for details.

## Module map

```
triewubi/
  cli.py          Two entry points:
                  main() — standalone command for `triewubi`, starts server
                    in background + connects client. Accepts positional init,
                    -b/-j/-c/-q/--port/--log directly.
                  app — Typer app for `triewubi-ctl`. Commands: serve, client,
                    build-atlas, build-definitions, build-glyphwiki,
                    build-related, merge-graphics, missing-graphics, stats,
                    compare-definitions, derive-radicals,
                    inspect-radicals, radical-coverage.
  server.py       FastAPI app with /ws, /ws/viz, GET /, GET /{path}, and /health.
                  Includes self-contained HTML/CSS/JS for the browser viz.
                  Catch-all GET route serves the same HTML for any URL path.
  radical_matching.py  Identifies which specific radical from each key's set
                  is used by a character. Bottom-up trie aggregation for
                  live_radicals. See agent_primers/live_radicals.md.
  trie.py         In-memory prefix trie (TrieNode, WubiTrie, build()).
                  Internal nodes use dataclasses. state() returns plain dicts.
                  TrieNode.live_radicals tracks narrowed radical sets.
  keys.py         Wubi 06 key layout: 25 keys → zones, radicals, mnemonics.
                  describe_input_for_char() narrows radicals for known chars.
                  Pure data + functions, no I/O.
  models.py       Pydantic v2 models (ScreenState, TrieState, CandidateMatch,
                  etc.). Single source of truth for what the screen shows.
                  render_buffer(), render_screen(), model_dump_json() for
                  the three exit modes. KeyDetail has is_id_code/id_code_label
                  for identification codes. SelectionDetail on InputMeaning
                  tracks digit-selection from multiple candidates.
                  ScreenState.highlight_key tracks the currently highlighted
                  key letter (unified: works as branch preview in intermediate
                  view, legend highlight in committed view).
  client.py       Textual TUI. All render functions take ScreenState and
                  return Rich markup strings. WubinspectApp manages the
                  websocket connection and keystroke handling. Sends commit
                  messages to the server for browser viz broadcast.
                  Unified highlight system: Shift+letter sets highlight_key,
                  arrows cycle it. In intermediate view → sends preview:{key}.
                  In committed view → sends legend_highlight:{key} and shows
                  radical candidates in the candidates pane.
                  Version switching: Ctrl+W then 1=86, 2=98, 3=06. Closes
                  the current WebSocket, reconnects to the new version's
                  endpoint, and re-resolves any committed characters.
  stroke_viz.py   Stroke coloring logic. Maps wubi keystrokes → decomposition
                  components → stroke colors. Classifies stroke types from
                  median data. Pure functions, no I/O.
  build_recommendations.py  Pre-computes homophone and variant relationships
                  between characters. Output merged into related.json.
  build_graph.py  Pre-computes structural relationships: component/component-of
                  (IDS decomposition), phonetic/semantic (pictophonetic etymology),
                  etymology (CJK chars from ideographic/pictographic hints),
                  in-phrase (phrases containing a character). Output merged
                  into related.json. See client.py render_related() for display.
  parsers/
    wubi_dict.py      Parses rime-format wubi.dict.yaml → list[WubiEntry]
    wb_spelling.py    Parses wb_spelling.dict.yaml → dict[str, SpellingEntry]
    makemeahanzi.py   Parses dictionary.txt → dict[str, HanziEntry]
                      Parses graphics.txt → dict[str, GraphicsEntry]
    cedict.py         Parses CC-CEDICT via pycccedict → dict[str, CedictEntry]
    match_overrides.py  Loads/saves match_overrides.json — manual radical match
                      overrides for cases where automated identification fails.
                      See agent_primers/live_radicals.md "Match overrides".
    radical_atlas.py  Builds/reads the radical atlas. build_atlas() produces
                      per-radical SVG stroke data from makemeahanzi.
                      write_atlas() serializes to NDJSON. parse() reads back.
                      See agent_primers/radical_atlas.md for details.
    glyphwiki.py      Converts GlyphWiki KAGE data to GraphicsEntry objects.
                      load_dump() reads dump_newest_only.txt. convert_character()
                      renders via kage-engine Serif font, transforms coords
                      (200×200 y-down → 1024×1024 y-up). Serif produces
                      calligraphic filled outlines natively. Medians from
                      KAGE control points. See agent_primers/graphics_pipeline.md.
tests/
  test_trie.py        21 tests: trie structure, lookups, enrichment, pydantic
                      round-trips. Loads real source data.
  test_stroke_viz.py  53 tests: stroke classification, coloring logic,
                      key-per-char assignment, component expansion,
                      key-face detection, annotations, end-to-end payloads.
  test_radical_atlas.py  16 tests: bbox, IDS parsing, completeness, stroke
                      counts, coordinate bounds. Loads real source data.
```

## Data flow

```
Source files ──parse──→ WubiTrie (in memory)
                            │
Client ──ws keystroke──→ Server ──trie.state()──→ dict ──ws json──→ Client
                                                                      │
                                                          TrieState.model_validate()
                                                                      │
                                                                 ScreenState
                                                                      │
                                                           render_*() functions
                                                                      │
                                                              Textual widgets
```

The trie returns plain dicts (fast, no pydantic overhead at build time).
The client validates them into pydantic models at the boundary. The same
ScreenState is used for all three exit serializations (buffer, screen text, JSON).

## WebSocket protocol

### TUI → Server (`/ws`)

- `a`-`y`: append to code buffer
- `backspace`: remove last character
- `reset`: clear buffer
- `commit:[...]`: clear buffer + broadcast viz state to browsers.
  Payload is JSON array of `{char, code, stem}` objects representing
  all currently committed characters.
- `preview:{key}`: highlight a branch key in the intermediate browser viz
- `legend_highlight:{key}`: highlight a legend row in committed browser viz.
  Triggers detail panel with radical candidates and numbered character strokes.
  Empty key clears the highlight.
- `save_override:{json}`: save a manual radical match override. Payload is
  `{char, stem, position, radical}`. Validates, merges into live overrides,
  persists to `match_overrides.json`, and updates the trie.
- `resolve:{text}`: resolve hanzi/code string to characters

### TUI hotkeys (client-side only, no server messages)

- `Ctrl+W` then `1`/`2`/`3`: switch Wubi version (86/98/06). Closes the
  current WebSocket, updates the URL to `/wubi/{version}/ws`, reconnects,
  and re-resolves committed characters via `resolve:`. Any other key or
  `Escape` after `Ctrl+W` cancels the switch.

### Server → TUI (pushed)

The server pushes messages to the TUI when the browser initiates state
changes. Pushed messages have a `"type"` field to distinguish them from
responses. The TUI drains these via non-blocking `recv(timeout=0)` on a
300ms timer.

- `{"type": "navigate", "resolved": [...]}`: browser navigated to a new
  URL path. `resolved` contains the same item dicts as `resolve:` responses
  (empty list for root/overview). The TUI updates its committed chars.
- `{"type": "keystroke", "key": "..."}`: browser sent a keystroke. The TUI
  processes it as if the user typed it locally.

### Browser → Server (`/ws/viz`)

- `navigate:{path}`: resolve a URL path to a view. Empty path → 25-key
  overview (intermediate). Non-empty path → `trie.resolve(path)` →
  committed view. Works for both wubi codes (`ggll`, `ggll2`) and hanzi
  (`一`, `一针见血`). **Broadcasts** to all viz clients and pushes
  `navigate` to the TUI. Sent on page load (non-empty path) and popstate.
- `a`-`y`, `backspace`, `1`-`9`, `space`, `enter`: browser keystrokes.
  Forwarded to the TUI as `{"type": "keystroke"}` pushes. The TUI
  processes them and the resulting trie state / commit broadcasts flow
  back to all browsers.

Server responds with a JSON object (shape matches `TrieState` model):
```json
{
  "input": "ag",
  "input_meaning": {"keys": [...], "narrative": "..."},
  "matches": [{"text": "七", "code": "ag", "weight": 20, ...}],
  "branches": {"n": {"count": 45, "top": [...], "key_info": {...}}},
  "total_reachable": 312
}
```

## Key design choices

- **No database.** Source files are parsed at startup into in-memory dicts.
  The trie IS the storage. SQLite would be warranted when adding poetry/
  chengyu/sentence data (hundreds of thousands of rows needing full-text search).
- **Server is stateful per-connection.** Each WebSocket connection maintains
  its own code buffer. This is intentional — the server tracks the buffer
  so the client can send single keystrokes rather than full prefixes.
- **Enrichment is best-effort.** Not every character has spelling or hanzi
  data. Multi-character phrases never do (those dicts are single-char only).
  Missing data produces None/empty fields, not errors.
- **Client manages committed characters locally.** The server only knows
  about the current code buffer. The committed output line (green text)
  and the backspace-decompose behavior are purely client-side. The client
  sends a `commit:` message (replacing `reset`) so the server can relay
  committed state to browser viz clients.
