# Data Dependencies

All data files live in `triewubi/data/` and are bundled into the wheel as package resources. Use `triewubi.data_loader.bundled_path(name)` to resolve paths.

## Data inventory

### Runtime data (loaded by `triewubi-ctl serve`)

| File | Origin | Size | Notes |
|---|---|---|---|
| `wubi.dict.yaml` | [rime-wubi](https://github.com/myshiqiqi/rime-wubi) flake input | 1.7M | Wubi 06 code→character mappings |
| `wb_spelling.dict.yaml` | rime-wubi flake input | 1.8M | Wubi 06 pseudo-spelling decompositions |
| `dictionary.jsonl` | [makemeahanzi](https://github.com/skishore/makemeahanzi) flake input | 2.5M | Character metadata. Fields: character, decomposition, definition, etymology, matches, pinyin, radical |
| `graphics.jsonl` | `triewubi-ctl merge-graphics` + `triewubi-ctl build-glyphwiki` | ~80M | Merged stroke SVG data from makemeahanzi + AnimCJK + GlyphWiki. See `agent_primers/graphics_pipeline.md` |
| `source_selection.json` | `triewubi-ctl build-definitions` CLI command | 13M | Pre-resolved English definitions for all wubi texts. One winning definition per entry from cedict/kaikki/handedict, with manual overrides |
| `radical_atlas.ndjson` | `triewubi-ctl build-atlas` CLI command | 260K | Generated from makemeahanzi data |
| `related.json` | `triewubi-ctl build-related` CLI command | ~15M | Pre-computed character relationships: homophones, variants (from `build_recommendations.py`) plus structural graph edges — component, component-of, phonetic, semantic, etymology, in-phrase (from `build_graph.py`). Loaded lazily on first Ctrl+G in the TUI |
| `match_overrides.json` | Browser editor / hand-edited | <1K | Manual radical match overrides for cases where automated identification fails. See `agent_primers/live_radicals.md` |

### Build-time data (used by `triewubi-ctl build-definitions`)

| File | Origin | Size | Notes |
|---|---|---|---|
| `kaikki.jsonl` | `triewubi-ctl fetch-kaikki` CLI command | ~1.1G | Filtered kaikki.org Chinese Wiktionary |
| `handedict_en.tab.zip` | Committed (not a flake input) | 6.8M | HanDeDict English machine-translation |
| `priority.json` | Hand-maintained | <1K | Source preferences (`prefer`) and manual definitions (`define`) |

CC-CEDICT is loaded at build time via the `pycccedict` pip package (an optional `[build]` dependency, not a bundled file).

## Definition resolution (`source_selection.json`)

The `triewubi-ctl build-definitions` command loads all three definition sources (CC-CEDICT, kaikki, HanDeDict), then for each of the ~104K unique texts in `wubi.dict.yaml`:
1. Checks `priority.json` `prefer` for a source override
2. Otherwise picks the first available source in priority order: cedict > kaikki > handedict
3. Writes only the winning definition

The result is `source_selection.json` — a single file that replaces loading three large sources at runtime. The `prefer` and `define` sections from `priority.json` are preserved verbatim in `source_selection.json`.

At server startup, `triewubi-ctl serve` loads `source_selection.json` via `parsers/source_selection.py` and passes the definitions to `trie.build()`.

## Nix pipeline

1. **Flake inputs** (`flake = false`): `rime-wubi-src`, `makemeahanzi-src`
2. **`triewubi-data` derivation**: copies/renames needed files from each input
3. **`pyprojectOverrides.preBuild`**: overlays Nix-filtered data into `triewubi/data/` before wheel build
4. Committed data files serve as defaults for non-Nix workflows (pip install, editable dev)

## Refreshing data

After any source update, re-run `triewubi-ctl build-definitions` to regenerate `source_selection.json`.

- **rime-wubi / makemeahanzi**: Update flake input (`nix flake update rime-wubi-src`), then `nix build` produces a wheel with the new data. Optionally copy updated files into `triewubi/data/` for non-Nix use.
- **kaikki**: Run `triewubi-ctl fetch-kaikki` then `triewubi-ctl build-definitions`.
- **handedict**: Manually download and replace `triewubi/data/handedict_en.tab.zip`, then `triewubi-ctl build-definitions`.
- **CC-CEDICT**: Update `pycccedict` package, then `triewubi-ctl build-definitions`.
- **radical_atlas**: Run `triewubi-ctl build-atlas` to regenerate from the current dictionary/graphics data.
- **graphics.jsonl**: Run `triewubi-ctl merge-graphics` then `triewubi-ctl build-glyphwiki`. Requires GlyphWiki dump at `../sources/kage-engine/dump_newest_only.txt` (download from `glyphwiki.org/dump.tar.gz`).
- **related.json**: Run `triewubi-ctl build-related`. Reads `dictionary.jsonl`, `wubi.dict.yaml`, `wb_spelling.dict.yaml`, `source_selection.json`, and optionally `hanziDB.csv` (for frequency-based sorting). Merges homophone/variant relationships with structural graph edges.
- **priority.json**: Edit `triewubi/data/priority.json` directly, then `triewubi-ctl build-definitions`.
