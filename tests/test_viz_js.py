"""Validate that the browser JavaScript is syntactically correct."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

VIZ_JS = Path(__file__).resolve().parent.parent / "triewubi" / "static" / "viz.js"


@pytest.mark.skipif(
    shutil.which("node") is None,
    reason="node not on PATH — run via `nix develop --command pytest`",
)
def test_viz_js_syntax() -> None:
    """node --check should pass on viz.js."""
    result = subprocess.run(
        ["node", "--check", str(VIZ_JS)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"JS syntax error:\n{result.stderr}"
