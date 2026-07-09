# Haxe Extraction — Shared Core Algorithms

## Goal

A web-only GitHub Pages version of triewubi is planned as a read-only
viewer. The core stroke-matching algorithms are actively evolving —
crowd-sourced stroke mappings continuously produce new test cases that
drive improvements. Maintaining separate Python and JS implementations
under this iteration pressure would be painful: every bug fix or
algorithm change would need porting and cross-checking. Haxe lets us
write the algorithms once and compile to both targets.

## Why the algorithms will keep changing

The current stroke-to-key assignment and radical matching perform
poorly on many characters. As crowd-sourced stroke mappings accumulate,
they serve as both overrides (immediate fixes) and test cases (pressure
on the algorithm). The goal is an algorithm that handles most characters
correctly without per-character overrides. This means ongoing iteration
on the core logic — exactly the situation where dual maintenance hurts.

## Which algorithms

Five modules, roughly 460 lines of core logic:

| Module | Functions | Status |
|--------|-----------|--------|
| **IDS parsing** | `_IDS_ARITY`, `_parse_ids_subtree`, `_parse_top_components` | Already clean — plain strings in/out |
| **Stroke classification** | `classify_stroke` | Already clean — `list[list[int]]` → `int` |
| **Stroke-to-key assignment** | `_assign_strokes_to_keys` and helpers (`_subdivide_component`, `_split_strokes_to_keys`, `_inherit_neighbors`, `_expand_active_by_component`, `_id_code_keys`, `_leaf_radical_count`, `_per_component_leaf_counts`) | Refactored: takes `decompositions: dict[str, str]` instead of `hanzi: dict[str, HanziEntry]` |
| **Phrase key assignment** | `keys_per_char` | Already clean |
| **Radical matching** | `match_radicals` | Extracted as pure function from `identify_live_radicals` |

### What's NOT extracted

- **Key data** (wubi06.py, common.py) — static tables, ship as JSON
- **Presentation** (`describe_input*`, `build_*_payload`) — Python-only
- **Orchestration** (`compute_stroke_colors/annotations/diagnostics`) —
  calls core algorithms + builds presentation dicts; stays in Python
- **Pydantic models** — language-specific
- **Trie structure** (trie.py) — different representations per platform
- **Override editing** — TUI-only workflow
- **One-liners** (`_is_key_face`, `_color_for_key`, `_primary`)

## Interface contract

All extractable functions operate on simple types only:

- Strings, ints, bools
- `list[int]`, `list[str]`, `list[list[int]]`
- `dict[str, str]`, `dict[str, set[str]]`, `dict[int, str]`
- `None` for optional parameters

No Pydantic models, no HanziEntry, no KeyInfo, no GraphicsEntry. This
was achieved by refactoring two key interfaces:

1. **`decompositions: dict[str, str]`** replaces `hanzi: dict[str, HanziEntry]`
   in `_assign_strokes_to_keys`, `_leaf_radical_count`, and
   `_per_component_leaf_counts`. Maps character → IDS decomposition string.
   Orchestration functions build this map from their HanziEntry dicts.

2. **`match_radicals()`** is the pure core of `identify_live_radicals()`.
   Takes `decomposition: str`, `decompositions: dict[str, str]`,
   `key_radicals: dict[str, set[str]]`, and `override_radicals: dict[int, str]`
   instead of HanziEntry/KeyInfo/overrides objects. The old function is
   now a thin wrapper that resolves objects into these simple types.

## Compilation strategy: Haxe → Python via Reflaxe

### Haxe's standard Python target is unusable

The standard Python target strips all type annotations, flattens
packages into mangled names (`my_pkg.MyModule` → `my_pkg_MyModule`),
produces a single monolithic `.py` file with Haxe runtime bootstrap,
and is Tier 2 with minimal active development. Not viable for code
that will be committed alongside hand-maintained Python.

### Haxe → Python via Reflaxe

The Python compiler uses [Reflaxe](https://github.com/jdonaldson/reflaxe),
a framework for building custom Haxe targets. `PythonCompiler` extends
`DirectToStringCompiler` and walks the typed AST to emit clean Python
source files — one per class, snake_case filenames, with type annotations.

Reflaxe's expression preprocessors handle Python edge cases:

| Preprocessor | What it does |
|---|---|
| `SanitizeEverythingIsExpression` | Converts blocks-as-values to temp vars (Python can't use if/switch as expressions) |
| `convertIncrementAndDecrementOperators` | Rewrites `++`/`--` to `x = x + 1` (Python lacks these) |
| `PreventRepeatVariables` | Renames shadowed variables (Python has function-level scope) |
| `RemoveSingleExpressionBlocks` | Unwraps unnecessary block nesting |

The compiler itself (`PythonCompiler.compileExpressionImpl`) contains
~600 lines of Haxe→Python translation covering all 44 stdlib method
translations (Math, Std, Array, String, Map, StringTools), type
mappings (Int→int, Map→dict, etc.), iterator pattern detection, cross-
module import tracking, and anonymous struct → tuple conversion.

**Caveat:** Haxe inlines `StringTools.fastCodeAt` to an internal
`.cca()` method in the typed AST. The compiler handles this explicitly,
translating it to `ord(s[i])`.

### Haxe → JS (done — stock target, no genes)

The GitHub Pages viewer ended up NOT using genes: the stock Tier-1
`-js` target produces a single self-contained bundle, which is exactly
right for a static page (it is a build artifact, never hand-read), and
avoids adding a haxelib dependency. `haxe haxe/js.hxml` compiles the
`twengine` package (Session + trie-walk port, a separate top-level
package so the `include("triewubi")` macro below doesn't sweep it into
the Python compile) to `haxe/output/engine.js`. See
`agent_primers/publishing_modes.md` for the full static-mode picture.

### Build setup

```
haxe/
  src/
    triewubi/
      Main.hx               — entry point (empty, required by compiler)
      Ids.hx
      StrokeClassify.hx
      StrokeAssign.hx
      PhraseKeys.hx
      RadicalMatch.hx
    pycompiler/
      CompilerInit.hx       — Reflaxe registration + preprocessor config
      PythonCompiler.hx     — DirectToStringCompiler for Python output
  build.hxml                — Reflaxe build (--no-output + macro registration)
```

`build.hxml` key lines:
```
-cp haxe/src
-cp ../reflaxe/src
--no-output
--macro reflaxe.ReflectCompiler.Start()
--macro pycompiler.CompilerInit.Start()
-D python-output=triewubi/generated
```

Reflaxe source lives at `../reflaxe/` (sibling directory).

Build: `haxe haxe/build.hxml`

Output:
- `triewubi/generated/*.py` — committed, used by Python server/TUI
- `triewubi/generated/__init__.py` — not managed by Reflaxe, kept manually

### JSON Schema bridge (for future type sharing)

If we later need shared *type definitions* (not algorithms) across
Python and JS — e.g., key data tables, override formats — Haxe's
`json2object` library can emit JSON Schema at compile time, and
`datamodel-code-generator` produces Pydantic v2 BaseModels from that.
Not needed now, but a viable pipeline for the data layer.

## Current state

Haxe → Python compilation is working end-to-end:
- Five algorithm modules implemented in Haxe
- Reflaxe-based `PythonCompiler` generates typed Python output
- Generated files committed at `triewubi/generated/`
- CAVEAT: nothing imports `triewubi.generated` yet — `stroke_viz.py`
  and `radical_matching.py` still carry hand-maintained copies of the
  same algorithms (verified behaviorally identical as of 2026-07;
  differences are representational only: set vs dict-as-set, tuple
  keys vs comma-strings). Wiring the generated code in and deleting
  the hand copies is the remaining single-source step on the Python
  side.

Haxe → JS is working and shipped (see above and
`publishing_modes.md`): `haxe/src/twengine/` (Session + trie walk) is
JS-only for now, pinned to `engine.py` by
`tests/test_engine_parity.py`. Compiling `twengine` to Python too
(deleting hand-written `engine.py`) would need `PythonCompiler` to
support stateful classes (constructors, instance fields) — not done.
