from __future__ import annotations

import os
from pathlib import Path

import typer

DEFAULT_PORT = 8686

app = typer.Typer(
    no_args_is_help=True, invoke_without_command=False, pretty_exceptions_short=True
)

# SOURCES is used by build commands that transform raw upstream data into DATA/.
# Respects TRIEWUBI_SOURCES env var (set by nix devShell from flake inputs),
# falling back to ../sources/ for the legacy local-clone layout.
_sources_env = os.environ.get("TRIEWUBI_SOURCES")
SOURCES = (
    Path(_sources_env)
    if _sources_env
    else Path(__file__).resolve().parent.parent.parent / "sources"
)
DATA = Path(__file__).resolve().parent / "data"

SOURCE_ORDER = ["cedict", "kaikki", "handedict"]

# Patterns indicating cedict gave a cross-reference instead of a real definition.
# When these match, we fall through to kaikki if available.
import re

_CEDICT_CROSSREF_RE = re.compile(
    r"^(?:"
    r"variant of |"
    r"old variant of |"
    r"see |"
    r"also written |"
    r"also pr\. |"
    r"used in "
    r")"
)


def _is_crossref(entry) -> bool:
    """True if all definitions in an entry are cross-references, not real definitions."""
    return bool(entry.definitions) and all(
        _CEDICT_CROSSREF_RE.match(d) for d in entry.definitions
    )


def _load_definition_sources(
    wubi_dict_path: Path | None,
    kaikki_dict_path: Path | None,
    handedict_dict_path: Path | None,
    priority_path: Path | None,
) -> tuple:
    """Load wubi texts and all definition sources. Returns (wubi_texts, sources, prio)."""
    from triewubi.parsers import (
        cedict as cd,
        handedict as hd,
        kaikki as kk,
        priority,
        wubi_dict as wd,
    )

    wubi_dict_path = (
        wubi_dict_path or SOURCES / "rime-wubi" / "tables" / "06" / "wubi.dict.yaml"
    )
    kaikki_dict_path = kaikki_dict_path or DATA / "kaikki.jsonl"
    handedict_dict_path = handedict_dict_path or (DATA / "handedict_en.tab.zip")
    priority_path = priority_path or DATA / "priority.json"

    typer.echo(f"Loading wubi dict from {wubi_dict_path} ...")
    wubi_entries = wd.parse(wubi_dict_path)
    wubi_texts = {e.text for e in wubi_entries}
    typer.echo(f"  {len(wubi_entries)} entries, {len(wubi_texts)} unique texts")

    typer.echo("Loading CC-CEDICT ...")
    cedict = cd.parse()
    typer.echo(f"  {len(cedict)} entries")

    kaikki: dict = {}
    if kaikki_dict_path.exists():
        typer.echo(f"Loading kaikki.org Wiktionary from {kaikki_dict_path} ...")
        kaikki = kk.parse(kaikki_dict_path)
        typer.echo(f"  {len(kaikki)} entries")

    handedict: dict = {}
    if handedict_dict_path.exists():
        typer.echo(f"Loading HanDeDict from {handedict_dict_path} ...")
        handedict = hd.parse(handedict_dict_path)
        typer.echo(f"  {len(handedict)} entries")

    sources = {"cedict": cedict, "kaikki": kaikki, "handedict": handedict}
    prio = priority.parse(priority_path) if priority_path.exists() else None

    return wubi_texts, sources, prio


@app.command()
def serve(
    hanzi_dict: Path = typer.Option(
        DATA / "dictionary.jsonl",
        help="Path to the Make Me a Hanzi dictionary",
    ),
    graphics_dict: Path = typer.Option(
        DATA / "graphics.jsonl.gz",
        help="Path to the merged graphics file (stroke SVG data)",
    ),
    definitions_path: Path = typer.Option(
        DATA / "source_selection.json",
        "--definitions",
        help="Path to source_selection.json (pre-resolved definitions)",
    ),
    host: str = typer.Option("127.0.0.1"),
    port: int = typer.Option(DEFAULT_PORT),
    log: bool = typer.Option(
        False, "-l", "--log", help="Write debug log to ./triewubi_server.log"
    ),
) -> None:
    """Start the triewubi WebSocket server (loads all available Wubi versions)."""
    from triewubi.logging import setup_file_logging, setup_stderr_logging

    if log:
        setup_file_logging("./triewubi_server.log")
    else:
        setup_stderr_logging()

    import uvicorn

    from triewubi.server import create_app

    versions = _load_versions(hanzi_dict, graphics_dict, definitions_path)

    typer.echo(f"\nServing {len(versions)} version(s): {', '.join(sorted(versions))}")
    typer.echo(f"Serving on {host}:{port}")
    typer.echo(f"  Stroke visualizer: http://{host}:{port}/wubi/06/")
    server_app = create_app(versions)
    uvicorn.run(server_app, host=host, port=port)


def _load_versions(
    hanzi_dict: Path | None = None,
    graphics_dict: Path | None = None,
    definitions_path: Path | None = None,
) -> dict:
    """Load shared + per-version resources (extracted from serve so the
    pages build shares the exact same loading path)."""
    from triewubi.keys import VERSIONS
    from triewubi.parsers import (
        definition_overrides as defov,
        makemeahanzi,
        match_overrides,
        radical_atlas,
        source_selection,
        wb_spelling,
        wubi_dict as wd,
    )
    from triewubi.server import VersionResources
    from triewubi.trie import build

    hanzi_dict = hanzi_dict or DATA / "dictionary.jsonl"
    graphics_dict = graphics_dict or DATA / "graphics.jsonl.gz"
    definitions_path = definitions_path or DATA / "source_selection.json"

    # Shared data (version-independent)
    typer.echo(f"Loading hanzi dict from {hanzi_dict} ...")
    hanzi = makemeahanzi.parse(hanzi_dict)
    typer.echo(f"  {len(hanzi)} characters")

    graphics = {}
    if graphics_dict.exists():
        typer.echo(f"Loading graphics from {graphics_dict} ...")
        graphics = makemeahanzi.parse_graphics(graphics_dict)
        typer.echo(f"  {len(graphics)} characters with stroke data")
    else:
        typer.echo("Graphics file not found — stroke visualization disabled")

    if not definitions_path.exists():
        typer.echo(
            f"Definitions not found at {definitions_path}\n"
            "  Run 'triewubi build-definitions' first.",
            err=True,
        )
        raise typer.Exit(1)
    typer.echo(f"Loading definitions from {definitions_path} ...")
    definitions = source_selection.load(definitions_path)
    typer.echo(f"  {len(definitions)} entries")

    def_overrides = defov.load()
    n_defov = sum(len(v) for v in def_overrides.values())
    if n_defov:
        typer.echo(f"Loaded {n_defov} definition overrides")

    # Per-version loading
    versions: dict[str, VersionResources] = {}
    for ver, ver_info in VERSIONS.items():
        ver_dir = DATA / ver
        wubi_path = ver_dir / "wubi.dict.yaml"
        # Fall back to SOURCES for versions without local data copies
        if not wubi_path.exists():
            wubi_path = SOURCES / "rime-wubi" / "tables" / ver / "wubi.dict.yaml"
        if not wubi_path.exists():
            typer.echo(f"Skipping Wubi {ver} — no wubi.dict.yaml found")
            continue

        typer.echo(f"\n--- Wubi {ver} ---")
        typer.echo(f"Loading wubi dict from {wubi_path} ...")
        wubi_entries = wd.parse(wubi_path)
        typer.echo(f"  {len(wubi_entries)} entries")

        spelling_path = ver_dir / "wb_spelling.dict.yaml"
        if not spelling_path.exists():
            spelling_path = (
                SOURCES / "rime-wubi" / "tables" / ver / "wb_spelling.dict.yaml"
            )
        if spelling_path.exists():
            typer.echo(f"Loading spelling dict from {spelling_path} ...")
            spelling = wb_spelling.parse(spelling_path)
            typer.echo(f"  {len(spelling)} characters")
        else:
            typer.echo("  No spelling dict found — pinyin/charset unavailable")
            spelling = {}

        keys = ver_info["keys"]
        overrides = match_overrides.load(version=ver)

        typer.echo(f"Building trie for Wubi {ver} ...")
        trie = build(
            wubi_entries, spelling, hanzi, definitions,
            overrides=overrides, definition_overrides=def_overrides, keys=keys,
        )
        typer.echo(f"  {trie.root.count_reachable()} total reachable entries")

        atlas_path = ver_dir / "radical_atlas.ndjson"
        if atlas_path.exists():
            typer.echo(f"Loading radical atlas from {atlas_path} ...")
            atlas = radical_atlas.parse(atlas_path)
            typer.echo(f"  {len(atlas)} radicals")
        else:
            typer.echo("  Radical atlas not found — run 'triewubi build-atlas' to generate")
            atlas = {}

        versions[ver] = VersionResources(
            trie=trie,
            graphics=graphics,
            hanzi=hanzi,
            overrides=overrides,
            atlas=atlas,
            keys=keys,
            mnemonics=ver_info["mnemonics"],
            definition_overrides=def_overrides,
            version=ver,
        )

    if not versions:
        typer.echo("No Wubi versions could be loaded!", err=True)
        raise typer.Exit(1)

    return versions


# ---------------------------------------------------------------------------
# Static site (GitHub Pages) commands
# ---------------------------------------------------------------------------

pages_app = typer.Typer(no_args_is_help=True, help="Static browser-only site")
app.add_typer(pages_app, name="pages")


@pages_app.command("build")
def pages_build_cmd(
    out: Path = typer.Option(Path("site"), help="Output directory"),
    versions: list[str] = typer.Option(
        None, "--version", help="Limit to specific versions (default: all)"
    ),
    skip_haxe: bool = typer.Option(
        False, "--skip-haxe", help="Reuse existing haxe/output/engine.js"
    ),
) -> None:
    """Build the static site: engine.js + trie/keys/cards/graphics artifacts."""
    from triewubi.logging import setup_stderr_logging
    from triewubi.pages_build import build_site

    setup_stderr_logging()
    resources = _load_versions()
    if versions:
        unknown = set(versions) - set(resources)
        if unknown:
            typer.echo(f"Unknown versions: {', '.join(sorted(unknown))}", err=True)
            raise typer.Exit(1)
        resources = {v: resources[v] for v in versions}
    build_site(resources, out, skip_haxe=skip_haxe, echo=typer.echo)


@pages_app.command("serve")
def pages_serve_cmd(
    port: int = typer.Option(DEFAULT_PORT, "-p", "--port"),
    dir: Path = typer.Option(Path("site"), help="Site directory to serve"),
) -> None:
    """Serve the built static site locally (plain file server, SPA fallback)."""
    if not (dir / "manifest.json").exists():
        typer.echo(
            f"No site found at {dir} — run 'twctl pages build' first.", err=True
        )
        raise typer.Exit(1)
    _serve_static_site(dir, port)


def _serve_static_site(site_dir: Path, port: int) -> None:
    """Stdlib static file server with the GitHub Pages SPA fallback:
    unresolved paths under /wubi/{ver}/ serve that version's index.html
    (mirrors the FastAPI catch-all route and the 404.html trick)."""
    import http.server
    import re as _re

    site_dir = site_dir.resolve()

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(site_dir), **kwargs)

        def send_response_only(self, code, message=None):
            super().send_response_only(code, message)
            self.send_header("Cache-Control", "no-cache")

        def translate_path(self, path):
            resolved = super().translate_path(path)
            if not Path(resolved).exists():
                m = _re.match(r"^/(wubi/\d{2})/", path)
                if m:
                    fallback = site_dir / m.group(1) / "index.html"
                    if fallback.exists():
                        return str(fallback)
            return resolved

        def log_message(self, format, *args):
            pass

    class QuietServer(http.server.ThreadingHTTPServer):
        def handle_error(self, request, client_address):
            # Browsers abort in-flight requests routinely (canceled
            # fetch, reload, tab close) — not worth a traceback.
            import sys

            exc = sys.exc_info()[1]
            if isinstance(exc, (BrokenPipeError, ConnectionResetError)):
                return
            super().handle_error(request, client_address)

    server = QuietServer(("127.0.0.1", port), Handler)
    typer.echo(f"Serving static site from {site_dir} on http://127.0.0.1:{port}/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


@app.command()
def build_atlas(
    hanzi_dict: Path = typer.Option(
        SOURCES / "makemeahanzi" / "dictionary.txt",
        help="Path to the Make Me a Hanzi dictionary",
    ),
    graphics_dict: Path = typer.Option(
        SOURCES / "makemeahanzi" / "graphics.txt",
        help="Path to the Make Me a Hanzi graphics (stroke SVG data)",
    ),
    output: Path | None = typer.Option(
        None,
        help="Output path (default: data/{version}/radical_atlas.ndjson)",
    ),
    version: str = typer.Option(
        "06",
        "--version",
        help="Wubi version (86, 98, 06)",
    ),
) -> None:
    """Build a radical atlas: SVG strokes for each Wubi version's radicals."""
    from triewubi.keys import VERSIONS
    from triewubi.parsers import makemeahanzi, radical_atlas

    if version not in VERSIONS:
        typer.echo(f"Unknown version '{version}'. Valid: {', '.join(sorted(VERSIONS))}", err=True)
        raise typer.Exit(1)

    keys = VERSIONS[version]["keys"]
    if output is None:
        output = DATA / version / "radical_atlas.ndjson"

    typer.echo(f"Loading hanzi dict from {hanzi_dict} ...")
    hanzi = makemeahanzi.parse(hanzi_dict)
    typer.echo(f"  {len(hanzi)} characters")

    typer.echo(f"Loading graphics from {graphics_dict} ...")
    graphics = makemeahanzi.parse_graphics(graphics_dict)
    typer.echo(f"  {len(graphics)} characters with stroke data")

    typer.echo(f"Building radical atlas for Wubi {version} ...")
    entries = radical_atlas.build_atlas(hanzi, graphics, keys=keys)

    standalone = sum(
        1 for e in entries if any(f.source == "standalone" for f in e.forms)
    )
    extracted = sum(1 for e in entries if any(f.source == "extracted" for f in e.forms))
    no_forms = [e.radical for e in entries if not e.forms]

    typer.echo(f"  {len(entries)} radicals total")
    typer.echo(f"  {standalone} with standalone forms")
    typer.echo(f"  {extracted} with extracted forms")
    if no_forms:
        typer.echo(f"  Missing: {' '.join(no_forms)}")

    output.parent.mkdir(parents=True, exist_ok=True)
    radical_atlas.write_atlas(entries, output)
    typer.echo(f"Written to {output}")


@app.command()
def build_definitions(
    wubi_dict: Path | None = typer.Option(
        None,
        help="Path to the Wubi 06 dictionary (rime format)",
    ),
    kaikki_dict: Path | None = typer.Option(
        None,
        help="Path to the kaikki.org Chinese Wiktionary JSONL",
    ),
    handedict_dict: Path | None = typer.Option(
        None,
        help="Path to the HanDeDict English machine-translation zip",
    ),
    priority_file: Path | None = typer.Option(
        None,
        "--priority",
        help="Path to priority.json (manual overrides to preserve)",
    ),
    output: Path = typer.Option(
        DATA / "source_selection.json",
        help="Output path for source_selection.json",
    ),
) -> None:
    """Pre-resolve definitions for all wubi entries into source_selection.json.

    Loads CC-CEDICT, kaikki.org, and HanDeDict, then for each text in the
    wubi dictionary picks the winning definition (cedict > kaikki > handedict,
    with priority.json overrides). Only entries reachable from wubi codes are
    included.

    Also consumes definition_overrides.json: ``deprecate`` entries skip a source,
    ``replace`` entries override the definition, and ``etymology_replace`` entries
    override the etymology_text field.

    Run this once after updating source data (nix flake update, fetch-kaikki, etc).
    """
    import json

    from triewubi.parsers import definition_overrides as defov

    wubi_texts, sources, prio = _load_definition_sources(
        wubi_dict,
        kaikki_dict,
        handedict_dict,
        priority_file,
    )

    def_ov = defov.load()
    n_defov = sum(len(v) for v in def_ov.values())
    if n_defov:
        typer.echo(f"Loaded {n_defov} definition overrides")

    entries: dict[str, dict] = {}
    counts: dict[str, int] = {s: 0 for s in SOURCE_ORDER}
    override_count = 0

    for text in sorted(wubi_texts):
        # definition_overrides.replace takes highest priority
        if text in def_ov.get("replace", {}):
            entry: dict = {
                "source": "override",
                "definitions": [def_ov["replace"][text]],
            }
            # Carry over pinyin/traditional from best available source
            for source_name in SOURCE_ORDER:
                if text in sources[source_name]:
                    donor = sources[source_name][text]
                    if donor.pinyin:
                        entry["pinyin"] = donor.pinyin
                    if donor.traditional != donor.simplified:
                        entry["traditional"] = donor.traditional
                    break
            if text in def_ov.get("etymology_replace", {}):
                entry["etymology_text"] = def_ov["etymology_replace"][text]
            entries[text] = entry
            override_count += 1
            continue

        # Determine which sources to skip (deprecate)
        deprecated_source = def_ov.get("deprecate", {}).get(text)

        # Check for prefer override
        preferred_source = prio.prefer.get(text) if prio else None
        if preferred_source and preferred_source != deprecated_source and text in sources[preferred_source]:
            winner_name = preferred_source
            winner = sources[preferred_source][text]
        else:
            # Default priority: cedict > kaikki > handedict
            # But skip cedict if it's just a cross-reference and kaikki has
            # a real definition.
            winner = None
            winner_name = None
            for source_name in SOURCE_ORDER:
                if source_name == deprecated_source:
                    continue
                if text not in sources[source_name]:
                    continue
                candidate = sources[source_name][text]
                if source_name == "cedict" and _is_crossref(candidate):
                    kaikki_entry = sources["kaikki"].get(text)
                    if kaikki_entry and not _is_crossref(kaikki_entry) and "kaikki" != deprecated_source:
                        winner = kaikki_entry
                        winner_name = "kaikki"
                        break
                winner = candidate
                winner_name = source_name
                break

        if winner is None:
            continue

        entry = {
            "source": winner_name,
            "definitions": winner.definitions,
        }
        if winner.traditional != winner.simplified:
            entry["traditional"] = winner.traditional
        if winner.pinyin:
            entry["pinyin"] = winner.pinyin
        # etymology_replace overrides etymology_text
        if text in def_ov.get("etymology_replace", {}):
            entry["etymology_text"] = def_ov["etymology_replace"][text]
        elif winner.etymology_text:
            entry["etymology_text"] = winner.etymology_text
        entries[text] = entry
        counts[winner_name] = counts[winner_name] + 1

    # Build output
    result: dict = {}

    # Preserve prefer section
    if prio and prio.prefer:
        result["prefer"] = dict(sorted(prio.prefer.items()))

    # Preserve define section (manual definitions)
    if prio and prio.define:
        result["define"] = {
            text: entry.definitions[0] for text, entry in sorted(prio.define.items())
        }

    result["entries"] = entries

    with open(output, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
        f.write("\n")

    typer.echo(f"Resolved {len(entries)} definitions for {len(wubi_texts)} wubi texts")
    for source_name in SOURCE_ORDER:
        typer.echo(f"  {source_name}: {counts[source_name]}")
    if prio and prio.define:
        typer.echo(f"  manual: {len(prio.define)}")
    if override_count:
        typer.echo(f"  definition_overrides: {override_count}")
    typer.echo(f"Written to {output}")


@app.command()
def compare_definitions(
    wubi_dict: Path | None = typer.Option(
        None,
        help="Path to the Wubi 06 dictionary (rime format)",
    ),
    kaikki_dict: Path | None = typer.Option(
        None,
        help="Path to the kaikki.org Chinese Wiktionary JSONL",
    ),
    handedict_dict: Path | None = typer.Option(
        None,
        help="Path to the HanDeDict English machine-translation zip",
    ),
    priority_file: Path | None = typer.Option(
        None,
        "--priority",
        help="Path to priority.json (manual overrides to preserve)",
    ),
    output: Path = typer.Option(
        Path("definition_comparison.jsonl"),
        help="Output path for the LDJSON comparison file",
    ),
    multi_only: bool = typer.Option(
        False,
        "--multi-only",
        help="Only include texts with definitions from 2+ sources",
    ),
) -> None:
    """Write an LDJSON file comparing definitions from all sources.

    Each line is a JSON object with the text, which source currently wins,
    and the definitions available from each source. Use this to review
    source quality and update priority.json's 'prefer' section.
    """
    import json

    wubi_texts, sources, prio = _load_definition_sources(
        wubi_dict,
        kaikki_dict,
        handedict_dict,
        priority_file,
    )

    written = 0
    multi_source = 0
    with open(output, "w", encoding="utf-8") as f:
        for text in sorted(wubi_texts):
            available: dict[str, dict] = {}
            for source_name in SOURCE_ORDER:
                if text in sources[source_name]:
                    entry = sources[source_name][text]
                    d: dict = {"definitions": entry.definitions}
                    if entry.pinyin:
                        d["pinyin"] = entry.pinyin
                    if entry.traditional != entry.simplified:
                        d["traditional"] = entry.traditional
                    available[source_name] = d

            is_manual = bool(prio and text in prio.define)

            if not available and not is_manual:
                continue

            has_multiple = len(available) > 1
            if has_multiple:
                multi_source += 1
            if multi_only and not has_multiple:
                continue

            # Determine current winner
            preferred = prio.prefer.get(text) if prio else None
            if is_manual:
                selected = "manual"
            elif preferred and preferred in available:
                selected = preferred
            elif available:
                selected = next(s for s in SOURCE_ORDER if s in available)
            else:
                selected = "manual"

            line: dict = {
                "text": text,
                "selected": selected,
            }
            if is_manual:
                line["manual"] = prio.define[text].definitions[0]
            if preferred:
                line["preferred"] = True
            if available:
                line["sources"] = available

            f.write(json.dumps(line, ensure_ascii=False) + "\n")
            written += 1

    typer.echo(f"Written {written} entries to {output}")
    typer.echo(f"  {multi_source} texts have definitions from 2+ sources")


@app.command()
def stats(
    wubi_dict: Path = typer.Option(
        DATA / "06" / "wubi.dict.yaml",
        help="Path to the Wubi 06 dictionary (rime format)",
    ),
    spelling_dict: Path = typer.Option(
        DATA / "06" / "wb_spelling.dict.yaml",
        help="Path to the wb_spelling pseudo-dictionary",
    ),
    hanzi_dict: Path = typer.Option(
        DATA / "dictionary.jsonl",
        help="Path to the Make Me a Hanzi dictionary",
    ),
    graphics_dict: Path = typer.Option(
        DATA / "graphics.jsonl.gz",
        help="Path to the merged graphics file",
    ),
    definitions_path: Path = typer.Option(
        DATA / "source_selection.json",
        "--definitions",
        help="Path to source_selection.json (pre-resolved definitions)",
    ),
) -> None:
    """Show coverage statistics: what wubi needs vs what each source provides."""
    import json

    from tabulate import tabulate

    from triewubi.parsers import makemeahanzi, wb_spelling, wubi_dict as wd

    wubi_entries = wd.parse(wubi_dict)
    wubi_chars = {e.text for e in wubi_entries if len(e.text) == 1}
    wubi_phrases = {e.text for e in wubi_entries if len(e.text) > 1}
    wubi_all = wubi_chars | wubi_phrases

    spelling = wb_spelling.parse(spelling_dict)
    hanzi = makemeahanzi.parse(hanzi_dict)
    graphics = makemeahanzi.parse_graphics(graphics_dict)

    sel_data = json.loads(definitions_path.read_text(encoding="utf-8"))
    def_entries = sel_data.get("entries", {})
    manual_defs = sel_data.get("define", {})

    # Count definitions by source for chars vs phrases
    def_by_source_chars: dict[str, int] = {}
    def_by_source_phrases: dict[str, int] = {}
    for text, entry in def_entries.items():
        src = entry.get("source", "?")
        if len(text) == 1:
            def_by_source_chars[src] = def_by_source_chars.get(src, 0) + 1
        else:
            def_by_source_phrases[src] = def_by_source_phrases.get(src, 0) + 1
    for text in manual_defs:
        if len(text) == 1:
            def_by_source_chars["manual"] = def_by_source_chars.get("manual", 0) + 1
        else:
            def_by_source_phrases["manual"] = def_by_source_phrases.get("manual", 0) + 1

    chars_with_defs = {t for t in def_entries if len(t) == 1} | {
        t for t in manual_defs if len(t) == 1
    }
    phrases_with_defs = {t for t in def_entries if len(t) > 1} | {
        t for t in manual_defs if len(t) > 1
    }

    def pct(n: int, total: int) -> str:
        return f"{n / total * 100:.1f}%" if total else "—"

    def row(label: str, have: int, need: int) -> list:
        return [label, f"{have:,}", f"{need:,}", pct(have, need)]

    # --- Stroke data table (with per-source breakdown) ---
    mmah_graphics = makemeahanzi.parse_graphics(
        SOURCES / "makemeahanzi" / "graphics.txt"
    )
    mmah_only = mmah_graphics.keys() & wubi_chars

    animcjk_s = makemeahanzi.parse_graphics(SOURCES / "animCJK" / "graphicsZhHans.txt")
    animcjk_t = makemeahanzi.parse_graphics(SOURCES / "animCJK" / "graphicsZhHant.txt")
    animcjk_new = (animcjk_s.keys() | animcjk_t.keys()) & wubi_chars - mmah_only

    merged_have = graphics.keys() & wubi_chars
    gw_chars = merged_have - mmah_only - animcjk_new

    typer.echo("Stroke data (characters only)")
    typer.echo(
        tabulate(
            [
                row("makemeahanzi", len(mmah_only), len(wubi_chars)),
                row("AnimCJK (new)", len(animcjk_new), len(wubi_chars)),
                row("GlyphWiki Serif", len(gw_chars), len(wubi_chars)),
                row("  total", len(merged_have), len(wubi_chars)),
                row(
                    "  still missing",
                    len(wubi_chars) - len(merged_have),
                    len(wubi_chars),
                ),
            ],
            headers=["source", "have", "need", "coverage"],
            colalign=("left", "right", "right", "right"),
        )
    )

    typer.echo()

    # --- Decomposition / matches ---
    hanzi_with_matches = {k for k, v in hanzi.items() if v.matches and k in wubi_chars}
    hanzi_with_decomp = {
        k for k, v in hanzi.items() if v.decomposition and k in wubi_chars
    }

    typer.echo("Decomposition & matches (characters only)")
    typer.echo(
        tabulate(
            [
                row("matches (makemeahanzi)", len(hanzi_with_matches), len(wubi_chars)),
                row(
                    "decomposition (makemeahanzi)",
                    len(hanzi_with_decomp),
                    len(wubi_chars),
                ),
                row(
                    "  no matches",
                    len(wubi_chars) - len(hanzi_with_matches),
                    len(wubi_chars),
                ),
            ],
            headers=["data", "have", "need", "coverage"],
            colalign=("left", "right", "right", "right"),
        )
    )
    typer.echo(
        "  (chars without matches fall back to even stroke distribution across keys)"
    )

    typer.echo()

    # --- Spelling (pinyin / charset) ---
    typer.echo("Spelling / pinyin / charset (characters only)")
    typer.echo(
        tabulate(
            [
                row("wb_spelling", len(spelling.keys() & wubi_chars), len(wubi_chars)),
            ],
            headers=["source", "have", "need", "coverage"],
            colalign=("left", "right", "right", "right"),
        )
    )

    typer.echo()

    # --- Definitions table ---
    def_sources = sorted(
        set(def_by_source_chars) | set(def_by_source_phrases),
        key=lambda s: SOURCE_ORDER.index(s) if s in SOURCE_ORDER else len(SOURCE_ORDER),
    )

    typer.echo("Definitions (characters)")
    char_rows = [
        row(src, def_by_source_chars.get(src, 0), len(wubi_chars))
        for src in def_sources
    ]
    char_rows.append(row("  total", len(chars_with_defs & wubi_chars), len(wubi_chars)))
    char_rows.append(
        row(
            "  missing",
            len(wubi_chars) - len(chars_with_defs & wubi_chars),
            len(wubi_chars),
        )
    )
    typer.echo(
        tabulate(
            char_rows,
            headers=["source", "have", "need", "coverage"],
            colalign=("left", "right", "right", "right"),
        )
    )

    typer.echo()

    typer.echo("Definitions (phrases)")
    phrase_rows = [
        row(src, def_by_source_phrases.get(src, 0), len(wubi_phrases))
        for src in def_sources
    ]
    phrase_rows.append(
        row("  total", len(phrases_with_defs & wubi_phrases), len(wubi_phrases))
    )
    phrase_rows.append(
        row(
            "  missing",
            len(wubi_phrases) - len(phrases_with_defs & wubi_phrases),
            len(wubi_phrases),
        )
    )
    typer.echo(
        tabulate(
            phrase_rows,
            headers=["source", "have", "need", "coverage"],
            colalign=("left", "right", "right", "right"),
        )
    )


@app.command()
def missing_graphics(
    wubi_dict: Path = typer.Option(
        DATA / "06" / "wubi.dict.yaml",
        help="Path to the Wubi 06 dictionary (rime format)",
    ),
    graphics_dict: Path = typer.Option(
        DATA / "graphics.jsonl.gz",
        help="Path to the merged graphics file",
    ),
) -> None:
    """List single characters that wubi can type but have no stroke data."""
    from triewubi.parsers import makemeahanzi, wubi_dict as wd

    wubi_entries = wd.parse(wubi_dict)
    graphics = makemeahanzi.parse_graphics(graphics_dict)

    # Collect unique single characters from wubi
    wubi_chars = {e.text for e in wubi_entries if len(e.text) == 1}
    missing = sorted(wubi_chars - graphics.keys())

    typer.echo(
        f"{len(wubi_chars)} single characters in wubi, "
        f"{len(graphics)} in graphics, "
        f"{len(missing)} missing"
    )
    for ch in missing:
        typer.echo(ch)


def _write_graphics(entries: dict[str, object], output: Path) -> None:
    """Write graphics entries as gzip-compressed NDJSON."""
    import gzip
    import json

    with gzip.open(output, "wt", encoding="utf-8") as f:
        for ch in sorted(entries, key=ord):
            entry = entries[ch]
            obj = {
                "character": entry.character,
                "strokes": entry.strokes,
                "medians": entry.medians,
                "source": entry.source,
            }
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")


@app.command()
def merge_graphics(
    makemeahanzi_graphics: Path = typer.Option(
        SOURCES / "makemeahanzi" / "graphics.txt",
        help="Path to makemeahanzi graphics.txt (base)",
    ),
    animcjk_graphics: list[Path] = typer.Option(
        [
            SOURCES / "animCJK" / "graphicsZhHans.txt",
            SOURCES / "animCJK" / "graphicsZhHant.txt",
        ],
        help="AnimCJK graphics files to merge (repeatable)",
    ),
    output: Path = typer.Option(
        DATA / "graphics.jsonl.gz",
        help="Output path for the merged graphics file",
    ),
) -> None:
    """Merge makemeahanzi and AnimCJK graphics into a single file.

    makemeahanzi is the base; AnimCJK characters are added only if not
    already present. Output is NDJSON in the makemeahanzi schema.
    """
    import json

    from triewubi.parsers import makemeahanzi

    typer.echo(f"Loading makemeahanzi graphics from {makemeahanzi_graphics} ...")
    base = makemeahanzi.parse_graphics(makemeahanzi_graphics)
    for entry in base.values():
        entry.source = "makemeahanzi"
    typer.echo(f"  {len(base)} characters")

    added = 0
    for supplement_path in animcjk_graphics:
        if not supplement_path.exists():
            typer.echo(f"  Skipping {supplement_path} (not found)")
            continue
        typer.echo(f"Loading AnimCJK graphics from {supplement_path} ...")
        supplement = makemeahanzi.parse_graphics(supplement_path)
        new_chars = supplement.keys() - base.keys()
        for ch in new_chars:
            supplement[ch].source = "animcjk"
            base[ch] = supplement[ch]
        typer.echo(f"  {len(supplement)} characters, {len(new_chars)} new")
        added += len(new_chars)

    # Write sorted by character codepoint
    _write_graphics(base, output)

    typer.echo(f"Merged: {len(base)} total ({added} added from AnimCJK)")
    typer.echo(f"Written to {output}")


@app.command()
def build_glyphwiki(
    dump_path: Path = typer.Option(
        SOURCES / "kage-engine" / "dump_newest_only.txt",
        "--dump",
        help="Path to GlyphWiki dump_newest_only.txt",
    ),
    wubi_dict: Path = typer.Option(
        SOURCES / "rime-wubi" / "tables" / "06" / "wubi.dict.yaml",
        help="Path to the Wubi 06 dictionary (rime format)",
    ),
    graphics_path: Path = typer.Option(
        DATA / "graphics.jsonl.gz",
        "--graphics",
        help="Path to the current merged graphics file",
    ),
    output: Path = typer.Option(
        DATA / "graphics.jsonl.gz",
        help="Output path (merged result, overwrites input by default)",
    ),
) -> None:
    """Generate makemeahanzi-format graphics from GlyphWiki for missing characters.

    Loads the GlyphWiki dump, identifies wubi characters missing from the
    existing graphics file, renders them via kage-engine, and merges the
    results into the output file.
    """
    import json

    from triewubi.parsers import glyphwiki, makemeahanzi, wubi_dict as wd

    typer.echo(f"Loading wubi dict from {wubi_dict} ...")
    wubi_entries = wd.parse(wubi_dict)
    wubi_chars = {e.text for e in wubi_entries if len(e.text) == 1}
    typer.echo(f"  {len(wubi_chars)} single characters")

    typer.echo(f"Loading existing graphics from {graphics_path} ...")
    existing = makemeahanzi.parse_graphics(graphics_path)
    typer.echo(f"  {len(existing)} characters")

    missing = sorted(wubi_chars - existing.keys(), key=ord)
    typer.echo(f"  {len(missing)} characters to generate")

    if not missing:
        typer.echo("Nothing to do.")
        return

    typer.echo(f"Loading GlyphWiki dump from {dump_path} ...")
    dump = glyphwiki.load_dump(dump_path)
    typer.echo(f"  {len(dump)} glyph entries")

    typer.echo("Initializing kage-engine ...")
    kage = glyphwiki._init_kage(dump)

    typer.echo("Generating graphics ...")
    generated = 0
    failed = 0
    for i, char in enumerate(missing):
        entry = glyphwiki.convert_character(char, kage, dump)
        if entry is not None:
            entry.source = "glyphwiki"
            existing[char] = entry
            generated += 1
        else:
            failed += 1
        if (i + 1) % 1000 == 0:
            typer.echo(
                f"  {i + 1}/{len(missing)} processed ({generated} ok, {failed} failed)"
            )

    typer.echo(f"Generated {generated}, failed {failed}")

    # Write merged output
    _write_graphics(existing, output)

    typer.echo(f"Written {len(existing)} total characters to {output}")


@app.command()
def diagnose_glyphwiki(
    dump_path: Path = typer.Option(
        SOURCES / "kage-engine" / "dump_newest_only.txt",
        "--dump",
        help="Path to the GlyphWiki dump file",
    ),
    wubi_dict: Path = typer.Option(
        SOURCES / "rime-wubi" / "tables" / "06" / "wubi.dict.yaml",
        help="Path to the Wubi 06 dictionary (rime format)",
    ),
    graphics_path: Path = typer.Option(
        DATA / "graphics.jsonl.gz",
        "--graphics",
        help="Path to the current merged graphics file",
    ),
    output: Path = typer.Option(
        DATA / "glyphwiki_diagnostics.json",
        help="Output path for diagnostics JSON",
    ),
) -> None:
    """Diagnose why characters with KAGE data fail to render.

    Identifies missing characters, runs each through the rendering pipeline
    with error capture, and outputs a categorized report.
    """
    import json
    from collections import Counter

    from triewubi.parsers import glyphwiki, makemeahanzi, wubi_dict as wd

    typer.echo(f"Loading wubi dict from {wubi_dict} ...")
    wubi_entries = wd.parse(wubi_dict)
    wubi_chars = {e.text for e in wubi_entries if len(e.text) == 1}
    typer.echo(f"  {len(wubi_chars)} single characters")

    typer.echo(f"Loading existing graphics from {graphics_path} ...")
    existing = makemeahanzi.parse_graphics(graphics_path)
    typer.echo(f"  {len(existing)} characters")

    missing = sorted(wubi_chars - existing.keys(), key=ord)
    typer.echo(f"  {len(missing)} characters to diagnose")

    if not missing:
        typer.echo("Nothing to diagnose — all characters have graphics.")
        return

    typer.echo(f"Loading GlyphWiki dump from {dump_path} ...")
    dump = glyphwiki.load_dump(dump_path)
    typer.echo(f"  {len(dump)} glyph entries")

    typer.echo("Initializing kage-engine ...")
    kage = glyphwiki._init_kage(dump)

    typer.echo("Diagnosing ...")
    characters: list[dict] = []
    stage_counts: Counter[str] = Counter()
    exception_counts: Counter[str] = Counter()
    component_counts: Counter[str] = Counter()

    for i, char in enumerate(missing):
        diag = glyphwiki.diagnose_character(char, kage, dump)
        characters.append(diag)
        stage_counts[diag["stage"]] += 1

        if "error_type" in diag:
            key = f"{diag['error_type']}: {diag['error_message']}"
            exception_counts[key] += 1

        for comp in diag.get("missing_components", []):
            component_counts[comp] += 1

        if (i + 1) % 500 == 0:
            typer.echo(f"  {i + 1}/{len(missing)} diagnosed")

    # Print summary
    typer.echo(f"\n{'Stage':<25} {'Count':>6}")
    typer.echo("-" * 33)
    for stage in [
        "no_kage_data",
        "missing_components",
        "get_strokes_exception",
        "zero_strokes",
        "serif_exception",
        "zero_rendered",
        "success",
    ]:
        count = stage_counts.get(stage, 0)
        if count:
            typer.echo(f"{stage:<25} {count:>6}")

    if exception_counts:
        typer.echo(f"\n{'Exception':<60} {'Count':>6}")
        typer.echo("-" * 68)
        for exc, count in exception_counts.most_common(20):
            label = exc[:58] if len(exc) > 58 else exc
            typer.echo(f"{label:<60} {count:>6}")

    if component_counts:
        typer.echo(f"\n{'Missing component':<40} {'Refs':>6}")
        typer.echo("-" * 48)
        for comp, count in component_counts.most_common(20):
            typer.echo(f"{comp:<40} {count:>6}")

    # Write JSON
    report = {
        "summary": {
            "total_missing": len(missing),
            **{
                stage: stage_counts.get(stage, 0)
                for stage in [
                    "no_kage_data",
                    "missing_components",
                    "get_strokes_exception",
                    "zero_strokes",
                    "serif_exception",
                    "zero_rendered",
                    "success",
                ]
            },
        },
        "exception_counts": dict(exception_counts.most_common()),
        "missing_component_names": dict(component_counts.most_common()),
        "characters": characters,
    }
    with open(output, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    typer.echo(f"\nFull diagnostics written to {output}")


@app.command()
def fetch_glyphwiki(
    output: Path = typer.Option(
        SOURCES / "kage-engine" / "dump_newest_only.txt",
        help="Output path for the GlyphWiki dump file",
    ),
) -> None:
    """Download the GlyphWiki dump (dump_newest_only.txt).

    Downloads dump.tar.gz from glyphwiki.org, extracts dump_newest_only.txt,
    and writes it to the output path. This is needed by build-glyphwiki and
    diagnose-glyphwiki commands.
    """
    import io
    import tarfile
    import urllib.request

    url = "https://glyphwiki.org/dump.tar.gz"

    typer.echo(f"Downloading {url} ...")
    with urllib.request.urlopen(url) as resp:
        data = resp.read()
    typer.echo(f"  Downloaded {len(data) / 1024 / 1024:.1f} MB")

    typer.echo("Extracting dump_newest_only.txt ...")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        member = None
        for m in tar.getmembers():
            if m.name.endswith("dump_newest_only.txt"):
                member = m
                break
        if member is None:
            typer.echo("Error: dump_newest_only.txt not found in archive", err=True)
            raise typer.Exit(1)
        extracted = tar.extractfile(member)
        if extracted is None:
            typer.echo("Error: could not extract dump_newest_only.txt", err=True)
            raise typer.Exit(1)
        content = extracted.read()

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(content)
    typer.echo(f"  Wrote {len(content) / 1024 / 1024:.1f} MB to {output}")


@app.command()
def client(
    init: str = typer.Argument(
        "", help="Hanzi to pre-populate (restore previous session)"
    ),
    url: str = typer.Option("ws://127.0.0.1:8686/wubi/06/ws", help="WebSocket server URL"),
    c: bool = typer.Option(
        False, "-c", help="Headless: print buffer (like ctrl-c) and exit"
    ),
    q: bool = typer.Option(
        False, "-q", help="Headless: print screen text (like ctrl-q) and exit"
    ),
    j: bool = typer.Option(
        False, "-j", help="Headless: print JSON (like ctrl-j) and exit"
    ),
    log: bool = typer.Option(
        False, "-l", "--log", help="Write debug log to ./triewubi_client.log"
    ),
) -> None:
    """Interactive TUI client for browsing the Wubi trie."""
    if log:
        from triewubi.logging import setup_file_logging

        setup_file_logging("./triewubi_client.log")

    headless = c or q or j
    if headless:
        if not init:
            typer.echo(
                "Error: headless mode (-c/-q/-j) requires an init argument", err=True
            )
            raise typer.Exit(1)
        from triewubi.client import run_headless, ExitMode

        mode = ExitMode.JSON if j else ExitMode.SCREEN if q else ExitMode.BUFFER
        run_headless(url, init, mode)
    else:
        from triewubi.client import run

        run(url, init=init or None)


@app.command()
def definitions(
    text: str = typer.Argument("", help="Chinese text to look up (omit with --missing)"),
    missing: bool = typer.Option(
        False, "--missing", help="List wubi entries with no definition",
    ),
    phrases_only: bool = typer.Option(
        False, "--phrases-only", help="With --missing, only show multi-char phrases",
    ),
    limit: int = typer.Option(
        0, "--limit", "-n", help="Max entries to show (0 = unlimited)",
    ),
) -> None:
    """Show definitions from all sources for a given text.

    With --missing, lists wubi entries that have no definition in any source.
    """
    import json

    from triewubi.parsers import (
        cedict as cd,
        definition_overrides as defov,
        handedict as hd,
        kaikki as kk,
        makemeahanzi,
        priority as prio_mod,
    )

    if missing:
        _definitions_missing(phrases_only, limit)
        return

    if not text:
        typer.echo("Error: TEXT argument required (or use --missing)", err=True)
        raise typer.Exit(1)

    # Load all sources
    cedict = cd.parse()
    kaikki_path = DATA / "kaikki.jsonl"
    kaikki: dict = {}
    if kaikki_path.exists():
        kaikki = kk.parse(kaikki_path)
    handedict_path = DATA / "handedict_en.tab.zip"
    handedict: dict = {}
    if handedict_path.exists():
        handedict = hd.parse(handedict_path)
    hanzi_path = DATA / "dictionary.jsonl"
    hanzi: dict = {}
    if hanzi_path.exists():
        hanzi = makemeahanzi.parse(hanzi_path)
    def_ov = defov.load()
    prio = prio_mod.parse() if prio_mod.PRIORITY_JSON.exists() else None

    # Load source_selection for active source info
    sel_path = DATA / "source_selection.json"
    sel_data: dict = {}
    if sel_path.exists():
        sel_data = json.loads(sel_path.read_text(encoding="utf-8"))

    # Display header
    pinyin_parts: list[str] = []
    ce = cedict.get(text)
    if ce and ce.pinyin:
        pinyin_parts.append(ce.pinyin)
    typer.echo(f"\n{text}  {' '.join(pinyin_parts)}\n")

    # Show each source
    sources_found: dict[str, str] = {}

    if ce:
        defn = "; ".join(ce.definitions)
        sources_found["cedict"] = defn
        typer.echo(f"  {'cedict':<15} {defn}")
    else:
        typer.echo(f"  {'cedict':<15} (no entry)")

    ke = kaikki.get(text)
    if ke:
        defn = "; ".join(ke.definitions)
        sources_found["kaikki"] = defn
        typer.echo(f"  {'kaikki':<15} {defn}")
    else:
        typer.echo(f"  {'kaikki':<15} (no entry)")

    he = handedict.get(text)
    if he:
        defn = "; ".join(he.definitions)
        sources_found["handedict"] = defn
        typer.echo(f"  {'handedict':<15} {defn}")
    else:
        typer.echo(f"  {'handedict':<15} (no entry)")

    # makemeahanzi (single chars only)
    hz = hanzi.get(text) if len(text) == 1 else None
    if hz and hz.definition:
        sources_found["makemeahanzi"] = hz.definition
        typer.echo(f"  {'makemeahanzi':<15} {hz.definition}")
    else:
        typer.echo(f"  {'makemeahanzi':<15} (no entry)")

    # priority.json manual definition
    if prio and text in prio.define:
        prio_defn = prio.define[text].definitions[0]
        sources_found["priority"] = prio_defn
        typer.echo(f"  {'priority':<15} {prio_defn}")

    # source_selection.json manual definition (define section)
    sel_manual = sel_data.get("define", {}).get(text)
    if sel_manual:
        sources_found["manual"] = sel_manual
        typer.echo(f"  {'manual':<15} {sel_manual}")

    # definition_overrides.json replacement
    if text in def_ov.get("replace", {}):
        ov_defn = def_ov["replace"][text]
        sources_found["override"] = ov_defn
        typer.echo(f"  {'override':<15} {ov_defn}")

    # Deprecation
    if text in def_ov.get("deprecate", {}):
        dep_src = def_ov["deprecate"][text]
        typer.echo(f"\n  [deprecation: skip {dep_src}]")

    # Etymology
    typer.echo()
    etym_shown = False
    if text in def_ov.get("etymology_replace", {}):
        typer.echo(f"  etymology (override): {def_ov['etymology_replace'][text]}")
        etym_shown = True
    if ce and ce.etymology_text:
        typer.echo(f"  etymology (kaikki): {ce.etymology_text}")
        etym_shown = True
    if hz and hz.etymology:
        hint = hz.etymology.get("hint", "")
        etype = hz.etymology.get("type", "")
        if hint:
            typer.echo(f"  etymology (makemeahanzi): {etype}: {hint}")
            etym_shown = True
    if not etym_shown:
        typer.echo("  etymology: (none)")

    # Active source
    typer.echo()
    if text in def_ov.get("replace", {}):
        typer.echo(f"  → active: override (from definition_overrides.json)")
    elif text in def_ov.get("deprecate", {}):
        typer.echo(f"  → active: (deprecated — {def_ov['deprecate'][text]} skipped)")
    else:
        sel_entries = sel_data.get("entries", {})
        manual_defs = sel_data.get("define", {})
        if text in manual_defs:
            typer.echo(f"  → active: manual (from source_selection.json define)")
        elif text in sel_entries:
            src = sel_entries[text].get("source", "?")
            typer.echo(f"  → active: {src} (from source_selection.json)")
        elif sources_found:
            # Best guess from source order
            for s in ["cedict", "kaikki", "handedict", "makemeahanzi"]:
                if s in sources_found:
                    typer.echo(f"  → active: {s} (default priority)")
                    break
        else:
            typer.echo("  → active: (no definition available)")
    typer.echo()


@app.command()
def related(
    text: str = typer.Argument(..., help="Chinese text to look up"),
) -> None:
    """Show related characters/phrases for a given text."""
    import json

    path = DATA / "related.json"
    if not path.exists():
        typer.echo("Error: related.json not found. Run `twctl build-related` first.", err=True)
        raise typer.Exit(1)

    from triewubi.parsers import source_selection

    data: dict[str, list[dict]] = json.loads(path.read_text(encoding="utf-8"))
    definitions = source_selection.load()

    # For multi-char text, synthesize constituent entries + last char's related
    if len(text) > 1:
        rels = []
        seen: set[str] = set()
        # Add last char's related first to build the seen set
        last_rels = data.get(text[-1], [])
        seen = {r["char"] for r in last_rels}
        # Prepend constituent characters
        for ch in text:
            if ch not in seen:
                seen.add(ch)
                rels.append({"char": ch, "type": "constituent"})
        rels.extend(last_rels)
    else:
        rels = data.get(text, [])

    if not rels:
        typer.echo(f"\n{text}  (no related entries)\n")
        return

    _TYPE_TAGS = {
        "constituent": "◇ char",
        "more-popular-variant": "▸ common",
        "less-popular-variant": "◂ rare",
        "component": "⊃ part",
        "component-of": "⊂ used in",
        "phonetic": "♪ sound",
        "semantic": "≡ meaning",
        "etymology": "≡ etymology",
        "in-phrase": "» phrase",
        "homophone": "♪ homophone",
    }

    # Header with active definition
    defn_entry = definitions.get(text)
    defn_str = "; ".join(defn_entry.definitions) if defn_entry and defn_entry.definitions else ""
    if defn_str:
        typer.echo(f"\n{text}  {defn_str}\n")
    else:
        typer.echo(f"\n{text}\n")
    for r in rels:
        ch = r["char"]
        rtype = r["type"]
        tag = _TYPE_TAGS.get(rtype, rtype)
        extra = ""
        if rtype in ("in-phrase", "constituent"):
            # Prefer live definition over baked-in one
            de = definitions.get(ch)
            defn = "; ".join(de.definitions) if de and de.definitions else r.get("definition", "")
            if defn:
                extra = f"  {defn}"
        elif rtype in ("homophone", "more-popular-variant", "less-popular-variant"):
            pinyin = r.get("pinyin", "")
            if pinyin:
                extra = f"  {pinyin}"
        typer.echo(f"  {tag:<15} {ch}{extra}")
    typer.echo()


def _definitions_missing(phrases_only: bool, limit: int) -> None:
    """List wubi entries with no definition in source_selection.json."""
    import json

    from triewubi.parsers import (
        definition_overrides as defov,
        wubi_dict as wd,
    )

    wubi_path = DATA / "06" / "wubi.dict.yaml"
    if not wubi_path.exists():
        typer.echo(f"Wubi dict not found: {wubi_path}", err=True)
        raise typer.Exit(1)

    entries = wd.parse(wubi_path)
    wubi_texts: set[str] = set()
    for e in entries:
        if phrases_only and len(e.text) <= 1:
            continue
        wubi_texts.add(e.text)

    sel_path = DATA / "source_selection.json"
    sel_data: dict = {}
    if sel_path.exists():
        sel_data = json.loads(sel_path.read_text(encoding="utf-8"))
    sel_entries = sel_data.get("entries", {})
    manual_defs = sel_data.get("define", {})

    def_ov = defov.load()
    ov_replace = def_ov.get("replace", {})

    has_def = set(sel_entries) | set(manual_defs) | set(ov_replace)
    missing = sorted(wubi_texts - has_def, key=lambda t: (-len(t), t))

    shown = 0
    for text in missing:
        if limit and shown >= limit:
            break
        typer.echo(text)
        shown += 1

    n_chars = sum(1 for t in missing if len(t) == 1)
    n_phrases = sum(1 for t in missing if len(t) > 1)
    typer.echo(
        f"\n{len(missing)} missing ({n_chars} chars, {n_phrases} phrases)"
        f" / {len(wubi_texts)} total"
    )


@app.command()
def derive_radicals(
    wubi_dict: Path = typer.Option(
        DATA / "06" / "wubi.dict.yaml",
        help="Path to the Wubi 06 dictionary (rime format)",
    ),
    hanzi_dict: Path = typer.Option(
        DATA / "dictionary.jsonl",
        help="Path to the Make Me a Hanzi dictionary",
    ),
    graphics_dict: Path = typer.Option(
        DATA / "graphics.jsonl.gz",
        help="Path to the merged graphics file (stroke SVG data)",
    ),
    max_strokes: int = typer.Option(
        6,
        "--max-strokes",
        help="Only show missing radicals with <= this many strokes",
    ),
    show_all: bool = typer.Option(
        False,
        "--all",
        help="Show all derived radicals, not just missing ones",
    ),
) -> None:
    """Derive which radicals belong to each key from the wubi corpus.

    Cross-references wubi stems with IDS decompositions to find which
    atomic characters (字根) map to each key.  Compares against the
    current radicals list in keys.py and reports what's missing.
    """
    import json
    from collections import Counter, defaultdict

    from tabulate import tabulate

    from triewubi.keys import KEYS
    from triewubi.parsers import makemeahanzi, wubi_dict as wd
    from triewubi.stroke_viz import _parse_top_components

    typer.echo("Loading data ...")
    hanzi = makemeahanzi.parse(hanzi_dict)
    wubi_entries = wd.parse(wubi_dict)

    # Load graphics for stroke counts
    stroke_counts: dict[str, int] = {}
    if graphics_dict.exists():
        with open(graphics_dict) as f:
            for line in f:
                obj = json.loads(line)
                ch = obj.get("character", "")
                if ch:
                    stroke_counts[ch] = len(obj.get("strokes", []))

    # Build char → stem lookup (prefer longest stem)
    char_stems: dict[str, str] = {}
    for entry in wubi_entries:
        if len(entry.text) != 1:
            continue
        stem = entry.stem or entry.code
        if not stem:
            continue
        if entry.text not in char_stems or len(stem) > len(char_stems[entry.text]):
            char_stems[entry.text] = stem

    # Find atomic characters (no further decomposition)
    atomic = set()
    for char, he in hanzi.items():
        d = he.decomposition
        if d == "？" or len(d) == 1:
            atomic.add(char)

    # Key-face characters (stem is all same letter)
    key_face = set()
    for char, stem in char_stems.items():
        if len(stem) == 4 and len(set(stem)) == 1:
            key_face.add(char)

    # Collect radicals per key:
    # 1. Key-face characters (stem = xxxx, all same letter) — the char IS the key's radical
    # 2. Atomic characters whose own stem starts with a given key letter
    # We DON'T count IDS sub-components, since those leak across key boundaries
    # and produce noise (e.g. 心 appearing on every key).
    key_atoms: dict[str, Counter] = defaultdict(Counter)
    for char, stem in char_stems.items():
        if not stem:
            continue
        if char in key_face:
            key_atoms[stem[0]][char] += 100
        elif char in atomic:
            key_atoms[stem[0]][char] += 50

    # Report
    rows = []
    total_missing = 0
    for key_letter in "gfdsahjklmtrewqyuiopnbvcx":
        ki = KEYS[key_letter]
        current = set(ki.radicals)
        derived = key_atoms[key_letter]
        top = derived.most_common(40)

        missing = []
        for char, count in top:
            if char in current:
                continue
            cp = ord(char)
            # Skip CJK extension blocks (rare chars)
            if 0x3400 <= cp <= 0x4DBF or 0x20000 <= cp <= 0x2FA1F:
                continue
            nstrokes = stroke_counts.get(char, 99)
            if nstrokes <= max_strokes:
                missing.append((char, count, nstrokes))

        if show_all:
            current_list = " ".join(ki.radicals)
            derived_list = " ".join(
                f"{c}"
                for c, n in top[:15]
                if ord(c) <= 0x9FFF and stroke_counts.get(c, 99) <= max_strokes
            )
            rows.append([key_letter.upper(), current_list, derived_list])
        elif missing:
            total_missing += len(missing)
            missing_str = " ".join(f"{c}({n}s)" for c, n, n in missing)
            rows.append(
                [
                    key_letter.upper(),
                    " ".join(ki.radicals),
                    missing_str,
                ]
            )

    if show_all:
        typer.echo(
            tabulate(
                rows,
                headers=[
                    "Key",
                    "Current radicals",
                    f"Derived (≤{max_strokes} strokes)",
                ],
                colalign=("center", "left", "left"),
            )
        )
    elif rows:
        typer.echo(
            tabulate(
                rows,
                headers=[
                    "Key",
                    "Current radicals",
                    f"Missing (≤{max_strokes} strokes)",
                ],
                colalign=("center", "left", "left"),
            )
        )
        typer.echo(f"\n{total_missing} missing radicals across {len(rows)} keys")
    else:
        typer.echo("No missing radicals found!")


@app.command()
def inspect_radicals(
    prefix: str = typer.Argument(
        "", help="Wubi prefix to inspect (e.g. 'ag'). Empty = root."
    ),
    hanzi_dict: Path = typer.Option(
        DATA / "dictionary.jsonl",
        help="Path to the Make Me a Hanzi dictionary",
    ),
    definitions_path: Path = typer.Option(
        DATA / "source_selection.json",
        "--definitions",
        help="Path to source_selection.json",
    ),
    version: str = typer.Option(
        "06",
        "--version",
        help="Wubi version (86, 98, 06)",
    ),
) -> None:
    """Show live radicals at a trie prefix — which radicals are still reachable.

    For each branch key, shows the narrowed radical set vs the full set.
    Useful for debugging radical matching and verifying coverage improvements.
    """
    from tabulate import tabulate

    from triewubi.keys import VERSIONS
    from triewubi.parsers import (
        makemeahanzi,
        match_overrides,
        source_selection,
        wb_spelling,
        wubi_dict as wd,
    )
    from triewubi.trie import build

    if version not in VERSIONS:
        typer.echo(f"Unknown version '{version}'. Valid: {', '.join(sorted(VERSIONS))}", err=True)
        raise typer.Exit(1)

    keys = VERSIONS[version]["keys"]
    ver_dir = DATA / version
    wubi_path = ver_dir / "wubi.dict.yaml"
    if not wubi_path.exists():
        wubi_path = SOURCES / "rime-wubi" / "tables" / version / "wubi.dict.yaml"

    typer.echo("Loading data ...")
    entries = wd.parse(wubi_path)
    spelling_path = ver_dir / "wb_spelling.dict.yaml"
    if not spelling_path.exists():
        spelling_path = SOURCES / "rime-wubi" / "tables" / version / "wb_spelling.dict.yaml"
    spelling = wb_spelling.parse(spelling_path) if spelling_path.exists() else {}
    hanzi = makemeahanzi.parse(hanzi_dict)
    defs = source_selection.load(definitions_path) if definitions_path.exists() else {}
    overrides = match_overrides.load(version=version)
    trie = build(entries, spelling, hanzi, defs, overrides=overrides, keys=keys)

    # Handle digit suffix: "amu1" → prefix "amu", select candidate 1
    select_idx = None
    if prefix and prefix[-1].isdigit():
        select_idx = int(prefix[-1]) - 1
        prefix = prefix[:-1]

    state = trie.state(prefix)
    matches = state.get("matches", [])
    branches = state.get("branches", {})

    if matches:
        match_chars = " ".join(m["text"] for m in matches[:8])
        typer.echo(f"Matches at '{prefix}': {match_chars}")

    # Auto-select when there's exactly one match
    auto_selected = False
    if select_idx is None and len(matches) == 1:
        select_idx = 0
        auto_selected = True

    # Digit suffix (or auto) selects a candidate — show its radicals
    if select_idx is not None and matches and select_idx < len(matches):
        selected = matches[select_idx]
        if not auto_selected:
            parts = []
            for i, m in enumerate(matches[:9]):
                if i == select_idx:
                    parts.append(m["text"])
                else:
                    parts.append(f"({m['text']})")
            typer.echo(f"  {select_idx + 1}. {' '.join(parts)}")
            typer.echo()

        # Show radicals for the selected text using per-character narrowing
        text = selected["text"]
        stem = selected.get("stem") or prefix
        from triewubi.keys import describe_input, describe_input_for_char

        if len(text) == 1:
            im = describe_input_for_char(stem, text, hanzi, overrides, keys=keys)
        else:
            # Phrase: narrow each character's assigned keys independently
            from triewubi.radical_matching import identify_live_radicals
            from triewubi.stroke_viz import keys_per_char

            im = describe_input(prefix, keys=keys)
            kpc = keys_per_char(text, len(prefix))
            for char_idx, key_indices in enumerate(kpc):
                if not key_indices:
                    continue
                c = text[char_idx]
                ch_entry = trie.char_index.get(c)
                ch_stem = (ch_entry.stem or ch_entry.code) if ch_entry else ""
                if not ch_stem:
                    ch_stem = "".join(prefix[i] for i in key_indices)
                live = identify_live_radicals(c, ch_stem, hanzi, overrides, keys=keys)
                for ki in key_indices:
                    letter = prefix[ki]
                    if letter in live:
                        im["keys"][ki]["live_radicals"] = sorted(live[letter])

        for k in im.get("keys", []):
            if k.get("is_id_code"):
                label = k.get("id_code_label") or "id code"
                typer.echo(f"  {k['letter'].upper()} → id code: {label}")
            else:
                lr = k.get("live_radicals")
                full = " ".join(k["radicals"])
                if lr:
                    typer.echo(
                        f"  {k['letter'].upper()} → {' '.join(lr)}  (from: {full})"
                    )
                else:
                    typer.echo(f"  {k['letter'].upper()} → {full}")
        return

    if matches:
        # Show filtered input_meaning for single match
        im = state.get("input_meaning", {})
        for k in im.get("keys", []):
            lr = k.get("live_radicals")
            full = " ".join(k["radicals"])
            if lr:
                typer.echo(f"  {k['letter'].upper()} → {' '.join(lr)}  (from: {full})")
            else:
                typer.echo(f"  {k['letter'].upper()} → {full}")
        typer.echo()

    if not branches:
        typer.echo(f"No branches at '{prefix}'")
        return

    rows = []
    for key in sorted(branches, key=lambda k: "gfdsahjklmtrewqyuiopnbvcx".index(k)):
        branch = branches[key]
        ki = keys[key]
        lr = branch.get("live_radicals")
        full_count = len(ki.radicals)
        live_count = len(lr) if lr else full_count
        live_str = " ".join(lr) if lr else "(all)"
        count = branch["count"]
        top = " ".join(t["text"] for t in branch.get("top", [])[:3])
        rows.append(
            [
                key.upper(),
                f"{live_count}/{full_count}",
                live_str,
                count,
                top,
            ]
        )

    typer.echo(f"Branches at '{prefix}' ({state['total_reachable']} reachable):")
    typer.echo(
        tabulate(
            rows,
            headers=["Key", "Live", "Radicals", "Count", "Top matches"],
            colalign=("center", "center", "left", "right", "left"),
        )
    )


@app.command()
def radical_coverage(
    wubi_dict: Path = typer.Option(
        DATA / "06" / "wubi.dict.yaml",
        help="Path to the Wubi 06 dictionary (rime format)",
    ),
    hanzi_dict: Path = typer.Option(
        DATA / "dictionary.jsonl",
        help="Path to the Make Me a Hanzi dictionary",
    ),
    definitions_path: Path = typer.Option(
        DATA / "source_selection.json",
        "--definitions",
        help="Path to source_selection.json",
    ),
    show_unmatched: bool = typer.Option(
        False,
        "--unmatched",
        help="List characters with no radical match",
    ),
) -> None:
    """Show radical matching coverage — how many characters have identified radicals.

    Reports how many single characters have at least one stem position
    where the specific radical was identified (vs showing the full key list).
    """
    from tabulate import tabulate

    from triewubi.parsers import (
        makemeahanzi,
        wubi_dict as wd,
    )
    from triewubi.radical_matching import identify_live_radicals

    typer.echo("Loading data ...")
    wubi_entries = wd.parse(wubi_dict)
    hanzi = makemeahanzi.parse(hanzi_dict)

    # Gather unique chars with stems
    chars_with_stems: dict[str, str] = {}
    for entry in wubi_entries:
        if len(entry.text) != 1:
            continue
        stem = entry.stem or entry.code
        if not stem:
            continue
        if entry.text not in chars_with_stems or len(stem) > len(
            chars_with_stems[entry.text]
        ):
            chars_with_stems[entry.text] = stem

    total = len(chars_with_stems)
    matched_full = 0  # all stem positions identified
    matched_partial = 0  # some stem positions identified
    matched_none = 0
    unmatched_chars: list[str] = []
    positions_identified = 0
    positions_total = 0

    for char, stem in chars_with_stems.items():
        result = identify_live_radicals(char, stem, hanzi)
        n_positions = len(stem)
        n_identified = sum(1 for i, k in enumerate(stem) if k in result)
        positions_total += n_positions
        positions_identified += n_identified

        if n_identified == n_positions:
            matched_full += 1
        elif n_identified > 0:
            matched_partial += 1
        else:
            matched_none += 1
            if show_unmatched:
                unmatched_chars.append(char)

    def pct(n: int, t: int) -> str:
        return f"{n / t * 100:.1f}%" if t else "—"

    typer.echo(f"\nRadical matching coverage ({total:,} unique single characters):\n")
    typer.echo(
        tabulate(
            [
                ["fully matched", f"{matched_full:,}", pct(matched_full, total)],
                [
                    "partially matched",
                    f"{matched_partial:,}",
                    pct(matched_partial, total),
                ],
                ["no match", f"{matched_none:,}", pct(matched_none, total)],
                ["", "", ""],
                [
                    "stem positions matched",
                    f"{positions_identified:,}/{positions_total:,}",
                    pct(positions_identified, positions_total),
                ],
            ],
            headers=["", "count", "rate"],
            colalign=("left", "right", "right"),
        )
    )

    if show_unmatched and unmatched_chars:
        typer.echo(f"\nUnmatched characters ({len(unmatched_chars)}):")
        # Show in rows of 40
        for i in range(0, len(unmatched_chars), 40):
            typer.echo("  " + "".join(unmatched_chars[i : i + 40]))


_TYPE_PRIORITY = {
    "more-popular-variant": 0,
    "component": 1,
    "phonetic": 2,
    "semantic": 3,
    "etymology": 4,
    "in-phrase": 5,
    "component-of": 6,
    "homophone": 7,
    "less-popular-variant": 8,
}


@app.command()
def build_related(
    spelling_dict: Path = typer.Option(
        DATA / "06" / "wb_spelling.dict.yaml",
        help="Path to the wb_spelling pseudo-dictionary",
    ),
    hanzi_dict: Path = typer.Option(
        DATA / "dictionary.jsonl",
        help="Path to dictionary.jsonl (makemeahanzi)",
    ),
    wubi_dict: Path = typer.Option(
        DATA / "06" / "wubi.dict.yaml",
        help="Path to wubi.dict.yaml",
    ),
) -> None:
    """Build related.json — homophones, variants, and structural relationships."""
    from triewubi import build_graph
    from triewubi.build_recommendations import build

    typer.echo("Building homophone/variant relationships ...")
    rec_related = build(spelling_path=spelling_dict)

    typer.echo("Building structural graph relationships ...")
    graph_related = build_graph.build(
        hanzi_path=hanzi_dict,
        wubi_path=wubi_dict,
        spelling_path=spelling_dict,
    )

    # Merge: structural first, then homophones/variants
    all_chars = set(rec_related) | set(graph_related)
    related: dict[str, list[dict]] = {}
    for char in sorted(all_chars):
        merged = graph_related.get(char, []) + rec_related.get(char, [])
        merged.sort(
            key=lambda r: (_TYPE_PRIORITY.get(r["type"], 9), r.get("pop", 999_999))
        )
        if merged:
            related[char] = merged

    from collections import Counter

    by_type: Counter[str] = Counter()
    for rels in related.values():
        for r in rels:
            by_type[r["type"]] += 1

    out_path = DATA / "related.json"
    import json

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(related, f, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    import os

    fsize = os.path.getsize(out_path) / 1024 / 1024
    typer.echo(
        f"  {len(related):,} characters, {sum(by_type.values()):,} relationships"
    )
    for t, count in sorted(by_type.items()):
        typer.echo(f"    {t}: {count:,}")
    typer.echo(f"  Wrote {out_path} ({fsize:.1f} MB)")


@app.command()
def dump_svg(
    text: str = typer.Argument(help="Character(s) to render"),
    code: str = typer.Argument(help="Wubi code / stem"),
    output: Path = typer.Option(
        Path("/tmp/viz.svg"), "-o", "--output", help="Output SVG path"
    ),
) -> None:
    """Dump stroke visualization to a static SVG file."""
    from triewubi.dump_svg import build_svg

    build_svg(text, code, output, DATA)
    typer.echo(f"Wrote {output}")


def _find_next_unmapped() -> str:
    """Find the most frequent single character without a manual override."""
    from triewubi.parsers import hanzi_freq, match_overrides, wubi_dict

    overrides = match_overrides.load()
    freq = hanzi_freq.parse()
    wubi_entries = wubi_dict.parse(DATA / "06" / "wubi.dict.yaml")

    # Build char→stem mapping (prefer entries with stem, then longest code)
    char_stems: dict[str, str] = {}
    for e in wubi_entries:
        if len(e.text) != 1:
            continue
        existing = char_stems.get(e.text)
        if e.stem and (not existing or len(e.stem) > len(existing)):
            char_stems[e.text] = e.stem
        elif not existing:
            char_stems[e.text] = e.code

    # Find unmapped characters sorted by frequency rank
    candidates: list[tuple[int, str]] = []
    for char, stem in char_stems.items():
        if overrides.get(char, {}).get(stem):
            continue
        rank = freq.get(char)
        if rank is not None:
            candidates.append((rank, char))

    candidates.sort()
    if not candidates:
        typer.echo("All characters with frequency data have overrides!", err=True)
        raise typer.Exit(0)

    rank, char = candidates[0]
    stem = char_stems[char]
    mapped = sum(1 for c, s in char_stems.items() if overrides.get(c, {}).get(s))
    total_with_freq = sum(1 for c in char_stems if c in freq)
    typer.echo(
        f"Next: {char} (rank {rank}, stem {stem}) — {mapped}/{total_with_freq} mapped",
        err=True,
    )
    return char


def _main(
    init: str = typer.Argument(
        "", help="Hanzi to pre-populate (restore previous session)"
    ),
    browser: bool = typer.Option(
        False,
        "-b",
        "--browser",
        help="Static browser-only mode: serve the built site, no server/TUI",
    ),
    rebuild: bool = typer.Option(
        False, "--rebuild", help="With --browser: rebuild the static site first"
    ),
    port: int = typer.Option(DEFAULT_PORT, "-p", "--port", help="Server port"),
    c: bool = typer.Option(
        False, "-c", help="Headless: print buffer (like ctrl-c) and exit"
    ),
    q: bool = typer.Option(
        False, "-q", help="Headless: print screen text (like ctrl-q) and exit"
    ),
    j: bool = typer.Option(
        False, "-j", help="Headless: print JSON (like ctrl-j) and exit"
    ),
    log: bool = typer.Option(
        False, "-l", "--log", help="Write server log to ./triewubi_server.log"
    ),
    next_unmapped: bool = typer.Option(
        False, "--next", help="Jump to the most frequent unmapped character"
    ),
) -> None:
    """Wubi 06 trie browser.

    Default: starts the server and connects the TUI client (browsers can
    attach at the printed URL; --next also opens one for the edit flow).
    --browser: serves the prebuilt static site instead — the engine runs
    as compiled JS in the page, read-only, no server, no TUI. This is
    the same artifact that deploys to GitHub Pages.
    """
    import subprocess
    import time
    import webbrowser

    import httpx

    if next_unmapped:
        # Edit workflow: needs the real server (persistence), keeps the
        # TUI, and opens a browser tab attached to the same session.
        init = _find_next_unmapped()
        browser = False
        attach_browser = True
    else:
        attach_browser = False

    if browser:
        if c or q or j:
            typer.echo(
                "Error: headless modes (-c/-q/-j) need the server — "
                "drop --browser",
                err=True,
            )
            raise typer.Exit(1)
        site = Path("site")
        if rebuild or not (site / "manifest.json").exists():
            typer.echo("Building static site (twctl pages build) ...")
            from triewubi.pages_build import build_site

            resources = _load_versions()
            build_site(resources, site, echo=typer.echo)
        else:
            typer.echo(
                f"Serving existing {site}/ — run 'twctl pages build' "
                "(or tw --browser --rebuild) to refresh."
            )
        serve_proc = subprocess.Popen(
            ["twctl", "pages", "serve", "--port", str(port), "--dir", str(site)],
        )
        time.sleep(0.5)
        webbrowser.open(f"http://127.0.0.1:{port}/wubi/06/{init}")
        typer.echo("Static site running — Ctrl-C to stop.")
        try:
            serve_proc.wait()
        except KeyboardInterrupt:
            pass
        finally:
            serve_proc.terminate()
        return

    server_cmd = ["twctl", "serve", "--port", str(port)]
    if log:
        server_cmd.append("--log")

    server_proc = subprocess.Popen(
        server_cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL if not log else None,
    )

    # Wait for server to be ready
    url = f"http://127.0.0.1:{port}/health"
    for _ in range(50):
        try:
            httpx.get(url, timeout=0.2)
            break
        except (httpx.ConnectError, httpx.TimeoutException):
            time.sleep(0.1)
    else:
        typer.echo("Server failed to start", err=True)
        server_proc.kill()
        raise typer.Exit(1)

    if attach_browser:
        webbrowser.open(f"http://127.0.0.1:{port}/wubi/06/")

    ws_url = f"ws://127.0.0.1:{port}/wubi/06/ws"
    try:
        headless = c or q or j
        if headless:
            if not init:
                typer.echo(
                    "Error: headless mode (-c/-q/-j) requires an init argument",
                    err=True,
                )
                raise typer.Exit(1)
            from triewubi.client import ExitMode, run_headless

            mode = ExitMode.JSON if j else ExitMode.SCREEN if q else ExitMode.BUFFER
            run_headless(ws_url, init, mode)
        else:
            from triewubi.client import run

            run(ws_url, init=init or None)
    finally:
        server_proc.terminate()
        server_proc.wait(timeout=5)


def main() -> None:
    typer.run(_main)
