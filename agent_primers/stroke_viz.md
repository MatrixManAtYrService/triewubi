# Stroke Visualization — Design & Rationale

## What it does

When a user commits a character or phrase in the TUI, a browser page at
`http://host:port/` shows each character with its strokes drawn in
stroke order, colored by which wubi keystroke they correspond to. A legend
below shows the key's radicals with zone-matching strokes highlighted.

## The data chain: wubi keystroke → colored stroke

This is the core insight. Three independent data sources connect to make
stroke coloring work:

```
wubi code "ai"          makemeahanzi dictionary.txt    makemeahanzi graphics.txt
─────────────           ───────────────────────────    ─────────────────────────
key A → radicals        东 decomposition: ⿻七小        东 strokes: [5 SVG paths]
  [工,戈,七,艹,匚]      东 matches: [[0],[0],[1],[1],[1]]  东 medians: [5 centerlines]
key I → radicals
  [水,氵,小]
```

The mapping chain:

1. **Wubi code → radicals.** Each key position in the code selects a
   radical from that key's set (keys.py). Key A has [工,戈,七,艹,匚].

2. **Decomposition → components.** dictionary.txt gives each character's
   IDS decomposition. 东 = ⿻七小 → two top-level components: 七 and 小.

3. **Matches → stroke-to-component mapping.** The `matches` field maps
   each stroke index to a path through the decomposition tree. For 东:
   `[[0],[0],[1],[1],[1]]` means strokes 0-1 belong to component 0 (七)
   and strokes 2-4 belong to component 1 (小).

4. **Components → keys → colors.** Only the keys the user actually
   typed get colors.  Colors answer "which keystroke caused this stroke?"
   — blue for the first typed key, orange for the second, etc.  Strokes
   not covered by any typed key are gray.

5. **Component expansion.** When a typed key's stem position maps to a
   top-level component, *all* strokes of that component are colored —
   not just the sub-portion the stem algorithm assigned to that position.
   For 奇 (⿱大可, stem `dskj`) typed as `ds` in a phrase: D→大 (all
   blue), S→可 (all orange, even though stem positions 2-3 also touch 可).

6. **Graphics → SVG.** graphics.txt provides the actual SVG path data
   for each stroke, plus median (centerline) coordinates for animation.

## Key design decisions

### Single sequential algorithm

There is one stroke coloring algorithm (no fallback paths). It uses the
`matches` data directly from makemeahanzi:

1. **No keys** → all strokes gray
2. **Key-face** (stem is `xxxx`, e.g. 大 = dddd) → all strokes get
   the single key's color
3. **Atomic** (all matches null, e.g. 人) → strokes split proportionally
   across keys
4. **Normal** → group strokes by `matches[i][0]` (top-level component),
   distribute keys to components in order, sub-split multi-key components
   via `matches[i][0:2]`

We do NOT try to match key radicals against decomposition component names.
That would be fragile — the decomposition vocabulary and the wubi radical
vocabulary don't always use the same names.

### Typed-key-only coloring

Colors only appear for keys the user actually typed. The full stem is
used internally to assign strokes to positions, but only positions
corresponding to typed keys are colored. Untyped positions are gray.

For a single-char shortcode 呈 (typed `kg`, stem `kgf`): K and G are
colored, F's strokes are gray. For the full code `kgf`: all 3 colors.

For a 4-char phrase, each character gets one typed key → one color
(plus gray for parts not covered by that key's component).

### Component expansion (`_expand_active_by_component`)

When a typed key activates a stem position, all stem positions sharing
the same top-level component inherit that color. This prevents
half-colored components when a stem splits one component across multiple
positions. Example: 奇 (⿱大可, stem `dskj`) with 2 typed keys D,S —
S maps to stem position 1 which touches 可, so positions 2,3 (also 可)
get S's color too.

### Null matches inherit from neighbors

The `matches` field sometimes contains `null` entries — strokes that
aren't mapped to any component (connecting strokes, or unknown parts like
the `？` in 巨 → ⿷匚？). Neighbor inheritance always runs, filling
gaps from the nearest non-null neighbor stroke.

### Per-stroke annotations

Each stroke gets a dict annotation explaining its color assignment:
- `key`: which key letter (e.g. "K")
- `key_index`: position in the code
- `component`: top-level IDS component name
- `reason`: human-readable explanation

Special reasons: "key-face radical on key D", "atomic character, strokes
split across keys", "inherited from neighboring stroke".

### Phrase key assignment

For multi-character phrases, wubi assigns keys to characters per these
rules (implemented in `keys_per_char()`):
- 1-char: all keys → char
- 2-char: keys 0,1 → char 0; keys 2,3 → char 1
- 3-char: key 0 → char 0; key 1 → char 1; keys 2,3 → char 2
- 4+ char: key 0 → char 0; key 1 → char 1; key 2 → char 2; key 3 → last char

Each character is rendered independently with its assigned keys' colors.
For 复员 (code `tjkm`): 复 gets blue+orange, 员 gets teal+magenta.
For 不可或缺 (code `dsar`): each char gets one color (blue, orange,
teal, magenta) since each gets exactly one typed key.

### Atomic characters

Characters with decomposition `？` (like 人) have all-null matches. These
are colored entirely with the first assigned key's color rather than gray.

## Legend — radical narrowing and identification codes

The legend shows each key's radicals as small SVGs.  **When
`identify_live_radicals()` narrows a key to specific radicals, the legend
shows only those** — not the full set.  This is critical for teaching which
radical was used.  See `agent_primers/live_radicals.md` for the design
principle.

Identification code positions (trailing stem keys that encode structure ×
zone, not radicals) show a text label like "id code: top-bottom + dot/press"
instead of the radical grid.  These render at full color/opacity — the code
is still meaningful, just not structural.

When a character was digit-selected from multiple candidates sharing the
same code, a selection row appears below the legend showing SVG drawings
of all candidates (selected one bright, others dimmed).

### Legend highlighting and detail panel

The TUI sends `legend_highlight:{key}` when the user Shift+presses a letter
in committed view. The browser highlights that legend row (others dimmed)
and shows a detail panel below with:
- The character's strokes with numbered labels at each stroke's first median point
- A grid of radical candidates from `KEYS[key].radicals`
- A save button that sends `save_override:` to persist the selection

The `legend_detail` field in the viz payload carries: key, color, char, stem,
key_index, radical_candidates, char_strokes (with median data), and any
existing_override.

### Stroke classification

Only strokes matching the key's zone type (横/竖/撇/点/折) are colored;
others are gray. This visually explains *why* a radical lives on a
particular key.

Classification uses the median (centerline) data from graphics.txt:

1. **Turn detection (zone 5, 折):** Two checks:
   - Sharp turns: any point where the angle between adjacent segments > 60°
   - Gradual turns: first-half vs second-half direction differs by > 60°
     (catches strokes like 七's 竖弯钩 where the bend is spread over
     many points)

2. **Short strokes → dot (zone 4):** Total displacement < 150 units

3. **Direction-based classification:**
   - |dx| > |dy| × 1.5 → horizontal (zone 1)
   - |dy| > |dx| × 1.5 → vertical (zone 2)
   - dx < 0 → left-falling (zone 3, 撇)
   - dx > 0 → dot/press (zone 4, 点/捺)

Coordinate note: makemeahanzi uses y-increasing-upward. "Moving down" means
dy < 0 in the median data.

The classifier is heuristic and not perfect for every edge case, but works
well for the common radicals shown in the legend.

## Animation

Each stroke animates as a "drawing" effect using:
- The stroke's filled outline as a `<clipPath>`
- The median converted to an SVG path (`M x0 y0 L x1 y1 ...`)
- A thick (150px) stroke on the median path in the character's color
- `stroke-dasharray`/`stroke-dashoffset` CSS transition to reveal it

Strokes appear at 50% opacity immediately (ghost/preview), then the
animation draws over them at full opacity. Each stroke is staggered by
`STROKE_DURATION + STROKE_GAP` seconds. For multi-character phrases, the
animation chains across characters on first render but replays
independently per character on click.

## Architecture: bidirectional state sync

```
TUI                          Server                      Browser
 │                            │                            │
 │──keystroke (a-y)────────→ │                            │
 │←─trie state json──────── │──intermediate payload────→ │
 │                            │                            │
 │──commit:[{char,code,      │                            │
 │   stem},...] ───────────→ │──build_viz_payload()       │
 │←─trie state (reset)───── │──committed payload───────→ │
 │                            │                            │
 │                            │  ←── navigate:{path} ──── │ (URL/link/popstate)
 │←─{type:navigate}───────── │──committed payload───────→ │ (broadcast to all)
 │                            │                            │
 │                            │  ←── keystroke (a-y etc) ─ │ (browser keydown)
 │←─{type:keystroke}───────── │                            │
 │──keystroke (a-y)────────→ │                            │ (TUI processes,
 │←─trie state json──────── │──intermediate payload────→ │  normal flow)
```

The TUI and browser are fully synchronized. Any input from either
surface flows through the server:

- **TUI keystrokes** update the trie and broadcast intermediate/committed
  state to all browsers.
- **Browser keystrokes** are forwarded to the TUI as `{type: keystroke}`
  pushes; the TUI processes them normally, producing the same broadcasts.
- **Browser navigation** (URL changes, character links, popstate) resolves
  via the trie and broadcasts to all clients including the TUI.

The TUI drains server-pushed messages via non-blocking `recv(timeout=0)`
on a 300ms timer. Pushes that arrive during a synchronous `_send()` call
are queued in `_deferred_pushes` and processed on the next drain cycle.

## URL-based navigation

The browser URL reflects the current view state and supports direct navigation:

| URL path | Content |
|---|---|
| `/` | All 25 keys (intermediate overview) |
| `/ggll` | Committed view for 一 (first candidate at that code) |
| `/ggll2` | Committed view for 来来回回 (second candidate) |
| `/一` | Committed view for 一 |
| `/一针见血` | Committed view for 一针见血 |

All non-empty paths go through `trie.resolve()`, which handles both wubi
codes (with optional digit selectors) and hanzi uniformly. The catch-all
`GET /{path}` route serves the same HTML; the JS sends `navigate:{path}`
over the WebSocket on connect, and the server responds with the resolved
payload. URL updates use `history.replaceState` (not `pushState`) since
TUI-driven updates are state reflections, not user navigation actions.

### Character info links

In the browser's character info panel, each character name is a clickable
link to `/{char}`. Clicking sends `navigate:{char}` which broadcasts to
all clients — the browser updates its view and the TUI receives a
`{type: navigate}` push with the resolved character data.

## Phrase info display

For multi-character phrases (e.g. 式子), `_build_committed_payload()` adds
a `phrase` field to the viz payload with the phrase-level definition and
pinyin (from `trie.phrase_index`). The browser renders this centered above
the per-character info, in a larger font to distinguish it from individual
character breakdowns.

Per-character info boxes are laid out side-by-side in a CSS grid (one column
per character) so they align with their respective stroke cards.

## Compact legend layout

When all legend entries are fully narrowed (each showing a single radical,
rule, or id_code) and no legend highlight is active, `#main-row` gets the
`compact-legend` CSS class. This switches the layout from stacked
(legend below characters) to side-by-side (legend left, characters right)
for a more compact view. When the user begins editing (Shift+highlight),
the class is removed and the legend returns below to accommodate the
radical grid and stroke mapping editor.

The HTML structure is: `#char-info` → `#main-row` (contains `#legend` +
`#container`). The `#main-row` wrapper is a flex column by default,
switching to flex row when `.compact-legend` is applied.

## Module map

```
stroke_viz.py     Coloring logic. Pure functions, no I/O.
                  _assign_strokes_to_keys() — core sequential algorithm
                  _expand_active_by_component() — propagates typed-key colors
                    across entire components
                  _annotate_strokes() — per-stroke reason dicts
                  compute_stroke_colors() — 1-based color indices for JSON
                  compute_stroke_annotations() — annotation dicts for JSON
                  build_viz_payload() / build_char_viz() — hex colors for browser
                  classify_stroke(), keys_per_char()

server.py         VIZ_HTML constant (self-contained HTML/CSS/JS page).
                  GET /{path} catch-all serves VIZ_HTML for any URL.
                  /ws/viz WebSocket for browser push. commit: handler on /ws.
                  navigate: handler on /ws/viz resolves paths via trie.resolve()
                  and responds with committed payload (no broadcast/mutation).
                  _build_committed_payload() helper shared by broadcast and navigate.
                  Computes stroke_colors, stroke_annotations, match_diagnostics
                  on commit and includes them in the response.
                  legend_highlight: handler enriches committed payload with
                  legend_detail. save_override: handler on both /ws and
                  /ws/viz validates, merges, and persists overrides.
                  _build_legend_detail() and _apply_override() helpers.

models.py         CommittedChar has stroke_colors, stroke_annotations,
                  match_diagnostics fields for JSON output.

makemeahanzi.py   GraphicsEntry dataclass + parse_graphics() for graphics.txt.
                  HanziEntry now includes matches field.

client.py         _send_commit() sends committed state on select/backspace.
                  CommittedChar carries stem, stroke_annotations.
                  Unified highlight: _send_highlight() sends preview: or
                  legend_highlight: depending on _in_committed_view.
                  _render_legend_highlight_detail() shows radical candidates
                  in the TUI candidates pane when legend highlighting.
```

## Colors

The four-color palette is colorblind-safe (Wong palette):
- `#0077BB` blue
- `#EE7733` orange
- `#009988` teal
- `#CC3377` magenta

Gray for unmatched strokes: `#888888`
Purple `#9933CC`: "needs override" badge (`?`) — shown next to any character
that has no entry in `match_overrides.json` for its char+stem. Appears in
both committed and intermediate views (center candidates and preview
candidates). Indicates the character's stroke coloring is purely algorithmic
and hasn't been manually verified/corrected.

## Testing

`tests/test_stroke_viz.py` covers:
- Key-per-char assignment for 1/2/3/4+ character phrases
- Component-to-color mapping (normal, atomic, null matches)
- Key-face character detection and single-color assignment
- Stroke classification with synthetic and real median data
- End-to-end payload building with real graphics + dictionary data
- Legend zone-aware coloring verification
- Per-stroke annotations (component names, key-face, atomic, identification codes)

## Match overrides and split-color strokes

### Override-driven stroke assignment

When `match_overrides.json` has an entry for a character+stem (or
phrase+stem), those overrides *replace* the algorithmic assignments.
Each override position maps a stem position → radical → `stroke_map`,
where `stroke_map[i]` lists the character stroke indices that correspond
to radical stroke `i`.

Override strokes are pinned: non-overridden strokes become gray so the
proportional-split fallback doesn't bleed through
(`build_char_viz()` line ~1144).

### Phrase-level overrides

Multi-character phrases can have overrides keyed by the full phrase text
(e.g. `"式子"`) rather than individual characters.  These are looked up
in `_collect_item_matches()` and remapped from global stem positions to
per-character local positions before being passed to `build_char_viz()`.

Zone-grey filtering for phrase overrides uses
`_zone_grey_from_overrides()` in `radical_matching.py`, which checks
each radical stroke's zone against the key's zone — mirroring the
per-character `get_zone_grey_strokes()`.

### Split-color strokes (multiple keys → one stroke)

When two stem positions share the same stroke (via `stroke_map`),
`build_char_viz()` accumulates both positions into the assignment list
for that stroke.  The resulting `colors` field on the stroke dict becomes
a list of hex colors (e.g. `["#009988", "#CC3377"]`).

In the browser, split-color strokes render with a **bullseye pattern**:
concentric rings of alternating color using an SVG `<radialGradient>`
centered at (500, 500) with hard stops (no blending).  This avoids the
geometry issues that arise from trying to clip or split the stroke path
along the median.  Both the ghost fill and the animated median stroke
use the same pattern, so the stroke appears in its final colors from
the start (matching single-color stroke behavior).

The `makeBullseyePattern()` function in `viz.js` and `_bullseye()` in
`dump_svg.py` create matching radial gradients.

### Zone filtering for colored strokes

Only strokes whose zone matches the key's zone get color — others are
gray.  This applies to both single-color and split-color strokes.
The zone check uses the *radical's* stroke classification (not the
character's), so the character view matches the legend.

### Debug SVG output

`twctl dump-svg TEXT CODE [-o PATH]` generates a static SVG replicating
the browser's rendering (including split-color bullseye patterns).
Useful for inspecting stroke coloring without a running server.

## Potential improvements

- **Stroke classification.** The heuristic misclassifies some edge cases
  (e.g., short diagonal strokes as horizontal). Could train on labeled data
  or use the CJK stroke-type standards.
- **Identification code visualization.** The last key in a short code is
  often an identification code (识别码) encoding structure type × last
  stroke zone. This isn't visualized distinctly from radical keys.
- **makemeahanzi/graphics.txt coverage.** Only ~9K characters have stroke
  data. Characters outside this set get no visualization.
