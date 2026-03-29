"""Load and save manual radical match overrides.

When the automated `identify_live_radicals()` can't detect which radical
was used (e.g. sub-radical shape matching), users can manually specify
the correct radical via the browser editor.  Overrides are persisted to
`match_overrides.json` and loaded at startup.

Format (new): {char: {stem: {position_str: {"radical": str, "stroke_map": [[int]] | null}}}}
stroke_map[i] = character stroke indices mapped to radical stroke i.
Legacy format: {char: {stem: {position_str: radical_str}}} or with "strokes" key.
Legacy entries are normalized to the new format on load.
"""

from __future__ import annotations

import json
from pathlib import Path

_DATA = Path(__file__).resolve().parent.parent / "data"


def _overrides_path(version: str = "06") -> Path:
    """Return the match_overrides.json path for a given wubi version."""
    return _DATA / version / "match_overrides.json"


# Backward compat alias
MATCH_OVERRIDES_JSON = _overrides_path("06")


def _normalize_entry(value: str | dict) -> dict:
    """Normalize a single override entry to the new format."""
    if isinstance(value, str):
        return {"radical": value, "stroke_map": None}
    if isinstance(value, dict):
        # Migrate old "strokes" key to "stroke_map" (flat list → None, keep stroke_map)
        if "strokes" in value and "stroke_map" not in value:
            return {"radical": value["radical"], "stroke_map": None}
        if "stroke_map" not in value:
            return {"radical": value.get("radical", ""), "stroke_map": None}
    return value


def _normalize(overrides: dict) -> dict:
    """Walk the entire tree and normalize all leaf values."""
    result = {}
    for char, stems in overrides.items():
        result[char] = {}
        for stem, positions in stems.items():
            result[char][stem] = {}
            for pos, value in positions.items():
                result[char][stem][pos] = _normalize_entry(value)
    return result


def load(path: Path | None = None, version: str = "06") -> dict:
    """Load match overrides from JSON.  Returns empty dict if file missing.

    Legacy entries (position → radical string) are normalized to the new
    format (position → {"radical": str, "stroke_map": [[int]] | null}).
    """
    if path is None:
        path = _overrides_path(version)
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return _normalize(raw)


def save(overrides: dict, path: Path | None = None, version: str = "06") -> None:
    """Write match overrides to JSON with indent=2."""
    if path is None:
        path = _overrides_path(version)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(overrides, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
