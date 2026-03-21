# Live Radicals — Narrowing Hints as You Type

## What it does

Each wubi key maps to several radicals (e.g. key A has 工 戈 七 艹 匚 廿 廾 匸 牙 弋).
When the UI shows available branches, it used to display the entire radical set for
each key.  **Live radicals** narrows this: at each trie node, only the radicals
that are actually used by characters reachable from that branch are shown.

Example: at prefix `"ag"`, branch A has only **艹** live (1 of 10).  The other
9 radicals from key A don't appear in any character reachable via `"aga..."`.

## How it works

### Radical identification (`radical_matching.py`)

For each single character with a stem, `identify_live_radicals()` determines
which specific radical from each key's set was used:

0. **Manual overrides**: If `overrides` dict has an entry for this char+stem,
   those position→radical mappings are applied first (before any algorithm).
   See "Match overrides" section below.

1. **Key-face characters** (stem = `xxxx`): The character itself is the radical.
   Only recorded if the character is in `KEYS[x].radicals`.

2. **IDS decomposition match**: Parse top-level components from makemeahanzi's
   `decomposition` field.  Match each component (in stem order) against the
   corresponding key's radical list.

3. **Recursive match**: If a component isn't directly in the radical list,
   decompose it one level further and check sub-components.

4. **Fallback**: Characters without decomposition data are checked against
   each stem key's radical list directly (catches simple radicals like 人, 大).

### Match overrides (`parsers/match_overrides.py`)

Wubi sometimes matches shapes *within* radicals rather than whole radicals.
The automated algorithm can't detect these because the decomposition data
doesn't capture sub-radical shape matching. When unmatched, the browser legend
shows ALL radicals for a key instead of narrowing to 1.

Manual overrides fix this. Data lives in `triewubi/data/match_overrides.json`:

```json
{
  "黄": {
    "amwu": {
      "0": {"radical": "艹", "strokes": [0, 1]}
    }
  }
```

Structure: `char → stem → position (as string) → {"radical": str, "strokes": [int] | null}`.
The `strokes` field lists 0-based stroke indices that belong to this radical (used for
per-stroke coloring). `null` means stroke assignment is unspecified.

Legacy format (`"0": "艹"` — position → radical string) is normalized on load.

Position is the
0-based stem index. The radical must be in `KEYS[stem[position]].radicals`.

Overrides are:
- Loaded at startup in `server.py:create_app()` and `cli.py` commands
- Threaded through `identify_live_radicals()`, `compute_trie_live_radicals()`,
  `describe_input_for_char()`, `build_viz_payload()`, and `trie.build()` via
  an `overrides: dict | None = None` parameter
- Stored on `WubiTrie.overrides` for use by `trie.state()` and `trie.resolve()`
- Editable from the browser via a `save_override:` WebSocket message that
  validates and merges the override, saves to disk, and updates the live trie

### Trie aggregation (`trie.py`)

`compute_trie_live_radicals()` walks the trie bottom-up after `build()`:

- **Leaf entries**: identified radicals from each character's stem
- **Internal nodes**: union of all children's live_radicals
- **Overrides**: passed through from `trie.build(overrides=...)` to every
  `identify_live_radicals()` call

Result: `TrieNode.live_radicals = {key_letter: {radical, ...}}`

### Wire format

`branches_summary()` includes `live_radicals: list[str]` in each branch dict
when narrowing is available.  The `BranchInfo` pydantic model carries this
to the client.

### Per-character filtering (`keys.py`)

`describe_input_for_char(prefix, char, hanzi, overrides)` builds a
`describe_input` result with `live_radicals` set on each `KeyDetail`.  Used by
`trie.state()` when there's a single match, and by `trie.resolve()` for
headless output. The `KeyDetail` pydantic model carries
`live_radicals: list[str] | None`.

### UI consumption — design principle

**Always prefer showing only the relevant radicals.** When live_radicals
narrows a key's radical set, every surface should show only the matched
radical(s) — not the full list.  This is the primary way triewubi teaches
which radical was used for each keystroke.  Falling back to the full list
is acceptable only when no narrowing data is available.

- **TUI** (`client.py`): `render_branches()` shows `live_radicals` instead of
  the full radical list when available.  `render_input_meaning()` shows only
  the matched radical(s) per key when a character is uniquely determined.
  Identification code positions show `id code: {structure} + {zone}` instead
  of radicals.
- **Browser** (`stroke_viz.py`): The committed-character legend in
  `build_viz_payload()` filters both `radicals_viz` and `mnemonic_groups`
  to only the matched radicals when `identify_live_radicals()` narrows the
  set.  `build_intermediate_payload()` filters the ring radicals to only
  include live ones.  Identification code positions show a text label instead
  of the radical grid.
- **Text output** (`models.py`): `render_screen()` uses `live_radicals` when
  available for the input meaning display.

### Digit selection

When multiple characters share the same code (and sometimes the same stem),
digit selection is the only disambiguation.  All surfaces show a selection
indicator: the candidates with the selected one emphasized and others dimmed.

- **TUI/text**: `SelectionDetail` on `InputMeaning` — e.g. `1. 贡 (貢)`
- **Browser**: `selections` array in viz payload — SVG stroke drawings of
  each candidate, selected one bright, others dimmed
- **`inspect-radicals`**: digit suffix (e.g. `amu1`) selects a candidate and
  shows its specific radicals instead of the branch table

`CommittedChar.select_key` tracks whether digit selection was used.  This
affects backspace behavior (restores full code rather than removing last
letter) and the commit payload (includes `select_key` for browser viz).

### Two-digit radical selection (override editor)

When editing radical overrides in the TUI, radical candidates are numbered
for selection.  When there are **fewer than 10 candidates**, pressing a digit
selects immediately.  When there are **10 or more candidates**, the TUI uses
a two-stage input:

1. Pressing a digit sets it as a **pending digit** (highlighted in the
   browser badge with `.pending` class).
2. From the pending state:
   - **Enter** confirms the single digit (e.g. press `1`, Enter → selects #1)
   - **Second digit** combines (e.g. press `1`, `0` → selects #10)
   - **Backspace** cancels the pending digit

State tracked in `WubinspectApp._override_pending_digit`.  The browser
sidebar hint updates to show the pending state.

### Phrase-level overrides in the legend

Overrides can be stored at two levels:

- **Per-character**: `overrides[char][char_stem][stem_pos]` — position is
  0-based within that character's stem keys.
- **Per-phrase**: `overrides[phrase_text][phrase_stem][global_pos]` — position
  is 0-based across the entire phrase stem (e.g. for "式子"/"aabb",
  position 2 is the first key of 子).

`build_viz_payload()` checks per-character overrides first, then falls back
to phrase-level overrides using the global position `i` in the stem.  This
ensures the legend narrows correctly when overrides were saved from the
phrase view.

### Identification codes (识别码)

When a character has fewer radicals than stem positions, trailing positions
are identification codes encoding structure type × last stroke zone — not
radicals.  `KeyDetail.is_id_code` and `KeyDetail.id_code_label` flag these.
All surfaces show a descriptive label (e.g. "id code: top-bottom + dot/press")
instead of the radical list.

Detection uses `_id_code_keys(stem, n_components)` from `stroke_viz.py` and
the IDS operator from the decomposition to determine structure type.

### CLI tools

- **`triewubi-ctl inspect-radicals [prefix]`** — Shows live_radicals for each
  branch at a given trie prefix.  Shows the narrowed vs full radical set, count,
  and top matches.  Supports digit suffix (e.g. `amu1`) to select a candidate
  and show its specific radicals and identification codes.
- **`triewubi-ctl radical-coverage`** — Reports how many single characters have
  identified radicals (fully matched, partially matched, no match) and the
  overall stem position match rate.  Use `--unmatched` to list characters with
  no radical match.

## Coverage and improvement paths

### Current coverage: 29% partial, 0.5% full (makemeahanzi only)

As of `triewubi-ctl radical-coverage`: 143 characters (0.5%) have all stem
positions identified, 7,835 (28.5%) have at least one position identified,
and 19,551 (71%) have no match.  Overall stem position match rate: 11.9%.

Radical identification depends on IDS decomposition data, which currently
comes only from makemeahanzi's `dictionary.txt` (~9,500 characters).  For the
remaining ~18K characters, `live_radicals` can't identify specific radicals
and falls back to showing the full set.

In practice, coverage is better than 35% for the radicals that matter most:
makemeahanzi covers virtually all GB2312 characters (~6,700 common chars).
Narrowing is most valuable at shallow trie depths (1-2 keys typed) where
these common characters dominate.

### Improvement path 1: wb_spelling PUA component mapping

**Coverage gain**: ~27K characters (nearly 100%)

The `wb_spelling.dict.yaml` `components` field contains the actual wubi radical
decomposition for every character, encoded as PUA codepoints from the
黑体字根.ttf font.  Building a PUA-to-Unicode mapping table would let us
identify live radicals for all characters without needing IDS decomposition.

**Work required**:
1. Extract glyphs from 黑体字根.ttf and visually or programmatically map
   each PUA codepoint to the corresponding radical in `KEYS[x].radicals`.
   There are ~226 radicals total; the mapping is a one-time effort.
2. Add a fallback in `identify_live_radicals()`: if IDS matching fails,
   check `entry.spelling.components` using the PUA mapping.

**This is the highest-impact improvement** — it would give near-100% coverage
from data we already load at runtime.

### Improvement path 2: AnimCJK `acjk` decomposition

**Coverage gain**: ~3,000-4,000 additional characters with `matches` data

AnimCJK's `dictionaryZhHans.txt` has an `acjk` field encoding IDS with
per-component stroke counts (e.g. `漢⿰氵.3⿱廿4⿻口3夫4`).  This would
improve both stroke coloring and radical identification.

See `agent_primers/graphics_pipeline.md` "Planned improvements #1" for details.

### Improvement path 3: GlyphWiki component references

**Coverage gain**: potentially all ~16K GlyphWiki-sourced characters

KAGE format's `99:` component references encode the structural decomposition.
Tracking component provenance through kage-engine's rendering would produce
both `matches` and decomposition data.

See `agent_primers/graphics_pipeline.md` "Planned improvements #2" for details.

### Improvement path 4: cjkvi-ids

**Coverage gain**: ~75K characters with IDS decomposition

The cjkvi-ids project provides IDS strings for the vast majority of CJK
characters.  Even without `matches`, the decomposition enables radical
identification via the same algorithm used today.

## Data source attribution (TODO)

The system currently has all the data needed to show which sources contributed
to each character's information, but this isn't surfaced in the UI.

### What we can track

Each character can have data from:
- **wubi.dict.yaml**: code, weight, stem (always present)
- **wb_spelling**: pinyin, charset, components (always present for single chars)
- **makemeahanzi**: decomposition, etymology, matches
- **source_selection.json**: definition source — the `source` field records
  whether the definition came from `cedict`, `kaikki`, or `handedict`
- **graphics.jsonl**: stroke data source — makemeahanzi, AnimCJK, or GlyphWiki

### Implementation plan

1. **Preserve definition source**: `source_selection.json` already has a `source`
   field per entry.  Add a `source: str` field to `CedictEntry`, populate it in
   `source_selection.load()`, propagate to `TrieEntry.to_dict()`.

2. **Track graphics source**: `graphics.jsonl` could include a `source` field
   during the merge pipeline.  Alternatively, source can be inferred at runtime
   from character presence in each source set.

3. **Wire format**: Add `sources: list[str]` to `CandidateMatch` and the
   branch/match response dicts.

4. **TUI display**: Dim `[cedict]` / `[makemeahanzi]` badges next to candidates.

5. **Browser display**: Source badges on candidate cards and in the legend.

This could be tracked alongside `live_radicals` on the same trie nodes,
or computed on-the-fly from the entry's populated fields (which is simpler
and doesn't require pre-computation).

## Testing

`tests/test_radical_matching.py` covers:
- Key-face characters (in/not in radical list)
- Direct and recursive component matching
- Characters with no decomposition
- Stem longer than components (identification code positions)
- Integration: live_radicals computed on real trie
- Monotonicity: deeper nodes have equal or fewer live radicals
- Invariant: every live radical belongs to its key's radical set
- Specific narrowing (ag→a should include 艹)
