package twengine;

import haxe.Json;
import triewubi.Ids;
import triewubi.PhraseKeys;

/**
 * JS-facing entry point for the static (serverless) browser build.
 *
 * String-in/string-out: handleMessage takes the same wire messages the
 * server's /ws/viz endpoint accepts (browse subset) and returns the
 * state-envelope JSON the Python Session produces — or "" for messages
 * that are ignored. The parity harness feeds raw wire messages.
 */
@:expose("TriewubiEngine")
class Api {
	var engine:Engine;

	function new(engine:Engine) {
		this.engine = engine;
	}

	public static function create(trieJson:String, keysJson:String):Api {
		var keys = new Keys(Json.parse(keysJson));
		var trie = new Trie(Json.parse(trieJson), keys);
		return new Api(new Engine(trie));
	}

	public function state():String
		return Json.stringify(engine.state());

	/** Dispatch mirrors server.py's viz_ws_endpoint browse subset, in
		the same order. Returns "" for unrecognized messages. */
	public function handleMessage(msg:String):String {
		var env:Dynamic = null;
		if (StringTools.startsWith(msg, "navigate:")) {
			var rest = msg.substr(9);
			// Optional epoch prefix "navigate:{epoch}:{path}" — single
			// client, so the staleness check is a no-op here.
			var colon = rest.indexOf(":");
			var path = rest;
			if (colon >= 0 && isDigits(rest.substr(0, colon)))
				path = rest.substr(colon + 1);
			env = engine.navigate(path);
		} else if (msg.length == 1 && isLetter(msg)) {
			env = engine.key(msg);
		} else if (msg == "backspace") {
			env = engine.backspace();
		} else if (msg.length == 1 && "123456789".indexOf(msg) >= 0) {
			env = engine.digit(msg);
		} else if (msg == "space") {
			env = engine.space();
		} else if (msg == "enter") {
			env = engine.enter();
		} else if (msg == "up" || msg == "left") {
			env = engine.arrow(-1);
		} else if (msg == "down" || msg == "right") {
			env = engine.arrow(1);
		} else if (msg == "escape") {
			env = engine.escape();
		} else if (msg == "ctrl_d") {
			env = engine.ctrlD();
		} else if (msg == "0") {
			env = engine.zero();
		} else if (msg == ",") {
			env = engine.comma();
		} else if (StringTools.startsWith(msg, "highlight:")) {
			env = engine.setHighlight(StringTools.trim(msg.substr(10)).toLowerCase());
		} else if (StringTools.startsWith(msg, "edit:")) {
			var parts = msg.substr(5).split(":");
			if (parts.length == 2 && isDigits(parts[1]))
				env = engine.edit(parts[0].toLowerCase(), Std.parseInt(parts[1]));
		} else if (StringTools.startsWith(msg, "pick:")) {
			var body = msg.substr(5);
			if (isDigits(body))
				env = engine.pick(Std.parseInt(body));
		} else if (msg == "reset") {
			env = engine.reset();
		} else if (msg == "state") {
			env = engine.state();
		}
		return env == null ? "" : Json.stringify(env);
	}

	/** keys_per_char for the browser assembly glue; takes the phrase's
		code-point count so astral-plane text is handled correctly
		(PhraseKeys uses UTF-16 string length internally). */
	public static function keysPerCharCount(charCount:Int, numKeys:Int):Array<Array<Int>> {
		var dummy = new StringBuf();
		for (_ in 0...charCount)
			dummy.add("x");
		return PhraseKeys.keysPerChar(dummy.toString(), numKeys);
	}

	/** Code-point split for the browser assembly glue. */
	public static function splitChars(s:String):Array<String>
		return Ids.splitChars(s);

	/** char_index stem-or-code lookup (server's _build_char_stems /
		legend-detail walk needs it for phrase components). */
	public function charStem(ch:String):String {
		var entry = engine.trie.charIndex.get(ch);
		if (entry == null)
			return "";
		var s:String = Reflect.field(entry, "stem");
		return (s != null && s != "") ? s : (entry.code : String);
	}

	/** Entry texts at a code's node, for the selections panel
		(mirrors server: node.entries[:9] when more than one). */
	public function nodeCandidates(code:String):Array<String> {
		var node = engine.trie.lookup(code);
		if (node == null)
			return [];
		return [for (e in node.entries) (e.text : String)];
	}

	static function isLetter(s:String):Bool {
		var c = StringTools.fastCodeAt(s, 0);
		return (c >= "a".code && c <= "z".code) || (c >= "A".code && c <= "Z".code);
	}

	static function isDigits(s:String):Bool {
		if (s.length == 0)
			return false;
		for (i in 0...s.length) {
			var c = StringTools.fastCodeAt(s, i);
			if (c < "0".code || c > "9".code)
				return false;
		}
		return true;
	}
}
