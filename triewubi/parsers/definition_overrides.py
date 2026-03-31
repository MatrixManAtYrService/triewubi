"""Load and save definition/etymology overrides.

Manual definition replacements, source deprecations, and etymology overrides
are stored in `definition_overrides.json` (version-independent).  The file
is loaded at server startup, mutated at runtime via WebSocket commands, and
consumed by `build-definitions` so edits survive rebuilds.

Format::

    {
        "replace": {"教书匠": "schoolteacher (colloquial)"},
        "deprecate": {"某词": "cedict"},
        "etymology_replace": {}
    }
"""

from __future__ import annotations

import json
from pathlib import Path

_DATA = Path(__file__).resolve().parent.parent / "data"

DEFINITION_OVERRIDES_JSON = _DATA / "definition_overrides.json"


def load(path: Path | None = None) -> dict:
    """Load definition overrides from JSON.

    Returns ``{"replace": {}, "deprecate": {}, "etymology_replace": {}}``.
    Missing keys are filled with empty dicts.
    """
    if path is None:
        path = DEFINITION_OVERRIDES_JSON
    if not path.exists():
        return {"replace": {}, "deprecate": {}, "etymology_replace": {}}
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw.setdefault("replace", {})
    raw.setdefault("deprecate", {})
    raw.setdefault("etymology_replace", {})
    return raw


def save(overrides: dict, path: Path | None = None) -> None:
    """Write definition overrides to JSON with indent=2."""
    if path is None:
        path = DEFINITION_OVERRIDES_JSON
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(overrides, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def apply_to_entry_dict(d: dict, text: str, overrides: dict) -> dict:
    """Apply definition overrides to a ``to_dict()`` result.

    - ``replace[text]`` → overwrite ``definition``, set source to ``"override"``
    - ``deprecate[text]`` → clear ``definition`` (and mark source deprecated)
    - ``etymology_replace[text]`` → overwrite ``etymology_text``

    Returns the (mutated) dict for convenience.
    """
    if text in overrides.get("replace", {}):
        d["definition"] = overrides["replace"][text]
        d.setdefault("sources", {})["definition"] = "override"
    elif text in overrides.get("deprecate", {}):
        d["definition"] = ""
        d.setdefault("sources", {}).pop("definition", None)

    if text in overrides.get("etymology_replace", {}):
        d["etymology_text"] = overrides["etymology_replace"][text]

    return d
