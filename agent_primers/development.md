# triewubi — Development Guide

## Quick start

```sh
cd ~/src/learn-wubi/triewubi
uv venv && uv pip install -e ".[dev]"

# Run tests (loads real source data from ../sources/)
uv run pytest tests/ -v

# Build derived data (radical atlas for intermediate viz)
uv run triewubi-ctl build-atlas

# Start server + client together (default port 8686)
uv run triewubi
# With browser stroke visualizer
uv run triewubi -b
# Headless JSON output
uv run triewubi 一无是处 -j

# Or run server and client separately
uv run triewubi-ctl serve
uv run triewubi-ctl client
```

## Project layout

```
~/src/learn-wubi/
  sources/                  # Read-only upstream data (git clones)
    rime-wubi/              # Wubi dict + spelling + schemas
    makemeahanzi/           # Character definitions + stroke data
    UnicodeCJK-WuBi06/     # 103K full-code reference table
    ...                     # Other sources not yet integrated
  triewubi/                 # This project
    pyproject.toml
    triewubi/               # Python package
    tests/
    agent_primers/          # You are here
```

## Source data contract

The server takes three `--*-dict` options (see `triewubi-ctl serve --help`).
Defaults point to `../sources/...`. The parsers expect:

1. **wubi.dict.yaml**: YAML header ending with `...`, then tab-separated
   `text\tcode\tweight[\tstem]` lines.
2. **wb_spelling.dict.yaml**: Same header convention, then
   `char\t[※components※,※code※,※pinyin※,※charset※]` lines.
3. **makemeahanzi/dictionary.txt**: NDJSON, one `{character, definition, ...}`
   object per line.

Any file in the same format works — you can point at a different Wubi version
(86, 98) by passing `--wubi-dict ../sources/rime-wubi/tables/86/wubi.dict.yaml`
to `triewubi-ctl serve`.

## Testing

Tests load real data from `../sources/`. If sources aren't present, tests skip.
The test suite validates:
- Trie structure and lookup correctness
- Enrichment (pinyin, definitions attached to trie entries)
- Pydantic model validation and JSON round-trips
- Screen rendering from model state
- Stroke classification from median data (synthetic + real characters)
- Stroke coloring: component mapping, atomic chars, null match inheritance
- Viz payload building with real graphics + dictionary data
- Radical atlas: bbox, IDS parsing, completeness, extraction, coordinate bounds

## Linting and type checking

The nix flake provides three checks run by `nix flake check`:

- **ruff-format** — enforces consistent formatting across `triewubi/`
- **ruff-check** — lints `triewubi/` with ruff's default rule set
- **ty-check** — runs ty type checking against `triewubi/` with all
  dependencies available via a nix-built virtualenv

To fix formatting issues: `ruff format triewubi/`
To auto-fix lint issues: `ruff check --fix triewubi/`

Both ruff and ty are available in the dev shell (`nix develop`).

The checks are defined in `flake.nix` as `passthru.tests` on the
triewubi package derivation, exposed as `checks.<system>.*`.

## Adding a new data source

1. Add a parser in `triewubi/parsers/` that returns a dict or list.
2. Add a CLI option in `cli.py` with a default path to `../sources/...`.
3. Pass the parsed data into `trie.build()` or attach it during enrichment.
4. Add fields to the pydantic models in `models.py` — this is the single
   source of truth for what gets displayed and serialized.
5. Add render logic in `client.py` that reads from the model.
6. Document the source in `agent_primers/sources.md`.

## Available but not yet integrated sources

These are in `../sources/` but triewubi doesn't read them yet:

- **UnicodeCJK-WuBi06/CJK.txt** — 103K full codes, good for validation
- **chinese-poetry/** — 336K classical poems (Tang, Song, etc.) in JSON
- **chinese-xinhua/** — 31K chengyu with definitions and source texts
- **chinese-idiom-db/** — 13K chengyu in SQLite format
- **fix_article/wubi.json** — cross-version (86/98/06) code comparison
- **hanziDB.csv/** — character frequency ranks + HSK levels (optionally used
  by `build_recommendations.py` and `build_graph.py` for popularity sorting;
  gracefully falls back to empty when missing)
- **animCJK/** — alternative stroke animation data
- **chinese-etymology/** — historical character form images

## Client exit modes

The TUI client has three quit commands, all printing to stdout:
- **ctrl-c**: committed characters only (pipe to clipboard, etc.)
- **ctrl-q**: human-readable text of everything on screen
- **ctrl-j**: full ScreenState as JSON (for piping to other tools)

Headless equivalents work via flags on `triewubi` or `triewubi-ctl client`:
- `triewubi 一无是处 -c` — print buffer and exit
- `triewubi 一无是处 -q` — print screen text and exit
- `triewubi 一无是处 -j` — print JSON and exit
