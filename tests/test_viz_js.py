"""Validate that the browser JavaScript is syntactically correct."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / "triewubi" / "static"


@pytest.mark.skipif(
    shutil.which("node") is None,
    reason="node not on PATH — run via `nix develop --command pytest`",
)
@pytest.mark.parametrize("name", ["viz.js", "local_transport.js"])
def test_js_syntax(name: str) -> None:
    """node --check should pass on the browser scripts."""
    result = subprocess.run(
        ["node", "--check", str(STATIC / name)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"JS syntax error:\n{result.stderr}"
