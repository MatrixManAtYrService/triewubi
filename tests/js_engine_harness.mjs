// Parity harness: drive the Haxe-compiled JS engine with wire-message
// scripts and emit the state envelopes for comparison against the
// Python Session.
//
// Usage: node js_engine_harness.mjs <engine.js> <trie.json> <keys.json> <scripts.json>
//
// scripts.json is an array of scripts; each script is an array of wire
// messages (the /ws/viz browse subset). A fresh engine is created per
// script. Output: a JSON array (one element per script) of arrays of
// envelopes (null where the engine ignored the message).

import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';

const [engPath, triePath, keysPath, scriptsPath] = process.argv.slice(2);
if (!scriptsPath) {
    console.error('usage: node js_engine_harness.mjs <engine.js> <trie.json> <keys.json> <scripts.json>');
    process.exit(2);
}

const require = createRequire(import.meta.url);
const { TriewubiEngine } = require(engPath);

const trieJson = readFileSync(triePath, 'utf8');
const keysJson = readFileSync(keysPath, 'utf8');
const scripts = JSON.parse(readFileSync(scriptsPath, 'utf8'));

const results = scripts.map((script) => {
    const api = TriewubiEngine.create(trieJson, keysJson);
    return script.map((msg) => {
        const out = api.handleMessage(msg);
        return out === '' ? null : JSON.parse(out);
    });
});

process.stdout.write(JSON.stringify(results));
