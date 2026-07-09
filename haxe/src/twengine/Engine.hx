package twengine;

/**
 * Port of triewubi/engine.py Session — READ-ONLY subset.
 *
 * Ported: state, key, backspace, digit (candidate select), space,
 * enter (commit paths), arrow, set_highlight, select, commit_first,
 * reset, navigate, escape, commands, and the auto-commit machinery.
 *
 * Excluded (write path): the override editor (edit/pick, edit-mode
 * branches of backspace/digit/zero/comma/enter/escape), ctrl_d, and
 * pending_effects. Those messages are accepted but state-preserving.
 * The envelope keeps edit_mode:"" / edit_radical:null /
 * edit_stroke_rows:[] / edit_active_row:0 / edit_pending_digit:"" as
 * constants so the envelope shape matches the Python engine's.
 *
 * commands() intentionally diverges on the committed-highlight branch
 * (no Enter=edit / ^D=clear — the editor doesn't exist here); the
 * parity oracle excludes `commands` from comparison.
 */
class Engine {
	public var trie:Trie;
	public var keys:Keys;
	public var code:String;
	public var committed:Array<Dynamic>;
	public var lastInputMeaning:Dynamic;
	public var committedRev:Int;
	public var highlightKey:String;
	public var highlightIndex:Null<Int>;

	var branchRank:Map<String, Int>;

	public function new(trie:Trie) {
		this.trie = trie;
		this.keys = trie.keys;
		code = "";
		committed = [];
		lastInputMeaning = null;
		committedRev = 0;
		highlightKey = null;
		highlightIndex = null;
		branchRank = new Map();
		for (i in 0...keys.branchOrder.length)
			branchRank.set(keys.branchOrder.charAt(i), i);
	}

	public var inputLocked(get, never):Bool;

	function get_inputLocked():Bool
		return committed.length > 0 && code == "";

	public function state():Dynamic {
		var trieState:Dynamic = if (inputLocked) {
			// Committed view: no active code
			{
				input: "",
				input_meaning: keys.describeInput(""),
				matches: [],
				branches: {},
				total_reachable: 0,
			};
		} else {
			trie.state(code);
		}
		return {
			code: code,
			committed: committed.copy(),
			input_meaning: lastInputMeaning,
			trie: trieState,
			highlight_key: highlightKey,
			highlight_index: highlightIndex,
			edit_mode: "",
			edit_radical: null,
			edit_stroke_rows: [],
			edit_active_row: 0,
			edit_pending_digit: "",
			commands: commands(),
		};
	}

	// -- browse mutators --

	public function key(ch:String):Dynamic {
		ch = ch.toLowerCase();
		if (inputLocked)
			return state();
		clearHighlight();
		lastInputMeaning = null;
		code += ch;
		autoCommit(ch);
		return state();
	}

	public function backspace():Dynamic {
		clearHighlight();
		if (code != "") {
			code = code.substr(0, code.length - 1);
		} else if (committed.length > 0) {
			var last = committed.pop();
			committedRev++;
			// If digit-selected, restore full code (undo the selection).
			// Otherwise restore code minus last letter (undo the keystroke).
			var c:String = Trie.field(last, "code");
			if (c == null)
				c = "";
			var sk:String = Trie.field(last, "select_key");
			code = (sk != null && sk != "") ? c : c.substr(0, c.length - 1);
		}
		return state();
	}

	public function digit(d:String):Dynamic {
		return select(Std.parseInt(d) - 1, d);
	}

	public function zero():Dynamic
		return state(); // edit-mode only

	public function comma():Dynamic
		return state(); // edit-mode only

	public function enter():Dynamic {
		if (highlightKey != null) {
			if (inputLocked)
				return state(); // Python opens the override editor here
			// Intermediate view: commit the highlighted branch key
			var k = highlightKey;
			clearHighlight();
			return key(k);
		}
		return space();
	}

	public function space():Dynamic {
		clearHighlight();
		doSelect(0, "");
		return state();
	}

	public function arrow(delta:Int):Dynamic {
		var hkeys = highlightableKeys();
		if (hkeys.length == 0)
			return state();
		var idx:Int;
		if (highlightIndex == null || highlightIndex >= hkeys.length) {
			idx = delta > 0 ? 0 : hkeys.length - 1;
		} else {
			var n = hkeys.length;
			idx = ((highlightIndex + delta) % n + n) % n;
		}
		highlightIndex = idx;
		highlightKey = hkeys[idx];
		return state();
	}

	public function setHighlight(k:String):Dynamic {
		k = k.toLowerCase();
		var hkeys = highlightableKeys();
		if (hkeys.indexOf(k) < 0)
			return state();
		if (inputLocked) {
			// Committed view: same key cycles through its occurrences,
			// then clears on the pass after the last one
			var occurrences = [for (i in 0...hkeys.length) if (hkeys[i] == k) i];
			if (highlightKey == k && highlightIndex != null) {
				var cur = occurrences.indexOf(highlightIndex);
				var nextPos = cur >= 0 ? cur + 1 : 0;
				if (nextPos >= occurrences.length) {
					clearHighlight();
				} else {
					highlightIndex = occurrences[nextPos];
					highlightKey = k;
				}
			} else {
				highlightKey = k;
				highlightIndex = occurrences[0];
			}
		} else {
			// Branch preview — keys are unique, toggle on/off
			if (highlightKey == k) {
				clearHighlight();
			} else {
				highlightKey = k;
				highlightIndex = hkeys.indexOf(k);
			}
		}
		return state();
	}

	public function edit(k:String, index:Int):Dynamic
		return state(); // override editor excluded

	public function pick(n:Int):Dynamic
		return state(); // override editor excluded

	public function escape():Dynamic {
		if (highlightKey != null)
			clearHighlight();
		return state();
	}

	public function ctrlD():Dynamic
		return state(); // override editor excluded

	public function select(index:Int, selectKey:String = ""):Dynamic {
		clearHighlight();
		doSelect(index, selectKey);
		return state();
	}

	public function commitFirst():Dynamic
		return space();

	public function reset():Dynamic {
		clearHighlight();
		code = "";
		lastInputMeaning = null;
		if (committed.length > 0) {
			committed = [];
			committedRev++;
		}
		return state();
	}

	public function navigate(path:String):Dynamic {
		clearHighlight();
		lastInputMeaning = null;
		if (path == "")
			return reset();
		var isWubiPrefix = true;
		var lower = path.toLowerCase();
		for (i in 0...lower.length) {
			var c = StringTools.fastCodeAt(lower, i);
			if (!(c >= "a".code && c <= "y".code)) {
				isWubiPrefix = false;
				break;
			}
		}
		var node = isWubiPrefix ? trie.lookup(lower) : null;
		if (node != null && node.childKeys.length > 0) {
			// Branches remain — show the intermediate view, don't commit
			if (committed.length > 0) {
				committed = [];
				committedRev++;
			}
			code = lower;
		} else {
			committed = trie.resolve(path);
			committedRev++;
			code = "";
			for (item in committed) {
				var meaning = Trie.field(item, "input_meaning");
				if (meaning != null)
					lastInputMeaning = meaning;
			}
		}
		return state();
	}

	// -- hotkey legend --

	public function commands():Array<Array<String>> {
		if (inputLocked) {
			if (highlightKey != null)
				return [["↑↓", "cycle"], ["Esc", "clear"]];
			return [["⌫", "undo"], ["⇧+key", "highlight"]];
		}
		if (code != "") {
			if (highlightKey != null)
				return [["Enter", "commit preview"], ["↑↓", "cycle"], ["Esc", "clear"]];
			return [["a-y", "type"], ["1-9", "select"], ["⏎", "first"], ["⌫", "back"], ["⇧+key", "preview"]];
		}
		return [["a-y", "type"]];
	}

	// -- internals --

	function clearHighlight():Void {
		highlightKey = null;
		highlightIndex = null;
	}

	function highlightableKeys():Array<String> {
		if (inputLocked) {
			if (lastInputMeaning == null)
				return [];
			var kds:Array<Dynamic> = Trie.field(lastInputMeaning, "keys");
			if (kds == null)
				return [];
			return [for (k in kds) {
				var l:String = Trie.field(k, "letter");
				l != null ? l : "";
			}];
		}
		if (code == "")
			return [];
		var branches:haxe.DynamicAccess<Dynamic> = trie.state(code).branches;
		var out = [for (k in branches.keys()) k];
		out.sort((a, b) -> rankOf(a) - rankOf(b));
		return out;
	}

	inline function rankOf(k:String):Int {
		var r = branchRank.get(k);
		return r != null ? r : 99;
	}

	function doSelect(index:Int, selectKey:String):Void {
		var st = trie.state(code);
		var matches:Array<Dynamic> = st.matches;
		if (index >= matches.length)
			return;
		var m = matches[index];
		// Use stem for input meaning so key info matches stroke coloring
		var stem:String = Trie.field(m, "stem");
		var effectiveCode = (stem != null && stem != "") ? stem : code;
		// Prefer the trie's input_meaning when it was narrowed to the
		// matched character (single match with live_radicals)
		var trieIm:Dynamic = st.input_meaning;
		var narrowed = false;
		if (matches.length == 1) {
			var kds:Array<Dynamic> = Trie.field(trieIm, "keys");
			if (kds != null)
				for (k in kds)
					if (Trie.field(k, "live_radicals") != null) {
						narrowed = true;
						break;
					}
		}
		var inputMeaning:Dynamic = narrowed ? trieIm : keys.describeInput(effectiveCode);
		if (selectKey != "" && matches.length > 1) {
			inputMeaning.selection = {
				select_key: selectKey,
				candidates: [for (cm in matches.slice(0, 9)) (cm.text : String)],
				selected_index: index,
			};
		}
		lastInputMeaning = inputMeaning;
		committed.push({
			char: m.text,
			code: code,
			stem: stem != null ? stem : "",
			select_key: selectKey,
			pinyin: orDefault(m, "pinyin", []),
			definition: orDefault(m, "definition", ""),
			decomposition: orDefault(m, "decomposition", ""),
			etymology: Trie.nullField(m, "etymology"),
			traditional: Trie.nullField(m, "traditional"),
			sources: orDefault(m, "sources", {}),
			input_meaning: inputMeaning,
		});
		committedRev++;
		code = "";
	}

	static inline function orDefault(d:Dynamic, name:String, dflt:Dynamic):Dynamic {
		var v = Reflect.field(d, name);
		return v != null ? v : dflt;
	}

	function autoCommit(lastKey:String):Void {
		var st = trie.state(code);
		var matches:Array<Dynamic> = st.matches;
		var branches:haxe.DynamicAccess<Dynamic> = st.branches;
		var branchCount = 0;
		for (_ in branches.keys())
			branchCount++;
		if (matches.length > 0 && branchCount == 0) {
			// Fully specified — no further branches, commit top candidate
			doSelect(0, "");
		} else if ((st.total_reachable : Int) == 0 && code.length > 1) {
			// Dead end — roll back last key, commit previous match,
			// then start a new code with the key that caused the dead end
			code = code.substr(0, code.length - 1);
			var prev = trie.state(code);
			var prevMatches:Array<Dynamic> = prev.matches;
			if (prevMatches.length > 0)
				doSelect(0, "");
			code = lastKey;
			autoCommit(lastKey);
		}
	}
}
