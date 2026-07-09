package twengine;

import haxe.DynamicAccess;
import triewubi.Ids;

class TrieNode {
	public var childKeys:Array<String>; // sorted — never rely on Map order
	public var children:Map<String, TrieNode>;
	public var entries:Array<Dynamic>; // to_dict-shaped entry dicts
	public var liveRadicals:DynamicAccess<Array<String>>; // may be null
	public var count:Int;

	public function new() {
		childKeys = [];
		children = new Map();
		entries = [];
		liveRadicals = null;
		count = 0;
	}
}

/**
 * Port of triewubi/trie.py WubiTrie (read paths only: lookup, state,
 * branches_summary, resolve, resolve_code) loaded from the serialized
 * trie artifact (pages_build.serialize_trie).
 *
 * Entries are Dynamic anon objects so fat-mode fields (definition,
 * pinyin, ...) flow through matches/committed untouched. In lean mode
 * entries carry only {text, code, weight, stem?}.
 *
 * Everywhere Python sorts, we sort explicitly; ordered output is never
 * built from Map iteration.
 */
class Trie {
	public static inline var BRANCH_TARGET_LIMIT = 8;

	public var root:TrieNode;
	public var charIndex:Map<String, Dynamic>;
	public var phraseIndex:Map<String, Dynamic>;
	public var im:DynamicAccess<Dynamic>; // "text|code" -> narrowing block
	public var keys:Keys;

	public function new(trieJson:Dynamic, keys:Keys) {
		this.keys = keys;
		root = buildNode(trieJson.root, "");
		im = Reflect.field(trieJson, "im");
		charIndex = new Map();
		phraseIndex = new Map();
		loadIndex(Reflect.field(trieJson, "cx"), charIndex);
		loadIndex(Reflect.field(trieJson, "px"), phraseIndex);
	}

	function buildNode(json:Dynamic, code:String):TrieNode {
		var n = new TrieNode();
		n.count = json.n;
		var rawEntries:Array<Dynamic> = Reflect.field(json, "e");
		if (rawEntries != null)
			for (raw in rawEntries)
				n.entries.push(entryDict(raw, code));
		var c:DynamicAccess<Dynamic> = Reflect.field(json, "c");
		if (c != null) {
			var ks = [for (k in c.keys()) k];
			ks.sort((a, b) -> a < b ? -1 : a > b ? 1 : 0);
			n.childKeys = ks;
			for (k in ks)
				n.children.set(k, buildNode(c.get(k), code + k));
		}
		n.liveRadicals = Reflect.field(json, "lr");
		return n;
	}

	static function entryDict(raw:Dynamic, code:String):Dynamic {
		var fat:Dynamic = Reflect.field(raw, "d");
		if (fat != null)
			return fat;
		var out:Dynamic = {text: raw.t, code: code, weight: raw.w};
		var s:String = Reflect.field(raw, "s");
		if (s != null)
			out.stem = s;
		return out;
	}

	function loadIndex(json:DynamicAccess<Array<Dynamic>>, target:Map<String, Dynamic>):Void {
		if (json == null)
			return;
		for (text in json.keys()) {
			var ref = json.get(text);
			var code:String = ref[0];
			var idx:Int = ref[1];
			var node = lookup(code);
			if (node != null && idx < node.entries.length)
				target.set(text, node.entries[idx]);
		}
	}

	// -- helpers mirroring TrieEntry field access with Python .get defaults --

	public static inline function field(d:Dynamic, name:String):Dynamic
		return Reflect.field(d, name);

	/** Like field(), but yields a real null for missing fields — JS
		undefined would be dropped by JSON.stringify, while Python emits
		an explicit null for dict.get() misses. */
	public static function nullField(d:Dynamic, name:String):Dynamic {
		var v = Reflect.field(d, name);
		return v == null ? null : v;
	}

	static inline function stemOf(e:Dynamic):String {
		var s:String = Reflect.field(e, "stem");
		return (s != null && s != "") ? s : null;
	}

	/** Code-point length (hanzi can be astral-plane). */
	public static inline function charLen(s:String):Int
		return Ids.splitChars(s).length;

	// -- trie walks --

	public function lookup(prefix:String):TrieNode {
		var node = root;
		for (i in 0...prefix.length) {
			var ch = prefix.charAt(i);
			var next = node.children.get(ch);
			if (next == null)
				return null;
			node = next;
		}
		return node;
	}

	public function collectEntries(node:TrieNode):Array<Dynamic> {
		var out = node.entries.copy();
		for (k in node.childKeys)
			out = out.concat(collectEntries(node.children.get(k)));
		return out;
	}

	function targetSummary(e:Dynamic):Dynamic {
		var stem = stemOf(e);
		var d:Dynamic = {text: e.text, code: e.code, stem: stem != null ? stem : ""};
		var text:String = e.text;
		if (charLen(text) > 1) {
			var charStems:DynamicAccess<String> = {};
			var any = false;
			for (ch in Ids.splitChars(text)) {
				var ce = charIndex.get(ch);
				if (ce != null) {
					var cs = stemOf(ce);
					charStems.set(ch, cs != null ? cs : (ce.code : String));
					any = true;
				}
			}
			if (any)
				d.char_stems = charStems;
		}
		return d;
	}

	public function branchesSummary(prefix:String):DynamicAccess<Dynamic> {
		var summary:DynamicAccess<Dynamic> = {};
		var node = lookup(prefix);
		if (node == null)
			return summary;
		for (key in node.childKeys) {
			var child = node.children.get(key);
			var top = new Array<Dynamic>();
			for (e in child.entries.slice(0, 3))
				top.push({text: e.text, weight: e.weight});
			var d:Dynamic = {
				count: child.count,
				top: top,
				key_info: keys.describeBranch(prefix, key),
			};
			if (child.count <= BRANCH_TARGET_LIMIT) {
				var all = collectEntries(child);
				all.sort((a, b) -> {
					var wa:Int = a.weight, wb:Int = b.weight;
					if (wa != wb)
						return wb - wa;
					var ca:String = a.code, cb:String = b.code;
					return ca < cb ? -1 : ca > cb ? 1 : 0;
				});
				var seen = new Map<String, Bool>();
				var targets = new Array<Dynamic>();
				for (e in all) {
					var t:String = e.text;
					if (seen.exists(t))
						continue;
					seen.set(t, true);
					targets.push(targetSummary(e));
				}
				d.targets = targets;
			}
			if (child.liveRadicals != null) {
				var live = child.liveRadicals.get(key);
				if (live != null)
					d.live_radicals = live; // already sorted at build time
			}
			summary.set(key, d);
		}
		return summary;
	}

	public function state(prefix:String):Dynamic {
		var node = lookup(prefix);
		if (node == null)
			return {
				input: prefix,
				input_meaning: keys.describeInput(prefix),
				matches: [],
				branches: ({} : DynamicAccess<Dynamic>),
				total_reachable: 0,
			};

		var matches = node.entries.copy();
		var inputMeaning:Dynamic;
		if (node.entries.length == 1 && im != null) {
			var e = node.entries[0];
			var text:String = e.text;
			if (charLen(text) == 1) {
				var stem = stemOf(e);
				inputMeaning = keys.describeInputForChar(stem != null ? stem : prefix, text, im);
			} else {
				// Phrase: apply the precomputed per-key-index narrowing
				inputMeaning = keys.describeInput(prefix);
				var block:Dynamic = im.get(text + "|" + prefix);
				var lvp:DynamicAccess<Array<String>> = block != null ? Reflect.field(block, "lvp") : null;
				if (lvp != null) {
					var kds:Array<Dynamic> = inputMeaning.keys;
					for (pos in lvp.keys()) {
						var ki = Std.parseInt(pos);
						if (ki != null && ki < kds.length)
							kds[ki].live_radicals = lvp.get(pos);
					}
				}
			}
		} else {
			inputMeaning = keys.describeInput(prefix);
		}

		return {
			input: prefix,
			input_meaning: inputMeaning,
			matches: matches,
			branches: branchesSummary(prefix),
			total_reachable: node.count,
		};
	}

	// -- resolve --

	static function isAsciiAlnum(text:String):Bool {
		for (i in 0...text.length) {
			var c = StringTools.fastCodeAt(text, i);
			var ok = (c >= "a".code && c <= "z".code) || (c >= "A".code && c <= "Z".code) || (c >= "0".code && c <= "9".code);
			if (!ok)
				return false;
		}
		return true;
	}

	public function resolve(text:String):Array<Dynamic> {
		if (isAsciiAlnum(text))
			return resolveCode(text);

		var result = new Array<Dynamic>();
		var chars = Ids.splitChars(text);
		var i = 0;
		while (i < chars.length) {
			// Longest phrase match first (max wubi phrase = ~4 chars)
			var best:Dynamic = null;
			var bestLen = 0;
			var end = i + 4 < chars.length ? i + 4 : chars.length;
			while (end > i) {
				if (end - i > 1) {
					var phrase = chars.slice(i, end).join("");
					var entry = phraseIndex.get(phrase);
					if (entry != null) {
						best = entry;
						bestLen = end - i;
						break;
					}
				}
				end--;
			}

			if (best != null) {
				var phraseText = chars.slice(i, i + bestLen).join("");
				result.push({
					char: phraseText,
					code: best.code,
					stem: "",
					pinyin: orDefault(best, "pinyin", []),
					definition: orDefault(best, "definition", ""),
					decomposition: orDefault(best, "decomposition", ""),
					etymology: nullField(best, "etymology"),
					traditional: nullField(best, "traditional"),
					sources: orDefault(best, "sources", {}),
					input_meaning: keys.describeInput(best.code),
				});
				i += bestLen;
			} else {
				var ch = chars[i];
				var entry = charIndex.get(ch);
				if (entry != null) {
					var stem = stemOf(entry);
					var code:String = stem != null ? stem : entry.code;
					result.push({
						char: ch,
						code: code,
						stem: stem != null ? stem : "",
						pinyin: orDefault(entry, "pinyin", []),
						definition: orDefault(entry, "definition", ""),
						decomposition: orDefault(entry, "decomposition", ""),
						etymology: nullField(entry, "etymology"),
						traditional: nullField(entry, "traditional"),
						sources: orDefault(entry, "sources", {}),
						input_meaning: keys.describeInputForChar(code, ch, im),
					});
				} else {
					result.push({
						char: ch,
						code: "",
						stem: "",
						definition: "",
						input_meaning: keys.describeInput(""),
					});
				}
				i += 1;
			}
		}
		return result;
	}

	static inline function orDefault(d:Dynamic, name:String, dflt:Dynamic):Dynamic {
		var v = Reflect.field(d, name);
		return v != null ? v : dflt;
	}

	public function resolveCode(codeStr:String):Array<Dynamic> {
		var result = new Array<Dynamic>();
		var buffer = "";

		function commit(entry:Dynamic, typedCode:String, selectKey:String, candidates:Array<Dynamic>):Void {
			var stem = stemOf(entry);
			var effectiveCode = stem != null ? stem : typedCode;
			var text:String = entry.text;
			var meaning:Dynamic = charLen(text) == 1 ? keys.describeInputForChar(effectiveCode, text, im) : keys.describeInput(effectiveCode);
			if (selectKey != "" && candidates != null && candidates.length > 1) {
				var idx = 0;
				for (ci in 0...candidates.length)
					if ((candidates[ci].text : String) == text) {
						idx = ci;
						break;
					}
				meaning.selection = {
					select_key: selectKey,
					candidates: [for (c in candidates.slice(0, 9)) (c.text : String)],
					selected_index: idx,
				};
			}
			result.push({
				char: text,
				code: typedCode,
				stem: stem != null ? stem : "",
				select_key: selectKey,
				definition: orDefault(entry, "definition", ""),
				sources: orDefault(entry, "sources", {}),
				input_meaning: meaning,
			});
		}

		function autoCommit():Void {
			var node = lookup(buffer);
			if (node != null && node.entries.length > 0 && node.childKeys.length == 0) {
				commit(node.entries[0], buffer, "", null);
				buffer = "";
			}
		}

		for (i in 0...codeStr.length) {
			var ch = codeStr.charAt(i);
			var c = StringTools.fastCodeAt(codeStr, i);
			if (c >= "0".code && c <= "9".code) {
				var idx = Std.parseInt(ch) - 1;
				var node = lookup(buffer);
				// Python indexes entries[-1] for '0' (negative indexing)
				if (node != null && idx == -1)
					idx = node.entries.length - 1;
				if (node != null && idx >= 0 && idx < node.entries.length) {
					commit(node.entries[idx], buffer, ch, node.entries);
					buffer = "";
				}
				continue;
			}
			if ((c >= "a".code && c <= "z".code) || (c >= "A".code && c <= "Z".code)) {
				var lower = ch.toLowerCase();
				var tentative = buffer + lower;
				var node = lookup(tentative);
				if (node == null && buffer != "") {
					// Dead end — commit current buffer's top match, start new code
					var prev = lookup(buffer);
					if (prev != null && prev.entries.length > 0)
						commit(prev.entries[0], buffer, "", null);
					buffer = lower;
				} else {
					buffer = tentative;
				}
				autoCommit();
			}
		}

		if (buffer != "") {
			var node = lookup(buffer);
			if (node != null && node.entries.length > 0)
				commit(node.entries[0], buffer, "", null);
		}
		return result;
	}
}
