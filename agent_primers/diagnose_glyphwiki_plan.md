# Plan: `triewubi-ctl diagnose-glyphwiki` CLI command

## Goal

Add a CLI command that diagnoses why ~1,755 characters with KAGE data fail
to render, outputs a report to `triewubi/data/glyphwiki_diagnostics.json`,
and can be re-run when source data changes.

## What we know

- `convert_character()` in `parsers/glyphwiki.py` has `except Exception: return None`
  at line 221 — silently swallows all errors from `kage.get_each_strokes(data)`
- `get_each_strokes()` in `sources/kage-engine/kage/kage.py` silently skips
  unresolvable `99:` component references (returns empty string check at line 45-46)
- `load_dump()` filters to `u*` entries only — non-`u*` components (`zihai-*`,
  `cdp-*`, `aj1-*`, `koseki-*`) are never loaded
- 1,602 chars have fully resolvable `u*` component chains — failures are
  likely Serif renderer bugs
- 153 chars reference non-`u*` components

## Implementation plan

### Step 1: Add `find_missing_components()` to `parsers/glyphwiki.py`

A function that, given KAGE data and the dump dict, recursively walks `99:`
references and returns a list of component names that can't be resolved.

```python
def find_missing_components(data: str, dump: dict[str, str]) -> list[str]:
    missing = []
    for stroke_data in data.split("$"):
        cols = stroke_data.split(":")
        if cols[0] == "99" and len(cols) > 7:
            name = cols[7]
            component = dump.get(name, "")
            if not component:
                missing.append(name)
            else:
                missing.extend(find_missing_components(component, dump))
    return missing
```

### Step 2: Add `diagnose_character()` to `parsers/glyphwiki.py`

Like `convert_character()` but returns a diagnostic dict instead of
GraphicsEntry or None. Captures the specific exception and stage of failure.

Failure stages to distinguish:
1. **no_kage_data**: `resolve_kage_data()` returns None (shouldn't happen for
   these 1,755 but check anyway)
2. **missing_components**: `find_missing_components()` finds unresolvable refs
3. **get_strokes_exception**: `kage.get_each_strokes()` raises — capture type + message
4. **zero_strokes**: `get_each_strokes()` returns empty list (partial render, all
   components missing)
5. **serif_exception**: SerifStroke creation or `adjust_stroke()` or
   `draw_strokes()` raises — capture type + message + stroke index
6. **zero_rendered**: All strokes processed but none produced SVG output
7. **success**: Character renders fine (shouldn't happen if it's in the missing set,
   but useful for verifying fixes)

### Step 3: Add CLI command `diagnose-glyphwiki` in `cli.py`

Insert after the `build_glyphwiki` command (~line 825). Follow existing
patterns: typer options with defaults pointing to SOURCES/DATA paths.

```python
@app.command()
def diagnose_glyphwiki(
    dump_path: Path = typer.Option(
        SOURCES / "kage-engine" / "dump_newest_only.txt", "--dump"),
    wubi_dict: Path = typer.Option(
        SOURCES / "rime-wubi" / "tables" / "06" / "wubi.dict.yaml"),
    graphics_path: Path = typer.Option(
        DATA / "graphics.jsonl", "--graphics"),
    output: Path = typer.Option(
        DATA / "glyphwiki_diagnostics.json"),
) -> None:
```

Logic:
1. Load wubi dict, existing graphics, dump (same as build_glyphwiki)
2. Identify missing chars (same as build_glyphwiki)
3. Init kage engine
4. For each missing char, call `diagnose_character()`
5. Collect results, group by failure stage
6. Print summary table to terminal (using tabulate like `stats` command)
7. Write full diagnostics to output JSON

Output JSON schema:
```json
{
  "summary": {
    "total_missing": 1755,
    "no_kage_data": 0,
    "missing_components": 153,
    "get_strokes_exception": 1400,
    "zero_strokes": 100,
    "serif_exception": 50,
    "zero_rendered": 52,
    "success": 0
  },
  "exception_counts": {
    "ValueError: cannot convert float NaN to integer": 1350,
    "IndexError: list index out of range": 50
  },
  "missing_component_names": {
    "zihai-00127": 12,
    "cdp-8c42": 8
  },
  "characters": [
    {
      "char": "㐓",
      "codepoint": "U+3413",
      "stage": "get_strokes_exception",
      "error_type": "ValueError",
      "error_message": "cannot convert float NaN to integer",
      "kage_data": "99:0:0:0:0:200:200:u3413-j",
      "missing_components": []
    }
  ]
}
```

### Step 4: Update `agent_primers/coverage_gaps.md`

Add a note that the diagnostic tool exists and what it outputs.

## Files to modify

1. `triewubi/parsers/glyphwiki.py` — add `find_missing_components()` and
   `diagnose_character()`
2. `triewubi/cli.py` — add `diagnose_glyphwiki` command after `build_glyphwiki`
   (~line 825)
3. `agent_primers/coverage_gaps.md` — reference the new command

## Testing approach

Run `uv run triewubi-ctl diagnose-glyphwiki` and verify:
- Summary table prints to terminal
- JSON file written to `triewubi/data/glyphwiki_diagnostics.json`
- Exception counts reveal the dominant failure mode
- Missing component names are listed
