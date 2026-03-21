"""Build static SVG stroke visualizations for debugging.

Used by the ``twctl dump-svg`` CLI command.
"""

from __future__ import annotations

from pathlib import Path

from triewubi.parsers.makemeahanzi import parse as parse_hanzi, parse_graphics
from triewubi.parsers.match_overrides import load as load_overrides
from triewubi.stroke_viz import build_char_viz, keys_per_char
from triewubi.radical_matching import get_stroke_overrides, get_zone_grey_strokes

_BAND = 60
_RINGS = 10


def _bullseye(colors: list[str], pat_id: str) -> str:
    stops = ""
    for i in range(_RINGS):
        c = colors[i % len(colors)]
        stops += f'<stop offset="{i / _RINGS * 100}%" stop-color="{c}"/>'
        stops += f'<stop offset="{(i + 1) / _RINGS * 100}%" stop-color="{c}"/>'
    return (
        f'<radialGradient id="{pat_id}" gradientUnits="userSpaceOnUse" '
        f'cx="500" cy="500" r="{_BAND * _RINGS}">{stops}</radialGradient>'
    )


def build_svg(text: str, code: str, output: Path, data_dir: Path) -> None:
    """Build a static SVG for *text* + *code* and write it to *output*."""
    hanzi = parse_hanzi(data_dir / "dictionary.jsonl")
    graphics = parse_graphics(data_dir / "graphics.jsonl.gz")
    overrides = load_overrides(data_dir / "match_overrides.json")

    stem = code
    char_keys_list = keys_per_char(text, len(code))

    phrase_overrides: dict = {}
    if len(text) > 1:
        phrase_overrides = overrides.get(text, {}).get(stem, {})

    parts: list[tuple[str, dict]] = []
    for ci, ch in enumerate(text):
        ki = char_keys_list[ci] if ci < len(char_keys_list) else []
        ch_stem = ""
        if len(text) == 1:
            ch_stem = stem
        elif phrase_overrides and ki:
            ch_stem = "".join(stem[gk] for gk in ki if gk < len(stem))

        so = get_stroke_overrides(ch, ch_stem, overrides) if ch_stem else {}
        zg = get_zone_grey_strokes(ch, ch_stem, overrides, graphics) if ch_stem else set()

        if phrase_overrides and ki:
            has_phrase_ov = False
            for local_pos, global_pos in enumerate(ki):
                pos_ov = phrase_overrides.get(str(global_pos))
                if pos_ov and isinstance(pos_ov, dict):
                    stroke_map = pos_ov.get("stroke_map")
                    if stroke_map:
                        all_indices = sorted(
                            {si for group in stroke_map if group for si in group}
                        )
                        if all_indices:
                            so[local_pos] = all_indices
                            has_phrase_ov = True
            if has_phrase_ov and not ch_stem:
                ch_stem = "".join(stem[gk] for gk in ki if gk < len(stem))
            if has_phrase_ov and ch_stem:
                from triewubi.radical_matching import _zone_grey_from_overrides

                phrase_zg = _zone_grey_from_overrides(
                    phrase_overrides, ki, ch_stem, graphics,
                )
                zg = zg | phrase_zg

        viz = build_char_viz(
            ch, ki, graphics, hanzi,
            stem=ch_stem,
            stroke_overrides=so or None,
            zone_grey_strokes=zg or None,
        )
        if not viz:
            continue
        parts.append((ch, viz))

    # Emit SVG
    char_width = 300
    total_width = len(parts) * char_width
    svg_lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total_width} 320" '
        f'width="{total_width}" height="320">',
    ]

    for pi, (ch, viz) in enumerate(parts):
        x_off = pi * char_width
        svg_lines.append(f'  <!-- Character: {ch} -->')
        svg_lines.append(f'  <g transform="translate({x_off + 10}, 10)">')
        svg_lines.append(f'    <svg viewBox="0 0 1024 1024" width="280" height="280">')
        svg_lines.append(f'      <defs>')

        for si, s in enumerate(viz["strokes"]):
            clip_id = f"clip-{pi}-{si}"
            svg_lines.append(f'        <clipPath id="{clip_id}">')
            svg_lines.append(f'          <path d="{s["path"]}"/>')
            svg_lines.append(f'        </clipPath>')
            split_colors = s.get("colors")
            median = s.get("median")
            if split_colors and median:
                pat_id = f"{clip_id}-checker"
                svg_lines.append(f'        {_bullseye(split_colors, pat_id)}')

        svg_lines.append(f'      </defs>')
        svg_lines.append(f'      <g transform="scale(1, -1) translate(0, -900)">')

        for si, s in enumerate(viz["strokes"]):
            clip_id = f"clip-{pi}-{si}"
            split_colors = s.get("colors")
            median = s.get("median")
            color = s.get("color", "#888888")

            if split_colors and median:
                pat_id = f"{clip_id}-checker"
                pat_ref = f"url(#{pat_id})"
                svg_lines.append(
                    f'        <path d="{s["path"]}" fill="{pat_ref}" opacity="0.5"/>'
                )
                svg_lines.append(
                    f'        <path d="{median}" fill="none" '
                    f'stroke="{pat_ref}" stroke-width="150" '
                    f'stroke-linecap="round" stroke-linejoin="round" '
                    f'clip-path="url(#{clip_id})"/>'
                )
            elif median:
                svg_lines.append(
                    f'        <path d="{s["path"]}" fill="{color}" opacity="0.5"/>'
                )
                svg_lines.append(
                    f'        <path d="{median}" fill="none" '
                    f'stroke="{color}" stroke-width="150" '
                    f'stroke-linecap="round" stroke-linejoin="round" '
                    f'clip-path="url(#{clip_id})"/>'
                )
            else:
                svg_lines.append(
                    f'        <path d="{s["path"]}" fill="{color}"/>'
                )

        svg_lines.append(f'      </g>')
        svg_lines.append(f'    </svg>')
        svg_lines.append(f'  </g>')

    for pi, (ch, _) in enumerate(parts):
        x_off = pi * char_width + 150
        svg_lines.append(
            f'  <text x="{x_off}" y="310" text-anchor="middle" '
            f'font-size="16" fill="#ccc">{ch}</text>'
        )

    svg_lines.append('</svg>')
    output.write_text("\n".join(svg_lines))
