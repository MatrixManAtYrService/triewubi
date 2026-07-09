# Publishing Modes — Server+TUI vs. Static Browser-Only

triewubi ships in two modes that share one engine and one browser UI.
This exists to support crowd-sourced data gathering: casual visitors
browse a read-only GitHub Pages site instantly; contributors clone the
repo, run the local mode, make edits, and send PRs that update the
public site.

| | Server mode (`tw`) | Static mode (`tw --browser`) |
|---|---|---|
| Engine | Python `Session` (`triewubi/engine.py`) inside the FastAPI server | Same logic, Haxe port compiled to JS (`haxe/src/twengine/`), running in the page |
| Transport | WebSocket `/wubi/{ver}/ws` (TUI) and `/ws/viz` (browser) | `local_transport.js` calls the engine in-process, fetches static JSON artifacts |
| UI | Textual TUI + optional attached browser tabs, all in lockstep | Browser only |
| Writes | Yes — overrides/definitions persist to `triewubi/data/**` | No — everything frozen at build time |
| Deploy | Local only | `site/` directory, GitHub Pages-ready |

Same keystrokes drive both (letters, digits, arrows, space/enter,
shift+letter highlight, navigate). The browser renderer (`viz.js`) is
byte-identical across modes; only the transport behind it differs.

## Server mode (read-write)

`tw` spawns `twctl serve` and connects the TUI. Browsers attach at
`http://127.0.0.1:8686/wubi/06/`. All interactive state lives in the
server-side `Session` — every client sees every mutation. `tw --next`
jumps to the most frequent unmapped character and opens a browser tab
(the editing workflow — it always uses this mode, never static).
Override edits flow through `Session.pending_effects` and are persisted
by the server into `data/{ver}/match_overrides.json` etc.

## Static mode (read-only)

`tw --browser` serves the prebuilt `site/` directory with a dumb stdlib
file server (`twctl pages serve`) and opens the browser. No FastAPI, no
WebSocket, no TUI. If `site/manifest.json` is missing it builds first;
`--rebuild` forces a rebuild. `tw --browser` with `-c/-q/-j` errors
(headless modes need the server).

The file server — and GitHub Pages via the `404.html` copy — serves the
version's `index.html` for any unresolved `/wubi/{ver}/...` path, so
deep links like `/wubi/06/工` work (viz.js then issues a `navigate:`).

### Build pipeline

```
twctl pages build [--out site] [--version 06] [--skip-haxe]
```

1. Compiles `haxe haxe/js.hxml` → `haxe/output/engine.js` (~32 KB,
   stock `-js` target, no haxelib deps) → `site/assets/engine.js`.
2. Loads the exact same resources as `twctl serve` (shared
   `cli._load_versions()`).
3. Emits artifacts via `triewubi/pages_build.py`:

```
site/
  index.html                  meta-refresh → wubi/06/
  404.html                    copy of 06 index (Pages SPA fallback)
  manifest.json               stamp (cache-buster) + shard lists
  assets/engine.js
  assets/graphics/{hh}.json   raw strokes+medians per char (shared)
  assets/defs/{hh}.json       definition/pinyin/etymology per text (shared)
  wubi/{ver}/
    index.html                viz.html + viz.css + viz.js inlined, plus
                              TW_STATIC bootstrap + local_transport.js
    trie.json                 lean trie: nodes {e,c,n,lr}, explicit cx/px
                              indexes, "im" side-table (see below)
    keys.json                 key table + radical/mnemonic stroke data,
                              strokes carry classified zone ints
    overrides.json            frozen match_overrides
    cards/{hh}.json           precomputed viz cards per "text|stem"
```

Shard key `{hh}` = first code point >> 8, hex. Takes ~3–4 min for all
three versions; ~500 MB raw (fits Pages' 1 GB; served gzipped).

### What runs in JS vs. what is precomputed

The Haxe engine (`twengine`) ports only `Session` + the trie walk
(`state`/`lookup`/`resolve`/`branches_summary`). Everything expensive
or algorithm-heavy is precomputed by the existing Python code at build
time:

- **`im` side-table** (in trie.json): the `describe_input_for_char`
  narrowing — live radicals per key, id-code positions/labels, phrase
  per-key-index narrowing — keyed `"text|stem"`. This is why
  `radical_matching` needs no JS port.
- **Cards** (`cards/{hh}.json`): per committed `(text, stem-or-code)`,
  the stripped single-item `build_viz_payload` output (per-stroke
  colors; paths/medians re-hydrated from graphics shards) plus
  `assign` position-lists (the `_assign_strokes_to_keys` /
  `_inherit_neighbors` results for center candidates, previews, and
  branch targets at each depth).
- **keys.json**: radical/mnemonic strokes with classified zone ints;
  client colors `zone == key.zone ? color : gray`, reproducing the
  server's zone-aware coloring for any palette position.

`local_transport.js` assembles the same intermediate/committed payload
shapes the server builds (`stroke_viz.build_intermediate_payload`,
`server._build_committed_payload` + `_broadcast_viz`, incl.
legend_detail and selections) from engine envelopes + fetched shards,
then hands them to the shared `handleEnvelope` in viz.js. Shards are
cached in-memory and prefetched for ring targets after each render.

## The transport seam (viz.js)

```js
const transport = (window.TW_STATIC && window.createLocalTransport)
    ? window.createLocalTransport(window.TW_STATIC, handleEnvelope)
    : createWsTransport(handleEnvelope);
```

Both implement `{start, isOpen, send(msg), navigate(path)}`. Server
pages never include `local_transport.js`, so server behavior is
unchanged. `_vPrefix` is parsed un-anchored (`(.*\/wubi\/\d{2})\//`) so
the site works under a project-Pages base path (`/<repo>/wubi/06/`).

## Parity contract

`tests/test_engine_parity.py` is the oracle keeping the Python and JS
engines in lockstep: it serializes the test trie fat (entries carry
full `to_dict()` output), compiles the Haxe engine, runs ~26 wire-
message scripts through both via `tests/js_engine_harness.mjs` (node),
and compares full JSON envelopes. `commands` is excluded (read-only
build intentionally omits editor hotkeys) and `edit_*` fields are
pinned to empty constants.

**If you change `engine.py` or `trie.py` browse behavior, you must port
the change to `haxe/src/twengine/` or this suite fails.** Write-path
changes (override editor, pending_effects) don't need porting — the
static engine stubs them (`edit`/`pick`/`ctrl_d` are accepted but
state-preserving).

## Gotchas for porters

- The Haxe package is `twengine`, NOT `triewubi.*` — `haxe/build.hxml`'s
  `--macro include("triewubi")` would sweep new `triewubi.*` modules
  into the Reflaxe→Python compile (see `haxe_extraction.md`).
- Hanzi include astral-plane chars: JS strings are UTF-16, so all text
  iteration/length in ported code must be code-point aware
  (`Ids.splitChars`; `Trie.charLen`). `PhraseKeys.keysPerChar` uses
  UTF-16 length — call it through `Api.keysPerCharCount(charCount, n)`.
- Python `dict.get(k)` misses emit JSON `null`; JS `undefined` fields
  are DROPPED by `JSON.stringify`. Use `Trie.nullField` for fields the
  Python side always includes (etymology, traditional).
- Never build ordered output from Haxe `Map` iteration — sort
  explicitly everywhere Python sorts (`branches_summary`,
  `collect_entries`, `_highlightable_keys`).
- `char_index`/`phrase_index` are serialized explicitly because their
  construction order depends on dict-file insertion order.

## Verifying changes

- `nix develop --command uv run pytest tests/test_engine_parity.py
  tests/test_pages_build.py tests/test_viz_js.py` — engine parity,
  artifact schemas, JS syntax.
- Headless glue smoke: stub `fetch`/`window` in node, load
  `assets/engine.js` + `local_transport.js`, drive wire messages, and
  assert payload shapes (see the harness pattern in
  `tests/js_engine_harness.mjs`; a fuller example lived in the session
  scratchpad as `lt_smoke.mjs`).
- `twctl pages serve` + curl: index 200, `trie.json` 200, SPA fallback
  on `/wubi/06/工`.

## Not yet done

- GitHub Actions workflow to build + deploy `site/` to Pages.
- Card slimming (phrase cards dominate the ~500 MB raw size).
- Browser edit UI ("suggest this edit") for contributors who prefer
  the browser — server already accepts `save_*` on `/ws/viz`.
- `triewubi/generated/` (Reflaxe→Python output) is still not imported
  by the live Python code — the hand copies in `stroke_viz.py` /
  `radical_matching.py` remain the source of truth on that side.
