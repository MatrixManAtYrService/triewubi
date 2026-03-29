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

## Compilation strategy: Haxe → JS + custom macro → Python

### Haxe's standard Python target is unusable

The standard Python target strips all type annotations, flattens
packages into mangled names (`my_pkg.MyModule` → `my_pkg_MyModule`),
produces a single monolithic `.py` file with Haxe runtime bootstrap,
and is Tier 2 with minimal active development. Not viable for code
that will be committed alongside hand-maintained Python.

### Haxe → JS (Tier 1, standard)

The JS target is Tier 1 and produces clean output. The `genes` library
(v0.4.14) generates split ES6 modules with TypeScript declarations.
This is the straightforward path for the GitHub Pages viewer.

### Haxe → Python via custom `onGenerate` macro

A custom macro emits clean Python source files during the normal JS
build, bypassing the broken standard Python target. Prior art:

- **hxtsdgen** uses `Context.onGenerate` to walk all compiled types
  and write `.d.ts` files. It emits type signatures only (no bodies).
- **genes** uses `Compiler.setCustomJSGenerator()` to replace the JS
  emitter. It produces split ES6 modules with TypeScript declarations.
- **Reflaxe** is a framework for building custom Haxe targets. It
  provides a `DirectToStringCompiler` base class with AST normalization.

Our macro uses `onGenerate` (not `onAfterGenerate` — it receives
`Array<Type>` directly as an argument, whereas `onAfterGenerate`
receives nothing). Multiple `onGenerate` callbacks stack, and since
`genes` uses the separate `setCustomJSGenerator` hook, there is no
conflict — both coexist in one `.hxml` build.

The macro calls `ClassField.expr()` on each static method to get the
fully-typed AST (`TypedExpr`), then walks the 26-node `TypedExprDef`
enum to emit Python. For our case this is simpler than Pydantic model
generation because we're emitting **plain typed functions**:

```python
# What the macro needs to emit — just functions with type annotations
def assign_strokes_to_keys(
    matches: list[list[int] | None],
    key_indices: list[int],
    num_strokes: int,
    *,
    stem: str = "",
    decompositions: dict[str, str] | None = None,
    decomposition: str = "",
) -> list[list[int] | None]:
    ...
```

No `BaseModel`, no `Field()`, no `model_config` — just `def`, type
hints, and function bodies. Haxe's expression language (if/else, for,
while, variable binding, method calls, array/map access) maps almost
1:1 to Python.

**Two implementation paths for the macro itself:**

- **Raw `onGenerate`** (~300-500 lines of macro code): register via
  `--macro`, walk types, write a recursive `emitExpr`. Sufficient for
  our scale (~460 lines of pure static functions, no class hierarchies).
- **Reflaxe framework**: provides `DirectToStringCompiler` with AST
  normalization options. `normalizeEIE` converts Haxe's
  "everything-is-an-expression" patterns to statement form (needed
  because Python can't use `if`/`switch` as expressions).
  `convertUnopIncrement` rewrites `++`/`--` to `x = x + 1` (Python
  lacks these). Adds a framework dependency but handles real edge
  cases. The `reflaxe.GDScript` target is the closest reference
  since GDScript shares Python's indentation and statement semantics.

Detailed implementation guidance for the macro (TypedExpr node
catalog, type mapping table, iterator desugaring, pitfalls) is in
separate research notes.

### Build setup

```
haxe/
  src/
    Ids.hx
    StrokeClassify.hx
    StrokeAssign.hx
    PhraseKeys.hx
    RadicalMatch.hx
    macro/
      PythonEmitter.hx    — onGenerate macro
  build.hxml              — JS target (genes) + macro invocation
```

Output:
- `triewubi/generated/*.py` — committed, used by Python server/TUI
- `web/js/*.js` — for GitHub Pages viewer

### JSON Schema bridge (for future type sharing)

If we later need shared *type definitions* (not algorithms) across
Python and JS — e.g., key data tables, override formats — Haxe's
`json2object` library can emit JSON Schema at compile time, and
`datamodel-code-generator` produces Pydantic v2 BaseModels from that.
Not needed now, but a viable pipeline for the data layer.

## Current state

The Python interface refactoring is complete:
- Core algorithms operate on simple types (strings, lists, dicts)
- `match_radicals()` extracted as a pure function
- `_assign_strokes_to_keys` and leaf-counting functions take
  `decompositions: dict[str, str]` instead of HanziEntry dicts

Next steps:
1. Set up Haxe project structure and build tooling
2. Implement the five algorithm modules in Haxe
3. Build the `PythonEmitter` macro (AST → Python source)
4. Compile: JS output for viewer, Python output for `triewubi/generated/`
5. Swap Python imports to use generated code
6. Run full test suite to verify parity
7. Build GitHub Pages viewer using the JS output
