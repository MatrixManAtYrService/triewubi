"""Parity tests: identical keystrokes → identical DOMs in Python and JS toys."""

from __future__ import annotations

import json

import pytest

from .conftest import get_last_state, send_keys
from .dom_snapshot import capture, inject_snapshot_fn

CASES = [
    ("empty", []),
    ("type_abc", ["a", "b", "c"]),
    ("commit_one", ["h", "i", "space"]),
    ("commit_two", ["h", "i", "space", "b", "y", "e", "space"]),
    ("backspace", ["a", "b", "c", "backspace"]),
    ("backspace_empty", ["backspace"]),
    ("commit_then_type", ["o", "k", "space", "n", "o"]),
]


@pytest.mark.parametrize("name,keys", CASES, ids=[c[0] for c in CASES])
def test_parity(name, keys, python_driver, js_driver):
    # Reload both pages to reset state
    python_driver.refresh()
    js_driver.refresh()

    # Re-inject snapshot function after reload
    inject_snapshot_fn(python_driver)
    inject_snapshot_fn(js_driver)

    # Send identical keystrokes
    send_keys(python_driver, keys)
    send_keys(js_driver, keys)

    # Capture DOM snapshots
    py_snap = capture(python_driver)
    js_snap = capture(js_driver)

    # Compare — strip data-render-seq since values will differ
    _strip_render_seq(py_snap)
    _strip_render_seq(js_snap)

    if py_snap != js_snap:
        pytest.fail(
            f"DOM mismatch for '{name}':\n"
            f"Python DOM:\n{json.dumps(py_snap, indent=2)}\n\n"
            f"JS DOM:\n{json.dumps(js_snap, indent=2)}"
        )

    # State parity assertion
    py_state = get_last_state(python_driver)
    js_state = get_last_state(js_driver)
    if py_state != js_state:
        pytest.fail(
            f"State mismatch for '{name}':\n"
            f"Python state:\n{json.dumps(py_state, indent=2)}\n\n"
            f"JS state:\n{json.dumps(js_state, indent=2)}"
        )


def _strip_render_seq(node: dict | None) -> None:
    """Remove data-render-seq from snapshot (it will differ between apps)."""
    if node is None:
        return
    # data-* attrs are not captured by our snapshot JS, so this is a no-op
    # safety net in case the snapshot function is extended later
    node.pop("data-render-seq", None)
    for child in node.get("children", []):
        if isinstance(child, dict):
            _strip_render_seq(child)
