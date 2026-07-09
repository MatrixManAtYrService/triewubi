// Local transport for the static (GitHub Pages) build.
//
// Implements the same {start, isOpen, send, navigate} contract as
// createWsTransport in viz.js, but drives the Haxe-compiled engine
// (window.TriewubiEngine from assets/engine.js) and assembles the
// intermediate/committed payloads that the server builds in
// stroke_viz.build_intermediate_payload and server._build_committed_payload
// / _broadcast_viz — from precomputed artifacts:
//
//   ./trie.json ./keys.json ./overrides.json   (per version)
//   {base}/assets/graphics/{hh}.json           (raw strokes+medians)
//   {base}/assets/defs/{hh}.json               (definitions per text)
//   ./cards/{hh}.json                          (precomputed viz cards)
//
// Never inlined into the server's page — server mode keeps the WebSocket.

window.createLocalTransport = function (cfg, onEnvelope) {
    'use strict';

    const base = cfg.base;   // e.g. ".." + "/.." from /wubi/{ver}/
    const stamp = cfg.stamp;

    let api = null;          // TriewubiEngine instance
    let keysDoc = null;
    let overrides = {};
    let manifest = null;
    let COLORS = [];
    let GRAY = '#888888';
    let qwertyRank = {};
    let epoch = 0;
    let seq = 0;             // render-ordering guard for async assembly
    let ready = false;

    const shardCache = new Map();      // url -> parsed shard object
    const shardPending = new Map();    // url -> Promise
    const cardTextIndex = new Map();   // url -> Map(text -> first "text|eff" key)

    const splitChars = (s) => window.TriewubiEngine.splitChars(s);
    const charLen = (s) => splitChars(s).length;

    async function fetchJson(url) {
        const resp = await fetch(url + '?v=' + stamp);
        if (!resp.ok) throw new Error('fetch failed: ' + url + ' ' + resp.status);
        return resp.json();
    }

    function shardKey(text) {
        return (text.codePointAt(0) >> 8).toString(16);
    }

    function shardUrl(kind, text) {
        const hh = shardKey(text);
        if (kind === 'graphics') {
            if (!manifest.graphics_shards.includes(hh)) return null;
            return base + '/assets/graphics/' + hh + '.json';
        }
        if (kind === 'defs') {
            if (!manifest.defs_shards.includes(hh)) return null;
            return base + '/assets/defs/' + hh + '.json';
        }
        if (!manifest.cards_shards[cfg.version].includes(hh)) return null;
        return 'cards/' + hh + '.json';
    }

    function ensureShards(urls) {
        const jobs = [];
        for (const url of urls) {
            if (url === null || shardCache.has(url)) continue;
            if (!shardPending.has(url)) {
                shardPending.set(url, fetchJson(url).then((doc) => {
                    shardCache.set(url, doc);
                    shardPending.delete(url);
                }).catch((err) => {
                    console.warn('shard load failed', url, err);
                    shardCache.set(url, {});
                    shardPending.delete(url);
                }));
            }
            jobs.push(shardPending.get(url));
        }
        return Promise.all(jobs);
    }

    function fromShard(kind, text) {
        const url = shardUrl(kind, text);
        if (url === null) return null;
        const doc = shardCache.get(url);
        return doc ? (doc[text] !== undefined ? doc[text] : null) : null;
    }

    const graphicsOf = (ch) => fromShard('graphics', ch);
    const defOf = (text) => fromShard('defs', text);

    function cardOf(text, eff) {
        const url = shardUrl('cards', text);
        if (url === null) return null;
        const doc = shardCache.get(url);
        if (!doc) return null;
        const exact = doc[text + '|' + eff];
        if (exact !== undefined) return exact;
        return null;
    }

    // Any card for a text (assign.nostem is eff-independent).
    function anyCardOf(text) {
        const url = shardUrl('cards', text);
        if (url === null) return null;
        const doc = shardCache.get(url);
        if (!doc) return null;
        let index = cardTextIndex.get(url);
        if (!index) {
            index = new Map();
            for (const key of Object.keys(doc)) {
                const t = key.slice(0, key.lastIndexOf('|'));
                if (!index.has(t)) index.set(t, key);
            }
            cardTextIndex.set(url, index);
        }
        const key = index.get(text);
        return key !== undefined ? doc[key] : null;
    }

    // -- color / stroke helpers ------------------------------------------

    const colorForKey = (i) => COLORS[Math.min(i, COLORS.length - 1)];

    function medianD(pts) {
        let d = 'M ' + pts[0][0] + ' ' + pts[0][1];
        for (let i = 1; i < pts.length; i++) d += ' L ' + pts[i][0] + ' ' + pts[i][1];
        return d;
    }

    // stroke_viz._radical_strokes_viz equivalent, from the pre-zoned
    // keys.json tables ("zone" absent → always colored).
    function zonedRadical(entry, kiZone, color) {
        const strokes = entry.strokes.map((s) => {
            const out = {
                path: s.path,
                color: (s.zone === undefined || s.zone === kiZone) ? color : GRAY,
            };
            if (s.median !== undefined) out.median = s.median;
            return out;
        });
        const out = {char: entry.char, strokes};
        if (entry.bbox !== undefined) out.bbox = entry.bbox;
        return out;
    }

    function mnemonicGroups(letter, color, variant) {
        const k = keysDoc.keys[letter.toLowerCase()];
        if (!k) return [];
        const src = variant === 'atlas' ? k.mnemonic_groups_atlas : k.mnemonic_groups_graphics;
        return src.map((g) => ({
            zh: g.zh,
            en: g.en,
            shape_char: g.shape_char,
            position: g.position,
            strokes: g.strokes.map((s) => {
                const out = {
                    path: s.path,
                    color: (s.zone === undefined || s.zone === k.zone) ? color : GRAY,
                };
                if (s.median !== undefined) out.median = s.median;
                return out;
            }),
            bbox: g.bbox,
        }));
    }

    // stroke_colors_for_char color mapping from precomputed assignments
    function assignToColors(assignments) {
        return assignments.map((a) => {
            if (a === null) return GRAY;
            if (a.length > 1) return a.map(colorForKey);
            return colorForKey(a[0]);
        });
    }

    // build strokes [{path, color(, colors)(, median)}] from graphics + colors
    function strokesWithMedians(g, colors) {
        const strokes = [];
        for (let i = 0; i < g.strokes.length; i++) {
            const c = colors[i];
            const s = {path: g.strokes[i]};
            if (Array.isArray(c)) {
                s.colors = c;
                s.color = c[0];
            } else {
                s.color = c;
            }
            if (i < g.medians.length && g.medians[i].length) s.median = medianD(g.medians[i]);
            strokes.push(s);
        }
        return strokes;
    }

    function hasOverride(char, stem) {
        return !!(overrides[char] && overrides[char][stem]);
    }

    // candidate block for center/preview (nostem assignment at depth)
    function candidateBlock(char, candStem, depth) {
        const g = charLen(char) === 1 ? graphicsOf(char) : null;
        if (!g) return {char, strokes: [], needs_override: !hasOverride(char, candStem)};
        const card = anyCardOf(char);
        const asg = card && card.assign ? card.assign.nostem[String(Math.min(depth, 4))] : null;
        const colors = asg ? assignToColors(asg) : g.strokes.map(() => GRAY);
        return {
            char,
            strokes: strokesWithMedians(g, colors),
            needs_override: !hasOverride(char, candStem),
        };
    }

    // stroke_viz._partial_char_strokes equivalent
    function partialStrokes(ch, stem, hlPos, color) {
        const g = graphicsOf(ch);
        if (!g) return [];
        const card = anyCardOf(ch);
        let asg = null;
        if (card && card.assign) {
            const d = hlPos + 1;
            if (!stem) {
                asg = card.assign.nostem[String(Math.min(d, 4))];
            } else if (d <= stem.length) {
                // per-eff stem assignment: need the card for this stem
                const stemCard = cardOf(ch, stem) || card;
                asg = stemCard.assign ? stemCard.assign.stem : null;
            } else {
                const stemCard = cardOf(ch, stem) || card;
                asg = stemCard.assign && stemCard.assign.stem_ext
                    ? stemCard.assign.stem_ext[String(d)] : null;
            }
        }
        if (!asg) return g.strokes.map((p) => ({path: p, color: GRAY}));
        return g.strokes.map((p, i) => {
            const a = i < asg.length ? asg[i] : null;
            return {path: p, color: (a && a.includes(hlPos)) ? color : GRAY};
        });
    }

    // stroke_viz._branch_target_viz equivalent
    function branchTargetViz(target, hlPos, color) {
        const text = target.text || '';
        const fullCode = target.code || '';
        const chars = [];
        const cps = splitChars(text);
        if (cps.length === 1) {
            const stem = target.stem || fullCode;
            chars.push({char: text, strokes: partialStrokes(text, stem, hlPos, color)});
        } else {
            const kpc = window.TriewubiEngine.keysPerCharCount(cps.length, fullCode.length);
            const charStems = target.char_stems || {};
            for (let ci = 0; ci < cps.length; ci++) {
                const ch = cps[ci];
                const keyList = ci < kpc.length ? kpc[ci] : [];
                let strokes;
                if (keyList.includes(hlPos)) {
                    strokes = partialStrokes(ch, charStems[ch] || '', keyList.indexOf(hlPos), color);
                } else {
                    const g = graphicsOf(ch);
                    strokes = g ? g.strokes.map((p) => ({path: p, color: GRAY})) : [];
                }
                chars.push({char: ch, strokes});
            }
        }
        return {text, chars};
    }

    // -- payload assembly ------------------------------------------------

    function ringEntry(keyLetter, branch, code) {
        const ki = keysDoc.keys[keyLetter];
        if (!ki) return null;
        const zn = keysDoc.zone_names[String(ki.zone)];
        const nextPos = code.length;
        const color = colorForKey(nextPos);
        const liveSet = branch.live_radicals ? new Set(branch.live_radicals) : null;
        const ringRadicals = [];
        for (const rad of ki.radicals) {
            if (liveSet !== null && !liveSet.has(rad)) continue;
            ringRadicals.push(zonedRadical(ki.radicals_atlas[rad], ki.zone, color));
        }
        const top = branch.top || [];
        const entry = {
            letter: keyLetter.toUpperCase(),
            zone_name: zn[0] + ' (' + zn[1] + ')',
            color,
            count: branch.count,
            top_text: top.slice(0, 3).map((t) => t.text).join(' '),
            radicals: ringRadicals,
            mnemonic_groups: mnemonicGroups(keyLetter, color, 'atlas'),
        };
        if (branch.targets) {
            entry.targets = branch.targets.map((t) => branchTargetViz(t, nextPos, color));
        }
        return entry;
    }

    function sortedBranchKeys(branches) {
        return Object.keys(branches).sort((a, b) =>
            (qwertyRank[a] !== undefined ? qwertyRank[a] : 99) -
            (qwertyRank[b] !== undefined ? qwertyRank[b] : 99));
    }

    function keysInfoFor(code) {
        const out = [];
        for (let i = 0; i < code.length; i++) {
            const ki = keysDoc.keys[code[i]];
            if (!ki) continue;
            const zn = keysDoc.zone_names[String(ki.zone)];
            out.push({
                letter: code[i].toUpperCase(),
                zone_name: zn[0] + ' (' + zn[1] + ')',
                color: colorForKey(i),
            });
        }
        return out;
    }

    function applyHighlight(result, highlightedKey, branches, code) {
        if (!highlightedKey || !(highlightedKey in branches)) return;
        result.highlighted = highlightedKey.toUpperCase();
        const branch = branches[highlightedKey];
        const ki = keysDoc.keys[highlightedKey];
        if (ki) {
            const zn = keysDoc.zone_names[String(ki.zone)];
            const hiColor = colorForKey(code.length);
            result.highlight_info = {
                letter: highlightedKey.toUpperCase(),
                zone_name: zn[0] + ' (' + zn[1] + ')',
                color: hiColor,
                mnemonic_groups: mnemonicGroups(highlightedKey, hiColor, 'atlas'),
            };
        }
        const previewCode = code + highlightedKey;
        result.preview_candidates = (branch.top || []).slice(0, 6).map((t) =>
            candidateBlock(t.text, t.stem || previewCode, previewCode.length));
    }

    // build_intermediate_payload equivalent
    function assembleIntermediate(trieState, highlightedKey) {
        const code = trieState.input || '';
        const branches = trieState.branches || {};
        const branchKeys = sortedBranchKeys(branches);

        if (!code && branchKeys.length === 0) {
            return {type: 'intermediate', input: '', center: null, ring: []};
        }

        if (!code) {
            const ring = [];
            for (const k of branchKeys) {
                const ki = keysDoc.keys[k];
                if (!ki) continue;
                const zn = keysDoc.zone_names[String(ki.zone)];
                const color = COLORS[0];
                const branch = branches[k];
                const top = branch.top || [];
                ring.push({
                    letter: k.toUpperCase(),
                    zone_name: zn[0] + ' (' + zn[1] + ')',
                    color,
                    count: branch.count,
                    top_text: top.slice(0, 2).map((t) => t.text).join(' '),
                    radicals: ki.radicals.map((rad) =>
                        zonedRadical(ki.radicals_atlas[rad], ki.zone, color)),
                    mnemonic_groups: mnemonicGroups(k, color, 'atlas'),
                });
            }
            const result = {type: 'intermediate', input: '', center: {mode: 'overview'}, ring};
            applyHighlight(result, highlightedKey, branches, code);
            return result;
        }

        // center
        let center;
        const matches = trieState.matches || [];
        if (matches.length) {
            const candidates = matches.slice(0, 4).map((m) =>
                candidateBlock(m.text, m.stem || code, code.length));
            center = {mode: 'candidates', candidates, keys_info: keysInfoFor(code)};
        } else {
            const keysInfo = keysInfoFor(code);
            if (code.length === 1) {
                const ki = keysDoc.keys[code[0]];
                if (ki) {
                    const color = COLORS[0];
                    center = {
                        mode: 'radicals',
                        radicals: ki.radicals.map((rad) =>
                            zonedRadical(ki.radicals_atlas[rad], ki.zone, color)),
                        mnemonic_groups: mnemonicGroups(code[0], color, 'atlas'),
                        key_info: keysInfo.length ? keysInfo[0] : null,
                    };
                } else {
                    center = {mode: 'radicals', radicals: [], key_info: null};
                }
            } else {
                center = {mode: 'candidates', candidates: [], keys_info: keysInfo};
            }
        }

        const ring = [];
        for (const k of branchKeys) {
            const entry = ringEntry(k, branches[k], code);
            if (entry) ring.push(entry);
        }
        const result = {type: 'intermediate', input: code, center, ring};
        applyHighlight(result, highlightedKey, branches, code);
        return result;
    }

    // server._build_char_stems equivalent (charStem comes from the engine)
    function buildCharStems(committed) {
        const stems = {};
        for (const item of committed) {
            const text = item.char || '';
            if (charLen(text) === 1) {
                stems[text] = item.stem || item.code || '';
            } else {
                for (const ch of splitChars(text)) {
                    if (!(ch in stems)) {
                        const s = api.charStem(ch);
                        if (s) stems[ch] = s;
                    }
                }
            }
        }
        return stems;
    }

    // server._build_legend_detail equivalent
    function buildLegendDetail(keyLetter, keyIndex, payload, committed) {
        const ki = keysDoc.keys[keyLetter];
        if (!ki) return null;
        const legend = payload.legend || [];
        if (keyIndex < 0 || keyIndex >= legend.length) return null;

        const charStems = buildCharStems(committed);
        let char = '', stem = '', stemPos = 0, pos = 0;
        outer:
        for (const item of committed) {
            const text = item.char || '';
            const cps = splitChars(text);
            const itemStem = cps.length === 1 ? (charStems[text] || '') : '';
            if (cps.length === 1 && itemStem) {
                for (let sp = 0; sp < itemStem.length; sp++) {
                    if (pos === keyIndex) {
                        char = text; stem = itemStem; stemPos = sp;
                        break outer;
                    }
                    pos++;
                }
            } else {
                const kpc = window.TriewubiEngine.keysPerCharCount(
                    cps.length, (item.code || '').length);
                for (let ci = 0; ci < kpc.length; ci++) {
                    for (const kiIdx of kpc[ci]) {
                        if (pos === keyIndex) {
                            char = ci < cps.length ? cps[ci] : '';
                            stem = charStems[char] || '';
                            stemPos = kiIdx;
                            break outer;
                        }
                        pos++;
                    }
                }
            }
        }
        if (!char) return null;

        const color = keyIndex < COLORS.length ? COLORS[keyIndex] : GRAY;
        const g = graphicsOf(char);
        const charStrokes = [];
        if (g) {
            for (let i = 0; i < g.strokes.length; i++) {
                charStrokes.push({
                    path: g.strokes[i],
                    median: i < g.medians.length ? g.medians[i] : [],
                });
            }
        }
        const forChar = overrides[char] || {};
        const forStem = forChar[stem] || {};
        const radicalStrokeData = {};
        for (const rad of ki.radicals) {
            const rg = graphicsOf(rad);
            radicalStrokeData[rad] = rg
                ? rg.strokes.map((p, i) => ({
                    path: p,
                    median: i < rg.medians.length ? rg.medians[i] : [],
                }))
                : [];
        }
        return {
            key: keyLetter.toUpperCase(),
            color,
            char,
            stem,
            stem_position: stemPos,
            key_index: keyIndex,
            zone: ki.zone,
            radical_candidates: ki.radicals,
            radical_stroke_data: radicalStrokeData,
            char_strokes: charStrokes,
            total_stroke_count: charStrokes.length,
            existing_override: forStem[String(stemPos)] !== undefined
                ? forStem[String(stemPos)] : null,
            all_overrides: Object.keys(forStem).length ? forStem : null,
            editing_state: {
                mode: '', selected_radical: null, active_stroke: 0,
                stroke_inputs: [], pending_digit: '',
            },
        };
    }

    // committed payload: re-hydrate precomputed cards + defs + highlight
    // (server._build_committed_payload + _broadcast_viz)
    function assembleCommitted(env) {
        const committed = env.committed;
        const characters = [];
        const legend = [];
        let phrase = null;

        for (const item of committed) {
            const eff = item.stem || item.code || '';
            const card = cardOf(item.char, eff);
            if (!card) continue;
            const block = card.committed;
            for (const cv of block.characters) {
                const g = graphicsOf(cv.char);
                const strokes = [];
                if (g) {
                    for (let i = 0; i < cv.strokes.length; i++) {
                        const sc = cv.strokes[i];
                        const s = {path: g.strokes[i]};
                        if (sc.colors) { s.colors = sc.colors; s.color = sc.colors[0]; }
                        else s.color = sc.color;
                        if (i < g.medians.length && g.medians[i].length) {
                            s.median = medianD(g.medians[i]);
                        }
                        strokes.push(s);
                    }
                }
                const out = Object.assign({}, cv, {strokes});
                // definitions (server enriches from char_index; frozen defs shard)
                const d = defOf(cv.char);
                if (d) {
                    out.definition = d.definition !== undefined ? d.definition : '';
                    out.pinyin = d.pinyin !== undefined ? d.pinyin : [];
                    out.etymology_text = d.etymology_text !== undefined ? d.etymology_text : '';
                    out.decomposition = d.decomposition !== undefined ? d.decomposition : '';
                    out.traditional = d.traditional !== undefined ? d.traditional : null;
                }
                characters.push(out);
            }
            for (const le of block.legend) {
                const out = Object.assign({}, le);
                delete out.radical_chars;
                delete out.mnemonic_idx;
                delete out.extra_radicals;
                if (le.radical_chars !== undefined) {
                    const ki = keysDoc.keys[(le.key || '').toLowerCase()];
                    out.radicals = le.radical_chars.map((rad) => {
                        if (le.extra_radicals && le.extra_radicals[rad]) {
                            return le.extra_radicals[rad];
                        }
                        const entry = ki && ki.radicals_graphics[rad];
                        if (!entry) return {char: rad, strokes: []};
                        return {
                            char: rad,
                            strokes: entry.strokes.map((s) => ({
                                path: s.path,
                                color: s.zone === ki.zone ? le.color : GRAY,
                            })),
                        };
                    });
                }
                if (le.mnemonic_idx !== undefined) {
                    const all = mnemonicGroups((le.key || '').toLowerCase(), le.color, 'graphics');
                    out.all_mnemonic_groups = all;
                    out.mnemonic_groups = le.mnemonic_idx.map((i) => all[i]);
                }
                legend.push(out);
            }
            if (block.phrase && committed.length === 1) phrase = block.phrase;
        }

        const payload = {characters, legend};
        if (phrase) payload.phrase = phrase;

        if (env.highlight_key && env.highlight_index !== null && env.highlight_index !== undefined) {
            payload.legend_highlight = env.highlight_key.toUpperCase();
            payload.legend_highlight_index = env.highlight_index;
            const detail = buildLegendDetail(
                env.highlight_key, env.highlight_index, payload, committed);
            if (detail) payload.legend_detail = detail;
        }

        // selections panel for digit-selected items
        for (const item of committed) {
            if (!item.select_key) continue;
            const texts = api.nodeCandidates(item.code || '');
            if (texts.length <= 1) continue;
            const idx = parseInt(item.select_key, 10) - 1;
            const cands = texts.slice(0, 9).map((ch) => {
                const g = charLen(ch) === 1 ? graphicsOf(ch) : null;
                return {
                    char: ch,
                    strokes: g ? g.strokes.map((p) => ({path: p, color: '#888'})) : [],
                };
            });
            if (idx >= 0 && idx < cands.length && cands[idx].strokes.length) {
                for (const s of cands[idx].strokes) s.color = '#eee';
            }
            if (!payload.selections) payload.selections = [];
            payload.selections.push({
                select_key: item.select_key,
                candidates: cands,
                selected_index: idx,
            });
        }
        return payload;
    }

    // -- shard planning: which texts does this envelope render? ----------

    function textsNeeded(env) {
        const graphicsTexts = new Set();
        const cardTexts = new Set();
        const defTexts = new Set();
        const note = (text) => {
            for (const ch of splitChars(text)) graphicsTexts.add(ch);
            cardTexts.add(text);
        };
        if (env.code) {
            const trieState = env.trie;
            for (const m of (trieState.matches || []).slice(0, 4)) note(m.text);
            const branches = trieState.branches || {};
            for (const k of Object.keys(branches)) {
                for (const t of (branches[k].targets || [])) note(t.text);
                if (k === env.highlight_key) {
                    for (const t of (branches[k].top || []).slice(0, 6)) note(t.text);
                }
            }
        } else if (env.committed.length) {
            for (const item of env.committed) {
                note(item.char || '');
                defTexts.add(item.char || '');
                for (const ch of splitChars(item.char || '')) {
                    defTexts.add(ch);
                    cardTexts.add(ch);
                }
                if (item.select_key) {
                    for (const ch of api.nodeCandidates(item.code || '')) {
                        graphicsTexts.add(ch);
                    }
                }
            }
            // legend detail: radical stroke data
            if (env.highlight_key) {
                const ki = keysDoc.keys[env.highlight_key];
                if (ki) for (const rad of ki.radicals) graphicsTexts.add(rad);
            }
        }
        const urls = new Set();
        for (const t of graphicsTexts) if (t) urls.add(shardUrl('graphics', t));
        for (const t of cardTexts) if (t) urls.add(shardUrl('cards', t));
        for (const t of defTexts) if (t) urls.add(shardUrl('defs', t));
        return urls;
    }

    async function renderEnvelope(env) {
        const mySeq = ++seq;
        await ensureShards(textsNeeded(env));
        if (mySeq !== seq) return;  // superseded by a newer keystroke
        let payload;
        if (env.code) {
            payload = assembleIntermediate(env.trie, env.highlight_key);
        } else if (env.committed.length) {
            payload = assembleCommitted(env);
        } else {
            payload = assembleIntermediate(env.trie, env.highlight_key);
        }
        payload.epoch = ++epoch;
        payload.commands = env.commands;
        onEnvelope(payload);
        prefetchNext(env);
    }

    // warm the cache for likely next keystrokes (ring top/target chars)
    function prefetchNext(env) {
        if (!env.trie || !env.trie.branches) return;
        const urls = new Set();
        for (const k of Object.keys(env.trie.branches)) {
            const b = env.trie.branches[k];
            for (const t of (b.top || [])) {
                urls.add(shardUrl('graphics', t.text));
                urls.add(shardUrl('cards', t.text));
            }
        }
        ensureShards(urls);
    }

    function dispatch(msg) {
        if (!ready) return;
        const out = api.handleMessage(msg);
        if (out === '') return;
        renderEnvelope(JSON.parse(out)).catch((err) => console.error('render failed', err));
    }

    return {
        start() {
            (async () => {
                const [trieJson, keysJson, ov, mf] = await Promise.all([
                    fetch('trie.json?v=' + stamp).then((r) => r.text()),
                    fetch('keys.json?v=' + stamp).then((r) => r.text()),
                    fetchJson('overrides.json'),
                    fetchJson(base + '/manifest.json'),
                ]);
                keysDoc = JSON.parse(keysJson);
                overrides = ov;
                manifest = mf;
                COLORS = keysDoc.colors;
                GRAY = keysDoc.gray;
                keysDoc.qwerty.split('').forEach((c, i) => { qwertyRank[c] = i; });
                api = window.TriewubiEngine.create(trieJson, keysJson);
                ready = true;
                // initial view, then deep-link navigate (same as ws replay flow)
                const m = location.pathname.match(/(.*\/wubi\/\d{2})\//);
                const prefix = m ? m[1] : '';
                const path = decodeURIComponent(location.pathname).slice(prefix.length + 1);
                if (path) {
                    this.navigate(path);
                } else {
                    renderEnvelope(JSON.parse(api.state()))
                        .catch((err) => console.error('render failed', err));
                }
            })().catch((err) => {
                console.error('static init failed', err);
                const empty = document.getElementById('empty');
                if (empty) {
                    empty.textContent = 'Failed to load static data (' + err + ')';
                    empty.style.display = 'block';
                }
            });
        },
        isOpen() { return ready; },
        send(msg) { dispatch(msg); },
        navigate(path) { dispatch('navigate:0:' + path); },
    };
};
