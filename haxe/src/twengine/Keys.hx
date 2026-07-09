package twengine;

import haxe.DynamicAccess;

/**
 * Port of triewubi/keys/__init__.py: key_info_dict, describe_input,
 * describe_branch, and the narrative builder.
 *
 * describe_input_for_char is NOT ported — its narrowing (live radicals,
 * id-code detection) is precomputed into the trie artifact's "im" side
 * table at build time; describeInputForChar here just applies a block.
 *
 * Loaded from the keys.json artifact (pages_build.serialize_keys).
 */
class Keys {
	public var table:DynamicAccess<Dynamic>; // letter -> raw key entry
	public var zoneNames:DynamicAccess<Array<String>>;
	public var branchOrder:String;
	public var qwerty:String;
	public var colors:Array<String>;
	public var gray:String;

	public function new(keysJson:Dynamic) {
		table = keysJson.keys;
		zoneNames = keysJson.zone_names;
		branchOrder = keysJson.branch_order;
		qwerty = keysJson.qwerty;
		colors = keysJson.colors;
		gray = keysJson.gray;
	}

	public function keyInfoDict(letter:String):Dynamic {
		var k:Dynamic = table.get(letter.toLowerCase());
		if (k == null)
			return null;
		var zn = zoneNames.get(Std.string(k.zone));
		return {
			letter: k.letter,
			zone: k.zone,
			zone_name: zn[0] + " (" + zn[1] + ")",
			position: k.position,
			code: k.code,
			mnemonic: k.mnemonic,
			radicals: k.radicals,
		};
	}

	public function describeInput(prefix:String):Dynamic {
		if (prefix == "")
			return {keys: [], narrative: []};
		var resultKeys = new Array<Dynamic>();
		for (i in 0...prefix.length) {
			var info = keyInfoDict(prefix.charAt(i));
			if (info == null)
				continue;
			info.position_in_code = i + 1;
			info.role = positionRole(i, prefix.length);
			resultKeys.push(info);
		}
		return {keys: resultKeys, narrative: buildNarrative(resultKeys)};
	}

	public static function positionRole(index:Int, codeLen:Int):String {
		if (index == 0)
			return "first radical";
		if (index == 1)
			return "second radical";
		if (index == 2 && codeLen <= 3)
			return "last radical or identification code";
		if (index == 2)
			return "third radical";
		if (index == 3)
			return "last radical or identification code";
		return "extended";
	}

	public static function buildNarrative(keys:Array<Dynamic>):Array<String> {
		var parts = new Array<String>();
		for (k in keys) {
			// Python: k.get("live_radicals") or k["radicals"][:4] — an
			// empty live list falls back to the full radicals slice.
			var lr:Array<String> = Reflect.field(k, "live_radicals");
			var radicals:Array<String> = k.radicals;
			var rads = (lr != null && lr.length > 0) ? lr : radicals.slice(0, 4);
			var letter:String = k.letter;
			parts.push("[" + letter.toUpperCase() + "] zone " + k.zone + " " + k.zone_name + ": " + rads.join(" ") + " — " + k.role);
		}
		return parts;
	}

	/** Apply a precomputed im block (live radicals + id codes) for a
		single character, then rebuild the narrative — mirrors
		describe_input_for_char. Without a block the plain result is
		already identical. */
	public function describeInputForChar(prefix:String, char:String, im:DynamicAccess<Dynamic>):Dynamic {
		var result = describeInput(prefix);
		if (im == null)
			return result;
		var block:Dynamic = im.get(char + "|" + prefix);
		if (block == null)
			return result;
		var keysArr:Array<Dynamic> = result.keys;
		var live:DynamicAccess<Array<String>> = Reflect.field(block, "live");
		if (live != null) {
			for (kd in keysArr) {
				var letter:String = kd.letter;
				if (live.exists(letter))
					kd.live_radicals = live.get(letter);
			}
		}
		var ids:Array<Array<Dynamic>> = Reflect.field(block, "id");
		if (ids != null) {
			for (pair in ids) {
				var pos:Int = pair[0];
				for (kd in keysArr) {
					var pic:Int = kd.position_in_code;
					if (pic - 1 == pos) {
						kd.is_id_code = true;
						kd.id_code_label = pair[1];
					}
				}
			}
		}
		result.narrative = buildNarrative(keysArr);
		return result;
	}

	public function describeBranch(prefix:String, nextKey:String):Dynamic {
		var info = keyInfoDict(nextKey);
		if (info == null)
			return {};
		var pos = prefix.length; // len(prefix + nextKey) - 1
		info.position_in_code = pos + 1;
		info.role = positionRole(pos, prefix.length + 1);
		return info;
	}
}
