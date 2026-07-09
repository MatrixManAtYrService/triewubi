"""Static-site artifact serializers for the browser-only (GitHub Pages) mode.

The static build freezes everything the server computes on demand into
JSON artifacts that the Haxe-compiled engine and the browser-side
assembly glue consume:

- ``serialize_trie``    — the trie structure, entries, reverse indexes,
  live radicals, and an ``im`` side-table that captures the
  ``describe_input_for_char`` narrowing so ``radical_matching`` never
  has to run client-side.
- ``serialize_keys``    — the per-version key table with radical and
  mnemonic stroke data.  Strokes carry their classified *zone* int
  instead of a resolved color; the client colors
  ``zone == key.zone ? color : gray``, reproducing the server's
  zone-aware highlighting for any palette position.

Schema notes (kept terse because every byte ships to the browser):

Trie node:   {"e": [entry], "c": {letter: node}, "n": count, "lr": {letter: [rad]}}
Lean entry:  {"t": text, "w": weight, "s": stem?}
Fat entry:   lean + {"d": to_dict-with-definition-overrides}  (parity oracle only)
im block:    {"live": {letter: [rad]}, "id": [[pos, label]], "lvp": {pos: [rad]}}
             keyed "text|effective_code"; omitted when it would not
             change plain describe_input output.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

from triewubi.engine import BRANCH_ORDER
from triewubi.keys import (
    ZONE_NAMES,
    KeyInfo,
    MnemonicItem,
    describe_input_for_char,
)
from triewubi.parsers.makemeahanzi import GraphicsEntry
from triewubi.parsers.radical_atlas import RadicalForm
from triewubi.stroke_viz import COLORS, GRAY, QWERTY, classify_stroke, keys_per_char
from triewubi.trie import TrieEntry, TrieNode, WubiTrie


# ---------------------------------------------------------------------------
# Trie serialization
# ---------------------------------------------------------------------------


def serialize_trie(
    trie: WubiTrie,
    *,
    version: str = "",
    fat: bool = False,
    include_im: bool = True,
) -> dict:
    """Serialize a WubiTrie to the static-site JSON schema.

    ``fat=True`` embeds each entry's full ``to_dict()`` (with definition
    overrides applied) under ``"d"`` — used by the parity oracle so the
    JS engine's ``matches``/``committed`` fields byte-match the Python
    engine.  The lean form ships to the browser; definitions there come
    from the shared defs shards instead.

    ``include_im=False`` skips the (comparatively slow) input-meaning
    side-table; useful for structure-only tests.
    """
    im: dict[str, dict] = {}
    im_seen: set[str] = set()
    decompositions: dict[str, str] | None = None
    if include_im and trie.hanzi:
        decompositions = {
            ch: he.decomposition for ch, he in trie.hanzi.items() if he.decomposition
        }

    def entry_dict(e: TrieEntry) -> dict:
        d: dict = {"t": e.text, "w": e.weight}
        if e.stem:
            d["s"] = e.stem
        if fat:
            d["d"] = trie._apply_def_overrides(e.to_dict(), e.text)
        return d

    def im_char_block(char: str, prefix: str) -> None:
        """Record how describe_input_for_char differs from describe_input."""
        key = f"{char}|{prefix}"
        if key in im_seen:
            return
        im_seen.add(key)
        narrowed = describe_input_for_char(
            prefix,
            char,
            trie.hanzi,
            trie.overrides,
            keys=trie.keys,
            decompositions=decompositions,
        )
        live: dict[str, list[str]] = {}
        id_codes: list[list] = []
        for kd in narrowed["keys"]:
            if "live_radicals" in kd:
                live[kd["letter"]] = kd["live_radicals"]
            if kd.get("is_id_code"):
                id_codes.append([kd["position_in_code"] - 1, kd["id_code_label"]])
        block: dict = {}
        if live:
            block["live"] = live
        if id_codes:
            block["id"] = id_codes
        if block:
            im[key] = block

    def im_phrase_block(text: str, prefix: str) -> None:
        """Record the per-key-index narrowing WubiTrie.state applies to phrases."""
        from triewubi.radical_matching import identify_live_radicals

        key = f"{text}|{prefix}"
        if key in im_seen:
            return
        im_seen.add(key)
        lvp: dict[str, list[str]] = {}
        kpc = keys_per_char(text, len(prefix))
        for char_idx, key_indices in enumerate(kpc):
            if not key_indices:
                continue
            ch = text[char_idx]
            ch_entry = trie.char_index.get(ch)
            ch_stem = (ch_entry.stem or ch_entry.code) if ch_entry else ""
            if not ch_stem:
                continue
            live = identify_live_radicals(
                ch, ch_stem, trie.hanzi, trie.overrides, keys=trie.keys
            )
            for ki in key_indices:
                letter = prefix[ki]
                if letter in live:
                    lvp[str(ki)] = sorted(live[letter])
        if lvp:
            im[key] = {"lvp": lvp}

    def node_dict(node: TrieNode, code: str) -> dict:
        d: dict = {}
        count = len(node.entries)
        if node.entries:
            d["e"] = [entry_dict(e) for e in node.entries]
            if include_im and trie.hanzi:
                for e in node.entries:
                    if len(e.text) == 1:
                        im_char_block(e.text, e.stem or code)
                if len(node.entries) == 1 and len(node.entries[0].text) > 1:
                    im_phrase_block(node.entries[0].text, code)
        if node.children:
            children = {}
            for k, child in sorted(node.children.items()):
                cd = node_dict(child, code + k)
                children[k] = cd
                count += cd["n"]
            d["c"] = children
        if node.live_radicals:
            d["lr"] = {k: sorted(v) for k, v in sorted(node.live_radicals.items())}
        d["n"] = count
        return d

    result: dict = {
        "version": version,
        "branch_order": BRANCH_ORDER,
        "root": node_dict(trie.root, ""),
        "cx": {},
        "px": {},
    }
    # Reverse indexes must be explicit: their construction order in
    # build() depends on dict-file insertion order, which JSON round-trips
    # do not preserve.
    for index_name, index in (("cx", trie.char_index), ("px", trie.phrase_index)):
        for text, entry in index.items():
            node = trie.lookup(entry.code)
            pos = next(i for i, e in enumerate(node.entries) if e is entry)
            result[index_name][text] = [entry.code, pos]
    if include_im:
        # resolve() narrows via char_index representatives too — make sure
        # each has a block even if it sits at a multi-entry node.
        if trie.hanzi:
            for text, entry in trie.char_index.items():
                im_char_block(text, entry.stem or entry.code)
        result["im"] = im
    return result


# ---------------------------------------------------------------------------
# Key-table serialization
# ---------------------------------------------------------------------------


def _median_d(pts: list[list[int]]) -> str:
    d = f"M {pts[0][0]} {pts[0][1]}"
    for pt in pts[1:]:
        d += f" L {pt[0]} {pt[1]}"
    return d


def _zoned_strokes_atlas(
    radical: str,
    atlas: dict[str, list[RadicalForm]],
    graphics: dict[str, GraphicsEntry],
) -> dict:
    """Zone-int variant of stroke_viz._radical_strokes_viz.

    A stroke carries "zone" only when the original would have classified
    it (a median exists); strokes without a zone are always colored.
    """
    forms = atlas.get(radical, [])
    form = None
    for f in forms:
        if f.source == "standalone":
            form = f
            break
    if not form and forms:
        form = forms[0]

    ge = graphics.get(radical)
    if not form and ge is None:
        return {"char": radical, "strokes": [], "bbox": [0, 0, 0, 0]}

    paths = form.strokes if form else ge.strokes
    medians_src = form.medians if form else ge.medians
    bbox = form.bbox if form else [0, 0, 1024, 1024]

    strokes = []
    for i, path in enumerate(paths):
        s: dict = {"path": path}
        classify_medians = ge.medians if ge and i < len(ge.medians) else medians_src
        if i < len(classify_medians) and classify_medians[i]:
            s["zone"] = classify_stroke(classify_medians[i])
        if i < len(medians_src) and medians_src[i]:
            s["median"] = _median_d(medians_src[i])
        strokes.append(s)
    return {"char": radical, "strokes": strokes, "bbox": bbox}


def _zoned_strokes_graphics(
    radical: str, graphics: dict[str, GraphicsEntry]
) -> dict:
    """Zone-int variant of the legend's graphics-only radical rendering
    (build_viz_payload) — path + zone, no medians, no bbox."""
    ge = graphics.get(radical)
    if ge is None:
        return {"char": radical, "strokes": []}
    strokes = []
    for j, p in enumerate(ge.strokes):
        median = ge.medians[j] if j < len(ge.medians) else []
        strokes.append({"path": p, "zone": classify_stroke(median)})
    return {"char": radical, "strokes": strokes}


def _mnemonic_groups_zoned(
    key_letter: str,
    atlas: dict[str, list[RadicalForm]],
    graphics: dict[str, GraphicsEntry],
    mnemonic_items: dict[str, list[MnemonicItem]] | None,
) -> list[dict]:
    """Zone-int variant of stroke_viz._mnemonic_groups_viz."""
    if mnemonic_items is None:
        return []
    groups: list[dict] = []
    for item in mnemonic_items.get(key_letter.lower(), []):
        viz = _zoned_strokes_atlas(item.shape, atlas, graphics)
        groups.append(
            {
                "zh": item.zh,
                "en": item.en,
                "shape_char": item.shape,
                "position": item.position,
                "strokes": viz["strokes"],
                "bbox": viz.get("bbox", [0, 0, 0, 0]),
            }
        )
    return groups


def _build_char_stems(committed: list[dict], trie: WubiTrie) -> dict[str, str]:
    """Per-character stem lookup — mirror of server._build_char_stems."""
    char_stems: dict[str, str] = {}
    for item in committed:
        text = item.get("char", "")
        if len(text) == 1:
            char_stems[text] = item.get("stem", "") or item.get("code", "")
        else:
            for ch in text:
                if ch not in char_stems:
                    entry = trie.char_index.get(ch)
                    if entry and entry.stem:
                        char_stems[ch] = entry.stem
                    elif entry:
                        char_stems[ch] = entry.code
    return char_stems


def _strip_committed_block(payload: dict, keys: dict[str, KeyInfo]) -> dict:
    """Strip re-hydratable SVG data from a single-item build_viz_payload.

    Characters keep per-stroke colors (paths/medians come from the
    graphics shard). Legend entries keep their scalar fields plus
    radical_chars / mnemonic_idx so the browser rebuilds radicals_viz
    and mnemonic groups from keys.json; override radicals outside the
    key's table are embedded under extra_radicals.
    """
    characters = []
    for cv in payload.get("characters", []):
        strokes = []
        for s in cv.get("strokes", []):
            sd: dict = {"color": s["color"]}
            if "colors" in s:
                sd["colors"] = s["colors"]
            strokes.append(sd)
        cd = {k: v for k, v in cv.items() if k != "strokes"}
        cd["strokes"] = strokes
        characters.append(cd)

    legend = []
    for entry in payload.get("legend", []):
        viz_fields = ("radicals", "mnemonic_groups", "all_mnemonic_groups")
        le = {k: v for k, v in entry.items() if k not in viz_fields}
        if "radicals" in entry:
            radical_chars = [r["char"] for r in entry["radicals"]]
            le["radical_chars"] = radical_chars
            ki = keys.get(entry["key"].lower())
            table = set(ki.radicals) if ki else set()
            extra = {}
            for rad in radical_chars:
                if rad not in table:
                    # Rebuild from the payload's own stroke data: colors
                    # were already resolved, keep them verbatim.
                    for r in entry["radicals"]:
                        if r["char"] == rad:
                            extra[rad] = r
                            break
            if extra:
                le["extra_radicals"] = extra
        if "all_mnemonic_groups" in entry:
            all_groups = entry["all_mnemonic_groups"]
            kept = entry.get("mnemonic_groups", [])
            le["mnemonic_idx"] = [
                i for i, g in enumerate(all_groups) if any(g is k for k in kept)
            ]
        legend.append(le)

    out = {"characters": characters, "legend": legend}
    if "phrase" in payload:
        out["phrase"] = payload["phrase"]
    return out


def build_card(
    text: str,
    eff_code: str,
    trie: WubiTrie,
    graphics: dict[str, GraphicsEntry],
    hanzi: dict,
    overrides: dict | None,
    keys: dict[str, KeyInfo],
    mnemonic_items: dict[str, list[MnemonicItem]] | None,
    decompositions: dict[str, str],
) -> dict:
    """Precompute the viz card for one committed (text, effective-code).

    ``committed`` is the stripped single-item build_viz_payload block.
    Single characters also carry ``assign`` — the stroke→key-position
    lists behind stroke_colors_for_char (no stem; center candidates and
    previews per depth) and _partial_char_strokes (with stem; branch
    targets), so the browser maps positions to colors without running
    the assignment algorithm.
    """
    from triewubi.stroke_viz import (
        _assign_strokes_to_keys,
        _inherit_neighbors,
        build_viz_payload,
    )

    # Reconstruct the runtime committed item: eff_code acts as the item
    # stem iff some entry for this text actually carries it as a stem
    # (the payload treats stem and code identically otherwise — see
    # _collect_item_matches: stem = item.stem or item.code).
    entry = trie.char_index.get(text) if len(text) == 1 else None
    is_stem = False
    node = trie.lookup(eff_code)
    if node is not None:
        for e in node.entries:
            if e.text == text and (e.stem or e.code) == eff_code and e.stem:
                is_stem = True
                break
    if not is_stem and entry is not None and entry.stem == eff_code:
        is_stem = True

    item = {
        "char": text,
        "code": eff_code,
        "stem": eff_code if is_stem else "",
    }
    char_stems = _build_char_stems([item], trie)
    payload = build_viz_payload(
        [item],
        graphics,
        hanzi,
        char_stems,
        overrides,
        keys=keys,
        mnemonic_items=mnemonic_items,
        decompositions=decompositions,
    )
    card: dict = {"committed": _strip_committed_block(payload, keys)}

    # Phrase-level definition block (server adds this in
    # _build_committed_payload when a single phrase is committed)
    if len(text) > 1:
        phrase_entry = trie.phrase_index.get(text)
        if phrase_entry:
            pd = trie._apply_def_overrides(phrase_entry.to_dict(), text)
            if pd.get("definition") or pd.get("pinyin"):
                card["committed"]["phrase"] = {
                    "text": text,
                    "definition": pd.get("definition", ""),
                    "pinyin": pd.get("pinyin", []),
                }

    if len(text) == 1:
        ge = graphics.get(text)
        he = hanzi.get(text)
        matches = he.matches if he else []
        n = len(ge.strokes) if ge else 0
        if n:
            nostem = {
                str(d): _inherit_neighbors(
                    _assign_strokes_to_keys(matches, list(range(d)), n)
                )
                for d in range(1, 5)
            }
            assign: dict = {"nostem": nostem}
            # _partial_char_strokes variant: key_indices =
            # range(max(len(stem), hl_pos+1)) with stem=eff_code
            assign["stem"] = _inherit_neighbors(
                _assign_strokes_to_keys(
                    matches, list(range(len(eff_code))), n, stem=eff_code
                )
            )
            ext = {}
            for d in range(len(eff_code) + 1, 5):
                ext[str(d)] = _inherit_neighbors(
                    _assign_strokes_to_keys(
                        matches, list(range(d)), n, stem=eff_code
                    )
                )
            if ext:
                assign["stem_ext"] = ext
            card["assign"] = assign
    return card


def iter_card_keys(trie: WubiTrie):
    """Yield unique (text, effective_code) pairs for every entry."""
    seen: set[str] = set()

    def walk(node, code: str):
        for e in node.entries:
            eff = e.stem or code
            key = f"{e.text}|{eff}"
            if key not in seen:
                seen.add(key)
                yield e.text, eff
        for k in sorted(node.children):
            yield from walk(node.children[k], code + k)

    yield from walk(trie.root, "")


def shard_key(text: str) -> str:
    """Shard bucket for a text: high byte of the first code point."""
    return format(ord(text[0]) >> 8, "x")


def shard(mapping: dict[str, dict]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for text, value in mapping.items():
        out.setdefault(shard_key(text), {})[text] = value
    return out


def build_defs(trie: WubiTrie) -> dict[str, dict]:
    """Definition/pinyin/etymology per indexed text, overrides frozen in."""
    defs: dict[str, dict] = {}
    for index in (trie.char_index, trie.phrase_index):
        for text, entry in index.items():
            defs[text] = trie._apply_def_overrides(entry.to_dict(), text)
    return defs


def collect_graphics_chars(tries: list[WubiTrie]) -> set[str]:
    """Every character that can be rendered at runtime: all chars of all
    entry texts (components of phrases included)."""
    chars: set[str] = set()

    def walk(node):
        for e in node.entries:
            chars.update(e.text)
        for child in node.children.values():
            walk(child)

    for trie in tries:
        walk(trie.root)
    return chars


def serialize_keys(
    version: str,
    keys: dict[str, KeyInfo],
    atlas: dict[str, list[RadicalForm]],
    graphics: dict[str, GraphicsEntry],
    mnemonic_items: dict[str, list[MnemonicItem]] | None = None,
) -> dict:
    """Serialize the per-version key/legend/mnemonic tables.

    Two stroke variants per radical mirror the server's two sources:
    ``radicals_atlas`` (atlas-preferred, with medians — ring / center /
    highlight views) and ``radicals_graphics`` (graphics-only — the
    committed legend).  Likewise ``mnemonic_groups_atlas`` vs
    ``mnemonic_groups_graphics`` (the legend passes an empty atlas).
    """
    out_keys: dict[str, dict] = {}
    for letter, ki in sorted(keys.items()):
        out_keys[letter] = {
            "letter": ki.letter,
            "zone": ki.zone,
            "position": ki.position,
            "code": ki.code,
            "mnemonic": ki.mnemonic_zh,
            "radicals": list(ki.radicals),
            "radicals_atlas": {
                rad: _zoned_strokes_atlas(rad, atlas, graphics)
                for rad in ki.radicals
            },
            "radicals_graphics": {
                rad: _zoned_strokes_graphics(rad, graphics) for rad in ki.radicals
            },
            "mnemonic_groups_atlas": _mnemonic_groups_zoned(
                letter, atlas, graphics, mnemonic_items
            ),
            "mnemonic_groups_graphics": _mnemonic_groups_zoned(
                letter, {}, graphics, mnemonic_items
            ),
        }
    return {
        "version": version,
        "colors": COLORS,
        "gray": GRAY,
        "qwerty": QWERTY,
        "branch_order": BRANCH_ORDER,
        "zone_names": {str(z): list(names) for z, names in ZONE_NAMES.items()},
        "keys": out_keys,
    }


# ---------------------------------------------------------------------------
# Site build
# ---------------------------------------------------------------------------

STATIC_DIR = Path(__file__).resolve().parent / "static"
REPO_ROOT = Path(__file__).resolve().parent.parent


def _dump(path: Path, doc) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
    path.write_text(data, encoding="utf-8")
    return len(data.encode("utf-8"))


def _build_index_html(version: str, versions: list[str], stamp: str) -> str:
    """One static page per version: viz.html with CSS/JS inlined (same as
    server._build_viz_html) plus the static bootstrap + local transport."""
    html = (STATIC_DIR / "viz.html").read_text(encoding="utf-8")
    css = (STATIC_DIR / "viz.css").read_text(encoding="utf-8")
    js = (STATIC_DIR / "viz.js").read_text(encoding="utf-8")
    html = html.replace("/* {{CSS}} */", css)

    local_transport = (STATIC_DIR / "local_transport.js").read_text(encoding="utf-8")

    nav_links = " ".join(
        f'<a href="../{v}/">{v}</a>' if v != version else f"<b>{v}</b>"
        for v in versions
    )
    # No <link rel=preload> for trie/keys: the local transport fetches
    # them immediately on start, and a preload whose credentials mode
    # doesn't exactly match fetch() causes a double download that the
    # browser aborts mid-transfer (server-side BrokenPipeError noise).
    inject = (
        "<script>window.TW_STATIC = "
        + json.dumps({"version": version, "base": "../..", "stamp": stamp})
        + ';</script>\n<script src="../../assets/engine.js"></script>\n'
        + "<script>\n" + local_transport + "\n</script>\n"
        + f'<div id="version-nav">wubi {nav_links}</div>\n'
    )
    # TW_STATIC + engine + local transport must be defined before viz.js
    # runs, so inject and inline in a single replace of the JS marker
    # (inlining first would destroy the anchor — the page would silently
    # fall back to the WebSocket transport).
    marker = "<script>\n/* {{JS}} */"
    assert marker in html, "viz.html JS marker missing"
    html = html.replace(marker, inject + "<script>\n" + js, 1)
    return html


def build_site(
    resources: dict,
    out_dir: Path,
    *,
    skip_haxe: bool = False,
    echo=print,
) -> dict:
    """Emit the complete static site into *out_dir*.

    *resources* maps version -> an object with .trie, .graphics, .hanzi,
    .overrides, .atlas, .keys, .mnemonics (the server's VersionResources
    or anything duck-typed like it).

    Returns the manifest dict (also written to out_dir/manifest.json).
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sizes: dict[str, int] = {}
    versions = sorted(resources)

    # -- engine bundle --
    engine_out = REPO_ROOT / "haxe" / "output" / "engine.js"
    if not skip_haxe:
        haxe = shutil.which("haxe")
        if haxe is None:
            raise RuntimeError(
                "haxe not on PATH (enter the dev shell: nix develop). "
                "Pass --skip-haxe to reuse an existing haxe/output/engine.js."
            )
        echo("Compiling engine.js (haxe haxe/js.hxml) ...")
        result = subprocess.run(
            [haxe, "haxe/js.hxml"], cwd=REPO_ROOT, capture_output=True, text=True
        )
        if result.returncode != 0:
            raise RuntimeError(f"haxe build failed:\n{result.stderr}")
    if not engine_out.exists():
        raise RuntimeError(f"engine bundle missing: {engine_out}")
    assets = out_dir / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(engine_out, assets / "engine.js")
    sizes["assets/engine.js"] = engine_out.stat().st_size

    # -- shared shards (graphics, defs) --
    any_res = resources[versions[0]]
    graphics = any_res.graphics
    hanzi = any_res.hanzi
    tries = [resources[v].trie for v in versions]

    echo("Collecting shared graphics/defs shards ...")
    gchars = collect_graphics_chars(tries)
    # legend_detail needs raw stroke medians for key radicals and
    # mnemonic shapes too (keys.json carries only pre-zoned d-strings)
    for v in versions:
        for ki in resources[v].keys.values():
            gchars.update(ki.radicals)
        for items in (resources[v].mnemonics or {}).values():
            gchars.update(item.shape for item in items)
    graphics_map = {
        ch: {"strokes": graphics[ch].strokes, "medians": graphics[ch].medians}
        for ch in gchars
        if ch in graphics
    }
    graphics_shards = shard(graphics_map)
    for hh, chunk in graphics_shards.items():
        sizes[f"assets/graphics/{hh}.json"] = _dump(
            assets / "graphics" / f"{hh}.json", chunk
        )

    defs_map: dict[str, dict] = {}
    for v in versions:
        for text, d in build_defs(resources[v].trie).items():
            defs_map.setdefault(text, d)
    defs_shards = shard(defs_map)
    for hh, chunk in defs_shards.items():
        sizes[f"assets/defs/{hh}.json"] = _dump(assets / "defs" / f"{hh}.json", chunk)
    echo(
        f"  {len(graphics_map)} graphics ({len(graphics_shards)} shards), "
        f"{len(defs_map)} defs ({len(defs_shards)} shards)"
    )

    # -- per-version artifacts --
    manifest: dict = {
        "versions": versions,
        "graphics_shards": sorted(graphics_shards),
        "defs_shards": sorted(defs_shards),
        "cards_shards": {},
    }
    decompositions = {
        ch: he.decomposition for ch, he in hanzi.items() if he.decomposition
    }
    stamp_src = b""
    for v in versions:
        res = resources[v]
        vdir = out_dir / "wubi" / v
        echo(f"[{v}] serializing trie ...")
        trie_doc = serialize_trie(res.trie, version=v, fat=False, include_im=True)
        sizes[f"wubi/{v}/trie.json"] = _dump(vdir / "trie.json", trie_doc)

        echo(f"[{v}] serializing keys ...")
        keys_doc = serialize_keys(
            v, res.keys, res.atlas, res.graphics, res.mnemonics
        )
        sizes[f"wubi/{v}/keys.json"] = _dump(vdir / "keys.json", keys_doc)

        sizes[f"wubi/{v}/overrides.json"] = _dump(
            vdir / "overrides.json", res.overrides or {}
        )

        echo(f"[{v}] precomputing viz cards ...")
        cards: dict[str, dict] = {}
        count = 0
        for text, eff in iter_card_keys(res.trie):
            cards[f"{text}|{eff}"] = build_card(
                text,
                eff,
                res.trie,
                res.graphics,
                res.hanzi,
                res.overrides,
                res.keys,
                res.mnemonics,
                decompositions,
            )
            count += 1
            if count % 10000 == 0:
                echo(f"  {count} cards ...")
        card_shards = shard(cards)
        for hh, chunk in card_shards.items():
            sizes[f"wubi/{v}/cards/{hh}.json"] = _dump(
                vdir / "cards" / f"{hh}.json", chunk
            )
        manifest["cards_shards"][v] = sorted(card_shards)
        echo(f"  {count} cards ({len(card_shards)} shards)")
        stamp_src += (vdir / "trie.json").read_bytes()[:65536]

    stamp = hashlib.sha1(stamp_src).hexdigest()[:12]
    manifest["stamp"] = stamp

    # -- html shells --
    for v in versions:
        html = _build_index_html(v, versions, stamp)
        (out_dir / "wubi" / v / "index.html").write_text(html, encoding="utf-8")
    default = "06" if "06" in versions else versions[0]
    (out_dir / "index.html").write_text(
        f'<!DOCTYPE html><meta charset="utf-8">'
        f'<meta http-equiv="refresh" content="0; url=wubi/{default}/">',
        encoding="utf-8",
    )
    shutil.copyfile(out_dir / "wubi" / default / "index.html", out_dir / "404.html")

    sizes_total = sum(sizes.values())
    manifest["total_bytes"] = sizes_total
    _dump(out_dir / "manifest.json", manifest)
    echo(f"Site written to {out_dir} ({sizes_total / 1e6:.1f} MB raw)")
    for name in sorted(sizes, key=sizes.get, reverse=True)[:8]:
        echo(f"  {sizes[name] / 1e6:8.2f} MB  {name}")
    return manifest
