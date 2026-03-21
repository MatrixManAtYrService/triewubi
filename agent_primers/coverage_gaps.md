# Extending Coverage — What Works, What Doesn't, What's Next

## Current state (as of 2026-03-22)

| Data type | Coverage | Gap |
|---|---|---|
| Stroke SVGs | 93.6% (25,824/27,529) | 1,755 chars |
| Decomposition/matches | 34.8% (9,570/27,529) | 17,959 chars |
| Definitions | 67.8% (18,657/27,529) | 8,872 chars |

Stroke SVGs come from three sources merged in priority order: makemeahanzi
(9,574, hand-traced calligraphic), AnimCJK (+355, same quality), GlyphWiki
via kage-engine Serif (+15,895, generated calligraphic).

## The 1,755 "missing" characters are a rendering bug, not a data gap

Every one of them has KAGE data under the current resolution order (`-g`,
bare, `-j`). The rendering pipeline fails silently on them.

**Breakdown:**
- **1,602 chars**: All `99:` component references resolve within the `u*`
  entries already loaded. The `except Exception: return None` in
  `convert_character()` silently swallows the real error. Likely a single
  recurring Serif renderer issue (specific stroke type, division by zero, etc).
- **153 chars**: Have dependencies on non-`u*` glyph names (`zihai-*`,
  `cdp-*`, `aj1-*`, `koseki-*`). These components aren't loaded because
  `load_dump()` filters to `u*` prefixes only.
- **~75 of those 153**: Recoverable by loading referenced non-`u*` components
  transitively from the full dump.

**Fix path**: Surface the exceptions, frequency-count them, fix the dominant
error type. Run `triewubi-ctl diagnose-glyphwiki` to produce a categorized
report at `triewubi/data/glyphwiki_diagnostics.json` with per-character failure
stage, exception type/message, and missing component names.

## What works well — do more of this

### KAGE Serif renderer
The angular/sharp appearance from KAGE is a Sans renderer problem. The Serif
renderer produces calligraphic filled outlines with varying stroke width,
brush profiles, hooks, tapers. Not hand-traced quality but closes ~80% of
the aesthetic gap without any ML. Always use Serif.

### AnimCJK as a drop-in source
AnimCJK's `graphicsZhHans.txt` and `graphicsZhHant.txt` are in makemeahanzi's
exact JSON format. Same Arphic font source, same quality. Pure merge, no
conversion needed.

### AnimCJK `acjk` field for matches data
The `acjk` field in `dictionaryZhHans.txt` encodes IDS decomposition with
**actual Unicode component characters and explicit per-component stroke
counts**. The `:` split-component convention (184/7,726 entries, 2.4%) is
fully documented and mechanically unambiguous. Coverage: ~7,726 simplified
Chinese chars → ~3,000-4,000 new characters with matches data after
deduplication with makemeahanzi.

Format example: `黄.⿳龷4由5八2` → ⿳ operator, three components: 龷 (4
strokes), 由 (5 strokes), 八 (2 strokes). The `.` marks the radical.

Grammar (leaf-only counts, operator arity is implicit from IDS character):
```
entry     ::= char radical? decomp
decomp    ::= operator child+
child     ::= leaf | decomp
leaf      ::= char radical? split? count
split     ::= ':' count
radical   ::= '.'
count     ::= [0-9]+
operator  ::= [⿰⿱⿲⿳⿴⿵⿶⿷⿸⿹⿺⿻]
```

Arity: ⿰⿱⿴⿵⿶⿷⿸⿹⿺⿻ = 2, ⿲⿳ = 3.

### cjkvi-ids for decomposition
IDS strings for ~90,000+ characters. Even without matches, enables the
decomposition display and radical identification via the existing algorithm.

## What doesn't work — avoid this

### ML for stroke generation
The KAGE Serif pipeline already produces acceptable calligraphic strokes for
93.6% of characters, and the remaining 6.4% is a bug, not a data gap.
Skeleton-to-calligraphic-outline ML (pix2pix, style transfer, LVGM) is
interesting research but premature for this project — the engineering ROI
is far lower than fixing the rendering pipeline.

### Raster-only models
zi2zi, StrokeGAN, DG-Font, CalliGAN, CCFont etc. produce raster images only.
Cannot generate the structured vector data (per-stroke SVG paths + medians +
component mapping) that the visualization needs.

### Loading the full GlyphWiki dump blindly
The full dump is ~2.5M entries. Loading it all works for diagnosis but wastes
memory in the final pipeline. Use transitive component loading instead:
scan loaded entries for `99:` references, load only those targets, repeat
until convergence (2-3 passes, shallow dependency graph).

### GlyphWiki variant name guessing (-t, -k, -var-*)
Checked exhaustively: trying additional variant suffixes beyond `-g`, bare,
`-j` recovers **zero** additional characters. The current resolution order
already finds KAGE data for every missing character. The problem is downstream
rendering, not lookup.

## What's worth trying next — ordered by effort-to-value

### 1. Fix the GlyphWiki rendering failures (hours, ~1,600 chars)
Surface exceptions in `convert_character()`, frequency-count them, fix the
dominant error type. Load non-`u*` components transitively for the remaining
~153. Could push stroke SVG coverage from 93.6% to ~99%.

### 2. Build the acjk parser (days, ~3,000-4,000 chars with matches)
Mechanical parser for the format described above. Converts to makemeahanzi's
`matches` format. The non-split case (98%) is trivial; the split case (2.4%)
needs a two-pass index assignment but is fully deterministic.

### 3. Map the 320 PUA glyphs to wubi radicals (days, wubi-native decomp)
Render each PUA glyph from 黑体字根.ttf and each of the 226 wubi radicals
at 64×64, compute Hu/Zernike moments, nearest-neighbor match with manual
review of ambiguous cases. Result: static JSON lookup table giving wubi-native
decomposition for all 27K characters via wb_spelling. This is the path to
correct wubi-aligned stroke coloring (as opposed to IDS-aligned).

### 4. Import cjkvi-ids decomposition (days, ~90K chars with IDS)
Parse the plain-text IDS file, merge into the dictionary data. Even without
matches, enables decomposition display and structural UI for characters that
currently have none.

### 5. Instrument kage-engine for component provenance (weeks, ~16K matches)
Thread a path accumulator through `get_each_strokes()` to track which `99:`
component each stroke came from. Map GlyphWiki component names back to
Unicode via the `u{hex}` prefix convention (strip variant suffixes). Produces
matches data for all GlyphWiki-sourced characters.

## The deeper problem: IDS vs wubi decomposition mismatch

IDS decomposition is graphically motivated (how does the shape divide
visually?). Wubi's radical system is input-method motivated (what keystrokes
does a user press?). These diverge: 道 decomposes IDS-style as ⿺辶首, but
wubi keys it as 首+辶 with specific stroke-level decisions.

For a wubi learning tool, the ideal is wubi-aligned coloring. The practical
answer: use IDS-aligned matches as the default (~85% correct, always visually
sensible), surface wubi-specific divergences via match_overrides, and pursue
the PUA glyph mapping (#3 above) as the path to fully wubi-native annotation.
