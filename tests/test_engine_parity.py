"""Parity oracle: the Haxe-compiled JS engine must produce the same
state envelopes as the Python Session for the same wire messages.

Scripts are arbitrary — parity is checked Python-vs-JS on the same
serialized data, so the expected behavior comes from the Python engine,
not from assumptions about the dictionary.

Requires haxe (to build engine.js) and node on PATH; skipped otherwise.
The trie artifact is serialized fat so committed/matches carry full
to_dict fields on both sides.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from triewubi.engine import Session
from triewubi.keys import KEYS, MNEMONIC_ITEMS
from triewubi.pages_build import serialize_keys, serialize_trie

REPO = Path(__file__).resolve().parent.parent
HARNESS = Path(__file__).resolve().parent / "js_engine_harness.mjs"
ENGINE_JS = REPO / "haxe" / "output" / "engine.js"

# Wire-message scripts covering the read-only browse surface. Each
# script runs against a fresh engine on both sides.
SCRIPTS: list[list[str]] = [
    ["a", "a", "a", "a"],  # auto-commit on fully-specified code
    ["a", "2"],  # digit select (selection block)
    ["a", "1"],
    ["a", "b", "c", "d", "e", "f"],  # dead-end rollovers
    ["g", "g", "g", "g", "g"],
    ["a", "a", "a", "a", "backspace", "backspace", "backspace"],  # decompose
    ["a", "2", "backspace"],  # digit-select undo restores full code
    ["a", "space"],  # commit first
    ["a", "enter"],  # enter == space without highlight
    ["a", "up", "up", "down", "enter"],  # arrow cycle + commit preview
    ["a", "highlight:b", "enter"],  # explicit branch highlight + commit
    ["a", "highlight:b", "highlight:b"],  # highlight toggle off
    ["a", "highlight:q", "escape"],
    ["navigate:0:中"],  # hanzi navigate (resolve + im narrowing)
    ["navigate:0:中", "up", "down", "escape"],
    ["navigate:0:中", "highlight:k", "highlight:k", "highlight:k"],  # occurrence cycle
    ["navigate:0:好世界"],
    ["navigate:0:khk", "space"],
    ["navigate:0:aaaa"],
    ["navigate:0:aa"],  # intermediate view via navigate
    ["navigate:0:a2b3"],  # resolve_code with digit selects
    ["navigate:12:中", "backspace", "backspace"],
    ["a", "a", "navigate:0:", "a"],  # navigate to root resets
    ["a", "0", ",", "ctrl_d", "edit:a:0", "pick:1"],  # read-only stubs are no-ops
    ["navigate:0:中中"],  # phrase-ish resolve fallback
    ["x", "y", "w", "q"],
]


@pytest.fixture(scope="session")
def artifacts(trie, tmp_path_factory) -> dict:
    d = tmp_path_factory.mktemp("pages_artifacts")
    trie_path = d / "trie.json"
    keys_path = d / "keys.json"
    trie_doc = serialize_trie(trie, version="06", fat=True, include_im=True)
    keys_doc = serialize_keys("06", KEYS, {}, {}, MNEMONIC_ITEMS)
    trie_path.write_text(json.dumps(trie_doc, ensure_ascii=False))
    keys_path.write_text(json.dumps(keys_doc, ensure_ascii=False))
    return {"trie": trie_path, "keys": keys_path}


@pytest.fixture(scope="session")
def engine_js() -> Path:
    haxe = shutil.which("haxe")
    if haxe:
        result = subprocess.run(
            [haxe, "haxe/js.hxml"], cwd=REPO, capture_output=True, text=True
        )
        if result.returncode != 0:
            pytest.fail(f"haxe js.hxml failed:\n{result.stderr}")
    elif not ENGINE_JS.exists():
        pytest.skip("haxe not on PATH and no prebuilt engine.js")
    return ENGINE_JS


def _apply_wire(session: Session, msg: str) -> dict | None:
    """Mirror of the /ws/viz browse dispatch (server.py) for the oracle."""
    if msg.startswith("navigate:"):
        rest = msg[9:]
        parts = rest.split(":", 1)
        path = parts[1] if len(parts) == 2 and parts[0].isdigit() else rest
        return session.navigate(path)
    if len(msg) == 1 and msg.isalpha():
        return session.key(msg)
    if msg == "backspace":
        return session.backspace()
    if len(msg) == 1 and msg in "123456789":
        return session.digit(msg)
    if msg == "space":
        return session.space()
    if msg == "enter":
        return session.enter()
    if msg in ("up", "left"):
        return session.arrow(-1)
    if msg in ("down", "right"):
        return session.arrow(1)
    if msg == "escape":
        return session.escape()
    if msg == "ctrl_d":
        return session.ctrl_d()
    if msg == "0":
        return session.zero()
    if msg == ",":
        return session.comma()
    if msg.startswith("highlight:"):
        return session.set_highlight(msg[10:].strip().lower())
    if msg.startswith("edit:"):
        parts = msg[5:].split(":")
        if len(parts) == 2 and parts[1].isdigit():
            return session.edit(parts[0].lower(), int(parts[1]))
        return None
    if msg.startswith("pick:"):
        body = msg[5:]
        return session.pick(int(body)) if body.isdigit() else None
    if msg == "reset":
        return session.reset()
    if msg == "state":
        return session.state()
    return None


@pytest.fixture(scope="session")
def js_envelopes(artifacts, engine_js) -> list:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not on PATH")
    scripts_path = artifacts["trie"].parent / "scripts.json"
    scripts_path.write_text(json.dumps(SCRIPTS))
    result = subprocess.run(
        [
            node,
            str(HARNESS),
            str(engine_js),
            str(artifacts["trie"]),
            str(artifacts["keys"]),
            str(scripts_path),
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        pytest.fail(f"js harness failed:\n{result.stderr}")
    return json.loads(result.stdout)


def _normalize(env: dict | None) -> dict | None:
    """Round-trip through JSON and drop fields excluded from parity."""
    if env is None:
        return None
    env = json.loads(json.dumps(env, ensure_ascii=False))
    env.pop("commands", None)
    return env


EDIT_CONSTANTS = {
    "edit_mode": "",
    "edit_radical": None,
    "edit_stroke_rows": [],
    "edit_active_row": 0,
    "edit_pending_digit": "",
}


@pytest.mark.parametrize("script_idx", range(len(SCRIPTS)), ids=lambda i: "-".join(SCRIPTS[i])[:40])
def test_envelope_parity(script_idx, trie, js_envelopes):
    script = SCRIPTS[script_idx]
    session = Session(trie)
    js_script_envs = js_envelopes[script_idx]
    assert len(js_script_envs) == len(script)
    for step, msg in enumerate(script):
        py_env = _apply_wire(session, msg)
        js_env = js_script_envs[step]
        py_n = _normalize(py_env)
        js_n = _normalize(js_env)
        if py_n is not None:
            for k, v in EDIT_CONSTANTS.items():
                assert py_n.get(k) == v, f"script triggered edit path: {script} @ {msg}"
        assert js_n == py_n, (
            f"envelope mismatch at step {step} ({msg!r}) of script {script}"
        )
