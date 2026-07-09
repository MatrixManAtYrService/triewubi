const STROKE_DURATION = 0.4;
const STROKE_GAP = 0.15;
const NS = 'http://www.w3.org/2000/svg';

// Angles (degrees, 0=top, clockwise) placing keys in a circle
// that mirrors the physical wubi keyboard layout:
//   QWERT (top-left)  YUIOP (top-right)
//   ASDFG (bot-left)  HJKLM (bot-right)
//          XCVBN (bottom-center)
// Groups are centered at 320°, 40°, 112°, 184°, 256° (pentagon).
// Pentagon groups centered 72° apart, each key 11° within its group.
// Uniform 28° gap between adjacent groups.
const KEY_ANGLES = {
    Q: 302, W: 313, E: 324, R: 335, T: 346,
    Y:  14, U:  25, I:  36, O:  47, P:  58,
    H:  86, J:  97, K: 108, L: 119, M: 130,
    X: 202, C: 191, V: 180, B: 169, N: 158,
    A: 274, S: 263, D: 252, F: 241, G: 230,
};

function makeSvgStrokes(strokes, viewBox) {
    const svg = document.createElementNS(NS, 'svg');
    const vb = viewBox || '0 0 1024 1024';
    svg.setAttribute('viewBox', vb);
    const g = document.createElementNS(NS, 'g');
    if (vb === '0 0 1024 1024') {
        // Default full-character viewBox uses the classic offset
        g.setAttribute('transform', 'scale(1, -1) translate(0, -900)');
    } else {
        // Custom viewBox: flip y correctly within the viewBox bounds
        const parts = vb.split(/\s+/).map(Number);
        const vbY = parts[1], vbH = parts[3];
        g.setAttribute('transform',
            'scale(1, -1) translate(0, ' + -(2 * vbY + vbH) + ')');
    }
    for (const s of strokes) {
        const p = document.createElementNS(NS, 'path');
        p.setAttribute('d', s.path);
        p.setAttribute('fill', s.color);
        g.appendChild(p);
    }
    svg.appendChild(g);
    return svg;
}

function makeMnemonicCell(group, size, zoneColor) {
    // group: {zh, en, shape_char, position, strokes[], bbox}
    // Returns a DOM element representing the spatial mnemonic cell.
    if (group.position === 'verse') return null;

    const cell = document.createElement('div');
    cell.className = 'mnemonic-cell';
    cell.style.width = size + 'px';
    cell.style.height = size + 'px';
    cell.title = group.en + ' (' + group.zh + ')';

    const pos = group.position;

    // SVG shape — pad viewBox so strokes aren't clipped
    if (group.strokes && group.strokes.length > 0) {
        const bbox = group.bbox || [0, 0, 1024, 1024];
        const bw = bbox[2] - bbox[0], bh = bbox[3] - bbox[1];
        const pad = Math.max(bw, bh) * 0.15;
        const vb = (bbox[0] - pad) + ' ' + (bbox[1] - pad)
            + ' ' + (bw + 2 * pad) + ' ' + (bh + 2 * pad);
        const svg = makeSvgStrokes(group.strokes, vb);
        svg.setAttribute('preserveAspectRatio', 'xMidYMid meet');
        svg.style.position = 'absolute';
        svg.style.left = '0';
        svg.style.top = '0';
        svg.style.width = size + 'px';
        svg.style.height = size + 'px';
        if (pos === 'stroke') svg.style.opacity = '0.6';
        cell.appendChild(svg);
    }

    return cell;
}

// --- Split-stroke helpers ---


function makeBullseyePattern(colors, patId, defs) {
    // Concentric rings of alternating color, centered on the stroke.
    // Uses a radialGradient with repeating hard stops.
    const BAND = 60; // radius per color band in userSpace units
    const RINGS = 10; // enough rings to cover any stroke
    const grad = document.createElementNS(NS, 'radialGradient');
    grad.id = patId;
    grad.setAttribute('gradientUnits', 'userSpaceOnUse');
    grad.setAttribute('cx', '500');
    grad.setAttribute('cy', '500');
    grad.setAttribute('r', BAND * RINGS);

    for (let i = 0; i < RINGS; i++) {
        const c = colors[i % colors.length];
        const s1 = document.createElementNS(NS, 'stop');
        s1.setAttribute('offset', (i / RINGS * 100) + '%');
        s1.setAttribute('stop-color', c);
        grad.appendChild(s1);
        const s2 = document.createElementNS(NS, 'stop');
        s2.setAttribute('offset', ((i + 1) / RINGS * 100) + '%');
        s2.setAttribute('stop-color', c);
        grad.appendChild(s2);
    }
    defs.appendChild(grad);
    return 'url(#' + patId + ')';
}

function renderCharacter(ch, charIndex, strokeOffset) {
    const card = document.createElement('div');
    card.className = 'char-card';
    card.style.cursor = 'pointer';

    const svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('viewBox', '0 0 1024 1024');
    const g = document.createElementNS(NS, 'g');
    g.setAttribute('transform', 'scale(1, -1) translate(0, -900)');

    const defs = document.createElementNS(NS, 'defs');
    svg.appendChild(defs);
    svg.appendChild(g);

    const animated = [];

    ch.strokes.forEach((s, i) => {
        const clipId = 'clip-' + charIndex + '-' + i;
        const splitColors = s.colors && s.colors.length > 1 ? s.colors : null;

        if (s.median) {
            // Clip path from stroke outline
            const clipPath = document.createElementNS(NS, 'clipPath');
            clipPath.id = clipId;
            const clipShape = document.createElementNS(NS, 'path');
            clipShape.setAttribute('d', s.path);
            clipPath.appendChild(clipShape);
            defs.appendChild(clipPath);

            if (splitColors) {
                // Checkerboard pattern mixing both colors
                const patId = clipId + '-checker';
                const patUrl = makeBullseyePattern(splitColors, patId, defs);

                // Ghost fill with checkerboard
                const ghost = document.createElementNS(NS, 'path');
                ghost.setAttribute('d', s.path);
                ghost.setAttribute('fill', patUrl);
                ghost.style.opacity = '0.5';
                g.appendChild(ghost);

                // Single median path with checkerboard stroke
                const medianPath = document.createElementNS(NS, 'path');
                medianPath.setAttribute('d', s.median);
                medianPath.setAttribute('clip-path', 'url(#' + clipId + ')');
                medianPath.setAttribute('fill', 'none');
                medianPath.setAttribute('stroke', patUrl);
                medianPath.setAttribute('stroke-width', '150');
                medianPath.setAttribute('stroke-linecap', 'round');
                medianPath.setAttribute('stroke-linejoin', 'round');
                g.appendChild(medianPath);
                animated.push({ path: medianPath, strokeIndex: i });
            } else {
                // Ghost fill at 50% opacity
                const ghost = document.createElementNS(NS, 'path');
                ghost.setAttribute('d', s.path);
                ghost.setAttribute('fill', s.color);
                ghost.style.opacity = '0.5';
                g.appendChild(ghost);

                // Single-color stroke (original path)
                const medianPath = document.createElementNS(NS, 'path');
                medianPath.setAttribute('d', s.median);
                medianPath.setAttribute('clip-path', 'url(#' + clipId + ')');
                medianPath.setAttribute('fill', 'none');
                medianPath.setAttribute('stroke', s.color);
                medianPath.setAttribute('stroke-width', '150');
                medianPath.setAttribute('stroke-linecap', 'round');
                medianPath.setAttribute('stroke-linejoin', 'round');
                g.appendChild(medianPath);
                animated.push({ path: medianPath, strokeIndex: i });
            }
        } else {
            const path = document.createElementNS(NS, 'path');
            path.setAttribute('d', s.path);
            path.setAttribute('fill', s.color);
            path.style.opacity = '0.5';
            g.appendChild(path);
            animated.push({ path: path, strokeIndex: i, fadeOnly: true });
        }
    });

    function playAnimation(useGlobalOffset) {
        animated.forEach((item) => {
            const offset = useGlobalOffset ? strokeOffset : 0;
            const baseDelay = (offset + item.strokeIndex) * (STROKE_DURATION + STROKE_GAP);
            if (item.fadeOnly) {
                item.path.style.transition = 'none';
                item.path.style.opacity = '0.5';
                item.path.getBoundingClientRect();
                item.path.style.transition = 'opacity 0.3s ease ' + baseDelay + 's';
                item.path.style.opacity = '1';
            } else if (item.segCount && item.segCount > 1) {
                // Split segment: each sub-path draws within its share of the stroke time
                const segDuration = STROKE_DURATION / item.segCount;
                const delay = baseDelay + item.segIndex * segDuration;
                const len = item.path.getTotalLength();
                item.path.style.strokeDasharray = len;
                item.path.style.strokeDashoffset = len;
                item.path.style.transition = 'none';
                item.path.getBoundingClientRect();
                item.path.style.transition =
                    'stroke-dashoffset ' + segDuration + 's linear ' + delay + 's';
                item.path.style.strokeDashoffset = '0';
            } else {
                const len = item.path.getTotalLength();
                item.path.style.strokeDasharray = len;
                item.path.style.strokeDashoffset = len;
                item.path.style.transition = 'none';
                item.path.getBoundingClientRect();
                item.path.style.transition =
                    'stroke-dashoffset ' + STROKE_DURATION + 's ease ' + baseDelay + 's';
                item.path.style.strokeDashoffset = '0';
            }
        });
    }

    card.appendChild(svg);
    const label = document.createElement('div');
    label.className = 'char-label';
    label.textContent = ch.char;
    if (ch.needs_override) {
        const badge = document.createElement('span');
        badge.className = 'needs-override-badge';
        badge.textContent = '?';
        label.appendChild(badge);
    }
    card.appendChild(label);

    requestAnimationFrame(() => playAnimation(true));
    card.addEventListener('click', () => playAnimation(false));

    return card;
}

function makeCharLink(char) {
    const a = document.createElement('a');
    a.className = 'char-info-char';
    a.textContent = char;
    a.href = _vPrefix + '/' + encodeURIComponent(char);
    a.addEventListener('click', (e) => {
        e.preventDefault();
        // navigate: now broadcasts to all clients (TUI + browsers)
        history.pushState(null, '', _vPrefix + '/' + encodeURIComponent(char));
        transport.navigate(char);
    });
    return a;
}

function hideAll() {
    document.getElementById('empty').style.display = 'none';
    document.getElementById('char-info').style.display = 'none';
    document.getElementById('container').style.display = 'none';
    document.getElementById('legend').style.display = 'none';
    document.getElementById('intermediate').style.display = 'none';
    const mr = document.getElementById('main-row');
    if (mr) mr.classList.remove('compact-legend');
    const dp = document.getElementById('detail-panel');
    dp.classList.remove('active');
    dp.innerHTML = '';
}

function renderIntermediate(data) {
    hideAll();
    if (!data.center) {
        document.getElementById('empty').style.display = 'block';
        document.getElementById('empty').textContent = 'Waiting for input...';
        return;
    }

    const el = document.getElementById('intermediate');
    el.style.display = 'flex';

    const inputEl = document.getElementById('input-display');
    const center = data.center;
    inputEl.textContent = '';

    // Key info panel (left of circle in landscape, above in portrait)
    const keyInfoPanel = document.getElementById('key-info-panel');
    keyInfoPanel.innerHTML = '';
    const keysToShow = center.mode === 'radicals' && center.key_info
        ? [center.key_info]
        : center.mode === 'candidates' && center.keys_info
        ? center.keys_info
        : [];
    for (const ki of keysToShow) {
        const entry = document.createElement('div');
        entry.className = 'key-info-entry';
        entry.innerHTML = '<span style="color:' + ki.color + '; font-weight:bold; font-size:1.3em">'
            + ki.letter + '</span> ' + ki.zone_name;
        keyInfoPanel.appendChild(entry);
    }

    // Center display
    const centerEl = document.getElementById('center-display');
    centerEl.innerHTML = '';

    if (center.mode === 'radicals' && center.mnemonic_groups) {
        for (const group of center.mnemonic_groups) {
            const cell = makeMnemonicCell(group, 80, center.key_info ? center.key_info.color : '#888');
            if (!cell) continue;
            const wrap = document.createElement('div');
            wrap.className = 'center-radical';
            wrap.appendChild(cell);
            const label = document.createElement('div');
            label.className = 'radical-label';
            label.textContent = group.en;
            wrap.appendChild(label);
            centerEl.appendChild(wrap);
        }
    } else if (center.mode === 'radicals' && center.radicals) {
        for (const rad of center.radicals) {
            const wrap = document.createElement('div');
            wrap.className = 'center-radical';
            if (rad.strokes && rad.strokes.length > 0) {
                wrap.appendChild(makeSvgStrokes(rad.strokes));
            }
            const label = document.createElement('div');
            label.className = 'radical-label';
            label.textContent = rad.char;
            wrap.appendChild(label);
            centerEl.appendChild(wrap);
        }
    } else if (center.mode === 'candidates' && center.candidates) {
        for (let ci = 0; ci < Math.min(center.candidates.length, 4); ci++) {
            const cand = center.candidates[ci];
            const wrap = document.createElement('div');
            wrap.className = 'center-candidate';
            if (cand.strokes && cand.strokes.length > 0) {
                wrap.appendChild(makeSvgStrokes(cand.strokes));
            }
            const label = document.createElement('div');
            label.className = 'candidate-label';
            label.textContent = (ci + 1) + (cand.char ? ' ' + cand.char : '');
            if (cand.needs_override) {
                const badge = document.createElement('span');
                badge.className = 'needs-override-badge';
                badge.textContent = '?';
                label.appendChild(badge);
            }
            wrap.appendChild(label);
            centerEl.appendChild(wrap);
        }
    }

    // Preview panel (opposite side from key-info-panel)
    const previewPanel = document.getElementById('preview-panel');
    previewPanel.innerHTML = '';
    if (data.highlight_info) {
        const hi = data.highlight_info;
        const entry = document.createElement('div');
        entry.className = 'preview-info-entry';
        entry.innerHTML = '<span style="color:' + hi.color + '; font-weight:bold; font-size:1.3em">'
            + hi.letter + '</span>';
        previewPanel.appendChild(entry);
        // Mnemonic groups — each radical as a compact card: SVG + labels
        if (hi.mnemonic_groups) {
            const mnWrap = document.createElement('div');
            mnWrap.className = 'preview-mnemonics';
            for (const g of hi.mnemonic_groups) {
                if (g.position === 'verse') continue;
                const card = document.createElement('div');
                card.className = 'preview-radical-card';
                // SVG shape (no placeholder bars)
                if (g.strokes && g.strokes.length > 0) {
                    const bbox = g.bbox || [0, 0, 1024, 1024];
                    const bw = bbox[2] - bbox[0], bh = bbox[3] - bbox[1];
                    const pad = Math.max(bw, bh) * 0.15;
                    const vb = (bbox[0] - pad) + ' ' + (bbox[1] - pad)
                        + ' ' + (bw + 2 * pad) + ' ' + (bh + 2 * pad);
                    const svg = makeSvgStrokes(g.strokes, vb);
                    svg.setAttribute('preserveAspectRatio', 'xMidYMid meet');
                    card.appendChild(svg);
                } else {
                    const ch = document.createElement('div');
                    ch.style.width = '36px';
                    ch.style.height = '36px';
                    ch.style.display = 'flex';
                    ch.style.alignItems = 'center';
                    ch.style.justifyContent = 'center';
                    ch.style.fontSize = '1.4rem';
                    ch.style.color = '#888';
                    ch.textContent = g.shape_char || '';
                    card.appendChild(ch);
                }
                // Labels
                const labels = document.createElement('div');
                labels.className = 'preview-card-labels';
                const zh = document.createElement('div');
                zh.className = 'preview-zh';
                zh.textContent = g.zh;
                labels.appendChild(zh);
                const en = document.createElement('div');
                en.className = 'preview-en';
                en.textContent = g.en;
                labels.appendChild(en);
                card.appendChild(labels);
                mnWrap.appendChild(card);
            }
            previewPanel.appendChild(mnWrap);
        }
    }
    // Preview candidates below mnemonics
    if (data.preview_candidates && data.preview_candidates.length > 0) {
        const candWrap = document.createElement('div');
        candWrap.className = 'preview-candidates';
        for (let ci = 0; ci < data.preview_candidates.length; ci++) {
            const cand = data.preview_candidates[ci];
            const wrap = document.createElement('div');
            wrap.className = 'preview-candidate';
            if (cand.strokes && cand.strokes.length > 0) {
                wrap.appendChild(makeSvgStrokes(cand.strokes));
            }
            const lbl = document.createElement('div');
            lbl.className = 'cand-label';
            lbl.textContent = (ci + 1) + '. ' + cand.char;
            if (cand.needs_override) {
                const badge = document.createElement('span');
                badge.className = 'needs-override-badge';
                badge.textContent = '?';
                lbl.appendChild(badge);
            }
            wrap.appendChild(lbl);
            candWrap.appendChild(wrap);
        }
        previewPanel.appendChild(candWrap);
    }

    // Ring display — position items in a circle by keyboard location
    const ringEl = document.getElementById('ring-display');
    ringEl.querySelectorAll('.ring-label, .ring-radical, .ring-count, .ring-sector, .ring-target').forEach(el => el.remove());

    if (data.ring) {
        const cx = 450, cy = 450, innerRadius = 180;
        const radialStep = 38;  // px between radicals along the ray
        const radSize = 36;     // px size of each radical SVG

        // Draw highlight sector if a key is highlighted
        if (data.highlighted) {
            const hAngle = KEY_ANGLES[data.highlighted];
            if (hAngle !== undefined) {
                const sectorSvg = document.createElementNS(NS, 'svg');
                sectorSvg.setAttribute('viewBox', '0 0 900 900');
                sectorSvg.classList.add('ring-sector');
                const halfArc = 6;  // degrees half-width of sector
                const a1 = (hAngle - halfArc) * Math.PI / 180;
                const a2 = (hAngle + halfArc) * Math.PI / 180;
                const rInner = innerRadius + 15;  // start just past the letter
                const rOuter = 440;
                const ix1 = cx + rInner * Math.sin(a1);
                const iy1 = cy - rInner * Math.cos(a1);
                const ix2 = cx + rInner * Math.sin(a2);
                const iy2 = cy - rInner * Math.cos(a2);
                const ox1 = cx + rOuter * Math.sin(a1);
                const oy1 = cy - rOuter * Math.cos(a1);
                const ox2 = cx + rOuter * Math.sin(a2);
                const oy2 = cy - rOuter * Math.cos(a2);
                const hItem = data.ring.find(ri => ri.letter === data.highlighted);
                const hColor = hItem ? hItem.color : '#888';
                const path = document.createElementNS(NS, 'path');
                path.setAttribute('d',
                    'M ' + ix1 + ' ' + iy1 +
                    ' L ' + ox1 + ' ' + oy1 +
                    ' A ' + rOuter + ' ' + rOuter + ' 0 0 1 ' + ox2 + ' ' + oy2 +
                    ' L ' + ix2 + ' ' + iy2 +
                    ' A ' + rInner + ' ' + rInner + ' 0 0 0 ' + ix1 + ' ' + iy1 + ' Z');
                path.setAttribute('fill', hColor);
                path.setAttribute('opacity', '0.15');
                sectorSvg.appendChild(path);
                ringEl.appendChild(sectorSvg);
            }
        }

        for (const item of data.ring) {
            const angleDeg = KEY_ANGLES[item.letter] || 0;
            const angleRad = angleDeg * Math.PI / 180;
            // Unit vector pointing radially outward from center
            const dx = Math.sin(angleRad);
            const dy = -Math.cos(angleRad);

            const isHighlighted = data.highlighted === item.letter;

            // Letter at innerRadius — centermost element
            const label = document.createElement('div');
            label.className = 'ring-label';
            label.style.left = (cx + innerRadius * dx) + 'px';
            label.style.top = (cy + innerRadius * dy) + 'px';
            label.style.color = item.color;
            if (isHighlighted) {
                label.style.fontSize = '1.6rem';
                label.style.textShadow = '0 0 8px ' + item.color;
            }
            label.textContent = item.letter;
            ringEl.appendChild(label);

            // Small subtree: show the actual targets along the spoke,
            // each with only this letter's stroke(s) highlighted. The
            // list is exhaustive, so no trailing count is needed.
            if (item.targets && item.targets.length > 0) {
                for (let ti = 0; ti < item.targets.length; ti++) {
                    const t = item.targets[ti];
                    const dist = innerRadius + (ti + 1) * radialStep + 10;
                    const el = document.createElement('div');
                    el.className = 'ring-target';
                    el.style.left = (cx + dist * dx) + 'px';
                    el.style.top = (cy + dist * dy) + 'px';
                    el.title = t.text;
                    // Multi-char targets shrink to share the spoke slot
                    const per = Math.max(14, Math.min(radSize, Math.floor(64 / t.chars.length)));
                    for (const chr of t.chars) {
                        if (chr.strokes && chr.strokes.length > 0) {
                            const svg = makeSvgStrokes(chr.strokes);
                            svg.style.width = per + 'px';
                            svg.style.height = per + 'px';
                            el.appendChild(svg);
                        } else {
                            const span = document.createElement('span');
                            span.className = 'ring-target-char';
                            span.textContent = chr.char;
                            el.appendChild(span);
                        }
                    }
                    el.addEventListener('click', () => {
                        transport.navigate(t.text);
                    });
                    ringEl.appendChild(el);
                }
                continue;
            }

            // Mnemonic cells radiate outward along the ray
            let lastDist = innerRadius;
            const groups = item.mnemonic_groups || item.radicals || [];
            let renderedIdx = 0;
            for (let ri = 0; ri < groups.length; ri++) {
                const g = groups[ri];
                // mnemonic_groups: skip verse items
                if (g.position === 'verse') continue;
                // radicals fallback: skip if no strokes
                if (!g.position && (!g.strokes || g.strokes.length === 0)) continue;

                const dist = innerRadius + (renderedIdx + 1) * radialStep + 10;
                const radEl = document.createElement('div');
                radEl.className = 'ring-radical';
                radEl.style.left = (cx + dist * dx) + 'px';
                radEl.style.top = (cy + dist * dy) + 'px';

                if (g.position) {
                    // Mnemonic cell
                    const cell = makeMnemonicCell(g, radSize, item.color);
                    if (cell) radEl.appendChild(cell);
                } else {
                    // Fallback: raw radical SVG
                    const svg = makeSvgStrokes(g.strokes);
                    svg.style.width = radSize + 'px';
                    svg.style.height = radSize + 'px';
                    radEl.appendChild(svg);
                }
                ringEl.appendChild(radEl);
                lastDist = dist;
                renderedIdx++;
            }

            // Count at the very end of the radial spoke (extra gap to avoid overlap)
            const countDist = lastDist + radialStep + 8;
            const count = document.createElement('div');
            count.className = 'ring-count';
            count.style.left = (cx + countDist * dx) + 'px';
            count.style.top = (cy + countDist * dy) + 'px';
            count.textContent = item.count;
            ringEl.appendChild(count);
        }
    }
}

function renderCommitted(data) {
    hideAll();
    const container = document.getElementById('container');
    const legend = document.getElementById('legend');
    const empty = document.getElementById('empty');

    if (!data.characters || data.characters.length === 0) {
        empty.style.display = 'block';
        empty.textContent = 'Waiting for input...';
        return;
    }

    container.style.display = 'flex';
    container.innerHTML = '';

    // Character info panel above the stroke cards
    const infoEl = document.getElementById('char-info');
    infoEl.innerHTML = '';
    let hasInfo = false;

    const isPhrase = data.characters.length > 1;

    // Phrase-level definition (for multi-char items) — centered, larger
    if (data.phrase && (data.phrase.definition || (data.phrase.pinyin && data.phrase.pinyin.length > 0))) {
        hasInfo = true;
        const phraseBlock = document.createElement('div');
        phraseBlock.className = 'phrase-info';
        const pRow = document.createElement('div');
        pRow.className = 'phrase-info-header';
        const pChar = document.createElement('span');
        pChar.className = 'phrase-info-text';
        pChar.textContent = data.phrase.text;
        pRow.appendChild(pChar);
        if (data.phrase.pinyin && data.phrase.pinyin.length > 0) {
            const pPy = document.createElement('span');
            pPy.className = 'phrase-info-pinyin';
            pPy.textContent = data.phrase.pinyin.join(', ');
            pRow.appendChild(pPy);
        }
        phraseBlock.appendChild(pRow);
        if (data.phrase.definition) {
            const pDef = document.createElement('div');
            pDef.className = 'phrase-info-def';
            pDef.textContent = data.phrase.definition;
            phraseBlock.appendChild(pDef);
        }
        infoEl.appendChild(phraseBlock);
    }

    // Per-character info: side-by-side boxes for phrases, stacked for single chars
    if (isPhrase) {
        const charInfoGrid = document.createElement('div');
        charInfoGrid.className = 'char-info-grid';
        charInfoGrid.style.gridTemplateColumns = 'repeat(' + data.characters.length + ', 1fr)';
        data.characters.forEach((ch) => {
            const box = document.createElement('div');
            box.className = 'char-info-box';
            const row = document.createElement('div');
            row.className = 'char-info-row';
            const charLink = makeCharLink(ch.char);
            row.appendChild(charLink);
            if (ch.pinyin && ch.pinyin.length > 0) {
                const py = document.createElement('span');
                py.className = 'char-info-pinyin';
                py.textContent = ch.pinyin.join(', ');
                row.appendChild(py);
            }
            if (ch.decomposition && ch.decomposition !== '？') {
                const dc = document.createElement('span');
                dc.className = 'char-info-decomp';
                dc.textContent = ch.decomposition;
                row.appendChild(dc);
            }
            if (ch.traditional && ch.traditional !== ch.char) {
                const tr = document.createElement('span');
                tr.className = 'char-info-trad';
                tr.textContent = 'trad. ' + ch.traditional;
                row.appendChild(tr);
            }
            box.appendChild(row);
            if (ch.definition) {
                const def_ = document.createElement('div');
                def_.className = 'char-info-def';
                def_.textContent = ch.definition;
                box.appendChild(def_);
            }
            if (ch.etymology_text) {
                const etym = document.createElement('div');
                etym.className = 'char-info-etym';
                etym.textContent = ch.etymology_text;
                box.appendChild(etym);
            }
            hasInfo = hasInfo || !!ch.definition || (ch.pinyin && ch.pinyin.length > 0) || !!ch.etymology_text;
            charInfoGrid.appendChild(box);
        });
        infoEl.appendChild(charInfoGrid);
    } else {
        data.characters.forEach((ch) => {
            if (!ch.definition && (!ch.pinyin || ch.pinyin.length === 0) && !ch.etymology_text) return;
            hasInfo = true;
            const row = document.createElement('div');
            row.className = 'char-info-row';
            const charLink = makeCharLink(ch.char);
            row.appendChild(charLink);
            if (ch.pinyin && ch.pinyin.length > 0) {
                const py = document.createElement('span');
                py.className = 'char-info-pinyin';
                py.textContent = ch.pinyin.join(', ');
                row.appendChild(py);
            }
            if (ch.decomposition && ch.decomposition !== '？') {
                const dc = document.createElement('span');
                dc.className = 'char-info-decomp';
                dc.textContent = ch.decomposition;
                row.appendChild(dc);
            }
            if (ch.traditional && ch.traditional !== ch.char) {
                const tr = document.createElement('span');
                tr.className = 'char-info-trad';
                tr.textContent = 'trad. ' + ch.traditional;
                row.appendChild(tr);
            }
            infoEl.appendChild(row);
            if (ch.definition) {
                const def_ = document.createElement('div');
                def_.className = 'char-info-def';
                def_.textContent = ch.definition;
                infoEl.appendChild(def_);
            }
            if (ch.etymology_text) {
                const etym = document.createElement('div');
                etym.className = 'char-info-etym';
                etym.textContent = ch.etymology_text;
                infoEl.appendChild(etym);
            }
        });
    }
    infoEl.style.display = hasInfo ? 'flex' : 'none';

    let strokeOffset = 0;
    data.characters.forEach((ch, ci) => {
        container.appendChild(renderCharacter(ch, ci, strokeOffset));
        strokeOffset += ch.strokes.length;
    });

    const mainRow = document.getElementById('main-row');

    if (data.legend && data.legend.length > 0) {
        legend.style.display = 'flex';
        legend.innerHTML = '';
        const hlIndex = (data.legend_highlight_index != null) ? data.legend_highlight_index : null;
        const detail = data.legend_detail || null;
        const es = detail ? (detail.editing_state || {}) : {};
        const editMode = es.mode || '';

        data.legend.forEach((l, li) => {
            const row = document.createElement('div');
            row.className = 'legend-row';
            const isHighlighted = hlIndex !== null && li === hlIndex;
            // Click a legend row to edit that position's mapping (atomic
            // edit: message — same path as highlight+Enter). Skip while
            // this row's editor is already open, so clicks inside the
            // editing UI don't restart it.
            if (!(isHighlighted && editMode)) {
                row.classList.add('legend-clickable');
                row.addEventListener('click', () => {
                    transport.send('edit:' + (l.key || '').toLowerCase() + ':' + li);
                });
            }
            if (hlIndex !== null) {
                if (isHighlighted) {
                    row.classList.add('legend-highlighted');
                    // Sidebar hint for wide screens (positioned by CSS grid)
                    const sideHint = document.createElement('div');
                    sideHint.className = 'legend-sidebar-hint';
                    if (editMode === 'rule') {
                        sideHint.textContent = '1: id code\n2: L filler\nBackspace: back';
                    } else if (editMode === 'radical') {
                        const pd = es.pending_digit || '';
                        sideHint.textContent = pd
                            ? 'Pending: ' + pd + '…\nType 2nd digit or Backspace'
                            : 'Select radical by number\n0: rule/code';
                    } else if (editMode === 'strokes') {
                        const total = (es.stroke_inputs || []).length;
                        const active = es.active_stroke != null ? es.active_stroke : -1;
                        sideHint.textContent = active < total - 1
                            ? 'Enter: next stroke\nBackspace: back'
                            : 'Enter: save\nBackspace: back';
                    } else if (detail && detail.existing_override) {
                        sideHint.textContent = 'Ctrl-D: clear';
                    } else {
                        sideHint.textContent = 'Enter: edit';
                    }
                    sideHint.style.whiteSpace = 'pre-line';
                    row.appendChild(sideHint);
                } else {
                    row.classList.add('legend-dimmed');
                }
            }
            const hasRule = l.rule && isRuleSentinel(l.rule);
            const unmatched = l.matched === false && !l.is_id_code && !hasRule;

            if (unmatched && !isHighlighted) {
                row.style.opacity = '0.4';
                if (l.tooltip) row.title = l.tooltip;
            }

            const key = document.createElement('div');
            key.className = 'legend-key';
            key.style.color = unmatched ? '#555' : l.color;
            key.textContent = l.key;
            row.appendChild(key);

            if (hasRule) {
                const label = document.createElement('div');
                label.style.color = '#999';
                label.style.fontSize = '0.95rem';
                label.textContent = RULE_LABELS[l.rule] || l.rule_label || l.rule;
                row.appendChild(label);
                legend.appendChild(row);
                return;
            }

            if (l.is_id_code) {
                const label = document.createElement('div');
                label.style.color = '#999';
                label.style.fontSize = '0.95rem';
                label.textContent = 'id code: ' + (l.id_code_label || '');
                row.appendChild(label);
                legend.appendChild(row);
                return;
            }

            const rads = document.createElement('div');
            rads.className = 'legend-radicals';
            // Show all radicals when highlighted in edit mode so user can pick by number
            const groups = (isHighlighted && (editMode === 'radical' || editMode === 'strokes') && l.all_mnemonic_groups)
                ? l.all_mnemonic_groups
                : (l.mnemonic_groups || l.radicals);
            // Build shape_char → radical_candidates index map for badge numbering
            const radCands = (detail && detail.radical_candidates) || [];
            const pendingDigit = es.pending_digit || '';
            const pendingIdx = pendingDigit ? parseInt(pendingDigit) - 1 : -1;
            for (const g of groups) {
                if (g.position === 'verse') continue;
                // Badge number = 1-based position in ki.radicals (radical_candidates)
                const shapeChar = g.shape_char || g.char || '';
                const radCandIdx = radCands.indexOf(shapeChar);
                const badgeNum = radCandIdx >= 0 ? radCandIdx + 1 : 0;
                const isPending = radCandIdx === pendingIdx && editMode === 'radical';
                if (g.position) {
                    const cell = makeMnemonicCell(g, 48, l.color);
                    if (cell) {
                        const wrap = document.createElement('div');
                        wrap.className = 'legend-radical';
                        wrap.appendChild(cell);
                        // English label below
                        const lbl = document.createElement('div');
                        lbl.style.fontSize = '0.6rem';
                        lbl.style.color = '#777';
                        lbl.style.textAlign = 'center';
                        lbl.style.maxWidth = '48px';
                        lbl.style.overflow = 'hidden';
                        lbl.style.textOverflow = 'ellipsis';
                        lbl.style.whiteSpace = 'nowrap';
                        lbl.textContent = g.en;
                        wrap.appendChild(lbl);
                        // Add number badge in radical/strokes edit mode
                        if (isHighlighted && (editMode === 'radical' || editMode === 'strokes') && badgeNum > 0) {
                            const badge = document.createElement('div');
                            badge.className = 'legend-radical-num' + (isPending ? ' pending' : '');
                            badge.style.color = l.color;
                            badge.textContent = '' + badgeNum;
                            wrap.appendChild(badge);
                            // Click the candidate to pick it directly
                            wrap.classList.add('pickable');
                            wrap.addEventListener('click', (ev) => {
                                ev.stopPropagation();
                                transport.send('pick:' + badgeNum);
                            });
                        }
                        rads.appendChild(wrap);
                    }
                } else if (g.strokes && g.strokes.length > 0) {
                    const wrap = document.createElement('div');
                    wrap.className = 'legend-radical';
                    wrap.appendChild(makeSvgStrokes(g.strokes));
                    if (isHighlighted && (editMode === 'radical' || editMode === 'strokes') && badgeNum > 0) {
                        const badge = document.createElement('div');
                        badge.className = 'legend-radical-num' + (isPending ? ' pending' : '');
                        badge.style.color = l.color;
                        badge.textContent = '' + badgeNum;
                        wrap.appendChild(badge);
                        wrap.classList.add('pickable');
                        wrap.addEventListener('click', (ev) => {
                            ev.stopPropagation();
                            transport.send('pick:' + badgeNum);
                        });
                    }
                    rads.appendChild(wrap);
                } else {
                    const txt = document.createElement('div');
                    txt.className = 'legend-radical-text';
                    txt.textContent = g.char || g.shape_char || '';
                    rads.appendChild(txt);
                }
            }
            row.appendChild(rads);

            // Inline editing area within the highlighted row
            if (isHighlighted && detail) {
                const inline = document.createElement('div');
                inline.className = 'legend-inline-detail';
                renderInlineDetail(detail, inline, l.color);
                row.appendChild(inline);
            }

            legend.appendChild(row);
        });

        // Grey out character strokes and add number overlays only during stroke mapping
        if (detail && detail.char_strokes && editMode === 'strokes') {
            addCharStrokeOverlays(data, detail);
        }
    } else {
        legend.style.display = 'none';
    }

    // Selection rows (digit-selected from multiple candidates)
    if (data.selections && data.selections.length > 0) {
        legend.style.display = 'flex';
        for (const sel of data.selections) {
            const row = document.createElement('div');
            row.className = 'legend-selection';
            const key = document.createElement('div');
            key.className = 'sel-key';
            key.textContent = sel.select_key + '.';
            row.appendChild(key);
            const cands = document.createElement('div');
            cands.className = 'sel-candidates';
            sel.candidates.forEach((cand, i) => {
                const wrap = document.createElement('div');
                wrap.className = i === sel.selected_index ? 'sel-bright' : 'sel-dim';
                if (cand.strokes && cand.strokes.length > 0) {
                    const svg = makeSvgStrokes(cand.strokes);
                    svg.setAttribute('width', '48');
                    svg.setAttribute('height', '48');
                    wrap.appendChild(svg);
                } else {
                    wrap.textContent = cand.char;
                }
                cands.appendChild(wrap);
            });
            row.appendChild(cands);
            legend.appendChild(row);
        }
    }

    // Compact legend: move legend to left of characters when all entries
    // are fully narrowed (single radical/rule/id_code) and not editing.
    const isEditing = data.legend_highlight_index != null;
    const allCompact = data.legend && data.legend.length > 0 && data.legend.every(l => {
        if (l.is_id_code || (l.rule && isRuleSentinel(l.rule))) return true;
        const groups = l.mnemonic_groups || l.radicals || [];
        const visibleCount = groups.filter
            ? groups.filter(g => g.position !== 'verse').length
            : groups.length;
        return visibleCount <= 1;
    });
    if (mainRow) {
        if (allCompact && !isEditing) {
            mainRow.classList.add('compact-legend');
        } else {
            mainRow.classList.remove('compact-legend');
        }
    }

    // Clear old detail panel (content now inline)
    const detailPanel = document.getElementById('detail-panel');
    detailPanel.classList.remove('active');
    detailPanel.innerHTML = '';
}

function makeSvgStrokesNumbered(strokes, viewBox) {
    const svg = document.createElementNS(NS, 'svg');
    const vb = viewBox || '0 0 1024 1024';
    svg.setAttribute('viewBox', vb);
    const g = document.createElementNS(NS, 'g');
    if (vb === '0 0 1024 1024') {
        g.setAttribute('transform', 'scale(1, -1) translate(0, -900)');
    } else {
        const parts = vb.split(/\s+/).map(Number);
        const vbY = parts[1], vbH = parts[3];
        g.setAttribute('transform', 'scale(1, -1) translate(0, ' + -(2 * vbY + vbH) + ')');
    }
    for (let i = 0; i < strokes.length; i++) {
        const s = strokes[i];
        const p = document.createElementNS(NS, 'path');
        p.setAttribute('d', s.path);
        p.setAttribute('fill', s.color || '#888');
        g.appendChild(p);
        // Add stroke number at center of median
        if (s.median && s.median.length > 0) {
            const pt = s.median[Math.floor(s.median.length / 2)];
            const numG = document.createElementNS(NS, 'g');
            numG.setAttribute('transform', 'scale(1, -1)');
            const txt = document.createElementNS(NS, 'text');
            txt.setAttribute('x', pt[0]);
            txt.setAttribute('y', -pt[1]);
            txt.setAttribute('class', 'stroke-number');
            txt.setAttribute('text-anchor', 'middle');
            txt.setAttribute('dominant-baseline', 'central');
            txt.textContent = '' + (i + 1);
            numG.appendChild(txt);
            g.appendChild(numG);
        }
    }
    svg.appendChild(g);
    return svg;
}

const RULE_LABELS = {
    '__id_code__': 'id code (识别码)',
    '__secondary_shape_filler__': 'L filler (末笔补码)',
};
function isRuleSentinel(r) { return r && r.startsWith('__') && r.endsWith('__'); }

// Render inline editing detail within a highlighted legend row
function renderInlineDetail(detail, container, color) {
    const es = detail.editing_state || {};
    const mode = es.mode || '';
    const rawRadical = es.selected_radical || (detail.existing_override ? detail.existing_override.radical : null);
    const selectedRadical = isRuleSentinel(rawRadical) ? null : rawRadical;
    const activeStroke = es.active_stroke != null ? es.active_stroke : -1;
    const strokeInputs = es.stroke_inputs || [];

    // Parse stroke inputs into sets
    const strokeMap = [];
    if (selectedRadical && strokeInputs.length > 0) {
        for (const inp of strokeInputs) {
            const set = new Set();
            const nums = (inp || '').split(/[,\s]+/).filter(Boolean).map(Number);
            for (const n of nums) {
                if (n >= 1 && n <= (detail.total_stroke_count || 999)) set.add(n - 1);
            }
            strokeMap.push(set);
        }
    } else if (detail.existing_override && detail.existing_override.stroke_map && !mode) {
        for (const g of detail.existing_override.stroke_map) {
            strokeMap.push(new Set(g || []));
        }
    }

    // Stroke mapping section (when radical selected)
    if (selectedRadical && (mode === 'strokes' || (!mode && detail.existing_override))) {
        const radStrokes = (detail.radical_stroke_data && detail.radical_stroke_data[selectedRadical]) || [];
        if (radStrokes.length > 0) {
            for (let ri = 0; ri < radStrokes.length; ri++) {
                const row = document.createElement('div');
                row.style.display = 'flex';
                row.style.alignItems = 'center';
                row.style.gap = '0.5rem';
                row.style.padding = '0.2rem 0';
                row.style.borderLeft = '3px solid transparent';
                if (ri === activeStroke) {
                    row.style.borderLeftColor = color;
                    row.style.background = 'rgba(255,255,255,0.05)';
                }

                // Mini SVG of this radical stroke
                const miniSvg = document.createElementNS(NS, 'svg');
                miniSvg.setAttribute('viewBox', '0 0 1024 1024');
                miniSvg.setAttribute('width', '36');
                miniSvg.setAttribute('height', '36');
                const miniG = document.createElementNS(NS, 'g');
                miniG.setAttribute('transform', 'scale(1, -1) translate(0, -900)');
                for (let j = 0; j < radStrokes.length; j++) {
                    const rp = document.createElementNS(NS, 'path');
                    rp.setAttribute('d', radStrokes[j].path);
                    rp.setAttribute('fill', j === ri ? color : '#777');
                    miniG.appendChild(rp);
                }
                miniSvg.appendChild(miniG);
                row.appendChild(miniSvg);

                const rowLabel = document.createElement('span');
                rowLabel.style.color = '#aaa';
                rowLabel.style.fontSize = '0.85rem';
                rowLabel.style.minWidth = '20px';
                rowLabel.textContent = '' + (ri + 1) + ' →';
                row.appendChild(rowLabel);

                const val = document.createElement('span');
                val.style.color = '#eee';
                val.style.fontSize = '0.9rem';
                val.style.minWidth = '80px';
                const inputVal = ri < strokeInputs.length ? strokeInputs[ri] : '';
                if (mode === 'strokes') {
                    val.textContent = inputVal + (ri === activeStroke ? '█' : '');
                } else if (strokeMap[ri] && strokeMap[ri].size > 0) {
                    val.textContent = [...strokeMap[ri]].sort((a,b) => a-b).map(s => s+1).join(', ');
                }
                row.appendChild(val);
                container.appendChild(row);
            }
        }
    }

    // Hint text
    const hint = document.createElement('div');
    hint.className = 'legend-inline-hint';
    if (mode === 'rule') {
        hint.textContent = 'Select rule: 1=id code (识别码) • 2=L filler (末笔补码) • Backspace back';
    } else if (mode === 'radical') {
        hint.textContent = 'Select radical by number • 0=rule/code';
    } else if (mode === 'strokes') {
        const total = strokeInputs.length;
        if (activeStroke < total - 1) {
            hint.textContent = 'Comma-delimited char strokes • Enter for next • Backspace back';
        } else {
            hint.textContent = 'Comma-delimited char strokes • Enter to save • Backspace back';
        }
    } else if (detail.existing_override) {
        const rad = detail.existing_override.radical || '';
        hint.textContent = 'Override: ' + (RULE_LABELS[rad] || rad) + ' • Ctrl-D to clear';
    } else {
        hint.textContent = 'Press Enter (or click) to edit';
    }
    container.appendChild(hint);
}

// Bottom hotkey legend — rendered from the engine's commands list so it
// always matches what the TUI shows for the same state
function renderHotkeyBar(commands) {
    const bar = document.getElementById('hotkey-bar');
    if (!bar) return;
    if (!commands || commands.length === 0) {
        bar.style.display = 'none';
        return;
    }
    bar.style.display = 'flex';
    bar.innerHTML = '';
    for (const cmd of commands) {
        const item = document.createElement('span');
        item.className = 'hotkey-item';
        const kb = document.createElement('kbd');
        kb.textContent = cmd[0];
        item.appendChild(kb);
        const desc = document.createElement('span');
        desc.className = 'hotkey-desc';
        desc.textContent = cmd[1];
        item.appendChild(desc);
        bar.appendChild(item);
    }
}

// Add stroke number overlays to the existing character SVGs
function addCharStrokeOverlays(data, detail) {
    const COLORS = ['#0077BB', '#EE7733', '#009988', '#CC3377'];
    const GRAY = '#888888';
    const es = detail.editing_state || {};
    const mode = es.mode || '';
    const rawRadical = es.selected_radical || (detail.existing_override ? detail.existing_override.radical : null);
    const selectedRadical = isRuleSentinel(rawRadical) ? null : rawRadical;
    const strokeInputs = es.stroke_inputs || [];

    // Build assigned strokes map from all overrides
    const assignedStrokes = {};
    if (detail.all_overrides) {
        for (const [pos, val] of Object.entries(detail.all_overrides)) {
            if (parseInt(pos) === detail.stem_position) continue;
            if (val && val.stroke_map) {
                const posColor = parseInt(pos) < COLORS.length ? COLORS[parseInt(pos)] : GRAY;
                for (const group of val.stroke_map) {
                    if (group) for (const si of group) {
                        assignedStrokes[si] = posColor;
                    }
                }
            }
        }
    }

    // Build current mapping from inputs or existing override
    const mappedStrokes = {};
    if (selectedRadical && strokeInputs.length > 0 && mode === 'strokes') {
        for (const inp of strokeInputs) {
            const nums = (inp || '').split(/[,\s]+/).filter(Boolean).map(Number);
            for (const n of nums) {
                if (n >= 1) mappedStrokes[n - 1] = detail.color;
            }
        }
    } else if (detail.existing_override && detail.existing_override.stroke_map && !mode) {
        for (const g of detail.existing_override.stroke_map) {
            if (g) for (const si of g) {
                mappedStrokes[si] = detail.color;
            }
        }
    }

    // Find the character card SVG — detail.char tells us which character
    const cards = document.querySelectorAll('.char-card');
    // Walk data.characters to find which card index matches detail.char
    let targetCard = null;
    if (data.characters) {
        for (let ci = 0; ci < data.characters.length; ci++) {
            if (data.characters[ci].char === detail.char) {
                if (ci < cards.length) targetCard = cards[ci];
                break;
            }
        }
    }
    if (!targetCard) return;

    const svg = targetCard.querySelector('svg');
    if (!svg) return;
    const g = svg.querySelector('g');
    if (!g) return;

    // Grey out existing strokes and add number overlays
    const paths = g.querySelectorAll(':scope > path, :scope > clipPath + path');
    // Get all ghost/animated paths (every path directly in the group)
    const allPaths = Array.from(g.children).filter(el => el.tagName === 'path');

    // Grey them all out (light grey so non-indicated strokes stay visible)
    allPaths.forEach(p => {
        p.style.transition = 'none';
        p.setAttribute('fill', '#999');
        p.style.opacity = '0.4';
        p.setAttribute('stroke', '#999');
    });

    // Re-color mapped strokes
    const charStrokes = detail.char_strokes || [];
    for (let i = 0; i < charStrokes.length; i++) {
        if (assignedStrokes[i]) {
            // Assigned to another position — show in that position's color, dimmed
            allPaths.forEach(p => {
                if (p.getAttribute('d') && p.getAttribute('d') === charStrokes[i].path) {
                    p.setAttribute('fill', assignedStrokes[i]);
                    p.style.opacity = '0.3';
                }
            });
        } else if (mappedStrokes[i]) {
            allPaths.forEach(p => {
                if (p.getAttribute('d') && p.getAttribute('d') === charStrokes[i].path) {
                    p.setAttribute('fill', mappedStrokes[i]);
                    p.style.opacity = '0.8';
                }
            });
        }
    }

    // Add stroke number text overlays
    for (let i = 0; i < charStrokes.length; i++) {
        const s = charStrokes[i];
        if (s.median && s.median.length > 0) {
            const pt = s.median[Math.floor(s.median.length / 2)];
            const numG = document.createElementNS(NS, 'g');
            numG.setAttribute('transform', 'scale(1, -1)');
            const txt = document.createElementNS(NS, 'text');
            txt.setAttribute('x', pt[0]);
            txt.setAttribute('y', -pt[1]);
            txt.setAttribute('class', 'stroke-number-overlay');
            txt.setAttribute('text-anchor', 'middle');
            txt.setAttribute('dominant-baseline', 'central');
            txt.textContent = '' + (i + 1);
            numG.appendChild(txt);
            g.appendChild(numG);
        }
    }
}

// ---------------------------------------------------------------------------
// Transport seam. Server mode speaks WebSocket; the static (GitHub Pages)
// build defines window.TW_STATIC + window.createLocalTransport
// (local_transport.js), which drives the Haxe-compiled engine instead.
// Both implement {start, isOpen, send(msg), navigate(path)} and deliver
// payloads to handleEnvelope.
// ---------------------------------------------------------------------------

// Extract version prefix from URL: .../wubi/06/foo → ".../wubi/06"
// (not anchored: on GitHub Pages the site lives under /<repo>/)
const _vpMatch = location.pathname.match(/(.*\/wubi\/\d{2})\//);
const _vPrefix = _vpMatch ? _vpMatch[1] : '';

function _stripPrefix(pathname) {
    const decoded = decodeURIComponent(pathname);
    if (_vPrefix && decoded.startsWith(_vPrefix + '/')) {
        return decoded.slice(_vPrefix.length + 1);
    }
    return decoded.slice(1);
}

function handleEnvelope(data) {
    if (data.type === 'intermediate') {
        renderIntermediate(data);
        updateUrl(data.input || '');
    } else if (data.characters) {
        renderCommitted(data);
        const chars = data.characters.map(c => c.char || '').join('');
        updateUrl(chars);
    }
    if ('commands' in data) renderHotkeyBar(data.commands);
}

function createWsTransport(onEnvelope) {
    let ws = null;
    let reconnectDelay = 500;
    const MAX_RECONNECT_DELAY = 5000;
    let _lastEpoch = 0;        // server epoch from most recent message
    let _isFirstConnect = true; // only navigate on initial page load, not reconnects
    let _pendingNavigate = null; // deferred navigate path (waits for epoch from replay)

    function connect() {
        ws = new WebSocket('ws://' + location.host + _vPrefix + '/ws/viz');
        ws.onopen = () => {
            reconnectDelay = 500;
            // On initial page load, defer navigate until we receive the replay
            // (which carries the current epoch). Reconnects skip entirely —
            // the replay already has the right state.
            if (_isFirstConnect) {
                _isFirstConnect = false;
                const path = _stripPrefix(location.pathname);
                if (path) {
                    _pendingNavigate = path;
                }
            }
        };
        ws.onmessage = (e) => {
            const data = JSON.parse(e.data);
            if (data.epoch !== undefined) _lastEpoch = data.epoch;
            // Send deferred navigate now that we have the epoch from the replay
            if (_pendingNavigate !== null) {
                const path = _pendingNavigate;
                _pendingNavigate = null;
                if (ws.readyState === WebSocket.OPEN) {
                    ws.send('navigate:' + _lastEpoch + ':' + path);
                }
                return; // skip rendering the replay; navigate response will render
            }
            if (data.type === 'version_switch') {
                // TUI switched version — follow it
                _isFirstConnect = true; // next connect is a fresh page
                window.location.href = '/wubi/' + data.version + '/';
                return;
            }
            onEnvelope(data);
        };
        ws.onclose = () => {
            hideAll();
            const empty = document.getElementById('empty');
            empty.textContent = 'Reconnecting...';
            empty.style.display = 'block';
            setTimeout(() => {
                reconnectDelay = Math.min(reconnectDelay * 1.5, MAX_RECONNECT_DELAY);
                connect();
            }, reconnectDelay);
        };
        ws.onerror = () => {
            ws.close();
        };
    }

    return {
        start() { connect(); },
        isOpen() { return !!(ws && ws.readyState === WebSocket.OPEN); },
        send(msg) { if (this.isOpen()) ws.send(msg); },
        navigate(path) { if (this.isOpen()) ws.send('navigate:' + _lastEpoch + ':' + path); },
    };
}

const transport = (window.TW_STATIC && window.createLocalTransport)
    ? window.createLocalTransport(window.TW_STATIC, handleEnvelope)
    : createWsTransport(handleEnvelope);

function updateUrl(path) {
    const target = _vPrefix + '/' + path;
    if (decodeURIComponent(location.pathname) !== target) {
        history.replaceState(null, '', encodeURI(target));
    }
}

window.addEventListener('popstate', () => {
    transport.navigate(_stripPrefix(location.pathname));
});

// Forward keystrokes to the engine Session — same keys as the TUI
document.addEventListener('keydown', (e) => {
    // Don't capture when typing in an input/textarea
    if (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA') return;
    if (!transport.isOpen()) return;
    // Ctrl+D (clear override) is the one allowed ctrl-combo — TUI parity.
    // preventDefault suppresses the browser bookmark dialog.
    if (e.ctrlKey && !e.metaKey && !e.altKey && (e.key === 'd' || e.key === 'D')) {
        transport.send('ctrl_d');
        e.preventDefault();
        return;
    }
    // Other modifier combos (except shift) → leave to the browser
    if (e.ctrlKey || e.metaKey || e.altKey) return;

    const key = e.key;
    const ARROWS = {ArrowUp: 'up', ArrowDown: 'down', ArrowLeft: 'left', ArrowRight: 'right'};
    if (key.length === 1 && key >= 'a' && key <= 'y') {
        transport.send(key);
        e.preventDefault();
    } else if (key.length === 1 && key >= 'A' && key <= 'Y') {
        // Shift+letter → highlight, like the TUI
        transport.send('highlight:' + key.toLowerCase());
        e.preventDefault();
    } else if (key === 'Backspace') {
        transport.send('backspace');
        e.preventDefault();
    } else if (key >= '0' && key <= '9') {
        transport.send(key);
        e.preventDefault();
    } else if (key === ',') {
        transport.send(',');
        e.preventDefault();
    } else if (key === ' ') {
        transport.send('space');
        e.preventDefault();
    } else if (key === 'Enter') {
        transport.send('enter');
        e.preventDefault();
    } else if (key === 'Escape') {
        transport.send('escape');
        e.preventDefault();
    } else if (ARROWS[key]) {
        transport.send(ARROWS[key]);
        e.preventDefault();
    }
});

transport.start();
